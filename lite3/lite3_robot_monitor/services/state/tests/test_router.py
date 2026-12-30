"""Boundary times and operator revisions are independent of the producer payload."""

from unittest.mock import Mock

import pytest

from lite3_contracts.config import Runtime
from lite3_contracts.errors import Problem
from lite3_contracts.snapshot import NS
from lite3_state.router import Router


def test_selection_grace_and_recovery_threshold(tmp_path):
    sources = {k: Mock(recovery=0, last_main=None) for k in ("ros1", "ros2", "sniff")}
    for entry in sources.values():
        entry.fresh.return_value = False
    cfg = Runtime(settings=tmp_path).load("state")
    t = 100 * NS
    router = Router(cfg, sources, t, "instance")
    sources["ros1"].fresh.return_value = True
    deadline = t + int(cfg["startup_seconds"] * NS)
    router.decide(deadline - 1)
    assert router.active is None
    router.decide(deadline)
    assert router.active == "ros1"
    sources["ros2"].fresh.return_value = True
    sources["ros2"].recovery = cfg["recovery_frames"] - 1
    router.decide(deadline + 1)
    assert router.active == "ros1"
    sources["ros2"].recovery += 1
    router.decide(deadline + 2)
    assert router.active == "ros2"
    for item in sources.values():
        item.fresh.return_value = False
    sources["ros2"].last_main = deadline + 2
    fallback = deadline + 2 + cfg["stale_seconds"] * NS
    router.decide(fallback - 1)
    assert router.active == "ros2"
    router.decide(fallback)
    assert router.active == "sniff"
    prior = router.revision
    router.preference("sniff", prior, fallback + 1)
    sources["ros2"].fresh.return_value = True
    router.decide(fallback + 30 * NS)
    assert router.active == "sniff"
    with pytest.raises(Problem, match="选源状态已变化"):
        router.preference("auto", prior, fallback + 31 * NS)
    router.preference("auto", router.revision, fallback + 31 * NS)
    assert router.active == "ros2"
    sources["sniff"].discard.assert_called_once()
