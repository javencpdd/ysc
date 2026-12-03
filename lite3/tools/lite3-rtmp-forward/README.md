# Lite3 RTMP 转发工具

在 Lite3 运动控制主机上，将本机的 H.264 RTSP 视频转发到外部 RTMP 服务。默认从 `rtsp://127.0.0.1:8554/test` 取流，摄像头和 RTSP 服务由目标主机已有的 `rtsp_stream.service` 管理。

| 文件 | 用途 |
| --- | --- |
| [rtmp_forward.sh](rtmp_forward.sh) | 探测上游后，用 GStreamer 将 H.264 视频封装为 FLV 并推送。 |
| [rtmp-conn-guard.sh](rtmp-conn-guard.sh) | 检查上游连接。连续三次异常后重启 `rtmp-forward.service`，默认冷却五分钟。 |
| [rtmp-target.sh](rtmp-target.sh) | 两个脚本共用的目标地址解析。 |
| [rtmp-forward.service](rtmp-forward.service)、[rtmp-conn-guard.service](rtmp-conn-guard.service)、[rtmp-conn-guard.timer](rtmp-conn-guard.timer) | 转发服务、看门狗和每 30 秒采样的定时器。 |
| [rtmp-forward.example.env](rtmp-forward.example.env) | 目标机配置模板。 |

## 安装到目标 Lite3

目标机需要 Bash、Python 3、可用的本地 RTSP 源、iproute2 和 GStreamer。可用下面的命令检查本机推流所需的 GStreamer 插件：

```bash
for element in rtspsrc rtph264depay h264parse flvmux rtmpsink; do
    gst-inspect-1.0 "$element" >/dev/null || echo "缺少 GStreamer 元素：$element"
done
```

从当前工具目录安装脚本和 systemd 单元：

```bash
sudo install -d -m 0755 /usr/local/libexec/lite3-rtmp-forward /etc/lite3
sudo install -m 0755 rtmp_forward.sh rtmp-conn-guard.sh /usr/local/libexec/lite3-rtmp-forward/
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
- 转发服务默认以 `ysc` 运行。目标机账号不同时，通过 `sudo systemctl edit rtmp-forward.service` 覆盖 `[Service]` 的 `User=`。

首次启用和查看状态：

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now rtmp-forward.service rtmp-conn-guard.timer
systemctl status rtmp-forward.service --no-pager
systemctl list-timers --all rtmp-conn-guard.timer
sudo journalctl -u rtmp-forward.service -u rtmp-conn-guard.service -n 40 --no-pager
```

如果目标机已经运行同名转发服务，安装新版单元后，在维护窗口重启 `rtmp-forward.service` 使其加载新脚本。有推流地址变更时也重启该服务，让推流和看门狗使用同一目的地。

## 运行行为

转发脚本在启动 GStreamer 前探测上游 TCP。默认连续三次无法连接时退出，systemd 等待 30 秒后重试。运行中的连接如果消失、持续重传或出现低拥塞窗口与发送队列积压，看门狗会进行恢复。看门狗的异常日志写入 `/var/log/rtmp-conn-guard.log`。TCP 已连接表示链路已建立，最终以 RTMP 接收端是否收到视频验收。
