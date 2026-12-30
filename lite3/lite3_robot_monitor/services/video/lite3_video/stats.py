"""Bounded, payload-free counters. Only steady ten-second windows count for rate checks."""

from collections import deque
import threading
import time


class Rate:
    def __init__(self):
        self.total = self.bytes = self.peak10 = 0
        self.recent = deque(maxlen=1024)
        self.started = time.monotonic_ns()
        self.lock = threading.Lock()
        self.paced = 0

    def wait_output(self, fps, stopped):
        """Avoid a codec completion burst without dropping interdependent H.264 data.

        One streaming thread produces this branch. The leaky raw-input queue stays
        isolated from other profiles while we wait for the oldest frame to expire.
        """
        with self.lock:
            now = time.monotonic_ns()
            self._prune(now)
            if len(self.recent) < 10 * fps:
                return not stopped.is_set()
            delay = self.recent[0][0] + 10_000_000_000 - now
            self.paced += 1
        return not stopped.wait(delay / 1e9)

    def frame(self, amount=0):
        now = time.monotonic_ns()
        with self.lock:
            self.total += 1
            self.bytes += amount
            self.recent.append((now, amount))
            self._prune(now)
            self.peak10 = max(self.peak10, len(self.recent))

    def _prune(self, now):
        while self.recent and self.recent[0][0] <= now - 10_000_000_000:
            self.recent.popleft()

    def describe(self):
        now = time.monotonic_ns()
        with self.lock:
            self._prune(now)
            dt = min(10.0, max(0.5, (now - self.started) / 1e9))
            return dict(
                frames=self.total,
                bytes=self.bytes,
                peak10=self.peak10,
                paced=self.paced,
                fps=round(len(self.recent) / dt, 2),
                bps=int(8 * sum(n for _, n in self.recent) / dt),
                age_ms=(now - self.recent[-1][0]) // 1_000_000 if self.recent else None,
            )
