# 主机运维速查

## 连接路径核对

在 Windows 原生 OpenSSH 或 MCP 上，先读取 [主机配置](../config/hosts.conf)。如果走机器人热点，确认电脑当前连接的 SSID，并检查发往目标 IPv4 的路由是否使用该热点网卡。本机有多块网卡时，普通 SSH 别名本身不能说明经过哪块网卡。

```powershell
netsh wlan show interfaces
ssh.exe -G lite3-f20-1-120 | Select-String '^(hostname|user|port) '
Find-NetRoute -RemoteIPAddress 192.168.1.120 | Format-List InterfaceAlias,IPAddress,NextHop,DestinationPrefix
```

如 `Find-NetRoute` 不可用，可对照 `route.exe print -4` 和 `ipconfig.exe`。核对后，手工指定该网卡的 IPv4 源地址。例如下面的 `192.168.2.47` 要换成实测地址。

```powershell
ssh.exe -b 192.168.2.47 -S none -o ProxyCommand=none -o StrictHostKeyChecking=yes lite3-f20-1-120 'hostname; id -un; ip -br address'
```

MCP 走热点时，确认其运行环境的路由选中了相同链路。经 120 的内部网段转发访问 103 时，也可结合远端 `SSH_CONNECTION` 核对来源。已经授权的有线或带外链路，按对应接口、路由和 SSH 主机密钥核对。

## Linux 基础巡检

从仓库根目录调用脚本。以下命令只读。

```bash
bash lite3/tools/lite3-robot-ssh/scripts/lite3-ssh --check
bash lite3/tools/lite3-robot-ssh/scripts/lite3-ssh 120 'hostname; id -un; uname -a'
bash lite3/tools/lite3-robot-ssh/scripts/lite3-ssh 120 'ip -br address; ip route'
bash lite3/tools/lite3-robot-ssh/scripts/lite3-ssh 120 'df -hT; lsblk'
bash lite3/tools/lite3-robot-ssh/scripts/lite3-ssh 120 'systemctl list-units --type=service --state=running --no-pager; systemctl --failed --no-pager'
```

## 120 视频与 Wi-Fi

120 的 `rtmp-forward.service` 已迁移到系统级 systemd。查询 RTSP、转发和定时巡检可用以下命令。

```bash
bash lite3/tools/lite3-robot-ssh/scripts/lite3-ssh 120 'systemctl show rtsp_stream.service rtmp-forward.service -p Id -p ActiveState -p SubState -p MainPID -p NRestarts'
bash lite3/tools/lite3-robot-ssh/scripts/lite3-ssh 120 'systemctl list-timers --all wifi-watchdog.timer rtmp-conn-guard.timer --no-pager; nmcli device status'
bash lite3/tools/lite3-robot-ssh/scripts/lite3-ssh 120 'ps -C gst-launch-1.0 -o pid,comm; ss -lntup; ss -tnp'
```

RTSP 采集和 RTMP 转发可以有两条独立的 GStreamer 管线。服务状态用于核对本地进程，远端收流需查看接收端。展示日志前去除推流 URL 中的口令或 stream key。

## 103 ROS 与监控

103 的厂商 ROS 2 转发单元是 `transfer_ros2.service`。YOLO8、Monitor 或 AI 是否安装，以同时查询已装单元和运行状态的结果为准。

```bash
bash lite3/tools/lite3-robot-ssh/scripts/lite3-ssh 103 'systemctl is-active transfer_ros2.service; systemctl list-unit-files "lite3-*" --no-pager; systemctl list-units --all "lite3-*" --no-pager'
bash lite3/tools/lite3-robot-ssh/scripts/lite3-ssh 103 'ss -lntup'
```

103 的出网可能依赖 120 的转发。103 可达局域网但无法出网时，分别核对两台机器的实时路由和 120 的转发配置。查历史故障时，也应核对日志是否持久化，以及当前用户可读的范围。
