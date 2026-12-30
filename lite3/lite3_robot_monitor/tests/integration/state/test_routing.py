import asyncio
import json
from pathlib import Path

import jsonschema
import pytest

from lite3_contracts.config import Runtime
from lite3_contracts.envelope import sample
from lite3_contracts.errors import Problem
from lite3_contracts.snapshot import NS
from lite3_protocol.decode import decode
from lite3_state.service import State

ROOT = Path(__file__).resolve().parents[3]
SCHEMA = json.loads((ROOT / "contracts/state/snapshot.schema.json").read_text())
FIXTURE = json.loads((ROOT / "tests/fixtures/telemetry/samples.json").read_text())
DATA = decode(bytes.fromhex(FIXTURE["0x0901"]))
TOPICS = {
    "imu": "/imu/data",
    "odometry": "/leg_odom2",
    "joints": "/joint_states",
    "status": "/lite3/status",
}
OPS = {"name": "tester", "role": "ops", "session": "1", "tab": "a"}


class Lab:
    def __init__(self, tmp_path, preferred="auto", native=False):
        self.t = 100 * NS
        self.id = 0
        (tmp_path / "state.json").write_text(json.dumps({"preferred": preferred}))
        if native:
            (tmp_path / "publishers.json").write_text('{"native":true,"status_input":"native"}')
        self.rt = Runtime(settings=tmp_path, run=tmp_path / "run")
        self.state = State(self.rt, lambda: self.t)
        self.start = self.t

    def tick(self, seconds):
        self.t += round(seconds * NS)
        self.state.update(self.t)

    def frame(self, version, kind="imu", payload=None, delay=0, epoch="A", **kw):
        self.id += 1
        if version == "sniff":
            topic, values = "0x0901", DATA
        else:
            topic = TOPICS.get(kind, kind)
            values = payload if payload is not None else {kind: DATA[kind]}
        when = self.t - int(delay * NS)
        msg = sample(self.rt.robot, version, epoch, self.id, topic, when, when / NS + 2000, values)
        msg.update(kw)
        return msg

    def push(self, version, *args, start=None, **kw):
        message = self.frame(version, *args, **kw)
        self.state.feed(version, dict(samples=[message], started_ns=start or self.start), self.t)
        return message

    def snap(self):
        data = asyncio.run(self.state.read("snapshot", {}, "local"))
        jsonschema.Draft7Validator(SCHEMA).validate(data)
        return data

    def choose(self, preferred, revision=None, role="ops"):
        return asyncio.run(
            self.state.admin(
                "preference",
                dict(
                    preferred=preferred,
                    revision=revision or self.state.router.revision,
                    actor=dict(OPS, role=role),
                ),
                "local",
            )
        )

    def source(self):
        return self.snap()["source"]["active"]


@pytest.mark.parametrize(
    "preference,first,other", [("auto", "ros2", "ros1"), ("ros2", "ros2", "ros1"), ("ros1", "ros1", "ros2")]
)
def test_failover_stable_recovery_and_manual(tmp_path, preference, first, other):
    lab = Lab(tmp_path, preference)
    lab.push(other)
    assert lab.source() is None
    lab.tick(0.3)
    lab.push(first)
    assert lab.source() == first
    lab.tick(9.9)
    lab.push(other)
    lab.push(first, "status")
    assert lab.source() == first and lab.snap()["fields"]["imu"]["value"] is None
    lab.tick(0.11)
    assert lab.source() == other
    lab.tick(10.1)
    assert lab.source() == "sniff"
    lab.push("sniff")
    assert lab.snap()["fields"]["battery"]["value"] == 63
    for ver, prev in ((other, "sniff"), (first, other)):
        for i in range(3):
            lab.tick(0.1)
            lab.push(ver)
            assert lab.source() == (ver if i == 2 else prev)
        assert lab.snap()["fields"]["battery"]["value"] is None
    rev = lab.state.router.revision
    lab.choose("sniff")
    assert lab.snap()["fields"]["imu"]["value"] is None
    for _ in range(4):
        lab.tick(0.1)
        lab.push(first)
    assert lab.source() == "sniff"
    with pytest.raises(Problem):
        lab.choose(first, revision=rev)
    with pytest.raises(Problem):
        lab.choose(first, role="viewer")
    lab.choose(first)
    assert lab.source() == first


def test_independent_ttls_and_no_synthetic_velocity(tmp_path):
    lab = Lab(tmp_path)
    lab.push("ros2", "imu")
    lab.push("ros2", "odometry")
    lab.push("ros2", "joints", {"joint_angle": [0.3] * 12})
    lab.push("ros2", "status")
    lab.push("ros1", "joints", {"joint_angle": [-1] * 12, "joint_velocity": [7] * 12})
    assert lab.snap()["fields"]["joint_velocity"]["quality"] == "unavailable"
    lab.tick(0.505)
    lab.push("ros2", "imu")
    fields = lab.snap()["fields"]
    assert fields["odometry"]["quality"] == "stale" and fields["odometry"]["value"] is None
    assert fields["imu"]["quality"] == "fresh" and fields["battery"]["value"] == 63
    lab.push("ros2", "joints", {"joint_angle": [0] * 12, "joint_velocity": [0] * 12})
    assert lab.snap()["fields"]["joint_velocity"]["value"] == [0] * 12
    lab.tick(2.5)
    lab.push("ros2")
    assert lab.snap()["fields"]["battery"]["quality"] == "stale"


def test_late_stale_wrong_version_restart_and_reordered(tmp_path):
    lab = Lab(tmp_path)
    lab.push("ros2", "imu")
    lab.push("ros2", "status")
    lab.tick(0.4)
    lab.push("ros2", "imu", seq=1)
    lab.tick(0.2)
    lab.push("ros2", "imu", delay=0.51)
    lab.push("ros2", "imu", producer_id="ros1")
    assert lab.snap()["fields"]["imu"]["quality"] == "stale"
    assert lab.state.candidates["ros2"].invalid == {"order": 1, "stale": 1, "identity": 1}
    before = lab.snap()["source_epoch"]
    lab.push("ros2", "imu", epoch="B", seq=1, start=lab.t, source_stamp=1)
    lab.tick(0.1)
    lab.push("ros2", "status", epoch="A")
    snap = lab.snap()
    assert snap["fields"]["imu"]["quality"] == "fresh"
    assert snap["fields"]["battery"]["value"] is None
    assert snap["source_epoch"] > before
    assert lab.state.candidates["ros2"].invalid["retired"] == 1


def test_startup_grace_and_only_status(tmp_path):
    lab = Lab(tmp_path)
    lab.tick(2.9)
    lab.push("ros1", "status")
    lab.push("ros2", "status")
    assert lab.source() is None
    lab.tick(0.1)
    assert lab.source() == "sniff"
    for _ in range(4):
        lab.tick(0.15)
        lab.push("ros1", "status")
        lab.push("ros2", "status")
    assert lab.source() == "sniff"


def test_native_status_keeps_original_clock_and_identity(tmp_path):
    lab = Lab(tmp_path, native=True)
    lab.push("ros2")
    lab.tick(1)
    payload = {"status": DATA["status"], "upstream": {"epoch": "capture-A", "seq": 8}}
    lab.push("ros2", "/lite3/robot_status", payload, delay=0.9)
    lab.tick(1)
    lab.push("ros2", "/lite3/robot_status", payload)
    assert lab.snap()["fields"]["battery"]["age_ms"] == 1900
    lab.tick(1.15)
    lab.push("ros2")
    assert lab.snap()["fields"]["battery"]["value"] is None
    lab.push("ros2", "status")
    assert lab.state.candidates["ros2"].invalid == {"topic": 1, "duplicate": 1}


def test_raw_history_and_batch_recovery(tmp_path):
    lab = Lab(tmp_path, "sniff")
    assert lab.source() == "sniff"
    packet = lab.frame("sniff")
    lab.state.feed(
        "sniff",
        dict(
            samples=[packet],
            started_ns=lab.start,
            raw=[dict(code="0x0901", data=FIXTURE["0x0901"], seq=1, when=lab.t)],
        ),
        lab.t,
    )
    assert len(lab.state.raw.rows) == 1
    lab.choose("auto")
    assert len(lab.state.raw.rows) == 0
    lab.tick(3.1)
    lab.state.feed(
        "ros1",
        dict(
            samples=[lab.frame("ros1", kind) for kind in ("imu", "odometry", "status")],
            started_ns=lab.start,
        ),
        lab.t,
    )
    assert lab.source() == "sniff" and lab.state.candidates["ros1"].recovery == 1
