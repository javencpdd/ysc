#!/bin/bash
# ============================================================
# 无线死手：把 120 的 STA + AP 无条件拉回可用状态
# 由 systemd-run --on-active=N 注册，探针/切模式失败时兜底。
# 幂等：对已激活的连接重复 nmcli con up 不会造成二次中断。
# ============================================================
LOG=/tmp/ap_exclusive_probe.log
echo "[$(date '+%T')] DEADMAN: 强制恢复无线" >> "$LOG"

ip link set wlan0 up 2>/dev/null
nmcli dev set wlan0 managed yes >/dev/null 2>&1
sleep 2
nmcli con up Tenda_FCFA20_5G >/dev/null 2>&1
sleep 4
nmcli con up myap50G >/dev/null 2>&1
sleep 3

{
    echo "[$(date '+%T')] DEADMAN: 恢复完成"
    iw dev | grep -E "Interface|type|channel|ssid"
} >> "$LOG" 2>&1
