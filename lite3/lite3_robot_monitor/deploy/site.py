"""Prepare a named, validated first-install profile on the deployment workstation."""

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from lite3_gateway.auth import accounts_from
from .clock.prepare import config
from .host.preflight import validate
from .host.provision import CONFIG

ROOT = Path(__file__).resolve().parents[1]


def create(args, out):
    site = config(args.robot, args.master, args.monitor)
    if args.hostname and not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9.-]{0,99}", args.hostname):
        raise ValueError("请填写主机名，不含端口和协议")
    if any(c.isspace() for c in args.ros_master_uri):
        raise ValueError("ROS_MASTER_URI 不允许空白字符")
    profile = out / "site" / args.robot
    if profile.exists():
        raise FileExistsError("已有现场配置，请核对并复用 " + str(profile))
    clock_site = out / "clock" / args.robot / "site.json"
    if clock_site.exists() and json.loads(clock_site.read_text()) != site:
        raise ValueError("与已有对时目录不匹配")
    profile.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    hosts = [args.monitor, "127.0.0.1", "localhost"]
    if args.hostname and args.hostname not in hosts:
        hosts.append(args.hostname)
    updates = {
        "device": dict(robot_id=args.robot, motion_ip=args.master),
        "capture": dict(interface=args.interface),
        "gateway": dict(allowed_hosts=hosts),
        "video": dict(ice_address=args.monitor, enabled=args.video),
        "state": dict(preferred=args.source),
    }
    with TemporaryDirectory(dir=profile.parent) as work:
        folder = Path(work) / args.robot
        folder.mkdir(mode=0o700)
        for name in CONFIG:
            if name.endswith(".json"):
                value = json.loads((ROOT / "config/examples" / name).read_text())
                value.update(updates.get(Path(name).stem, {}))
                (folder / name).write_text(json.dumps(value, indent=2) + "\n")
        (folder / "ros1.env").write_text(f"ROS_MASTER_URI={args.ros_master_uri}\n")
        (folder / "ros2.env").write_text(f"ROS_DOMAIN_ID={args.ros_domain_id}\n")
        validate(ROOT, folder, offline=True)
        access = out / "access" / args.robot
        credentials = access / "accounts.json"
        if not credentials.exists():
            subprocess.run(
                [sys.executable, "-B", str(ROOT / "tools/dev/accounts.py"), str(access)], check=True
            )
        if not any(user["role"] in ("admin", "ops") for user in accounts_from(credentials).values()):
            raise ValueError("需要运维账号")
        shutil.copyfile(credentials, folder / credentials.name)
        for path in folder.iterdir():
            path.chmod(0o600)
        folder.rename(profile)
    return profile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("robot")
    parser.add_argument("--master", default="192.168.1.120")
    parser.add_argument("--monitor", default="192.168.1.103")
    parser.add_argument("--interface", default="eth0")
    parser.add_argument("--hostname")
    parser.add_argument("--source", choices=("auto", "ros1", "ros2", "sniff"), default="ros2")
    parser.add_argument("--video", action="store_true")
    parser.add_argument("--ros-master-uri", default="http://127.0.0.1:11311")
    parser.add_argument("--ros-domain-id", type=int, default=0)
    os.umask(0o077)
    print("已通过离线预检，首次安装配置目录", create(parser.parse_args(), ROOT / "out"))


if __name__ == "__main__":
    main()
