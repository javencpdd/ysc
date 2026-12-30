import asyncio
import tempfile
import unittest
from pathlib import Path

from lite3_contracts.config import Runtime
from lite3_contracts.errors import Problem
from lite3_ipc.client import Client
from lite3_ipc.framing import decode, encode
from lite3_ipc.server import Server


class SocketTests(unittest.IsolatedAsyncioTestCase):
    def test_bounds(self):
        for packet in (
            b'{"x":NaN}\n',
            b'{"x":1e350}\n',
            b'{"x":1,"x":2}\n',
            b"[]\n",
            b"{}".ljust(65536) + b"\n",
        ):
            with self.assertRaises(Problem):
                decode(packet)
        with self.assertRaises(Problem):
            encode({"x": "x" * 65536})

    async def test_framing_singleton_and_non_replay(self):
        requests = []

        async def handler(op, body, peer):
            requests.append(op)
            if op == "slow":
                await asyncio.sleep(0.1)
            return body

        with tempfile.TemporaryDirectory() as directory:
            rt = Runtime(run=Path(directory), production=False)
            server = Server(rt, "state", "admin", handler, ["gateway"])
            await server.start()
            client = Client(rt, "state", "admin", timeout=0.04)
            try:
                duplicate = Server(rt, "state", "admin", handler, ["gateway"])
                with self.assertRaises(BlockingIOError):
                    await duplicate.start()
                with self.assertRaises(Problem):
                    await client.call("slow")
                self.assertEqual(await client.call("next", x=4), {"x": 4})
                client.robot = "other"
                with self.assertRaises(Problem):
                    await client.call("wrong_robot")
                self.assertEqual(requests, ["slow", "next"])
            finally:
                client.close()
                await server.close()
