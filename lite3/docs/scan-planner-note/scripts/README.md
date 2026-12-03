# scripts — 真机操作脚本（仓库副本）

以 103 上 `/home/test/scan_planner/scripts/` 的实际文件为准；这里是**副本**，用于机器上丢了能补回来。

| 脚本 | 作用 | 对应笔记 |
|---|---|---|
| `auto_mode.sh` | 切自主模式 + 4 Hz 心跳（`auto` / `zero` / `handle`） | [03-真机运行](../03-真机运行.md) §3 |
| `auto_mode.py` | `auto_mode.sh` 的 Python 实现（UDP 直发，脚本依赖的底层） | 同上 |
| `body_link.sh` | 速度链路启停与状态（`start` / `stop` / `status`） | 同上 |
| `standup.sh` | 读本体状态、必要时起立（`basic_state=3` 门禁） | 同上 |
| `goal.sh` | 发目标点（`goal.sh x y z`，距离 ≥1.5 m） | 同上 |
| `robot_state_probe.py` | 只读状态/电量/朝向（AF_PACKET 旁路，不占端口） | 同上 |
| `view_pcd.sh` | 在 103 上快速预览 PCD（建图后自检点云是否正常） | [03-真机运行](../03-真机运行.md) §4 |

> 这三个动作是"机器人为什么不动"的三件套：**站立 → 自主模式+心跳 → 速度链路**，缺一不动。
> 完整启动顺序（含 roscore/雷达/SLAM/规划器）见 [03-真机运行](../03-真机运行.md) 的一页照抄。
