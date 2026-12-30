#!/usr/bin/env python3
"""Reinstall the actual tarball below a temporary prefix without root or service changes."""

import argparse
import ast
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from deploy.host.manifest import BUILD, SERVICES, executable, expect, verify
from deploy.host.release import Layout, install

ROOT = Path(__file__).resolve().parents[2]


def check(build):
    expect(BUILD.fullmatch(build), "构建号无效")
    source = ROOT / "out/release"
    archive = source / (build + ".tar.gz")
    digest = (source / (archive.name + ".sha256")).read_text().split()[0]
    with TemporaryDirectory(prefix="lite3-bundle-") as tmp:
        fs = Layout("test-only", Path(tmp))
        expect(install(fs, archive, digest) == build, "解包版本不匹配")
        expect(fs.active() is None and not fs.config.exists(), "安装改动了现场设置")
        release = fs.release(build)
        meta = verify(release, build)
        for required in ("defaults/fastdds-udp.xml", "docs/operations/performance.md"):
            expect(required in meta["files"], "当前版本缺少 " + required)
        scripts = native = python = 0
        for filename in meta["files"]:
            entry = release / filename
            expect(entry.stat().st_mode & 0o777 == (0o755 if executable(filename) else 0o644), filename)
            if filename.endswith(".so"):
                header = entry.read_bytes()[:20]
                expect(
                    header[:6] == b"\x7fELF\x02\x01" and header[18:20] == b"\xb7\x00",
                    "需要 AArch64 小端 ELF 库 " + filename,
                )
                native += 1
            elif executable(filename) or filename.endswith(".sh"):
                subprocess.run(["bash", "-n", str(entry)], check=True)
                scripts += 1
            elif filename.endswith(".py"):
                ast.parse(entry.read_bytes(), filename=filename, feature_version=(3, 8))
                python += 1
        for key in SERVICES:
            service = release / "env" / key
            own = "lite3_ros_adapter" if key.endswith("-bridge") else "lite3_" + key
            expect((service / own / "__init__.py").is_file(), "独立服务前缀缺失 " + key)
        expect(native >= 1 and scripts >= 1 and python >= 1, "缺少原生库或运行脚本")
        return dict(
            build=build,
            sha256=digest,
            entries=len(meta["files"]),
            arm64_libraries=native,
            shell_scripts=scripts,
            python38_syntax=python,
            services=len(SERVICES),
            active=False,
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("build")
    print(json.dumps(check(parser.parse_args().build)))
