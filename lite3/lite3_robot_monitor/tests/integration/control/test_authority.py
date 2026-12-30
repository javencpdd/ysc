"""C01–C04. No sockets or real commands in this suite."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from lite3_contracts.auth import Actor
from lite3_contracts.errors import Problem
from lite3_control.authority import Authority
from lite3_control.audit import Audit
from lite3_control.interlock import Interlock
from lite3_control.protocol import velocity_packets
from lite3_control.transport import MotorOutput
from lite3_control.velocity import ZERO, clamp

ROOT = Path(__file__).resolve().parents[3]
A = Actor("operator", "operator", "session-A", "tabA")
B = Actor("operator", "operator", "session-A", "tabB")
OPS = Actor("maintenance", "ops", "session-M", "tabM")
VIEWER = Actor("viewer", "viewer", "session-V", "tabV")


class MemoryOutput:
    def __init__(self):
        self.packets = []
        self.fail_at = None

    def close(self):
        pass

    def send(self, packet):
        if len(self.packets) == self.fail_at:
            raise OSError("simulated")
        self.packets.append(packet)


class ControlTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.config = json.loads((ROOT / "config/defaults/control.json").read_text())
        self.config["commissioned"] = True
        self.now = 100_000_000_000
        self.seq = 0
        self.wire = MemoryOutput()
        self.interlock().store(False)
        self.start()
        self.addCleanup(lambda: self.unit.close())

    def interlock(self):
        return Interlock(self.dir / "lock.json", "mock")

    def start(self):
        self.unit = Authority(
            self.config.copy(), self.wire, self.interlock(), Audit(self.dir / "audit.db"), lambda: self.now
        )

    def acquire(self):
        data = self.unit.handle(A, {"action": "acquire", "confirm": True})
        self.token = data["generation"]
        self.assertTrue(data["owned"])
        self.assertFalse(data["armed"])

    def send(self, action, actor=A, **extra):
        self.seq += 1
        return self.unit.handle(
            actor,
            {"action": action, "generation": self.token, "issued_ns": self.now, "seq": self.seq, **extra},
        )

    def moving(self):
        self.acquire()
        self.send("arm", confirm=True)
        self.send("velocity", velocity=[0.12, 0.0, 0.0])

    def test_expiry_drops_velocity_and_generation(self):
        self.moving()
        old = self.token
        self.now += 5_000_000_001
        with self.assertRaises(Problem):
            self.send("renew")
        self.assertIsNone(self.unit.lease)
        self.assertEqual(self.unit.velocity, ZERO)
        self.assertEqual(self.wire.packets[-3:], list(velocity_packets(ZERO)))
        self.acquire()
        self.assertNotEqual(old, self.token)
        with self.assertRaises(Problem):
            self.send("velocity", generation=old, velocity=[0.1, 0, 0])
        self.send("arm", confirm=True)
        self.assertEqual(self.unit.velocity, ZERO)
        self.assertEqual(self.wire.packets[-3:], list(velocity_packets(ZERO)))

    def test_independent_expiry_uses_issued_time(self):
        self.moving()
        self.now += 300_000_000
        self.send("renew")
        self.send("velocity", velocity=[0.25, 0.0, 0.0], issued_ns=self.now - 250_000_000)
        self.now += 105_000_000
        self.unit.tick()
        self.assertEqual(self.unit.velocity, ZERO)
        self.assertTrue(self.unit.lease.armed)

    def test_same_account_other_tab_and_observer(self):
        self.moving()
        for actor in (B, OPS, VIEWER):
            for action in ("renew", "acquire", "velocity", "release"):
                with self.subTest(actor=actor, action=action), self.assertRaises(Problem):
                    self.send(action, actor, confirm=True, velocity=[1, 0, 0])
        with self.assertRaises(Problem):
            self.send("stop", VIEWER)
        self.send("disconnect", VIEWER)
        self.assertTrue(self.unit.lease.armed)
        self.send("stop", OPS)
        self.assertIsNone(self.unit.lease)
        self.assertEqual(self.unit.velocity, ZERO)

    def test_time_jumps_and_replayed_commands(self):
        self.moving()
        with patch("time.time", return_value=-1e7):
            self.now += 1_000_000_000
            self.unit.tick()
            self.assertTrue(self.unit.lease.armed)
        for cmd in (
            {"seq": 1},
            {"seq": True},
            {"issued_ns": self.now + 1},
            {"issued_ns": self.now - 500_000_000},
        ):
            with self.assertRaises(Problem):
                self.send("velocity", velocity=[0.1, 0, 0], **cmd)
        self.send("release")
        self.assertFalse(self.unit.status(A)["held"])

    def test_failure_revokes_and_attempts_stop(self):
        self.moving()
        self.wire.fail_at = len(self.wire.packets) + 1
        with self.assertRaises(Problem):
            self.send("velocity", velocity=[0.22, 0, 0])
        self.assertIsNone(self.unit.lease)
        self.assertEqual(self.unit.velocity, ZERO)
        self.assertEqual(self.unit.failed, 4)

    def test_stop_on_tick_failure(self):
        self.moving()
        self.wire.fail_at = len(self.wire.packets)
        self.now += 300_000_000
        with self.assertRaises(Problem):
            self.unit.tick()
        self.assertFalse(self.unit.status(A)["held"])

    def test_mode_status_tracks_packets_sent_before_a_partial_failure(self):
        self.acquire()
        self.send("heartbeat", confirm=True)
        self.send("preset", name="原地模式", confirm=True)
        self.send("preset", name="手动模式", confirm=True)
        # The gait request puts the motion mode on the wire before the speed source.
        self.wire.fail_at = len(self.wire.packets) + 6
        with self.assertRaises(Problem):
            self.send("preset", name="平地低速", confirm=True)
        result = self.unit.status(VIEWER)
        self.assertFalse(result["held"])
        self.assertEqual(result["last_motion_mode_sent"], "移动模式")
        self.assertEqual(result["last_speed_source_sent"], "手动模式")

    def test_latch_survives_restart(self):
        self.moving()
        self.wire.fail_at = len(self.wire.packets)
        result = self.send("estop", OPS)
        self.assertEqual(result["last_stop"]["stop_sent"], 0)
        self.assertIsNone(result["last_stop"]["confirmed"])
        self.assertTrue(result["locked"])
        self.unit.close()
        self.start()
        self.assertTrue(self.unit.lock.locked)
        with self.assertRaises(Problem):
            self.acquire()
        self.send("clear_estop", confirm=True)
        self.assertFalse(self.unit.status(A)["held"])
        self.assertEqual(self.unit.velocity, ZERO)
        log = self.unit.audit.recent()
        self.assertTrue(any(r["action"] == "estop" for r in log))
        self.assertNotIn(self.token, json.dumps(log))

    def test_missing_invalid_wrong_device_fail_closed(self):
        for value in (None, "{", "[]", '{"schema":1,"locked":false,"robot_id":"other"}'):
            self.unit.close()
            path = self.dir / "lock.json"
            if value is None:
                path.unlink()
            else:
                path.write_text(value)
            self.start()
            self.assertTrue(self.unit.lock.locked)
            with self.assertRaises(Problem):
                self.acquire()
            with self.assertRaises(Problem):
                self.unit.handle(A, {"action": "clear_estop", "confirm": True})

    def test_uncommissioned_never_writes(self):
        self.unit.close()
        self.config["commissioned"] = False
        self.start()
        with self.assertRaises(Problem):
            self.acquire()
        self.unit.handle(OPS, {"action": "estop"})
        self.assertEqual(self.wire.packets, [])
        with patch("socket.socket", side_effect=AssertionError("no network")):
            with self.assertRaises(PermissionError):
                MotorOutput("127.0.0.1", 0, False).send(b"test")

    def test_no_unconfirmed_or_arbitrary_presets(self):
        self.moving()
        for name, confirmed in (("回零", False), ("raw", True), ("软急停", True)):
            with self.assertRaises(Problem):
                self.send("preset", name=name, confirm=confirmed)
        self.send("preset", name="停止动作", confirm=True)
        self.assertEqual(self.unit.velocity, ZERO)

    def test_finite_and_limits(self):
        for val in (None, True, 1e100, float("inf"), float("nan")):
            with self.assertRaises(Problem):
                clamp([val, 0, 0], [1, 0.5, 1.5], [False] * 3)
        self.assertEqual(clamp([100, 100, 100], [1, 0.5, 1.5], [False, True, False]), (1, -0.5, 1.5))


if __name__ == "__main__":
    unittest.main()
