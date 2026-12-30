"""Service-level role checks. Actors are supplied by the gateway over a local, restricted socket."""

from dataclasses import dataclass

from .errors import require

ROLES = ("viewer", "ops", "operator", "admin")


@dataclass(frozen=True)
class Actor:
    name: str
    role: str
    session: str
    tab: str

    @classmethod
    def parse(cls, data):
        keys = ("name", "role", "session", "tab")
        require(
            isinstance(data, dict)
            and all(isinstance(data.get(k), str) and 0 < len(data[k]) <= 128 for k in keys)
            and data["role"] in ROLES,
            "unauthorized",
            "请先登录",
            401,
        )
        return cls(*(data[k] for k in keys))

    def allow(self, *roles):
        require(self.role == "admin" or self.role in roles, "forbidden", "当前账号没有操作权限", 403)
