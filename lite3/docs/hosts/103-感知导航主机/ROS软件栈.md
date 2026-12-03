# ROS 双栈：Noetic（1）与 Foxy（2）对照

> 103 上**两套栈并行**，`~/.bashrc` 默认 source Foxy。合并自原 `ROS1软件栈/` 4 篇 + `ROS2软件栈/` 3 篇。
> 数据来源：103 实测（2026-09）。切换前先确认当前 shell 是哪个栈。

## 0. 一句话

| | ROS 1 (Noetic) | ROS 2 (Foxy) |
|---|---|---|
| 工作区 | `/home/ysc/lite_cog` | `/home/ysc/lite_cog_ros2` |
| 谁在用 | SCAN-Planner 那条线（3D 规划）、`track` 的 ROS1 副本 | **机器人实时链路**（`transfer_ros2.service`，active） |
| 编译方式 | `catkin_make` → `devel/setup.bash` | `colcon build` → `install/setup.bash` |
| 默认状态 | 除 `transfer.service`（disabled）外全手工 bring-up | 只有 `transfer_ros2` 自启，其余手工 |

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
| 传输 | `transfer/start_transfer.sh` → `transfer.service`（disabled） | 同名 → **`transfer_ros2.service`（active，自启）** |
| VOA | `voa/start_voa.sh` → `height_map_lite.launch` | `voa/start_voa.sh` → `voa_launch.py` |

## 3. 两条数据流

**ROS 1（规划/巡航线）**

```
雷达+IMU → faster-lio → /Odometry → hdl_localization(NDT) → move_base ← pipeline 任务状态机
                                     ↓
                             hdl/global_localization（可选重定位）
控制：pipeline → UDP 192.168.1.120:43893（本地 20001）
```

**ROS 2（实时链路）**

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
4. **传感器话题契约**：导航期望 `/rslidar_points` + `/imu/data`；换驱动必须核实 remap。
5. **图形依赖**：`start_slam.sh` 用 `gnome-terminal`，无 DISPLAY 直接失败（headless 见 [`无头化与远程运维.md`](无头化与远程运维.md)）。
6. **两栈抢同一 UDP 端口**：ROS 1 的 `transfer` 与 ROS 2 的 `transfer_ros2` 都占 43897，**同时跑会导致 SLAM 拿不到里程计**（详见 [`../../scan-planner-note/02-避坑手册.md`](../../scan-planner-note/02-避坑手册.md) §12）。

## 6. 切换姿势

```bash
# 到 ROS 1（清掉 foxy 残留）
unset AMENT_PREFIX_PATH COLCON_PREFIX_PATH
source /opt/ros/noetic/setup.bash && source /home/ysc/lite_cog/devel/setup.bash

# 到 ROS 2
source /opt/ros/foxy/setup.bash && source /home/ysc/lite_cog_ros2/install/setup.bash
export RMW_IMPLEMENTATION=rmw_cyclonedds_cpp ROS_DOMAIN_ID=0
```

> 切之前先 `ros2 topic list` / `rostopic list` 确认真没串味；跑 ROS 1 时**先停 `transfer_ros2.service`**。
