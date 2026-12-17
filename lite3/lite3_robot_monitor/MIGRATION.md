# lite3_robot_monitor 安装到新 Lite3 主机

> 三份安装文档结构一致（速览 / 前提 / 体检 / 安装 / 验收 / 回滚 / 关系）。
> yolo8 与 ai-detect 因为要改写 23 处写死路径，额外多一节「指定安装目录」——本组件的目录
> 只是 `install.sh` 的一个参数，直接并进第 3 节。日常用法见 [`USAGE.md`](USAGE.md)。

## 0. 一页速览

| 项 | 值 |
|---|---|
| 组件 | 监控面板：FastAPI 后端 + Vue 前端（`frontend/dist` 预构建）+ 可选 ros-bridge |
| 端口 | **8000/TCP**（HTTP）、43900/UDP（ROS 桥接，按配置启用） |
| 默认目录 | `/home/test/monitor`；**任意目录都可**，作为 `install.sh` 第 1 个参数 |
| 运行用户 | 取 `SUDO_USER`（谁 sudo 就是谁）；目录属主自动 chown 给该用户 |
| 自启 | `lite3-monitor.service` enabled，开机自启 |
| 前置 | Ubuntu 20.04 / Python 3.8 / 与 120 网络连通；笔记本侧需 Node.js 构建前端 |
| 验收 | `curl -o /dev/null -w '%{http_code}' http://127.0.0.1:8000/` → 200 |

## 1. 前提

| 项 | 要求 | 说明 |
|---|---|---|
| 系统 / Python | Ubuntu 20.04 / Python 3.8 | venv 建在安装目录内（约 32 MB） |
| 网络 | 能连 `192.168.1.120`（状态/控制 UDP） | 不通也能装，页面会显示未连接 |
| 笔记本 | Node.js（构建前端） | **Jetson 上 `npm build` 很慢，务必本地构建后传 `dist`** |
| 机器人 | 上电非必需 | 没上电可用模拟器先跑通（USAGE §5） |

## 2. 环境体检

### 2.1 在 103 上（目标机，跑服务的那台）

```bash
python3 -V                                    # 需 3.8.x（install.sh 用它建 venv）
python3 -c "import venv,ensurepip; print('venv OK')"
free -g | head -2; df -h / | tail -1          # 目录内含约 32 MB venv
ss -ltn '( sport = :8000 )'
ss -lun '( sport = :43900 )'

# 相机流：先探 TCP 端口（8554 是 RTSP，别用 http:// 探，会直接超时返回 000）
timeout 3 bash -c 'cat < /dev/null > /dev/tcp/192.168.1.120/8554' && echo "8554 可达" || echo "8554 不可达"
# 想确认"真有流"而不是"端口开着"：
ffprobe -v error -rtsp_transport tcp -i rtsp://192.168.1.120:8554/test \
  -show_entries stream=codec_name,width,height -of default=nw=1 -read_intervals "%+#1"
# 期望 codec_name=h264 / width=1280 / height=720；没装 ffprobe 就跳过这步
```

### 2.2 在笔记本上（构建前端、往 103 传包的那台）

```bash
node -v                                        # 构建 frontend/dist 需要
ssh -o BatchMode=yes ysc@192.168.1.103 "hostname"   # 免密可达
ls deploy/pack.sh                              # 打包脚本在（产出 ./lite3-monitor-deploy.tar.gz）
```

系统 Python 3.8 如果提示缺少 `ensurepip`，新版 `install.sh` 会在首次创建虚拟环境时尝试安装 `python3.8-venv` 和 `python3-pip`。已经创建好可用的虚拟环境时会直接复用。

> 体检范围按"谁执行"划分：**Python / 磁盘 / 端口 / 相机流在 103**，
> **Node 与 SSH 在笔记本**。`install.sh` 只在 103 上跑，笔记本只负责构建与上传。

## 3. 安装

### 3.1 笔记本：构建前端并上传

```bash
cd frontend && npm install && npm run build && cd ..    # 必须先构建，否则页面空白
bash deploy/pack.sh                                     # 产物 ./lite3-monitor-deploy.tar.gz，约 150 KB
scp lite3-monitor-deploy.tar.gz ysc@192.168.1.103:/tmp/
```

> 产物落在**当前目录**（不是 `deploy/`），文件名可用 `bash deploy/pack.sh <路径>` 改。
> Jetson 上 `npm build` 很慢，前端必须在笔记本构建。

### 3.2 目标机：解包并安装（目录就是第 1 个参数）

```bash
sudo install -d -m 0755 -o "$(id -un)" -g "$(id -gn)" /home/djw/monitor &&
tar xzf /tmp/lite3-monitor-deploy.tar.gz -C /home/djw/monitor &&
sudo bash /home/djw/monitor/deploy/install.sh /home/djw/monitor
```

部署包没有顶层目录。直接解压到安装目录时，`install.sh` 会跳过文件复制，保留已解压的 `frontend/dist` 和现有配置，再安装依赖和注册服务。也可以从独立的解包目录运行脚本，将文件复制到指定的安装目录。

用当前登录用户解包，避免 `sudo tar` 恢复打包机的 UID/GID。若旧目录已经用 `sudo tar` 解包且出现权限错误，可执行 `sudo chown -R "$(id -un):$(id -gn)" /home/djw/monitor`，然后继续安装。要从空目录安装，可先用 `sudo mv` 移开旧目录。

如果旧包已解压且报 `are the same file`，从仓库换上修正后的 `deploy/install.sh` 后重跑第 3.2 节的最后一条命令即可。已有文件和配置可以保留。

| 参数 | 作用 |
|---|---|
| `$1` 目标目录 | 安装根目录，**绝对路径、无空格**；不存在会自动创建。原地安装时填写解包目录。 |
| `$2` 或 `LITE3_TAG` | 实例后缀，决定 unit 名与端口：`1`→`lite3-monitor`/8000/43900，`2`→`lite3-monitor2`/8002/43902 |

同机跑第二套（两套互不覆盖）：

```bash
cd /home/djw/monitor2 && sudo bash deploy/install.sh /home/djw/monitor2 2
```

`install.sh` 内部依次：校验旧 unit 的 `WorkingDirectory` 是否属于本次目录（不属于**直接中止**，防串装）→
建 venv → `pip` 装依赖（可用镜像）→ 渲染 unit 的 `__USER__` / `__DIR__` / `__VENV_PY__` →
`chown -R $RUN_USER` → `daemon-reload` → `enable --now`。

> 也支持 `git`/`rsync` 整目录过去（同样要 `frontend/dist` 已构建），然后执行上面那条 `install.sh`。

### 3.3 PS：控制方向开关（跟车有关，装完先确认）

`INVERT_VEL_X/Y/YAW` 决定"发正值往哪边走"，按固件方向可能相反。改这一处即可：

`<安装目录>/config/monitor.json`（`install.sh` 首次安装放入，已存在则不覆盖）：

```json
{ "LITE3_CTRL_INVERT_VEL_X": false, "LITE3_CTRL_INVERT_VEL_Y": true, "LITE3_CTRL_INVERT_VEL_YAW": false }
```

`y=true` 是 103 的实测结论（左右与文档相反）。改完 `sudo systemctl restart lite3-monitor` 生效。

**换新车先做方向自检**：点页面"右"，车往右就保持，往左就把 `Y` 改成 `false`。

优先级（需要临时覆盖时用）：`backend/config.py` 默认值 < `config/monitor.json` < 环境变量。

## 4. 验收

```bash
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8000/     # 200
systemctl status lite3-monitor --no-pager | head -5
systemctl show lite3-monitor -p WorkingDirectory -p User            # 指向新目录
ss -ltn '( sport = :8000 )'
ss -lun '( sport = :43900 )'
journalctl -u lite3-monitor -n 30 --no-pager                        # 无 Traceback
```

页面打开后确认三件事：**状态在刷新**（UDP 43893 通）、**控制按钮能下发**、
**方向对**（点"右"，车真往右；反了就按 §3.4 翻 `Y`）。

## 5. 更新与回滚

```bash
# 常规更新代码时保留已有 .venv
sudo rsync -a --exclude .venv --exclude node_modules <新包>/ /home/djw/monitor/
sudo systemctl restart lite3-monitor

# 卸载/回滚
sudo systemctl disable --now lite3-monitor
sudo rm -f /etc/systemd/system/lite3-monitor.service
sudo rm -rf /etc/systemd/system/lite3-monitor.service.d
sudo systemctl daemon-reload
# 目录按需删除：sudo rm -rf /home/djw/monitor
```

> 一键批量清理（含 ai-detect、yolo8）见 [`../tools/lite3-service-clean/`](../tools/lite3-service-clean/README.md)。

## 6. 与其它组件的关系

| 组件 | 关系 |
|---|---|
| `../yolo8/` | **无依赖**。同机运行时注意资源：yolo8 占单核 ~80% + 2.6 GB 内存，monitor 平时很轻 |
| `../../common/ai-detect/` | 无依赖，端口 5050 |
| 120 运动控制主机 | 状态与控制都走 UDP `43893`；`192.168.1.120` 不通就只有页面没有数据 |
| ros-bridge（43900） | 可选，供 Foxglove/网页看 ROS 话题；不装不影响基础面板 |

> 相关：[`USAGE.md`](USAGE.md)（10 分钟版，含模拟器）｜[`README.md`](README.md)（接口与架构）
> ｜[`note/`](note/)（历次改造记录）
