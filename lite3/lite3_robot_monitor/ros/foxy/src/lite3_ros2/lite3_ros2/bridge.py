#!/usr/bin/python3
"""ROS2 bridge. Use with this distribution's environment only."""

from lite3_ros_adapter.bridge import run_bridge


def main():
    run_bridge("ros2")


if __name__ == "__main__":
    main()
