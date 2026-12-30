"""Build a private, offline clock kit for one Lite3. Reuse its key on redeployment."""

import argparse
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
DEB = "chrony_3.5-6ubuntu6.2_arm64.deb"
URL = "https://ports.ubuntu.com/ubuntu-ports/pool/main/c/chrony/" + DEB
SHA256 = "5558692a69cfa19ebcfbeb9e266ff401585c10385d0d7bfa61c2a16cb7101c09"


def config(robot, master, monitor):
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,39}", robot):
        raise ValueError("设备 ID 不合法")
    addresses = [ipaddress.IPv4Address(a) for a in (master, monitor)]
    if addresses[0] == addresses[1] or any(
        a.is_unspecified or a.is_multicast or a.is_loopback or not a.is_private for a in addresses
    ):
        raise ValueError("需要两个独立的机器人内网地址")
    return dict(robot_id=robot, motion_ip=master, monitor_ip=monitor)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("robot")
    parser.add_argument("--master", default="192.168.1.120")
    parser.add_argument("--monitor", default="192.168.1.103")
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    site = config(args.robot, args.master, args.monitor)
    path = ROOT / "out/clock" / args.robot
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    cfg = path / "site.json"
    if cfg.exists() and json.loads(cfg.read_text()) != site:
        raise SystemExit("设备 ID 对应的地址已改变，请核对现场配置")
    profile = ROOT / "out/site" / args.robot
    if profile.exists():
        device = json.loads((profile / "device.json").read_text())
        gateway = json.loads((profile / "gateway.json").read_text())
        if (device["robot_id"], device["motion_ip"]) != (
            args.robot,
            args.master,
        ) or args.monitor not in gateway["allowed_hosts"]:
            raise SystemExit("对时地址与现场配置不匹配")
    deb = path.parent / "chrony.deb"
    if not deb.exists() and not args.offline:
        with tempfile.TemporaryDirectory(dir=path) as temp:
            tmp = Path(temp) / DEB
            subprocess.run(["curl", "-fsSL", "--max-time", "60", URL, "-o", str(tmp)], check=True)
            if hashlib.sha256(tmp.read_bytes()).hexdigest() != SHA256:
                raise SystemExit("软件包校验失败")
            tmp.replace(deb)
    if not deb.is_file() or hashlib.sha256(deb.read_bytes()).hexdigest() != SHA256:
        raise SystemExit("chrony 安装包校验失败")
    cfg.write_text(json.dumps(site) + "\n")
    key = path / "clock.key"
    if not key.exists():
        with key.open("xb") as stream:
            stream.write(secrets.token_bytes(32))
    if key.stat().st_mode & 0o077 or key.stat().st_size != 32:
        raise SystemExit("配对文件权限或长度不符")
    files = [ROOT / "packages/contracts/lite3_contracts/clock_wire.py"]
    files.extend(Path(__file__).with_name(name) for name in ("server.py", "apply_time.py", "install.py"))
    files.extend(sorted(Path(__file__).with_name("systemd").iterdir()))
    for file in files:
        shutil.copyfile(file, path / file.name)
    shutil.copyfile(deb, path / "chrony.deb")
    sums = [
        f"{hashlib.sha256(f.read_bytes()).hexdigest()}  {f.name}"
        for f in sorted(path.iterdir())
        if f.name != "SHA256SUMS" and f.is_file()
    ]
    (path / "SHA256SUMS").write_text("\n".join(sums) + "\n")
    print("离线对时目录", path)


if __name__ == "__main__":
    main()
