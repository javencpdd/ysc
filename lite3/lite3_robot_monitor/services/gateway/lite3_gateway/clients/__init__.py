"""One bounded connection per operation class. Stops and control traffic are independent of reads."""

import asyncio
from dataclasses import asdict

from lite3_contracts.errors import Problem
from lite3_ipc.client import Client


class Services:
    def __init__(self, runtime):
        self.rt = runtime
        self.read = Client(runtime, "state", "read", 0.9)
        self.snapshots = Client(runtime, "state", "read", 0.35)
        self.admin = Client(runtime, "state", "admin", 1.0)
        self.publish = Client(runtime, "publishd", "admin", 3.5)
        self.publish_read = Client(runtime, "publishd", "admin", 1.0)
        self.control = Client(runtime, "control", "command", 0.65)
        self.stop = Client(runtime, "control", "command", 0.7)
        self.control_info = Client(runtime, "control", "command", 1)
        self.video = Client(runtime, "video", "session", 5.0)
        self.video_info = Client(runtime, "video", "session", 1.2)

    def signal(self):
        return Client(self.rt, "video", "session", 5.0)

    async def revoke(self, user):
        if not user:
            return
        actor = asdict(user.actor("session-close"))

        async def request(service, op):
            try:
                await service.call(op, actor=actor)
            except Problem:
                pass

        await asyncio.gather(request(self.stop, "disconnect"), request(self.video_info, "disconnect"))

    def close(self):
        for client in vars(self).values():
            if isinstance(client, Client):
                client.close()
