# 8006-wide-bridge — 广角 RTSP → 单帧 HTTP 桥

**作用**：把广角相机的 RTSP 流转成"只有最新一帧"的 HTTP JPEG，让 `8005-yolo-web`
用最简单的方式取帧。解决的是 RTSP 直连检测端时的两个老问题：握手慢、缓冲积压导致画面越来越滞后。

## 实现

- `cv2.VideoCapture(rtsp, cv2.CAP_FFMPEG)` 常驻拉流，线程只保留最新帧（丢旧帧）
- 自带 `--jpeg-fps` 限速，避免把 CPU 耗在编码没人看的帧上
- 不转码成 H.264、不推流，只出 JPEG

## 用法

```bash
python3 lite3_wide_bridge.py \
  --rtsp rtsp://192.168.1.120:8554/test \
  --port 8006 --jpeg-fps 15
```

| 参数 | 默认 | 说明 |
|---|---|---|
| `--rtsp` | `rtsp://192.168.1.120:8554/test` | 120 上 MediaMTX 发布的相机流 |
| `--port` | `8006` | HTTP 端口 |
| `--jpeg-fps` | `15` | 出 JPEG 的上限帧率 |

## 接口

| 路径 | 返回 |
|---|---|
| `/` | 单页预览 |
| `/frame.jpg` | 最新帧 JPEG |
| `/status` | JSON：源地址、分辨率、最近帧时间 |

## 与 8005 配合

```bash
python3 ../8005-yolo-web/lite3_yolo_web.py --source http://127.0.0.1:8006/frame.jpg
```

## 局限

- 只服务"看图/取帧"，**不能当推流方案**（无编码、无多播、无历史）
- 上游 RTSP 断开时会一直重连，`/status` 里能看出最近帧时间停止更新
- 无鉴权，内网使用
