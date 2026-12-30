#!/usr/bin/env python3
"""Provision a local console without printing credentials. Deploy only accounts.json."""

import argparse
import json
import os
from pathlib import Path
import secrets
from lite3_gateway.auth import account


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    folder = args.directory
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(folder, 0o700)
    if (folder / "accounts.json").exists() or (folder / "登录信息.txt").exists():
        raise SystemExit("目标目录已有账号，请保留并复用，轮换时选择新目录")
    accounts = {}
    lines = ["Lite3 Robot Monitor · 请妥善保存，建议日常使用 ops 运维账号。", ""]
    for name, label in (
        ("ops", "运维与监控"),
        ("viewer", "只读监控"),
        ("operator", "操作人员，运动默认未投运"),
    ):
        secret = secrets.token_urlsafe(16)
        accounts[name] = account(secret, name)
        lines.extend([label, "账号 " + name, "口令 " + secret, ""])
    for filename, content in (
        ("登录信息.txt", "\n".join(lines)),
        ("accounts.json", json.dumps(accounts, indent=2)),
    ):
        with os.fdopen(
            os.open(folder / filename, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w"
        ) as handle:
            handle.write(content + "\n")


if __name__ == "__main__":
    main()
