from collections import Counter


class Diagnostics:
    def __init__(self):
        self.count = Counter()
        self.bad = Counter()
        self.replaced = Counter()
        self.published = Counter()
        self.batch_limit = self.kernel_drops = self.opens = 0

    def describe(self):
        return dict(
            received=dict(self.count),
            rejected=dict(self.bad),
            replaced=dict(self.replaced),
            decoded=dict(self.published),
            batch_limit=self.batch_limit,
            kernel_drops=self.kernel_drops,
            opens=self.opens,
        )
