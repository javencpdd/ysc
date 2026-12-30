"""Provision service identities and first installation settings. Upgrades retain operator choices."""

import grp
import json
import os
from pathlib import Path
import pwd
import shutil
import subprocess
import tempfile

from .manifest import SERVICES, expect
from .release import atomic_file, seed_lock, sync_dir


CONFIG = (
    "device.json",
    "capture.json",
    "control.json",
    "state.json",
    "publishers.json",
    "gateway.json",
    "video.json",
    "ros1.env",
    "ros2.env",
)
KEYS = ("accounts.json", "tls.key", "tls.crt")


def identities():
    try:
        grp.getgrnam("lite3-ipc")
    except KeyError:
        subprocess.run(["groupadd", "--system", "lite3-ipc"], check=True)
    for service in SERVICES:
        login = "lite3-" + service
        try:
            entry = pwd.getpwnam(login)
        except KeyError:
            subprocess.run(
                [
                    "useradd",
                    "--system",
                    "--no-create-home",
                    "--home-dir",
                    "/nonexistent",
                    "--user-group",
                    "--shell",
                    "/usr/sbin/nologin",
                    login,
                ],
                check=True,
            )
            entry = pwd.getpwnam(login)
        expect(
            entry.pw_uid != 0
            and entry.pw_shell == "/usr/sbin/nologin"
            and entry.pw_dir == "/nonexistent"
            and grp.getgrgid(entry.pw_gid).gr_name == login,
            "不兼容的既有系统用户 " + login,
        )


def generate_tls(target, config):
    hosts = json.loads((config / "gateway.json").read_text())["allowed_hosts"]
    import ipaddress
    import re

    names = []
    for host in hosts:
        expect(isinstance(host, str) and re.fullmatch(r"[A-Za-z0-9.-]{1,100}", host), "非法证书名称")
        try:
            ipaddress.IPv4Address(host)
            names.append("IP:" + host)
        except ValueError:
            names.append("DNS:" + host)
    subprocess.run(
        [
            "openssl",
            "req",
            # Ubuntu 20.04's default req section adds v3_ca. With OpenSSL
            # 1.1.1 that would duplicate the explicit CA:FALSE constraint.
            "-config",
            "/dev/stdin",
            "-x509",
            "-newkey",
            "rsa:3072",
            "-sha256",
            "-nodes",
            "-days",
            "825",
            "-subj",
            "/CN=Lite3 Robot Monitor",
            "-addext",
            "subjectAltName=" + ",".join(names),
            "-addext",
            "basicConstraints=critical,CA:FALSE",
            "-addext",
            "extendedKeyUsage=serverAuth",
            "-keyout",
            str(target / "tls.key"),
            "-out",
            str(target / "tls.crt"),
        ],
        input=b"[req]\ndistinguished_name=dn\n[dn]\n",
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    cert = str(target / "tls.crt")
    subprocess.run(
        ["openssl", "verify", "-purpose", "sslserver", "-CAfile", cert, cert],
        check=True,
        stdout=subprocess.DEVNULL,
    )


def write_settings(layout, site):
    shared = grp.getgrnam("lite3-ipc").gr_gid
    gateway = grp.getgrnam("lite3-gateway").gr_gid
    layout.config.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=layout.config.parent) as work:
        profile = Path(work) / layout.robot
        profile.mkdir(mode=0o700)
        for key in (*CONFIG, "accounts.json"):
            path = site / key
            expect(
                path.is_file() and not path.is_symlink() and path.stat().st_size <= 65536,
                "现场文件缺失或无效 " + key,
            )
            atomic_file(
                profile / key, path.read_bytes(), 0o640, 0, gateway if key == "accounts.json" else shared
            )
        expect(
            json.loads((profile / "device.json").read_text())["robot_id"] == layout.robot,
            "设备 ID 与配置不匹配",
        )
        # A site may supply both files. A newly generated key never leaves the robot.
        pair = [(site / k).is_file() for k in ("tls.key", "tls.crt")]
        expect(pair[0] == pair[1], "需要同时提供证书与密钥")
        certs = site
        if not pair[0]:
            generate_tls(Path(work), profile)
            certs = Path(work)
        for name in ("tls.key", "tls.crt"):
            path = certs / name
            expect(not path.is_symlink() and path.stat().st_size <= 65536, "拒绝读取无效证书文件")
            atomic_file(
                profile / name, path.read_bytes(), 0o640, 0, gateway if name == "tls.key" else shared
            )
        os.chown(profile, 0, shared)
        profile.chmod(0o750)
        profile.rename(layout.config)
        sync_dir(layout.config.parent)


def provision(layout, site):
    identities()
    ipc = grp.getgrnam("lite3-ipc").gr_gid
    uid = pwd.getpwnam("lite3-control").pw_uid
    if not layout.config.exists():
        expect(site is not None, "首次安装需要指定现场配置目录")
        write_settings(layout, site)
    expect(not layout.config.is_symlink(), "配置目录不得为符号链接")
    seed_lock(layout, (uid, ipc))
    layout.backup.mkdir(mode=0o700, parents=True, exist_ok=True)
    layout.backup.chmod(0o700)
    return layout.config


def snapshot_config(layout, folder):
    dest = folder / "settings"
    dest.mkdir(mode=0o700)
    for name in CONFIG + KEYS:
        path = layout.config / name
        expect(path.is_file() and not path.is_symlink(), "配置文件异常 " + name)
        shutil.copyfile(path, dest / name)
        (dest / name).chmod(0o600)


def restore_config(layout, folder, owner=None):
    # Keep the active TLS certificate and account lifecycle across software rollback.
    uid, group = owner or (0, grp.getgrnam("lite3-ipc").gr_gid)
    for name in CONFIG:
        atomic_file(layout.config / name, (folder / "settings" / name).read_bytes(), 0o640, uid, group)
