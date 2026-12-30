"""Configure the device's default motion authorization across boots."""

import ipaddress
import json
import subprocess
import time

from .manifest import expect, verify
from .operations import system
from .release import atomic_file, sync_dir


def local_endpoint(config):
    device = json.loads((config / "device.json").read_text())
    capture = json.loads((config / "capture.json").read_text())
    motion = ipaddress.IPv4Address(device["motion_ip"])
    private = ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
    expect(any(motion in ipaddress.ip_network(net) for net in private), "实机运动地址须为机器人内网地址")
    route = subprocess.run(
        ["ip", "-j", "-4", "route", "get", str(motion)],
        check=True,
        capture_output=True,
        text=True,
        timeout=4,
    )
    rows = json.loads(route.stdout)
    expect(
        len(rows) == 1
        and rows[0].get("dev") == capture["interface"]
        and "gateway" not in rows[0]
        and rows[0].get("type", "unicast") == "unicast",
        "实机运动地址须通过本站直连机器人网卡访问",
    )
    return str(motion)


def override(build):
    return (
        f"[Service]\nRestrictAddressFamilies=AF_UNIX AF_INET\nEnvironment=LITE3_MOTION_BUILD={build}\n"
    ).encode()


def wait_locked(host, build, commissioned):
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        try:
            status = host.v2_read(build)["control"]
        except (OSError, ValueError, KeyError, subprocess.SubprocessError):
            status = {}
        if (
            status.get("commissioned") is commissioned
            and status.get("locked") is True
            and status.get("interlock_valid") is True
            and status.get("held") is False
            and status.get("sent") == status.get("failed") == 0
        ):
            return status
        time.sleep(0.25)
    raise RuntimeError("未能确认无控制权且锁定的启动状态")


def set_mode(host, action, confirmed=False):
    fs = host.fs
    build = fs.active()
    expect(build, "没有活动的监控版本")
    unit = "lite3-control@" + fs.robot + ".service"
    path = fs.motion_override
    if action == "status":
        default_enabled = not path.is_symlink() and path.is_file() and path.read_bytes() == override(build)
        return dict(host.v2_read(build)["control"], enabled_at_boot=default_enabled)
    if action == "disable":
        system("stop", unit)
        for override_path in fs.motion_overrides:
            if override_path.exists() or override_path.is_symlink():
                override_path.unlink()
                sync_dir(override_path.parent)
        system("daemon-reload")
        system("start", unit)
        return dict(wait_locked(host, build, False), enabled_at_boot=False)

    expect(confirmed, "请完成现场准备并显式确认实机运动授权")
    expect(
        not any(p.exists() or p.is_symlink() for p in fs.motion_overrides),
        "已存在运动授权，请先查询或停用",
    )
    release = fs.release(build)
    manifest = verify(release, build)
    expect("admin/deploy/host/motion.py" in manifest["files"], "活动版本不支持实机运动授权")
    host.preflight(build)
    local_endpoint(fs.config)
    system("stop", unit)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_file(path, override(build))
        system("daemon-reload")
        system("start", unit)
        return dict(wait_locked(host, build, True), enabled_at_boot=True)
    except BaseException:
        set_mode(host, "disable")
        raise
