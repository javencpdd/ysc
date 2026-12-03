# 8005-yolo-web — 浏览器里看 YOLO 检测结果

**作用**：从上游 HTTP JPEG 源取帧 → 用 TensorRT engine 推理 → 在网页里显示带框画面，
同时把结构化结果挂到 `/status` 供脚本读取。**只负责"看"，不推流、不落盘。**

两个版本，按需选一个（端口都默认 8005，不要同时起）：

| 文件 | 能力 |
|---|---|
| `lite3_yolo_web.py` | 基础版：检测框 + 置信度 + 类别 |
| `lite3_yolo_web_track.py` | V2：`ultralytics model.track()` + **ByteTrack**，同一目标跨帧保持稳定 ID；`/status` 的 detections 里带 track id；自己画框以保证 ID 标签跨 ultralytics 版本一致 |

## 用法

```bash
# 基础版
python3 lite3_yolo_web.py --source http://127.0.0.1:8004/frame.jpg --port 8005

# 跟踪版（加 --tracker，默认 bytetrack.yaml）
python3 lite3_yolo_web_track.py --source http://127.0.0.1:8004/frame.jpg --port 8005
```

| 参数 | 默认 | 说明 |
|---|---|---|
| `--source` | `http://127.0.0.1:8004/frame.jpg` | 上游取帧地址；要广角就改成 `http://127.0.0.1:8006/frame.jpg` |
| `--port` | `8005` | HTTP 端口 |
| `--model` | `/home/test/yolo8/model/yolov8n_arm.engine` | TensorRT 引擎，与 TRT 8.5.2.2 绑定 |
| `--yolo-src` | `/home/test/yolo8/src` | 指到 `../yolo8/src`（含 vendored ultralytics），不靠 pip 安装 |
| `--conf` | `0.35` | 置信度阈值（8090 那套默认是 0.40，两者独立） |
| `--max-fps` | `10` | 推理上限帧率，别拉到 30（Xavier 上会挤占 ROS 侧） |
| `--tracker` | `bytetrack.yaml` | 仅 V2 |

## 依赖（强）

**必须已有 `../yolo8/` 工程**：engine 文件与 vendored `ultralytics` 都在里面。
单独把这个目录拷到一台没有 yolo8 的机器上跑不起来。

## 接口

`/` 预览页；`/status` 返回 JSON（当前帧时间、命中类别/置信度/box，V2 另有 track id）。

## 局限

- **不产生证据**：没有抓拍、没有 JSONL、没有留存策略 —— 这是它和 8090 控制台最本质的差别
- 单源单实例；多看一路要多起一个进程 + 换端口
- 跟踪 ID 是**短期关联**，遮挡或长时间丢失会换 ID，不是身份识别
- 无鉴权，仅内网
