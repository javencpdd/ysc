# 云深处机器人资料工作区

本目录是多个机器人项目的资料与调研归档集合，各项目自包含、互不干扰。

| 子目录 | 内容 | 入口 |
|---|---|---|
| `lite3/` | Lite3 机器人（103 感知导航 / 120 运动控制）笔记、主机审计与运维资料；yolo8 检测推流、监控面板、`vision-labs/` 视觉实验台、wifi 双模工具、路由脚本 | [lite3/README.md](lite3/README.md) |
| `m20Pro/` | 山猫 M20 Pro 四足机器人资料与调研：官方文档、三主机 AOS/NOS/GOS 架构、RTSP→RTMP 推流链路与协议逆向、官方开源仓库（模型/RL 训练/导航栈/SDK）、ROS 2 部署路线 | [m20Pro/README.md](m20Pro/README.md) |
| `common/` | **跨机器人通用件**：`ai-detect/` 云端 AI 检测采样器（可跑任意有 RTSP 的主机）、`docs/视频检测接口.md` | [common/ai-detect/README.md](common/ai-detect/README.md) |

**归属规则**：只对某台机器人成立 → `lite3/` 或 `m20Pro/`；两套都能用、与机型无关 → `common/`；任务已结束的一次性脚本与结果不留档，结论写进对应目录的笔记即可。

> 说明：本文件仅作工作区顶层索引。各项目的详细说明、文件清单与阅读顺序请进入对应子目录的 `README.md`。

## 最近更新

- **2026-12-03**：按设备三分重构——撤销混装的 `辅助工具/`：`m20-ai-detect` → `common/ai-detect`（跨平台通用件），`lite3-wifi-mode` + `add-lite3-route.bat` → `lite3/tools/`，`add-m20-route.bat` → `m20Pro/scripts/`，`M20视频流AI检测-接入测试与实施方案.md` → `m20Pro/docs/`，`视频检测接口.md` → `common/docs/`。同时清理可再生缓存（node_modules / `__pycache__` / `.pytest_cache` / `.playwright-cli`，约 130 MB），把 80 MB 车端日志移出版本控制；11-20 无线排查的一次性脚本与 Playwright 快照已删除（结论保留在 `lite3/tools/lite3-wifi-mode/`）。
- **2026-10-14**：完成 `M20-pro/`（1.1GB）资料筛选整合——官方仓库资产（models / rl-training / nav-stack / sdk-deploy）与 196 主机流媒体链路（rtsp-rtmp）入库 m20Pro；`rtsp_stream/` 方案分析归档至 lite3；评估报告见 `m20Pro/analysis/05-M20-pro资料整合评估报告.md`。
