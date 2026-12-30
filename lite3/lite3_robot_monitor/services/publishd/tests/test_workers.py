import asyncio
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock, patch
from types import SimpleNamespace

from lite3_contracts.config import Runtime
from lite3_contracts.errors import Problem
from lite3_ipc.framing import encode
from lite3_publishd.supervisor import Supervisor
from lite3_publishd.worker import Worker


class WorkerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.rt = Runtime(settings=Path(tmp.name))
        self.spawn = AsyncMock()
        self.stop = AsyncMock()
        self.check = AsyncMock(return_value=17)
        out = asyncio.StreamReader()
        self.p = SimpleNamespace(pid=123, stdin=Mock(drain=AsyncMock()), stdout=out)
        self.spawn.return_value = self.p
        cmd = patch("lite3_publishd.worker.publisher_command", return_value=([], {}))
        cmd.start()
        self.addCleanup(cmd.stop)
        self.worker = Worker(self.rt, self.rt.load("publishers"), "ros2", self.spawn, self.stop, self.check)

    async def asyncTearDown(self):
        await self.worker.close()

    async def ready(self):
        w = self.worker
        self.p.stdout.feed_data(encode(dict(event="ready", topics=w.topics, mixed=False)))
        await asyncio.gather(*(w.set(True, w.revision) for _ in range(10)))
        for _ in range(100):
            if w.ready:
                break
            await asyncio.sleep(0.002)
        self.assertTrue(w.ready)
        self.assertEqual(self.spawn.call_count, 1)

    async def test_idempotent_and_bounded_stop(self):
        w = self.worker
        rev = w.revision
        await self.ready()
        for seq in range(10):
            w.offer({"seq": seq})
        self.assertEqual(w.replaced, 9)
        with self.assertRaises(Problem):
            await w.set(False, rev)
        await asyncio.wait_for(w.set(False, w.revision), 1)
        self.assertIsNone(w.latest)
        self.assertFalse(w.enabled)
        self.assertTrue(self.stop.called)

    async def test_bad_reply_only_fails_one_worker(self):
        await self.ready()
        w = self.worker
        self.p.stdout.feed_data(encode(dict(event="sent", seq=2, epoch="A")))
        w.offer(dict(seq=1, producer_epoch="A"))
        await asyncio.wait_for(w.task, 1)
        self.assertEqual(w.state, "error")
        self.assertFalse(w.enabled)
        self.assertEqual(w.sent, 0)

    async def test_close_when_ack_and_cancellation_coincide(self):
        w = self.worker
        entered = asyncio.Event()

        async def racing_ack(frame):
            entered.set()
            try:
                await asyncio.sleep(30)
            except asyncio.CancelledError:
                # Reproduce the completed-wait race on the target's Python 3.8.
                return

        w.send = AsyncMock(side_effect=racing_ack)
        await self.ready()
        w.offer(dict(seq=1, producer_epoch="A"))
        await asyncio.wait_for(entered.wait(), 1)
        w.offer(dict(seq=2, producer_epoch="A"))
        await asyncio.wait_for(w.set(False, w.revision), 1)
        self.assertEqual(w.send.await_count, 1)
        self.assertIsNone(w.process)
        self.assertFalse(w.changed.is_set())
        self.assertEqual(w.status()["state"], "off")

    async def test_stalled_confirmation_times_out(self):
        await self.ready()
        self.worker.offer(dict(seq=1, producer_epoch="A"))
        await asyncio.wait_for(self.worker.task, 3)
        self.assertEqual(self.worker.state, "error")
        self.assertFalse(self.worker.ready)

    async def test_closed_pipe(self):
        await self.ready()
        self.p.stdin.write.side_effect = BrokenPipeError
        self.worker.offer(dict(seq=1, producer_epoch="A"))
        await asyncio.wait_for(self.worker.task, 1)
        self.assertEqual(self.worker.state, "error")
        self.assertFalse(self.worker.enabled)

    async def test_missing_master(self):
        self.check.return_value = None
        self.worker.version = "ros1"
        await self.worker.set(True, self.worker.revision)
        await asyncio.sleep(0.01)
        self.assertEqual(self.worker.state, "waiting_master")
        self.assertFalse(self.spawn.called)
        self.assertFalse(any(s["enabled"] for s in Supervisor(self.rt).status().values()))
