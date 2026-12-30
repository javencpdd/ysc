#!/usr/bin/env bash
# Run inside the verified Noetic + Foxy arm64 build host, using separate subshells.
set -eo pipefail
out=$(realpath "${1:?pass generated workspace path}")
if [[ -n "${ROS_VERSION:-}" ]]; then echo '请从未加载 ROS 的环境执行' >&2; exit 2; fi
export PYTHONNOUSERSITE=1 MAKEFLAGS=-j2 CMAKE_BUILD_PARALLEL_LEVEL=2
# Keep build-machine filenames out of failure diagnostics in generated typesupport.
export CFLAGS="${CFLAGS:-} -ffile-prefix-map=$out=."
export CXXFLAGS="${CXXFLAGS:-} -ffile-prefix-map=$out=."
(
    cd "$out/noetic"
    source /opt/ros/noetic/setup.bash
    catkin_make -j2 -l2 -DPYTHON_EXECUTABLE=/usr/bin/python3 install
)
(
    cd "$out/foxy"
    source /opt/ros/foxy/setup.bash
    colcon build --merge-install --executor sequential --cmake-args -DPYTHON_EXECUTABLE=/usr/bin/python3
)
