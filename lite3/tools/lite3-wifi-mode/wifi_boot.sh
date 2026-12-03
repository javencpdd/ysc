#!/bin/bash
# ============================================================
# 开机无线接管（120 主机）
#
# ── 为什么需要它 ───────────────────────────────────────────
# host_start2.sh 第 18 行固定调用 `ap_start.sh start 5G`，
# 它把 channel 写死 40、且不判断当前有无上联。野外没有腾达时：
#   STA 未关联 -> 射频无确定信道 -> start_ap 失败 -> 开机没热点。
#
# ── 判决逻辑 ──────────────────────────────────────────────
#   1) 等 NetworkManager 自动连已知 WiFi（默认 45s，可用 BOOT_WAIT 覆盖）
#   2) 连上了  -> online 模式（沿用该上联，AP 对齐到它的信道）
#   3) 没连上  -> field 模式（AP 独占射频，自选信道，不依赖外部 WiFi）
#
# ── 幂等 ──────────────────────────────────────────────────
# wifi_mode.sh 带快速路径：已在目标状态时直接返回，不重建 AP，
# 因此本脚本重复执行或与看门狗同时触发都不会踢掉客户端。
# ============================================================

LOG=/var/log/lite3-wifi-mode.log
exec >>"$LOG" 2>&1
echo "===== $(date '+%F %T') BOOT 无线接管开始 ====="

STA=wlan0
WM=/usr/local/sbin/wifi_mode.sh
WAIT=${BOOT_WAIT:-45}

if [ ! -x "$WM" ]; then
    echo "!! $WM 不存在或不可执行，放弃接管（保留 host_start2.sh 的原行为）"
    exit 1
fi

for ((i = 0; i < WAIT; i++)); do
    if iw dev "$STA" link 2>/dev/null | grep -q '^Connected to'; then
        ssid=$(iw dev "$STA" link 2>/dev/null | sed -n 's/^[[:space:]]*SSID: //p' | head -1)
        ch=$(iw dev "$STA" info 2>/dev/null | sed -n 's/.*channel \([0-9]\+\).*/\1/p')
        echo "STA 已自动连上 ${ssid:-?} ch${ch:-?} ⇒ 沿用当前上联，走 online"
        "$WM" online -
        exit $?
    fi
    sleep 1
done

echo "${WAIT}s 内未连上任何 WiFi ⇒ 走 field（AP 独占）"
"$WM" field
