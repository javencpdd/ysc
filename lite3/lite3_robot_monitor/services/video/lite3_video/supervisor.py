"""Run one hardware pipeline worker per active camera, reclaim its native buffers on idle."""

import asyncio
from contextlib import suppress
import logging
import os
import signal
import socket
import sys
import time

from lite3_contracts.errors import Problem
from lite3_ipc.framing import MAX_BYTES, decode, encode
from .pipeline import Disabled

logger = logging.getLogger(__name__)
COMMAND = (sys.executable, "-s", "-B", "-u", "-m", "lite3_video.worker")
PROBE_TIMEOUT = 30
MISSING = "未检测到所需的硬件编解码或 WebRTC 组件"
PROBE_FAILED = "视频自检进程异常退出，请查看服务日志"
PROBE_TIMED_OUT = "视频组件自检超时，请查看服务日志"


async def reap(process, limit):
    try:
        await asyncio.wait_for(process.wait(), limit)
    except asyncio.TimeoutError:
        with suppress(ProcessLookupError):
            process.kill()
        await process.wait()


async def create_engine(rt):
    cfg = rt.load("video")
    if not cfg["enabled"]:
        return Disabled()
    started = time.monotonic()
    try:
        probe = await asyncio.create_subprocess_exec(
            *COMMAND, "--probe", stdout=asyncio.subprocess.DEVNULL, start_new_session=True
        )
    except OSError as error:
        logger.warning("无法启动视频组件自检 (%s)", error)
        return Disabled(PROBE_FAILED)
    try:
        code = await asyncio.wait_for(probe.wait(), PROBE_TIMEOUT)
    except (asyncio.TimeoutError, asyncio.CancelledError) as error:
        # The registry scan may spawn gst-plugin-scanner. Stop the entire probe group.
        with suppress(ProcessLookupError):
            os.killpg(probe.pid, signal.SIGKILL)
        await probe.wait()
        if isinstance(error, asyncio.CancelledError):
            raise
        logger.warning("视频组件自检超过 %s 秒", PROBE_TIMEOUT)
        return Disabled(PROBE_TIMED_OUT)
    logger.info("视频组件自检耗时 %.2f 秒，退出码 %s", time.monotonic() - started, code)
    if code == 0:
        return Supervisor(rt.device, cfg)
    return Disabled(MISSING if code == 2 else PROBE_FAILED)


class Supervisor:
    available = True
    reason = ""

    def __init__(self, device, settings, command=COMMAND):
        self.device = {"motion_ip": device["motion_ip"]}
        self.settings = settings
        self.command = command
        self.guard = asyncio.Lock()
        self.proc = self.reader = self.writer = None
        self.start_count = 0
        self.stopped_ms = 0
        self.failures = 0
        self.attached = set()
        self.invalid = set()
        self.summary = {"peers": 0, "inputs": 0, "branches": {}}
        self.snapshots = {}
        self.errors = {}

    async def _spawn(self):
        parent, child = socket.socketpair()
        try:
            self.proc = await asyncio.create_subprocess_exec(
                *self.command,
                str(child.fileno()),
                pass_fds=(child.fileno(),),
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.DEVNULL,
            )
            self.reader, self.writer = await asyncio.open_connection(sock=parent, limit=MAX_BYTES)
        except BaseException:
            parent.close()
            raise
        finally:
            child.close()

    async def _stop(self):
        if self.writer is not None:
            self.writer.close()
        if self.proc:
            await reap(self.proc, 0.55)
        self.proc = self.writer = self.reader = None
        self.summary = {"peers": 0, "inputs": 0, "branches": {}}
        self.snapshots.clear()
        self.errors.clear()

    async def _request(self, body):
        if not self.proc:
            if body["op"] != "offer":
                raise EOFError
            await self._spawn()
            body.update(device=self.device, settings=self.settings)
        self.writer.write(encode(body))
        await self.writer.drain()
        line = await self.reader.readline()
        if not line:
            raise EOFError
        return decode(line)

    async def _call(self, op, sid=None, **kwargs):
        body = dict(op=op, sid=sid, **kwargs)
        try:
            timeout = {"offer": 3.6, "change": 2.8}.get(op, 1.6)
            reply = await asyncio.wait_for(self._request(body), timeout)
        except (OSError, EOFError, ValueError, asyncio.TimeoutError, Problem) as exc:
            self.invalid.update(self.attached)
            self.attached.clear()
            self.failures += 1
            await self._stop()
            logger.warning("媒体进程不可用，已释放连接 (%s)", type(exc).__name__)
            raise Problem("media", "视频处理进程已退出或超时", 503) from exc
        prev = self.summary.get("source_starts", 0)
        self.summary, self.snapshots, self.errors = reply["summary"], reply["peers"], reply["errors"]
        self.start_count += max(0, self.summary.get("source_starts", 0) - prev)
        if "error" in reply:
            raise Problem(**reply["error"])
        return reply.get("data")

    async def offer(self, sid, profile):
        async with self.guard:
            try:
                result = await self._call("offer", sid, profile=profile)
            except Problem:
                if not self.attached:
                    await self._stop()
                raise
            self.attached.add(sid)
            return result

    async def answer(self, sid, sdp):
        async with self.guard:
            if sid not in self.attached:
                raise Problem("closed", "会话已经结束", 409)
            await self._call("answer", sid, sdp=sdp)

    async def prepare_change(self, sid, profile):
        async with self.guard:
            if sid in self.invalid or sid not in self.attached:
                raise Problem("closed", "视频处理进程已更新，请重新开启", 409)
            await self._call("change", sid, profile=profile)

    async def release(self, sid):
        async with self.guard:
            self.invalid.discard(sid)
            if sid not in self.attached:
                return
            start = time.monotonic()
            self.attached.remove(sid)
            if not self.attached:
                # EOF asks the worker to stop RTSP and all codecs. A deadline
                # also bounds shutdown if a native plugin stops responding.
                await self._stop()
            else:
                with suppress(Problem):
                    await self._call("release", sid)
            self.stopped_ms = round((time.monotonic() - start) * 1000)

    async def poll(self):
        if self.guard.locked() or not self.proc:
            return
        async with self.guard:
            with suppress(Problem):
                await self._call("poll")

    def error(self, sid):
        return "视频处理进程已退出" if sid in self.invalid else self.errors.get(sid)

    def metrics(self, sid):
        return self.snapshots.get(sid, {})

    def describe(self):
        return dict(
            self.summary,
            source_starts=self.start_count,
            last_release_ms=self.stopped_ms,
            workers=int(self.proc is not None),
            worker_failures=self.failures,
        )

    async def close(self):
        async with self.guard:
            self.attached.clear()
            self.invalid.clear()
            await self._stop()
