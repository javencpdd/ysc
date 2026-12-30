"""Check local authorization and rollback with a fake unit manager."""

import json
import os
from types import SimpleNamespace

import pytest

from deploy.host import motion
from deploy.host.operations import Host
from deploy.host.release import Layout
from lite3_control import __main__ as startup
from lite3_control.interlock import Interlock


def test_motion_permission_persists_and_is_scoped(tmp_path, monkeypatch):
    fs = Layout("lite3-test", tmp_path)
    fs.config.mkdir(parents=True)
    (fs.config / "control.json").write_text('{"commissioned":false}')
    actions = []
    monkeypatch.setattr(Layout, "active", lambda self: "test-live")
    monkeypatch.setattr(
        motion, "verify", lambda path, build: {"files": {"admin/deploy/host/motion.py": "test"}}
    )
    monkeypatch.setattr(motion, "local_endpoint", lambda config: "192.168.1.120")
    monkeypatch.setattr(motion, "system", lambda *args: actions.append(args))
    host = SimpleNamespace(
        fs=fs,
        preflight=lambda build: actions.append(("preflight", build)),
        v2_read=lambda build: {
            "control": dict(
                commissioned=fs.motion_override.exists(),
                locked=True,
                interlock_valid=True,
                held=False,
                sent=0,
                failed=0,
            )
        },
    )
    with pytest.raises(ValueError, match="确认"):
        motion.set_mode(host, "enable")
    assert not actions and not fs.motion_override.exists()
    result = motion.set_mode(host, "enable", confirmed=True)
    assert result["commissioned"] and result["enabled_at_boot"]
    assert fs.motion_override.relative_to(tmp_path).parts[:3] == ("etc", "systemd", "system")
    data = fs.motion_override.read_text()
    assert "RestrictAddressFamilies=AF_UNIX AF_INET" in data
    assert "IPAddressDeny" not in data and "IPAddressAllow" not in data
    assert "Environment=LITE3_MOTION_BUILD=test-live" in data
    assert actions == [
        ("preflight", "test-live"),
        ("stop", "lite3-control@lite3-test.service"),
        ("daemon-reload",),
        ("start", "lite3-control@lite3-test.service"),
    ]
    with pytest.raises(ValueError, match="先在主机停用"):
        Host(fs).check_disabled()
    legacy = fs.motion_overrides[1]
    legacy.parent.mkdir(parents=True)
    legacy.write_text(data)
    result = motion.set_mode(host, "disable")
    assert not result["commissioned"] and not result["enabled_at_boot"]
    Host(fs).check_disabled()
    assert not fs.motion_override.exists() and not legacy.exists()
    assert not json.loads((fs.config / "control.json").read_text())["commissioned"]


def test_default_authorization_and_latch_survive_process_restart(tmp_path, monkeypatch):
    fs = Layout("lite3-test", tmp_path)
    build = "test-live"
    marker = fs.motion_override
    marker.parent.mkdir(parents=True)
    marker.write_bytes(motion.override(build))
    marker.chmod(0o644)
    release = fs.release(build)
    release.mkdir(parents=True)
    (release / "manifest.json").write_text(json.dumps({"build_id": build}))
    runtime = SimpleNamespace(production=True, root=release, robot=fs.robot)
    monkeypatch.setenv("LITE3_MOTION_BUILD", build)
    monkeypatch.setattr(startup, "UNIT_DIRS", (fs.units, tmp_path / "run/systemd/system"))
    path_type = type(marker)
    read_stat = path_type.stat

    def stat_path(path, *args, **kwargs):
        original = read_stat(path, *args, **kwargs)
        if path != marker:
            return original
        fields = list(original)
        fields[4] = 0
        return os.stat_result(fields)

    monkeypatch.setattr(path_type, "stat", stat_path)
    path = tmp_path / "lock.json"
    for locked in (True, False):
        Interlock(path, fs.robot).store(locked)
        latch = Interlock(path, fs.robot)
        settings = {}
        startup.configure_authorization(runtime, settings, latch)
        assert settings["commissioned"] and latch.locked is locked
    marker.chmod(0o666)
    startup.configure_authorization(runtime, settings, latch)
    assert not settings["commissioned"] and latch.locked
