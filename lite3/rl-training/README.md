# rl-training — Lite3 强化学习训练（从 m20Pro 拆分，2026-12-16）

> 来源：官方 [DeepRoboticsLab/rl_training](https://github.com/DeepRoboticsLab/rl_training)（BSD-3）。
> 2026-12-16 从 `m20Pro/rl-training/` 拆分至此，M20 与 Lite3 训练环境分离。

## 已迁入内容

| 路径 | 说明 |
|---|---|
| `source/.../velocity/config/quadruped/deeprobotics_lite3/` | Lite3 四足训练环境（5 文件：rough/flat env cfg + PPO cfg + 2×__init__） |
| `docs/imgs/deeprobotics_lite3.png` | Lite3 环境渲染图 |

Lite3 环境 ID：`Flat-Deeprobotics-Lite3-v0` / `Rough-Deeprobotics-Lite3-v0`（模块内 `gym.register` 自注册）。
Lite3 观测/动作维度为 `obs 45 → actions 12`，与 M20 的 57→16 不通用。

## 未迁入内容（在 m20Pro 侧）

完整的 rl_training 工程骨架（`pyproject.toml`、`scripts/`、assets、`velocity_env_cfg.py`、mdp/ 等）
仍保留在 `../../m20Pro/rl-training/`。Lite3 配置是**同一 Python 包下的子模块**，单独拿本目录不能独立训练。

两种使用方式：
1. **按官方结构用**：把本目录的 `deeprobotics_lite3/` 放回 `m20Pro/rl-training/.../config/quadruped/` 下再训练；
2. **独立用**：补全上层工程骨架（从上游 clone 一份），再把本目录配置覆盖进去。

> 拆分只是归档隔离，未改动任何 Python 源码；`__init__.py` 的 `gym.register` 注册逻辑保持原样。

## 关联

- Lite3 SDK：`../sdk-deploy/`；Lite3 主机资料：`../docs/`、`../yolo8/`。
- M20 训练：`../../m20Pro/rl-training/`（只保留 M20 wheeled 环境）。
