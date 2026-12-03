#!/bin/bash
# ============================================================
# 野外独占模式可行性探针（120 主机）
#
# 目的：验证 ip link set wlan0 down 之后 p2p0(AP) 是否存活。
#       RTL8822CE 的 p2p0 与 wlan0 是同一 phy 上两个独立 wdev
#       (wdev 0x2 / 0x1)，理论上 down 掉 wlan0 不影响 p2p0；
#       但厂商 out-of-tree 驱动可能把两者生命周期绑定，必须实测。
#
# 安全性：全程约 15 秒；结束时无条件把 wlan0 拉回并重连 STA+AP。
#         另有 systemd 死手（60s 后）兜底，即使本脚本被中断也能恢复。
#
# 判读：
#   AFTER 段 p2p0 仍为 type AP 且 station num > 0
#     => 独占模式可行，可切野外模式（AP 自选信道，不依赖任何 WiFi）
#   p2p0 消失或 type 变 managed
#     => 该驱动不支持独占，只能维持"必须连一个信道固定的 WiFi"
# ============================================================
LOG=/tmp/ap_exclusive_probe.log
: > "$LOG"
exec >>"$LOG" 2>&1

STA=wlan0
AP=p2p0
STA_CON=Tenda_FCFA20_5G
AP_CON=myap50G

say() { echo "[$(date '+%T')] $*"; }

say "===== PROBE START ====="
say "--- BEFORE ---"
iw dev | grep -E "Interface|type|channel|ssid"
iw dev "$AP" station dump 2>/dev/null | grep '^Station' | awk '{print $2}' > /tmp/ap_clients_before.txt
say "AP clients before: $(wc -l < /tmp/ap_clients_before.txt)"

say "--- STEP1: 关闭 STA（NM 放手 + 接口 down）---"
nmcli con down "$STA_CON"          >/dev/null 2>&1
nmcli dev set "$STA" managed no    >/dev/null 2>&1
ip link set "$STA" down            2>/dev/null
sleep 4

say "--- AFTER wlan0 down (t+4s) ---"
iw dev | grep -E "Interface|type|channel|ssid"
say "p2p0 netdev      : $(ls -d /sys/class/net/p2p0 2>/dev/null || echo MISSING)"
say "p2p0 operstate   : $(cat /sys/class/net/p2p0/operstate 2>/dev/null || echo NA)"
say "p2p0 type        : $(iw dev "$AP" info 2>/dev/null | grep -o 'type [A-Za-z]*')"
say "p2p0 channel     : $(iw dev "$AP" info 2>/dev/null | grep -o 'channel [0-9]*')"
say "AP station num   : $(iw dev "$AP" station dump 2>/dev/null | grep -c '^Station')"

sleep 3
say "--- AFTER (t+7s) 持续性观察 ---"
say "p2p0 type        : $(iw dev "$AP" info 2>/dev/null | grep -o 'type [A-Za-z]*')"
say "p2p0 channel     : $(iw dev "$AP" info 2>/dev/null | grep -o 'channel [0-9]*')"
say "AP station num   : $(iw dev "$AP" station dump 2>/dev/null | grep -c '^Station')"

say "--- STEP2: 恢复 STA 与原状 ---"
ip link set "$STA" up              2>/dev/null
nmcli dev set "$STA" managed yes   >/dev/null 2>&1
sleep 1
nmcli con up "$STA_CON"            >/dev/null 2>&1
sleep 4
nmcli con up "$AP_CON"             >/dev/null 2>&1
sleep 4

say "--- FINAL ---"
iw dev | grep -E "Interface|type|channel|ssid"
say "AP station num   : $(iw dev "$AP" station dump 2>/dev/null | grep -c '^Station')"
say "===== PROBE DONE ====="
