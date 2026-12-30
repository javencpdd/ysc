#!/bin/bash
# Read-only package verification on 103. Only test fixtures enter the two isolated ROS graphs.
set -euo pipefail
root=$(realpath "${1:?unpacked release directory required}")
site=$(realpath "${2:?test configuration directory required}")
tests=$(dirname "$(realpath "$0")")
if [[ "$(uname -m)" != aarch64 || $(id -u) == 0 ]]; then
    echo '请使用 arm64 测试主机上的普通用户执行' >&2
    exit 2
fi
work=$(mktemp -d /tmp/lite3-accept.XXXXXXXX)
trap 'rm -r -- "$work"' EXIT
clean=(env -i "PATH=/usr/bin:/bin" "HOME=$work" "LANG=C.UTF-8" "TEMP=$work"
    "ROS_LOG_DIR=$work/roslog" "ROS_HOME=$work/ros" "OPENBLAS_NUM_THREADS=1" "OMP_NUM_THREADS=1"
    PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1 "LITE3_ROOT=$root" "LITE3_ROS_DIR=$root/ros"
    "XDG_CACHE_HOME=$work/cache" "LITE3_CONFIG_DIR=$site" "LITE3_RUN_DIR=$work/r" "LITE3_DATA_DIR=$work/d")
cd "$work"
"${clean[@]}" "$root/admin/deploy/host/preflight.sh" "$root" "$site" --offline
for target in control capture state ros1-bridge ros2-bridge publishd gateway video; do
    module=lite3_$target.__main__
    if [[ "$target" == *-bridge ]]; then module=lite3_ros_adapter.bridge_service; fi
    "${clean[@]}" "PYTHONPATH=$root/env/$target:$root/env/common" /usr/bin/python3 -sB - "$module" <<'PY'
import importlib, sys, os
assert sys.version_info[:2] == (3, 8)
m = importlib.import_module(sys.argv[1])
assert m.__file__.startswith(os.environ["LITE3_ROOT"] + "/env/")
assert "rospy" not in sys.modules and "rclpy" not in sys.modules
print("PASS", sys.argv[1])
PY
done
"${clean[@]}" "GI_TYPELIB_PATH=$root/env/girepository" "PYTHONPATH=$root/env/video:$root/env/common" \
    /usr/bin/python3 -sB -m lite3_video.worker --probe
for version in ros1 ros2; do
    "${clean[@]}" ROS_IP=127.0.0.1 ROS_LOCALHOST_ONLY=1 ROS_DOMAIN_ID=63 \
        /bin/bash --noprofile --norc -euc '
        source "$LITE3_ROOT/bin/ros-env.sh" "$1"
        /usr/bin/python3 -sB -c "from lite3_msgs.msg import RobotStatus; print(RobotStatus.__module__)"
        case "$1" in
            ros1) rosmsg show lite3_msgs/RobotStatus > "$HOME/ros1-msg" ;;
            ros2) ros2 interface show lite3_msgs/msg/RobotStatus > "$HOME/ros2-msg" ;;
        esac
        grep -q "float64 battery" "$HOME/$1-msg"
        grep -q "int32 gait_state_code" "$HOME/$1-msg"
        grep -q "float64 velocity_body_yaw" "$HOME/$1-msg"
        if source "$LITE3_ROOT/bin/ros-env.sh" "$2" 2>/dev/null; then
            echo "意外地叠加了第二套 ROS 环境" >&2
            exit 1
        fi
        echo PASS "$1" consumer
    ' test "$version" "$([[ $version == ros1 ]] && echo ros2 || echo ros1)"
done
"${clean[@]}" "PYTHONPATH=$root/env/common:$root/env/state:$root/env/capture:$root/env/publishd" \
    /usr/bin/python3 -sB -u "$tests/isolated_ros.py"
