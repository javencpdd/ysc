"""Exercise the production control policy with a loopback-only UDP receipt."""

import json
from pathlib import Path
import socket

import pytest

from lite3_contracts.auth import Actor
from lite3_contracts.config import Runtime
from lite3_contracts.envelope import sample
from lite3_contracts.errors import Problem
from lite3_control.audit import Audit
from lite3_control.authority import (
    Authority,
    GESTURE_REST_SETTLE,
    MOONWALK_STOP_SETTLE,
    SITTING_SETTLE,
    VELOCITY_PERIOD,
)
from lite3_control.feedback import Feedback
from lite3_control.interlock import Interlock
from lite3_control.protocol import BY_NAME, HEARTBEAT, SOFT_STOP, preset_packets, velocity_packets
from lite3_control.transport import MotorOutput
from lite3_control.velocity import ZERO
from lite3_protocol.decode import decode


USER = Actor("operator", "operator", "session", "motion-tab")


def snapshot(now, epoch=1, age=0, pose=6, gait=0, action=0):
    return {
        "mono_ns": now,
        "robot_id": "loop",
        "instance_id": "test",
        "source_epoch": epoch,
        "source": {"active": "ros2"},
        "fields": {
            k: {"value": value, "age_ms": age, "quality": "fresh"}
            for k, value in (
                ("imu", {"roll": 0}),
                ("joint_angle", [0.0] * 12),
                ("basic_state_code", pose),
                ("gait_state_code", gait),
                ("motion_state_code", action),
            )
        },
    }


def test_production_motion_gates_and_stop(tmp_path):
    settings = dict(Runtime(settings=tmp_path).load("control"), commissioned=True)
    now = 1_000_000_000
    feedback = Feedback("loop")
    latch = Interlock(tmp_path / "lock.json", "loop")
    latch.store(True)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as receiver:
        receiver.bind(("127.0.0.1", 0))
        receiver.setblocking(False)
        authority = Authority(
            settings,
            MotorOutput(*receiver.getsockname(), True),
            latch,
            Audit(tmp_path / "audit.db"),
            lambda: now,
            feedback,
        )

        def drain():
            result = []
            while True:
                try:
                    result.append(receiver.recv(256))
                except BlockingIOError:
                    return result

        def command(action, **args):
            return authority.handle(USER, dict(action=action, **args))

        try:
            assert drain() == []
            command("clear_estop", confirm=True)
            with pytest.raises(Problem, match="遥测"):
                command("acquire", confirm=True)
            feedback.update(snapshot(now, action=1), now)
            with pytest.raises(Problem, match="停止"):
                command("acquire", confirm=True)
            feedback.update(snapshot(now, pose=1), now)
            assert authority.status(USER)["acquire_ready"]
            token = command("acquire", confirm=True)["generation"]
            assert drain() == []
            seq = 0

            def drive(action, **args):
                nonlocal seq
                seq += 1
                return command(action, generation=token, seq=seq, issued_ns=now, **args)

            assert drive("heartbeat", confirm=True)["heartbeat_active"]
            assert drain() == [HEARTBEAT]
            with pytest.raises(Problem, match="静止站立力控"):
                drive("preset", name="平地中速", confirm=True)
            with pytest.raises(Problem, match="静止站立力控"):
                drive("arm", confirm=True)
            with pytest.raises(Problem, match="无法执行"):
                drive("initialize", confirm=True)
            with pytest.raises(Problem, match="现场确认"):
                drive("home", confirm=False)
            assert drain() == []
            progress = drive("home", confirm=True)
            assert progress["initializing"] == "home" and not progress["velocity_ready"]
            assert not latch.locked and Interlock(latch.path, "loop").locked
            assert drain() == list(preset_packets(BY_NAME["回零"]))
            with pytest.raises(Problem, match="无法执行"):
                drive("home", confirm=True)
            assert drain() == []

            now += 100_000_000
            feedback.update(snapshot(now, pose=17), now)
            authority.tick()
            assert not authority.status(USER)["stand_ready"]
            now += 100_000_000
            feedback.update(snapshot(now, pose=1), now)
            authority.tick()
            assert authority.status(USER)["stand_ready"] and drain() == []
            assert not Interlock(latch.path, "loop").locked
            assert drive("stand", confirm=True)["initializing"] == "stand"
            assert drain() == list(preset_packets(BY_NAME["起立/趴下"]))
            now += 100_000_000
            feedback.update(snapshot(now, pose=5), now)
            with pytest.raises(Problem, match="静止站立力控"):
                drive("arm", confirm=True)
            assert drain() == [HEARTBEAT]
            now += 100_000_000
            feedback.update(snapshot(now), now)
            authority.tick()
            ready = authority.status(USER)
            assert ready["feedback_ready"] and not ready["initializing"] and not ready["velocity_ready"]
            assert drain() == []

            drive("arm", confirm=True)
            assert drain() == [HEARTBEAT, *velocity_packets(ZERO)]
            with pytest.raises(Problem, match="自主模式"):
                drive("velocity", velocity=[0.1, 0, 0])
            with pytest.raises(Problem, match="无法执行该动作"):
                drive("preset", name="向前跳", confirm=True)
            assert drain() == []
            for mode in ("原地模式", "移动模式", "手动模式"):
                assert not drive("preset", name=mode, confirm=True)["velocity_ready"]
                assert drain() == list(velocity_packets(ZERO) + preset_packets(BY_NAME[mode]))
            assert "扭身体" not in {preset["name"] for preset in command("presets")}
            with pytest.raises(Problem, match="已暂停") as rejected:
                drive("preset", name="扭身体", confirm=True)
            assert rejected.value.status == 403 and rejected.value.code == "preset_unverified"
            after = authority.status(USER)
            assert after["owned"] and after["heartbeat_active"] and not after["locked"]
            assert after["performing"] is None and drain() == []
            drive("preset", name="自主模式", confirm=True)
            assert drain()[:3] == list(velocity_packets(ZERO))
            drive("velocity", velocity=[0.1, 0, 0])
            expect_motion = list(velocity_packets((0.1, 0.0, 0.0)))
            assert drain() == expect_motion
            now += VELOCITY_PERIOD
            authority.tick()
            assert drain() == expect_motion
            now += 501_000_000
            authority.tick()
            assert drain() == list(velocity_packets(ZERO)) * 3
            assert not authority.status(USER)["owned"]

            feedback.update(snapshot(now, epoch=2), now)
            with pytest.raises(Problem, match="申请控制权"):
                drive("velocity", velocity=[0.1, 0, 0])
            assert command("acquire", confirm=True)["generation"] != token
            stop = command("estop")["last_stop"]
            assert stop["persisted"] and stop["confirmed"] is None
            assert drain()[-2:] == [SOFT_STOP, SOFT_STOP]

            command("clear_estop", confirm=True)
            feedback.update(snapshot(now, epoch=2, pose=98), now)
            token = command("acquire", confirm=True)["generation"]
            seq = 0
            drive("heartbeat", confirm=True)
            drive("initialize", confirm=True)
            assert drain() == [HEARTBEAT, *preset_packets(BY_NAME["起立/趴下"])]
            now += 100_000_000
            feedback.update(snapshot(now, epoch=3, pose=17), now)
            authority.tick()
            interrupted = authority.status(USER)
            assert not interrupted["held"] and interrupted["locked"]
            assert "来源切换" in interrupted["last_reason"]
            assert interrupted["last_stop"]["zero_sent"] == 0
            assert drain() == [SOFT_STOP, SOFT_STOP]
        finally:
            authority.close()


@pytest.mark.parametrize("stopped_at", [1, 6])
def test_initial_stand_follows_firmware_feedback(tmp_path, stopped_at):
    settings = dict(Runtime(settings=tmp_path).load("control"), commissioned=True)
    now = 1_000_000_000
    feedback = Feedback("loop")
    latch = Interlock(tmp_path / "lock.json", "loop")
    latch.store(False)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as receiver:
        receiver.bind(("127.0.0.1", 0))
        receiver.settimeout(0.1)
        authority = Authority(
            settings,
            MotorOutput(*receiver.getsockname(), True),
            latch,
            Audit(tmp_path / "audit.db"),
            lambda: now,
            feedback,
        )
        try:
            feedback.update(snapshot(now, pose=98), now)
            grant = authority.handle(USER, {"action": "acquire", "confirm": True})
            assert not grant["initialize_ready"] and not grant["stand_ready"] and not grant["home_ready"]
            assert grant["sent"] == grant["heartbeat_sent"] == 0 and not grant["heartbeat_active"]
            lease = dict(generation=grant["generation"], issued_ns=now)
            heartbeat = authority.handle(USER, dict(lease, action="heartbeat", confirm=True, seq=1))
            assert heartbeat["initialize_ready"] and heartbeat["heartbeat_active"]
            assert receiver.recv(256) == HEARTBEAT
            for seq, action in enumerate(("home", "stand"), 2):
                with pytest.raises(Problem, match="无法执行"):
                    authority.handle(USER, dict(lease, action=action, confirm=True, seq=seq))
            with pytest.raises(Problem, match="现场确认"):
                authority.handle(USER, dict(lease, action="initialize", confirm=False, seq=4))
            progress = authority.handle(USER, dict(lease, action="initialize", confirm=True, seq=5))
            assert progress["initializing"] == "initialize" and not progress["velocity_ready"]
            assert progress["heartbeat_active"] and progress["heartbeat_sent"] == 1
            assert receiver.recv(256) == preset_packets(BY_NAME["起立/趴下"])[0]
            assert Interlock(latch.path, "loop").locked

            for pose in (9, 17, 1):
                now += 100_000_000
                feedback.update(snapshot(now, pose=pose), now)
                authority.tick()
                assert authority.status(USER)["initializing"] == "initialize"
            if stopped_at == 6:
                now += 100_000_000
                feedback.update(snapshot(now, pose=5), now)
                authority.tick()
                now += 100_000_000
                feedback.update(snapshot(now), now)
                authority.tick()
            else:
                for _ in range(SITTING_SETTLE // 100_000_000):
                    now += 100_000_000
                    feedback.update(snapshot(now, pose=1), now)
                    authority.tick()
            ready = authority.status(USER)
            assert ready["initializing"] is None and not ready["velocity_ready"]
            assert ready["stand_ready"] == (stopped_at == 1)
            assert ready["feedback_ready"] == (stopped_at == 6)
            assert ready["heartbeat_sent"] > 1
            assert ready["sent"] == ready["heartbeat_sent"] + 1
            assert not Interlock(latch.path, "loop").locked
            if stopped_at == 6:
                assert ready["sit_ready"] and set(ready["gestures_ready"]) == {"扭身跳", "太空步"}
                sit = authority.handle(USER, dict(lease, action="sit", confirm=True, seq=6, issued_ns=now))
                assert sit["initializing"] == "sit"
                for pose in (7, 1):
                    now += 100_000_000
                    feedback.update(snapshot(now, pose=pose), now)
                    authority.tick()
                assert authority.status(USER)["initializing"] is None
            assert set(authority.status(USER)["gestures_ready"]) == {"打招呼", "向前跳"}
            greet = authority.handle(
                USER, dict(lease, action="preset", name="打招呼", confirm=True, seq=7, issued_ns=now)
            )
            assert greet["performing"] == "打招呼" and not greet["velocity_ready"]
            for pose in (20, 1, 1):
                now += GESTURE_REST_SETTLE
                feedback.update(snapshot(now, pose=pose), now)
                authority.tick()
            assert authority.status(USER)["last_reason"] == "打招呼完成"
        finally:
            authority.close()


def test_feedback_binds_source_and_freshness():
    now = 1_000_000_000
    feedback = Feedback("loop")
    for invalid in (snapshot(now, age=500), snapshot(now, pose=8), snapshot(now + 1)):
        feedback.update(invalid, now)
        assert not feedback.ready(now)
    feedback.update(snapshot(now, epoch=4, age=300, gait=2), now)
    assert feedback.ready(now) and feedback.gait == 2
    assert feedback.epoch == ("test", 4)
    assert not feedback.ready(now + 200_000_000)
    assert "超过有效期" in feedback.stale_reason()
    feedback.update(snapshot(now, pose=98), now)
    assert feedback.can_acquire(now) and not feedback.ready(now)


class RecordedOutput:
    def __init__(self):
        self.packets = []

    def send(self, packet):
        self.packets.append(packet)

    def close(self):
        pass


@pytest.mark.parametrize("with_feedback", [False, True])
def test_paused_gestures_are_listed_as_disabled_and_rejected(tmp_path, with_feedback):
    settings = dict(Runtime(settings=tmp_path).load("control"), commissioned=True)
    now = 1_000_000_000
    latch = Interlock(tmp_path / "lock.json", "loop")
    latch.store(False)
    output = RecordedOutput()
    feedback = Feedback("loop") if with_feedback else None
    if feedback is not None:
        feedback.update(snapshot(now, pose=1), now)
    authority = Authority(settings, output, latch, Audit(tmp_path / "audit.db"), lambda: now, feedback)
    try:
        grant = authority.handle(USER, {"action": "acquire", "confirm": True})
        envelope = {"generation": grant["generation"], "issued_ns": now, "confirm": True}
        action = "heartbeat" if with_feedback else "arm"
        state = authority.handle(USER, dict(envelope, action=action, seq=1))
        output.packets.clear()
        presets = {item["name"]: item for item in authority.handle(USER, {"action": "presets"})}
        assert "扭身体" not in presets
        assert "disabled_reason" not in presets["扭身跳"]
        for name in ("翻身", "后空翻"):
            assert "超时" in presets[name]["disabled_reason"]
            assert name not in state["gestures_ready"]
        for seq, name in enumerate(("扭身体", "翻身", "后空翻"), start=2):
            with pytest.raises(Problem, match=name + "已暂停") as rejected:
                authority.handle(USER, dict(envelope, action="preset", seq=seq, name=name))
            assert rejected.value.status == 403 and rejected.value.code == "preset_unverified"
        assert output.packets == []
        assert authority.status(USER)["owned"]
    finally:
        authority.close()


@pytest.mark.parametrize("case", ["stand", "sit", "early", "timeout", "fault", "wrong_gait", "moving"])
def test_greeting_exit_requires_observed_wave_and_stable_feedback(tmp_path, case):
    settings = dict(Runtime(settings=tmp_path).load("control"), commissioned=True)
    now = 1_000_000_000
    feedback = Feedback("loop")
    latch = Interlock(tmp_path / "lock.json", "loop")
    latch.store(False)
    output = RecordedOutput()
    audit = Audit(tmp_path / "audit.db")
    authority = Authority(settings, output, latch, audit, lambda: now, feedback)

    def sample_pose(pose, delay=100, **fields):
        nonlocal now
        now += delay * 1_000_000
        feedback.update(snapshot(now, pose=pose, **fields), now)
        authority.tick()
        return authority.status(USER)

    try:
        feedback.update(snapshot(now, pose=1), now)
        grant = authority.handle(USER, {"action": "acquire", "confirm": True})
        envelope = {"generation": grant["generation"], "issued_ns": now, "confirm": True}
        authority.handle(USER, dict(envelope, action="heartbeat", seq=1))
        authority.handle(USER, dict(envelope, action="preset", seq=2, name="打招呼"))
        if case != "early":
            sample_pose(20)
        state = sample_pose(25, gait=int(case == "wrong_gait"), action=int(case == "moving"))
        if case in ("stand", "sit"):
            assert state["performing"] == "打招呼" and not state["velocity_ready"]
            for pose in (25, 6, 4, 5):
                assert sample_pose(pose)["heartbeat_active"]
            final = 6 if case == "stand" else 1
            assert sample_pose(final)["performing"] == "打招呼"
            now += GESTURE_REST_SETTLE
            authority.tick()
            assert authority.status(USER)["performing"] == "打招呼"
            state = sample_pose(final, 0)
            assert state["last_reason"] == "打招呼完成" and state["owned"]
            assert SOFT_STOP not in output.packets
            assert sum(row["action"] == "greeting_feedback" for row in audit.recent()) == 1
            return
        if case == "timeout":
            for seq in range(3, 13):
                state = sample_pose(25, 300)
                if seq < 12:
                    assert state["performing"] == "打招呼"
                    authority.handle(USER, dict(envelope, action="renew", seq=seq, issued_ns=now))
        if case == "fault":
            state = sample_pose(8)
        assert state["locked"] and not state["held"]
        assert output.packets[-2:] == [SOFT_STOP, SOFT_STOP]
        assert audit.recent()[0]["gesture"] == "打招呼"
    finally:
        authority.close()
        audit.close()


def test_unexpected_greeting_feedback_records_expected_and_received_state(tmp_path):
    settings = dict(Runtime(settings=tmp_path).load("control"), commissioned=True)
    now = 1_000_000_000
    feedback = Feedback("loop")
    latch = Interlock(tmp_path / "lock.json", "loop")
    latch.store(False)
    output = RecordedOutput()
    audit = Audit(tmp_path / "audit.db")
    authority = Authority(settings, output, latch, audit, lambda: now, feedback)
    try:
        feedback.update(snapshot(now, pose=1), now)
        grant = authority.handle(USER, {"action": "acquire", "confirm": True})
        envelope = {"generation": grant["generation"], "issued_ns": now, "confirm": True}
        authority.handle(USER, dict(envelope, action="heartbeat", seq=1))
        started = authority.handle(USER, dict(envelope, action="preset", seq=2, name="打招呼"))
        assert started["performing"] == "打招呼"
        preset = BY_NAME["打招呼"]
        request = audit.recent()[0]
        assert request["code"] == hex(preset.code)
        assert request["packets"] == [packet.hex() for packet in preset_packets(preset)]

        now += 100_000_000
        feedback.update(snapshot(now, pose=6, action=4), now)
        authority.tick()
        stopped = authority.status(USER)
        assert stopped["locked"] and not stopped["held"]
        assert output.packets[-2:] == [SOFT_STOP, SOFT_STOP]
        incident = audit.recent()[0]
        assert incident["gesture"] == "打招呼"
        assert (incident["pose_code"], incident["motion_code"]) == (6, 4)
        assert (incident["expected_pose_code"], incident["expected_motion_code"]) == (20, 0)
    finally:
        authority.close()


@pytest.mark.parametrize(
    "name,origin,executing,rest,code",
    [
        ("向前跳", 1, (1, 11), 1, 0x2101050B),
        ("扭身跳", 6, (6, 4), 6, 0x2101020D),
    ],
)
def test_finite_gesture_must_start_before_rest_counts_as_completion(tmp_path, name, origin, executing, rest, code):
    settings = dict(Runtime(settings=tmp_path).load("control"), commissioned=True)
    now = 1_000_000_000
    feedback = Feedback("loop")
    latch = Interlock(tmp_path / "lock.json", "loop")
    latch.store(False)
    output = RecordedOutput()
    authority = Authority(settings, output, latch, Audit(tmp_path / "audit.db"), lambda: now, feedback)
    try:
        feedback.update(snapshot(now, pose=origin), now)
        grant = authority.handle(USER, {"action": "acquire", "confirm": True})
        envelope = {"generation": grant["generation"], "issued_ns": now, "confirm": True}
        assert name not in grant["gestures_ready"]
        with pytest.raises(Problem, match="无法执行该动作"):
            authority.handle(USER, dict(envelope, action="preset", seq=1, name=name))
        assert output.packets == []
        assert name in authority.handle(USER, dict(envelope, action="heartbeat", seq=2))["gestures_ready"]
        started = authority.handle(USER, dict(envelope, action="preset", seq=3, name=name))
        assert started["performing"] == name and not started["velocity_ready"]
        assert output.packets == [HEARTBEAT, code.to_bytes(4, "little") + bytes(8)]

        for pose, action in ((origin, 0), executing):
            now += 20_000_000
            feedback.update(snapshot(now, pose=pose, action=action), now)
            authority.tick()
            assert authority.status(USER)["performing"] == name
        now += 20_000_000
        feedback.update(snapshot(now, pose=rest), now)
        authority.tick()
        completed = authority.status(USER)
        assert completed["performing"] is None and completed["last_reason"] == name + "完成"
        assert completed["owned"] and completed["heartbeat_active"] and not completed["velocity_ready"]
    finally:
        authority.close()


@pytest.mark.parametrize("running,final_pose", [(False, 6), (True, 6), (True, 8), (True, 22)])
def test_moonwalk_stop_waits_for_rest_and_retains_fault_protection(tmp_path, running, final_pose):
    settings = dict(Runtime(settings=tmp_path).load("control"), commissioned=True)
    now = 1_000_000_000
    feedback = Feedback("loop")
    latch = Interlock(tmp_path / "lock.json", "loop")
    latch.store(False)
    output = RecordedOutput()
    authority = Authority(settings, output, latch, Audit(tmp_path / "audit.db"), lambda: now, feedback)
    try:
        feedback.update(snapshot(now, gait=4), now)
        grant = authority.handle(USER, {"action": "acquire", "confirm": True})

        def command(seq, action, **fields):
            return authority.handle(USER, dict(action=action, generation=grant["generation"], issued_ns=now,
                                               seq=seq, confirm=True, **fields))

        command(1, "heartbeat")
        assert command(2, "preset", name="停止动作")["performing"] is None
        command(3, "preset", name="太空步")
        assert output.packets == [HEARTBEAT, (0x2101030C).to_bytes(4, "little") + bytes(8)]
        now += 20_000_000
        feedback.update(snapshot(now, gait=12 if running else 4, action=int(running)), now)
        authority.tick()
        assert authority.lease.transition.observed == running
        assert command(4, "preset", name="停止动作")["performing"] == "太空步"
        assert command(5, "preset", name="停止动作")["performing"] == "太空步"
        code = (0x21010C0B).to_bytes(4, "little")
        assert output.packets[2:] == [code + bytes(8), code + (1).to_bytes(4, "little") + bytes(4)]
        if running:
            transition = [(6, 12, 0), (6, 0, 1), (22, 0, 0)]
            if final_pose != 22:
                # The firmware may report momentary standing before recovering through a squat.
                transition.extend((pose, 0, 0) for pose in (6, 1, 4, 5))
            for pose, gait, motion in transition:
                now += 20_000_000
                feedback.update(snapshot(now, pose=pose, gait=gait, action=motion), now)
                authority.tick()
                settling = authority.status(USER)
                assert settling["performing"] == "太空步" and not settling["locked"]
                assert settling["owned"] and settling["heartbeat_active"] and not settling["velocity_ready"]
            assert output.packets[2:] == [code + bytes(8), code + (1).to_bytes(4, "little") + bytes(4)]
        if final_pose == 22:
            now += MOONWALK_STOP_SETTLE // 2
            feedback.update(snapshot(now, pose=22, gait=0), now)
            authority.tick()
            assert authority.status(USER)["performing"] == "太空步"
            now += MOONWALK_STOP_SETTLE // 2
        else:
            now += 20_000_000
        feedback.update(snapshot(now, pose=final_pose, gait=0), now)
        authority.tick()
        if final_pose == 6:
            assert authority.status(USER)["performing"] == "太空步"
            now += GESTURE_REST_SETTLE
            authority.tick()
            assert authority.status(USER)["performing"] == "太空步"
            feedback.update(snapshot(now, pose=6, gait=0), now)
            authority.tick()
        stopped = authority.status(USER)
        assert stopped["performing"] is None and not stopped["velocity_ready"]
        if final_pose in (8, 22):
            assert stopped["locked"] and not stopped["owned"]
            assert output.packets[-2:] == [SOFT_STOP, SOFT_STOP]
        else:
            assert stopped["last_reason"] == "太空步已停止"
            assert stopped["owned"] and stopped["heartbeat_active"] and not stopped["locked"]
            assert SOFT_STOP not in output.packets
    finally:
        authority.close()


@pytest.mark.parametrize("unexpected_pose", [22, 5])
def test_moonwalk_recovery_pose_without_explicit_stop_still_protects(tmp_path, unexpected_pose):
    settings = dict(Runtime(settings=tmp_path).load("control"), commissioned=True)
    now = 1_000_000_000
    feedback = Feedback("loop")
    latch = Interlock(tmp_path / "lock.json", "loop")
    latch.store(False)
    output = RecordedOutput()
    authority = Authority(settings, output, latch, Audit(tmp_path / "audit.db"), lambda: now, feedback)
    try:
        feedback.update(snapshot(now), now)
        grant = authority.handle(USER, {"action": "acquire", "confirm": True})
        envelope = {"generation": grant["generation"], "issued_ns": now, "confirm": True}
        authority.handle(USER, dict(envelope, action="heartbeat", seq=1))
        authority.handle(USER, dict(envelope, action="preset", seq=2, name="太空步"))
        now += 20_000_000
        feedback.update(snapshot(now, gait=12, action=1), now)
        authority.tick()
        assert authority.lease.transition.observed
        now += 20_000_000
        feedback.update(snapshot(now, pose=unexpected_pose), now)
        authority.tick()
        assert authority.status(USER)["locked"]
        assert output.packets[-2:] == [SOFT_STOP, SOFT_STOP]
    finally:
        authority.close()


@pytest.mark.parametrize("exit_action", ["release", "expire", "stop", "feedback_loss"])
def test_sit_finishes_after_ordinary_release_but_still_allows_stop(tmp_path, exit_action):
    settings = dict(Runtime(settings=tmp_path).load("control"), commissioned=True)
    now = 1_000_000_000
    feedback = Feedback("loop")
    latch = Interlock(tmp_path / "lock.json", "loop")
    latch.store(False)
    output = RecordedOutput()
    authority = Authority(settings, output, latch, Audit(tmp_path / "audit.db"), lambda: now, feedback)
    try:
        feedback.update(snapshot(now), now)
        grant = authority.handle(USER, {"action": "acquire", "confirm": True})
        envelope = {"generation": grant["generation"], "issued_ns": now, "confirm": True}
        authority.handle(USER, dict(envelope, action="heartbeat", seq=1))
        assert authority.handle(USER, dict(envelope, action="sit", seq=2))["initializing"] == "sit"
        assert Interlock(latch.path, "loop").locked
        if exit_action == "expire":
            now = authority.lease.expires
            feedback.update(snapshot(now, pose=7), now)
            authority.tick()
        else:
            action = "stop" if exit_action == "stop" else "release"
            authority.handle(USER, dict(envelope, action=action, seq=3))
        if exit_action == "feedback_loss":
            now += 501_000_000
            authority.tick()
        state = authority.status(USER)
        assert not state["owned"]
        if exit_action in ("stop", "feedback_loss"):
            assert state["locked"] and output.packets[-2:] == [SOFT_STOP, SOFT_STOP]
        else:
            assert state["held"] and state["initializing"] == "sit" and not state["locked"]
            with pytest.raises(Problem, match="重新申请"):
                authority.handle(USER, dict(envelope, action="renew", seq=4, issued_ns=now))
            with pytest.raises(Problem, match="持有控制权"):
                authority.handle(USER, {"action": "acquire", "confirm": True})
            now += 100_000_000
            feedback.update(snapshot(now, pose=1), now)
            authority.tick()
            ready = authority.status(USER)
            assert not ready["held"] and not ready["locked"] and not ready["heartbeat_active"]
            assert ready["last_stop"] is None and SOFT_STOP not in output.packets
            assert not Interlock(latch.path, "loop").locked
    finally:
        authority.close()


def test_enable_drive_applies_modes_at_zero_and_waits_for_fresh_low_gait(tmp_path):
    settings = dict(Runtime(settings=tmp_path).load("control"), commissioned=True)
    now = 1_000_000_000
    feedback = Feedback("loop")
    latch = Interlock(tmp_path / "lock.json", "loop")
    latch.store(False)
    output = RecordedOutput()
    authority = Authority(settings, output, latch, Audit(tmp_path / "audit.db"), lambda: now, feedback)
    try:
        feedback.update(snapshot(now, gait=2), now)
        grant = authority.handle(USER, {"action": "acquire", "confirm": True})
        envelope = {"generation": grant["generation"], "issued_ns": now, "confirm": True}
        authority.handle(USER, dict(envelope, action="heartbeat", seq=1))
        output.packets.clear()
        opening = authority.handle(USER, dict(envelope, action="enable_drive", seq=2))
        assert opening["armed"] and not opening["velocity_ready"]
        assert output.packets == [
            HEARTBEAT,
            *velocity_packets(ZERO),
            *preset_packets(BY_NAME["移动模式"]),
            *preset_packets(BY_NAME["平地低速"]),
            *preset_packets(BY_NAME["自主模式"]),
            *velocity_packets(ZERO),
        ]
        with pytest.raises(Problem, match="所选步态"):
            authority.handle(USER, dict(envelope, action="velocity", seq=3, velocity=[0.03, 0, 0]))
        feedback.update(snapshot(now), now)
        assert not authority.status(USER)["velocity_ready"]
        now += 100_000_000
        feedback.update(snapshot(now), now)
        authority.tick()
        assert authority.status(USER)["velocity_ready"]
        values = (0.03, -0.04, 0.05)
        authority.handle(
            USER, dict(envelope, action="velocity", seq=4, issued_ns=now, velocity=list(values))
        )
        # The site defaults invert the lateral axis to match the Lite3 direction calibration.
        assert output.packets[-3:] == list(velocity_packets((0.03, 0.04, 0.05)))
        authority.handle(USER, dict(envelope, action="velocity", seq=5, issued_ns=now, velocity=[0, 0, 0]))
        assert output.packets[-3:] == list(velocity_packets(ZERO))
    finally:
        authority.close()


@pytest.mark.parametrize("already_armed", [False, True])
def test_gait_switch_waits_for_new_matching_feedback(tmp_path, already_armed):
    settings = dict(Runtime(settings=tmp_path).load("control"), commissioned=True)
    now = 1_000_000_000
    feedback = Feedback("loop")
    latch = Interlock(tmp_path / "lock.json", "loop")
    latch.store(False)
    output = RecordedOutput()
    authority = Authority(settings, output, latch, Audit(tmp_path / "audit.db"), lambda: now, feedback)
    try:
        feedback.update(snapshot(now), now)
        grant = authority.handle(USER, {"action": "acquire", "confirm": True})
        next_seq = 0

        def command(action, *, confirm=True, **body):
            nonlocal next_seq
            next_seq += 1
            return authority.handle(
                USER,
                dict(
                    body,
                    action=action,
                    generation=grant["generation"],
                    seq=next_seq,
                    issued_ns=now,
                    confirm=confirm,
                ),
            )

        gaits = {
            item["name"]
            for item in authority.handle(USER, {"action": "presets"})
            if item["group"] == "步态"
        }
        assert gaits == {
            "平地低速",
            "平地中速",
            "平地高速",
            "正常/匍匐",
            "通用越障",
            "抓地越障",
            "高踏步越障",
        }
        with pytest.raises(Problem, match="开启心跳"):
            command("preset", name="高踏步越障")
        assert output.packets == []
        command("heartbeat")
        with pytest.raises(Problem, match="确认预置指令"):
            command("preset", name="高踏步越障", confirm=False)
        assert output.packets == [HEARTBEAT]
        if already_armed:
            command("enable_drive")
            now += 100_000_000
            feedback.update(snapshot(now), now)
            authority.tick()
            assert authority.status(USER)["velocity_ready"]
        output.packets.clear()
        toggled = command("preset", name="正常/匍匐")
        assert toggled["armed"] == already_armed and not toggled["velocity_ready"]
        assert toggled["last_motion_mode_sent"] == "移动模式"
        assert toggled["last_speed_source_sent"] == ("自主模式" if already_armed else None)
        assert output.packets == [
            *velocity_packets(ZERO),
            *preset_packets(BY_NAME["移动模式"]),
            *preset_packets(BY_NAME["正常/匍匐"]),
        ]
        output.packets.clear()
        action = command("preset", name="高踏步越障")
        assert action["armed"] and not action["velocity_ready"] and action["gait"] == "平地低速"
        assert action["last_motion_mode_sent"] == "移动模式"
        assert action["last_speed_source_sent"] == "自主模式"
        expected = [
            *velocity_packets(ZERO),
            *preset_packets(BY_NAME["移动模式"]),
            *preset_packets(BY_NAME["高踏步越障"]),
            *preset_packets(BY_NAME["自主模式"]),
        ]
        if not already_armed:
            expected = [HEARTBEAT, *expected, *velocity_packets(ZERO)]
        assert output.packets == expected
        feedback.update(snapshot(now, gait=13), now)
        with pytest.raises(Problem, match="所选步态"):
            command("velocity", velocity=[0.1, 0, 0])
        now += 100_000_000
        feedback.update(snapshot(now, gait=5), now)
        assert not authority.status(USER)["velocity_ready"]
        feedback.update(snapshot(now, gait=13), now)
        assert authority.status(USER)["velocity_ready"]
        command("velocity", velocity=[0.1, 0, 0])
        with pytest.raises(Problem, match="先停止"):
            command("preset", name="平地中速")
        assert output.packets[-3:] == list(velocity_packets((0.1, 0, 0)))
        now += 100_000_000
        feedback.update(snapshot(now, gait=5), now)
        authority.tick()
        assert not authority.status(USER)["held"]
        assert output.packets[-3:] == list(velocity_packets(ZERO))
    finally:
        authority.close()


def test_protection_state_allows_heartbeat_before_firmware_posture_recovery(tmp_path):
    settings = dict(Runtime(settings=tmp_path).load("control"), commissioned=True)
    now = 1_000_000_000
    feedback = Feedback("loop")
    latch = Interlock(tmp_path / "lock.json", "loop")
    latch.store(False)
    output = RecordedOutput()
    authority = Authority(settings, output, latch, Audit(tmp_path / "audit.db"), lambda: now, feedback)
    try:
        feedback.update(snapshot(now, pose=8), now)
        grant = authority.handle(USER, {"action": "acquire", "confirm": True})
        envelope = {"generation": grant["generation"], "issued_ns": now, "confirm": True}
        connected = authority.handle(USER, dict(envelope, action="heartbeat", seq=1))
        assert connected["owned"] and connected["heartbeat_active"]
        assert not connected["initialize_ready"] and not connected["velocity_ready"]
        with pytest.raises(Problem, match="无法执行"):
            authority.handle(USER, dict(envelope, action="initialize", seq=2))
        assert output.packets == [HEARTBEAT]
        now += 100_000_000
        feedback.update(snapshot(now, pose=9), now)
        authority.tick()
        assert authority.status(USER)["initialize_ready"]
        assert output.packets == [HEARTBEAT]
    finally:
        authority.close()


def test_direct_posture_keeps_control_during_ros_status_gaps(tmp_path):
    settings = dict(Runtime(settings=tmp_path).load("control"), commissioned=True)
    now = 1_000_000_000
    feedback = Feedback("loop")
    latch = Interlock(tmp_path / "lock.json", "loop")
    latch.store(False)
    output = RecordedOutput()
    authority = Authority(settings, output, latch, Audit(tmp_path / "audit.db"), lambda: now, feedback)
    fixture = Path(__file__).resolve().parents[2] / "fixtures/telemetry/samples.json"
    posture = decode(bytes.fromhex(json.loads(fixture.read_text())["0x0901"]))["status"]
    posture.update(motion_state_code=0, motion_state="无动作")

    def delayed_ros_status():
        selected = snapshot(now, pose=8)
        for key in ("basic_state_code", "gait_state_code", "motion_state_code"):
            selected["fields"][key]["age_ms"] = 800
        return selected

    try:
        feedback.update(delayed_ros_status(), now)
        assert not feedback.can_acquire(now)
        feedback.udp_posture = sample(
            "different-robot", "sniff", "capture", 1, "0x0901", now, 123.0, {"status": posture}
        )
        feedback.update(delayed_ros_status(), now)
        assert not feedback.can_acquire(now)

        for seq in range(1, 6):
            if seq > 1:
                now += 400_000_000
            received = now - 5_000_000
            feedback.udp_posture = sample(
                "loop", "sniff", "capture", seq, "0x0901", received, 123.0, {"status": posture}
            )
            feedback.update(delayed_ros_status(), now)
            assert feedback.posture_source == "udp" and feedback.pose_received == received
            if seq == 1:
                grant = authority.handle(USER, {"action": "acquire", "confirm": True})
                authority.handle(
                    USER,
                    dict(
                        action="heartbeat",
                        generation=grant["generation"],
                        seq=1,
                        issued_ns=now,
                        confirm=True,
                    ),
                )
            authority.tick()
            assert authority.status(USER)["owned"]

        # An unchanged packet must not gain a new timestamp as ROS primary samples continue.
        now += 501_000_000
        feedback.update(delayed_ros_status(), now)
        authority.tick()
        assert not authority.status(USER)["held"]
        assert all(packet == HEARTBEAT for packet in output.packets)

        feedback.update(snapshot(now), now)
        assert feedback.can_acquire(now) and feedback.posture_source == "ros2"
    finally:
        authority.close()


def test_udp_merges_immediately_but_cannot_extend_other_inputs():
    now = 10**9
    feedback = Feedback("loop")
    fixture = Path(__file__).resolve().parents[2] / "fixtures/telemetry/samples.json"
    status = decode(bytes.fromhex(json.loads(fixture.read_text())["0x0901"]))["status"]
    status.update(motion_state_code=0, motion_state="无动作")
    feedback.update(snapshot(now, pose=8), now)
    original_deadline = feedback.deadline
    for seq in (1, 2):
        received = now + seq * 300_000_000
        frame = sample("loop", "sniff", "capture", seq, "0x0901", received, 1.0, {"status": status})
        feedback.receive_posture(frame, received + 5_000_000)
        if seq == 1:
            assert feedback.posture_source == "udp" and feedback.pose == status["basic_state_code"]
            assert feedback.pose_received == received and feedback.deadline == original_deadline
            assert feedback.timing(received + 5_000_000)["max_udp_age_ms"] == 5
        else:
            assert not feedback.fresh(received + 5_000_000)


@pytest.mark.parametrize(
    "name, field",
    [
        ("原地模式", "last_motion_mode_sent"),
        ("移动模式", "last_motion_mode_sent"),
        ("自主模式", "last_speed_source_sent"),
        ("手动模式", "last_speed_source_sent"),
    ],
)
def test_standalone_mode_before_gait(tmp_path, name, field):
    settings = dict(Runtime(settings=tmp_path).load("control"), commissioned=True)
    now = 1_000_000_000
    feedback = Feedback("loop")
    latch = Interlock(tmp_path / "lock.json", "loop")
    latch.store(False)
    output = RecordedOutput()
    authority = Authority(settings, output, latch, Audit(tmp_path / "audit.db"), lambda: now, feedback)
    try:
        feedback.update(snapshot(now, pose=1), now)
        grant = authority.handle(USER, {"action": "acquire", "confirm": True})
        assert grant["last_motion_mode_sent"] is grant["last_speed_source_sent"] is None
        request = dict(generation=grant["generation"], issued_ns=now, confirm=True, action="preset", name=name)
        with pytest.raises(Problem, match="心跳"):
            authority.handle(USER, dict(request, seq=1))
        authority.handle(USER, dict(request, action="heartbeat", seq=2))
        with pytest.raises(Problem, match="站立"):
            authority.handle(USER, dict(request, seq=3))
        assert authority.status(USER)[field] is None
        feedback.update(snapshot(now), now)
        state = authority.handle(USER, dict(request, seq=4))
        assert output.packets == [HEARTBEAT, *preset_packets(BY_NAME[name])]
        assert name in state["last_reason"]
        assert state[field] == name
        assert not state["armed"] and not state["velocity_ready"]
        assert state["heartbeat_active"] and state["owned"]
    finally:
        authority.close()
