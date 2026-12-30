"""Filesystem and recovery scenarios use a real, isolated directory and a fake unit manager."""

import io
import json
import os
from pathlib import Path
import tarfile

import pytest

from deploy.host.manifest import ADMIN, ROS_RUNTIME, SERVICES, UNITS, WEB_PAGES, digest, inventory, verify
from deploy.host.operations import Host, LEGACY, check_state, check_v1
from deploy.host.provision import CONFIG, KEYS, restore_config
from deploy.host.release import Layout, install, point, seed_lock, unpack
from deploy.host.transition import Transition


def archive(tmp, build):
    root = tmp / build
    contents = [
        "bin/launch",
        "bin/ros-env.sh",
        "bin/preflight.py",
        "bin/manifest.py",
        "bin/readiness.py",
        "docs/operations/usage.md",
        "docs/operations/deployment.md",
        "docs/operations/ros.md",
        "docs/operations/ros-troubleshooting.md",
        "docs/operations/migration.md",
        "contracts/http/openapi.yaml",
        "contracts/state/snapshot.schema.json",
        "env/girepository/Nice-0.1.typelib",
        "env/common/lite3_ipc/runtime.py",
        *ROS_RUNTIME,
        "ros/noetic/share/lite3_msgs/msg/RobotStatus.msg",
        "ros/foxy/share/lite3_msgs/msg/RobotStatus.msg",
        "web/assets/app.js",
        *["admin/deploy/host/" + name for name in ADMIN],
        *["units/" + unit for unit in UNITS],
    ]
    for service in SERVICES:
        key = (
            "lite3_ros_adapter/bridge_service.py"
            if service.endswith("-bridge")
            else "lite3_" + service + "/__main__.py"
        )
        contents.append("env/" + service + "/" + key)
    for key in CONFIG:
        if key.endswith(".json"):
            contents.extend(["defaults/" + key, "contracts/config/" + key[:-5] + ".schema.json"])
    for rel in contents:
        entry = root / rel
        entry.parent.mkdir(parents=True, exist_ok=True)
        entry.write_text(build)
    (root / "web/index.html").write_text('<script src="/assets/app.js"></script>')
    web = {"index.html": dict(file="assets/app.js", isEntry=True, dynamicImports=WEB_PAGES)}
    for key in WEB_PAGES:
        asset = "assets/" + Path(key).stem + ".js"
        (root / "web" / asset).write_text(build)
        web[key] = dict(file=asset, isDynamicEntry=True)
    (root / "web-assets.json").write_text(json.dumps(web))
    data = dict(
        schema=2, machine="aarch64", python="3.8", services=SERVICES, build_id=build, files=inventory(root)
    )
    (root / "manifest.json").write_text(json.dumps(data))
    dest = tmp / (build + ".tar.gz")
    with tarfile.open(dest, "w:gz") as output:
        for item in sorted(root.rglob("*")):
            if item.is_file():
                output.add(item, arcname=str(item.relative_to(root)))
    return dest


class FakeHost(Host):
    failed = None
    active = None
    legacy = True

    def check_before(self, active):
        assert active == self.active
        return dict(v1=self.legacy, vendor=100)

    def preflight(self, build, profile=None):
        verify(self.fs.release(build), build)
        assert (profile or self.fs.config).is_dir()

    def quiesce(self, active, prior):
        self.active = None
        self.legacy = False

    def boot(self, build):
        assert not self.legacy
        self.active = build

    def quiet_v2(self):
        self.active = None

    def start_v1(self):
        assert self.fs.active() is None
        self.legacy = True

    def stop_recovery(self):
        self.legacy = False

    def reload(self):
        pass

    def check(self, build, *args, **kwargs):
        assert self.fs.active() == build == self.active and not self.legacy
        assert all((self.fs.units / unit).read_text() == build for unit in UNITS)
        if self.failed == build:
            raise RuntimeError("未收到新鲜帧")
        return build


@pytest.fixture
def site(tmp_path, monkeypatch):
    fs = Layout("lite3-test", tmp_path / "another site")
    fs.config.mkdir(parents=True)
    for file in CONFIG + KEYS:
        (fs.config / file).write_text(file)
    fs.units.mkdir(parents=True)
    for name in LEGACY:
        (fs.units / name).write_text("legacy")
    seed_lock(fs)
    assert json.loads((fs.control / "interlock.json").read_text())["locked"]
    monkeypatch.setattr(
        "deploy.host.transition.restore_config",
        lambda fs, folder: restore_config(fs, folder, (os.getuid(), os.getgid())),
    )
    for build in ("release-a", "release-b"):
        item = archive(tmp_path, build)
        assert install(fs, item, digest(item)) == build
    return Transition(FakeHost(fs))


def test_switch_config_and_recover_preserve_lock_and_new_credentials(site):
    fs = site.fs
    assert site.activate("release-a") == "release-a"
    assert site.activate("release-b") == "release-b"
    (fs.config / "state.json").write_text("changed")
    (fs.config / "accounts.json").write_text("rotated")
    (fs.control / "interlock.json").write_text("latched")
    assert site.rollback() == "release-a"
    assert (fs.config / "state.json").read_text() == "state.json"
    assert (fs.config / "accounts.json").read_text() == "rotated"
    assert not seed_lock(fs) and (fs.control / "interlock.json").read_text() == "latched"
    assert not site.pending.exists()


def test_failed_health_reverts_all_units_and_rolls_back_to_protected_v1(site):
    assert site.activate("release-a") == "release-a"
    site.host.failed = "release-b"
    with pytest.raises(RuntimeError, match="新鲜帧"):
        site.activate("release-b")
    assert site.host.active == "release-a"
    assert site.rollback() == {"build": "v1", "mode": "read-only"}
    assert not any((site.fs.units / name).exists() for name in UNITS)
    assert all((site.fs.units / name).read_text() == "legacy" for name in LEGACY)
    assert site.host.legacy


def test_break_during_switch_requires_and_supports_recovery(site):
    site.activate("release-a")
    site._snapshot("release-a", "release-b", dict(v1=False, vendor=100))
    point(site.fs.current, site.fs.release("release-b"))
    with pytest.raises(ValueError, match="未结束"):
        site.activate("release-b")
    assert site.recover() == "release-a" and site.recover() is None


def test_corruption_detected_before_downtime(site, tmp_path):
    site.activate("release-a")
    (site.fs.release("release-b") / "web/assets/app.js").write_text("changed")
    with pytest.raises(ValueError, match="校验"):
        site.activate("release-b")
    with pytest.raises(ValueError, match="校验值"):
        install(site.fs, tmp_path / "release-b.tar.gz", "0" * 64)
    assert site.host.active == site.fs.active() == "release-a"


@pytest.mark.parametrize(
    "name,symbolic", [("../app", False), ("/var/lib/forbidden", False), ("bin/launch", True)]
)
def test_only_ordinary_members_allowed(tmp_path, name, symbolic):
    path = tmp_path / "invalid.tar.gz"
    with tarfile.open(path, "w:gz") as tar:
        info = tarfile.TarInfo(name)
        if symbolic:
            info.type = tarfile.SYMTYPE
            info.linkname = "elsewhere"
        tar.addfile(info, io.BytesIO())
    with pytest.raises(ValueError):
        unpack(path, tmp_path / "extract")


def test_gate_rejects_active_control_and_wrong_primary():
    status = dict(
        enabled=False,
        heartbeat_running=False,
        lease_remaining=0,
        current_velocity=dict(x=0, y=0, yaw=0),
        velocity_invert=dict(x=False, y=True, yaw=False),
    )
    check_v1(status)
    for delta in [
        dict(enabled=True),
        dict(heartbeat_running=True),
        dict(lease_remaining=2),
        dict(current_velocity={}),
    ]:
        with pytest.raises(ValueError):
            check_v1(dict(status, **delta))
    states = {name: "idle" for name in SERVICES}
    states.update(control="disabled", video="disabled")
    sample = dict(
        active="ros2",
        robot="test",
        ready=True,
        angles=12,
        fresh=["imu"],
        services=states,
        control=dict(sent=0, failed=0, locked=True, held=False, interlock_valid=True, commissioned=False),
        receivers=0,
        publishers=dict(ros1="off", ros2="off"),
        video={"inputs": 0},
    )
    check_state(sample, "test", "ros2", boot=True)
    default_motion = dict(
        sample,
        services=dict(states, control="idle"),
        control=dict(sample["control"], locked=False, commissioned=True),
    )
    check_state(default_motion, "test", "ros2", boot=True, motion=True)
    for change in (dict(sent=1), dict(held=True), dict(interlock_valid=False)):
        invalid = dict(default_motion, control=dict(default_motion["control"], **change))
        with pytest.raises(ValueError):
            check_state(invalid, "test", "ros2", boot=True, motion=True)
    for delta in [
        dict(active="sniff"),
        dict(angles=11),
        dict(control=dict(sample["control"], locked=False)),
        dict(control=dict(sample["control"], held=True)),
        dict(video=dict(workers=1)),
        dict(publishers={"ros2": "on"}),
    ]:
        with pytest.raises(ValueError):
            check_state(dict(sample, **delta), "test", "ros2", boot=True)


def test_device_binding_and_offline_maintenance_entry(site):
    fs = site.fs
    fs.check_robot(register=True)
    fs.check_robot()
    with pytest.raises(ValueError, match="实例"):
        Layout("other", fs.prefix).check_robot(register=True)
    admin = fs.release("release-a") / "admin/deploy/host"
    for filename in ("activate.sh", "entry", "recover.sh", "verify.sh", "rollback.sh"):
        assert os.access(admin / filename, os.X_OK)


def test_rollback_of_corrupt_release_uses_saved_manifest_and_discards_bad_target(site):
    (site.fs.config / "control.json").write_text('{"commissioned": false}')
    site.activate("release-a")
    site.activate("release-b")
    (site.fs.release("release-b") / "bin/readiness.py").write_text("changed")
    assert site.rollback() == "release-a"
    assert site.host.active == site.fs.active() == "release-a"
    assert site.rollback() == {"build": "v1", "mode": "read-only"}


def test_corrupt_backup_does_not_stop_live_services(site):
    site.activate("release-a")
    site.activate("release-b")
    (site.fs.release("release-a") / "bin/launch").write_text("changed")
    with pytest.raises(ValueError, match="校验"):
        site.rollback()
    assert site.host.active == site.fs.active() == "release-b"
    assert not site.pending.exists()


def test_power_loss_during_final_journal_write(site):
    site.activate("release-a")
    previous = site.latest.read_text()
    site._snapshot("release-a", "release-b", dict(v1=False, vendor=100))
    point(site.fs.current, site.fs.release("release-b"))
    site.latest.write_bytes(site.pending.read_bytes())
    assert site.recover() == "release-a" and site.latest.read_text() == previous
    assert site.rollback()["build"] == "v1"


def test_guard_all_legacy_entries(site):
    site.host.guard_v1()
    for unit in LEGACY:
        config = (site.fs.units / (unit + ".d") / "90-v2-recovery.conf").read_text()
        assert "ConditionPathExists=!/opt/lite3-monitor/current" in config
        if unit == LEGACY[0]:
            assert "LITE3_CTRL_ENABLED=false" in config and "legacy_readonly:app" in config


@pytest.mark.parametrize(
    "absent",
    [
        "web/assets/VideoPage.js",
        "ros/noetic/lib/lite3_ros1/publisher.py",
        "ros/foxy/lib/liblite3_msgs__rosidl_typesupport_c.so",
    ],
)
def test_incomplete_build_fails_even_if_inventory_is_consistent(tmp_path, absent):
    archive(tmp_path, "test-release")
    root = tmp_path / "test-release"
    (root / absent).unlink()
    manifest = root / "manifest.json"
    content = json.loads(manifest.read_text())
    content["files"] = inventory(root)
    manifest.write_text(json.dumps(content))
    with pytest.raises(ValueError, match="缺少"):
        verify(root)
