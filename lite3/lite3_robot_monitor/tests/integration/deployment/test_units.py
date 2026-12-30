"""D01: static unit checks plus systemd's offline verifier where available."""

import json
import os
from pathlib import Path
import shutil
import subprocess

import pytest

from deploy.host.manifest import SERVICES, UNITS
from lite3_contracts.config import Runtime


ROOT = Path(__file__).resolve().parents[3]
UNITS_DIR = ROOT / "deploy/systemd"


def test_complete_unit_set_and_restart_boundaries():
    assert {path.name for path in UNITS_DIR.iterdir()} == set(UNITS)
    target = (UNITS_DIR / "lite3-monitor@.target").read_text()
    required = {f"lite3-{name}@%i.service" for name in SERVICES}
    assert (
        set(next(s.split("=", 1)[1] for s in target.splitlines() if s.startswith("Wants=")).split())
        == required
    )
    assert "WantedBy=multi-user.target" in target
    for service in SERVICES:
        unit = (UNITS_DIR / ("lite3-" + service + "@.service")).read_text()
        for line in (
            "PartOf=lite3-monitor@%i.target",
            "Restart=on-failure",
            "KillMode=mixed",
            "User=lite3-" + service,
            "Group=lite3-ipc",
            "NoNewPrivileges=yes",
            "RuntimeDirectory=lite3-monitor/%i/" + service,
            "ProtectSystem=strict",
            "ExecStart=/opt/lite3-monitor/current/bin/launch " + service + " %i",
        ):
            assert line in unit.splitlines()
        assert "transfer_ros2" not in unit and "/home/" not in unit
        assert ("CAP_NET_RAW" in unit) == (service == "capture")
        assert ("AF_PACKET" in unit) == (service == "capture")
        if service in ("state", "control"):
            assert "RestrictAddressFamilies=AF_UNIX" in unit.splitlines()
        if service == "control":
            assert "StateDirectoryMode=0700" in unit
        if service == "video":
            assert "MemoryMax=" in unit and "CPUQuota=" in unit
            assert "CacheDirectory=lite3-monitor/%i/video" in unit.splitlines()
        assert not any("lite3-gateway@" in line for line in unit.splitlines())


def test_systemd_analyze_in_isolation(tmp_path):
    if not shutil.which("systemd-analyze"):
        pytest.skip("构建机没有 systemd-analyze")
    for name in UNITS:
        body = (UNITS_DIR / name).read_text()
        # No systemd unit is installed. Substitute the executable location only.
        (tmp_path / name).write_text(
            body.replace("/opt/lite3-monitor/current/bin/launch", str(ROOT / "deploy/host/launch"))
        )
    proc = subprocess.run(
        ["systemd-analyze", "verify", *[str(tmp_path / name) for name in UNITS]],
        env=dict(os.environ, SYSTEMD_UNIT_PATH=str(tmp_path) + ":", LC_ALL="C"),
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert proc.returncode == 0, proc.stderr
    assert not [
        line
        for line in proc.stderr.splitlines()
        if "lite3-" in line and ("Unknown" in line or "Failed" in line)
    ]


def test_site_configuration_does_not_silently_enable_outputs(tmp_path):
    site = tmp_path / "lite3-01"
    shutil.copytree(ROOT / "config/examples", site)
    rt = Runtime(root=ROOT, settings=site, production=True)
    assert rt.load("control")["commissioned"] is False and rt.load("control")["invert"] == [
        False,
        True,
        False,
    ]
    assert not rt.load("video")["enabled"] and rt.load("video")["default_profile"] == "p15"
    assert rt.load("gateway")["tls"] is True and rt.load("gateway")["allow_guest"] is False
    (site / "gateway.json").write_text('{"tls":false}')
    with pytest.raises(ValueError, match="TLS"):
        rt.load("gateway")
    (site / "publishers.json").write_text(json.dumps(dict(native=False, status_input="native")))
    with pytest.raises(ValueError, match="原生"):
        rt.load("publishers")
    (site / "device.json").write_text('{"robot_id":"other"}')
    with pytest.raises(ValueError, match="标识"):
        Runtime(root=ROOT, settings=site, production=True)
