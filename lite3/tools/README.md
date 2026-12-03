# Lite3 运维工具

按目标机器复制所需工具。这里的接口名、连接配置名和地址来自现有 Lite3，迁到另一台机器人时先核对目标机配置。

| 工具 | 运行位置 | 用途 |
| --- | --- | --- |
| [lite3-robot-ssh](lite3-robot-ssh/README.md) | 操作电脑 | Codex Skill 与 Linux SSH 工具。核对热点、SSH 别名、目标地址和端口，提供 103、120 的只读巡检示例。Windows 连接路径另有说明。 |
| [lite3-wifi-mode](lite3-wifi-mode/README.md) | Lite3 运动控制主机（现有机器为 120） | 在单热点和热点加外部 Wi-Fi 之间切换。交互菜单支持扫描、按编号选网、输入密码和测试外网，并配有模式感知的看门狗。 |
| [lite3-rtmp-conn-guard](lite3-rtmp-conn-guard/README.md) | Lite3 运动控制主机（现有机器为 120） | 检查指定 RTMP 上游，持续异常时恢复转发。包含脚本、systemd service 和 timer。 |
| [add-lite3-route.bat](add-lite3-route.bat) | Windows 操作电脑 | 以管理员身份为电脑添加到 Lite3 内部网段的永久路由。先探测机器人热点网关，再探测外部 Wi-Fi 上该机器的地址。 |
| [lite3-service-clean](lite3-service-clean/README.md) | Lite3 感知主机（现有机器为 103） | 盘点、归档和卸载自研的 YOLO、Monitor、AI 服务。默认只预览操作，适合重装前确认清理范围。 |

## 迁移 Wi-Fi 工具

### 核对目标机

把整个 `lite3-wifi-mode/` 复制到目标运动控制主机。从有线管理链路或本地终端开始验证，因为扫描和切换可能暂时中断机器人热点。

```bash
command -v bash nmcli iw ip systemctl systemd-run flock ping timeout
nmcli device status
nmcli -f NAME,TYPE,DEVICE connection show
iw dev
iw list
```

| 检查项 | 当前默认值和对应位置 |
| --- | --- |
| 热点接口 / 外部 Wi-Fi 接口 | `p2p0` / `wlan0`。修改时同步核对 [模式脚本](lite3-wifi-mode/wifi_mode.sh) 和 [看门狗](lite3-wifi-mode/wifi_watchdog_v2.sh) 的 `AP_IF`、`STA_IF`。如果要部署开机接管，一并核对 [开机脚本](lite3-wifi-mode/wifi_boot.sh) 的 `STA`。 |
| 无线接口组合 | 在 `iw list` 的 `valid interface combinations` 中确认同一无线网卡支持 `AP` 和 `managed` 并发。当前驱动只允许共用一个信道，联网时脚本会让热点跟随上游信道。 |
| 热点配置 | `myap50G` 是 NetworkManager 连接配置名，对应模式脚本和看门狗的 `AP_CON`。目标机须已有自己的 AP 配置，核对它的绑定接口、SSID、热点网关和共享网络配置。 |
| 默认外部 Wi-Fi | `Tenda_FCFA20_5G` 是命令行和看门狗的备用配置名，对应 `DEFAULT_STA`、`STA_CON`。通过交互菜单完成连接后，看门狗优先复用目标机记录的配置 UUID。 |
| 热点信道和驱动 | 单热点默认 ch149，由 `FIELD_CHAN` 控制。看门狗的驱动重载分支使用模块 `8822ce`，迁移时核对目标机模块名和可用信道。 |

在目标机的菜单里选择 Wi-Fi 并输入密码，连接配置会由目标机的 NetworkManager 保存。

### 安装和验证

在目标运动控制主机上，进入复制好的 `lite3-wifi-mode/` 目录执行：

```bash
sudo install -m 0755 wifi_mode.sh /usr/local/sbin/wifi_mode.sh
sudo install -m 0755 wifi_watchdog_v2.sh /usr/local/sbin/wifi_watchdog.sh
sudo /usr/local/sbin/wifi_mode.sh status
sudo /usr/local/sbin/wifi_mode.sh
```

先选单热点，确认电脑能加入热点并 SSH 到目标机。再选热点加 Wi-Fi，确认上游已关联、热点已恢复，并查看通过 `wlan0` 执行的 `ping baidu.com` 结果。热点 SSH 若在扫描时断开，重连后再次进入菜单选 **2**，可以接着使用最近的扫描列表。

- **启用看门狗**。目标机缺少单元时，从工具目录安装 [service](lite3-wifi-mode/wifi-watchdog.service) 和 [timer](lite3-wifi-mode/wifi-watchdog.timer)，再执行 `sudo systemctl daemon-reload` 和 `sudo systemctl enable --now wifi-watchdog.timer`。
- **采集无线故障**。运行 [wifi_diag_collect.sh](lite3-wifi-mode/wifi_diag_collect.sh) 获取接口、路由、无线日志和看门狗记录。报告默认写入 `/var/tmp/lite3-wifi-diag`。
- **需要开机接管时**。核对 [lite3-wifi-mode.service](lite3-wifi-mode/lite3-wifi-mode.service) 里的 `After=NetworkManager.service host.service` 是否符合目标机的启动顺序，再安装 [wifi_boot.sh](lite3-wifi-mode/wifi_boot.sh) 到 `/usr/local/sbin/` 并启用对应服务。该脚本按开机时有没有连上外部 Wi-Fi 来决定模式。
- **现场诊断**。[ap_exclusive_probe.sh](lite3-wifi-mode/ap_exclusive_probe.sh) 会主动停用 STA，用于验证 AP 能否独占网卡。[wifi_deadman.sh](lite3-wifi-mode/wifi_deadman.sh) 是探针配套的定时恢复脚本。这两个脚本沿用现有机器的接口和 profile 名，迁移前需单独核对。

## 迁移 Windows 路由工具

检查 [add-lite3-route.bat](add-lite3-route.bat) 中的内部网段 `192.168.1.0/24`、热点网关 `192.168.2.1`、备用入口 `192.168.0.197` 和用于连通性测试的 `192.168.1.103`、`192.168.1.120`。按目标机器人地址修改后，以 Windows 管理员身份运行。用 `route print` 核对网段指向正确的机器人入口。

如果多台机器人使用同一个内部网段，每次换车后都要核对电脑上的永久路由指向当前机器。

## 迁移感知主机清理工具

先按[清理工具说明](lite3-service-clean/README.md)核对服务白名单、安装路径和归档位置。应用目录只处理 `/home/test` 与 `/home/djw` 下识别出的 Lite3 部署，`/home/ysc` 保留，备份默认写入 `/var/backups/lite3-service-clean`。先运行 `sudo bash clean-lite3-services.sh --list` 查看现状，再运行 `sudo bash clean-lite3-services.sh` 预览。加 `--yes` 执行，只有额外指定 `--purge` 才会删除应用目录。
