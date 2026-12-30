"""Prepare the pinned ARM64 dependency cache on the developer machine. No robot access."""

import argparse
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import urllib.request

from deploy.host.manifest import digest, expect

ROOT = Path(__file__).resolve().parents[2]
LOCKS = ROOT / "deploy/packaging/locks"
OUT = ROOT / "out"
NICE = "gir1.2-nice-0.1_0.1.16-1_arm64.deb"
NICE_HASH = "367f4acda5db29b1db416a81422ad86d85d270945a576834a5d444ebc6d8007d"
NICE_URL = "https://ports.ubuntu.com/ubuntu-ports/pool/universe/libn/libnice/" + NICE


def pinned():
    entries = {}
    for line in (LOCKS / "arm64.sha256").read_text().splitlines():
        sha, name = line.split()
        expect(name.endswith(".whl") and "/" not in name and name not in entries, "无效的 wheel 清单")
        entries[name] = sha
    return entries


def verify_cache():
    required = pinned()
    found = {p.name for p in (OUT / "arm64").glob("*.whl")}
    expect(found == set(required), "离线依赖集不匹配 " + str(sorted(found ^ set(required))))
    for name, sha in required.items():
        expect(digest(OUT / "arm64" / name) == sha, "依赖校验失败 " + name)
    expect(digest(OUT / "arm64-gst" / NICE) == NICE_HASH, "libnice 类型库版本或校验值不匹配")
    return required


def fetch():
    wheels = OUT / "arm64"
    deb = OUT / "arm64-gst" / NICE
    wheels.mkdir(parents=True, exist_ok=True)
    deb.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=OUT) as tmp:
        staging = Path(tmp)
        for file, sha in pinned().items():
            path = wheels / file
            if path.is_file():
                expect(digest(path) == sha, "拒绝覆盖不符合清单的文件 " + file)
                continue
            package, version = file.split("-")[:2]
            args = [
                sys.executable,
                "-m",
                "pip",
                "download",
                "--dest",
                tmp,
                "--only-binary=:all:",
                "--no-deps",
                "--platform",
                "manylinux2014_aarch64",
                "--python-version",
                "3.8",
                "--implementation",
                "cp",
                "--abi",
                "cp38",
                "--disable-pip-version-check",
                package + "==" + version,
            ]
            subprocess.run(args, check=True)
            item = staging / file
            expect(item.is_file() and digest(item) == sha, "下载依赖与发布清单不符 " + file)
            item.replace(path)
        if not deb.exists():
            with urllib.request.urlopen(NICE_URL, timeout=30) as stream, (staging / NICE).open(
                "xb"
            ) as target:
                shutil.copyfileobj(stream, target)
            expect(digest(staging / NICE) == NICE_HASH, "下载的 libnice 类型库包与现场版本不符")
            (staging / NICE).replace(deb)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--offline", action="store_true", help="仅校验已有依赖，不联网")
    if not parser.parse_args().offline:
        fetch()
    print("通过校验", len(verify_cache()), "个 arm64/Python wheel 和 libnice 类型库")
