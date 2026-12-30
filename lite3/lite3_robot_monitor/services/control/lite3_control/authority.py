"""Single-writer control state machine. Each transition runs to completion on one event loop."""

from dataclasses import asdict
import logging
import sqlite3
import time

from lite3_contracts.errors import Problem, require

from .lease import Lease
from .protocol import BY_NAME, HEARTBEAT, PRESETS, SOFT_STOP, preset_packets, velocity_packets
from .velocity import ZERO, check_settings, clamp

NS = 1_000_000_000
logger = logging.getLogger(__name__)


class Authority:
    def __init__(self, settings, output, interlock, audit, clock=time.monotonic_ns):
        check_settings(settings)
        self.settings = settings
        self.clock = clock
        self.output = output
        self.lock = interlock
        self.audit = audit
        self.lease_ns = int(settings["lease_seconds"] * NS)
        self.velocity_ns = int(settings["velocity_seconds"] * NS)
        self.period = int(settings["heartbeat_seconds"] * NS)
        self.lease = None
        self.velocity = ZERO
        self.velocity_deadline = 0
        self.next_beat = 0
        self.sent = self.failed = 0
        self.last_reason = "未启用"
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
            except OSError:
                self.failed += 1
                if stop_on_failure:
                    break
        return count

    def _reset_velocity(self):
        self.velocity = ZERO
        self.velocity_deadline = 0

    def _revoke(self, reason, record=True):
        previous = self.lease
        self.lease = None
        self._reset_velocity()
        self.last_reason = reason
        if previous and previous.armed:
            count = self._send(velocity_packets(ZERO), stop_on_failure=False)
            if count != 3:
                self.last_reason += "，零速未全部发送"
        self.output.close()
        if previous and record:
            self._log(previous.owner, "release", self.last_reason)

    def _deliver(self, packets):
        if self._send(packets) != len(packets):
            self._revoke("指令发送失败")
            raise Problem("transport", "指令发送失败，已撤销控制权", 503)

    def tick(self):
        """Independent of HTTP. A heartbeat never extends a command or an operator lease."""
        now = self.clock()
        if not self.lease:
            return
        if now >= self.lease.expires:
            self._revoke("控制租约已过期")
            return
        if not self.lease.armed:
            return
        if self.velocity != ZERO and now >= self.velocity_deadline:
            self._reset_velocity()
            self._deliver(velocity_packets(ZERO))
            self._log(self.lease.owner, "velocity_timeout", "速度已清零")
        if self.lease and now >= self.next_beat:
            self.next_beat = now + self.period
            self._deliver((HEARTBEAT,))
            if self.velocity != ZERO:
                self._deliver(velocity_packets(self.velocity))

    def status(self, actor):
        lease = self.lease
        now = self.clock()
        owned = bool(lease and lease.owner == actor)
        return {
            "robot_id": self.lock.robot,
            "commissioned": self.settings["commissioned"],
            "interlock_valid": self.lock.valid,
            "locked": self.lock.locked,
            "audit_ok": self.audit_ok,
            "owned": owned,
            "held": bool(lease),
            "armed": bool(lease and lease.armed),
            "owner": lease.owner.name if lease and actor.role != "viewer" else None,
            "remaining_ms": max(0, (lease.expires - now) // 1_000_000) if lease else 0,
            "clock_ns": now,
            "limits": self.settings["limits"],
            "invert": self.settings["invert"],
            "velocity": self.velocity,
            "last_reason": self.last_reason,
            "last_stop": self.last_stop,
            "sent": self.sent,
            "failed": self.failed,
        }

    def emergency_stop(self, actor):
        """Latch locally first. Transport delivery cannot attest physical stop."""
        actor.allow("ops", "operator")
        self.lease = None
        self._reset_velocity()
        self.last_reason = "急停锁定"
        try:
            self.lock.store(True)
        except OSError:
            self.last_reason = "急停已在本进程锁定，持久化失败"
        zero_count = soft_count = 0
        if self.settings["commissioned"]:
            zero_count = self._send(velocity_packets(ZERO) * 3, stop_on_failure=False)
            soft_count = self._send((SOFT_STOP, SOFT_STOP), stop_on_failure=False)
        self.output.close()
        self.last_stop = {
            "zero_sent": zero_count,
            "stop_sent": soft_count,
            "confirmed": None,
            "persisted": self.lock.valid,
        }
        self._log(actor, "estop", self.last_reason, **self.last_stop)
        return self.status(actor)

    def handle(self, actor, cmd):
        action = cmd.get("action")
        if action == "estop":
            return self.emergency_stop(actor)
        self.tick()
        if action == "status":
            return self.status(actor)
        if action == "presets":
            return [asdict(p) for p in PRESETS]
        if action == "audit":
            actor.allow("ops", "operator")
            return self.audit.recent()
        if action == "disconnect":
            if self.lease and self.lease.owner.session == actor.session:
                self._revoke("会话已注销")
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
            self.last_reason = "已解锁，控制仍禁用"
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
            require(cmd.get("confirm") is True, "confirm", "需要明确申请控制权")
            self.lease = Lease(actor, now + self.lease_ns)
            self.last_reason = "待命"
            self._log(actor, action, self.last_reason)
            require(self.lease is not None, "audit", "审计不可用", 503)
            return dict(self.status(actor), generation=self.lease.generation)
        lease = self.lease
        require(lease is not None, "lease", "请重新申请控制权", 409)
        lease.check(actor, cmd, now, self.velocity_ns if action == "velocity" else 2 * NS)
        if action == "release":
            self._revoke("已释放")
        elif action == "renew":
            lease.expires = now + self.lease_ns
        elif action == "arm":
            require(not lease.armed and cmd.get("confirm") is True, "arm", "请确认启动零速保持", 409)
            self._reset_velocity()
            lease.armed = True
            self.next_beat = now + self.period
            self._deliver((HEARTBEAT,) + velocity_packets(ZERO))
            self.last_reason = "已启动零速保持"
            self._log(actor, action, self.last_reason)
        elif action in ("velocity", "preset"):
            require(lease.armed, "disarmed", "尚未启动零速保持", 409)
            if action == "velocity":
                target = clamp(cmd.get("velocity"), self.settings["limits"], self.settings["invert"])
                self.velocity_deadline = cmd["issued_ns"] + self.velocity_ns
                self.velocity = target
                self._deliver(velocity_packets(target))
                self._log(actor, action, "已发送", velocity=target)
            else:
                name = cmd.get("name")
                preset = BY_NAME.get(name) if isinstance(name, str) else None
                require(
                    preset is not None and cmd.get("confirm") is True, "preset", "仅允许确认后的预置指令"
                )
                self._reset_velocity()
                packets = preset_packets(preset)
                self._deliver(velocity_packets(ZERO) + packets)
                self._log(
                    actor,
                    action,
                    "已发送，设备反馈未知",
                    name=name,
                    code=hex(preset.code),
                    packets=[p.hex() for p in packets],
                )
        else:
            raise Problem("action", "未支持的控制请求")
        return self.status(actor)

    def close(self):
        self._revoke("服务退出")
        self.audit.close()
