"""Single-writer control state machine. Each transition runs to completion on one event loop."""

from dataclasses import asdict
import logging
import sqlite3
import time

from lite3_contracts.errors import Problem, require
from lite3_protocol.codes import GAIT_STATE_MAP

from .feedback import (
    ADJUSTING_POSTURE,
    HOMING,
    PREPARING_TO_STAND,
    RISING,
    SITTING,
    SITTING_DOWN,
    STANDING,
    UNINITIALIZED,
)
from .gestures import GESTURES, HIDDEN_TWIST, PAUSED_GESTURES, STOP_GESTURE
from .lease import Lease, MotionTransition
from .protocol import BY_NAME, HEARTBEAT, PRESETS, SOFT_STOP, preset_packets, velocity_packets
from .velocity import ZERO, check_settings, clamp

NS = 1_000_000_000
VELOCITY_PERIOD = 40_000_000
GAITS = {
    "平地低速": 0,
    "平地中速": 4,
    "平地高速": 5,
    "通用越障": 2,
    "抓地越障": 6,
    "高踏步越障": 13,
}
GAIT_TOGGLE = "正常/匍匐"
LIVE_PRESETS = (*GAITS, GAIT_TOGGLE, "原地模式", "移动模式", "自主模式", "手动模式")
MOTION_MODE_PACKETS = {
    preset_packets(BY_NAME[name])[0]: name for name in ("原地模式", "移动模式")
}
SPEED_SOURCE_PACKETS = {
    preset_packets(BY_NAME[name])[0]: name for name in ("自主模式", "手动模式")
}
INITIALIZATION_TIMEOUT = 20 * NS
SITTING_SETTLE = 2 * NS
MOONWALK_STOP_SETTLE = 2 * NS
GESTURE_REST_SETTLE = 250_000_000
GREETING_EXIT_POSTURE = (25, 0, 0)
GREETING_EXIT_TIMEOUT = 3 * NS
MOONWALK_STOP_POSTURE = (22, 0, 0)
INITIALIZATION_STATES = {
    "initialize": (UNINITIALIZED, ADJUSTING_POSTURE),
    "home": (SITTING,),
    "stand": (SITTING,),
    "sit": (STANDING,),
}
INITIALIZATION_PRESETS = {
    "initialize": "起立/趴下",
    "home": "回零",
    "stand": "起立/趴下",
    "sit": "起立/趴下",
}
STANDING_SEQUENCE = (SITTING, PREPARING_TO_STAND, RISING, STANDING)
INITIALIZATION_PROGRESS = {
    "initialize": (UNINITIALIZED, ADJUSTING_POSTURE, HOMING) + STANDING_SEQUENCE,
    "home": (SITTING, HOMING),
    "stand": STANDING_SEQUENCE,
    "sit": (STANDING, SITTING_DOWN, SITTING),
}
INITIALIZATION_LABELS = {"initialize": "初始化并站立", "home": "关节回零", "stand": "站立", "sit": "趴下"}
logger = logging.getLogger(__name__)


class Authority:
    def __init__(self, settings, output, interlock, audit, clock=time.monotonic_ns, feedback=None):
        check_settings(settings)
        self.settings = settings
        self.clock = clock
        self.output = output
        self.lock = interlock
        self.audit = audit
        self.feedback = feedback
        self.lease_ns = int(settings["lease_seconds"] * NS)
        self.velocity_ns = int(settings["velocity_seconds"] * NS)
        self.period = int(settings["heartbeat_seconds"] * NS)
        self.lease = None
        self.velocity = ZERO
        self.velocity_deadline = 0
        self.next_beat = 0
        self.next_velocity = 0
        self.sent = self.failed = 0
        self.heartbeat_sent = 0
        self.last_motion_mode_sent = None
        self.last_speed_source_sent = None
        self.last_reason = "本地急停锁已锁定" if interlock.locked else "待命"
        if not settings["commissioned"]:
            self.last_reason = "未投运"
        self.last_stop = None
        self.audit_ok = True

    def _log(self, actor, action, result, **details):
        try:
            self.audit.add(actor, action, result, **details)
        except (sqlite3.Error, OSError):
            self.audit_ok = False
            logger.exception("控制审计写入失败")
            if self.lease:
                self._revoke("审计不可用", record=False)

    def _send(self, packets, stop_on_failure=True):
        count = 0
        for packet in packets:
            try:
                self.output.send(packet)
                count += 1
                self.sent += 1
                if packet == HEARTBEAT:
                    self.heartbeat_sent += 1
                elif packet in MOTION_MODE_PACKETS:
                    self.last_motion_mode_sent = MOTION_MODE_PACKETS[packet]
                elif packet in SPEED_SOURCE_PACKETS:
                    self.last_speed_source_sent = SPEED_SOURCE_PACKETS[packet]
            except OSError:
                self.failed += 1
                if stop_on_failure:
                    break
        return count

    def _reset_velocity(self):
        self.velocity = ZERO
        self.velocity_deadline = 0
        self.next_velocity = 0

    def _feedback_ready(self, now):
        return self.feedback is None or self.feedback.ready(now)

    def _acquire_ready(self, now):
        return self.feedback is None or self.feedback.can_acquire(now)

    def _transition_ready(self, action, now):
        if action in PAUSED_GESTURES:
            return False
        lease = self.lease
        origins = (GESTURES[action].origin,) if action in GESTURES else INITIALIZATION_STATES[action]
        return bool(
            self.feedback is not None
            and lease
            and self.next_beat
            and lease.transition is None
            and self.velocity == ZERO
            and self.feedback.epoch == lease.feedback_epoch
            and self.feedback.fresh(now)
            and self.feedback.stationary
            and self.feedback.pose in origins
        )

    def _velocity_ready(self, now):
        lease = self.lease
        return bool(
            lease
            and lease.armed
            and lease.transition is None
            and (
                self.feedback is None
                or (lease.autonomous and self._feedback_ready(now) and self._gait_confirmed(lease))
            )
        )

    def _gait_confirmed(self, lease):
        return self.feedback is None or (
            lease.drive_gait is not None
            and self.feedback.gait == lease.drive_gait
            and self.feedback.gait_received > lease.drive_requested_at
        )

    def _release(self, reason):
        lease = self.lease
        if lease and lease.transition and lease.transition.action == "sit":
            if not lease.releasing:
                # Finish the already requested sit under the normal feedback and timeout checks.
                lease.releasing = True
                self.last_reason = "等待趴稳，控制权已释放"
                self._log(lease.owner, "release_pending", reason, waiting_for="sit")
            return
        self._revoke(reason)

    def _revoke(self, reason, record=True, **details):
        previous = self.lease
        self.lease = None
        self._reset_velocity()
        self.next_beat = 0
        self.last_reason = reason
        if previous and previous.transition:
            self._latch_stop(reason, zero=previous.armed)
        elif previous and previous.armed:
            packets = velocity_packets(ZERO) * (3 if self.feedback is not None else 1)
            if self._send(packets, stop_on_failure=False) != len(packets):
                self.last_reason += "，零速未全部发送"
        self.output.close()
        if previous and record:
            self._log(previous.owner, "release", self.last_reason, **details)

    def _deliver(self, packets):
        if self._send(packets) != len(packets):
            self._revoke("指令发送失败")
            raise Problem("transport", "指令发送失败，已撤销控制权", 503)

    def _begin_transition(self, actor, action, cmd, now):
        require(cmd.get("confirm") is True, "confirm", "请在现场确认动作", 409)
        require(self._transition_ready(action, now), "pose", "当前状态无法执行该动作", 409)
        try:
            self.lock.lock_on_restart()
        except OSError as exc:
            self._revoke("动作安全锁写入失败")
            raise Problem("persist", self.last_reason, 503) from exc
        if action == "sit" or action in GESTURES:
            self.lease.armed = self.lease.autonomous = False
            self.lease.drive_gait = None
            self.lease.drive_requested_at = 0
        self.lease.transition = MotionTransition(action, now)
        preset = BY_NAME[INITIALIZATION_PRESETS.get(action, action)]
        packets = preset_packets(preset)
        self._deliver(packets)
        self.last_reason = "已请求" + INITIALIZATION_LABELS.get(action, action) + "，等待机器人反馈"
        self._log(actor, action, self.last_reason, code=hex(preset.code), packets=[p.hex() for p in packets])

    def _gesture_result(self, pending, now):
        feedback = self.feedback
        gesture = GESTURES[pending.action]
        if gesture.continuous_gait is not None:
            if feedback.gait_received <= (pending.stop_requested_at or pending.sent_at):
                return None
            if pending.stop_requested_at is not None:
                return self._moonwalk_stop_result(pending, gesture, now)
            if feedback.pose == gesture.pose and feedback.gait == gesture.continuous_gait:
                if feedback.motion in (0, gesture.motion):
                    pending.observed |= feedback.motion == gesture.motion
                    return None
        elif pending.action == "打招呼" and pending.observed:
            return self._greeting_exit_result(pending, gesture, now)
        elif (feedback.pose, feedback.motion) == (gesture.pose, gesture.motion):
            pending.observed = True
            return None
        if feedback.stationary:
            if pending.observed and feedback.pose in gesture.resting_poses:
                return pending.action + "完成"
            if feedback.pose == gesture.origin:
                return None
        self._reject_gesture_feedback(pending, gesture)
        return None

    def _rest_confirmed(self, pending):
        feedback = self.feedback
        received = min(feedback.pose_received, feedback.gait_received)
        if pending.resting_pose != feedback.pose:
            pending.resting_pose = feedback.pose
            pending.resting_since = received
        return received - pending.resting_since >= GESTURE_REST_SETTLE

    def _greeting_exit_result(self, pending, gesture, now):
        feedback = self.feedback
        pose, gait, motion = feedback.pose, feedback.gait, feedback.motion
        if feedback.gait_received <= pending.sent_at:
            return None
        if pose in gesture.resting_poses and gait in GAITS.values() and motion == 0:
            return "打招呼完成" if self._rest_confirmed(pending) else None

        pending.resting_pose = None
        if pose == gesture.pose and motion == gesture.motion:
            return None
        if pose in (PREPARING_TO_STAND, RISING) and gait == motion == 0:
            return None
        # Observed after waving on lite3-01. Never treat this undocumented tuple as success.
        if (pose, gait, motion) == GREETING_EXIT_POSTURE:
            if pending.stop_posture_since is None:
                pending.stop_posture_since = now
                self._log(
                    self.lease.owner, "greeting_feedback", "打招呼收尾，等待静止反馈",
                    pose_code=pose, gait_code=gait, motion_code=motion,
                )
            if now < pending.stop_posture_since + GREETING_EXIT_TIMEOUT:
                return None
        self._reject_gesture_feedback(pending, gesture)
        return None

    def _moonwalk_stop_result(self, pending, gesture, now):
        feedback = self.feedback
        pose, gait, motion = feedback.pose, feedback.gait, feedback.motion
        if pose == STANDING and gait in GAITS.values() and motion == 0:
            return "太空步已停止" if self._rest_confirmed(pending) else None

        pending.resting_pose = None
        if pose == STANDING and gait == gesture.continuous_gait and motion in (0, gesture.motion):
            pending.observed |= motion == gesture.motion
            return None
        if pose == STANDING and gait in GAITS.values() and motion == gesture.motion:
            return None
        if pending.observed and pose in STANDING_SEQUENCE[:-1] and gait == 0 and motion == 0:
            return None
        # This undocumented tuple was observed before the firmware reported rising.
        if pending.observed and (pose, gait, motion) == MOONWALK_STOP_POSTURE:
            if pending.stop_posture_since is None:
                pending.stop_posture_since = now
                self._log(
                    self.lease.owner,
                    "stop_feedback",
                    "收到未定义的太空步收尾姿态，等待静止反馈",
                    pose_code=pose,
                    gait_code=gait,
                    motion_code=motion,
                )
            if now < pending.stop_posture_since + MOONWALK_STOP_SETTLE:
                return None
        self._reject_gesture_feedback(pending, gesture)
        return None

    def _reject_gesture_feedback(self, pending, gesture):
        feedback = self.feedback
        self._revoke(
            "原厂动作反馈异常，已请求急停",
            gesture=pending.action,
            pose_code=feedback.pose,
            gait_code=feedback.gait,
            motion_code=feedback.motion,
            expected_pose_code=gesture.pose,
            expected_gait_code=gesture.continuous_gait,
            expected_motion_code=gesture.motion,
        )

    def _check_transition(self, now):
        pending = self.lease.transition
        feedback = self.feedback
        action = pending.action
        gesture = GESTURES.get(action)
        started_continuous = gesture is not None and gesture.continuous_gait is not None and pending.observed
        after = pending.stop_requested_at or pending.sent_at
        if (not started_continuous or pending.stop_requested_at is not None) and now >= after + INITIALIZATION_TIMEOUT:
            self._revoke("动作等待超时，已请求急停")
            return
        if feedback.pose_received <= after:
            return
        if gesture:
            reason = self._gesture_result(pending, now)
            if reason is None:
                return
        elif not feedback.stationary or feedback.pose not in INITIALIZATION_PROGRESS[action]:
            self._revoke("姿态切换期间反馈异常，已请求急停")
            return
        elif action == "home":
            pending.observed |= feedback.pose == HOMING
            if not pending.observed or feedback.pose != SITTING:
                return
            reason = "回零完成，等待手动站立"
        elif action == "sit":
            if feedback.pose != SITTING:
                return
            reason = "已趴稳"
        elif feedback.pose == STANDING:
            reason = "站立力控就绪，等待启动零速保持"
        elif action == "initialize" and feedback.pose == SITTING:
            # A firmware startup can pause in sitting before continuing to stand.
            if pending.sitting_since is None:
                pending.sitting_since = now
            if now < pending.sitting_since + SITTING_SETTLE:
                return
            reason = "初始化后已趴稳，等待手动站立"
        else:
            pending.sitting_since = None
            return
        try:
            self.lock.store(False)
        except OSError:
            self._revoke("动作结束后无法更新控制锁，已请求急停")
            return
        self.lease.transition = None
        self.last_reason = reason
        self._log(self.lease.owner, action, reason)
        if self.lease and self.lease.releasing:
            self._revoke("已趴稳，控制权已释放")

    def _feedback_loss(self, now):
        if not self.feedback.fresh(now):
            return "运动遥测失效（" + self.feedback.stale_reason() + "），已撤销控制权"
        if self.feedback.epoch != self.lease.feedback_epoch:
            return "运动遥测来源切换，已撤销控制权"
        if self.lease.armed and self.lease.transition is None and not self._feedback_ready(now):
            return "机器人退出站立力控，已撤销控制权"
        if self.velocity != ZERO and not self._gait_confirmed(self.lease):
            return "机器人步态改变，已撤销控制权"
        return None

    def tick(self):
        """Independent of HTTP. A heartbeat never extends a command or an operator lease."""
        now = self.clock()
        if not self.lease:
            return
        if self.feedback is not None:
            reason = self._feedback_loss(now)
            if reason:
                self._revoke(reason, timing=self.feedback.timing(now))
                return
        if now >= self.lease.expires and not self.lease.releasing:
            self._release("控制租约已过期")
            if not self.lease:
                return
        if self.lease.transition:
            self._check_transition(now)
        elif not self.lease.armed and not self._acquire_ready(now):
            self._revoke("机器人状态变化，已撤销控制权")
        if self.lease and self.lease.drive_requested_at and self._gait_confirmed(self.lease):
            self.lease.drive_requested_at = 0
            gait = GAIT_STATE_MAP.get(self.lease.drive_gait, "平地低速")
            self.last_reason = gait + (" · 网页移动就绪" if self.lease.autonomous else " · 步态已确认")
        if self.lease and self.velocity != ZERO and now >= self.velocity_deadline:
            self._reset_velocity()
            self._deliver(velocity_packets(ZERO))
            self._log(self.lease.owner, "velocity_timeout", "速度已清零")
        if self.lease and self.next_beat and now >= self.next_beat:
            self.next_beat = now + self.period
            self._deliver((HEARTBEAT,))
        if self.lease and self.velocity != ZERO and now >= self.next_velocity:
            self.next_velocity = now + VELOCITY_PERIOD
            self._deliver(velocity_packets(self.velocity))

    def status(self, actor):
        lease = self.lease
        now = self.clock()
        owned = bool(lease and not lease.releasing and lease.owner == actor)
        transition = lease.transition.action if lease and lease.transition else None
        gait = self.feedback.gait if self.feedback is not None and self.feedback.fresh(now) else None
        return {
            "robot_id": self.lock.robot,
            "commissioned": self.settings["commissioned"],
            "interlock_valid": self.lock.valid,
            "locked": self.lock.locked,
            "audit_ok": self.audit_ok,
            "owned": owned,
            "held": bool(lease),
            "armed": bool(lease and lease.armed),
            "acquire_ready": self._acquire_ready(now),
            "feedback_ready": self._feedback_ready(now),
            "gait": GAIT_STATE_MAP.get(gait, f"未知（{gait}）") if gait is not None else None,
            "last_motion_mode_sent": self.last_motion_mode_sent,
            "last_speed_source_sent": self.last_speed_source_sent,
            "initialize_ready": owned and self._transition_ready("initialize", now),
            "home_ready": owned and self._transition_ready("home", now),
            "stand_ready": owned and self._transition_ready("stand", now),
            "sit_ready": owned and self._transition_ready("sit", now),
            "initializing": transition if transition in INITIALIZATION_STATES else None,
            "performing": transition if transition in GESTURES else None,
            "gestures_ready": [name for name in GESTURES if owned and self._transition_ready(name, now)],
            "velocity_ready": self._velocity_ready(now),
            "heartbeat_active": bool(lease and self.next_beat),
            "heartbeat_sent": self.heartbeat_sent,
            "owner": lease.owner.name if lease and not lease.releasing and actor.role != "viewer" else None,
            "remaining_ms": max(0, (lease.expires - now) // 1_000_000)
            if lease and not lease.releasing
            else 0,
            "clock_ns": now,
            "limits": self.settings["limits"],
            "invert": self.settings["invert"],
            "velocity": self.velocity,
            "last_reason": self.last_reason,
            "last_stop": self.last_stop,
            "sent": self.sent,
            "failed": self.failed,
        }

    def _latch_stop(self, reason, zero=True):
        self.last_reason = reason
        try:
            self.lock.store(True)
        except OSError:
            self.last_reason += "，急停锁持久化失败"
        zero_count = soft_count = 0
        if self.settings["commissioned"]:
            if zero:
                zero_count = self._send(velocity_packets(ZERO) * 3, stop_on_failure=False)
            soft_count = self._send((SOFT_STOP, SOFT_STOP), stop_on_failure=False)
        self.output.close()
        self.last_stop = {
            "zero_sent": zero_count,
            "stop_sent": soft_count,
            "confirmed": None,
            "persisted": self.lock.valid,
        }

    def emergency_stop(self, actor):
        """Latch locally first. Transport delivery cannot attest physical stop."""
        actor.allow("ops", "operator")
        self.lease = None
        self._reset_velocity()
        self.next_beat = 0
        self._latch_stop("急停锁定")
        self._log(actor, "estop", self.last_reason, **self.last_stop)
        return self.status(actor)

    def _require_drive_ready(self, now):
        require(
            self.velocity == ZERO and (self.feedback is None or self.feedback.stationary),
            "moving",
            "请先停止移动",
            409,
        )
        require(
            (self.feedback is None or self.next_beat)
            and self.lease.transition is None
            and self._feedback_ready(now)
            and self._acquire_ready(now),
            "feedback",
            "等待机器人进入静止站立力控并开启心跳",
            409,
        )

    def _prepare_gait(self, name, now, *, refresh_hold=False):
        self._require_drive_ready(now)
        self._reset_velocity()
        lease = self.lease
        # Gait commands require movement mode outside AI. Speed stays at zero until feedback matches.
        mode_packets = tuple(
            packet for mode in ("移动模式", name, "自主模式") for packet in preset_packets(BY_NAME[mode])
        )
        zero = velocity_packets(ZERO)
        packets = zero + mode_packets
        if refresh_hold or not lease.armed:
            lease.armed = True
            self.next_beat = now + self.period
            packets = (HEARTBEAT,) + packets + zero
        self._deliver(packets)
        lease.autonomous = True
        lease.drive_gait = GAITS[name]
        lease.drive_requested_at = now
        self.last_reason = "已请求" + name + "，等待设备步态反馈"
        return mode_packets

    def _run_preset(self, actor, cmd, now):
        name = cmd.get("name")
        preset = BY_NAME.get(name) if isinstance(name, str) else None
        require(preset is not None and cmd.get("confirm") is True, "preset", "请确认预置指令")
        reason = PAUSED_GESTURES.get(name)
        if reason:
            raise Problem("preset_unverified", f"{name}已暂停。{reason}", 403)
        if self.feedback is not None and name in GESTURES:
            self._begin_transition(actor, name, cmd, now)
            return
        if name in GAITS:
            packets = self._prepare_gait(name, now)
        else:
            packets = self._switch_preset(preset, now)
        self._log(
            actor,
            "preset",
            self.last_reason if preset.group == "模式" else "已发送，等待或查看设备反馈",
            name=name,
            code=hex(preset.code),
            packets=[packet.hex() for packet in packets],
        )

    def _stop_gesture(self, actor, cmd, now):
        require(cmd.get("confirm") is True, "confirm", "请确认停止动作", 409)
        pending = self.lease.transition
        if pending is None:
            return
        gesture = GESTURES.get(pending.action)
        require(gesture and gesture.continuous_gait is not None, "preset", "当前没有持续表演的动作", 409)
        if pending.stop_requested_at is None:
            pending.stop_requested_at = now
            preset = BY_NAME[STOP_GESTURE]
            packets = preset_packets(preset)
            self._deliver(packets)
            self.last_reason = "已请求停止" + pending.action + "，等待机器人反馈"
            self._log(actor, STOP_GESTURE, self.last_reason, code=hex(preset.code), packets=[p.hex() for p in packets])

    def _switch_preset(self, preset, now):
        name = preset.name
        lease = self.lease
        if name == GAIT_TOGGLE:
            self._require_drive_ready(now)
            self._reset_velocity()
            packets = preset_packets(BY_NAME["移动模式"]) + preset_packets(preset)
            self._deliver(velocity_packets(ZERO) + packets)
            lease.drive_gait = None
            lease.drive_requested_at = 0
            lease.autonomous = False
            self.last_reason = "已发送匍匐切换指令，设备无独立匍匐回报"
            return packets
        if preset.group == "模式":
            require(self.next_beat, "heartbeat", "请先开启心跳", 409)
            self._require_drive_ready(now)
        else:
            require(lease.armed, "disarmed", "尚未启动零速保持", 409)
        if self.feedback is not None:
            require(name in LIVE_PRESETS, "preset", "当前实机未开放此预置指令", 403)
            require(self.feedback.stationary and self.velocity == ZERO, "moving", "请先停止移动", 409)
            if name == "自主模式":
                require(
                    self.feedback.gait in GAITS.values()
                    and (not lease.drive_requested_at or self._gait_confirmed(lease)),
                    "motion_mode",
                    "请等待设备确认所选步态",
                    409,
                )
        self._reset_velocity()
        packets = preset_packets(preset)
        if name == "自主模式":
            lease.autonomous = True
            if self.feedback is not None:
                lease.drive_gait = self.feedback.gait
        elif name in ("手动模式", "原地模式"):
            lease.autonomous = False
            lease.drive_requested_at = 0
        # A standalone mode request never arms the joystick or selects a gait.
        self._deliver(velocity_packets(ZERO) + packets if lease.armed else packets)
        if preset.group == "模式":
            self.last_reason = "已发送「" + name + "」指令，请现场确认切换结果"
        return packets

    def handle(self, actor, cmd):
        action = cmd.get("action")
        if action == "estop":
            return self.emergency_stop(actor)
        self.tick()
        if action == "status":
            return self.status(actor)
        if action == "presets":
            presets = []
            for preset in PRESETS:
                name = preset.name
                if name == HIDDEN_TWIST:
                    continue
                supported = name in LIVE_PRESETS or name in GESTURES or name == STOP_GESTURE
                if self.feedback is not None and not supported:
                    continue
                item = asdict(preset)
                if name in PAUSED_GESTURES:
                    item["disabled_reason"] = PAUSED_GESTURES[name]
                presets.append(item)
            return presets
        if action == "audit":
            actor.allow("ops", "operator")
            return self.audit.recent()
        if action == "disconnect":
            if self.lease and self.lease.owner.session == actor.session:
                self._release("会话已注销")
            return self.status(actor)
        if action == "stop":
            actor.allow("ops", "operator")
            self._revoke("主动停止")
            self._log(actor, "stop", self.last_reason)
            return self.status(actor)
        actor.allow("operator")
        if action == "clear_estop":
            require(
                self.settings["commissioned"]
                and self.lock.valid
                and self.lock.locked
                and cmd.get("confirm") is True
                and not self.lease,
                "interlocked",
                "未投运或急停锁不可解除",
                409,
            )
            try:
                self.lock.store(False)
            except OSError as exc:
                raise Problem("persist", "未能持久化解锁状态", 503) from exc
            self.last_reason = "已解锁，等待申请控制权"
            self._log(actor, action, self.last_reason)
            return self.status(actor)
        require(
            self.settings["commissioned"] and self.audit_ok and self.lock.valid and not self.lock.locked,
            "not_ready",
            "未完成运动投运或已锁定",
            409,
        )
        now = self.clock()
        if action == "acquire":
            require(self.lease is None, "held", "已有操作端持有控制权", 409)
            require(
                self.feedback is None or self.feedback.fresh(now),
                "feedback",
                "等待新鲜的机器人状态和主遥测",
                409,
            )
            require(
                self.feedback is None or self.feedback.stationary, "moving", "请先在现场停止机器人", 409
            )
            require(self._acquire_ready(now), "feedback", "等待机器人进入可接管姿态", 409)
            require(cmd.get("confirm") is True, "confirm", "需要明确申请控制权")
            self.lease = Lease(actor, now + self.lease_ns)
            if self.feedback is not None:
                self.lease.feedback_epoch = self.feedback.epoch
            self.last_reason = "待命"
            self._log(actor, action, self.last_reason)
            require(self.lease is not None, "audit", "审计不可用", 503)
            return dict(self.status(actor), generation=self.lease.generation)
        lease = self.lease
        require(lease is not None and not lease.releasing, "lease", "请重新申请控制权", 409)
        lease.check(actor, cmd, now, self.velocity_ns if action == "velocity" else 2 * NS)
        if action == "release":
            self._release("已释放")
        elif action == "renew":
            lease.expires = now + self.lease_ns
        elif action == "heartbeat":
            require(cmd.get("confirm") is True, "confirm", "请确认开启心跳", 409)
            if not self.next_beat:
                self._deliver((HEARTBEAT,))
                self.next_beat = now + self.period
                self.last_reason = "心跳已开启"
                self._log(actor, action, self.last_reason)
        elif action in INITIALIZATION_PRESETS:
            self._begin_transition(actor, action, cmd, now)
        elif action in ("arm", "enable_drive"):
            enable_drive = action == "enable_drive"
            require(
                (enable_drive or not lease.armed) and cmd.get("confirm") is True,
                "arm",
                "请确认启动控制",
                409,
            )
            if enable_drive:
                self._prepare_gait("平地低速", now, refresh_hold=True)
                self.last_reason = "已请求低速移动，等待步态反馈"
            else:
                self._require_drive_ready(now)
                self._reset_velocity()
                lease.armed = True
                self.next_beat = now + self.period
                self._deliver((HEARTBEAT,) + velocity_packets(ZERO))
                self.last_reason = "已启动零速保持"
            self._log(actor, action, self.last_reason)
        elif self.feedback is not None and action == "preset" and cmd.get("name") == STOP_GESTURE:
            self._stop_gesture(actor, cmd, now)
        elif action in ("velocity", "preset"):
            require(lease.transition is None, "busy", "等待当前动作结束", 409)
            if action == "velocity":
                require(lease.armed, "disarmed", "尚未启动零速保持", 409)
                target = clamp(cmd.get("velocity"), self.settings["limits"], self.settings["invert"])
                require(
                    target == ZERO or self._velocity_ready(now),
                    "motion_mode",
                    "请在自主模式下等待设备确认所选步态",
                    409,
                )
                self.velocity_deadline = cmd["issued_ns"] + self.velocity_ns
                self.velocity = target
                self.next_velocity = now + VELOCITY_PERIOD
                self._deliver(velocity_packets(target))
                self._log(actor, action, "已发送", velocity=target)
            else:
                self._run_preset(actor, cmd, now)
        else:
            raise Problem("action", "未支持的控制请求")
        return self.status(actor)

    def close(self):
        self._revoke("服务退出")
        if self.feedback is not None and self.lock.valid and not self.lock.locked:
            try:
                self.lock.store(True)
            except OSError:
                logger.exception("服务退出时无法写入运动锁")
        self.audit.close()

    def stop_watchdog(self):
        if self.lease:
            self._revoke("控制监护循环停止")
