# 103 部署、检查和回退

[使用](usage.md) · [从 V1 迁移](migration.md) · [ROS](ros.md) · [诊断](ros-troubleshooting.md)

## 适用环境

本站为 `lite3-01`，感知主机 `192.168.1.103`。发布目标为 Xavier NX、aarch64、Ubuntu 20.04、/usr/bin/python3 3.8 和 systemd。两座桥分别加载已安装的 Noetic 和 Foxy。媒体需要 Jetson 的 GStreamer 硬件解码、缩放、编码、WebRTC 与 libnice 运行库。匹配设备的 Nice 类型库随包隔离安装。配置缺少 ROS 环境时该版本显示不可用，另一版本仍可运行。启用视频前应完成现场负载验证。

| 位置 | 内容及生命周期 |
|---|---|
| `/opt/lite3-monitor/releases/<build-id>/` | 每个构建只安装一次，含清单、Web、服务运行环境、ROS 前缀、管理工具和配套文档 |
| `/opt/lite3-monitor/current` | 原子切换的活动版本链接。读取一次真实路径后再启动服务 |
| `/etc/lite3-monitor/lite3-01/` | 设备参数、两个 ROS 环境、账号校验数据与 TLS 密钥。升级保留 |
| `/run/lite3-monitor/lite3-01/` | 本次运行的本地套接字与缓存，按服务划分 |
| `/var/lib/lite3-monitor/lite3-01/control/` | 控制锁与审计。独立于版本保留，恢复不解除锁 |
| `/var/backups/lite3-monitor/` | 管理员专用的升级记录、配置与单元副本。含敏感资料，禁止公开 |
| `/etc/systemd/system/lite3-*@.service` | 八个模板服务，随 `lite3-monitor@lite3-01.target` 冷启动。日志由 journal 保存 |

## 安装前

在工作站按仓库构建说明获取 `<build-id>.tar.gz` 与可信的 SHA-256。随包另行提供同一版本的 `deploy/host/` 管理目录，保持上层 `deploy/` 层级不变。将版本包、管理工具和现场配置通过已核实的设备通道送达，保留一份设备外的恢复副本。建议在受限目录中执行，避免安装时被其他用户修改。在 103 按需配置下列内容。

- `device.json` 的 `robot_id` 与命令参数一致。本机只绑定一个机器人 ID。`capture.json` 指向与 120 通信的网卡。本站使用 eth0 和 UDP 43897 上的被动采集。
- `state.json` 设置首选模式。`publishers.json`、`ros1.env`、`ros2.env` 见 [ROS 接入](ros.md)。
- `gateway.json` 配置 HTTPS 与允许的主机名。`accounts.json` 只包含口令校验数据。绝不将工作站上的 `登录信息.txt` 传到设备。首次安装可提供成对的 `tls.key`、`tls.crt`，否则设备生成自签名证书。核对安装输出的指纹后再登录。
- `control.json` 保持 `commissioned=false`，方向映射为 `[false,true,false]`。本版本控制服务仅允许本地 IPC，拒绝实际运动投运。
- `video.json` 模板默认关闭。通过负载验证的现场可单独启用服务。启用能力后，新开的浏览器窗口仍默认不拉流。视频只绑定配置中的相机。浏览器到 103 需要 TCP 8443 和 UDP 52000 至 52064，TCP 8000 只跳转。103 到 120 使用原有 RTSP 8554。使用受信机器人局域网，不映射到互联网。

## 安装和切换

在 103 上从包含 `deploy/` 的受信目录执行。`BUILD` 为实际构建号，`DIGEST` 从受信交付清单获取。`SITE` 指向第一次准备的独立配置目录。下面的检查会验证归档、内部 manifest、架构、账号、TLS、网卡和控制锁。安装与切换分开，安装不会停掉当前实例。

```bash
ROBOT=lite3-01
: "${BUILD:?请设置构建号}" "${DIGEST:?请提供可信校验值}" "${SITE:?请指定首次安装的配置目录}"
sudo deploy/host/install.sh "$ROBOT" "$PWD/$BUILD.tar.gz" "$DIGEST" --site "$SITE"
sudo deploy/host/preflight.sh "/opt/lite3-monitor/releases/$BUILD" "/etc/lite3-monitor/$ROBOT"
```

确认旧控制已停、没有活动租约、当前无需持续观看或对外发布后执行切换。本站要求成功接入 ROS2。其他环境按实际需求指定 `--source ros1` 或 `--source sniff`，也可省略来源限制。首次开机或整套切换都会关闭双发布器和所有观看会话。

```bash
sudo deploy/host/activate.sh "$ROBOT" "$BUILD" --source ros2
sudo deploy/host/verify.sh "$ROBOT" --source ros2 --idle
sudo openssl x509 -in "/etc/lite3-monitor/$ROBOT/tls.crt" -noout -fingerprint -sha256
systemctl is-enabled "lite3-monitor@$ROBOT.target"
```

`--idle` 仅在要求空闲交付时使用。它检查双发布关闭、无活动观众与媒体管线。日常运行时可用安装在活动版本内的 `sudo /opt/lite3-monitor/current/admin/deploy/host/verify.sh lite3-01`。健康检查还会核对版本身份、IMU、12 个关节、采集实例数和控制闭锁。

## 升级与单服务维护

升级使用新的不可变构建号。安装命令去掉 `--site "$SITE"`，然后执行相同的激活与验收。保留上一套已验证的版本。勿覆盖活动目录或手动替换网页资源。管理操作有互斥锁，交接中请勿再开一轮。

```bash
systemctl list-units 'lite3-*@lite3-01.service' --all --no-pager
sudo journalctl -u lite3-gateway@lite3-01 -u lite3-state@lite3-01 -n 60 --no-pager
sudo systemctl restart lite3-gateway@lite3-01
```

网关重启后需重新登录，已启动的 ROS 发布器仍运行。重启 `lite3-publishd@lite3-01` 会关闭两路发布器。状态服务重启重新加载首选模式，所有客户端按新代次接收状态。重启视频服务会断开观看会话。修改 `video.json` 后重新预检并单独重启视频服务。诊断失败时先看对应服务日志与页面指标。

## 回退与中断恢复

正常切换失败会尝试恢复上一套。切换因掉电或进程终止中断时，使用设备外保留的同版受信管理工具。若存在未完成记录，先运行 `recover.sh`。若要主动退回上一套完整版本，独立执行 `rollback.sh`。两项操作不应连续盲跑。

```bash
sudo deploy/host/recover.sh lite3-01
```

```bash
sudo deploy/host/rollback.sh lite3-01
```

回退不会恢复旧会话或解锁控制。回退到 V2 后再执行 `verify.sh lite3-01 --idle`。首次回退到 V1 时按[迁移说明](migration.md)核对只读限制与旧端口。遇到清单损坏或控制锁异常时保留故障现场和审计记录，不手工删除锁。
