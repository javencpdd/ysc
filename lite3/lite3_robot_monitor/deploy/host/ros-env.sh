#!/bin/bash
# Source in a fresh terminal for a subscriber. No service or site secrets are loaded.
if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
    echo '请在独立 Bash 终端使用 source /opt/lite3-monitor/current/bin/ros-env.sh ros1 或 ros2' >&2
    exit 2
fi

lite3_monitor_load_messages() {
    local version=${1:-} distro root prefix python_path other
    case "$version" in
        ros1) distro=noetic; other=foxy; python_path=lib/python3/dist-packages ;;
        ros2) distro=foxy; other=noetic; python_path=lib/python3.8/site-packages ;;
        *) echo '需要 ros1 或 ros2' >&2; return 2 ;;
    esac
    if [[ -n ${ROS_DISTRO:-} || -n ${ROS_VERSION:-} ||
          "${PYTHONPATH:-}:${LD_LIBRARY_PATH:-}:${CMAKE_PREFIX_PATH:-}" == *"/$other"* ]]; then
        echo '已检测到 ROS 环境，请在未加载 ROS 的独立 Bash 终端执行' >&2
        return 2
    fi
    root=$(dirname "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")")
    prefix=$root/ros/$distro
    if [[ ! -f "$prefix/share/lite3_msgs/msg/RobotStatus.msg" ||
          ! -d "$prefix/$python_path/lite3_msgs" || ! -f "/opt/ros/$distro/setup.bash" ]]; then
        echo "找不到 $distro 或本版本消息前缀" >&2
        return 2
    fi
    # ROS setup scripts may read unset variables. Restore the caller's setting.
    local status=0 nounset=0
    if [[ $- == *u* ]]; then nounset=1; set +u; fi
    source "/opt/ros/$distro/setup.bash" || status=$?
    if [[ $nounset == 1 ]]; then set -u; fi
    if [[ $status != 0 || ${ROS_DISTRO:-} != "$distro" ]]; then
        echo "无法加载 $distro" >&2
        return 2
    fi
    if [[ $version == ros1 ]]; then
        export ROS_PACKAGE_PATH="$prefix/share${ROS_PACKAGE_PATH:+:$ROS_PACKAGE_PATH}"
    else
        export AMENT_PREFIX_PATH="$prefix${AMENT_PREFIX_PATH:+:$AMENT_PREFIX_PATH}"
    fi
    export PYTHONPATH="$prefix/$python_path${PYTHONPATH:+:$PYTHONPATH}"
    export LD_LIBRARY_PATH="$prefix/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
}
if lite3_monitor_load_messages "$@"; then
    unset -f lite3_monitor_load_messages
else
    unset -f lite3_monitor_load_messages
    return 2
fi
