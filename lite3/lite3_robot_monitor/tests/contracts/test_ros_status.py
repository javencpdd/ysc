"""R02. One 0x0901 sample must have identical meaning on the legacy six and native topics."""

import io
import json
import math
from pathlib import Path
import sys
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import yaml

from lite3_contracts.config import Runtime
from lite3_contracts.envelope import sample
from lite3_contracts.topics import outputs, subscriptions
from lite3_ipc.framing import encode
from lite3_protocol.decode import decode
from lite3_protocol.status import STATE_KEYS, STATUS_KEYS
from lite3_ros_adapter.publisher import publish_stream
from lite3_ros_adapter.status import from_native
from tools.simulate.telemetry import PACKETS
from tools.generate.ros_messages import render


class Battery:
    POWER_SUPPLY_STATUS_UNKNOWN = 0

    def __init__(self):
        self.header = SimpleNamespace(stamp=SimpleNamespace())


@pytest.mark.parametrize("version", ["ros1", "ros2"])
@pytest.mark.parametrize("native", [True, False])
def test_all_status_topics_exact_payload_and_dedup(tmp_path, monkeypatch, version, native):
    for name, attrs in [
        ("sensor_msgs.msg", dict(BatteryState=Battery)),
        ("std_msgs.msg", dict(Int32=SimpleNamespace, String=SimpleNamespace)),
        ("lite3_msgs.msg", dict(RobotStatus=SimpleNamespace)),
    ]:
        monkeypatch.setitem(sys.modules, name, SimpleNamespace(**attrs))
    rt = Runtime(settings=tmp_path)
    keys = outputs(rt.device, version)
    if not native:
        del keys["robot_status"]
    assert len(keys) == 6 + int(native)
    status = decode(PACKETS["0x0901"])["status"]
    assert set(status) == set(STATUS_KEYS) and len(status) == 19
    tick = time.monotonic_ns()
    stamp = 1760000000.25
    frame = sample(rt.robot, "sniff", "source", 1, "0x0901", tick, stamp, {"status": status})
    events = Mock()
    sent = {}

    def factory(cls, topic):
        return SimpleNamespace(publish=lambda msg: sent.setdefault(topic, []).append(msg))

    stream = io.BytesIO(encode(frame) * 2 + encode({"ping": True}))
    publish_stream(factory, version, rt, keys, stream, events)
    assert [c.args[0] for c in events.send.call_args_list] == ["ready", "sent", "dropped", "pong"]
    assert set(sent) == set(keys.values()) and all(len(v) == 1 for v in sent.values())
    assert json.loads(sent[keys["status"]][0].data) == dict(status, timestamp=stamp)
    for name in STATE_KEYS:
        assert sent[keys[name]][0].data == status[name + "_code"]
    battery = sent[keys["battery_state"]][0]
    assert battery.percentage == pytest.approx(0.63) and math.isnan(battery.current)
    assert battery.power_supply_status == 0
    if native:
        original = sent[keys["robot_status"]][0]
        payload, when, wall = from_native(original, rt.robot, tick + 1000, 3)
        assert when == tick and wall == stamp and payload["status"] == status
        assert payload["upstream"] == {"epoch": "source", "seq": 1}
    cfg = dict(rt.load("publishers"), native=native, status_input="native" if native else "json")
    assert set(subscriptions(rt.device, cfg, version)) & set(keys.values()) == {
        keys["robot_status" if native else "status"]
    }


def test_native_spec_matches_flattened_snapshot_and_no_reserved_semantics():
    spec = yaml.safe_load(
        (Path(__file__).resolve().parents[2] / "contracts/ros/robot_status.yaml").read_text()
    )
    assert {name.split(".")[0] for name in spec["fields"]} == set(STATUS_KEYS)
    assert set(spec["reserved"]) == {
        "is_charging",
        "error_state",
        "task_state",
        "touch_down_and_stair_trot",
    }
    msg = [line.split() for line in render().splitlines() if not line.startswith("#")]
    assert len(msg) == len(spec["metadata"]) + len(spec["fields"])
    assert len({name for kind, name in msg}) == len(msg)
    assert ["uint32", "error_state"] in msg
    assert ["float64", "velocity_body_yaw"] in msg
