import copy
import json
import math
from pathlib import Path
import struct

import jsonschema
import pytest

from lite3_contracts.config import Runtime
from lite3_contracts.envelope import sample, validate, UDP_TOPICS
from lite3_contracts.errors import Problem
from lite3_protocol.decode import decode

BASE = Path(__file__).resolve().parents[2]
PATH = BASE / "tests/fixtures/telemetry"
PACKETS = {k: bytes.fromhex(v) for k, v in json.loads((PATH / "samples.json").read_text()).items()}


def test_v1_golden_all_fields():
    previous = json.loads((PATH / "v1-decoded.json").read_text())
    for axis in ("roll", "pitch", "yaw"):
        previous["0x0901"]["imu"][axis] = math.radians(previous["0x0901"]["imu"][axis])
    assert {k: decode(v) for k, v in PACKETS.items()} == previous


@pytest.mark.parametrize("key", PACKETS)
def test_strict_wire(key):
    packet = PACKETS[key]
    schema = json.loads((BASE / "contracts/ipc/envelope.schema.json").read_text())
    frame = sample("mock", "sniff", "a", 1, key, 990, None, decode(packet))
    validate(frame, "mock", "sniff", UDP_TOPICS, 1000)
    jsonschema.Draft7Validator(schema).validate(frame)
    for wrong in (
        packet[:-1],
        packet + b"\0",
        packet[:4] + bytes(8) + packet[12:],
        bytes(4) + packet[4:],
        packet[:-8] + struct.pack("<d", math.nan),
    ):
        with pytest.raises(ValueError):
            decode(wrong)
    for field, value in (
        ("robot_id", "other"),
        ("seq", True),
        ("source_stamp", float("inf")),
        ("producer_id", "ros1"),
        ("received_mono_ns", 2000),
        ("topic", "unexpected"),
        ("producer_epoch", ""),
        ("schema_version", 1),
    ):
        with pytest.raises(Problem):
            validate(dict(frame, **{field: value}), "mock", "sniff", UDP_TOPICS, 1000)
    bad = copy.deepcopy(frame)
    bad["payload"]["command"] = 1
    with pytest.raises(Problem):
        validate(bad, "mock", "sniff", UDP_TOPICS, 1000)


def test_telemetry_only_status_and_config(tmp_path):
    status = decode(PACKETS["0x0901"])["status"]
    message = sample("mock", "ros2", "epoch", 1, "/lite3/status", 990, 123, {"status": status})
    validate(message, "mock", "ros2", {"/lite3/status": "status"}, 1000)
    for k, v in (
        ("battery", True),
        ("is_charging", 1),
        ("motion_state", "非法"),
        ("imu", {}),
        ("basic_state_code", False),
        ("battery", 101),
        ("velocity_body", {"x": 0.1}),
    ):
        bad = copy.deepcopy(message)
        bad["payload"]["status"][k] = v
        with pytest.raises(Problem):
            validate(bad, "mock", "ros2", {"/lite3/status": "status"}, 1000)
    runtime = Runtime(settings=tmp_path)
    for cfg in (BASE / "config/defaults").glob("*.json"):
        runtime.load(cfg.stem)
    for config in (
        '{"typo":0}',
        '{"main_ttl":2,"stale_seconds":1}',
        '{"main_ttl":0.4,"main_ttl":0.3}',
        '{"main_ttl":NaN}',
    ):
        (tmp_path / "state.json").write_text(config)
        with pytest.raises((ValueError, jsonschema.ValidationError)):
            runtime.load("state")
