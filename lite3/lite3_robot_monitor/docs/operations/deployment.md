# 在另一台 Lite3 上部署、升级与回退

最近更新于 2026-12-31

[操作台](usage.md) · [账号管理](accounts.md) · [实机控制](motion.md) · [内部对时](time.md) · [从 V1 迁移](migration.md) · [ROS 接入](ros.md) · [诊断](ros-troubleshooting.md)

一套版本包可以复用于相同平台的机器人。每台机器人单独准备设备配置、账号、证书和对时配对文件。下文以新设备 `lite3-02` 为例。本站 ID 为 `lite3-01`，不要把本站的 `out/access`、`out/clock/lite3-01` 或 `/etc/lite3-monitor` 整体复制给新机。

## 1　先记录现场参数

| 项目 | 示例与要求 |
|---|---|
| 两台主机 | 120 为运动主机 `192.168.1.120`，103 为感知主机 `192.168.1.103`。不同机器人热点常使用相同地址。每次核对物理设备、热点、SSH 主机指纹和设备 ID，使用各自的 SSH 别名 |
| 平台 | 已验证 103 为 Xavier NX、Ubuntu 20.04、aarch64、系统 Python 3.8、systemd。对时套件面向相同发行版和架构的 120 和 103。其他版本需先适配系统依赖和 ROS 运行时 |
| 现场权限 | 工作站有设备管理通道，两端均可使用 sudo。120 要有 `dpkg-deb`、`hwclock`、`/dev/rtc0` 和 chronyd 所需动态库。103 要有 `openssl`、系统 Python 的 `ntplib`、已启用的 `systemd-timesyncd` |
| 网络 | 103 到 120 的网卡通常是 `eth0`。旁路被动采集 UDP 43897。对时需要 103 到 120 的 UDP 123 和 TCP 46423。新机示例从 HTTP 8000 跳转至 HTTPS 8443。本站两种入口同用 8000，HTTP 自动跳转至 HTTPS |
| ROS | 本机 Noetic、Foxy 各自独立。确认 ROS1 Master 地址、ROS2 Domain ID 和输入话题。缺失的版本显示不可用。多台机器同网运行时应隔离各自的 ROS 图，避免串订阅 |
| 视频 | 需 Jetson GStreamer 硬件解码、缩放、编码、WebRTC、libnice。103 读取 120 的 RTSP 8554，浏览器至 103 需 UDP 52000 到 52064。先确认相机路径和[容量](performance.md)再启用 |

在各自的设备终端执行。确认没有其他服务占用计划端口。现有机器先记录旧配置、旧版本和 NTP 状态。不要在机器人执行任务或录制数据时进行时间跳变、重启或切换。

```bash
hostname
uname -m
cat /etc/os-release
/usr/bin/python3 -V
ip -br address
date -Ins
timedatectl
# 103
ip route get 192.168.1.120
/usr/bin/python3 -c 'import ntplib'
systemctl is-active systemd-timesyncd
ls /opt/ros
# 120
command -v dpkg-deb hwclock
ls -l /dev/rtc0
```

## 2　工作站准备离线文件

从仓库的监控项目目录执行。需要已按根目录 README 准备的 Python 环境，以及同一版本的 `out/release/<构建号>.tar.gz` 和 `.sha256`。若要从源码构建，先在联网工作站缓存依赖并导出匹配的双 ROS arm64 运行时，再运行 `deploy/packaging/build.sh "$BUILD"`。重用已验收的版本包可跳过构建。

```bash
set -eu
umask 077
source tools/dev/env.sh
ROBOT=lite3-02
BUILD=v2.0.0-20261230.2
MASTER=192.168.1.120
MONITOR=192.168.1.103
SSH120=lite3-02-motion
SSH103=lite3-02-monitor
(cd out/release && sha256sum -c "$BUILD.tar.gz.sha256")
cat "out/release/$BUILD.tar.gz.sha256"
python3 -B -m deploy.site "$ROBOT" --master "$MASTER" --monitor "$MONITOR" \
  --interface eth0 --source ros2 --ros-domain-id 0 --ros-master-uri http://127.0.0.1:11311
python3 -B deploy/clock/prepare.py "$ROBOT" --master "$MASTER" --monitor "$MONITOR"
```

- `deploy.site` 创建 `out/site/$ROBOT/`，只包含九个配置文件及 `accounts.json`，完成离线预检。已有现场目录会拒绝覆盖。首次生成的 `out/access/$ROBOT/登录信息.txt` 仅由工作站保管。若需通过主机名访问，加 `--hostname 实际主机名` 用于准入列表和证书。`--source` 可选 `auto`、`ros1`、`ros2` 或 `sniff`。
- 部署后的账号变更在 103 执行。操作步骤、重载时机和回退见[账号管理](accounts.md)。
- 默认关闭视频能力。经过验证的机器可在生成时加 `--video`，或调整该设备的 `video.json`。启用后仍需点击观看，默认 15 FPS。`control.json` 保持 `commissioned=false` 和方向映射 `[false,true,false]`。旧版方向不符须先检查设备。
- 实机速度上限可在各设备的 `control.json` 中调低。`limits` 同时用于手动输入和摇杆。[修改三轴速度范围](motion.md#修改三轴速度范围)
- 对时套件首次下载固定版本的 arm64 chrony 包并校验 SHA-256。已有 `out/clock/chrony.deb` 时可追加 `--offline`。新设备生成独立的 32 字节配对文件，重复执行会复用原文件。单独受限备份 `out/clock/$ROBOT/` 和现场配置。勿共享密钥或把私有文件放入版本包。
- 仅迁移监控台且暂不部署时间服务时，可跳过所有 clock、master、bootstrap、monitor 安装步骤。务必先核准两机日期，避免证书有效期异常。未配对的操作台显示组件未安装。

使用已核实的 SSH 别名。下面的 `STAGE` 是设备各自登录用户家目录下的一次性私有目录，碰到同名目录就停止，避免混入旧文件。仅传递本机所需的内容。

```bash
STAGE="lite3-install-$ROBOT-$BUILD"
for HOST in "$SSH120" "$SSH103"; do
    ssh -o StrictHostKeyChecking=yes "$HOST" "umask 077 && mkdir '$STAGE'"
    scp -r "out/clock/$ROBOT" "$HOST:$STAGE/clock"
done
scp -r "out/site/$ROBOT" "$SSH103:$STAGE/site"
scp "out/release/$BUILD.tar.gz" "$SSH103:$STAGE/"
```

## 3　120 安装授时服务

在 **120 终端** 设置同样的变量。先核准 120 的时间。安装 master 不会主动校准 120。它使用单独的程序和 systemd 单元，不安装替换系统时间客户端的软件包。

```bash
set -eu
ROBOT=lite3-02
BUILD=v2.0.0-20261230.2
cd "$HOME/lite3-install-$ROBOT-$BUILD/clock"
sha256sum -c SHA256SUMS
sudo /usr/bin/python3 -EsB install.py master
for u in lite3-ntp.service lite3-clock.service lite3-clock-apply.socket; do
    systemctl is-active "$u"
done
```

## 4　103 首次安装

在 **103 终端** 将 `DIGEST` 填为工作站已核对的 64 位十六进制值。先校验归档再从包内提取同版本管理命令。不要混用不同构建的工具。

```bash
set -eu
umask 077
ROBOT=lite3-02
BUILD=v2.0.0-20261230.2
DIGEST='替换为工作站记录的SHA256'
cd "$HOME/lite3-install-$ROBOT-$BUILD"
printf '%s  %s\n' "$DIGEST" "$BUILD.tar.gz" | sha256sum -c -
tar -xzf "$BUILD.tar.gz" --strip-components=1 admin/deploy/host
(cd clock && sha256sum -c SHA256SUMS)
sudo /usr/bin/python3 -EsB clock/install.py bootstrap
sudo deploy/host/install.sh "$ROBOT" "$PWD/$BUILD.tar.gz" "$DIGEST" --site "$PWD/site"
sudo /usr/bin/python3 -EsB clock/install.py monitor
sudo deploy/host/preflight.sh "/opt/lite3-monitor/releases/$BUILD" "/etc/lite3-monitor/$ROBOT"
timedatectl timesync-status
```

`bootstrap` 仅用于还没有站点目录且没有本项目 NTP 配置的新机，在生成 HTTPS 证书前核对 120 的签名时间和 NTP 应答并让 103 跟随。若此步已成功，后续重试从未完成步骤继续。`install.sh` 创建系统账号、设备配置、控制锁和自签名证书，保留打印的证书指纹。已有设备证书时可在首次安装的 site 目录额外提供配对的 `tls.crt` 和 `tls.key`。`monitor` 复核设备身份、同步状态并将配对文件交给网关读取。两次授时安装均可能调整 103 的系统时间，失败会尝试恢复原 NTP 配置，已经发生的时间变化不会撤销。

## 5　切换与交付验收

仍在 103 同一目录操作。确认没有活动控制、租约、录制或需要保持的对外发布。切换会中断旧网页连接，需重新登录。示例要求 ROS2 主数据可用。其他设备按现场改为 `--source ros1`、`--source sniff` 或省略这一对参数以接受自动选源结果。既有 V1 需先读[迁移说明](migration.md)。

```bash
sudo deploy/host/activate.sh "$ROBOT" "$BUILD" --source ros2
sudo deploy/host/verify.sh "$ROBOT" --source ros2 --idle
sudo openssl x509 -in "/etc/lite3-monitor/$ROBOT/tls.crt" -noout -fingerprint -sha256 -dates
systemctl is-enabled "lite3-monitor@$ROBOT.target"
systemctl list-units "lite3-*@$ROBOT.service" --all --no-pager
```

- 核对版本、设备 ID、八个服务、12 个关节和 IMU。运动未投运且锁定，双发布器关闭，视频无人观看。`--idle` 只用于要求空闲的交付检查。
- 核对指纹，在浏览器打开 `https://<103 地址>:<HTTPS 端口>/`，端口取 `gateway.json` 的 `port`，再按[操作说明](usage.md)登录。查看「操作台 → 机器人时间」来源为本站 120，状态为「局域网已同步」。确认按钮可点，取消不改时。需实际校准时按[离线校准](time.md)执行。
- 在静止维护窗口进行冷启动复查。确认授时来源恢复、时间偏差正常、控制保持锁定、双发布器关闭、视频空闲。记录设备 ID、构建号、指纹、来源和回退目标。
- 核对备份完成后，清理两台主机上本次创建的 `$HOME/lite3-install-$ROBOT-$BUILD` 暂存目录，其中包含配对文件。保留独立受限的原始配置、版本、校验值与管理工具以便恢复。

## 6　日常维护、升级与回退

已配置开机实机授权的站点，先按[实机控制手册](motion.md)停用，再升级或回退。常规版本切换以运动未投运且锁定的状态验收。验收后，在需要远程低速控制的站点为新版本开启一次授权。

### 103 运维入口

本站在 `/home/djw/monitor` 使用 `monitorctl`。它读取已登记的设备 ID，并调用当前 V2 版本的管理工具。各命令按需通过 sudo 取得系统管理权限。

本站 `/etc/lite3-monitor/lite3-01/gateway.json` 设置 `port` 和 `redirect_port` 都为 `8000`、`tls` 为 `true`。从 `v2.0.0-20261231.7` 起可采用同端口入口。HTTP 请求书签会收到 `307`，浏览器跳到同端口的 HTTPS 完成登录。`redirect_port` 设为 `0` 可关闭跳转，也可设为另一个空闲端口供旧书签使用。现场改配置后执行 `./monitorctl restart gateway`，连接恢复后重新登录。回退到早于该版本的网关时使用配套的旧配置，运维入口回退命令会恢复当时保存的配置。

用下面的命令核对本站跳转状态和 `Location`。其他设备使用实际地址和引导端口。

```bash
curl -sSI http://192.168.1.103:8000/
```

```bash
cd /home/djw/monitor
./monitorctl --help
./monitorctl status
./monitorctl time
./monitorctl motion status
./monitorctl accounts list
./monitorctl logs gateway
```

新机安装 V2 后，把工作站的 `deploy/host/monitorctl` 上传到 103 的暂存目录。带有该入口的发布包也可在解包后使用 `deploy/host/monitorctl`。从脚本所在目录执行 `sudo install -m 0755 monitorctl /home/djw/monitor/monitorctl`。其他站点将目标换成各自的运维目录。

| 路径 | 内容与生命周期 |
|---|---|
| `/opt/lite3-monitor/releases/<构建号>/` 和 `/opt/lite3-monitor/current` | 只读版本及活动链接，管理命令在 `current/admin/deploy/host/`，手册在 `current/docs/operations/` |
| `/home/djw/monitor/`（本站） | `monitorctl` 运维入口和工作站同步的 V2 文档。页首注明「最近更新」，`docs/SYNC.md` 记录本次同步 |
| `/etc/lite3-monitor/<设备 ID>/` | 现场配置、两个 ROS 环境、账号校验、证书与配对文件。普通升级保留 |
| `/run/lite3-monitor/<设备 ID>/` | 本次启动的套接字和运行缓存 |
| `/var/cache/lite3-monitor/<设备 ID>/video/` | GStreamer 插件索引，由视频服务管理，重启后复用。目录中无视频帧 |
| `/var/lib/lite3-monitor/<设备 ID>/control/` | 持久控制锁与审计，回退不解锁 |
| `/var/backups/lite3-monitor/` | 管理员专用升级记录、配置和单元副本，须保密 |
| `/etc/systemd/system/lite3-*@.service` | 八个模板服务与 `lite3-monitor@<设备 ID>.target` |
| `/opt/lite3-clock/` 与 `/etc/lite3-clock/` | 120 的授时程序与站点配置。独立于监控台升级，撤回见[对时手册](time.md) |

**普通升级** 把新版本包传到 103，校验 SHA-256。从运维目录使用下面的命令安装、切换和验收。`BUILD` 和 `DIGEST` 使用本次构建的值，示例假设归档已传到该目录。使用现场可用的数据源。已有监控台首次增加对时时，另外执行第 3 步与第 4 步中的 clock 目录校验和 monitor 安装，跳过 bootstrap。

```bash
cd /home/djw/monitor
./monitorctl install "./$BUILD.tar.gz" "$DIGEST"
./monitorctl activate "$BUILD" --source ros2
./monitorctl verify --source ros2 --idle
```

**日常检查** 使用活动版本内的工具。网关重启需重新登录，已启动的状态发布器继续运行。重启 publishd 会关闭两路发布器。状态服务重启恢复首选模式。修改视频配置后先预检，重启视频服务会中断观看。

```bash
./monitorctl status
./monitorctl logs gateway
./monitorctl logs state
./monitorctl restart gateway
```

**故障恢复** 常规切换失败会尝试恢复上一套。掉电或进程中断且有未完成记录时运行 `./monitorctl recover`。若活动版本目录不可访问，从受信的同版管理目录执行 `sudo deploy/host/recover.sh "$ROBOT"`。主动退回上一个版本使用 `./monitorctl rollback`。回退到 V2 后运行 `./monitorctl verify --idle`。全新空机首次回退可能恢复为无活动监控服务，V1 回退按迁移手册核对只读限制。保留故障现场和审计记录，不手工删除控制锁。

## ROS1 传输桥的包长告警限频

最近更新于 2026-12-31。此项单独部署在 103 的厂商 ROS1 工作区，Monitor 安装包不覆盖厂商程序。先检查 `journalctl -u transfer.service --since '1 minute ago'`。仅在大量重复出现 `udp pack length not fit into any` 且匹配本站实现时采用。保留其他告警和所有解析分支。

本站工作区为 `/home/ysc/lite_cog/transfer`。先备份 `src/message_transformer/src/qnx2ros.cpp` 和 `devel/lib/message_transformer/qnx2ros`，在隔离目录用原编译和链接参数验证可重建。将 ParseFrame 的 default 分支里单条 ROS_WARN 替换为以下内容，原 break 保留。当前节点由单线程接收循环调用该函数。

```cpp
static unsigned long long skipped = 0;
++skipped;
ROS_WARN_THROTTLE(30.0, "udp pack length not fit into any, %d %zu (total=%llu)",
                  recv_num_, sizeof(QNX2ROSProtocol::RobotStateReceived), skipped);
```

只重建 qnx2ros 目标。确保无人控制、无导航任务或其他依赖 ROS Master 的作业，记录数据源和发布器状态，停用 Monitor 运动授权后再替换源码及程序。重启 transfer.service 会连同本机 ROS Master 一起重启。确认 /imu/data、/joint_states、/leg_odom 恢复后重启依赖该 Master 的 Monitor 桥和发布器或重新激活 Monitor，核验原有选源、发布和授权。观察至少 60 秒，持续出现未知长度时同一警告约 30 秒一次，累计数随进程重启清零。恢复时用本机备份还原源码和程序，重复上述重启与核验。本站备份在 `/home/djw/monitor/qnx-log-fytwjnch/original.cpp` 和同目录的 `original`。回退 Monitor 不会回退该修改。
