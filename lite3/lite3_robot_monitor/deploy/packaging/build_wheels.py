#!/usr/bin/env python3
"""Build each project's pure Python wheel from an isolated source tree."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "out"


def build():
    OUT.mkdir(exist_ok=True)
    output = OUT / "wheels"
    output.mkdir(exist_ok=True)
    sources = []
    with TemporaryDirectory(dir=OUT) as work:
        for folder in ("packages", "services"):
            for project in sorted((ROOT / folder).glob("*/pyproject.toml")):
                src = project.parent
                dest = Path(work) / src.name
                dest.mkdir()
                name = "lite3_" + src.name
                shutil.copy2(project, dest)
                shutil.copytree(
                    src / name, dest / name, ignore=shutil.ignore_patterns("__pycache__", "*.pyc")
                )
                sources.append(str(dest))
        wheels = Path(work) / "artifacts"
        subprocess.run(
            [
                sys.executable,
                "-m",
                "pip",
                "wheel",
                "--disable-pip-version-check",
                "--no-deps",
                "--no-build-isolation",
                "--no-index",
                "--wheel-dir",
                str(wheels),
                *sources,
            ],
            check=True,
            env=dict(os.environ, SOURCE_DATE_EPOCH="1735689600", PYTHONPATH=""),
        )
        items = sorted(wheels.glob("lite3_*-py3-none-any.whl"))
        if len(items) != len(sources):
            raise ValueError("有运行包未成功构建")
        for item in items:
            item.replace(output / item.name)
        print("已构建", len(items), "个运行包")


if __name__ == "__main__":
    build()
