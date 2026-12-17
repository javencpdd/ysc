# ai-detect 安装到新 Lite3 主机

> 统一格式：与 yolo8、monitor 同序（速览 / 前提 / 指定目录 / 体检 / 安装 / 验收 / 回滚 / 关系）；
> 另两份：[`../../lite3/yolo8/MIGRATION.md`](../../lite3/yolo8/MIGRATION.md)｜
> [`../../lite3/lite3_robot_monitor/MIGRATION.md`](../../lite3/lite3_robot_monitor/MIGRATION.md)。
> 本文件是"手动迁移"的逐步操作；逐条实测与权衡见 [`docs/迁移到Lite3.md`](docs/迁移到Lite3.md)。

## 0. 一页速览

| 项 | 值 |
|---|---|
| 组件 | 抽帧采样器（常驻，默认关闭）+ 可视化控制台（5050） |
| 运行主机与账号 | `192.168.1.103`，用 `ysc` 登录并运行服务 |
| 安装目录 | `/home/djw/lite3-ai-detect`（代码与采集数据同目录） |
| 视频源 | 120 的 MediaMTX：`rtsp://192.168.1.120:8554/test` |
| 控制台 | `http://192.168.1.103:5050/` |
| 端口 | 5050（控制台），无其它监听 |
| 部署配置 | 方式 A 和 B 都从 `deploy/site.env` 生成两份服务配置（§2） |
| 自启 | **两项服务装完都是 `disabled`**：控制台要手动 enable，采集器要手动开 |
| 验收 | `curl -sS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:5050/` → `200` |

流程顺序：**先在 103 检查环境与目录 → 从开发机上传 → 回 103 安装服务 → 验收**。120 始终只负责提供 RTSP。

## 1. 前提

| 项 | 要求 | 说明 |
|---|---|---|
| Python | 3.8 及以上，**用系统 `python3`** | 运行部分只用标准库，无需 pip 安装 |
| FFmpeg | `ffmpeg` + `ffprobe` 可用 | 抽帧与抓单帧自检 |
| 视频源 | 103 能取到 120 的 RTSP 一帧 | MediaMTX 需在推流；不推则取不到帧 |
| AI 服务 | 能访问 `site.env` 中 `AI_BASE` 指定的服务（默认 `http://jsxy.aihyzh.com:30881`） | 不通时采样器会积压 `spool/` |
| 端口 | 5050 空闲 | 被占用就先确认监听者，或改端口并同步改验收地址 |
| sudo | **需要口令**（非免密），交互式输入 | `bootstrap.sh` / `console-bootstrap.sh` 会调用 |
| 初始状态 | 首次安装用**空目录** | 已有文件先 `ls -la` 核对内容与属主 |

## 2. 填写部署配置与安装目录

在开发机的 `common/ai-detect` 根目录配置一次，随后任选第 4 节的一种上传方式。首次从模板复制，已有文件时直接编辑。

```bash
[ -e deploy/site.env ] || cp deploy/site.env.example deploy/site.env
```

```dotenv
APP_ID=lite3
DEPLOY_HOST=ysc@192.168.1.103
DEPLOY_DIR=/home/djw/lite3-ai-detect
RTSP01='rtsp+tcp://192.168.1.120:8554/test|fps=1'
CONSOLE_PORT=5050
```

单路视频只填 `RTSP01`，控制台显示为 `rtsp01`。增加视频源时另起一行写 `RTSP02`。需要自定义 AI 服务时填 `AI_BASE`，需要访问令牌时填 `CONSOLE_TOKEN`。令牌留空时，能访问控制台端口的客户端可以直接调用 API。

`site.env` 是填写部署参数的入口。两种方式都会用它生成目标目录下的 `lite3-ai-detect.env` 和 `lite3-ai-console.env`，供服务运行时读取。`deploy/profiles/lite3-single.env` 是脚本在识别到 Lite3 且缺少采集配置时使用的单路预设。

在 103 上由 `ysc` 创建目标目录并确认可写。代码、运行配置和采集数据都在此目录。

```bash
mkdir -p /home/djw/lite3-ai-detect
test -w /home/djw/lite3-ai-detect && ls -ld /home/djw/lite3-ai-detect
```

若 `ysc` 无权在 `/home/djw` 下创建，只为这次安装建目录：

```bash
sudo install -d -m 0750 -o "$(id -un)" -g "$(id -gn)" /home/djw/lite3-ai-detect
```

**路径要求**：绝对路径、无空格、不放 `/tmp`（会被清理）；属主必须是运行用户。
若目录里已有文件，先 `ls -la /home/djw/lite3-ai-detect` 核对——部署只动这个目录、第 4 节的服务与辅助配置。

## 3. 环境体检（在 103 上）

```bash
hostname; id -un                                    # 期望 ysc
python3 -V                                          # ≥3.8
command -v ffmpeg ffprobe                           # 两个都要有
ss -ltn '( sport = :5050 )'                         # 首次安装应只有表头
df -h /home/djw

# 取一帧验证视频链路（不落盘）
timeout 15s ffmpeg -hide_banner -nostdin -rtsp_transport tcp \
  -i rtsp://192.168.1.120:8554/test -frames:v 1 -f null -
```

判读：

| 现象 | 含义 |
|---|---|
| 输出 `frame=    1` 后退出 | ✅ 视频链路正常 |
| `timeout` 返回 `124` | 超时：先查 103→120 网络与 MediaMTX 是否在推流 |
| `ss` 有监听 | 5050 被占用：确认监听者，或改端口（同时改 §0 的验收地址） |

> 别用 `curl http://…:8554` 探 RTSP 端口——8554 是 RTSP，curl 会等到超时返回 `000`。

## 4. 安装

### 4.1 方式 A：脚本同步（推荐）

在开发机执行。脚本根据第 2 节填写的 `deploy/site.env` 同步代码和生成运行配置，原始 `site.env` 留在开发机。

```bash
bash deploy/install.sh --check          # 核对目标主机、账号、APP_ID、目录
bash deploy/install.sh --no-restart     # 同步代码 + 首次生成两份 env + 远端导入自检
```

> 开发机用 WSL 时确认密钥可用。脚本会检查 `python3` 和 `python` 是否可用，也可用 `PYTHON=python` 显式指定。
> 报 `Permission denied (publickey)` 就走方式 B。

### 4.2 方式 B：SCP 手动上传

使用同一份 `deploy/site.env`。先在 103 上以 `ysc` 准备临时上传目录，确认属主与后面 SCP 的登录账号一致。

```bash
input=/home/djw/lite3-ai-detect/.deploy-input
test "$(id -un)" = ysc &&
  test ! -L "$input" &&
  install -d -m 0700 "$input" &&
  test -O "$input" &&
  ls -ld -- "$input"
```

如果之前用其他账号创建了这个空目录，可用 `sudo install -d -m 0700 -o ysc -g "$(id -gn ysc)" /home/djw/lite3-ai-detect/.deploy-input` 修正属主，再以 `ysc` 核对。

回到开发机的 Git Bash 或 WSL，在项目根目录打包源码，再把源码包和 `site.env` 作为两个文件上传。命令退出时会清理开发机上的临时压缩包和目录。切换目标时，SCP 地址和下面的安装路径要与第 2 节填写的值一致。

```bash
(
  set -euo pipefail
  archive_dir=$(mktemp -d)
  trap 'rm -f -- "$archive_dir/lite3-ai-detect-src.tar.gz"; rmdir -- "$archive_dir"' EXIT

  tar --anchored --exclude='deploy/site.env' --no-anchored --exclude='__pycache__' \
    -czf "$archive_dir/lite3-ai-detect-src.tar.gz" src webconsole deploy pyproject.toml
  scp "$archive_dir/lite3-ai-detect-src.tar.gz" deploy/site.env \
    ysc@192.168.1.103:/home/djw/lite3-ai-detect/.deploy-input/
)
```

最后在 103 上解包，并用刚上传的配置生成两份运行文件。已有运行文件时保留，生成完成后清理临时上传文件。

```bash
cd /home/djw/lite3-ai-detect && (
  set -e
  input=.deploy-input
  tar -xzf "$input/lite3-ai-detect-src.tar.gz"
  umask 077
  for kind in detect console; do
    env_file="lite3-ai-$kind.env"
    if [ ! -e "$env_file" ]; then
      python3 deploy/render_env.py --site "$input/site.env" \
        --kind "$kind" --app-id lite3 --base-dir "$PWD" --out "$env_file"
    fi
  done
  rm -- "$input/site.env" "$input/lite3-ai-detect-src.tar.gz"
  rmdir -- "$input"
)
```

### 4.3 注册服务并启动

交互式 SSH 登录 103，用 `ysc` 执行（脚本会调 `sudo`，按提示输口令）：

```bash
cd /home/djw/lite3-ai-detect &&
  bash deploy/bootstrap.sh &&
  bash deploy/console-bootstrap.sh
```

| 脚本 | 做什么 |
|---|---|
| `bootstrap.sh` | 建采集目录、装 `lite3-ai-detect.service` 与日志轮转、跑 `doctor` 检查相机/AI 服务/存储（`FAIL` 就按提示修完重跑）。**此处 unit 已装但采集器未启动** |
| `console-bootstrap.sh` | 装 `lite3-ai-console.service`、控制台 helper、sudoers 白名单、`aiDetect` 命令，启动控制台并自检 HTTP |

> 新装服务**默认不开机自启**。希望重启后自动打开控制台：验收通过后再
> `sudo systemctl enable lite3-ai-console.service`。脚本会保留已安装服务原有的自启设置。

## 5. 验收

先在 103 跑四条，首次安装应依次得到 `200`、`active`、`inactive`、两行 `disabled`：

```bash
curl -sS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:5050/
systemctl is-active lite3-ai-console.service
systemctl is-active lite3-ai-detect.service
systemctl is-enabled lite3-ai-console.service lite3-ai-detect.service
```

再从同网段打开 `http://192.168.1.103:5050/`，按需输入令牌，在「视频源与采集」核对 `rtsp01` 地址并看预览。
要验证检测，用网页开关或命令行（**必须显式给安装目录**）：

```bash
M20AI_BASE_DIR=/home/djw/lite3-ai-detect aiDetect collect on
M20AI_BASE_DIR=/home/djw/lite3-ai-detect aiDetect status
sudo journalctl -u lite3-ai-detect.service -n 50 --no-pager
```

确认 `rtsp01` 有新帧、检测结果持续更新。测完 `aiDetect collect off` 关掉采集。

| 现象 | 处置 |
|---|---|
| 页面能开但预览失败 | 重跑 §3 的 ffmpeg 取帧命令 |
| 预览正常但没有检测结果 | 查采集状态、`M20AI_AI_BASE`、采集日志 |
| 控制台起不来 | `sudo journalctl -u lite3-ai-console.service -n 50 --no-pager` |

## 6. 更新与回滚

**更新**（开发机）：`--no-restart` 默认保留远端两份运行配置与采集数据。

```bash
bash deploy/install.sh --no-restart
# 只有要用本地 site.env 覆盖远端两份配置时才加 --with-env
# （加之前确认现场的视频源、令牌、留存设置都已写回本地配置）
```

新版 Python 源码位于 `src/ai_detect`。从旧版本同步过来后，在 103 重跑 [第 4.3 节](#43-注册服务并启动) 的两个初始化脚本，让 systemd 使用新的启动入口。

平时更新代码后，在 103 重启当前运行的服务：

```bash
sudo systemctl try-restart lite3-ai-console.service lite3-ai-detect.service
```

更新前的代码归档位于 `.backup/code-*.tar.gz`，包含服务、控制台和部署脚本的同一份源码。部署时的配置备份保存在目标项目的 `backup/*.env.bak-*`。跨版本回滚时，恢复对应代码后运行该版本的初始化脚本，再启动服务。

**停用**（保留数据）：

```bash
sudo systemctl disable --now lite3-ai-console.service lite3-ai-detect.service
```

**重新安装服务**。在 103 停用上述服务后，移除这套安装的系统文件，再从开发机同步并按第 4.3 节注册服务。工程目录、运行配置和采集数据仍在 `/home/djw/lite3-ai-detect`。

```bash
sudo rm -f -- /etc/systemd/system/lite3-ai-console.service \
  /etc/systemd/system/lite3-ai-detect.service \
  /etc/sudoers.d/lite3-ai-console \
  /usr/local/sbin/lite3-ai-console-helper \
  /etc/logrotate.d/lite3-ai-detect &&
  sudo systemctl daemon-reload
```

## 7. 与其它组件的关系

| 组件 | 关系 |
|---|---|
| 120 的 MediaMTX | 提供 RTSP 源；103 只做抽帧 + 访问 `M20AI_AI_BASE` |
| [`../../lite3/yolo8/MIGRATION.md`](../../lite3/yolo8/MIGRATION.md) | 独立组件；两套一起拉同一路 RTSP 时，确认源端支持多客户端 |
| [`../../lite3/lite3_robot_monitor/MIGRATION.md`](../../lite3/lite3_robot_monitor/MIGRATION.md) | 独立组件，端口 8000/43900，不冲突 |
| [`../../lite3/tools/lite3-service-clean/README.md`](../../lite3/tools/lite3-service-clean/README.md) | 批量清理旧服务 |

> 其它文档：[`README.md`](README.md) 组件介绍｜[`USAGE.md`](USAGE.md) 日常操作
> ｜[`docs/迁移到Lite3.md`](docs/迁移到Lite3.md) 历史实测｜[`docs/迁移到新M20.md`](docs/迁移到新M20.md) M20 对照
