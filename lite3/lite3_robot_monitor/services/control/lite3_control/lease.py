"""Monotonic lease for one tab of one authenticated session."""

import secrets
from dataclasses import dataclass, field

from lite3_contracts.auth import Actor
from lite3_contracts.errors import require


@dataclass
class Lease:
    owner: Actor
    expires: int
    generation: str = field(default_factory=lambda: secrets.token_urlsafe(20))
    sequence: int = 0
    armed: bool = False

    def check(self, actor, cmd, now, max_age_ns):
        require(
            actor == self.owner and cmd.get("generation") == self.generation,
            "lease_owner",
            "控制权不属于当前页面",
            409,
        )
        require(now < self.expires, "lease_expired", "控制权已到期", 409)
        seq = cmd.get("seq")
        require(
            type(seq) is int and self.sequence < seq <= 2**53 - 1,
            "out_of_order",
            "重复或过期的命令序号",
            409,
        )
        issued = cmd.get("issued_ns")
        require(
            type(issued) is int and 0 <= now - issued < max_age_ns,
            "command_expired",
            "指令已失效，请重新操作",
            409,
        )
        self.sequence = seq
