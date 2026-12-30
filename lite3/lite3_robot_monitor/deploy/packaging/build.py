#!/usr/bin/env python3
"""Create one offline, immutable release. Only allowlisted artifacts are copied."""

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory

from deploy.host.manifest import (
    ADMIN,
    BUILD,
    SCHEMA,
    SERVICES,
    UNITS,
    digest,
    executable,
    expect,
    inventory,
    verify,
)
from .fetch import NICE, verify_cache

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "out"
LOCKS = ROOT / "deploy/packaging/locks"


def copy(src, dest):
    expect(src.is_file() and not src.is_symlink(), "缺少或拒绝复制 " + str(src))
    dest.parent.mkdir(exist_ok=True, parents=True)
    shutil.copyfile(src, dest)
    dest.chmod(0o644)


def runtime(root):
    requirements = verify_cache()
    projects = {"common": ["protocol", "contracts", "ipc"]}
    for name in SERVICES:
        projects[name] = ["ros-adapter"] if name.endswith("-bridge") else [name]
    projects["publishd"].append("ros-adapter")
    for key, names in projects.items():
        target = root / "env" / key
        lock = LOCKS / (key + "-py38.txt")
        args = [
            sys.executable,
            "-m",
            "pip",
            "--isolated",
            "install",
            "--disable-pip-version-check",
            "--quiet",
            "--no-cache-dir",
            "--no-index",
            "--target",
            str(target),
            "--no-compile",
            "--no-deps",
            "--only-binary=:all:",
            "--platform",
            "manylinux2014_aarch64",
            "--python-version",
            "3.8",
            "--implementation",
            "cp",
            "--abi",
            "cp38",
            "--find-links",
            str(OUT / "wheels"),
        ]
        if lock.is_file():
            args += ["--find-links", str(OUT / "arm64"), "-r", str(lock)]
        subprocess.run(args + ["lite3-" + name + "==2.0.0" for name in names], check=True)
        # Entry points run through bin/launch. Never ship generated shebangs.
        for directory in ("bin", "tests", "test", "__pycache__"):
            for item in list(target.rglob(directory)):
                if item.is_dir() and not item.is_symlink():
                    shutil.rmtree(item)
    repo = OUT / "arm64-gst"
    with TemporaryDirectory(dir=OUT) as work:
        subprocess.run(["dpkg-deb", "-x", str(repo / NICE), work], check=True)
        usr = Path(work) / "usr"
        copy(
            usr / "lib/aarch64-linux-gnu/girepository-1.0/Nice-0.1.typelib",
            root / "env/girepository/Nice-0.1.typelib",
        )
        copy(usr / "share/doc/gir1.2-nice-0.1/copyright", root / "docs/licenses/libnice")
    return requirements


def ros(root):
    with tarfile.open(OUT / "ros/runtime-arm64.tgz", "r:gz") as bundle:
        for item in bundle:
            path = Path(item.name)
            expect(
                item.isfile()
                and len(path.parts) > 2
                and path.parts[0] == "ros"
                and path.parts[1] in ("noetic", "foxy")
                and ".." not in path.parts,
                "不允许的 ROS 条目",
            )
            target = root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as output:
                shutil.copyfileobj(bundle.extractfile(item), output)
            if target.suffix == ".so":
                elf = target.read_bytes()[:20]
                expect(elf[:4] == b"\x7fELF" and elf[18:20] == b"\xb7\x00", "不是 arm64 ELF 文件")
    for dist, src, dest in (
        ("noetic", "lite3_ros1/scripts", "lib/lite3_ros1"),
        ("foxy", "lite3_ros2/lite3_ros2", "lib/python3.8/site-packages/lite3_ros2"),
    ):
        for file in ("bridge.py", "publisher.py"):
            expect(
                digest(ROOT / "ros" / dist / "src" / src / file)
                == digest(root / "ros" / dist / dest / file),
                "ROS 入口需重新构建",
            )
        msg = "lite3_msgs/msg/RobotStatus.msg"
        expect(
            digest(OUT / "ros" / dist / "src" / msg) == digest(root / "ros" / dist / "share" / msg),
            "ROS 消息需重新构建",
        )


def assemble(root, build):
    runtime_files = runtime(root)
    ros(root)
    copy(OUT / "web/.vite/manifest.json", root / "web-assets.json")
    for unit in UNITS:
        copy(ROOT / "deploy/systemd" / unit, root / "units" / unit)
    for script in ("launch", "ros-env.sh", "preflight.py", "manifest.py", "readiness.py"):
        copy(ROOT / "deploy/host" / script, root / "bin" / script)
    (root / "bin/launch").chmod(0o755)
    # Older releases remain valid without these administrative tools.
    for name in (*ADMIN, "manage_accounts.py", "motion.py", "monitorctl"):
        rel = "admin/deploy/host/" + name
        copy(ROOT / "deploy/host" / name, root / rel)
        if executable(rel):
            (root / rel).chmod(0o755)
    for source, dest, suffixes in [
        ("out/web", "web", {".html", ".js", ".css", ".svg", ".woff2", ".png"}),
        ("contracts", "contracts", {".json", ".yaml"}),
        ("config/defaults", "defaults", {".json", ".xml"}),
        ("config/examples", "examples", {".json", ".env"}),
        ("deploy/packaging/locks", "locks", {".txt", ".sha256"}),
        ("docs/operations", "docs/operations", {".md"}),
    ]:
        parent = ROOT / source
        for item in sorted(parent.rglob("*")):
            if item.is_file() and item.suffix in suffixes:
                copy(item, root / dest / item.relative_to(parent))
    for item in root.rglob("*"):
        if item.is_file():
            content = item.read_bytes()
            expect(
                str(ROOT).encode() not in content and b"/home/ysc/lite3-v2-" not in content,
                "构建机路径泄漏 " + str(item.relative_to(root)),
            )
    meta = dict(
        schema=SCHEMA,
        build_id=build,
        machine="aarch64",
        python="3.8",
        ros=["noetic", "foxy"],
        services=SERVICES,
        dependencies=runtime_files,
        wheels={p.name: digest(p) for p in sorted((OUT / "wheels").glob("lite3_*-2.0.0-*.whl"))},
        web_lock=digest(ROOT / "apps/web/package-lock.json"),
        files=inventory(root),
    )
    (root / "manifest.json").write_text(json.dumps(meta, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    verify(root, build)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("build_id")
    build = parser.parse_args().build_id
    expect(BUILD.fullmatch(build), "版本号不合法")
    base = OUT / "release"
    base.mkdir(parents=True, exist_ok=True)
    dest = base / build
    archive = base / (build + ".tar.gz")
    expect(not dest.exists() and not archive.exists(), "不能重写已存在版本")
    with TemporaryDirectory(dir=base) as work:
        root = Path(work) / build
        root.mkdir()
        assemble(root, build)
        package = Path(work) / archive.name
        with tarfile.open(package, "x:gz", compresslevel=6) as bundle:
            for item in sorted(root.rglob("*")):
                if item.is_file():
                    info = bundle.gettarinfo(str(item), arcname=str(item.relative_to(root)))
                    info.uid = info.gid = 0
                    info.uname = info.gname = "root"
                    info.mode = 0o755 if executable(info.name) else 0o644
                    info.mtime = 0
                    with item.open("rb") as data:
                        bundle.addfile(info, data)
        root.rename(dest)
        package.rename(archive)
    total = digest(archive)
    (base / (archive.name + ".sha256")).write_text(total + "  " + archive.name + "\n")
    print(archive.name, total)


if __name__ == "__main__":
    main()
