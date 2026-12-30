#!/usr/bin/env python3
"""Export relocatable message runtimes, never the developer overlay or its setup files."""

import argparse
from pathlib import Path
import tarfile


def files(prefix, distro):
    paths = ["share/lite3_msgs/package.xml", "share/lite3_msgs/msg/RobotStatus.msg"]
    if distro == "noetic":
        paths += [
            "lib/python3/dist-packages/lite3_msgs/**/*.py",
            "lib/lite3_ros1/bridge.py",
            "lib/lite3_ros1/publisher.py",
            "share/lite3_ros1/package.xml",
        ]
    else:
        modules = "lib/python3.8/site-packages/"
        paths += [
            modules + "lite3_ros2/*.py",
            modules + "lite3_msgs/**/*.py",
            modules + "lite3_msgs/*.so",
            "lib/liblite3_msgs__*.so",
            "share/ament_index/resource_index/*/lite3_msgs",
            "share/ament_index/resource_index/packages/lite3_ros2",
            "share/lite3_ros2/package.xml",
            "share/lite3_msgs/msg/RobotStatus.idl",
        ]
    for pattern in paths:
        found = sorted(prefix.glob(pattern))
        if not found:
            raise FileNotFoundError("缺少构建产物 " + pattern)
        for item in found:
            if not item.is_file() or item.is_symlink():
                raise ValueError("无效构建条目 " + str(item))
            data = item.read_bytes()
            if b"/home/" in data or b"/tmp/" in data:
                raise ValueError("ROS 文件包含构建机路径 " + str(item))
            yield item


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("workspace", type=Path)
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()
    with tarfile.open(args.archive, "x:gz") as bundle:
        for distro in ("noetic", "foxy"):
            prefix = args.workspace / distro / "install"
            for path in files(prefix, distro):
                rel = path.relative_to(prefix)
                if rel.name == "RobotStatus.msg":
                    assert (
                        path.read_bytes()
                        == (args.workspace / distro / "src/lite3_msgs/msg/RobotStatus.msg").read_bytes()
                    )
                bundle.add(path, arcname=str(Path("ros") / distro / rel), recursive=False)


if __name__ == "__main__":
    main()
