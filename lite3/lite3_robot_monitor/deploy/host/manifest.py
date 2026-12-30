"""Offline verification shared by the builder and the device. Standard library only."""

import hashlib
import json
import re
from pathlib import Path

SERVICES = ("control", "capture", "state", "ros1-bridge", "ros2-bridge", "publishd", "video", "gateway")
UNITS = ("lite3-monitor@.target",) + tuple("lite3-" + name + "@.service" for name in SERVICES)
BUILD = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{1,63}\Z")
ROBOT = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,39}\Z")
SCHEMA = 2
WEB_PAGES = tuple(
    "src/pages/" + page + "Page.vue" for page in ("Monitor", "Console", "Diagnostics", "Video")
)
ROS_RUNTIME = (
    "ros/noetic/lib/lite3_ros1/bridge.py",
    "ros/noetic/lib/lite3_ros1/publisher.py",
    "ros/noetic/lib/python3/dist-packages/lite3_msgs/msg/_RobotStatus.py",
    "ros/noetic/share/lite3_msgs/package.xml",
    "ros/foxy/lib/python3.8/site-packages/lite3_ros2/bridge.py",
    "ros/foxy/lib/python3.8/site-packages/lite3_ros2/publisher.py",
    "ros/foxy/lib/python3.8/site-packages/lite3_msgs/msg/_robot_status.py",
    "ros/foxy/lib/liblite3_msgs__rosidl_typesupport_c.so",
    "ros/foxy/lib/python3.8/site-packages/lite3_msgs/"
    "lite3_msgs_s__rosidl_typesupport_c.cpython-38-aarch64-linux-gnu.so",
    "ros/foxy/share/lite3_msgs/package.xml",
    "ros/foxy/share/ament_index/resource_index/rosidl_interfaces/lite3_msgs",
)
FORBIDDEN = {
    "accounts.json",
    "clock.key",
    "tls.key",
    "tls.crt",
    "interlock.json",
    "登录信息.txt",
    ".env",
    "__pycache__",
    ".git",
    "node_modules",
}

ADMIN = (
    "activate.sh",
    "cli.py",
    "entry",
    "install.sh",
    "launch",
    "legacy.conf",
    "legacy_readonly.py",
    "manifest.py",
    "operations.py",
    "preflight.py",
    "preflight.sh",
    "provision.py",
    "readiness.py",
    "recover.sh",
    "release.py",
    "rollback.sh",
    "transition.py",
    "verify.sh",
)


def executable(name):
    return name == "bin/launch" or (
        name.startswith("admin/deploy/host/")
        and Path(name).name in ADMIN
        and (name.endswith(".sh") or Path(name).name in ("launch", "entry"))
    )


def expect(condition, reason):
    if not condition:
        raise ValueError(reason)


def digest(path):
    result = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            result.update(block)
    return result.hexdigest()


def inventory(root):
    items = {}
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root).as_posix()
        expect(not path.is_symlink() and path.name not in FORBIDDEN, "版本中有不允许的文件 " + rel)
        if path.is_dir() or rel == "manifest.json":
            continue
        expect(
            path.is_file() and path.suffix not in {".pyc", ".pem", ".p12", ".log", ".mp4", ".whl"},
            "无效条目 " + rel,
        )
        items[rel] = digest(path)
    return items


def check_web(root, items):
    """Follow Vite's static and dynamic imports, including styles and deferred pages."""
    web = json.loads((root / "web-assets.json").read_text(encoding="utf-8"))
    index = (root / "web/index.html").read_text(encoding="utf-8")
    refs = re.findall(r'(?:href|src)="(/assets/[^"]+)"', index)
    entry = web.get("index.html", {})
    expect(entry.get("isEntry") and "/" + entry["file"] in refs, "网页与构建入口不匹配")
    expect(all("web" + path in items for path in refs), "静态资源入口校验失败")
    seen = set()
    pending = ["index.html"]
    while pending:
        key = pending.pop()
        if key in seen:
            continue
        seen.add(key)
        chunk = web.get(key)
        expect(isinstance(chunk, dict) and chunk.get("file"), "网页导入记录不完整 " + key)
        for path in (chunk["file"], *chunk.get("css", []), *chunk.get("assets", [])):
            expect(path.startswith("assets/") and "web/" + path in items, "缺少网页资源 " + path)
        pending.extend(chunk.get("imports", []))
        pending.extend(chunk.get("dynamicImports", []))
    expect(all(key in seen and web[key].get("isDynamicEntry") for key in WEB_PAGES), "未接入全部四个页面")


def verify(path, build=None):
    root = Path(path)
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf8"))
    expect(
        BUILD.fullmatch(manifest["build_id"]) and (not build or build == manifest["build_id"]),
        "版本标识不匹配",
    )
    expect(
        manifest["schema"] == SCHEMA
        and manifest["machine"] == "aarch64"
        and manifest["python"] == "3.8"
        and tuple(manifest["services"]) == SERVICES,
        "发布目标不匹配",
    )
    items = inventory(root)
    expect(items == manifest["files"], "版本校验失败，文件缺失、被替换或多出未列明的文件")
    for name in (
        "bin/launch",
        "bin/ros-env.sh",
        "bin/preflight.py",
        "bin/manifest.py",
        "bin/readiness.py",
        "web-assets.json",
        "web/index.html",
        "docs/operations/usage.md",
        "docs/operations/deployment.md",
        "docs/operations/ros.md",
        "docs/operations/ros-troubleshooting.md",
        "docs/operations/migration.md",
        "contracts/http/openapi.yaml",
        "contracts/state/snapshot.schema.json",
        "env/girepository/Nice-0.1.typelib",
        "env/common/lite3_ipc/runtime.py",
        *ROS_RUNTIME,
        *("admin/deploy/host/" + name for name in ADMIN),
        *("units/" + unit for unit in UNITS),
    ):
        expect(name in items, "缺少发布文件 " + name)
    for service in SERVICES:
        entry = (
            "lite3_ros_adapter/bridge_service.py"
            if service.endswith("-bridge")
            else "lite3_" + service + "/__main__.py"
        )
        expect("env/" + service + "/" + entry in items, "缺少服务入口 " + service)
    for name in ("device", "gateway", "control", "capture", "state", "publishers", "video"):
        expect(
            "defaults/" + name + ".json" in items and "contracts/config/" + name + ".schema.json" in items,
            "配置或 schema 不完整 " + name,
        )
    ros = {
        items.get("ros/" + dist + "/share/lite3_msgs/msg/RobotStatus.msg") for dist in ("noetic", "foxy")
    }
    expect(len(ros) == 1 and None not in ros, "两版 ROS 消息不一致")
    check_web(root, items)
    return manifest
