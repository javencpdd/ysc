# 子目录 — lite_cog_ros2 逐包导读（13 篇）

按能力分成四组，**用时按组找**，不必从前读到后。总入口见 [`../README.md`](../README.md)，大索引在 [`../附录/`](../附录/README.md)。

## 感知与定位

| 笔记 | 一句话 |
|---|---|
| [driver.md](driver.md) | 传感器与硬件 SDK：`mid360_ws`、`leishen_ws`、`realsense_ws`、`orbbec_ws`、Livox_SDK2 |
| [slam.md](slam.md) | 激光惯性建图与地图转换（faster_lio、pcd2grid、octomap） |
| [fast_gicp.md](fast_gicp.md) | 高速点云配准库（SLAM 的配准后端之一） |
| [ndt_omp.md](ndt_omp.md) | OpenMP 版 NDT 配准（另一条配准路线） |

## 定位与导航

| 笔记 | 一句话 |
|---|---|
| [nav.md](nav.md) | 点云定位与导航集成（hdl_localization / global_localization） |
| [navigation2-foxy.md](navigation2-foxy.md) | 局部 Nav2 源码覆盖层（不是完整上游 Nav2） |
| [grid_map_foxy.md](grid_map_foxy.md) | 多层栅格地图基础设施（Nav2 与规划共用的地图底座） |

## 运动与任务

| 笔记 | 一句话 |
|---|---|
| [pipeline.md](pipeline.md) | 航点任务与步态编排（把"去哪"变成"怎么迈腿"） |
| [track.md](track.md) | 视频人体跟踪与跟随控制 |
| [voa.md](voa.md) | 深度点云近场避障与速度修正（最后一道安全层） |

## 系统与桥接

| 笔记 | 一句话 |
|---|---|
| [system.md](system.md) | 启动脚本与地图约定（环境选择、进程入口） |
| [transfer.md](transfer.md) | 机器人 UDP 与 ROS 桥接（`43893/43897` 那条链） |
| [packages.md](packages.md) | 50 个功能包的完整清单（查"这个包属于哪一层"） |

## 阅读顺序建议

1. 想搞清"数据从哪来到哪去" → `driver` → `slam` → `nav` → `pipeline` → `transfer`
2. 想调避障 → `voa` + `grid_map_foxy` + `navigation2-foxy`
3. 想接入自己的算法 → `system`（启动方式）+ `packages`（依赖位置）
