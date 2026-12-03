#!/bin/bash
# ============================================================
# 120 主机 无线巡检 & 自愈 v2（模式感知）
#
# ── v1 的致命缺陷 ──────────────────────────────────────────
# v1 把 "STA 未连接" 一律判为异常，于是：
#   * 野外模式（AP 独占，STA 本就该关）下，每分钟执行一次
#     `nmcli con up myap50G` —— 重建 AP 会踢掉全部客户端；
#     再执行 `nmcli con up Tenda_FCFA20_5G` —— 把 wlan0 重新唤醒，
#     直接摧毁野外模式。然后报 SOFT_RECOVERY_FAILED。
#   * 实测证据 2026-11-20 15:22~15:25：
#       15:22:00 [持续异常 219s] ap=AP_UP sta_connected=0
#       15:22:00 SOFT_RECOVERY_FAILED
#       15:23:00 SOFT_RECOVERY_FAILED
#       15:24:00 SOFT_RECOVERY_FAILED
#       15:25:00 SOFT_RECOVERY_FAILED
#     同期 AP 客户端数在 0/1/2 之间反复跳变 = 每次自愈都踢人。
#   * 这解释了"连上 WiFi 热点就恢复"的假象：不是 WiFi 治好了热点，
#     而是 sta_connected=1 之后看门狗不再动手。
#
# ── v2 的判定 ─────────────────────────────────────────────
#   field   : AP 在 type AP 即健康；STA 关闭是正常态，不干预
#   online  : AP 在线 且 STA 已关联 才算健康
#   unknown : 保守判定（AP 在线即健康），只记录不折腾
#
# ── 自愈分级（只做必要动作，绝不无故重建 AP）─────────────
#   L1 设备消失(p2p0 不在) -> modprobe -r 8822ce && modprobe 8822ce
#   L2 AP 不在 AP 模式      -> wifi_mode.sh <mode> 重建（含信道对齐）
#   L3 online 下 STA 掉线   -> wifi_mode.sh online 重新对齐
# ============================================================

LOGDIR=/var/log/wifi_watchdog
mkdir -p "$LOGDIR"
LOG="$LOGDIR/wifi_watch.log"
TS=$(date '+%F %T')
NOW=$(date +%s)

RETENTION_DAYS=7
INCIDENT_COOLDOWN=300
MAX_DIR_MB=50
LOG_ROTATE_BYTES=10485760

AP_IF=p2p0
STA_IF=wlan0
AP_CON=myap50G
STA_CON=Tenda_FCFA20_5G
STATE_FILE=/var/lib/lite3-wifi/mode
UPLINK_FILE=/var/lib/lite3-wifi/uplink-uuid
LOCK_FILE=/run/lock/lite3-wifi.lock
WM=/usr/local/sbin/wifi_mode.sh
DRV_MOD=8822ce

exec 9>>"$LOCK_FILE" || exit 1
flock -n 9 || exit 0
MODE=$(cat "$STATE_FILE" 2>/dev/null || echo unknown)
UPLINK_UUID=$(cat "$UPLINK_FILE" 2>/dev/null)
RECOVERY=(online "$STA_CON")
if [[ $UPLINK_UUID =~ ^[[:xdigit:]-]{36}$ ]] &&
   nmcli -g connection.uuid con show uuid "$UPLINK_UUID" >/dev/null 2>&1; then
    RECOVERY=(_online-uuid "$UPLINK_UUID")
fi

# ---------- 日志体积保护（定义在前，健康分支提前退出时也要跑）----------
rotate_logs() {
    if [ -f "$LOG" ] && [ "$(stat -c %s "$LOG" 2>/dev/null)" -gt "$LOG_ROTATE_BYTES" ]; then
        STAMP=$(date '+%Y%m%d_%H%M%S')
        mv "$LOG" "$LOG.$STAMP"
        gzip -f "$LOG.$STAMP" 2>/dev/null
    fi
    find "$LOGDIR" -type f -name '*.gz' -mtime +"$RETENTION_DAYS" -delete 2>/dev/null
    DIR_KB=$(du -sk "$LOGDIR" 2>/dev/null | awk '{print $1}')
    MAX_KB=$(( MAX_DIR_MB * 1024 ))
    if [ "${DIR_KB:-0}" -gt "$MAX_KB" ]; then
        for f in $(ls -1tr "$LOGDIR"/incident_* 2>/dev/null); do
            [ -f "$f" ] || continue
            rm -f "$f"
            DIR_KB=$(du -sk "$LOGDIR" 2>/dev/null | awk '{print $1}')
            [ "${DIR_KB:-0}" -le "$MAX_KB" ] && break
        done
        logger -t wifi_watchdog "LOGDIR 超过 ${MAX_DIR_MB}MB，已清理最旧 incident"
    fi
}

# ---------- 状态采集 ----------
ap_exists=0
iw dev 2>/dev/null | grep -q "Interface $AP_IF" && ap_exists=1
ap_type=$(iw dev "$AP_IF" info 2>/dev/null | sed -n 's/.*type \([A-Za-z]*\).*/\1/p' | head -1)
ap_chan=$(iw dev "$AP_IF" info 2>/dev/null | sed -n 's/.*channel \([0-9]\+\).*/\1/p' | head -1)
ap_sta_num=$(iw dev "$AP_IF" station dump 2>/dev/null | grep -c '^Station')
sta_link=$(iw dev "$STA_IF" link 2>/dev/null | grep -c '^Connected to')
sta_chan=$(iw dev "$STA_IF" info 2>/dev/null | sed -n 's/.*channel \([0-9]\+\).*/\1/p' | head -1)

echo "$TS mode=$MODE ap=${ap_type:-MISSING} ${ap_chan:+ch$ap_chan} ap_clients=$ap_sta_num sta_connected=$sta_link \
${sta_chan:+sta_ch$sta_chan} \
mem_avail=$(awk '/MemAvailable/{printf "%dMiB",$2/1024}' /proc/meminfo) \
load=$(cut -d' ' -f1 /proc/loadavg) \
temp=$(cat /sys/class/thermal/thermal_zone0/temp 2>/dev/null)" >> "$LOG"

# ---------- 健康判定 ----------
healthy=1
reason=""

if [ "$ap_exists" -eq 0 ]; then
    healthy=0; reason="AP_DEVICE_MISSING"
elif [ "$ap_type" != "AP" ]; then
    healthy=0; reason="AP_NOT_IN_AP_MODE(type=${ap_type:-none})"
elif [ "$MODE" = "online" ] && [ "$sta_link" -eq 0 ]; then
    healthy=0; reason="STA_DISCONNECTED(online模式要求上联)"
fi

if [ "$healthy" -eq 1 ]; then
    rotate_logs
    exit 0
fi

# ---------- 抓证（节流）----------
LAST_INC=$(ls -1t "$LOGDIR"/incident_*.log 2>/dev/null | head -1)
if [ -n "$LAST_INC" ] && [ -f "$LAST_INC" ]; then
    LAST_AGE=$(( NOW - $(stat -c %Y "$LAST_INC") ))
else
    LAST_AGE=$INCIDENT_COOLDOWN
fi

if [ "$LAST_AGE" -ge "$INCIDENT_COOLDOWN" ]; then
    INC="$LOGDIR/incident_$(date '+%Y%m%d_%H%M%S').log"
    {
        echo "===== 无线异常事件 $TS  reason=$reason ====="
        echo "mode=$MODE ap_exists=$ap_exists ap_type=${ap_type:-none} ap_chan=${ap_chan:-NA} \
ap_clients=$ap_sta_num sta_connected=$sta_link sta_chan=${sta_chan:-NA}"
        echo "--- iw dev ---";              iw dev
        echo "--- iw link ---";             iw dev "$STA_IF" link
        echo "--- nmcli dev ---";           nmcli -t -f DEVICE,TYPE,STATE,CONNECTION dev status
        echo "--- dmesg 无线相关 ---"
        dmesg 2>/dev/null | grep -iE "RTW|HALMAC|8822ce|wlan0|p2p0|efuse|pcie|AER" | tail -30
        echo "--- journal 无线相关 ---"
        journalctl --since "10 min ago" --no-pager 2>/dev/null \
            | grep -iE "wpa_supplicant|NetworkManager|dnsmasq|CHANNEL-SWITCH|start AP" | tail -30
        echo "--- 资源 ---";                free -h; uptime
    } >> "$INC" 2>&1
    logger -t wifi_watchdog "WIFI_INCIDENT[$reason] $INC"
    TARGET="$INC"
else
    TARGET="$LAST_INC"
    echo "$TS [持续异常 ${LAST_AGE}s] reason=$reason (节流中)" >> "$TARGET"
fi

# ---------- 自愈 ----------
if [ "$ap_exists" -eq 0 ]; then
    echo "$TS HEAL_L1 驱动重载 $DRV_MOD" >> "$TARGET"
    logger -t wifi_watchdog "HEAL_L1 重载驱动 $DRV_MOD"
    modprobe -r "$DRV_MOD" 2>/dev/null
    sleep 3
    modprobe "$DRV_MOD" 2>/dev/null
    sleep 10
fi

if [ -x "$WM" ]; then
    case "$MODE" in
        field)  echo "$TS HEAL_L2 重建野外模式" >> "$TARGET"
                "$WM" field  >>"$TARGET" 2>&1 ;;
        online) echo "$TS HEAL_L2/L3 重建联网模式" >> "$TARGET"
                "$WM" "${RECOVERY[@]}" >>"$TARGET" 2>&1 ;;
        *)      echo "$TS HEAL 未知模式，按 online 保守重建" >> "$TARGET"
                "$WM" "${RECOVERY[@]}" >>"$TARGET" 2>&1 ;;
    esac
else
    # 兜底：wifi_mode.sh 不存在时退回 v1 的简单拉起
    echo "$TS HEAL_FALLBACK nmcli con up" >> "$TARGET"
    nmcli con up "$AP_CON"  >/dev/null 2>&1
    if [ "$MODE" = "online" ]; then
        if [[ ${RECOVERY[0]} == _online-uuid ]]; then
            nmcli con up uuid "$UPLINK_UUID" >/dev/null 2>&1
        else
            nmcli con up "$STA_CON" >/dev/null 2>&1
        fi
    fi
    sleep 10
fi

# ---------- 复检 ----------
ap_type2=$(iw dev "$AP_IF" info 2>/dev/null | sed -n 's/.*type \([A-Za-z]*\).*/\1/p' | head -1)
sta_link2=$(iw dev "$STA_IF" link 2>/dev/null | grep -c '^Connected to')

ok=1
[ "$ap_type2" = "AP" ] || ok=0
[ "$MODE" = "online" ] && [ "$sta_link2" -eq 0 ] && ok=0

if [ "$ok" -eq 1 ]; then
    echo "$TS HEAL_OK ap=$ap_type2 sta=$sta_link2" >> "$TARGET"
    logger -t wifi_watchdog "HEAL_OK mode=$MODE ap=$ap_type2 sta=$sta_link2"
else
    echo "$TS HEAL_FAILED ap=${ap_type2:-none} sta=$sta_link2 需人工干预" >> "$TARGET"
    logger -t wifi_watchdog "HEAL_FAILED mode=$MODE ap=${ap_type2:-none} sta=$sta_link2"
fi

# ---------- 体积保护 ----------
rotate_logs
