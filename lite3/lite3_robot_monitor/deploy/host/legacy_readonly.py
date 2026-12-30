"""Only used to protect a frozen V1 installation during disaster recovery."""

import os
import sys

# Drop-ins also pin the target to loopback and force the old control service off.
# Reject UDP sends from this process. The two independent ROS bridges still send
# inbound status to its localhost listeners.
os.environ.update(LITE3_CTRL_ENABLED="false", LITE3_CTRL_IP="127.0.0.1", LITE3_CTRL_PORT="9")


def read_only(event, args):
    if event == "socket.sendto":
        raise PermissionError("V1 recovery mode is read-only")


sys.addaudithook(read_only)
from main import app as legacy  # noqa: E402


async def app(scope, receive, send):
    if scope["type"] == "http" and scope["method"] not in ("GET", "HEAD"):
        await send(
            {"type": "http.response.start", "status": 403, "headers": [(b"content-type", b"text/plain")]}
        )
        await send({"type": "http.response.body", "body": b"V1 recovery: read-only"})
        return
    await legacy(scope, receive, send)
