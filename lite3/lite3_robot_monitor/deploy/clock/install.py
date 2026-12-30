"""Run as administrator on a matching Focal/arm64 Lite3. Keep time outside V2 releases."""

import argparse
import grp
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import platform
import pwd
import re
import socket
import subprocess
from tempfile import NamedTemporaryFile, TemporaryDirectory
import time

from clock_wire import decode, encode, MAX_LINE, PORT, read_key

SOURCE = Path(__file__).resolve().parent
CONFIG = Path("/etc/lite3-clock")
PROGRAM = Path("/opt/lite3-clock")
UNITS = Path("/etc/systemd/system")
DROP = Path("/etc/systemd/timesyncd.conf.d/90-lite3-clock.conf")
SHA256 = "5558692a69cfa19ebcfbeb9e266ff401585c10385d0d7bfa61c2a16cb7101c09"


def check(condition, detail):
    if not condition:
        raise SystemExit(detail)


def run(*argv):
    subprocess.run(argv, check=True)


def system(*args):
    run("systemctl", "--no-pager", *args)


def atomic(path, data, mode=0o644, group="root"):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as output:
        output.write(data)
        os.fchown(output.fileno(), 0, grp.getgrnam(group).gr_gid)
        os.fchmod(output.fileno(), mode)
    os.replace(output.name, path)


def account(name):
    try:
        entry = pwd.getpwnam(name)
    except KeyError:
        run(
            "useradd",
            "--system",
            "--no-create-home",
            "--home-dir",
            "/nonexistent",
            "--user-group",
            "--shell",
            "/usr/sbin/nologin",
            name,
        )
        entry = pwd.getpwnam(name)
    check(
        entry.pw_uid > 0
        and entry.pw_shell == "/usr/sbin/nologin"
        and entry.pw_gid == grp.getgrnam(name).gr_gid,
        "已有同名账号，拒绝改变其权限",
    )


def chrony_config(master, monitor):
    return (
        f"bindaddress {master}\nallow {monitor}/32\nlocal stratum 10\n"
        "cmdport 0\nbindcmdaddress /run/lite3-ntp/chronyd.sock\n"
        "pidfile /run/lite3-ntp/chronyd.pid\n"
    )


def follower_config(master):
    return f"[Time]\nNTP=\nNTP={master}\nFallbackNTP=\nPollIntervalMinSec=16\nPollIntervalMaxSec=32\n"


def install_master(site, key):
    pkg = SOURCE / "chrony.deb"
    check(hashlib.sha256(pkg.read_bytes()).hexdigest() == SHA256, "chrony 包不匹配")
    if (CONFIG / "site.json").exists():
        check(json.loads((CONFIG / "site.json").read_text()) == site, "已有其他配对配置")
    if (CONFIG / "clock.key").exists():
        check(read_key(CONFIG / "clock.key") == key, "已有其他配对密钥，请复用原配对目录")
    account("lite3-clock")
    account("lite3-ntp")
    with TemporaryDirectory() as tmp:
        run("dpkg-deb", "-x", str(pkg), tmp)
        daemon = Path(tmp) / "usr/sbin/chronyd"
        run(str(daemon), "-v")
        atomic(PROGRAM / "chronyd", daemon.read_bytes(), 0o755)
        atomic(PROGRAM / "chrony.copyright", (Path(tmp) / "usr/share/doc/chrony/copyright").read_bytes())
    for name in ("server.py", "clock_wire.py", "apply_time.py"):
        atomic(PROGRAM / name, (SOURCE / name).read_bytes())
    atomic(CONFIG / "clock.key", key, 0o640, "lite3-clock")
    atomic(CONFIG / "site.json", json.dumps(site).encode(), 0o640, "lite3-clock")
    conf = chrony_config(site["motion_ip"], site["monitor_ip"])
    atomic(CONFIG / "chrony.conf", conf.encode())
    run("install", "-d", "-o", "root", "-g", "lite3-clock", "-m", "0750", "/var/lib/lite3-clock")
    for name in (
        "lite3-ntp.service",
        "lite3-clock.service",
        "lite3-clock-apply.socket",
        "lite3-clock-apply@.service",
    ):
        atomic(UNITS / name, (SOURCE / name).read_bytes())
    system("daemon-reload")
    instances = ("lite3-ntp.service", "lite3-clock-apply.socket", "lite3-clock.service")
    system("enable", *instances)
    system("restart", *instances)
    time.sleep(2)
    for unit in instances:
        system("is-active", unit)


def paired_time(site, key):
    with socket.create_connection((site["motion_ip"], PORT), timeout=3) as conn:
        with conn.makefile("rb") as f:
            challenge = decode(key, "challenge", f.readline(MAX_LINE + 1))
            check(challenge["robot"] == site["robot_id"], "授时主机身份不符")
            conn.sendall(encode(key, "request", dict(challenge, action="read")))
            result = decode(key, "result", f.readline(MAX_LINE + 1))
            check(
                result["nonce"] == challenge["nonce"] and result["robot"] == site["robot_id"],
                "对时应答不匹配",
            )
            return result["ms"] / 1000


def install_monitor(site, key, bootstrap=False):
    import ntplib

    directory = Path("/etc/lite3-monitor") / site["robot_id"]
    pair = directory / "clock.key"
    if bootstrap:
        check(not directory.exists() and not DROP.exists(), "已有安装，请使用 monitor")
    else:
        device = json.loads((directory / "device.json").read_text())
        check(
            device["robot_id"] == site["robot_id"] and device["motion_ip"] == site["motion_ip"],
            "监控台设备标识或运动主机不匹配",
        )
        if pair.exists():
            check(read_key(pair) == key, "已有其他配对密钥，请检查")
    master = site["motion_ip"]
    server = paired_time(site, key)
    reply = ntplib.NTPClient().request(master, version=4, timeout=4)
    check(
        0 < reply.stratum < 16 and reply.leap != 3 and abs(reply.tx_time - server) < 2,
        "NTP 与配对服务时间不一致，保持原设置",
    )
    check(1672531200 < server < 4102444800, "120 日期不合理，请先校准 120")
    print("已核对 120，103 将调整的秒数", round(server - time.time(), 3))
    system("is-active", "systemd-timesyncd.service")
    old = DROP.read_bytes() if DROP.exists() else None
    atomic(DROP, follower_config(master).encode())
    try:
        system("restart", "systemd-timesyncd.service")
        deadline = time.monotonic() + 55
        while time.monotonic() < deadline:
            status = subprocess.check_output(["timedatectl", "show-timesync"], text=True)
            fields = dict(row.split("=", 1) for row in status.splitlines() if "=" in row)
            sync = subprocess.check_output(
                ["timedatectl", "show", "--property=NTPSynchronized", "--value"], text=True
            )
            if (
                fields.get("ServerAddress") == master
                and sync.strip() == "yes"
                and abs(paired_time(site, key) - time.time()) < 1
            ):
                if not bootstrap:
                    atomic(pair, key, 0o640, "lite3-gateway")
                print("103 已与", master, "同步")
                return
            time.sleep(1)
        raise RuntimeError("等待授时超时")
    except BaseException:
        if old is not None:
            atomic(DROP, old)
        else:
            DROP.unlink(missing_ok=True)
        system("restart", "systemd-timesyncd.service")
        raise


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("role", choices=("master", "bootstrap", "monitor"))
    args = parser.parse_args()
    check(os.geteuid() == 0 and platform.machine() == "aarch64", "请在 arm64 设备上以管理员身份运行")
    os.umask(0o022)
    site = json.loads((SOURCE / "site.json").read_text())
    check(re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,39}", site["robot_id"]), "设备标识无效")
    addresses = [ipaddress.IPv4Address(site[k]) for k in ("motion_ip", "monitor_ip")]
    check(
        addresses[0] != addresses[1]
        and all(a.is_private and not a.is_loopback and not a.is_unspecified for a in addresses),
        "需要不同的内网地址",
    )
    index = int(args.role != "master")
    with socket.socket() as s:
        s.bind((str(addresses[index]), 0))
    key = read_key(SOURCE / "clock.key")
    if args.role == "master":
        install_master(site, key)
    else:
        install_monitor(site, key, bootstrap=args.role == "bootstrap")


if __name__ == "__main__":
    main()
