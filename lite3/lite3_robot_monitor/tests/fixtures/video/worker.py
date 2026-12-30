"""Synthetic child for testing worker isolation with no media libraries or camera."""

import asyncio
import socket
import sys

from lite3_contracts.errors import Problem
from lite3_video.worker import communicate


class Synthetic:
    def __init__(self, device, cfg):
        self.peers = {}
        self.count = 0

    async def offer(self, sid, profile):
        if profile == "absent":
            raise Problem("media", "没有输入", 503)
        if profile == "blocked":
            await asyncio.sleep(30)
        self.count = 1
        self.peers[sid] = profile
        return "test"

    async def answer(self, sid, sdp):
        assert self.peers[sid]

    async def prepare_change(self, sid, profile):
        self.peers[sid] = profile

    async def release(self, sid):
        self.peers.pop(sid, None)

    def describe(self):
        return dict(
            inputs=1,
            source_starts=self.count,
            peers=len(self.peers),
            branches={p: {} for p in self.peers.values()},
        )

    def metrics(self, sid):
        return dict(profile=self.peers[sid])

    def error(self, sid):
        return None

    async def poll(self):
        pass

    async def close(self):
        pass


if __name__ == "__main__":
    asyncio.run(communicate(socket.socket(fileno=int(sys.argv[1])), Synthetic))
