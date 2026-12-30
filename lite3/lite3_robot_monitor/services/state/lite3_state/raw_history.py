"""Bounded troubleshooting data containing only validated telemetry, never network headers."""

from collections import deque
from lite3_contracts.envelope import UDP_TOPICS


class History:
    def __init__(self, limit):
        self.rows = deque(maxlen=limit)
        self.overwritten = 0

    def clear(self):
        self.rows.clear()
        self.overwritten = 0

    def record(self, item):
        if not isinstance(item, dict):
            return
        code = item.get("code")
        data = item.get("data")
        if not isinstance(code, str) or code not in UDP_TOPICS or not isinstance(data, str):
            return
        if not 0 < len(data) <= 440 or any(c not in "0123456789abcdef" for c in data):
            return
        if not all(type(item.get(k)) is int for k in ("seq", "when")):
            return
        self.overwritten += int(len(self.rows) == self.rows.maxlen)
        self.rows.append(dict(code=code, data=data, seq=item["seq"], when=item["when"]))

    def describe(self, now):
        return dict(
            overwritten=self.overwritten,
            rows=[
                dict(
                    code=r["code"],
                    data=r["data"],
                    seq=r["seq"],
                    age_ms=max(0, (now - r["when"]) // 1000000),
                )
                for r in reversed(self.rows)
            ],
        )
