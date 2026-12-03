# yolo8 安装到新 Lite3 主机（MIGRATION）

> **统一格式**：三个组件同序（速览 / 前提 / 指定目录 / 体检 / 安装 / 验收 / 回滚 / 关系），
> 本文件 0~7 为主线、8+ 为专属附录；monitor 的目录只是脚本参数，该节已并入其安装章（共 0~6）。
> 另两份：[`../lite3_robot_monitor/MIGRATION.md`](../lite3_robot_monitor/MIGRATION.md)、
> [`../../common/ai-detect/MIGRATION.md`](../../common/ai-detect/MIGRATION.md)。
>
> 本目录是**从 103（`/home/test/yolo8`）剥离运行产物后的代码与资产**，不是 103 的实时工作副本
> （没有 `logs/`、`pic/`、`deploy/backup-*`）。

## 0. 一页速览

| 项 | 值 |
|---|---|
| 组件 | 检测+推流 worker（`lite3-yolo-publish`）、Web 控制台（`lite3-yolo-console`）、可选 rosbridge |
| 端口 | **8090**（控制台）、9090（rosbridge，仅 dual 模式） |
| 默认目录 | `/home/test/yolo8` |
| 可改 | ✅ 安装目录与运行用户——`deploy/install-to.sh` 自动改写 23 处路径（§2） |
| 运行用户 | 默认 `ysc`；unit 的 `User=` / `HOME=` 与目录属主必须一致 |
| 自启 | console 自启；**worker 不自启**（既定设计，需要时 `ctl start yolo`） |
| 验收 | `curl -o /dev/null -w '%{http_code}' http://127.0.0.1:8090/` → 200/302 |

## 1. 前提（硬门槛）

| 项 | 要求 | 不一致的后果 |
|---|---|---|
| SoC | Jetson Xavier NX（aarch64，6 核，6 GiB） | — |
| 系统 / JetPack | Ubuntu 20.04.6 / kernel `5.10.120-tegra` / **R35.4.1** | 差一代要重导 engine |
| CUDA / TensorRT | 11.4.19 / **8.5.2.2** | **跨版本 engine 加载失败**，必须重导出 |
| GStreamer | 1.16.3 + `nvv4l2h264enc` `rtmpsink` `rtspsrc` `v4l2src` `jpegdec` | 缺 `nvv4l2h264enc` → 软编码，帧率腰斩 |
| ROS | `/opt/ros/foxy`（只有 ROS2 通路需要） | 纯 RTMP 推流可缺 |
| Python | 3.8.10（**系统 python3，无 venv**） | 3.9+ 语法在真机直接炸 |
| 磁盘 / swap | ≥5 GB 空闲、建议 3 GB swap | 磁盘保护会主动停抓拍 |

**RK3588 的 120 不能迁**：无 CUDA/TRT/ROS，要替换模型、推理、编码三层，等于重写。

## 2. 指定安装目录

单元里有 **23 处** `/home/test/yolo8` 写死，另有 `User=ysc`、`HOME=/home/ysc`，
以及 `deploy/scripts/*.sh` 与 `install-retention.sh` 里的 `APP_DIR`。**不要手工 sed**，用脚本：

```bash
cd /path/to/yolo8

# ① 只落盘 + 改写路径（不碰 systemd，先检查）
bash deploy/install-to.sh /home/djw/yolo8 ysc

# ② 确认无误后：落盘 + 改写 + 装单元（不 enable、不 start）
bash deploy/install-to.sh /home/djw/yolo8 ysc --install --yes
```

| 步骤 | 动作 |
|---|---|
| 校验 | 绝对路径、无空格 / `#` / `&`、不在 `/tmp`；运行用户必须存在 |
| 复制 | `src console deploy config model note MIGRATION.md`；排除 `logs/ pic/ deploy/backup-* __pycache__ *.pyc .trt-timing-cache model/exports` |
| 改写路径 | 4 个 unit + `deploy/scripts/*.sh` + `install-retention.sh` 里的 `/home/test/yolo8` → 目标目录 |
| 改写用户 | 单元 `User=` → 指定用户；`Environment=HOME=` → 该用户家目录 |
| 建目录 | `logs/ pic/ model/exports/` |
| 装单元 | `--install` 时 `cp` 到 `/etc/systemd/system` + `daemon-reload` |

**安装位置铁律**：绝对路径、无空格、无 `#`/`&`、不放 `/tmp`、目录属主 = 运行用户。

## 3. 环境体检（在目标机上执行，只读）

> 以下命令全部在**新主机**上跑（不是笔记本）；笔记本只负责传包。

```bash
cat /etc/nv_tegra_release | head -1                                   # R35.4.1
python3 -c "import tensorrt as t; print(t.__version__)"               # 8.5.2.2
python3 -c "import numpy,cv2,gi; print(numpy.__version__, cv2.__version__)"
gst-inspect-1.0 nvv4l2h264enc >/dev/null && echo nvenc:OK || echo nvenc:MISSING
python3 --version; df -h / | tail -1; free -g | head -2
```

⚠️ **`numpy` / `cv2` 可能是用户级安装**（`~ysc/.local`）。换运行用户后会回落到 apt 旧版
（实测 1.23.1/4.9.0 → 1.17.4/4.2.0）：

```bash
sudo -u <新用户> python3 -c "import numpy,cv2;print(numpy.__version__,cv2.__version__)"
# 掉版本就补：sudo -u <新用户> pip3 install --user numpy==1.23.1 opencv-python==4.9.0.80
# 现场无外网：cp -a /home/ysc/.local/lib/python3.8/site-packages/{numpy,cv2}* → 目标用户 .local
```

## 4. 安装

### 4.1 两条来源

| 来源 | 做法 |
|---|---|
| **迁移包**（一个 tar） | `tar xzf yolo8-migration-*.tar.gz -C /tmp/pkg` → `bash /tmp/pkg/deploy/install-to.sh <目标> <用户> --install` |
| **本目录**（已入库的代码） | 直接在本目录跑 `deploy/install-to.sh`（_install-to.sh 会用 rsync 复制_） |

> ⚠️ 不要把 `/tmp/pkg` 当安装目录（`/tmp` 会被清理）。

### 4.2 装完必改四处

`<目标目录>/config/yolo8.json`：

| 字段 | 现在 | 改成 |
|---|---|---|
| `console.token` | `CHANGE_ME_ON_TARGET_HOST` 占位符 | 强令牌（不改为空口令） |
| `console.allowed_cidrs` | 旧机网段 | 目标机管理网段 |
| `source.rtsp_url` | `rtsp://192.168.1.120:8554/test` | 目标机相机流 |
| `stream.rtmp_url` | `rtmp://172.31.68.227:1936/live/lite3_yolo` | 目标机 RTMP 与 stream key |

改完必须 `restart console`（`EnvironmentFile` 只在启动时读一次）。

## 5. 验收

```bash
sudo chown -R ysc:ysc /home/djw/yolo8                     # 属主必须 = User=
<目标目录>/deploy/lite3-publish-ctl.sh start console
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8090/   # 200/302
systemctl show lite3-yolo-console -p User -p WorkingDirectory      # 与目标目录一致
<目标目录>/deploy/lite3-publish-ctl.sh start yolo                  # 需要推流时
tail -f <目标目录>/logs/yolo-publish.log                           # 冷启约 35 s
```

`ffprobe` 才是 RTMP 真通的证据（`push-buffer` 返回值不可靠）：

```bash
ffprobe -v error -show_entries stream=codec_name,width,height -of default=nw=1 rtmp://<远端>/live/<key>
```

## 6. 更新与回滚

```bash
# 只更新代码（不重装单元）
rsync -a --exclude logs/ --exclude pic/ <新包>/ <目标目录>/
<目标目录>/deploy/lite3-publish-ctl.sh restart

# 回滚（归档里有 unit + drop-in + 数据）
sudo tar xzf /home/ysc/lite3-service-backup/yolo-<stamp>.tar.gz -C /
sudo systemctl daemon-reload && sudo systemctl enable --now lite3-yolo-console

# 彻底卸载
sudo bash ../tools/lite3-service-clean/clean-lite3-services.sh --yes --purge --services yolo
```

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
tar tzf yolo8-migration-*.tar.gz | wc -l                       # 条目数
tar tzf yolo8-migration-*.tar.gz | grep -cE 'backup-|\.bak-|__pycache__|amd\.engine|/logs/|/pic/|exports/|uploads/'   # 必须 0
grep -rc 'jack1[4]19\|1761f47[d]560a' . 2>/dev/null | grep -v ':0'   # 必须为空
```

## 附：权威流程

逐阶段（0→7）、双机并存冲突、完整验收清单与常见坑见
[`note/23-yolo8移植部署流程.md`](note/23-yolo8移植部署流程.md)；ctl 与运维见 [`deploy/README.md`](deploy/README.md)。
