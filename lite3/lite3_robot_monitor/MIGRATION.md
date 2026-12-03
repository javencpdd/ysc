# lite3_robot_monitor 安装到新 Lite3 主机

> 统一格式：与 [`../yolo8/MIGRATION.md`](../yolo8/MIGRATION.md)、
> [`../../common/ai-detect/MIGRATION.md`](../../common/ai-detect/MIGRATION.md) 同结构（0~7 节）。
> 本文件讲"怎么装到指定目录"；逐屏操作与截图式步骤见 [`USAGE.md`](USAGE.md)。

## 0. 一页速览

| 项 | 值 |
|---|---|
| 组件 | 监控面板：FastAPI 后端 + Vue 前端（`frontend/dist` 预构建）+ 可选 ros-bridge |
| 端口 | **8000**（HTTP）、43900（ROS 桥接 ws） |
| 默认目录 | `/home/test/monitor` |
| 可改 | ✅ 目录与 TAG 都是 `install.sh` 的参数（原生支持，不用改文件） |
| 运行用户 | 取 `SUDO_USER`（谁 sudo 就是谁）；目录属主会自动 chown 给该用户 |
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

## 2. 指定安装目录

**原生支持，不需要改任何文件**：

```bash
# 单实例（默认 /home/test/monitor）
sudo bash deploy/install.sh

# 指定目录（本文件的核心）
sudo bash deploy/install.sh /home/djw/monitor

# 指定目录 + 第二套实例（服务名/端口自动加后缀：lite3-monitor2 / 8002 / 43902）
sudo bash deploy/install.sh /home/djw/monitor2 2
# 等价写法：LITE3_TAG=2 sudo -E bash deploy/install.sh /home/djw/monitor2
```

| 参数 | 作用 |
|---|---|
| `$1` 目标目录 | 安装根目录，**绝对路径、无空格**；不存在会创建 |
| `$2` 或 `LITE3_TAG` | 实例后缀，决定 unit 名与端口（`1`→lite3-monitor/8000/43900，`2`→lite3-monitor2/8002/43902） |

`install.sh` 内部会：校验旧 unit 的 `WorkingDirectory` 是否属于本次目录（不属于直接中止，防串装）→
建 venv → `pip` 装依赖（可用镜像）→ 渲染 unit 的 `__USER__` / `__DIR__` / `__VENV_PY__` →
`chown -R $RUN_USER` → `daemon-reload` → `enable --now`。

⚠️ **`--tag` 与 `$2` 二选一**；两者都写会以环境变量优先。

### 2.1 控制方向开关：改配置文件，不要写 unit

这三个开关（`INVERT_VEL_X/Y/YAW`）决定"发正值是往哪边走"，**跟具体车的固件方向有关**。
取值优先级（`backend/config.py` 已实现）：

```
backend/config.py 默认值  <  <安装目录>/config/monitor.json  <  环境变量（unit / shell）
```

| 位置 | 值 | 说明 |
|---|---|---|
| `backend/config.py` | `x=false, y=true, yaw=false` | 代码默认；`y=true` 来自 103 实测（左右与文档相反） |
| `<安装目录>/config/monitor.json` | 见文件 | **推荐改这里**，随组件分发、重装不丢 |
| unit 的 `Environment=` | 已移除 | 旧模板写死过 `y=false`，与代码默认值打架，2026-12-04 删除 |

配置文件长这样（`install.sh` 首次安装时放入，已存在则**不覆盖**，保护现场调参）：

```json
{
  "LITE3_CTRL_INVERT_VEL_X": false,
  "LITE3_CTRL_INVERT_VEL_Y": true,
  "LITE3_CTRL_INVERT_VEL_YAW": false
}
```

改完 `sudo systemctl restart lite3-monitor` 生效。**换新车先做方向自检**：手动发一个 `+y`
（或页面上点"右"），车往右 → 保持；往左 → 把 `Y` 改成 `false`。

若确实不能改安装目录里的文件（例如整目录只读），才用 drop-in 兜底：

```bash
sudo mkdir -p /etc/systemd/system/lite3-monitor.service.d
printf '[Service]\nEnvironment=LITE3_CTRL_INVERT_VEL_Y=true\n' \
  | sudo tee /etc/systemd/system/lite3-monitor.service.d/override.conf
sudo systemctl daemon-reload && sudo systemctl restart lite3-monitor
```

> 老机器的 drop-in（`LITE3_CTRL_INVERT_VEL_Y=true`）现在与配置文件等价，**可以删掉**——
> 留着不会出错，但两处都写会让"到底哪个生效"变难查。查当前实际生效的配置文件：
> `python3 -c "import config;print(config.config_file_path())"`（在 `backend/` 下执行）。

## 3. 环境体检

```bash
python3 -V                                   # 3.8.x
python3 -c "import venv,ensurepip; print('venv OK')"
free -g | head -2; df -h / | tail -1         # 目录内含 32 MB venv
curl -s -o /dev/null -w '%{http_code}\n' --max-time 3 http://192.168.1.120:8554/test  # 期望 200/404（通即可）
```

## 4. 安装

```bash
# ① 笔记本侧：构建前端并打包（剔除 node_modules）
cd lite3_robot_monitor && bash deploy/pack.sh       # 产物 deploy/*.tar.gz，几十 KB
scp deploy/lite3_robot_monitor-*.tar.gz ysc@192.168.1.103:/tmp/

# ② 目标机：解包到安装目录并安装
sudo mkdir -p /home/djw/monitor
sudo tar xzf /tmp/lite3_robot_monitor-*.tar.gz -C /home/djw/monitor
cd /home/djw/monitor && sudo bash deploy/install.sh /home/djw/monitor
```

> 直接 `git`/`rsync` 整目录过去也行，但 **`frontend/dist` 必须已构建**，否则页面空白。

## 5. 验收

```bash
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8000/     # 200
systemctl status lite3-monitor --no-pager | head -5
systemctl show lite3-monitor -p WorkingDirectory -p User            # 指向新目录
ss -lntp | grep -E ':8000|:43900'
journalctl -u lite3-monitor -n 30 --no-pager                        # 无 Traceback
```

页面打开后重点看：机器人状态是否刷新（说明 UDP 43893 通）、控制按钮是否可用（`LITE3_CTRL_INVERT_VEL_Y` 生效）。

## 6. 更新与回滚

```bash
# 更新代码（不要重跑 install.sh，会重建 venv）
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

## 7. 与其它组件的关系

| 组件 | 关系 |
|---|---|
| `../yolo8/` | **无依赖**。同机运行时注意资源：yolo8 占单核 ~80% + 2.6 GB 内存，monitor 平时很轻 |
| `../../common/ai-detect/` | 无依赖，端口 5050 |
| 120 运动控制主机 | 状态与控制都走 UDP `43893`；`192.168.1.120` 不通就只有页面没有数据 |
| ros-bridge（43900） | 可选，供 Foxglove/网页看 ROS 话题；不装不影响基础面板 |

> 相关：[`USAGE.md`](USAGE.md)（10 分钟版，含模拟器）｜[`README.md`](README.md)（接口与架构）
> ｜[`note/`](note/)（历次改造记录）
