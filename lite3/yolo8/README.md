# yolo8 — 检测推流 + Web 控制台

Lite3 感知主机（103）上的**生产链路**：拉相机 RTSP → TensorRT 推理画框 → 硬件编码 → 推 RTMP，
同时把结构化结果落盘、提供 8090 控制台做管理与抓拍回看。

> 实验/调试用的浏览器直看（8004/8005/8006、3D 障碍物）在 [`../vision-labs/`](../vision-labs/README.md)，
> **不在本工程内**，两者可共用同一个 `model/*.engine`。

## 三种用途，三个入口（先看这张表）

| 我要… | 看 | 备注 |
|---|---|---|
| **装到新主机 / 换目录** | [`MIGRATION.md`](MIGRATION.md) | 统一格式（0~7 节）；`deploy/install-to.sh` 自动改写 23 处路径 |
| **日常运维**（起停、看日志、改配置、留存清理） | [`deploy/README.md`](deploy/README.md) | `lite3-publish-ctl.sh start\|stop\|status` 是唯一入口 |
| **排障**（不出帧、推不上、控制台打不开） | [`note/23-yolo8移植部署流程.md`](note/23-yolo8移植部署流程.md) 与 [`note/双通路发布-踩坑记录.md`](note/双通路发布-踩坑记录.md) | 先看 `logs/` 再翻这两篇 |

## 结构

```
yolo8/
├── MIGRATION.md        # 装：硬门槛、指定目录、体检、验收、回滚 + 迁移包附录
├── src/                # 推理与发布源码（含 vendored ultralytics/，不靠 pip 装）
├── console/            # Web 控制台（纯标准库）+ static/ 前端
├── deploy/             # ctl 脚本、systemd 模板、install-to.sh、install-retention.sh
│   └── README.md       # ★ 运维手册（ctl / 环境变量 / 依赖 / 故障速查）
├── config/yolo8.json   # 唯一配置（令牌/网段/RTSP/RTMP 四处换机必改）
├── model/              # yolov8n_arm.engine + .pt/.onnx（重导原料）
└── note/               # 笔记，见 note/README.md
```

## 两条铁律

1. **不要命令行直接跑 `python3 run_tracker_publish.py`**——必须走 `deploy/lite3-publish-ctl.sh`，
   否则 `logs/yolo.pid` 缺失，控制台的"运行状态"会误判为未运行。
2. **worker 不自启是设计**（console 自启）：装完只见 8090 能开、没有推流，是正常的。

## 端口

| 端口 | 谁 | 说明 |
|---|---|---|
| 8090 | console | 管理面，**没有实时画面**（只有状态/日志/抓拍回看） |
| 9090 | rosbridge | 仅 `dual` 模式需要 |

> 想让浏览器看带框的实时画面：见 [`../vision-labs/8005-yolo-web/`](../vision-labs/8005-yolo-web/README.md)，
> 或让远端 SRS 出 HLS/HTTP-FLV（本工程只推 RTMP，浏览器不支持 RTMP）。
