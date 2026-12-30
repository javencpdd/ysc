"""Commit a change at a complete encoded keyframe without creating another WebRTC peer."""

import asyncio
import threading
import time


class Handoff:
    def __init__(self, profile, peer):
        self.peer = peer
        self.current = profile
        self.target = None
        self.guard = threading.Lock()

    def select(self, profile):
        with self.guard:
            self.target = profile

    def frame(self, profile, frame, is_key):
        # During a switch, both hardware branches call from different streaming
        # threads. Never enqueue an old delta frame after the new keyframe.
        with self.guard:
            if self.current == profile:
                self.peer.frame(frame)
            elif profile == self.target and is_key and self.peer.frame(frame):
                self.current, self.target = profile, None

    async def wait(self, profile, timeout=2.15):
        deadline = time.monotonic() + timeout
        while True:
            with self.guard:
                if self.current == profile:
                    return True
                if time.monotonic() >= deadline:
                    self.target = None
                    return False
            await asyncio.sleep(0.012)
