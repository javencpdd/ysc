# YOLOv8 手动部署到 Lite3

## 0. 本次安装

| 项目 | 本文示例 |
| --- | --- |
| 部署主机 | `192.168.1.103`，登录和运行账号均为 `ysc` |
| 安装目录 | `/home/djw/yolo8` |
| 相机源 | 120 提供的 `rtsp://192.168.1.120:8554/test` |
| 控制台 | `http://192.168.1.103:8090/` |

流程是在开发机上传迁移包，在 103 安装一次，然后填好配置并启动控制台。检测和推流服务按需开启。已有迁移包时可以直接到第 3 节。

## 1. 目标机前提

本文以 Jetson Xavier NX、JetPack R35.4.1、TensorRT 8.5.2.2 和系统 Python 3.8 为参考环境。TensorRT 引擎随 GPU 和 TensorRT 版本匹配，换机时若引擎无法加载，用同包的 ONNX 或 PT 在目标环境重导出。

安装脚本需要 `rsync`。控制台使用系统 Python 3，检测和推流还依赖 NumPy、OpenCV、TensorRT 和 GStreamer。当前 worker 启动脚本会加载 `/opt/ros/foxy/setup.bash`，只推 RTMP 时也需要该文件。运行账户更换后，应以新账户验证 Python 导入。

## 2. 开发机打包并上传

用 Git Bash 进入本地 `lite3/yolo8` 工程根目录。迁移包保存在项目的 `dist/` 中。

```bash
mkdir -p dist &&
  SRC="$PWD" bash deploy/make-migration-bundle.sh "$PWD/dist"
```

把下列命令中的文件名换成脚本本次输出的文件名，再上传到 103。

```bash
scp 'dist/yolo8-migration-YYYYMMDD-HHMMSS.tgz' ysc@192.168.1.103:/tmp/lite3-yolo8-migration.tgz
```

已有迁移包时可以直接上传。打包清单见第 8 节。

## 3. 登录 103 并检查环境

在开发机用 `ssh ysc@192.168.1.103` 登录。下面的命令均在 103 上执行。

```bash
id -un
command -v rsync
python3 --version
python3 -c 'import numpy, cv2, gi, tensorrt; print(numpy.__version__, cv2.__version__, tensorrt.__version__)'
head -n 1 /etc/nv_tegra_release
gst-inspect-1.0 nvv4l2h264enc >/dev/null && echo '硬件编码可用'
test -r /opt/ros/foxy/setup.bash && echo 'ROS Foxy 环境可用'
df -h /home/djw
ss -ltn '( sport = :8090 )'
```

应以 `ysc` 运行检查。首次安装时 8090 应空闲，`ss` 只显示表头。检查失败时先补齐对应依赖，部署脚本本身只负责安装工程文件和服务单元。

## 4. 在 103 安装并配置

### 解包并安装一次

```bash
if [ ! -d /home/djw/yolo8 ]; then
  sudo install -d -m 0755 -o ysc -g "$(id -gn ysc)" /home/djw/yolo8
fi
```

```bash
stage=$(mktemp -d) &&
  tar -xzf /tmp/lite3-yolo8-migration.tgz -C "$stage" &&
  bash "$stage/deploy/install-to.sh" /home/djw/yolo8 ysc --install
```

核对脚本打印的源目录、安装目录和运行账号，然后输入 `y`。这一遍会复制文件、改写路径并注册 systemd 单元，服务留待配置完成后手动启动。已有配置优先保留。

如果源码已通过其他方式放到 103，直接进入那份源码的根目录，运行 `bash deploy/install-to.sh /home/djw/yolo8 ysc --install`。目标目录应由 `ysc` 管理并可写，安装目录应是 `/tmp` 之外的绝对路径。

### 修改运行配置

编辑 `/home/djw/yolo8/config/yolo8.json`。

| 字段 | 填写内容 |
| --- | --- |
| `console.token` | 控制台访问令牌，替换包内的占位值 |
| `console.allowed_cidrs` | 管理电脑所在网段，例如 `192.168.1.0/24` |
| `source.rtsp_url` | 实际相机源，本文为 `rtsp://192.168.1.120:8554/test` |
| `stream.rtmp` 和 `stream.rtmp_url` | 需要推流时将 `rtmp` 设为 `true`，并填写实际推流地址 |

保存后可以先检查 JSON 语法。

```bash
python3 -m json.tool /home/djw/yolo8/config/yolo8.json >/dev/null
```

## 5. 启动与验收

先启动控制台，确认服务用 `ysc` 运行，工作目录为 `/home/djw/yolo8/console`。

```bash
sudo systemctl start lite3-yolo-console.service
systemctl show lite3-yolo-console.service -p ActiveState -p User -p WorkingDirectory
curl -fsS http://127.0.0.1:8090/healthz
curl -sS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8090/
```

服务应为 `active`，`/healthz` 应返回 `"ok": true`，首页 `/` 应返回 HTTP 200。若健康检查通过但首页返回 404，检查安装目录的 `console/static/index.html`，并确认已使用新版 `console/server.py`。然后从管理电脑浏览 `http://192.168.1.103:8090/`。确认控制台工作后，如需检测或推流，再执行以下命令。

```bash
sudo systemctl start lite3-yolo-publish.service
tail -n 50 /home/djw/yolo8/logs/yolo-publish.log
```

需要确认 RTMP 是否可以播放时，用 `ffprobe` 检查实际的播放地址和视频流信息。首次验收完成后，如需让控制台随系统启动，执行 `sudo systemctl enable lite3-yolo-console.service`。

## 6. 更新与回滚

更新时先上传并解开新包，再运行第 4 节同一条安装命令。目标目录已有的 `config/yolo8.json`、`deploy/yolo-publish.env`、日志和抓拍目录会保留。更新完成后，重启正在运行的服务。

```bash
sudo systemctl try-restart lite3-yolo-console.service lite3-yolo-publish.service
```

如需停用、归档或卸载，请按 [Lite3 服务清理工具](../tools/lite3-service-clean/README.md) 的 YOLO8 组件说明操作。

## 7. 与其它组件的关系

| 组件 | 关系 |
|---|---|
| `../lite3_robot_monitor/` | 独立，8000/43900；同机跑时注意资源（yolo8 单核 ~80%、内存 ~2.6 GB） |
| `../../common/ai-detect/` | 独立，5050；同一路 RTSP 可多客户端同时拉，不抢流 |
| `../vision-labs/` | 实验台（8004/8005/8006），**复用本工程的 `model/*.engine` 与 `src/ultralytics`** |
| 相机源 | 通常来自 120 的 MediaMTX（`rtsp://192.168.1.120:8554/test`） |

---

## 8. 迁移包构成

| 目录 | 体积 | 说明 |
|---|---|---|
| `src/` | 4.3 MB | 推理与发布源码，**含 vendored `ultralytics/`**（不靠 pip 装） |
| `console/` | 0.8 MB | Web 控制台（纯标准库），含 P4.7 后的界面 |
| `deploy/` | 0.3 MB | ctl 脚本、`systemd/` 模板、`install-retention.sh`、`make-migration-bundle.sh`、`install-to.sh` |
| `config/` | 2 KB | `yolo8.json`，**已脱敏，换机必改** |
| `note/` | 0.8 MB | 排障文档，重点 `23-*`（换机）与 `08-*`（控制台改造 v2） |
| `model/` | 32 MB | `yolov8n_arm.engine`（同 TRT 版本可直接用）+ `.pt`/`.onnx`（版本不符时重导的原料） |

**有意排除**：`logs/` `pic/` `deploy/backup-*` `__pycache__/` `*.bak-*` `.git/` `*.pyc`、
`model/yolov8n_amd.engine`（x86 专用）、`model/exports/`（`.trt-timing-cache` 与 GPU+TRT 绑定，
带去不如重建）、`model/uploads/`。

## 9. 重新打包

源机上一条命令：

```bash
bash /home/test/yolo8/deploy/make-migration-bundle.sh /tmp
```

脚本内置排除清单自检（包内出现 `backup-`/`.bak-`/`__pycache__`/`amd.engine` 即报错退出），
打包前还会扫描已知令牌明文。

## 10. 脱敏与安全

本包与 103 上的原文**有意不同**：

| 位置 | 处理 |
|---|---|
| `config/yolo8.json` 的 `console.token` | → `CHANGE_ME_ON_TARGET_HOST` |
| `console/configlib.py` 的 `DEFAULT_TOKEN` | → 同一占位符（仍是合法 ASCII，不影响校验逻辑） |
| `server.py` / `configlib.py` 注释里的默认令牌 | → 指向 `DEFAULT_TOKEN` |
| `note/*.md` 里的令牌明文与旧哈希 | → `***已脱敏***` |
| `console/token.deprecated-20261022`（旧令牌残留文件） | 包内不包含 |

仍需注意：

- `src/hub_sdk/config.py` 有一个 Firebase Web API Key（`AIzaSy…`）——vendored Ultralytics Hub SDK
  自带的**第三方客户端公开凭据**（Firebase Web Key 按设计公开），本包未改动，公开上传前自行评估；
- 目标机部署后**第一件事**是改 `console.token`；
- 本包不含 `.git`，也不含任何 `.bak-*`。

## 11. 包校验

```bash
bundle='dist/yolo8-migration-YYYYMMDD-HHMMSS.tgz'               # 替换成本次文件名
tar tzf "$bundle" | wc -l                                     # 条目数
tar tzf "$bundle" | grep -cE 'backup-|\.bak-|__pycache__|amd\.engine|/logs/|/pic/|exports/|uploads/'   # 必须 0
grep -rc 'jack1[4]19\|1761f47[d]560a' . 2>/dev/null | grep -v ':0'   # 必须为空
```

## 附：历史迁移与运维资料

旧机部署记录、双机并存与排障见 [`note/23-yolo8移植部署流程.md`](note/23-yolo8移植部署流程.md)。
日常运维见 [`deploy/README.md`](deploy/README.md)。
