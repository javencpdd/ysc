# vision-labs — Lite3 视觉/感知实验台（2026-10/11）

> **性质：实验代码，不是生产链路。** 无 systemd、无自启、无鉴权、无落盘留存；
> 手工 `python3` 起、关掉即止。生产链路请用 [`../yolo8/`](../yolo8/MIGRATION.md)。
>
> **来源**：2026-12-03 从 103（`ysc@192.168.1.103`）的 `/home/ysc/` 原样拉回，
> 8 个文件 md5 逐一核对一致。原始工作目录：5 个 `.py` 在 `/home/ysc/` 根下，
> 4 个障碍物文件在 `/home/ysc/lite3_gpu_obstacles/`。

## 这套东西解决什么问题

不改动推流链路，也能**用浏览器直接看检测/点云结果**，用来调参、验证算法、
对比性能。典型场景：换模型阈值、试跟踪器、验证广角相机覆盖、量 CUDA 加速比。

与 `../yolo8/` 的分工：

| | `yolo8/`（8090） | `vision-labs/`（8004/8005/8006） |
|---|---|---|
| 定位 | 生产：检测→画框→编码→推 RTMP→抓拍留证 | 实验：检测→浏览器看图 |
| 技术栈 | GStreamer + TensorRT + 硬件编码 | OpenCV 抓帧 + HTTP JPEG |
| 远程可达 | 是（推 SRS） | 否（仅局域网浏览器） |
| 服务化 | systemd + 控制台 + 看门狗 | 无，手工起 |

## 组件与端口

| 目录 | 端口 | 作用 |
|---|---|---|
| [`8004-rgb-preview/`](8004-rgb-preview/README.md) | 8004 | V4L2 直采彩色相机 → `/frame.jpg` + `/status` |
| [`8006-wide-bridge/`](8006-wide-bridge/README.md) | 8006 | 广角 RTSP → 只留最新帧的 HTTP JPEG 桥 |
| [`8005-yolo-web/`](8005-yolo-web/README.md) | 8005 | 取上游帧跑 YOLO，浏览器出图（V2 带 ByteTrack ID） |
| [`obstacle-3d/`](obstacle-3d/README.md) | 自定 | ROS2 点云 → 地面分割 → 聚类成 3D 框（含 CUDA 加速壳） |
| [`calibration/`](calibration/README.md) | — | 广角标定实验（**只有说明，数据不进库**） |

## 依赖

| 依赖 | 说明 |
|---|---|
| Python 3.8.10 | 103 系统 python3，**不要用 3.9+ 语法**（真机会炸） |
| `opencv-python`（cv2） | 8004 的 V4L2 采集、8006 的 RTSP 解码、8005 的 JPEG 编解码 |
| `numpy` | 图像与点云数组 |
| `ultralytics` | **不单独安装**，用 `../yolo8/src/ultralytics`（vendored），靠 `--yolo-src` 指过去 |
| TensorRT engine | 默认 `../yolo8/model/yolov8n_arm.engine`，与 103 的 TRT 8.5.2.2 绑定 |
| CUDA 11.4 | 仅 `obstacle-3d/gpu_obstacle_backend.py` 需要；纯 CPU 用 `obstacle_backend_step1.py` |

## 启动顺序（典型：彩色相机 + 检测）

```bash
# ① 彩色相机预览（先在浏览器确认有画面）
python3 8004-rgb-preview/lite3_rgb_web.py --device /dev/video4 --port 8004

# ② 检测页（上游默认就指向 8004）
python3 8005-yolo-web/lite3_yolo_web.py \
  --source http://127.0.0.1:8004/frame.jpg \
  --model /home/test/yolo8/model/yolov8n_arm.engine \
  --yolo-src /home/test/yolo8/src \
  --conf 0.35 --max-fps 10 --port 8005
# 浏览器打开 http://<103-IP>:8005/
```

要看广角相机，把 8006 起起来，再把 8005 的 `--source` 改成
`http://127.0.0.1:8006/frame.jpg` 即可，8005 本身不用改代码。

## 已知事实与坑

- **8004 默认 `/dev/video4`** 是 103 当时的设备号，换机/换 USB 口会变，先用 `ls -l /dev/video*` 确认。
- **8005 的默认上游是 8004**（彩色），不是广角；用广角要显式改 `--source`。
- 三个服务都**只监听 0.0.0.0 且无鉴权**，只可在机器人内网使用，不要映射到公网。
- 每帧走 HTTP 轮询 JPEG，**多人同时看会线性放大 CPU/带宽**，不是放流方案。
- 本套**不落盘**：要抓拍留证、要回看历史，用 `../yolo8/` 的控制台（8090）。
- `obstacle-3d/` 明确标注“仅感知验证，不得用于导航放行”，别接到 nav 的 costmap。
- 所有文件保留 CRLF/LF 原样；103 上是 LF，Windows 检出后为 CRLF，不影响运行。

## 为什么没有 `wide_calibration` 的 133 MB 数据

那批是实验采集（221 jpg / 34 png / 34 npy / 26 npz / 9 zip），属于一次性标定产物，
放 git 会让仓库再涨 133 MB。现状：**数据只在 103 的 `/home/ysc/wide_calibration/`**，
说明见 [`calibration/README.md`](calibration/README.md)。需要归档时单独打包，不要提交。
