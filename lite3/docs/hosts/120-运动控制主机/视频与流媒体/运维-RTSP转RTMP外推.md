# 120 主机：RTSP 转 RTMP 推流记录

最近更新于 2026-12-30

## 当前部署与日常操作

120 的本地相机与 RTSP 由 `rtsp_stream.service` 维护，局域网监控从 `rtsp://192.168.1.120:8554/test` 获取视频。外部 RTMP 转发由 `rtmp-forward.service` 独立管理。

| 网络状态 | 外推策略 |
| --- | --- |
| `field` 单热点或模式未知 | 外推暂停，守护任务也不探测目标端口。运行中的外推会在下一次巡检时停止。 |
| `online`，RTMP 目标 TCP 不通 | 外推等待。守护任务约每 30 秒探测一次，每次默认最多 5 秒。 |
| `online`，RTMP 目标 TCP 可达 | 已启用的外推服务自动启动，并继续检查现有连接。 |

每次启动都会再次核对网络模式和目标 TCP。常规连接异常由守护任务恢复。转发进程达到连续探测失败上限后退出，等待守护任务确认连接恢复。收到流才算推流验收成功，TCP 建连只是第一步。

### 配置、启停与排查

- 脚本安装在 `/usr/local/libexec/lite3-rtmp-forward/`。配置统一放在 120 的 `/etc/lite3/rtmp-forward.env`，权限为 root 可读写。沿用该机已有的 RTSP 与 RTMP 目标。部署其他设备时按[工具说明](../../../../tools/lite3-rtmp-forward/README.md)安装并填写现场地址。
- 平时用 `field` 时，看到 `rtmp-forward.service` 为 `inactive` 属正常。只要 `rtmp-conn-guard.timer` 保持启用，就能在切回 `online` 且目标可达后自动恢复。
- 需要手动停用时用 `sudo systemctl disable --now rtmp-forward.service`。只执行 `stop` 时，启用状态会使守护任务在满足条件后重新启动外推。恢复自动外推用 `sudo systemctl enable --now rtmp-forward.service`，进入联网模式后核对接收端。
- 修改推流地址时使用 `sudoedit /etc/lite3/rtmp-forward.env`，再重启外推单元。守护任务在下一次执行时读取同一份配置。

```bash
cat /var/lib/lite3-wifi/mode
systemctl show rtmp-forward.service -p ActiveState -p SubState -p NRestarts
systemctl list-timers --all rtmp-conn-guard.timer
journalctl -u rtmp-forward.service -u rtmp-conn-guard.service -n 40 --no-pager
```

### 2026-12-30 故障记录

此次 120 在 `field` 模式下没有到外推目标的路由，旧脚本连续探测失败 3 次后退出，系统单元每隔 30 秒重启。现场近 15 分钟记录了 22 次重启。与此同时，从 103 请求本地 RTSP 描述得到 `200 OK` 和 H.264 视频轨。现有记录没有确定重试循环与当天热点、遥测同时消失的因果关系。

更新后在 120 的单热点模式下验收，守护任务持续运行，外推重启计数停止增长。103 到 120 的 RTSP 描述仍返回 `200 OK` 和 H.264。联网恢复逻辑通过 120 上的回环和模拟进程测试，实际 RTMP 接收端待联网时验证。

### 回退

原有站点单元和启用状态应在升级前保存。120 本次部署的副本位于 `/var/backups/lite3-rtmp-forward/`，安装输出会记录实际目录。在维护时段停止外推与守护定时器，恢复归档的三个 systemd 单元和原启用状态，执行 `systemctl daemon-reload` 后按原运行状态启动外推服务和守护定时器。原 `/home/ysc/rtsp_stream/rtmp_forward.sh` 仍可供旧单元使用。恢复旧策略后，离线重试现象也会恢复。回退期间无需操作本地 RTSP 服务。

## 历史部署记录

<details>
<summary>展开 2026-10-17 及更早的迁移与排查记录</summary>

以下记录保留当时的脚本位置、行为和命令。现场操作使用上面的当前说明。

> 记录时间：2026-09-09（Asia/Shanghai）；**最后更新：2026-10-17**
> 目标主机：`ysc-f20-120`，实际 hostname 为 `ysc`
> 本文记录已实施的转发配置与当时的实测结果。进程、端口和网络状态会变化，维护前应重新核验。

---

## ⚠️ 2026-10-17 架构变更：外推已由「用户级」迁移为「系统级」

**本文第 6、7、8 节中关于 `systemctl --user`、`Linger`、`exit-3 豁免` 的描述已过时，请勿照抄。**
当前生效形态（与 M20 主机的 `m20video.service` 技术逻辑统一）：

| 项目 | 旧（2026-09-21 及之前） | **当前（2026-10-17 起）** |
| --- | --- | --- |
| 单元路径 | `/home/ysc/.config/systemd/user/rtmp-forward.service` | **`/etc/systemd/system/rtmp-forward.service`** |
| 管理命令 | `systemctl --user ...`（需 `XDG_RUNTIME_DIR`） | **`systemctl ...`**（可能需 `sudo`） |
| 开机自启 | 依赖 `loginctl enable-linger ysc` | **系统级 `enabled`，不依赖 linger、不依赖登录会话** |
| 异常退出 | `RestartPreventExitStatus=3`（exit 3 后**永久停推**） | **`Restart=always` + `RestartSec=30`**（30s 退避自愈） |
| 看门狗 | 用户级 `rtmp-conn-guard-user.timer` | **系统级 `rtmp-conn-guard.timer`**（显式传参 `rtmp-forward.service`） |

推流脚本 `/home/ysc/rtsp_stream/rtmp_forward.sh` 与推流地址**均未改变**。
完整迁移记录见本文**第 10 节**。

---

## 1. 目标与结果

将 120 本机已有的 RTSP 视频流转换为 RTMP/FLV 并推送到：

```text
输入：rtsp://127.0.0.1:8554/test
输出：rtmp://172.31.68.227:1936/live/lite3
```

**流名称（stream key）登记**

| 项目 | 值 |
| --- | --- |
| 流名称 / stream key | `lite3` |
| 完整推流地址 | `rtmp://172.31.68.227:1936/live/lite3` |
| RTMP 服务器 | `172.31.68.227:1936`（应用名 `live`） |
| 对应机型 | Lite3 机器狗（stream key 以机型命名） |
| 曾用值 | `robotdog`，2026-09-09 19:13 改为 `lite3`；2026-09-21 连单元 `Description` 也同步改为 Lite3，至此 `robotdog` 已不出现在任何生效配置中 |

> ⚠️ **不要只看文档判断当前推的是哪个流名**，以实际进程命令行或脚本内容为准：
> `ps -eo pid,cmd | grep '[g]st-launch-1.0.*rtmpsink'`

已部署独立的**系统级**转发服务（2026-10-17 前为用户级，见文首变更说明），数据链路如下：

```text
/dev/video0
  -> rtsp_stream.service（GStreamer + MediaMTX）
  -> rtsp://127.0.0.1:8554/test
  -> rtmp-forward.service（H.264 depay / parse / FLV mux）
  -> rtmp://172.31.68.227:1936/live/lite3
```

转发不重新打开 `/dev/video0`，也不重新编码视频；它仅从已存在的本机 RTSP 流读取 H.264、去 RTP 封装、解析后封装为 FLV 再推送。这样不会与原始采集进程争用摄像头设备。

## 2. 手工运行 `./mediamtx` 报端口占用的原因

`rtsp_stream.service` 已启用并运行，内部已有一份 MediaMTX 实例监听：

- RTSP TCP `:8554`；
- RTP/RTCP UDP `:8000`、`:8001`；
- HLS TCP `:8888`；
- WebRTC TCP `:8889`；
- RTMP TCP `:1935`；
- SRT UDP `:8890`。

因此在 `/home/ysc/rtsp_stream` 再执行 `./mediamtx` 会创建第二个实例。第二个实例无法绑定已被现有实例占用的 UDP `:8000`，遂输出 `bind: address already in use` 并正常退出。该错误不代表原始推流失败。

不要在服务运行时手工启动第二份 MediaMTX。需要重启原视频服务时使用：

```bash
sudo systemctl restart rtsp_stream.service
sudo systemctl status rtsp_stream.service
```

## 3. 实施内容

远端新增以下文件：

| 路径 | 作用 |
| --- | --- |
| `/home/ysc/rtsp_stream/rtmp_forward.sh` | 转发脚本；RTMP 连接或源流异常退出后等待 5 秒重试。 |
| `/etc/systemd/system/rtmp-forward.service` | **系统级** systemd 单元（`User=ysc`），管理脚本启停及异常重启；含网络不可达保护（见第 8 节）。2026-10-17 前位于 `~/.config/systemd/user/`（用户级），现已迁移为系统级。 |
| `/home/ysc/rtsp_stream/logs/rtmp_forward.log` | 运行与诊断日志（脚本自动创建目录；路径可用 `RTMP_FORWARD_LOG` 改） |
| `rtmp_forward.sh.bak-20260921`、`rtmp-forward.service.bak-20260921` | 2026-09-21 加自动关闭保护前的备份 |

核心 GStreamer 管线如下：

```bash
gst-launch-1.0 -e \
  rtspsrc location=rtsp://127.0.0.1:8554/test protocols=tcp latency=200 ! \
  rtph264depay ! h264parse config-interval=-1 ! \
  flvmux streamable=true ! \
  rtmpsink location='rtmp://172.31.68.227:1936/live/lite3 live=1'
```

已实测本机具备 `rtspsrc`、`rtph264depay`、`h264parse`、`flvmux`、`rtmpsink` 插件。目标地址的路由经 `wlan0`、网关 `192.168.0.1`；部署前 TCP `172.31.68.227:1936` 握手成功。

## 4. 验证记录

### 2026-09-21 00:47（开启常驻后复核，当前有效状态）

- `Linger=yes`，常驻标志文件 `/var/lib/systemd/linger/ysc` 已由 root 创建；
- `rtmp-forward.service`：`enabled` + `active`，`MainPID=2061`，`NRestarts=0`，`ActiveEnterTimestamp=2026-09-21 00:47:33 CST`；
- 转发进程 `gst-launch-1.0`（PID 2064），命令行确认目标为 `rtmp://172.31.68.227:1936/live/lite3`；
- RTMP 已建立连接：`ESTAB 192.168.0.197:47802 → 172.31.68.227:1936`（属主 `gst-launch-1.0`）；
- 源流正常：`rtsp_stream.service` active，HLS `http://127.0.0.1:8888/test/index.m3u8` 返回 `200`。

### 2026-09-09 初次部署

- `rtmp-forward.service` 为 `enabled`、`active (running)`，且 `NRestarts=0`；
- 转发 GStreamer 进程持续运行；
- 本机存在从 `192.168.0.197` 到 `172.31.68.227:1936` 的 TCP `ESTAB` 会话，所属进程为 `gst-launch-1.0`；
- 本机 HLS 探测 `http://127.0.0.1:8888/test/index.m3u8` 返回 HTTP `200`；
- 原有 `rtsp_stream.service` 保持 `active`。

这些结果证明本机源流、转发进程和 RTMP TCP 连接均正常。是否已被 RTMP 平台成功拉取、转码或对外播放，仍应在 `172.31.68.227` 的 RTMP 服务端查看 stream key `live/lite3` 的入流状态与播放日志确认。

## 5. 更换 RTMP 推送地址

**应修改转发脚本的 `target_url` 后重启服务；不要直接运行管线尾部。**

当前运行中的 `rtmp-forward.service` 会持续执行 `/home/ysc/rtsp_stream/rtmp_forward.sh`，其默认目标由以下变量决定：

```bash
target_url="${RTMP_TARGET_URL:-rtmp://172.31.68.227:1936/live/lite3}"
```

脚本会自动把 `live=1` 附加到 `rtmpsink` 的 `location` 属性。因此更换地址时，`target_url` 只写 RTMP 基础 URL，**不要**把 `live=1` 写进变量值。例如，更换为新服务器和新 stream key 时：

```bash
# 编辑脚本，只修改这一行的默认地址
nano /home/ysc/rtsp_stream/rtmp_forward.sh

target_url="${RTMP_TARGET_URL:-rtmp://新服务器地址:端口/应用名/新流名}"

# 仅检查 shell 语法，不运行推流
bash -n /home/ysc/rtsp_stream/rtmp_forward.sh

# restart 会先停止旧 RTMP 会话，再按新地址启动；无需手工先 stop
sudo systemctl restart rtmp-forward.service
```

只改脚本时无需执行 `sudo systemctl daemon-reload`；该命令仅在修改 `rtmp-forward.service` 单元文件后才需要。

不应直接运行下列片段：

```bash
rtph264depay ! h264parse config-interval=-1 ! \
flvmux streamable=true ! \
rtmpsink location='rtmp://服务器/应用/流名 live=1'
```

原因如下：

1. 它缺少 `rtspsrc` 输入，单独执行不是完整的 GStreamer 管线；
2. 即使补全输入后手工运行，也会绕过 `rtmp-forward.service` 的重连和状态管理；
3. 旧服务仍在运行时会产生两个并行 RTMP 推送，旧目标不会自动停止。

更换后立即核验新目标：

```bash
systemctl show rtmp-forward.service -p ActiveState -p MainPID -p NRestarts
ss -tnp | grep '新服务器地址:端口'
curl -I http://127.0.0.1:8888/test/index.m3u8
```

`ActiveState=active`、`NRestarts=0`、新目标的 TCP `ESTAB` 会话以及本机 HLS 返回 200，分别证明服务、转发进程、网络连接和源流仍正常。最后仍须在新 RTMP 服务端确认 stream key 已入流。

## 6. 日常管理与排障

该单元是**系统级** systemd 服务（2026-10-17 起），使用下列命令管理：

```bash
sudo systemctl status rtmp-forward.service
sudo systemctl restart rtmp-forward.service
sudo systemctl stop rtmp-forward.service
sudo systemctl start rtmp-forward.service
sudo systemctl disable --now rtmp-forward.service
```

常用核验命令：

```bash
# 确认本机 RTSP/HLS 源仍可用（注意：必须带 index.m3u8，只探 /test/ 会返回 404）
curl -I http://127.0.0.1:8888/test/index.m3u8

# 确认到目标 RTMP 服务器的已建立连接
ss -tnp | grep '172.31.68.227:1936'

# 确认服务及转发进程
systemctl show rtmp-forward.service -p ActiveState -p MainPID -p NRestarts
ps -ef | grep '[r]tmp_forward\|[g]st-launch.*lite3'
```

若 `rtmp-forward.service` 持续重启，按以下顺序检查：

1. `rtsp_stream.service` 是否 active，以及 HLS `/test/index.m3u8` 是否返回 200；
2. `ip route get 172.31.68.227` 是否仍经预期上行；
3. `ss -tnp | grep 172.31.68.227:1936` 是否存在已建立连接；
4. 目标服务是否允许该 RTMP URL、端口和 stream key（`lite3`）；
5. GStreamer 插件是否仍可用：`gst-inspect-1.0 rtmpsink`。

> 排查提示：`pgrep -f gst-launch-1.0` 会同时命中**摄像头采集**（`/dev/video0` → RTSP）与**RTMP 转发**两条管线，
> 判断转发是否存活时务必先看完整命令行，不要只取第一个 PID。

本机当前普通用户读取 `journalctl --user` 会受 journal 权限策略限制；优先使用 `systemctl status`、进程和 TCP 会话检查（迁移为系统级后，日志已进系统 journal，可用 `journalctl -u rtmp-forward.service`）。若需要长期可读日志，应在后续维护中为该单元增加受限权限的文件日志或调整 journal 访问组，而不是以 root 身份手工运行转发脚本。

## 7. 开机自启与常驻模式（linger）

> ⚠️ **本节（linger）自 2026-10-17 起不再适用于本转推服务。**
> 外推已迁移为**系统级**单元，开机自启由 `systemctl enable` 保证，**不依赖 linger、也不依赖登录会话**。
> 以下内容保留仅供历史对照（若将来还有其它用户级服务需要常驻，方法仍然适用）。

转发服务**曾**是用户级 systemd 单元。用户级单元默认只在用户**有登录会话**时才存在——
SSH 一断开，`user@<UID>.service` 被拆除，推流随之停止。
当时要让它在后台持续运行且开机自启，必须为该用户开启 **linger（常驻）**。

> 2026-09-21 之前 `Linger=no`，表现为：每次新 SSH 会话里服务的 `ActiveEnterTimestamp`
> 都是「刚启动」，推流无法持续。开启后该现象消失。

### 7.1 开关位置

| 项目 | 位置 |
| --- | --- |
| 落盘标志文件 | `/var/lib/systemd/linger/ysc`（root 创建，文件存在即表示已开启；**重启后仍然有效**） |
| 查询当前值 | `loginctl show-user ysc \| grep -i Linger` |
| 单元文件 | `/home/ysc/.config/systemd/user/rtmp-forward.service` |
| 开机自启链接 | 由 `systemctl --user enable` 写入，位于 `~/.config/systemd/user/default.target.wants/` |

### 7.2 启用方式

需 root 或具备 sudo 权限的账户执行：

```bash
# 1) 开启常驻：立即拉起 user@<UID>.service，且开机后无需登录即启动
sudo loginctl enable-linger ysc

# 2) 确认转发服务已设为开机自启
systemctl --user enable rtmp-forward.service

# 3) 立即启动（若尚未运行）
systemctl --user start rtmp-forward.service
```

### 7.3 生效范围

- **作用于**：`ysc` 的全部**用户级** systemd 单元，即 `~/.config/systemd/user/` 下、由 `systemctl --user` 管理的服务（本例为 `rtmp-forward.service`）。
- **不作用于**：系统级服务。源流采集 `rtsp_stream.service` 由 root 的 systemd 管理，本来就随系统启动，与 linger 无关。
- **持续性**：linger 标志写在 `/var/lib/systemd/linger/`，**重启后保持有效**；配合已 `enable` 的单元，即可实现开机自动推流。

### 7.4 验证常驻是否真的生效

开一个**新的** SSH 会话后查看：

```bash
systemctl --user show rtmp-forward.service -p ActiveState -p MainPID -p ActiveEnterTimestamp
```

判定标准：

- `ActiveEnterTimestamp` **不随新会话变化**（仍是之前那个时间）→ 常驻已生效；
- 若每次新会话都显示一个「刚刚」的时间戳 → 说明 linger 未开启，服务只是被本次登录带起来的。

### 7.5 关闭与回退方法

| 目的 | 命令 |
| --- | --- |
| 仅临时停推流（保留开机自启与常驻） | `systemctl --user stop rtmp-forward.service` |
| 取消开机自启并立即停止 | `systemctl --user disable --now rtmp-forward.service` |
| 关闭常驻（重启后不再自动拉起用户级服务） | `sudo loginctl disable-linger ysc`（即删除 `/var/lib/systemd/linger/ysc`） |
| 完全移除该转发服务 | 删除 `~/.config/systemd/user/rtmp-forward.service` 后执行 `systemctl --user daemon-reload`（脚本 `/home/ysc/rtsp_stream/rtmp_forward.sh` 需另行删除） |
| 改回流名 `robotdog` | 编辑脚本 `target_url` 为 `rtmp://172.31.68.227:1936/live/robotdog`，再 `systemctl --user restart rtmp-forward.service` |

> 回退提醒：关闭 linger 后，若此时没有 `ysc` 的登录会话，用户级服务会停止；
> 下次登录后才会再次启动。

## 8. 网络不可达时自动关闭推流（保护机制）

网络环境变更导致 `172.31.68.227:1936` 连不上时，不应让它无限重连刷日志。
2026-09-21 起，脚本内置了「连续失败即自停」逻辑。

### 8.1 判定方式

**每轮推流之前**，先用 `python3` 做一次到目标 `host:port` 的 TCP 连通性探测
（不依赖 GStreamer 的报错，因此目标彻底不可达时能立刻判定）。

- 探测成功 → 计数清零，正常启动 `gst-launch-1.0` 推流；
- 探测失败 → 连续失败计数 +1，记录一条日志，等待 `RETRY_SECONDS` 后重试；
- **连续失败达到 `MAX_CONNECT_FAILURES`（默认 3）→ 写出完整诊断日志，以退出码 `3` 退出。**

### 8.2 为什么退出码 3 就等于“关闭服务”

> ⚠️ **2026-10-17 起该 exit-3 豁免已删除。** 原配置会让"上游抖动 → 脚本 exit 3"之后
> systemd **不再重启 = 永久停推**，只能靠整机重启恢复（这正是本服务历史停机的主要原因）。
>
> 原配置（已废弃）：
> ```ini
> RestartPreventExitStatus=3   # 退出码 3 时不再重启 —— 这就是“自动关闭”
> SuccessExitStatus=3          # 视为正常停止，单元最终为 inactive（而非 failed）
> ```
>
> 现行配置：**`Restart=always` + `RestartSec=30`** —— 上游瞬断时 30s 退避自动重连自愈；
> 上游长时间不可达时也只每 30s 试一次，不会空转刷日志。

所以脚本退出后 `systemd` 会在 30s 后重新拉起、推流自愈，一般**不再需要人工 `start`**。

### 8.3 日志

- 位置：`/home/ysc/rtsp_stream/logs/rtmp_forward.log`（默认，可用 `RTMP_FORWARD_LOG` 修改）
- 每条均带 ISO8601 时间戳，同时写入日志文件与 systemd journal（`systemctl status` / `journalctl -u rtmp-forward.service` 可见）
- 触发自停时会额外写出一段诊断块，内容包括：时间、主机、用户、目标地址、源流地址、
  连续失败次数与阈值、最近一次转发进程退出码、`ip route get <目标>`、网卡地址、
  到目标的 TCP 会话、源流 HLS 自检结果。

### 8.4 可调参数

| 变量 | 默认值 | 含义 |
| --- | --- | --- |
| `MAX_CONNECT_FAILURES` | `3` | 连续探测失败多少次后自动关闭 |
| `RETRY_SECONDS` | `5` | 每次失败后的等待秒数 |
| `PROBE_TIMEOUT` | `5` | 单次 TCP 探测的超时秒数（内含 socket 3s 超时） |
| `RTMP_FORWARD_LOG` | `/home/ysc/rtsp_stream/logs/rtmp_forward.log` | 日志文件路径 |

修改方式（推荐用 drop-in，避免被后续改动覆盖）：

```bash
sudo systemctl edit rtmp-forward.service
# 写入：
# [Service]
# Environment=MAX_CONNECT_FAILURES=5
sudo systemctl restart rtmp-forward.service
```

### 8.5 自停后如何恢复

1. 先看日志确认原因：`tail -50 /home/ysc/rtsp_stream/logs/rtmp_forward.log`
2. 确认网络恢复：`ip route get 172.31.68.227`、`ss -tnp | grep 172.31.68.227:1936`
3. 重新启动：`sudo systemctl start rtmp-forward.service`
   （现行配置为 `Restart=always`，多数情况 systemd 会在 30s 内自动拉起；此步仅用于立即恢复）

### 8.6 验证记录（2026-09-21 00:52）

用不可达地址 `192.0.2.1:1936`（RFC 5737 保留网段）做自测，阈值设为 2：

- 脚本连续 2 次探测失败后输出诊断块并退出，**退出码 = 3**；
- 日志完整记录了路由（`via 192.168.0.1 dev wlan0 src 192.168.0.197`）、网卡、
  “无已建立连接”、源流 `HLS=200`；
- 用临时单元验证 systemd 行为：结果为 `ActiveState=inactive`、`NRestarts=0`、
  `Result=success` —— **确认没有被重启**，即自动关闭生效；
- 自测用的临时单元与日志已清理，生产服务未受影响（`MainPID=2489` 持续推 `lite3`）。

## 9. 安全注意事项

不要将带鉴权信息的 RTMP URL、访问令牌或密码直接提交到仓库或共享脚本。若目标地址日后带有密钥，应将其放入权限为 `0600` 的用户级环境文件，并通过 systemd `EnvironmentFile=` 引用；修改后重新启动 `rtmp-forward.service`。

开启 linger 意味着该用户的用户级服务会在无人登录时持续运行，应确保这些服务的日志与网络行为是可接受的，避免遗留无人看管的常驻进程。

---

## 10. 2026-10-17：迁移为系统级 systemd（与 M20 技术逻辑统一）

### 10.1 背景与目的

120 的外推原先由**用户级**单元托管，开机自启依赖 `loginctl enable-linger ysc`。
为与 M20 主机（AOS 196）的 `m20video.service` 统一技术逻辑，将其迁移为**系统级**单元：
自启不再依赖 linger，运维命令统一为 `systemctl`（无 `--user`、无需 `XDG_RUNTIME_DIR`）。

### 10.2 迁移顺序（★关键）

两套并存会**重复推流、撞流名 `live/lite3`**。因此顺序铁律是**先停用户级 → 再起系统级**：

```bash
# 1) 停用用户级（先停推，防双推）
export XDG_RUNTIME_DIR=/run/user/$(id -u)
systemctl --user stop    rtmp-forward.service
systemctl --user disable rtmp-forward.service
systemctl --user stop    rtmp-conn-guard-user.timer
systemctl --user disable rtmp-conn-guard-user.timer

# 2) 部署并启用系统级
sudo install -m 0644 rtmp-forward.system.service /etc/systemd/system/rtmp-forward.service
sudo systemctl daemon-reload
sudo systemctl enable --now rtmp-forward.service
sudo systemctl enable --now rtmp-conn-guard.timer
```

### 10.3 系统级单元要点

- `User=ysc`、`WorkingDirectory=/home/ysc/rtsp_stream`，ExecStart 仍为 `/home/ysc/rtsp_stream/rtmp_forward.sh`（**脚本与推流地址均未变**）；
- `Restart=always` + `RestartSec=30`（不再有 exit-3 豁免，见第 8.2 节）；
- `KillMode=mixed`、`TimeoutStopSec=25`、`OOMScoreAdjust=-300`（风格对齐 M20 `m20video.service`）；
- 日志走 journal（`SyslogIdentifier=rtmp-forward`），脚本自身仍写 `/home/ysc/rtsp_stream/logs/rtmp_forward.log`。

**看门狗必须显式传参**：

```ini
# /etc/systemd/system/rtmp-conn-guard.service
ExecStart=/usr/local/sbin/rtmp-conn-guard.sh rtmp-forward.service
```

`rtmp-conn-guard.sh` 的 `DEFAULT_SVC` 候选为 `m20video.service / rtsp_stream.service`，
120 上**没有 `m20video`** → 会自动**误选 `rtsp_stream`**（该服务不产生 `:1936` 连接）
→ 看门狗失效，且僵尸时会**重启错的（本地 RTSP）服务**。显式传参从根本上杜绝此问题；
脚本候选表也已补入 `rtmp-forward` 作双保险（`m20video, rtmp-forward, rtsp_stream`）。

### 10.4 迁移后实测（2026-10-17 23:35）

- 系统级 `rtmp-forward.service`：**active + enabled**；`rtmp-conn-guard.timer`：**active + enabled**；
- 用户级两套：**inactive + disabled**（无双推）；
- 推流**单实例**：`rtmp_forward.sh`(PID 3706) + 1×`rtmpsink`(PID 3732)；
- 上游：`192.168.0.197:60788 → 172.31.68.227:1936` **ESTAB `cwnd:294`**（健康，非僵尸）；
- 日志 23:35:54「转发服务启动」→「启动转发」**一次成功**（无连接失败重试）。

### 10.5 备份与回退

迁移前已备份（后缀 `*.bak-20261017233446-sysmigrate`）：
`/home/ysc/.config/systemd/user/rtmp-forward.service`、`rtmp-conn-guard-user.{service,timer}`、
`/home/ysc/rtsp_stream/rtmp-conn-guard-user.sh`、`/usr/local/sbin/rtmp-conn-guard.sh`。

回退：停系统级 → 恢复用户级单元 → `systemctl --user enable --now`（并按需重开 linger）。

### 10.6 待办

迁移是**手动拉起**的，`enabled` 已配置但**尚未经过一次真实开机验证**。
下次重启 120 后应确认 `systemctl is-active rtmp-forward.service` 为 `active`，
以实证系统级开机自启确实生效。

---

## 11. 跨主机通用排查经验（源自 M20 2026-10-19~20 取证）

> 本节内容来自 M20 Pro（AOS 196）一次完整的推流卡顿排查。Lite3 目前推流正常
> （30.1fps / p95=p99=36ms），**这些经验作为"下次出问题时怎么查"备查**，无需照搬修改。
> 完整数据与逐条证据见 `m20Pro/rtsp-rtmp/project/rtmp_1012/README.md` §8 与 §12。

**背景结论**：M20 曾长期被认为"相机硬件帧率上限、软件无解、要换相机"——
**该结论已被推翻**。真正根因是 GStreamer 管线反压 + 绑核撞上实时线程，
修好后两路均达 **30.2/30.3fps、p95=p99=36ms、零卡顿**，与 Lite3 同级。

### 11.1 六层归因：先定位层，再动手改

```
① 相机 → ② 采集/编码 → ③ 源站(mediamtx) → ④ 中继(relay) → ⑤ 网络 → ⑥ 播放端
```

| 现象 | 指向 |
|---|---|
| p50 正常、p95/p99 爆炸 | 源头**缺帧**（①②③） |
| p50 **整体**变差 | 传输**掉帧**（④⑤⑥） |
| 各分辨率都是同一抖动节拍 | 与数据量无关 → ② 管线，而非 ① 相机 |

**剥离手法**：逐层拉流数帧，**第一个出现帧率下降的层就是病灶**。
本次即由此定位：相机 30fps → 驱动 30fps → GStreamer 输出 13.8fps。

### 11.2 三条最容易被误判的坑（★）

1. **CPU 占用低 ≠ 没影响**：M20 上导航进程的实时线程（`SCHED_FIFO`，prio 54/64）
   平均只占 6.7%、采样时该核 busy 仅 1.5%，却能靠**周期性抢占**把推流从 30fps 打到 22fps。
   排查要查 `/proc/<pid>/task/*/sched` 的 `policy`（**0=OTHER，2=FIFO/RR**），
   以及 `/proc/<pid>/status` 的 `Cpus_allowed_list`（谁占了哪些核）。
2. **UVC 相机占两个节点**：**偶数（video0/video2）是采集，奇数（video1/video3）是 metadata**。
   在 metadata 节点下发 ctrl **完全不影响画面**（曾据此误判"相机所有控件失效"）。
3. **服务端计数器不可信**：SRS API 的 `frames` 会**按客户端数累加**
   （3 个客户端时显示 90fps），判断帧率必须**拉流数帧**。

### 11.3 相机是否真的"送不进帧"——两级取证

```bash
# ① 驱动层：两次采样算增量（单位 fps），errors/invalid 应为 0
cat /sys/kernel/debug/usb/uvcvideo/<x-x-x>/stats

# ② 相机层：usbmon 抓包后按 UVC payload header 的 FID 分段
#    段数/秒 = 相机真实出帧率；每段时长应 ≈33ms；ERR 位应为 0
```

M20 就是靠这两步洗清了相机的嫌疑（FID 660 段/22s = 30.0fps、每段 32ms、零空洞）。

### 11.4 与相机曝光相关的注意（**不要照搬 M20 的参数**）

M20 的两颗同型号相机表现出**相反**的行为：前相机 `exposure_absolute` 完全有效
（220 时 21.6% 像素过曝），后相机该控件**完全无效**（3~2047 亮度恒定，实际由固件 AE 决定）。
Lite3 用的是 Sunplus F1080P（1bcf:2cc8），与 M20 的 Realtek 不同款，
**曝光控件的有效性必须实测，不能套用 M20 的结论**。

通用测法：RTSP 截帧算画面指标
（`scale=64:48,format=gray → rawvideo → 均值/饱和率`），扫几个曝光值看亮度是否随之变化。

### 11.5 排查纪律

- 先分层定位，再动硬件；**帧率差异 2~3fps 要复测 2 轮**再下结论（M20 曾有一次"改善"
  实为噪声）。
- 改前备份 + **md5 双份核对**（本地副本与机器上的运行版）；脚本替换用 `install` + `mv`
  （换 inode），别 `cp` 覆盖正在运行的文件。
- 相机服务**必须 root 重启**（厂商以 root 接管 `/dev/video*`）。
- 调用链命令行禁含 `v4l2` / `push_video` / `gst-launch`（会被上游 pkill 误伤），
  一律"本地写文件 → scp → 执行脚本"。
- 不要用 `SIGSTOP` 冻结推流进程做实验：mediamtx 会踢 publisher，`SIGCONT` 后 gst 不自恢复。

</details>
