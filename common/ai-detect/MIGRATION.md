# ai-detect 安装到新 Lite3 主机

> 统一格式：与 yolo8、monitor 同序（速览 / 前提 / 指定目录 / 体检 / 安装 / 验收 / 回滚 / 关系）；
> monitor 因目录只是脚本参数，其「指定目录」节并入安装章。另两份：
> [`../../lite3/yolo8/MIGRATION.md`](../../lite3/yolo8/MIGRATION.md)｜
> [`../../lite3/lite3_robot_monitor/MIGRATION.md`](../../lite3/lite3_robot_monitor/MIGRATION.md)。
> 本文件讲"怎么装到指定目录"；逐条实测与权衡见 [`docs/迁移到Lite3.md`](docs/迁移到Lite3.md)。

## 0. 一页速览

| 项 | 值 |
|---|---|
| 组件 | 云端 AI 检测：抽帧采样器（常驻）+ 可视化控制台（含相机预览、留存、文件浏览） |
| 端口 | **5050**（控制台）、无其它监听 |
| 默认目录 | `/home/djw/m20-ai-detect`（历史值；新机建议 `/home/<用户>/<APP_ID>-ai-detect`） |
| 可改 | ✅ `deploy/site.env` 里 `DEPLOY_DIR` / `DEPLOY_HOST` / `APP_ID` 三个键，**原生支持** |
| 运行用户 | 部署时的登录用户（`SUDO_USER` / 当前用户），unit 按它渲染 |
| 自启 | 控制台 unit 自启；**采集默认关闭**，由网页开关或 `aiDetect collect on` 启动 |
| 前置 | Python ≥3.6（**零第三方依赖**）+ `ffmpeg` + 能访问 AI 服务 |
| 验收 | `curl -o /dev/null -w '%{http_code}' http://127.0.0.1:5050/` → 200 |

## 1. 前提

| 项 | 要求 | 怎么确认 |
|---|---|---|
| Python | ≥ 3.6（标准库，无 pip 依赖） | `python3 -V` |
| ffmpeg | 已安装（抽帧用） | `ffmpeg -version \| head -1` |
| 相机源 | 目标机能取到一帧 RTSP | `ffmpeg -rtsp_transport tcp -i <url> -frames:v 1 -f null -` |
| AI 服务 | 能访问 `M20AI_AI_BASE` | `curl -m 8 -o /dev/null -w '%{http_code}' http://jsxy.aihyzh.com:30881/` |
| 端口 | 5050 空闲 | `ss -ltn \| grep :5050` |
| sudo | 装 unit / logrotate 需要（103 的 ysc **非免密**） | `sudo -n true; echo $?` |

## 2. 指定安装目录

**改一处即可**——`deploy/site.env`（在开发机上填，部署脚本把它推到目标机）：

```ini
# ---------- 部署身份（ADR-017：改名只改这一行）----------
APP_ID=lite3                  # 决定 unit 名与 env 文件名：lite3-ai-detect / lite3-ai-console

# ---------- 目标机 ----------
DEPLOY_HOST=ysc@192.168.1.103 # SSH 目标（可写别名）
DEPLOY_DIR=/home/djw/lite3-ai-detect   # ← 安装目录，改这里就是换目录
```

| 键 | 作用 | 影响面 |
|---|---|---|
| `DEPLOY_DIR` | 安装根目录（代码 + `raw/ results/ saved/ spool/ log/`） | 所有路径都从它派生，**只有这一处** |
| `APP_ID` | 部署身份：unit 名、env 文件名、控制台标题、sudoers | 改名会换 service 名，先停旧的再装 |
| `DEPLOY_HOST` | 目标机 SSH | 不影响目标机内部布局 |

**路径要求**：绝对路径、无空格、无 `#`/`&`、不放 `/tmp`；目录属主会 chown 给运行用户。

> ⚠️ 本文件与另外两个组件的差别：ai-detect **代码与数据同目录**（`raw/ results/ saved/` 都长在
> `DEPLOY_DIR` 下），不支持"源码一处、数据另一处"。要分离需改代码，不建议。

## 3. 环境体检（在目标机上执行）

以下命令在**目标机**上跑（`preflight.sh` 标了【主机上执行】；从开发机远程跑也可以，但它检的是目标机）。
只读，不传文件、不重启：

```bash
bash deploy/preflight.sh                 # 常规
bash deploy/preflight.sh --strict        # CI/交付验收：WARN 也算不通过
# 输出：host/user/os/python/ffmpeg/磁盘/内存/服务状态/项目目录/5050 监听数
```

它会给出 `host/user/os/python/ffmpeg/磁盘/内存/服务状态/项目目录/5050 监听数`；
连通性、主机名、公钥问题会分类提示。

## 4. 安装

```bash
# ① 开发机：填好 deploy/site.env（见 §2），然后一键部署
bash deploy/install.sh                  # 传文件 + 装 unit + 起控制台
bash deploy/install.sh --no-restart     # 只装不重启（推荐首次）
bash deploy/install.sh --app-id lite3   # 临时覆盖 APP_ID

# ② 目标机：初始化（只做一次）
ssh ysc@192.168.1.103
cd /home/djw/lite3-ai-detect && bash deploy/bootstrap.sh
bash deploy/console-bootstrap.sh        # 控制台 unit + sudoers helper
```

| 脚本 | 用途 |
|---|---|
| `install.sh` | 主入口：推送 `DEPLOY_DIR`、渲染 env 与 unit、装到 `/etc/systemd/system` |
| `bootstrap.sh` | 目标机侧初始化（采集侧常驻与日志） |
| `console-bootstrap.sh` | 控制台 unit + `m20-ai-console-helper` + sudoers |
| `preflight.sh` | 只读体检（§3） |
| `render_units.py` / `render_env.py` | 逻辑内核：把 `site.env` 渲染成 unit 与 env（调试时单独跑） |

## 5. 验收

```bash
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:5050/       # 200
systemctl is-active lite3-ai-console                                   # active
ss -lntp | grep :5050
# 采集是否在跑（默认关闭，属正常）
bash deploy/aiDetect status 2>/dev/null || echo "用控制台『采集开关』或 aiDetect collect on"
```

页面打开后：相机画面卡能看到流（多选相机、刷新频率可调）、指标卡显示 `raw+results+saved+spool` 占用。

## 6. 更新与回滚

```bash
# 更新代码（保留数据）
bash deploy/install.sh --no-restart && ssh ysc@192.168.1.103 'sudo systemctl restart lite3-ai-console'

# 卸载（保留数据）/ 彻底删
bash deploy/install.sh --delete              # 按 unit 名卸载，问一次确认
```
批量清理（含 yolo8/monitor）见 [`../../lite3/tools/lite3-service-clean/`](../../lite3/tools/lite3-service-clean/README.md)。

## 7. 与其它组件的关系

| 组件 | 关系 |
|---|---|
| `../../lite3/yolo8/` | **无依赖**，但两者可同时消费同一路 RTSP（相机允许多客户端） |
| `../../lite3/lite3_robot_monitor/` | 无依赖；端口不冲突（5050 vs 8000/8090） |
| 120 的 MediaMTX | 相机源；`DEPLOY_DIR/…` 里的 `source` 配置指向 `rtsp://192.168.1.120:8554/test` |
| AI 服务 | 外部 HTTP 服务（`M20AI_AI_BASE`）；不通时采样器会积压 `spool/`，注意磁盘 |

> 相关：[`README.md`](README.md)（能力与 ADR 索引）｜[`USAGE.md`](USAGE.md)（日常使用）
> ｜[`docs/迁移到Lite3.md`](docs/迁移到Lite3.md)（逐条实测与代价）｜[`docs/迁移到新M20.md`](docs/迁移到新M20.md)（M20 版对照）
