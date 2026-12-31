# Lite3 RTMP 转发工具

最近更新于 2026-12-30

在 Lite3 运动控制主机上，将本机的 H.264 RTSP 视频转发到外部 RTMP 服务。默认从 `rtsp://127.0.0.1:8554/test` 取流，摄像头和 RTSP 服务由目标主机已有的 `rtsp_stream.service` 管理。

| 文件 | 用途 |
| --- | --- |
| [rtmp_forward.sh](rtmp_forward.sh) | 探测上游后，用 GStreamer 将 H.264 视频封装为 FLV 并推送。 |
| [rtmp-network-ready.sh](rtmp-network-ready.sh) | 启动门槛，读取 Wi-Fi 模式并探测目标 TCP。 |
| [rtmp-conn-guard.sh](rtmp-conn-guard.sh) | 离线时停推，联网后探测并恢复外推。运行中的连接连续三次异常时尝试恢复，默认冷却五分钟。 |
| [rtmp-target.sh](rtmp-target.sh) | 共用的模式读取、目标地址解析和 TCP 探测。 |
| [rtmp-forward.service](rtmp-forward.service)、[rtmp-conn-guard.service](rtmp-conn-guard.service)、[rtmp-conn-guard.timer](rtmp-conn-guard.timer) | 转发服务、看门狗和每 30 秒采样的定时器。 |
| [rtmp-forward.example.env](rtmp-forward.example.env) | 目标机配置模板。 |

## 安装到目标 Lite3

目标机需要 Bash、Python 3、systemd 243 或以上、可用的本地 RTSP 源、iproute2 和 GStreamer。用下面的命令检查推流所需的 GStreamer 插件。

```bash
for element in rtspsrc rtph264depay h264parse flvmux rtmpsink; do
    gst-inspect-1.0 "$element" >/dev/null || echo "缺少 GStreamer 元素：$element"
done
```

从当前工具目录安装脚本和 systemd 单元：

```bash
sudo install -d -m 0755 /usr/local/libexec/lite3-rtmp-forward /etc/lite3
sudo install -m 0755 rtmp_forward.sh rtmp-conn-guard.sh rtmp-network-ready.sh /usr/local/libexec/lite3-rtmp-forward/
sudo install -m 0644 rtmp-target.sh /usr/local/libexec/lite3-rtmp-forward/
sudo install -m 0644 rtmp-forward.service rtmp-conn-guard.service rtmp-conn-guard.timer /etc/systemd/system/
```

首次部署时，从模板生成配置并填写实际地址。已有配置直接编辑原文件。

```bash
sudo test -e /etc/lite3/rtmp-forward.env ||
    sudo install -m 0600 rtmp-forward.example.env /etc/lite3/rtmp-forward.env
sudoedit /etc/lite3/rtmp-forward.env
```

- `SOURCE_URL` 是 RTSP 输入，默认沿用 Lite3 本机源。
- `RTMP_TARGET_URL` 是完整推流地址，格式为 `rtmp://IPv4[:端口]/应用/流名或密钥`。缺省端口是 1935。看门狗从同一个 URL 提取 TCP 目标，无需另填上游地址。实际推流密钥仅写入目标机配置。
- `LITE3_WIFI_MODE_FILE` 默认指向 `/var/lib/lite3-wifi/mode`。只有该文件记录 `online` 才允许外推。没有模式文件的设备需先部署兼容的 Wi-Fi 模式管理。
- 转发服务默认以 `ysc` 运行。目标机账号不同时，通过 `sudo systemctl edit rtmp-forward.service` 覆盖 `[Service]` 的 `User=`。

首次启用和查看状态：

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now rtmp-forward.service rtmp-conn-guard.timer
systemctl status rtmp-forward.service --no-pager
systemctl list-timers --all rtmp-conn-guard.timer
sudo journalctl -u rtmp-forward.service -u rtmp-conn-guard.service -n 40 --no-pager
```

已有同名服务时，先备份现场单元和推流配置。升级完成后重启 `rtmp-conn-guard.timer` 和 `rtmp-forward.service` 以应用新策略。改动推流地址后重启 `rtmp-forward.service`，守护任务下次运行时读取相同配置。

## 运行行为

| 状态 | 外推行为 |
| --- | --- |
| `field` 或模式未知 | 跳过上游探测和外推启动。守护任务发现仍在运行或等待重启的外推时将其停止。 |
| `online`，目标 TCP 不可达 | 外推保持等待，守护任务约每 30 秒做一次短探测。 |
| `online`，目标 TCP 可达 | 已启用的外推服务自动启动。已建立的连接异常时沿用原守护策略。 |

转发连续三次探测失败时以退出码 `3` 退出，交给守护任务等待连通。维持启动自检和守护任务的双重条件。仅运行 `systemctl stop rtmp-forward.service` 时，已启用的服务可能被守护任务重新启动。要停用自动外推，用 `sudo systemctl disable --now rtmp-forward.service`。再次启用后按 Wi-Fi 模式和 TCP 可达性恢复。

本地 `rtsp_stream.service` 和 `8554/test` 与此策略独立。TCP 可达只表示可以建立连接，推流结果以接收端实际收流验收。

在工具目录执行 `python3 -B tests/test_relay_policy.py` 可离线验证模式切换和恢复策略。测试使用回环地址、模拟 systemd 和模拟 GStreamer。
