# SCAN-Planner × Lite3：部署、避坑、真机运行

> 目标仓库：[SCAN-Planner](https://github.com/wuyi2121/SCAN-Planner)（main 分支，ROS 1 版）
> 作业空间：`/home/test/scan_planner`（103 主机，用户 `ysc`）
> 数据来源：103 主机 SSH 实测 + 源码核查（commit `348e8a5`）+ 2026-09-30 真机联调

## 三篇怎么读

| 顺序 | 文件 | 回答什么 | 什么时候读 |
|---|---|---|---|
| ① | [01-部署与发布.md](01-部署与发布.md) | 能不能装、环境对不对、怎么编译、验收标准 | 换机 / 重装 / 排查编译问题 |
| ② | [03-真机运行.md](03-真机运行.md) | 一页照抄的启动顺序、三条安全前提、建图五步 | **每次重启后开工前** |
| ③ | [02-避坑手册.md](02-避坑手册.md) | 25 章踩坑记录（狗不动、漂移、抢端口、规划失败…） | 出问题时按现象查 |

> "真机运行"排在"避坑"之前：先按流程跑通，卡住了再翻坑。

## 当前进度

| 阶段 | 状态 |
|---|---|
| 环境准备（代理 / apt 源 / ROS1 隔离） | ✅ 完成（清华 403 源已换 `ports.ubuntu.com`） |
| 拉取 + 编译（`-j2`，约 14 min） | ✅ 通过，0 错误 |
| 仿真冒烟（navi_mode=1, lidar） | ✅ 起点 −19,1 → 目标 5,0，约 24 m 抵达 |
| Lite3 参数适配 + A/B 回归 | ✅ 完成（避坑 §7、§8） |
| FAST-LIO 话题适配（`/LIO/*`） | ✅ 完成（`lio_relay.launch`） |
| 雷达定性 | ✅ **Livox Mid360**（`192.168.1.201`），非镭神 C16 |
| 真机数据链路 | ✅ 全通（点云 / IMU / 里程计 / 栅格 / Foxglove） |
| **本体运动闭环** | ⏳ 待完整验证（需站立 + 自主模式 + 4 Hz 心跳） |

## 三条不变的前提

1. **不需要 ros1_bridge**——输入侧全在 ROS 1 域；只有 `/cmd_vel` 一个跨栈点，且只桥一条 Twist；
2. **必须先停 `transfer_ros2`**——它占 UDP 43897，是"SLAM 不出里程计"的真凶（避坑 §12）；
3. **站立 + 自主模式 + 心跳**——缺一条机器人就不吃 `/cmd_vel`；判"有没有走"只看 `/leg_odom`。

## 脚本在哪

`/home/test/scan_planner/scripts/`：`env.sh`（ROS1 隔离）、`start_all.sh` / `stop_all.sh`、
`preflight.sh`（12 项预检）、`standup.sh`、`auto_mode.sh`、`body_link.sh`、`goal.sh`、
`build_map.sh`（copy/grid/archive）、`robot_state_probe.py`。

> 本目录下的 `scripts/` 为仓库侧副本；以 103 上的实际文件为准。
> 早期分阶段记录（兼容性评估、部署方案、命令清单、联调报告）已合并进上面三篇，原文件见 git 历史。
