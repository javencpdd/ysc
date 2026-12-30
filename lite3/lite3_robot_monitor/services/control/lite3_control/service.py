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
                "sent": service.sent,
                "failed": service.failed,
                "interlock_valid": service.lock.valid,
                "locked": service.lock.locked,
                "commissioned": service.settings["commissioned"],
                "held": service.lease is not None,
            },
        )

    async def watchdog(self):
        while True:
            try:
                self.authority.tick()
            except Problem as exc:
                logger.error("控制通道异常 %s", exc.code)
            await asyncio.sleep(0.015 if self.authority.lease else 0.05)

    async def close(self):
        self.authority.close()

    async def run(self, stopping=None):
        await serve(
            [self.server], [self.watchdog, lambda: self.health.report(self.status)], self.close, stopping
        )
