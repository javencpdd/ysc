"""Independent per-process heartbeats cannot refresh sensors."""

import json
from lite3_contracts.envelope import epoch
from lite3_contracts.errors import require
from lite3_contracts.snapshot import NS
from .freshness import age_ms

SERVICES = ("ros1-bridge", "ros2-bridge", "capture", "publishd", "control", "video")


class Registry:
    def __init__(self):
        self.entries = {}

    def report(self, peer, body, now):
        service = body.get("service")
        require(service in SERVICES and peer in ("local", service), "service", "上报服务不符", 403)
        started = body.get("started_ns")
        require(
            type(started) is int
            and 0 < started <= now
            and epoch(body.get("epoch"))
            and all(isinstance(body.get(k), str) and len(body[k]) <= 256 for k in ("state", "detail"))
            and isinstance(body.get("metrics", {}), dict)
            and len(json.dumps(body)) <= 8192,
            "health",
            "上报格式无效",
        )
        previous = self.entries.get(service)
        if previous:
            last = previous[1]
            require(
                started > last["started_ns"]
                or (started == last["started_ns"] and body["epoch"] == last["epoch"]),
                "retired",
                "已淘汰的进程",
            )
        self.entries[service] = now, body
        return True

    def describe(self, now):
        results = {}
        for service in SERVICES:
            timestamp, data = self.entries.get(service, (None, {}))
            if timestamp is None or now - timestamp > 4 * NS:
                results[service] = dict(
                    state="offline", detail="未收到服务心跳", age_ms=age_ms(now, timestamp)
                )
            else:
                results[service] = dict(
                    state=data["state"],
                    detail=data["detail"],
                    epoch=data["epoch"],
                    metrics=data.get("metrics", {}),
                    age_ms=age_ms(now, timestamp),
                )
        return results
