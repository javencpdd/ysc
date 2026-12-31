# 103 感知导航主机

> **最后更新**：2026-12-31（官方文档编译 / 真机复核）

本目录保存 `ysc-f20-103`（实际 hostname 为 `lite`）的 `/home/ysc` 审计报告。该机承担 ROS 感知、定位、建图、导航与传输侧职责；跨主机配置基线见 [`../README.md`](../README.md) 的「跨主机基线」。

103 上建立的功能复现代码已单独整理为 `/home/jack/lite3Code`（[仓库](https://github.com/javencpdd/lite3Code)）。本目录是主机审计，不是该代码库的部署入口；YOLO、监控面板、SCAN-Planner 等模块的当前脚本请按 [目录分工](../../../README.md)定位。

## 专题目录

| 目录 / 文件 | 内容 | 使用方式 |
| --- | --- | --- |
| [ROS1 静止联测](ROS1静止联测.md) | 原厂遥控、Monitor、腿里程与 TF、Livox 实包、照片和两款安装尺寸 | 区分机身与雷达 IMU，核对型号线索、安装原点和待测项 |
| [`ROS软件栈.md`](ROS软件栈.md) | **Noetic 与 Foxy 双栈对照**：能力、启动脚本、数据流、关键差异、切换姿势 | 想知道"这个功能在哪套栈里"时先看它 |
| [`lite_cog_ros2/`](lite_cog_ros2/README.md) | 厂商 ROS 2 源码导读：13 个一级目录逐包笔记 + 50 个功能包清单（大索引在 `附录/`） | 想弄清"某个话题/节点是哪来的"时查 |
| [`无头化与远程运维.md`](无头化与远程运维.md) | 被控端纯终端 + 控制端 Foxglove 的改造清单与命令流程 | 部署巡检/远程可视化前读 |
| [`概览与环境/`](概览与环境/README.md) | 总体职责、ROS 环境、网络与服务切换 | 首次了解主机或切换 ROS 版本前阅读。 |
| [`第三方依赖与构建产物/`](第三方依赖与构建产物/README.md) | SDK、上游组件、构建与运行时目录边界 | 升级、构建或清理依赖前阅读。 |

官方《感知开发指南 V2.2.3》及探索版/总览原文归档在本目录 [`官方原文/`](官方原文/)，其要点已并入本目录各专题（见下表），不另设编译目录。

## 官方基线与真机现状（2026-12-31 真机核验）

| 维度 | 官方基线（专业版/激光版） | 真机现状 | 采信 |
| --- | --- | --- | --- |
| 感知主机 | Jetson Xavier NX | Ubuntu 20.04.6 aarch64 / L4T R35.4.1，`eth0` .103，hostname `lite` | 一致 |
| 登录 | `ysc` / 密码半角单引号 `'`，NoMachine `192.168.1.103` | 密码确为 `'`；`nomachine 8.13.1-2` 已装；`/usr/NX/var/db/limits/` 不存在 | 详见 [无头化与远程运维](无头化与远程运维.md) |
| 镜像/ROS | `~/Desktop/version_log.txt`；V3.2.1 起双栈；建图按 v3.1.04 分界 | **v3.3.0（2026.5.9，MID360→MID360s）**；当前 **ROS1 Noetic**，`transfer.service` active | 建图走 Faster-LIO（[ROS软件栈](ROS软件栈.md)） |
| 深度相机 | D435i；librealsense 2.50.0、固件 05.13.00.50 | 实测 D435I / **05.13.00.50** / `/usr/local/lib/librealsense2.so.2.50.0` | 一致（[driver.md](lite_cog_ros2/子目录/driver.md)） |
| 地图 | `system/map/lite3.{yaml,pgm,pcd}` | `lite_cog_ros2/system/map/` 齐全（pcd 864 MB），`lite3.yaml` 为相对路径 `lite3.pgm`、origin `[-3.55,-7.05,0]`；`lite_cog/system/map/` 空 | 现状（[system.md](lite_cog_ros2/子目录/system.md)） |
| 雷达 | `192.168.1.201` | 实收 Livox 格式点云与内置 IMU。镜像、两代厂商入口和接口照片均支持 MID-360S | [按 S 型准备](ROS1静止联测.md)，硬件型号待设备信息核实。C16 配置也写有此 IP |
| 里程和坐标 | 见下表 C1 | `/leg_odom` 有父帧，`/leg_odom2` 抽样父子帧均空。厂商注册了 `/tf`，六秒未收到消息 | 离线配对已验证，共享 TF 和安装外参未验收 |
| 原厂 ROS1 导航 | 感知指南 §7.1、§7.3、§7.4 | 05:17 核实三份启动脚本。HDL 入口包含 `move_base`，原厂 TEB 默认里程话题类型不匹配 | [文件、地图路径与 TF 来源](ROS1静止联测.md#103-原厂-ros1-文件实核)，未启动导航 |

**官方原文自身矛盾（真机已核实，照抄会踩坑）**：

| # | 矛盾 | 采信 |
| --- | --- | --- |
| C1 | §5.1 称 `/leg_odom` 为 `nav_msgs::Odometry` | 源码 ROS1/ROS2 均为 `PoseWithCovarianceStamped`；`/leg_odom2` 才是 `Odometry` |
| C2 | §4.5 混用 `lite_cog_ros2/driver` 与 `drivers` | 两栈目录名本就不同：ROS1 `lite_cog/drivers`（复）、ROS2 `lite_cog_ros2/driver`（单） |
| C3 | §7.3 让「参考 7.1.2」启动雷达 | 实为 7.1.3 第 1 步（交叉引用笔误） |
| C4 | §8.2.2 写 `pipeline/src/pipeline/data` 与 `src /data` | 真机只有 `lite_cog_ros2/pipeline/src/data`（空） |
| C5 | §6.1 称按「角度、距离」调速 | 源码为目标框图像启发式 + PD（`top*5-last*0.2`），非深度测距 |
| C6 | 感知 §1/§4 机型 | 探索版 AGX Orin + Humble + FAST-LIVO2 非本机机型（见 [官方原文](官方原文/探索版教育科研套件安装说明书.md)） |
| C7 | §7.4.1 用 `driver/mid360_ws`，§7.1.2 用 `pcd_2_gridmap` | 103 的 ROS1 脚本实际引用 `drivers/mid360_ws` 和 `pcd2grid` |

SSH 别名有两个候选：`ysc-f20-103` 与 `lite3-f20-1-103`。实际连接前核对
[SSH 技能配置](../../../tools/lite3-robot-ssh/config/hosts.conf) 与 `ssh -G` 解析结果。

## 使用方式

1. 先阅读“概览与环境”确认当前 ROS 模式、服务与网络地址；
2. 再按 ROS 1 或 ROS 2 选择对应专题，避免混用两套 shell 环境和服务；
3. 涉及地图、VOA、Transfer、视觉跟踪或硬件驱动时，先核验脚本中的硬编码路径、IP 和传感器话题。
