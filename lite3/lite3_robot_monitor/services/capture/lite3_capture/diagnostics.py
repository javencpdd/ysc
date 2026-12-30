from collections import Counter


class Diagnostics:
    def __init__(self):
        self.count = Counter()
        self.bad = Counter()
        self.replaced = Counter()
        self.published = Counter()
        self.batch_limit = self.kernel_drops = self.opens = 0

        self.last_status = None
        self.max_gap_ms = self.max_decode_ms = 0

    def record_status(self, received, now):
        if self.last_status is not None:
            self.max_gap_ms = max(self.max_gap_ms, (received - self.last_status) // 1_000_000)
        self.last_status = received
        self.max_decode_ms = max(self.max_decode_ms, (now - received) // 1_000_000)

    def describe(self):
        return dict(
            received=dict(self.count),
            rejected=dict(self.bad),
            replaced=dict(self.replaced),
            decoded=dict(self.published),
            batch_limit=self.batch_limit,
            kernel_drops=self.kernel_drops,
            opens=self.opens,
            max_status_decode_age_ms=self.max_decode_ms,
            max_decoded_status_gap_ms=self.max_gap_ms,
        )
