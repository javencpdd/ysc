# 在 ROS1 和 ROS2 中订阅机器人状态

最近更新于 2026-12-30

[操作台](usage.md) · [故障排查](ros-troubleshooting.md) · [安装与升级](deployment.md)

## 数据从哪里来

103 的采集进程按需读取 120 发来的 `0x0901` 报文。两个发布进程可以同时使用这一份样本，各自在本版本 ROS 图内发布。发布进程与桥分开运行，选源不会启停发布器。两路出厂均关闭，按需在「操作台 → 状态发布器」单独开启或关闭。发布频率上限 10 Hz，只有新鲜样本才发送。

IMU、里程计和关节仍来自厂商或已有 ROS 节点。本站默认话题为 `/imu/data`、`/leg_odom2`、`/joint_states`。至少一类有效主数据才能维持 ROS 主源。只启用状态发布器不会创建 Master，也不会转发主话题或启动其他版本的厂商节点。

## 本机订阅示例

分别打开两个全新 Bash 终端，在 103 上运行。若登录脚本已经加载 ROS，先进入干净环境。消息脚本只加载本版发行版和已安装的消息前缀，不读取现场口令或修改服务。下列网络值适用于本站默认配置，使用其他 Master 或 Domain 时同步调整。

```bash
env -i HOME="$HOME" USER="$USER" PATH=/usr/bin:/bin LANG=C.UTF-8 bash --noprofile --norc
```

ROS1 Noetic 需要可达的 Master。确认 `ROS_MASTER_URI` 与桥及发布器一致后再开启 ROS1 发布。

```bash
source /opt/lite3-monitor/current/bin/ros-env.sh ros1
export ROS_MASTER_URI=http://127.0.0.1:11311
rosmsg show lite3_msgs/RobotStatus
rostopic echo -n 1 /lite3/robot_status
rostopic echo -n 1 /lite3/battery_state/percentage
```

ROS2 Foxy 在另一个干净终端中运行。使用 Ctrl+C 结束持续订阅。

```bash
source /opt/lite3-monitor/current/bin/ros-env.sh ros2
export ROS_DOMAIN_ID=0
ros2 interface show lite3_msgs/msg/RobotStatus
ros2 topic echo /lite3/robot_status lite3_msgs/msg/RobotStatus
ros2 topic echo /lite3/gait_state std_msgs/msg/Int32
```

在其他机器使用原生消息时，从相同版本构建工作区取 `lite3_msgs` 工程，包含生成的 `msg/RobotStatus.msg`，在目标发行版和目标架构上重新编译并加载。不要跨架构复制 103 的二进制库。只消费六个兼容话题时无须编译自定义消息。

## 话题与类型

| 话题 | ROS1 类型 | ROS2 类型 | 语义 |
|---|---|---|---|
| `/lite3/robot_status` | `lite3_msgs/RobotStatus` | `lite3_msgs/msg/RobotStatus` | 同一帧的原生消息，含设备、代次、序号、时间及 19 项状态 |
| `/lite3/status` | `std_msgs/String` | `std_msgs/msg/String` | 兼容 JSON，含 `timestamp` 和 19 个顶层字段 |
| `/lite3/battery_state` | `sensor_msgs/BatteryState` | `sensor_msgs/msg/BatteryState` | `percentage` 为 0 到 1，无测量值的电压、电流等为 NaN |
| `/lite3/basic_state` | `std_msgs/Int32` | `std_msgs/msg/Int32` | 当前基础状态码 |
| `/lite3/gait_state` | `std_msgs/Int32` | `std_msgs/msg/Int32` | 当前步态码 |
| `/lite3/policy_state` | `std_msgs/Int32` | `std_msgs/msg/Int32` | 当前策略码 |
| `/lite3/motion_state` | `std_msgs/Int32` | `std_msgs/msg/Int32` | 当前运动状态码 |

`battery` 按百分数 0 到 100 表示。`velocity_body` 的 x、y 为 m/s，yaw 为 rad/s。超声波前后距离以 m 计。原生消息将这两组嵌套字段展开成 `velocity_body_x` 等带下划线的字段。`task_state`、`error_state`、`touch_down_and_stair_trot`、`is_charging` 是协议预留值，仅保留原值，不能据此推断故障、任务、上下楼或充电状态。标准电池消息的充电状态为 UNKNOWN。

`source_stamp` 是采集端 UNIX 时间。`received_mono_ns` 只在同一主机、同一次开机内可比。跨设备消费者请用接收端单调时钟判断断流，并按 `robot_id`、`producer_epoch`、`seq` 判别重复或乱序，避免重启后误丢新代次。

## 配置边界

`/etc/lite3-monitor/lite3-01/` 下的 `device.json` 定义设备名和两版前缀。`publishers.json` 的 `native` 控制是否额外发布原生消息，`status_input` 指定桥使用 `native` 或 `json` 中的一种，避免一份样本被融合两次。本站同时发布原生与兼容话题，桥订阅原生消息。两个环境各读取 `ros1.env` 或 `ros2.env`。同一版本的发布器与桥必须看到相同的 ROS 图。
