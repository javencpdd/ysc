"""Site administrator entry point. Never accepts arbitrary unit names or launch commands."""

import argparse
import fcntl
import json
import os
from pathlib import Path
import subprocess

from .operations import Host
from .manifest import expect, verify
from .motion import set_mode
from .provision import provision
from .release import Layout, install
from .transition import Transition


def main():
    parser = argparse.ArgumentParser()
    actions = parser.add_subparsers(dest="action", required=True)
    install_cmd = actions.add_parser("install")
    activate = actions.add_parser("activate")
    check = actions.add_parser("verify")
    motion = actions.add_parser("motion")
    for command in (
        install_cmd,
        activate,
        check,
        motion,
        actions.add_parser("rollback"),
        actions.add_parser("recover"),
    ):
        command.add_argument("robot")
    install_cmd.add_argument("archive", type=Path)
    install_cmd.add_argument("sha256")
    install_cmd.add_argument("--site", type=Path)
    activate.add_argument("build")
    motion.add_argument("mode", choices=("enable", "disable", "status"))
    motion.add_argument("--confirm", action="store_true", help="现场管理员确认实机授权")
    for command in (activate, check):
        command.add_argument("--source", choices=("ros1", "ros2", "sniff"))
    check.add_argument("--idle", action="store_true", help="要求冷启动双发布关闭且无观众")
    args = parser.parse_args()
    expect(os.geteuid() == 0, "请以设备管理员身份执行")
    os.umask(0o022)
    fs = Layout(args.robot)
    host = Host(fs)
    transition = Transition(host)
    with Path("/run/lock/lite3-monitor.deploy").open("a") as guard:
        fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.action != "install" or (fs.base / "robot-id").exists():
            fs.check_robot()
        if args.action == "install":
            build = install(fs, args.archive, args.sha256)
            provision(fs, args.site)
            host.preflight(build)
            fs.check_robot(register=True)
            subprocess.run(
                ["openssl", "x509", "-in", str(fs.config / "tls.crt"), "-noout", "-fingerprint", "-sha256"],
                check=True,
            )
            result = {"installed": build, "active": fs.active()}
        elif args.action == "activate":
            result = transition.activate(args.build, args.source)
        elif args.action == "rollback":
            result = transition.rollback()
        elif args.action == "recover":
            result = transition.recover()
        elif args.action == "motion":
            if args.mode == "enable":
                expect(not transition.pending.exists(), "请先完成版本切换恢复")
            result = set_mode(host, args.mode, confirmed=args.confirm)
        else:
            active = fs.active()
            expect(active is not None, "没有活动的 V2")
            verify(fs.release(active), active)
            result = host.check(active, args.source, boot=args.idle)
        print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
