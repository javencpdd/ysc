"""Read the local timesyncd state, and pair with just the configured robot master."""

import asyncio
import logging
from pathlib import Path
import secrets
import socket
import subprocess
import time

from lite3_contracts.clock_wire import MAX_LINE, PORT, decode, encode, read_key, valid_target
from lite3_contracts.errors import Problem, require

log = logging.getLogger(__name__)


def ms():
    return time.time_ns() // 1000000


def local_sync():
    try:
        stamp = Path("/run/systemd/timesync/synchronized").stat().st_mtime_ns // 1000000
        source = subprocess.check_output(
            ["/usr/bin/timedatectl", "show-timesync", "-p", "ServerAddress", "--value"],
            timeout=1,
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
        return source or None, stamp
    except (OSError, subprocess.SubprocessError):
        return None, None


class Clock:
    def __init__(self, runtime):
        self.master = runtime.device["motion_ip"]
        self.robot = runtime.robot
        self.key = runtime.config / "clock.key" if runtime.production else None
        self.tickets = {}
        self.changing = False
        self.cached = None
        self.sampling = None

    def exchange(self, epoch=None):
        key = read_key(self.key)
        with socket.create_connection((self.master, PORT), timeout=1.2) as conn:
            with conn.makefile("rb") as stream:
                hello = decode(key, "challenge", stream.readline(MAX_LINE + 1))
                require(hello["robot"] == self.robot, "clock_pair", "授时设备与本站不匹配", 409)
                body = dict(robot=self.robot, nonce=hello["nonce"], action="read")
                if epoch is not None:
                    body.update(action="set", epoch_ms=epoch)
                    conn.settimeout(5)
                conn.sendall(encode(key, "request", body))
                result = decode(key, "result", stream.readline(MAX_LINE + 1))
                require(
                    result["nonce"] == hello["nonce"] and result["robot"] == self.robot,
                    "clock_pair",
                    "授时应答与本站不匹配",
                    409,
                )
                if result["error"]:
                    reason = {
                        "busy": "请等待上次校时满 60 秒",
                        "range": "与 120 相差超过 31 天或日期无效",
                    }.get(result["error"], "120 未确认校时结果，请刷新后核对")
                    raise Problem("clock_change", reason, 409)
                return result

    def sample(self):
        out = dict(
            monitor_ms=ms(),
            master_ms=None,
            master_ip=self.master,
            source=None,
            last_ntp_ms=None,
            last_manual_ms=None,
            rtc_written=None,
            paired=False,
            synchronized=False,
            ticket=None,
            detail="该设备未安装对时组件",
        )
        if not self.key or not self.key.is_file():
            return out
        source, stamp = local_sync()
        out.update(source=source, last_ntp_ms=stamp)
        try:
            result = self.exchange()
            now = ms()
            last = result["last"] or {}
            synced = (
                source == self.master
                and stamp is not None
                and 0 <= now - stamp <= 100000
                and abs(now - result["ms"]) <= 250
            )
            out.update(
                monitor_ms=now,
                master_ms=result["ms"],
                last_manual_ms=last.get("at_ms"),
                rtc_written=last.get("rtc"),
                paired=True,
                synchronized=synced,
                detail="局域网已同步" if synced else "等待 103 从 120 同步",
            )
        except (OSError, KeyError, ValueError, Problem):
            out.update(monitor_ms=ms(), detail="120 对时服务不可达或配对失败")
        return out

    async def status(self, who):
        if self.sampling is None:
            self.sampling = asyncio.Lock()
        async with self.sampling:
            if not self.cached or time.monotonic() - self.cached[0] > 2:
                sample = await asyncio.get_running_loop().run_in_executor(None, self.sample)
                self.cached = time.monotonic(), sample
        now = time.monotonic()
        started, value = self.cached
        data = value.copy()
        for field in ("monitor_ms", "master_ms"):
            if data[field] is not None:
                data[field] += int(max(0, now - started) * 1000)
        if (
            not self.changing
            and who.role in ("ops", "admin")
            and data["paired"]
            and data["source"] == self.master
        ):
            self.tickets = {k: v for k, v in self.tickets.items() if v[0] > now}
            if len(self.tickets) < 256:
                ticket = secrets.token_hex(16)
                self.tickets[(who.session, who.tab)] = (now + 45, ticket, data["master_ms"])
                data["ticket"] = ticket
        return data

    async def set(self, who, ticket, target):
        who.allow("ops")
        require(not self.changing, "clock_busy", "另一项校时正在进行", 409)
        challenge = self.tickets.pop((who.session, who.tab), None)
        require(
            challenge and challenge[0] > time.monotonic() and ticket == challenge[1],
            "clock_preview",
            "校时预览已失效，请重新核对",
            409,
        )
        require(
            valid_target(target, challenge[2]), "clock_range", "电脑时间无效或与 120 相差超过 31 天", 422
        )
        self.changing = True
        self.tickets.clear()
        try:
            result = await asyncio.get_running_loop().run_in_executor(None, self.exchange, target)
            last = result["last"]
            require(
                type(last["rtc"]) is bool and abs(last["at_ms"] - target) <= 2000,
                "clock_receipt",
                "120 回执时间异常，请重新核对",
                503,
            )
            log.info(
                "clock actor=%s robot=%s applied_ms=%s rtc=%s",
                who.name,
                self.robot,
                last["at_ms"],
                last["rtc"],
            )
            return dict(applied_ms=last["at_ms"], rtc_written=last["rtc"])
        except (OSError, KeyError, ValueError, TypeError) as error:
            raise Problem("clock_unknown", "未收到完整的校时回执，请核对时间后再操作", 503) from error
        finally:
            self.cached = None
            self.changing = False
