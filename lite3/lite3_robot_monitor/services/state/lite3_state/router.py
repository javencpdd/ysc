"""A single device-wide preference and deterministic, asymmetric failover."""

from lite3_contracts.errors import require
from lite3_contracts.snapshot import MODES, NS


class Router:
    def __init__(self, settings, candidates, now, instance):
        self.cfg, self.inputs = settings, candidates
        self.preferred = settings["preferred"]
        self.instance = instance
        self.changes = 0
        self.active = None
        self.source_epoch = 0
        self.started = now
        self.reason = "等待首选话题"
        self.decide(now)

    @property
    def revision(self):
        return self.instance + "-" + str(self.changes)

    @property
    def order(self):
        first = self.cfg["auto_first"] if self.preferred == "auto" else self.preferred
        return (first, "ros1" if first == "ros2" else "ros2")

    def switch(self, source, reason, restart=False):
        if source == self.active and not restart:
            return
        if self.active == "sniff" and source != "sniff":
            self.inputs["sniff"].discard()
        self.active, self.reason = source, reason
        self.source_epoch += 1

    def preference(self, preference, revision, now):
        require(preference in MODES, "mode", "不支持的选源方式")
        require(revision == self.revision, "conflict", "选源状态已变化，请刷新", 409)
        if self.preferred == preference:
            return
        self.preferred = preference
        self.changes += 1
        if preference == "sniff":
            self.switch("sniff", "手动固定旁路")
            self.reason = "手动固定旁路"
            return
        self.started = now
        actual = next((k for k in self.order if self.inputs[k].fresh(now)), None)
        reason = "等待 ROS 主话题"
        if actual:
            reason = (
                "手动调整优先级"
                if actual == self.order[0]
                else f"首选 {self.order[0].upper()} 暂无新鲜主话题，使用次选"
            )
        self.switch(actual, reason)
        self.reason = reason

    def decide(self, now):
        if self.preferred == "sniff":
            self.switch("sniff", "手动固定旁路")
            return
        order = self.order
        if self.active is None:
            if self.inputs[order[0]].fresh(now):
                self.switch(order[0], "首选主话题可用")
            elif now - self.started >= self.cfg["startup_seconds"] * NS:
                if self.inputs[order[1]].fresh(now):
                    self.switch(order[1], "首选未就绪，使用次选")
                else:
                    self.switch("sniff", "双 ROS 无新鲜主话题")
            return
        for source in order:
            if source == self.active:
                break
            candidate = self.inputs[source]
            if candidate.fresh(now) and candidate.recovery >= self.cfg["recovery_frames"]:
                self.switch(source, "高优先级主话题已稳定")
                return
        if self.active == "sniff":
            return
        current = self.inputs[self.active]
        if current.fresh(now):
            return
        if current.last_main is not None and now - current.last_main < self.cfg["stale_seconds"] * NS:
            return
        other = next((k for k in order if k != self.active and self.inputs[k].fresh(now)), None)
        self.switch(other or "sniff", "当前主话题断流" if other else "双 ROS 主话题已断流")

    def describe(self, now):
        return dict(
            preferred=self.preferred,
            active=self.active,
            revision=self.revision,
            reason=self.reason,
            epoch=self.source_epoch,
            order=list(self.order) if self.preferred != "sniff" else ["sniff"],
            candidates={k: v.describe(now) for k, v in self.inputs.items()},
        )
