# 机器人内部对时与离线校准

最近更新于 2026-12-30

[部署顺序](deployment.md) · [操作台](usage.md) · [故障排查](ros-troubleshooting.md)

## 时间从哪里来

机器人热点在离线时仍能对时。120 指运动主机，103 指感知主机，实际 IP 按设备配置。两台主机时间一致时，仍可能一起偏离实际时间。机器人不需要通过浏览器持续授时。

| 链路 | 用途 | 运行方式 |
|---|---|---|
| 120 → 103 | 103 主动向 120 的 UDP 123 发送 NTP 请求 | 120 上的 `lite3-ntp.service` 以 `chronyd -x` 提供本机时钟，局域网层级 10，只允许配对的 103。103 用原有 `systemd-timesyncd`，正常轮询间隔 16 到 32 秒 |
| 浏览器 → 103 | 读取两机时间，提交本次确认时的电脑时间 | 本站为 HTTPS 8000，操作台访问 `/api/v2/clock` 与 `/api/v2/clock/sync`，无需电脑开放端口 |
| 103 → 120 | 读取配对主机时间及手动校时回执，提交校准 | 120 上的 `lite3-clock.service` 收到来自指定 103 的 TCP 46423 请求，核对设备 ID、一次性随机数及设备独立的消息认证码 |
| 120 本机 | 设置系统时间并尝试持久化 | `lite3-clock-apply.socket` 按需启动单次服务，只有该本地步骤具有改时能力。以 UTC 写入 `/dev/rtc0`，结果保留在 `/var/lib/lite3-clock/last.json` |

120 原有的上游校时配置保留。有可靠外部时间源时，由 120 自身的同步服务校准。离线时取决于 120 的系统时间和硬件时钟。手动通道的配对认证不覆盖标准 NTP 报文，请在受信任的机器人内网部署，勿将端口映射到公网。

## 操作台校准

1. 先核对访问设备的日期和秒数。如果使用手机，取的是手机的系统时间。页面按北京时间显示，传输使用 Unix 毫秒，不需手动换算时区。
2. 确保机器人已静止，没有自主任务、远程控制、录包或依赖连续时间戳的作业。此次操作可能使主机时钟向前或向后跳变，会影响日志顺序和 ROS 时间戳。监控台只能核对本项目的控制锁，无法判断厂商控制器是否在执行任务。
3. 用 `ops` 打开「操作台 → 机器人时间」，核对 120 相对电脑、103 相对 120 的偏差。点击 **同步电脑时间**，再次核对目标时间后点击 **确认校时**。取消、只查看、刷新和打开诊断页均不会改时。`viewer` 与 `operator` 只能查看。
4. 页面先显示 120 的回执，随后等待 103 自动跟随。正常情况下等一至数轮轮询。若提示未确认，先刷新并查看最近对时记录。RTC 写入失败时，120 的系统时间可能已更新，重新上电后应再次核对。
5. 「局域网已同步」要求能够核对 120、103 的实际来源正确、近 100 秒有同步记录、两机采样差不超过 250 毫秒。页面偏差包含网络和处理延迟，精细测量请看 103 的 `timedatectl timesync-status`。按钮不会定期把电脑时间写入设备。

需要 HTTPS、配对成功、103 来源正确、本项目运动控制未投运且锁定、没有租约或已使能控制。页面确认超时后须重新预览。网关按页面签发一次性凭据，有效期 45 秒。120 服务连续两次校准需间隔 60 秒。电脑时间须在 2023 至 2099 年内且与 120 相差不超过 31 天。超出时请在维护窗口先核查 120 的日期和 RTC。不要反复提交未收到回执的校时。

## 现场检查

按[部署手册](deployment.md)为每台机器人生成独立的离线对时目录。主机软件和配置独立于监控台版本。120 的程序在 `/opt/lite3-clock/`，配置在 `/etc/lite3-clock/`。`chronyd` 从已经固定校验值的 arm64 软件包提取，未替换系统 NTP 客户端。103 使用 `/etc/systemd/timesyncd.conf.d/90-lite3-clock.conf`，配对材料位于 `/etc/lite3-monitor/<设备 ID>/clock.key`。

在 120 检查三个长期单元均为 active。按次激活的 `lite3-clock-apply@.service` 空闲时无需运行。

```bash
date -Ins
for u in lite3-ntp.service lite3-clock.service lite3-clock-apply.socket; do
    systemctl is-enabled "$u"
    systemctl is-active "$u"
done
sudo journalctl -u lite3-ntp -u lite3-clock -n 30 --no-pager
sudo hwclock --show --utc --rtc=/dev/rtc0
```

在 103 核对 ServerAddress、NTPSynchronized、Offset 和 Packet count。等待下一轮时，包计数应继续增长。部分系统还会显示厂商的备用服务器列表，实际使用的地址以 ServerAddress 为准。

```bash
date -Ins
timedatectl show-timesync -p ServerAddress -p SystemNTPServers
timedatectl show -p NTPSynchronized
timedatectl timesync-status
stat /run/systemd/timesync/synchronized
sudo journalctl -u systemd-timesyncd -n 30 --no-pager
```

| 现象 | 下一步 |
|---|---|
| 组件未安装或配对失败 | 核对两端设备 ID、地址、TCP 46423 和网关组的密钥读取权限。用原配对目录复核，不要单端重新生成密钥 |
| 120 可读，103 一直未跟随 | 核对授时地址、UDP 123、timesyncd 和网卡提供的 NTP 来源。低质量样本可能被忽略。确认处于维护窗口后可在 103 重启 `systemd-timesyncd` 并复查 |
| 冷启动后日期错误 | 分别检查 RTC。120 未正常保持日期时先修复基准，103 可在 120 上线后恢复。若证书有效期与电脑不符，先经设备管理通道核对两机日期和证书有效期 |
| 上一次 RTC 写入失败 | 120 核对 `/dev/rtc0`、`/usr/sbin/hwclock` 和 `sudo journalctl -u 'lite3-clock-apply@*'`。不要把系统时间已变误判为硬件持久化成功 |

## 独立停用与恢复

一般升级或回退监控台无需重装对时组件。只停用远程校时可在 120 停掉 `lite3-clock.service` 和 `lite3-clock-apply.socket`，保留 NTP。此时操作台不能独立核验两机偏差。

完全撤回时先在 103 恢复安装前的 NTP 配置。以下命令适用于安装前没有同名文件的设备。若已有同名文件，改为恢复备份。在 103 管理员专用目录保留旧文件，防止泄露和覆盖。执行前先核对 `ROBOT`。

```bash
: "${ROBOT:?指定设备 ID}"
SAVE=$(sudo mktemp -d /root/lite3-time-backup.XXXXXXXX)
sudo mv /etc/systemd/timesyncd.conf.d/90-lite3-clock.conf "$SAVE/"
sudo mv "/etc/lite3-monitor/$ROBOT/clock.key" "$SAVE/"
sudo systemctl restart systemd-timesyncd
timedatectl show-timesync
```

然后在 120 停用本项目的三个长期单元。该操作保留已校准的时间、安装文件和配对配置。恢复时使用原配对目录，依次执行 master 和 monitor 安装及验收。

```bash
sudo systemctl disable --now lite3-clock.service lite3-clock-apply.socket lite3-ntp.service
```
