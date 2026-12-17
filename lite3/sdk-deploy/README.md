# sdk-deploy — Lite3 SDK 部署（从 m20Pro 拆分，2026-12-16）

> 来源：官方 [DeepRoboticsLab/sdk_deploy](https://github.com/DeepRoboticsLab/sdk_deploy)（BSD-3）。
> 2026-12-16 从 `m20Pro/sdk-deploy/` 拆分至此，**Lite3 与 M20 资料分离**。
> 官方原版跨平台说明见 `../../m20Pro/sdk-deploy/README.upstream.md`。

## 目录结构

```
lite3/sdk-deploy/
├── README.md                   本文件
├── img/                        Lite3 改频 / 切模式 / APP 截图（3 张，从 m20Pro 迁入）
└── src/
    ├── Lite3_sdk_deploy/       Lite3 部署源码（main.cpp + state_machine + run_policy + policy.onnx + interface）
    ├── lite3_sdk_service/      Lite3 SDK 模式切换与频率修改服务
    └── lite3_transfer/         Lite3 UDP ↔ ROS 2 消息转换
```

`Lite3_sdk_deploy/policy/policy.onnx` 是 **Lite3 策略**（`obs[1,45] → actions[1,12]`，纯四足无轮），
与 M20 的 `obs[1,57] → actions[1,16]` 不通用，已用维度硬判据核实，勿混用。

## 共享依赖

`src/*/CMakeLists.txt` 均用 `find_package(drdds REQUIRED)`，**drdds 现位于 `../../common/drdds/`**（2026-12-16 迁入）。
构建时把它与 Lite3 包一起放进 colcon workspace：

```bash
mkdir -p ~/lite3_sdk_deploy/src
cp -r <工作区>/common/drdds ~/lite3_sdk_deploy/src/
cp -r <工作区>/lite3/sdk-deploy/src/* ~/lite3_sdk_deploy/src/
cd ~/lite3_sdk_deploy && colcon build --packages-up-to Lite3_sdk_deploy --cmake-args -DBUILD_PLATFORM=arm
```

> 子包 README 里残留的 `~/sdk_deploy/src/drdds` 等旧 scp 路径是**官方原始说明**，
> 按上面的工作区布局替换即可，源码本身无相对路径依赖。

## 关联

- Lite3 训练：`../rl-training/`（Isaac Lab Lite3 环境，2026-12-16 从 m20Pro 迁入）。
- Lite3 主机资料：`../docs/`（103/120 感知导航与运动控制）、`../yolo8/`、`../lite3_robot_monitor/`。
- M20 侧：`../../m20Pro/sdk-deploy/`（只保留 M20）。
