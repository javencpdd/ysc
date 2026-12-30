"""A single in-flight operation per connection. Never auto-replay writes."""

import asyncio

from lite3_contracts.errors import Problem
from .framing import MAX_BYTES, decode, encode


class Client:
    def __init__(self, runtime, service, socket_name, timeout=2.0):
        self.path = str(runtime.socket(service, socket_name))
        self.robot = runtime.robot
        self.timeout = timeout
        self.reader = self.writer = None
        self.lock = None

    def close(self):
        if self.writer:
            self.writer.close()
        self.writer = self.reader = None

    async def call(self, op, **payload):
        if self.lock is None:
            self.lock = asyncio.Lock()
        try:
            return await asyncio.wait_for(self._call(op, payload), self.timeout)
        except (OSError, EOFError, ValueError, asyncio.TimeoutError) as exc:
            raise Problem("unavailable", "本地服务暂不可用", 503) from exc

    async def _call(self, op, payload):
        async with self.lock:
            try:
                if not self.writer or self.writer.is_closing() or self.reader.at_eof():
                    self.close()
                    self.reader, self.writer = await asyncio.open_unix_connection(
                        self.path, limit=MAX_BYTES
                    )
                self.writer.write(encode({"v": 2, "robot_id": self.robot, "op": op, "body": payload}))
                await self.writer.drain()
                line = await self.reader.readline()
                if not line:
                    raise EOFError
                result = decode(line)
            except BaseException:
                self.close()
                raise
            if "error" in result:
                err = result["error"]
                raise Problem(err["code"], err["detail"], err["status"])
            return result["data"]
