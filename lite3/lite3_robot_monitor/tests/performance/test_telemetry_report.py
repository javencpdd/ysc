"""Test that only the steady sampling interval enters device load statistics."""

import json

import pytest

from tests.performance.telemetry_report import summarize


def window(tmp_path, case, passed=True):
    labels = dict(case=case, viewers=0)
    events = [
        dict(event="begin", at=1, source="sniff" if case == "fallback" else "ros2", **labels),
        dict(event="end", at=14, seconds=10, refresh_hz=0, gateway={}, clients=[], errors={}, **labels),
    ]
    if passed:
        events.append(dict(event="pass", build="example", **labels))
    log = tmp_path / "test.jsonl"
    log.write_text("".join(json.dumps(line) + "\n" for line in events))
    return log


def sample(t):
    process = dict(start=1, tree_ticks=10 * t, tree_rss=2**20, children=[])
    return dict(
        at=t * 1000,
        mono_ns=t * 10**9,
        cpu_idle=50 * t,
        cpu_total=100 * t,
        hz=100,
        memory=dict(MemAvailable=2**20, MemTotal=2**21),
        thermal={},
        devices={},
        net={},
        processes={"gateway": process, "ros2-bridge": None},
    )


def test_shutdown_time_and_inactive_bridges_are_excluded(tmp_path):
    counters = [sample(t) for t in range(15)]
    result = summarize(window(tmp_path, "fallback"), counters)
    assert result["h103_seconds"] == 10
    assert result["h103_gateway_cpu_pct"] == 10
    assert result["p95_age_ms"] is None
    with pytest.raises(ValueError, match="进程退出"):
        summarize(window(tmp_path, "idle"), counters)


def test_incomplete_run_cannot_be_accepted(tmp_path):
    with pytest.raises(ValueError, match="通过标记"):
        summarize(window(tmp_path, "idle", passed=False), [])
    with pytest.raises(ValueError, match="覆盖不足"):
        summarize(window(tmp_path, "fallback"), [sample(1), sample(7)])
