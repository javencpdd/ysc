# 8004-rgb-preview — 彩色相机浏览器预览

**作用**：直采 V4L2 彩色相机，在浏览器里看实时画面，并给 `8005-yolo-web` 提供取帧源。
也可以单独用来确认"相机到底通不通、画面是什么"。

## 实现

- `cv2.VideoCapture(device, cv2.CAP_V4L2)`，固定 `YUYV / 640×480 / 15 fps`，
  `BUFFERSIZE=2`（只留最新帧，避免积压导致的延迟）
- 纯 `http.server` 出图，不依赖 ROS、不录像、不改相机参数

## 用法

```bash
python3 lite3_rgb_web.py --device /dev/video4 --port 8004
```

| 参数 | 默认 | 说明 |
|---|---|---|
| `--device` | `/dev/video4` | 103 当时的设备号；换机或换 USB 口会变，先 `ls -l /dev/video*` |
| `--port` | `8004` | HTTP 端口 |

## 接口

| 路径 | 返回 |
|---|---|
| `/` | 单页预览（浏览器打开即看） |
| `/frame.jpg` | 当前帧 JPEG（供 8005 当 `--source`） |
| `/status` | JSON：分辨率 / 帧率 / 是否在采集 |

## 局限

- **无鉴权**，只监听 `0.0.0.0`，仅限机器人内网
- 单进程单相机；要第二路就再起一个实例换端口
- 不落盘、不录像；要留证用 `../../yolo8/` 的抓拍
- 相机被别的进程独占时（如 `rtsp_stream` 的 GStreamer 管线）会打不开，先确认谁在占 `/dev/video4`
