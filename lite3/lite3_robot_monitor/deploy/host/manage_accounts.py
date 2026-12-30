"""Manage one installed console's local accounts from the 103 administrator terminal."""

import argparse
import fcntl
import getpass
import json
import os
from pathlib import Path
import re
import sys
from tempfile import NamedTemporaryFile
import warnings


def arguments(values=None):
    parser = argparse.ArgumentParser(description="管理 103 上的监控台账号")
    parser.add_argument("robot", help="已安装的设备 ID")
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("list", help="查询账号、角色和视频权限")
    add = actions.add_parser("add", help="新增账号并设置口令")
    update = actions.add_parser("update", help="修改账号、角色、视频权限或重置口令")
    delete = actions.add_parser("delete", help="删除账号")
    for command in (add, update, delete):
        command.add_argument("name")
    for command in (add, update):
        command.add_argument(
            "--role", choices=("ops", "viewer", "operator", "admin"), required=command == add
        )
        command.add_argument("--video", choices=("on", "off"))
    update.add_argument("--rename", metavar="NEW_NAME")
    update.add_argument("--password", action="store_true", help="交互输入新口令")
    return parser.parse_args(values)


def read_password():
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        password = getpass.getpass("新口令：")
        if not 12 <= len(password) <= 128:
            raise ValueError("口令须为 12 至 128 个字符")
        if password != getpass.getpass("再次输入："):
            raise ValueError("两次输入的口令不同")
    return password


def manage(layout, args, password_prompt=read_password):
    from deploy.host.release import atomic_file, sync_dir
    from lite3_gateway.auth import account, accounts_from

    path = layout.config / "accounts.json"
    if path.is_symlink() or not path.is_file():
        raise ValueError("没有有效的账号配置文件")
    entries = accounts_from(path)
    if args.action == "list":
        for name, record in sorted(entries.items()):
            print(name, record["role"], "视频开启" if record["video"] else "视频关闭", sep="\t")
        return

    name = args.name
    destination = getattr(args, "rename", None) or name
    if not all(re.fullmatch(r"[A-Za-z0-9_.-]{1,40}", value) for value in (name, destination)):
        raise ValueError("账号名须为 1 至 40 个字母、数字、下划线、点或连字符")
    if args.action == "add":
        if name in entries:
            raise ValueError("账号已存在")
        entries[name] = dict(role=args.role, video=args.video != "off")
    else:
        if name not in entries:
            raise ValueError("账号不存在")
        original = entries.pop(name)
        if args.action == "update":
            if destination in entries:
                raise ValueError("新账号名已存在")
            if not (args.rename or args.role or args.video or args.password):
                raise ValueError("请指定要修改的字段")
            original["role"] = args.role or original["role"]
            if args.video is not None:
                original["video"] = args.video == "on"
            entries[destination] = original

    if not any(record["role"] in ("ops", "admin") for record in entries.values()):
        raise ValueError("至少保留一个 ops 或 admin 账号")
    if args.action == "add" or getattr(args, "password", False):
        entry = entries[destination]
        entries[destination] = account(password_prompt(), entry["role"], entry["video"])

    metadata = path.stat()
    with NamedTemporaryFile(dir=layout.backup, prefix="accounts-", suffix=".json", delete=False) as backup:
        backup.write(path.read_bytes())
        backup.flush()
        os.fsync(backup.fileno())
    sync_dir(layout.backup)
    atomic_file(
        path,
        (json.dumps(entries, indent=2) + "\n").encode("utf-8"),
        0o640,
        metadata.st_uid,
        metadata.st_gid,
    )
    print("已保存，原配置备份在", backup.name)
    print("在维护时段重启 lite3-gateway@" + layout.robot + " 使变更生效")


def main():
    args = arguments()
    if os.geteuid() != 0:
        raise SystemExit("请以 103 的设备管理员身份执行")
    try:
        with Path("/run/lock/lite3-monitor.deploy").open("a") as guard:
            fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
            release = Path("/opt/lite3-monitor/current").resolve(strict=True)
            sys.path[:0] = [
                str(release / "admin"),
                str(release / "env/gateway"),
                str(release / "env/common"),
            ]
            from deploy.host.release import Layout

            layout = Layout(args.robot)
            layout.check_robot()
            manage(layout, args)
    except BlockingIOError:
        raise SystemExit("正在进行部署或账号维护，请稍后再试") from None
    except (getpass.GetPassWarning, EOFError, KeyboardInterrupt):
        raise SystemExit("口令输入取消，请通过交互式 SSH 终端操作") from None
    except (OSError, ValueError) as error:
        raise SystemExit(str(error)) from None


if __name__ == "__main__":
    main()
