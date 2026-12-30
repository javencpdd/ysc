"""Local RPC boundary. Production sockets authenticate their connecting UNIX peers."""

from __future__ import annotations

import asyncio
import fcntl
import logging
import os
import pwd
import socket
import stat
import struct

from lite3_contracts.errors import Problem, require
from .framing import decode, encode, MAX_BYTES

logger = logging.getLogger(__name__)


class Server:
    def __init__(self, runtime, service, name, handler, callers):
        self.runtime = runtime
        self.path = runtime.socket(service, name)
        self.handler = handler
        self.callers = tuple(callers)
        self.clients = set()
        self.listener = None
        self.guard = None

    def _peer(self, writer):
        sock = writer.get_extra_info("socket")
        _, uid, _ = struct.unpack("3i", sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        if not self.runtime.production:
            require(uid == os.geteuid(), "uid", "仅允许本地同一开发用户", 403)
            return "local"
        try:
            account = pwd.getpwuid(uid).pw_name
        except KeyError:
            raise Problem("peer", "未知服务账户", 403)
        for service in self.callers:
            if account == "lite3-" + service:
                return service
        raise Problem("peer", "服务无访问权限", 403)

    async def _respond(self, op, body, peer):
        data = await self.handler(op, body, peer)
        return encode({"data": data})

    async def _connection(self, reader, writer):
        self.clients.add(writer)
        try:
            peer = self._peer(writer)
            while True:
                raw = await asyncio.wait_for(reader.readline(), timeout=90)
                if not raw:
                    break
                try:
                    msg = decode(raw)
                    require(
                        msg.get("v") == 2 and msg.get("robot_id") == self.runtime.robot,
                        "contract",
                        "协议版本或设备不符",
                    )
                    require(
                        isinstance(msg.get("body"), dict) and isinstance(msg.get("op"), str),
                        "request",
                        "请求格式有误",
                    )
                    out = await self._respond(msg["op"], msg["body"], peer)
                except Problem as exc:
                    out = encode({"error": exc.as_dict()})
                except Exception:
                    logger.exception("本地请求处理失败")
                    out = encode({"error": Problem("internal", "服务内部错误", 500).as_dict()})
                writer.write(out)
                await asyncio.wait_for(writer.drain(), timeout=2)
        except (asyncio.TimeoutError, OSError, ValueError, Problem):
            pass
        finally:
            self.clients.discard(writer)
            writer.close()

    async def start(self):
        path = self.path
        path.parent.mkdir(mode=0o750, parents=True, exist_ok=True)
        lock = open(path.with_suffix(".lock"), "a")
        try:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            if path.exists():
                if not stat.S_ISSOCK(path.lstat().st_mode):
                    raise RuntimeError("套接字位置被其他文件占用")
                path.unlink()
            self.listener = await asyncio.start_unix_server(
                self._connection, path=str(path), limit=MAX_BYTES
            )
            path.chmod(0o660)
            self.guard = lock
        except BaseException:
            lock.close()
            raise
        return self

    async def close(self):
        if self.listener:
            self.listener.close()
            await self.listener.wait_closed()
            for client in list(self.clients):
                client.close()
            self.path.unlink(missing_ok=True)
            self.listener = None
        if self.guard:
            self.guard.close()
            self.guard = None
