#!/bin/bash
# ============================================================
# 120 主机（YSC / RK3588）无线双模管理
#
#   field   野外模式：STA(wlan0) 关闭并 down，AP(p2p0) 独占射频，
#                     固定自选信道。不依赖任何外部 WiFi 是否存在。
#   online  联网模式：AP 先停，STA 关联目标 WiFi 拿到确定信道，
#                     再把 AP 对齐到同一信道共存。
#   status  打印当前模式、两边信道、AP 客户端数
#   list    扫描并列出周边可用 WiFi
#
# 为什么必须双模互斥：
#   RTL8822CE 单射频，driver 上报 valid interface combinations 为
#       #{managed,P2P-client} <= 2, #{AP,P2P-GO} <= 1, total <= 2,
#       #channels <= 1
#   #channels <= 1 表示同一 phy 上所有并发接口只能共用一个信道。
#   AP 启动时 Beacon 的 DS Parameter Set 必须写入确切信道，
#   而 STA 未关联时射频处于扫描态、没有确定信道，start_ap 必然失败。
#   => 要 AP 稳，要么让 STA 锚定信道（online），要么让 STA 彻底退场（field）。
#
# 用法：
#   sudo ./wifi_mode.sh field
#   sudo ./wifi_mode.sh online [连接名或SSID]   默认 Tenda_FCFA20_5G
#   ./wifi_mode.sh status
#   ./wifi_mode.sh list
# ============================================================
set -u

AP_CON=myap50G
AP_IF=p2p0
STA_IF=wlan0
AP_IF_ALT=wlan0
DEFAULT_STA="Tenda_FCFA20_5G"
FIELD_CHAN="${FIELD_CHAN:-149}"     # 野外自选信道，可用环境变量覆盖
STATE_DIR=/var/lib/lite3-wifi
STATE_FILE="$STATE_DIR/mode"
LOG=/var/log/lite3-wifi-mode.log
TIMEOUT_AP=25
TIMEOUT_STA=30

mkdir -p "$STATE_DIR" 2>/dev/null

log() { echo "$(date '+%F %T') $*" | tee -a "$LOG" >&2; }
die() { log "FAIL: $*"; exit 1; }

need_root() {
    [ "$(id -u)" -eq 0 ] || die "需要 root：请用 sudo 运行"
}

# ---------- 状态探测 ----------
pick_ap_if() {
    if iw dev 2>/dev/null | grep -q "Interface $AP_IF"; then echo "$AP_IF"
    elif iw dev 2>/dev/null | grep -q "Interface $AP_IF_ALT"; then echo "$AP_IF_ALT"
    else echo ""
    fi
}
ap_channel() {
    local ch
    ch=$(iw dev "$1" info 2>/dev/null | sed -n 's/.*channel \([0-9]\+\).*/\1/p' | head -1)
    if [ -z "$ch" ]; then
        # 独占模式下 rtl88x2ce 不上报 AP 信道（iw 无 channel 行），
        # 回退读配置值，加 * 标注"来自配置而非实测"。
        ch=$(nmcli -g 802-11-wireless.channel con show "$AP_CON" 2>/dev/null)
        [ -n "$ch" ] && ch="${ch}*"
    fi
    echo "$ch"
}
sta_channel() { iw dev "$STA_IF" info 2>/dev/null | sed -n 's/.*channel \([0-9]\+\).*/\1/p' | head -1; }
ap_is_up() { iw dev "$1" info 2>/dev/null | grep -q 'type AP'; }
sta_is_linked() { iw dev "$STA_IF" link 2>/dev/null | grep -q '^Connected to'; }
sta_ssid() { iw dev "$STA_IF" link 2>/dev/null | sed -n 's/^[[:space:]]*SSID: //p' | head -1; }

wait_until() {   # wait_until <秒> <函数名> [参数...]
    local t=$1 fn=$2; shift 2
    local i
    for ((i = 0; i < t; i++)); do
        "$fn" "$@" && return 0
        sleep 1
    done
    return 1
}

# ---------- 模式：野外（AP 独占） ----------
mode_field() {
    need_root
    local apif; apif=$(pick_ap_if)
    [ -n "$apif" ] || die "找不到 AP 接口（$AP_IF / $AP_IF_ALT 都不存在），网卡可能未初始化"

    # 幂等快速路径：已经是野外模式（AP 在、wlan0 down、信道已是目标值）则不动，
    # 避免看门狗每分钟调用时把客户端踢掉。
    if ap_is_up "$apif" \
       && ! ip link show "$STA_IF" 2>/dev/null | grep -q 'state UP' \
       && [ "$(iw dev "$apif" info 2>/dev/null | sed -n 's/.*channel \([0-9]\+\).*/\1/p')" = "$FIELD_CHAN" -o -z "$(iw dev "$apif" info 2>/dev/null | sed -n 's/.*channel \([0-9]\+\).*/\1/p')" ]; then
        echo field > "$STATE_FILE"
        log "已是野外模式（AP $(ap_channel "$apif")，wlan0 已关闭），无需动作"
        return 0
    fi

    log "== 切换【野外模式】AP 独占射频，目标信道 $FIELD_CHAN =="

    # 1) 让 STA 彻底退场：断连接 -> NM 放手 -> 接口 down
    nmcli con down "$DEFAULT_STA"   >/dev/null 2>&1 || true
    nmcli con down id "$DEFAULT_STA" >/dev/null 2>&1 || true
    nmcli dev set "$STA_IF" managed no >/dev/null 2>&1 || true
    ip link set "$STA_IF" down        2>/dev/null || true
    sleep 2

    # 2) 确认 p2p0 没有被 wlan0 一起带走
    apif=$(pick_ap_if)
    if [ -z "$apif" ]; then
        log "!! wlan0 down 后 AP 接口消失，立即回滚"
        ip link set "$STA_IF" up 2>/dev/null || true
        nmcli dev set "$STA_IF" managed yes >/dev/null 2>&1 || true
        nmcli con up id "$DEFAULT_STA" >/dev/null 2>&1 || true
        die "该驱动不支持 AP 独占，野外模式不可用（已回滚）"
    fi
    log "p2p0 存活，wlan0 已退场，射频只剩 AP"

    # 3) 重建 AP，写死信道
    nmcli con down "$AP_CON" >/dev/null 2>&1 || true
    sleep 1
    nmcli radio wifi on
    iw reg set CN 2>/dev/null || true
    nmcli con modify "$AP_CON" 802-11-wireless.channel "$FIELD_CHAN" || die "修改信道失败"
    nmcli con up "$AP_CON" || die "AP 激活失败"

    wait_until "$TIMEOUT_AP" ap_is_up "$apif" \
        || die "AP 未在 ${TIMEOUT_AP}s 内进入 AP 模式（当前信道 $(ap_channel "$apif")）"

    echo field > "$STATE_FILE"
    log "野外模式就绪：SSID=$(nmcli -g 802-11-wireless.ssid con show "$AP_CON") 信道=$(ap_channel "$apif") 客户端=$(iw dev "$apif" station dump 2>/dev/null | grep -c '^Station')"
}

# ---------- 模式：联网（STA 锚定 + AP 共存） ----------
mode_online() {
    need_root
    local target="${1:-$DEFAULT_STA}"
    local apif; apif=$(pick_ap_if)
    [ -n "$apif" ] || die "找不到 AP 接口"

    # 幂等快速路径：STA 已关联 + AP 已在 AP 模式 + 两边信道一致 -> 无需动作。
    if sta_is_linked && ap_is_up "$apif"; then
        local c1 c2
        c1=$(sta_channel)
        c2=$(iw dev "$apif" info 2>/dev/null | sed -n 's/.*channel \([0-9]\+\).*/\1/p')
        if [ -n "$c1" ] && [ "$c1" = "$c2" ]; then
            echo online > "$STATE_FILE"
            log "已是联网模式（STA=$(sta_ssid)@$c1，AP@$c2），无需动作"
            return 0
        fi
    fi

    log "== 切换【联网模式】目标 WiFi: $target =="

    # target 为 "-" 表示沿用当前已关联的上联，不重新关联（开机场景用）
    local keep=0
    [ "$target" = "-" ] && keep=1

    # 1) 先停 AP，把射频让出来给 STA 扫描/关联
    nmcli con down "$AP_CON" >/dev/null 2>&1 || true
    sleep 2

    # 2) 唤醒 STA
    nmcli dev set "$STA_IF" managed yes >/dev/null 2>&1 || true
    ip link set "$STA_IF" up 2>/dev/null || true
    nmcli radio wifi on

    if [ "$keep" -eq 1 ]; then
        # 3k) 沿用当前上联：只确认它还连着
        if ! wait_until 10 sta_is_linked; then
            log "!! 要求沿用当前上联但 STA 未关联，回滚野外模式"
            mode_field
            die "沿用上联失败，已回退野外模式"
        fi
    else
        # 3) 关联目标网络（先按连接名，失败再按 SSID 新建）
        if ! nmcli con up id "$target" >/dev/null 2>&1; then
            log "连接名 '$target' 未就绪，尝试按 SSID 关联（需已保存密码）"
            nmcli dev wifi connect "$target" >/dev/null 2>&1 || true
        fi

        if ! wait_until "$TIMEOUT_STA" sta_is_linked; then
            log "!! STA 未能关联 $target，回滚到野外模式保证热点可用"
            mode_field
            die "联网失败，已回退野外模式"
        fi
    fi

    # 4) 等射频真正锁定信道（刚关联时可能仍在切换中）
    local ch=""
    local i
    for ((i = 0; i < 15; i++)); do
        ch=$(sta_channel)
        [ -n "$ch" ] && break
        sleep 1
    done
    [ -n "$ch" ] || die "STA 已关联但读不到信道，无法对齐 AP"

    log "STA 关联 $(sta_ssid) 锁定信道 $ch"

    # 5) AP 对齐到同一信道后再起
    nmcli con modify "$AP_CON" 802-11-wireless.channel "$ch" || die "修改 AP 信道失败"
    nmcli con up "$AP_CON" || die "AP 激活失败"

    wait_until "$TIMEOUT_AP" ap_is_up "$apif" \
        || die "AP 未在 ${TIMEOUT_AP}s 内起来（AP=$(ap_channel "$apif") STA=$ch）"

    echo online > "$STATE_FILE"
    log "联网模式就绪：STA=$(sta_ssid)@$ch  AP=$(ap_channel "$apif")  同信道共存"
}

# ---------- 查询 ----------
do_status() {
    local apif; apif=$(pick_ap_if)
    local mode; mode=$(cat "$STATE_FILE" 2>/dev/null || echo unknown)
    echo "模式        : $mode"
    if [ -z "$apif" ]; then
        echo "AP 接口     : 不存在（网卡可能未初始化，需 modprobe 8822ce）"
    else
        echo "AP 接口     : $apif  $(ap_is_up "$apif" && echo "type AP" || echo "非 AP 模式")"
        echo "AP 信道     : $(ap_channel "$apif")"
        echo "AP SSID     : $(nmcli -g 802-11-wireless.ssid con show "$AP_CON" 2>/dev/null)"
        echo "AP 客户端   : $(iw dev "$apif" station dump 2>/dev/null | grep -c '^Station')"
    fi
    echo "STA 状态    : $(sta_is_linked && echo "已连 $(sta_ssid)" || echo 未连接)"
    echo "STA 信道    : $(sta_channel)"
    if [ -n "$apif" ] && sta_is_linked; then
        [ "$(ap_channel "$apif")" = "$(sta_channel)" ] \
            && echo "信道一致性  : OK（同信道）" \
            || echo "信道一致性  : 不一致！AP=$(ap_channel "$apif") STA=$(sta_channel) —— 热点随时可能掉"
    fi
    echo
    case "$mode" in
        field)
            echo "说明        : 野外模式，AP 独占射频，不依赖任何外部 WiFi。"
            echo "              STA 已关闭 => 192.168.0.x 带外通道不可达，唯一入口是本热点。"
            echo "              切回联网    : sudo wifi_mode.sh online [SSID]"
            ;;
        online)
            echo "说明        : 联网模式，STA 锚定信道、AP 跟随同频共存。"
            echo "              切到野外    : sudo wifi_mode.sh field"
            ;;
        *)
            echo "说明        : 尚未记录模式（脚本接管前的原始状态）。"
            ;;
    esac
    echo "信道带 * 号表示驱动未上报实测值，取自连接配置（独占模式下的正常现象）。"
}

do_list() {
    echo "--- 周边 WiFi（* 为当前已连）---"
    nmcli -f IN-USE,SSID,CHAN,SIGNAL,SECURITY dev wifi list 2>/dev/null
    echo
    echo "--- 已保存的连接 ---"
    nmcli -f NAME,TYPE,DEVICE,AUTOCONNECT con show 2>/dev/null | grep -E 'NAME|wireless'
}

usage() {
    sed -n '3,20p' "$0" | sed 's/^# \{0,1\}//'
    exit 1
}

case "${1:-}" in
    field)  mode_field ;;
    online) shift; mode_online "${1:-}" ;;
    status) do_status ;;
    list)   do_list ;;
    *)      usage ;;
esac
