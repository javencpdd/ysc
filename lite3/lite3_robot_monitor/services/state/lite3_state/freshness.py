"""Receipt-time freshness uses only the shared boot's monotonic clock."""

from collections import deque
from dataclasses import dataclass

from lite3_contracts.snapshot import NS, PRIMARY


@dataclass(frozen=True)
class Reading:
    value: object
    when: int
    topic: str
    origin: str
    source_stamp: float
    seq: int


def ttl_ns(field, settings):
    return int(NS * settings["main_ttl" if field in PRIMARY else "status_ttl"])


def age_ms(now, when):
    return max(0, (now - when) // 1_000_000) if when is not None else None


def percentile(samples, q=0.95):
    return sorted(samples)[min(int(len(samples) * q), len(samples) - 1)] if samples else None


class TopicStats:
    def __init__(self):
        self.times = deque(maxlen=101)
        self.ages = deque(maxlen=300)
        self.total = self.gaps = 0
        self.seq = 0

    def add(self, sample, now):
        self.total += 1
        self.times.append(sample["received_mono_ns"])
        self.ages.append(age_ms(now, self.times[-1]))
        if self.seq:
            self.gaps += sample["seq"] - self.seq - 1
        self.seq = sample["seq"]

    def describe(self, now):
        age = age_ms(now, self.times[-1]) if self.times else None
        hz = 0
        if len(self.times) >= 2 and age < 1500:
            hz = (len(self.times) - 1) * NS / (self.times[-1] - self.times[0])
        return dict(
            total=self.total,
            skipped=self.gaps,
            hz=round(hz, 2),
            age_ms=age,
            p95_ingest_ms=percentile(self.ages),
            last_seq=self.seq,
        )
