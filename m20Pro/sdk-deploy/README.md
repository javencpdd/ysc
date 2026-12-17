# sdk-deploy — M20 SDK 部署（ROS 2 Sim-to-Sim / Sim-to-Real）

> 来源：官方开源仓库 [DeepRoboticsLab/sdk_deploy](https://github.com/DeepRoboticsLab/sdk_deploy)（BSD-3）。
> **2026-12-16 拆分后本目录只保留 M20 专属内容**；Lite3 SDK 已迁至 `../../lite3/sdk-deploy/`，
> 共享的 `drdds` 消息定义已迁至 `../../common/drdds/`。官方跨平台原貌见 [`README.upstream.md`](README.upstream.md)。
> ⚠️ 官方提示：**因使用 SDK 造成的设备损坏不在保修范围内。** 真机部署前务必阅读 `../docs/08-ROS2导航与强化学习部署路线.md` 第 6 阶段（限幅、跌倒保护、吊装测试、SDK 授权）。

## 目录结构（拆分后）

```
sdk-deploy/                     ← m20Pro 专属
├── README.md                   本文件
├── README.upstream.md          官方原版 README（跨平台，含 Lite3/M20S/S10 说明）
├── LICENSE / Contributors.md
├── src/
│   └── M20_sdk_deploy/         M20 部署源码（main.cpp + state_machine + run_policy + policy + interface）
└── （img/ 已迁走；drdds 与 Lite3 包已迁出）
```

`M20_sdk_deploy` 组成：`include/`（头文件）、`interface/`（接口层）、`state_machine/`（状态机）、
`run_policy/`（策略推理运行器）、`policy/`（三份 ONNX + 版本台账，见该目录 README）、`scripts/`、
`CMakeLists.txt`、`package.xml`。

## 共享依赖（拆分后从 common/ 取）

`CMakeLists.txt` 用 `find_package(drdds REQUIRED)` 按 **ROS 包**查找，不含相对路径，所以源码无需改动。
构建时把 `../../common/drdds/` 与 `src/M20_sdk_deploy/` 一起放进 colcon workspace 的 `src/` 下：

```bash
# 在 Ubuntu 伴随计算机上
mkdir -p ~/M20_sdk_deploy/src
cp -r <工作区>/common/drdds ~/M20_sdk_deploy/src/
cp -r <工作区>/m20Pro/sdk-deploy/src/M20_sdk_deploy ~/M20_sdk_deploy/src/
cd ~/M20_sdk_deploy && colcon build --packages-up-to m20_sdk_deploy --cmake-args -DBUILD_PLATFORM=arm
```

> 真机上 drdds 已装在 `/opt/ros/foxy/share/drdds`，且**没有 `RobotStatus.msg`**（上游新版 SDK 的
> `kRos2` 模式依赖它），需要时使用工作区自带的 `common/drdds` 一起编译。详见 `../docs/09-…md` §4。

## 未入库内容（需要时从上游/厂商获取）

| 内容 | 体积 | 原因 | 获取方式 |
|---|---|---|---|
| `*/third_party/onnxruntime/`（arm/x86 的 libonnxruntime.so.1.22.0） | 160MB×2 | 预编译第三方库 | [onnxruntime 1.22.0 官方 release](https://github.com/microsoft/onnxruntime/releases) 或上游仓库 |
| `*/third_party/gamepad/controlapp.apk` | — | 厂商手柄 APP | 厂商提供 |
| `*/third_party/eigen/` | 小 | 第三方头文件 | apt / 上游 |
| `M20_sdk_deploy/M20_description/m20_mjcf/` | 25MB | MJCF 网格（与 `../models/` 同源，STL 已本地补齐） | 上游 clone 或 `../models/README.md` |

## 与其他目录的关系

- 共享消息：`../../common/drdds/msg/*.msg`（M20 与 Lite3 共用）。
- Lite3 SDK：`../../lite3/sdk-deploy/`（三包 + img + README）。
- 训练侧：`../rl-training/`（M20 Isaac Lab 环境，Lite3 已迁至 `../../lite3/rl-training/`）。
- 模型侧：`../models/`（M20/M20S URDF/MJCF 文本描述符）。
- 真机消息核对：`../docs/09-M20Pro真机资料核对与遗留清单.md`；话题/GPS 详见 `../rtsp-rtmp/note/m20-GPS获取方式.md`。
