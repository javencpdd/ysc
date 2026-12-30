"""Control IPC. No network handler or optional telemetry service may own the clock."""

import asyncio
import logging

from lite3_contracts.auth import Actor
from lite3_contracts.errors import Problem, require
from lite3_ipc.runtime import Health, serve
from lite3_ipc.server import Server

logger = logging.getLogger(__name__)


class Service:
    def __init__(self, runtime, authority):
        self.runtime = runtime
        self.authority = authority
        self.health = Health(runtime, "control")
        self.server = Server(runtime, "control", "command", self.command, ["gateway"])

    async def command(self, op, body, peer):
        actor = Actor.parse(body.get("actor"))
        command = body.get("command", {})
        require(isinstance(command, dict) and "action" not in command, "command", "无效的控制请求")
        try:
            return self.authority.handle(actor, dict(command, action=op))
        except Problem as exc:
            if op not in ("status", "audit", "presets", "renew"):
                self.authority._log(actor, "denied", exc.code, operation=op[:32])
            raise

    def status(self):
        service = self.authority
        state = (
            "error"
            if not service.audit_ok
            else "disabled"
            if not service.settings["commissioned"]
            else "locked"
            if service.lock.locked
            else "active"
            if service.lease
            else "idle"
        )
        return dict(
            state=state,
            detail=service.last_reason,
            metrics={
                "timing": service.feedback.timing(service.clock()) if service.feedback is not None else {},
                "sent": service.sent,
                "failed": service.failed,
                "interlock_valid": service.lock.valid,
                "locked": service.lock.locked,
                "commissioned": service.settings["commissioned"],
                "held": service.lease is not None,
                "posture_source": service.feedback.posture_source if service.feedback is not None else None,
            },
        )

    async def watchdog(self):
        try:
            while True:
                try:
                    self.authority.tick()
                except Problem as exc:
                    logger.error("控制通道异常 %s", exc.code)
                await asyncio.sleep(0.01 if self.authority.lease else 0.05)
        finally:
            self.authority.stop_watchdog()

    async def close(self):
        self.authority.close()

    async def run(self, stopping=None):
        jobs = [self.watchdog, lambda: self.health.report(self.status)]
        feedback = self.authority.feedback
        if feedback is not None:
            jobs.append(lambda: feedback.poll(self.runtime, self.authority.clock))
            jobs.append(lambda: feedback.poll_posture(self.runtime, self.authority.clock))
        await serve([self.server], jobs, self.close, stopping)
