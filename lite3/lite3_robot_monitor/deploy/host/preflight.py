#!/usr/bin/env python3
"""Check the release and profiles locally. Never send motion commands or bind a live port."""

import argparse
import ipaddress
import json
import os
from pathlib import Path
import platform
import socket
import ssl
import subprocess
import sys

if __package__:
    from .manifest import ROBOT, expect, verify
else:
    from manifest import ROBOT, expect, verify


def validate(root, config, offline=False):
    from lite3_contracts.config import Runtime
    from lite3_contracts.topics import subscriptions
    from lite3_gateway.auth import accounts_from
    from lite3_ros_adapter.environment import command, options

    expect(ROBOT.fullmatch(config.name), "无效的设备目录")
    rt = Runtime(root=root, settings=config, production=True)
    files = ("control", "state", "publishers", "gateway", "capture", "video")
    for name in ("device", *files):
        expect((config / (name + ".json")).is_file(), "请显式提供设备配置 " + name + ".json")
    values = {name: rt.load(name) for name in files}
    gateway = values["gateway"]
    video = values["video"]
    control = values["control"]
    for ver in ("ros1", "ros2"):
        expect((config / (ver + ".env")).is_file(), "缺少 " + ver + ".env")
        subscriptions(rt.device, values["publishers"], ver)
        options(rt, ver)
        if not offline and Path(values["publishers"]["setup"][ver]).exists():
            for task in ("bridge", "publisher"):
                command(rt, values["publishers"], ver, task)
    expect(control["commissioned"] is False, "现场配置须保持未投运，实机授权由主机管理命令处理")
    expect(control["invert"] == [False, True, False], "设备方向映射不符合本机验收记录")
    expect(not gateway["allow_guest"], "设备网关需要登录")
    if video["enabled"]:
        low, high = video["ice_min_port"], video["ice_max_port"]
        expect(
            not any(
                low <= port <= high or port == video["discovery_port"]
                for port in (control["port"], values["capture"]["port"])
            ),
            "视频端口与设备端口冲突",
        )
        expect(video["ice_address"] in gateway["allowed_hosts"], "视频与网关地址不匹配")
        expect(video["max_viewers"] <= 4 and video["max_branches"] <= 2, "超过本机验证的并发上限")
    if not offline:
        expect(platform.machine() == "aarch64" and sys.version_info[:2] == (3, 8), "系统架构或解释器不匹配")
        socket.if_nametoindex(values["capture"]["interface"])
        accounts = accounts_from(config / "accounts.json")
        expect(any(entry["role"] in ("ops", "admin") for entry in accounts.values()), "缺少运维账号")
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(str(config / "tls.crt"), str(config / "tls.key"))
        cert = str(config / "tls.crt")
        # Use the same trust anchor and address as the post-switch health check.
        address = gateway["host"]
        if address in ("0.0.0.0", "::"):
            address = "127.0.0.1"
        try:
            ipaddress.ip_address(address)
            flag = "-verify_ip"
        except ValueError:
            flag = "-verify_hostname"
        subprocess.run(
            ["openssl", "verify", "-CAfile", cert, "-purpose", "sslserver", flag, address, cert],
            stdout=subprocess.DEVNULL,
            check=True,
        )
        for path in (config / "accounts.json", config / "tls.key"):
            expect(not path.stat().st_mode & 0o007, "凭据权限过宽")
    return dict(
        robot=rt.robot,
        primary=values["state"]["preferred"],
        video=video["enabled"],
        port=gateway["port"],
        control=False,
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("config", type=Path)
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    meta = verify(root, root.name)
    os.environ["LITE3_ROS_DIR"] = str(root / "ros")
    result = validate(root, args.config.resolve(), args.offline)
    print(json.dumps(dict(result, version=meta["build_id"], offline=args.offline)))


if __name__ == "__main__":
    main()
