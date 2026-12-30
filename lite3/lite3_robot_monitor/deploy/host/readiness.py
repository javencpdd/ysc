#!/usr/bin/env python3
"""Read-only acceptance helper, executed as gateway. No control or publisher admin access."""

import asyncio
import json
import sys

from lite3_contracts.config import Runtime
from lite3_ipc.client import Client


async def check():
    rt = Runtime()
    read = Client(rt, "state", "read", 1.5)
    try:
        health = await read.call("health")
        snapshot = await read.call("snapshot")
        fields = snapshot["fields"]
        services = health["services"]
        result = {
            "ready": health["ready"],
            "active": health["active"],
            "robot": rt.robot,
            "source_epoch": snapshot["source_epoch"],
            "instance": snapshot["instance_id"],
            "angles": len(fields["joint_angle"]["value"] or []),
            "fresh": [k for k in ("imu", "odometry", "joint_angle") if fields[k]["quality"] == "fresh"],
            "services": {k: v["state"] for k, v in services.items()},
            "control": services["control"].get("metrics", {}),
            "publishers": services["publishd"].get("metrics", {}).get("workers"),
            "receivers": services["capture"].get("metrics", {}).get("receivers"),
            "video": {
                k: services["video"].get("metrics", {}).get(k, 0)
                for k in ("peers", "viewers", "inputs", "workers")
            },
        }
        print(json.dumps(result))
    finally:
        read.close()


if __name__ == "__main__":
    try:
        asyncio.run(check())
    except Exception as exc:
        print(type(exc).__name__, file=sys.stderr)
        sys.exit(1)
