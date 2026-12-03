# models — 云深处机器人模型（M20 / M20S）

> 来源：官方开源仓库 [DeepRoboticsLab/deep_robotics_model](https://github.com/DeepRoboticsLab/deep_robotics_model)（BSD 3-Clause，见 `LICENSE.txt`）。
> 本目录收 **M20 / M20S 的 URDF / MJCF / USD 文本描述符**；低分辨率 STL 网格已于 2026-11-27 从上游补齐到本地 `meshes/` 子目录（共 17×4=68 个文件，约 48MB），按工作区约定**不入库**（已加入根 `.gitignore`）。大体积 USD 二进制网格仍未入库。

## 文件清单

| 路径 | 说明 |
|---|---|
| `M20/urdf/M20.urdf` | M20 URDF（22KB，文本），配套 `urdf/meshes/*.STL`（17 个，本地补齐） |
| `M20/mjcf/M20.xml` | M20 MJCF（18KB，文本，MuJoCo 用），配套 `mjcf/meshes/*.STL`（17 个，本地补齐） |
| `M20/usd/M20.usd` + `configuration/*.usd` | M20 USD 组装层与 physics/robot/sensor 配置（`M20_base.usd` 为 17MB 二进制网格，未入库） |
| `M20S/` | M20S 同上（M20 的衍生型号；宣传册标 36kg/负载 35kg，**不可**当作 M20 Pro 模型使用） |
| `images/M20.png` / `M20S.png` | 官方低分辨率渲染图 |

## 网格补齐记录（2026-11-27）

从上游 `deep_robotics_model/main/{M20,M20S}/{mjcf,urdf}/meshes/` 逐文件下载，文件名由本地 MJCF 的 `file="*.STL"` 引用反推，四个目录各 17 个，共 68 个文件；已校验无零字节/HTML 误存，MJCF 引用 17/17 全部命中。

```text
M20/mjcf/meshes/  17 STL  (12MB)  ← MuJoCo 用
M20/urdf/meshes/  17 STL  (12MB)  ← RViz / Nav2 用
M20S/mjcf/meshes/ 17 STL  (12MB)
M20S/urdf/meshes/ 17 STL  (12MB)
```

- 上游同时提供 **Lite3 / M20 / M20S / X30 / M20_Piper / DR02 Pro / DR02 Standard / S10 / S10_Piper** 九个型号（**没有独立的 "M20 Pro" 型号**；宣传册显示 M20 与 M20 Pro 机械规格相同，差异在算力与接口）。
- **高分辨率网格**在 [Google Drive](https://drive.google.com/drive/folders/1EOELXUYSBPEJeD0rUIkJxnlLMDr6IHBV)（Isaac Lab / Isaac Sim 用），未补齐。
- 可视化与测量推荐官方 viewer：https://developer.deeprobotics.cn/viewer/ （旧地址 viewer.robotsfan.com）。

## 使用注意

1. 网格已补齐到 `mjcf/meshes/` 与 `urdf/meshes/`，MJCF `meshdir="./meshes/"` 与 URDF `filename="./meshes/*.STL"` 均可直接解析；**若从 git 干净检出，需重新执行补齐**（根目录 `.gitignore` 已排除这些目录）。
2. M20 为四轮足（wheeled-leg），URDF 含 `*_wheel` 关节；M20 Pro 的传感器外参（Mid-360、深度相机等）需在真机标定后自行派生，上游模型不含任务传感器（本地 M20.xml 仅有 `imu_site`，坐标 0.0632/-0.0268/-0.0435 与官方手册一致）。
3. 派生 Nav2 配置时注意：M20 导航接口含横向速度 `y_vel`（全向底盘），局部控制器运动模型应设为 Omni —— 详见 `../docs/08-ROS2导航与强化学习部署路线.md`。
4. 官方 SDK 部署包内的 M20 描述（`sdk_deploy/src/M20_sdk_deploy/M20_description/m20_mjcf`）与上游同源，未重复入库。
