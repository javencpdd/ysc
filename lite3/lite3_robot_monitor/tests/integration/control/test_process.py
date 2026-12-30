"""Exercise process death with an uncommissioned service and no network transport."""

import asyncio
import os
import sys
import tempfile
import unittest
from pathlib import Path

from lite3_contracts.config import Runtime
from lite3_contracts.errors import Problem
from lite3_ipc.client import Client


class ControlProcessTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.settings = dict(
            LITE3_CONFIG_DIR=str(self.root / "conf"),
            LITE3_RUN_DIR=str(self.root / "run"),
            LITE3_DATA_DIR=str(self.root / "data"),
            LITE3_PRODUCTION="0",
        )
        self.actor = dict(name="test", role="operator", session="test", tab="A")
        self.runtime = Runtime(run=self.root / "run", settings=self.root / "conf")
        self.client = Client(self.runtime, "control", "command", timeout=0.4)
        self.process = None
        await self.start()

    async def start(self):
        self.process = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "lite3_control", env={**os.environ, **self.settings}
        )
        for attempt in range(150):
            if self.process.returncode is not None:
                self.fail("control exited unexpectedly")
            try:
                await self.client.call("status", actor=self.actor)
                return
            except Problem:
                await asyncio.sleep(0.05)
        self.fail("control did not start")

    async def asyncTearDown(self):
        self.client.close()
        if self.process and self.process.returncode is None:
            self.process.terminate()
            await asyncio.wait_for(self.process.wait(), 4)

    async def test_kill_restart_and_lock(self):
        initial = await self.client.call("status", actor=self.actor)
        self.assertFalse(initial["commissioned"])
        self.assertTrue(initial["locked"])
        self.assertFalse(initial["interlock_valid"])
        with self.assertRaises(Problem):
            await self.client.call("acquire", actor=self.actor, command={"confirm": True})
        stopped = await self.client.call("estop", actor=self.actor)
        self.assertTrue(stopped["last_stop"]["persisted"])
        self.assertIsNone(stopped["last_stop"]["confirmed"])
        self.assertEqual(stopped["sent"], 0)
        self.process.kill()
        await self.process.wait()
        await self.start()
        restarted = await self.client.call("status", actor=self.actor)
        self.assertTrue(restarted["locked"] and restarted["interlock_valid"])
        self.assertFalse(restarted["held"] or restarted["armed"] or restarted["sent"])
        log = await self.client.call("audit", actor=self.actor)
        self.assertEqual([entry["action"] for entry in log], ["estop", "denied"])
        with self.assertRaises(Problem):
            await self.client.call("clear_estop", actor=self.actor, command={"confirm": True})
