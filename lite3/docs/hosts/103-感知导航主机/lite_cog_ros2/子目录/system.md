# system：启动脚本与地图约定

> **最后更新**：2026-12-31（官方文档编译 / 真机复核）

[返回总览](../README.md)。远端路径：`/home/ysc/lite_cog_ros2/system`。

## 1. 定位与结构

本目录没有 package.xml/CMakeLists.txt，不是 ROS 包；通过 shell 脚本串联其他工作区。

```text
system/
├── scripts/
│   ├── depth_camera/realsense/start_realsense.sh
│   ├── lidar/start_livox.sh、start_lslidar.sh
│   ├── transfer/start_transfer.sh
│   ├── voa/start_voa.sh
│   ├── nav/start_nav.sh
│   └── slam/start_slam.sh、gridmap.sh、save_map.sh
└── map/lite3.yaml
```

脚本精确路径见[采集文件索引](../附录/源码文件索引.md)；角色是选择环境与进程入口，没有自己的节点类、ROS Topic、Service 或 Action。

## 2. 启动关系

| 脚本 | 实际目标 | 特别注意 |
| --- | --- | --- |
| start_transfer.sh | transfer/transfer_launch.py | UDP 端口不可被其他实例占用 |
| start_voa.sh | voa/voa_launch.py | 需要深度点云、IMU、里程计等输入 |
| start_realsense.sh | realsense2_camera/dr_camera_launch.py | 已补齐并由 install 链接读取；默认 424×240@30 深度流与无纹理点云，不自动载入 d435i.yaml；硬件未启动验证 |
| start_livox.sh | livox_ros_driver2/msg_MID360s_launch.py | MID360s 配置、雷达 IP 与外参 |
| start_lslidar.sh | lslidar_driver/lslidar_c16_launch.py | 与 Livox 通常二选一 |
| start_nav.sh | hdl_localization/lite_localization.launch.py | source navigation2-foxy 后 source nav |
| start_slam.sh | gnome-terminal 打开建图、gridmap、save_map 三条支线 | 需要图形会话；不是自动完成全部建图步骤 |
| gridmap.sh | 输入 1 后启动 pcd2grid | 依赖已保存 PCD |
| save_map.sh | 输入 2 后调用保存地图服务 | 先删除旧 pgm/yaml，需谨慎 |

多个脚本设置 RMW_IMPLEMENTATION=rmw_cyclonedds_cpp，并设置 ROS_LOG_DIR；transfer 日志走 system/log，部分模块走各自 run_log。部分脚本后台执行 launch，shell 返回不代表节点已成功就绪；部分脚本依赖父进程已配置 ROS 环境。

## 3. 地图参数与保存

> **2026-12-31 真机复核**：`lite_cog_ros2/system/map/` 现有 `lite3.pcd`（864 MB，12-14 22:40）、`lite3.pgm`、`lite3.yaml`、`lite3_bad_backup.pcd` 与 `test/`；`lite3.yaml` 已更新为 `image: "lite3.pgm"`（相对路径）、`resolution: 0.05`、`origin: [-3.55, -7.05, 0]`、`negate: 0`、`occupied_thresh: 0.65`、`free_thresh: 0.196`、`mode: trinary`。下文 2026-09 审计口径（缺图、绝对路径、origin [-37.7,-4.1,0]）已过时，保留作历史参考。

（2026-09 审计历史口径：image 为绝对路径 `/home/ysc/lite_cog_ros2/system/map/lite3.pgm`、origin=[-37.7,-4.1,0]、free_thresh=0.25，目录中未见 pgm/pcd；2026-12-31 复核时上述均已更新，见上。）复制到其他路径或主机后，也必须检查 YAML 内 image 的路径（现为相对路径时按 yaml 所在目录解析）。

save_map.sh 调用 `/map_saver_server/save_map`，类型 nav2_msgs/srv/SaveMap；服务由 pcd2grid 启动的 Nav2 进程提供。脚本本身不是服务端。它在调用服务前移除旧 PGM/YAML，保存超时或服务缺失可能导致旧图丢失。

## 4. 使用方式与维护边界

入口形式是 `bash /home/ysc/lite_cog_ros2/system/scripts/<模块>/<脚本>.sh`；操作前读脚本，不要一次批量启动所有项。

建议顺序：确认 Foxy 环境与 RMW → 选择传感器驱动 → 确认 transfer 状态输入 → 按目的选择建图或定位导航 → 最后选择控制源/VOA。具体步骤受硬件状态和安全条件约束，不是本次已通过的启动测试。

这里没有声明或安装 systemd unit；不能因脚本存在就推断同名服务存在。Jetson2App 代码另调用 realsense_ros2.service、voa_ros2.service，需去 systemd 配置中单独核验，不能把 system/scripts 当成 unit 的等价物。

## 5. 官方操作基线对照

[感知开发指南 V2.2.3](../../官方原文/感知开发指南-V2.2.3.md) §8 与本节脚本入口一致：`system/scripts/lidar/start_{lslidar,livox,rslidar}.sh` 启动雷达（失败时 `ping 192.168.1.201` 检查通信）、`system/scripts/slam/start_slam.sh` 建图（输入 1 转栅格、输入 2 保存）、`system/scripts/nav/start_nav.sh` 定位导航、Rviz 用 "2D Pose Estimate" / "2D Nav Goal" 初始化与给目标点。官方另列 systemd 服务 `transfer_ros2` 与 `realsense_ros2`，与本节 shell 脚本是两套入口；本机服务状态见[总体分析](../../概览与环境/总体分析.md) §2。
