# drdds — 共享 DDS 消息定义（M20 / Lite3 共用）

> 来源：官方 [DeepRoboticsLab/sdk_deploy](https://github.com/DeepRoboticsLab/sdk_deploy) 的 `src/drdds`。
> **2026-12-16 从 `m20Pro/sdk-deploy/src/drdds/` 迁至 `common/`**，作为 M20 与 Lite3 的共享通信格式。

## 用途

`msg/*.msg` 定义 SDK 与真机之间的 DDS 话题类型：`Joint(s)Data(Cmd)`、`ImuData`、`BatteryData`、
`GamepadData`、`MetaType`、`Steer`、`NavCmd`、`RobotStatus` 等。

- **M20 侧**：`m20Pro/sdk-deploy/src/M20_sdk_deploy/CMakeLists.txt` 用 `find_package(drdds REQUIRED)` 引用。
- **Lite3 侧**：`lite3/sdk-deploy/src/*/CMakeLists.txt` 同样引用。
- **两边 CMakeLists 均无相对路径依赖**——只要把本目录放进 colcon workspace 的 `src/` 下即可编译，源码无需改动。

## 与真机原版的差异

真机 AOS `/opt/ros/foxy/share/drdds/msg/` 有 58 个 msg（含 `Gait.msg`、`Timestamp.msg` 等），
本目录是 SDK 部署所需的最小子集（22 个），其中：

- `NavCmd.msg` / `NavCmdValue.msg` 已与真机原版**逐字核对一致**（2026-11-27）。
- `RobotStatus.msg` 是上游新版 SDK 引入的，**真机固件里没有**；上游新版 `kRos2` 模式依赖它，
  需要时以本目录版本随工作区一起编译。

详见 `../../m20Pro/docs/09-M20Pro真机资料核对与遗留清单.md` §4。

## 构建用法

```bash
mkdir -p ~/robot_sdk/src
cp -r <工作区>/common/drdds ~/robot_sdk/src/
cp -r <工作区>/m20Pro/sdk-deploy/src/M20_sdk_deploy ~/robot_sdk/src/    # M20
# 或 cp -r <工作区>/lite3/sdk-deploy/src/* ~/robot_sdk/src/              # Lite3
cd ~/robot_sdk && colcon build --packages-up-to <包名> --cmake-args -DBUILD_PLATFORM=arm
```
