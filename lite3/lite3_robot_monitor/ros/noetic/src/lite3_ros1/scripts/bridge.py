#!/usr/bin/python3
"""ROS1 bridge. Use with this distribution's environment only."""

from lite3_ros_adapter.bridge import run_bridge


def main():
    run_bridge("ros1")


if __name__ == "__main__":
    main()
