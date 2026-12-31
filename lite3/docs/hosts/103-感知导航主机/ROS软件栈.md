# ROS 双栈：Noetic（1）与 Foxy（2）对照

> 103 同时安装了两套 ROS 环境。两套 transfer 共用底层端口，只运行一套。2026-09 的审计使用 Foxy。2026-12-31 复核时，`.ros_version.sh` 已选择 Noetic，实际运行 `roslaunch message_transformer message_transformer.launch`。详见 [103 主机基线](README.md)和 [ROS1 静止实测](ROS1静止联测.md)。

## 0. 一句话

| | ROS 1 (Noetic) | ROS 2 (Foxy) |
|---|---|---|
| 工作区 | `/home/ysc/lite_cog` | `/home/ysc/lite_cog_ros2` |
| 用途 | 当前机身遥测、ROS1 规划与跟踪代码 | 厂商 ROS2 版感知、导航与跟踪代码 |
| 编译方式 | `catkin_make` → `devel/setup.bash` | `colcon build` → `install/setup.bash` |
| 2026-12-31 复核 | `transfer.service` 已启用且运行中 | `transfer_ros2.service` 已禁用且未运行 |

### 2026-12-31 ROS1 包长告警限频

103 的 `transfer.service` 同时托管 ROS Master 和 qnx2ros 等节点。现场 `qnx2ros` 遇到未匹配长度（常见 16、380 字节）原来每包写一条 WARN，短窗口约每秒 1200 条。已在 `/home/ysc/lite_cog/transfer/src/message_transformer/src/qnx2ros.cpp` 的 ParseFrame 中对这一条告警使用 ROS_WARN_THROTTLE，持续出现时每 30 秒汇总一次，total 是进程启动后的累计次数。保留原有解析分支、其他警告和端口。重启传输桥时需一并恢复依赖本机 Master 的节点。

Monitor .18 只过滤自身接收套接字，按三个状态和关节报文码入队，保持原始接收时间。姿态合并与主快照读取解耦，500 毫秒有效期不变。见[部署与回退](../../../lite3_robot_monitor/docs/operations/deployment.md)和[现场验证](../../../lite3_robot_monitor/docs/plan/05-validation.md)。

## 1. 能力对照

| 能力 | ROS 1 | ROS 2 |
|---|---|---|
| **激光驱动** | `drivers/{mid360_ws,leishen_ws}` → `livox_ros_driver2` / `lslidar_driver` | `driver/{mid360_ws,leishen_ws}` → 同名，但 `*_launch.py` |
| **深度相机** | `orbbec`（Gemini2）+ `realsense` | 仅 `realsense`（`dr_camera_launch.py`） |
| **SLAM** | `slam/src/faster-lio` + `pcd2grid` | `slam/src/faster_lio` + `pcd2grid`（走 OctoMap + Nav2 map_saver） |
| **定位** | `hdl_localization`（NDT_OMP，**分辨率 2.0 / 下采样 1.0**） | `hdl_localization`（**分辨率 1.5 / 下采样 0.5**） |
| **导航** | `move_base`（`navigation/launch`） | Nav2（`dr_nav2` → `nav2_bringup`） |
| **任务管线** | `pipeline/src/pipeline_tracking`（自定义状态机 + `move_base` Action） | 无对应；由上层应用直接下发 Nav2 goal |
| **避障（VOA）** | `voa/deeprobotics_local_height_map`（高度图 + 安全节点） | `voa`（点云 → grid_map → `SafetyController` → `cmd_vel_corrected`） |
| **传输桥** | `transfer/message_transformer`（`qnx2ros` / `ros2qnx` / `nx2app` / `sensor_checker`） | `transfer`（`jetson2motion` / `jetson2app` / `sensor_checker`） |
| **视觉跟踪** | `track`（`kUseRos1Transfer=True`） | `track` 副本（`kUseRos1Transfer=False`，走 ROS 2 Transfer） |

## 2. 启动脚本对照

| 用途 | ROS 1（`system/scripts/`） | ROS 2（`system/scripts/`） |
|---|---|---|
| 激光 | `lidar/start_livox.sh`、`start_lslidar.sh`（前台） | 同名，但跑 `*_launch.py` |
| 相机 | `depth_camera/{orbbec,realsense}/start_*.sh`（后台 `&`） | `depth_camera/realsense/start_realsense.sh` |
| 导航 | `nav/start_nav.sh` → `hdl_localization local_rslidar_imu.launch` | `nav/start_nav.sh` → `lite_localization.launch.py` |
| 建图 | `slam/start_slam.sh`（开 3 个 `gnome-terminal`） | 同名，但保存走 `/map_saver_server/save_map` |
| 传输 | `transfer/start_transfer.sh` → `transfer.service` | 同名脚本 → `transfer_ros2.service` |
| VOA | `voa/start_voa.sh` → `height_map_lite.launch` | `voa/start_voa.sh` → `voa_launch.py` |

## 3. 厂商软件的两条数据流

这里列出可用方案。03:21 窗口只核到 ROS1 厂商传输、Monitor 遥测与雷达 UDP 推流，不能据此判断下列建图、定位或运动链已经启动。

**ROS 1（规划/巡航线）**

```
建图    实时点云 + 机身 IMU → Faster-LIO → PCD → pcd2grid → map_server/map_saver 保存 PGM 和 YAML
定位    同一张地图的 PCD + 实时点云 + IMU → hdl_localization（NDT，可选全局重定位）→ 位姿和 TF
导航    YAML 指向的 PGM → map_server → 静态地图 ┐
        定位 TF + 实时障碍点云 ──────────────────┴→ move_base ← 单点目标或 pipeline 任务
控制：pipeline → UDP 192.168.1.120:43893（本地 20001）
```

按[感知开发指南 §7.1、§7.3](官方原文/感知开发指南-V2.2.3.md)，建图结束后保留地图文件。已有配套地图时可单独定位导航，雷达驱动只需一份。103 的 Faster-LIO 发布 `/Odometry`，HDL 直接订阅点云、机身 IMU 和先验点云地图，未订阅 `/Odometry`。05:17 核实转图包名为 `pcd2grid`，默认读取 `system/map/lite3.pcd`。

**原厂导航会启动速度发布节点。** 103 的 `start_nav.sh` 经 HDL 的 launch 同时启动 `move_base`，其 `cmd_vel` 与传输桥订阅同名。TEB 缺省里程话题与机身消息类型也不匹配。静止核对不执行整套入口。见 [103 原厂 ROS1 文件实核](ROS1静止联测.md#103-原厂-ros1-文件实核)。

**ROS 2（Foxy 方案）**

```
雷达+IMU → hdl_localization → Nav2(dr_nav2)
深度点云+IMU → VOA(PointCloudProcessor → GridMapper → SafetyController) → /cmd_vel_corrected
                                                                              ↓
transfer/jetson2motion（本地 43897 ↔ 120:43893）→ 机器人
```

## 4. 关键差异（切换时最容易踩）

| 项 | ROS 1 | ROS 2 |
|---|---|---|
| 通信 | TCPROS，靠 `ROS_MASTER_URI` | DDS，靠 `ROS_DOMAIN_ID`（本项目 `0`）+ **`RMW_IMPLEMENTATION=rmw_cyclonedds_cpp`**（仅部分脚本显式设置） |
| launch 格式 | `.launch`（XML） | `*_launch.py` |
| 地图保存 | `map_saver -f .../lite3`（覆盖同名） | **先 `rm` 掉 `lite3.yaml/.pgm` 再调 `/map_saver_server`**（失败会留半张图） |
| 速度修正链 | VOA 安全节点改运动链路 | 走 `/cmd_vel_corrected` → `jetson2motion` |
| UDP 端口 | 43899（app）/ 43897（IMU）/ 43894→43893（控制） | 同左（端口复用，两栈**不能同时**跑 transfer） |

## 5. 共用风险

1. **硬编码 install/devel 路径**：脚本固定 `/home/ysc/lite_cog*`，迁移或重编译后不会自动恢复。
2. **无失败处理**：脚本多无 `set -e`；相机/transfer/VOA 用 `&` 后台起，**脚本返回不代表节点健康**。
3. **地图强绑定**：定位固定读 `system/map/lite3.{yaml,pcd}`，两者必须同版本；只存 pgm/yaml 不会更新 PCD。
4. **按消费者核对传感器**。厂商导航所用的 `/imu/data` 来自机身。ros1-slam 的 Super-LIO 与 Faster-LIO 使用 `/rslidar_points` 和雷达内置 `/livox/imu`。两路 IMU 的坐标与时钟需要分别确认。
5. **图形依赖**：`start_slam.sh` 用 `gnome-terminal`，无 DISPLAY 直接失败（headless 见 [`无头化与远程运维.md`](无头化与远程运维.md)）。
6. **两栈抢同一 UDP 端口**：ROS 1 的 `transfer` 与 ROS 2 的 `transfer_ros2` 都占 43897，**同时跑会导致 SLAM 拿不到里程计**（详见 [`../../scan-planner-note/02-避坑手册.md`](../../scan-planner-note/02-避坑手册.md) §12）。

## 6. 终端环境与系统服务

以下两组是各自独立的终端环境示例。只在已核实对应目录存在的全新 shell 中选择一组。加载环境不会切换 systemd 服务，Monitor 的遥测来源选择也不负责切换厂商 transfer。

```bash
# 到 ROS 1（清掉 foxy 残留）
unset AMENT_PREFIX_PATH COLCON_PREFIX_PATH
source /opt/ros/noetic/setup.bash && source /home/ysc/lite_cog/devel/setup.bash

# 到 ROS 2
source /opt/ros/foxy/setup.bash && source /home/ysc/lite_cog_ros2/install/setup.bash
export RMW_IMPLEMENTATION=rmw_cyclonedds_cpp ROS_DOMAIN_ID=0
```

> 核对两套服务状态和实际发布者。当前 ROS1 遥测可直接读取，无需另开 ROS2 桥。发现冲突时停止联测，不自动停服或切换版本。

## 7. 官方基线：版本、建图与导航（感知开发指南 §3/§7/§8 摘要）

原文见 [`官方原文/感知开发指南-V2.2.3.md`](官方原文/感知开发指南-V2.2.3.md)。**真机核验（2026-12-31）**：镜像 `~/Desktop/version_log.txt` 最新 **v3.3.0（2026.5.9，MID360→MID360s）**，当前 **ROS1 Noetic**，`lite_cog/system/map/` 为空、地图在 `lite_cog_ros2/system/map/`（pcd 864 MB + pgm + yaml，yaml 为相对路径 `lite3.pgm`）。

- 镜像 V3.2.1 起支持双栈。`print_ros_version.sh` 用于识别版本。`switch_ros_version.sh` 会更改环境和服务，涉及现场控制链。只读核对不执行切换。详见[主机控制与环境脚本](概览与环境/主机控制与环境脚本.md)。
- **建图方案分界 v3.1.04**：≥ 用 **Faster-LIO**（`faster-lio` → `pcd_2_gridmap`/`pcd2grid` → `map_server`）；< 用 `hdl_graph_slam`（`octomap` 转栅格）。真机 v3.3.0 → 走 Faster-LIO。
- 现场人员补充的镜像记录中，v3.1.4 增加 mid360 启动脚本，v3.2.4 将其接入建图导航，v3.3.0 记录变更到 MID360s。这里记录的是雷达接入沿革，建图方案的分界沿用上条原文。
- 厂商 `system/scripts/lidar/start_livox.sh` 在 ROS1 下指向 `msg_MID360s.launch`，在 ROS2 下指向 `msg_MID360s_launch.py`，选择 `MID360s_config.json`。旧 MID360 文件和 `start_lslidar.sh` 仍并存。启动文件反映默认选择，不能证明某个驱动进程已经运行。
- C16 和 Livox 配置都引用 `192.168.1.201`。本次收到 Livox 格式的点云和 IMU，复核时没有启动厂商驱动。综合配置与照片，接入按 MID-360S 准备。安装依据和待核实项见 [ROS1 静止联测](ROS1静止联测.md)。
- **建图操作**：遥控缓慢转向、离墙 ≥ 0.5 m；`start_slam.sh`（`gnome-terminal` 多终端：建图 / gridmap / save_map）→ `Ctrl+C` 存 `.pcd` → gridmap 终端输入 `1` 转栅格 → save_map 输入 `2` 保存。修图用 `gimp`：黑=障碍、白=可通行、灰=未知，**File → Overwrite usr_map.pgm**；改名后同步 `.yaml` 与 launch（ROS1 `local_rslidar_imu.launch` 的 `map_name`；ROS2 `lite_localization.launch.py` 的 `lite3.yaml`/`lite3.pcd`）。
- **定位导航**：`system/scripts/nav/start_nav.sh` → `hdl_localization`；Rviz "2D Pose Estimate"（成功打印 `initial pose received!!`）→ "2D Nav Goal" → APP 自主模式+起立；只有达到一定高度的物体才计为障碍物。
- **多目标点导航**：pipeline 录点（ROS1 `pipeline_tracking/tools/location_record.py`；ROS2 `LocationRecorder.py`/`LocationRecorder_EN.py`）+ `Task.py`。**真机航点目录为 `lite_cog_ros2/pipeline/src/data`（空）**，官方原文的 `pipeline/src/pipeline/data` 不存在。
- **导航参数**：ROS1 `nav/src/navigation/config/` 6 个 yaml（common/global/local costmap、global_planner、teb、move_base）；ROS2 `nav/src/dr_nav2/config/lite_nav2.yaml`。

> ⚠️ 官方笔误（真机已核实）：§5.1 把 `/leg_odom` 写成 `nav_msgs::Odometry`（实为 `PoseWithCovarianceStamped`，`/leg_odom2` 才是 Odometry）；§4.5 混用 `lite_cog_ros2/driver`/`drivers`（两栈目录名本就不同：ROS1 `drivers`、ROS2 `driver`）；§7.3 让「参考 7.1.2」启动雷达（实为 7.1.3）；§6.1 称跟随按距离调速（实为图像启发式 + PD）。详见 [103 README](README.md) 矛盾表。
