from types import SimpleNamespace as Obj
import json
import math
from pathlib import Path
import pytest

from lite3_contracts.envelope import sample
from lite3_ros_adapter.sensors import imu, joints, rpy
from lite3_ros_adapter.status import from_legacy, legacy, to_native, from_native, battery_message


STATUS = json.loads(
    (Path(__file__).resolve().parents[3] / "tests/fixtures/telemetry/v1-decoded.json").read_text()
)["0x0901"]["status"]


def test_legacy_status_and_original_age():
    payload = legacy(STATUS, 100.0)
    assert len(json.loads(payload)) == 20
    assert from_legacy(payload, 1234567890, 100.25, 3.0) == ({"status": STATUS}, 984567890, 100.0)
    for invalid in (
        payload.replace('"battery"', '"imu":{},"battery"'),
        payload[:-1] + ',"battery":10}',
        "{}",
    ):
        with pytest.raises(ValueError):
            from_legacy(invalid, 10, 100.25, 3.0)
    for clock in (103.0, 99.0, 3e5):
        with pytest.raises(ValueError):
            from_legacy(payload, 10, clock, 3.0)


@pytest.mark.parametrize("version", ["ros1", "ros2"])
@pytest.mark.parametrize("reserved", [True, False])
def test_battery_does_not_infer_charging_from_reserved_byte(version, reserved):
    class Battery:
        POWER_SUPPLY_STATUS_UNKNOWN = 0

        def __init__(self):
            self.header = Obj(stamp=Obj())

    data = dict(STATUS, is_charging=reserved)
    result = battery_message(Battery, data, 20.25, version)
    assert result.percentage == pytest.approx(0.63)
    assert result.power_supply_status == Battery.POWER_SUPPLY_STATUS_UNKNOWN
    assert math.isnan(result.current) and math.isnan(result.voltage)
    assert json.loads(legacy(data, 20.25))["is_charging"] is reserved


def test_native_roundtrip_and_age():
    frame = sample("robot", "sniff", "collector", 37, "0x0901", 111, 100.0, {"status": STATUS})
    message = to_native(Obj, frame)
    assert from_native(message, "robot", 125, 3) == (
        {"status": STATUS, "upstream": {"epoch": "collector", "seq": 37}},
        111,
        100.0,
    )
    for robot, t in (("robot", 112 + 3 * 10**9), ("robot", 100), ("other", 125)):
        with pytest.raises(ValueError):
            from_native(message, robot, t, 3)


def test_units_joint_order_and_missing_values():
    q = Obj(x=0.0, y=0.0, z=0.5, w=0.5)
    zero = Obj(x=0.0, y=0.0, z=0.0, w=0.0)
    msg = Obj(orientation=q, linear_acceleration=zero, angular_velocity=zero)
    assert abs(imu(msg)["imu"]["yaw"] - math.pi / 2) < 1e-9
    with pytest.raises(ValueError):
        rpy(zero)
    names = [leg + x for leg in ("LF", "RF", "LB", "RB") for x in ("_Joint", "_Joint_1", "_Joint_2")]
    joint = Obj(name=names[::-1], position=list(range(12)), velocity=[])
    assert joints(joint) == {"joint_angle": list(reversed(range(12)))}
    joint.velocity = [0.0] * 12
    assert joints(joint)["joint_velocity"] == [0.0] * 12
    joint.name[-1] = joint.name[0]
    with pytest.raises(ValueError):
        joints(joint)
