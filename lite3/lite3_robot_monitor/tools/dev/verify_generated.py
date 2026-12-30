#!/usr/bin/env python3
"""Rebuild portable contracts outside the worktree and compare the tracked outputs."""

import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from jsonschema import Draft7Validator
import yaml

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "apps/web"
GENERATED = Path("apps/web/src/shared/api/generated")


def execute(*args):
    subprocess.run(args, cwd=ROOT, check=True)


def main():
    out = ROOT / "out"
    out.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=out) as scratch:
        temp = Path(scratch)
        for entry in ("schemas", "openapi", "ros_messages"):
            dest = temp / "ros" if entry == "ros_messages" else temp
            execute(sys.executable, "-B", ROOT / ("tools/generate/" + entry + ".py"), "--output", dest)
        execute(
            WEB / "node_modules/.bin/openapi-typescript",
            temp / "contracts/http/openapi.yaml",
            "-o",
            temp / GENERATED / "v2.ts",
        )
        pairs = [
            file.relative_to(temp)
            for folder in (temp / "contracts", temp / GENERATED)
            for file in folder.rglob("*")
            if file.is_file()
        ]
        changed = [
            p.as_posix()
            for p in sorted(pairs)
            if not (ROOT / p).is_file() or (temp / p).read_bytes() != (ROOT / p).read_bytes()
        ]
        if changed:
            raise SystemExit("生成物不同，请执行 tools/generate/update.sh 后复核 " + "、".join(changed))
        messages = [
            (temp / "ros" / distro / "src/lite3_msgs/msg/RobotStatus.msg").read_bytes()
            for distro in ("noetic", "foxy")
        ]
        if messages[0] != messages[1]:
            raise SystemExit("两版 RobotStatus.msg 不一致")
        for file in sorted((ROOT / "contracts").rglob("*.schema.json")):
            Draft7Validator.check_schema(json.loads(file.read_text()))
        doc = yaml.safe_load((temp / "contracts/http/openapi.yaml").read_text())
        for path, methods in doc["paths"].items():
            for method, op in methods.items():
                if not op["responses"]["200"]["content"]["application/json"]["schema"]:
                    raise SystemExit("缺少响应约定 " + method + " " + path)
    print(f"契约校验通过，{len(pairs)} 个生成文件、两版 ROS 消息和 {len(doc['paths'])} 个接口路径")


if __name__ == "__main__":
    main()
