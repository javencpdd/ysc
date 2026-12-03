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
#   sudo ./wifi_mode.sh            打开交互菜单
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
UPLINK_FILE="$STATE_DIR/uplink-uuid"
LOCK_FILE=/run/lock/lite3-wifi.lock
RUN_DIR=/run/lite3-wifi
NM_PROFILE_DIR=/etc/NetworkManager/system-connections
SCAN_FILE="$RUN_DIR/scan"
CHECK_FILE="$RUN_DIR/last-check"
SCAN_MAX_AGE=300
WATCHDOG_TIMER=wifi-watchdog.timer
LOG=/var/log/lite3-wifi-mode.log
TIMEOUT_AP=25
TIMEOUT_STA=30

log() { echo "$(date '+%F %T') $*" | tee -a "$LOG" >&2; }
die() { log "FAIL: $*"; exit 1; }

need_root() {
    if [ "$(id -u)" -ne 0 ]; then
        echo "需要 root，请用 sudo 运行。" >&2
        exit 1
    fi
}

lock_network() {
    need_root
    [[ $FIELD_CHAN =~ ^[1-9][0-9]{0,2}$ ]] || die "FIELD_CHAN 必须是有效信道号"
    # 看门狗调用本脚本时继承同一个锁，避免扫描中途触发自愈。
    [[ /proc/$$/fd/9 -ef "$LOCK_FILE" ]] || exec 9>>"$LOCK_FILE"
    flock -n 9 || die "另一项 Wi-Fi 操作正在运行，请稍后再试"
    mkdir -p "$STATE_DIR" || die "无法创建状态目录"
}

prepare_runtime() {
    install -d -m 700 "$RUN_DIR" || die "无法创建 Wi-Fi 运行目录"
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
sta_bssid() { iw dev "$STA_IF" link 2>/dev/null | awk '/^Connected to/ { print tolower($3); exit }'; }
sta_uuid() { nmcli -g GENERAL.CON-UUID device show "$STA_IF" 2>/dev/null; }
sta_is_up() { ip -o link show dev "$STA_IF" | grep -Eq '<([^>]*,)?UP(,|>)'; }

prepare_sta() {
    nmcli dev set "$STA_IF" autoconnect no >/dev/null &&
        nmcli dev set "$STA_IF" managed yes >/dev/null &&
        ip link set "$STA_IF" up &&
        nmcli radio wifi on
}

selected_ap_visible() {
    local seen
    seen=$(nmcli -w 20 -t -e no -f BSSID device wifi list ifname "$STA_IF" \
        bssid "$1" --rescan yes) && [[ -n $seen ]]
}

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
    local current_channel
    current_channel=$(ap_channel "$apif")
    if ap_is_up "$apif" && ! sta_is_up \
       && [[ $current_channel == "$FIELD_CHAN" || $current_channel == "$FIELD_CHAN*" ]]; then
        echo field > "$STATE_FILE"
        log "已是野外模式（AP $(ap_channel "$apif")，wlan0 已关闭），无需动作"
        return 0
    fi

    log "== 切换【野外模式】AP 独占射频，目标信道 $FIELD_CHAN =="

    # 1) 让 STA 彻底退场：断连接 -> NM 放手 -> 接口 down
    nmcli dev set "$STA_IF" autoconnect no >/dev/null 2>&1 || true
    nmcli dev disconnect "$STA_IF" >/dev/null 2>&1 || true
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
    local band=a
    (( FIELD_CHAN <= 14 )) && band=bg
    nmcli con modify "$AP_CON" 802-11-wireless.band "$band" \
        802-11-wireless.channel "$FIELD_CHAN" || die "修改热点频段或信道失败"
    nmcli -w "$TIMEOUT_AP" con up "$AP_CON" || die "AP 激活失败"

    wait_until "$TIMEOUT_AP" ap_is_up "$apif" \
        || die "AP 未在 ${TIMEOUT_AP}s 内进入 AP 模式（当前信道 $(ap_channel "$apif")）"

    echo field > "$STATE_FILE"
    log "野外模式就绪：SSID=$(nmcli -g 802-11-wireless.ssid con show "$AP_CON") 信道=$(ap_channel "$apif") 客户端=$(iw dev "$apif" station dump 2>/dev/null | grep -c '^Station')"
}

# ---------- 模式：联网（STA 锚定 + AP 共存） ----------
online_failed() {
    log "$*，尝试恢复野外热点"
    mode_field
    die "$*，已恢复野外热点"
}

remember_uplink() {
    local uuid tmp
    uuid=$(sta_uuid)
    [[ $uuid =~ ^[[:xdigit:]-]{36}$ ]] || return 0
    tmp=$(mktemp "$STATE_DIR/uplink.XXXXXX") || return 1
    if ! printf '%s\n' "$uuid" > "$tmp" || ! mv -f "$tmp" "$UPLINK_FILE"; then
        rm -f "$tmp"
        return 1
    fi
}

mode_online() {
    need_root
    local target="${1:-$DEFAULT_STA}" uuid="${2:-}" bssid="${3:-}"
    local apif; apif=$(pick_ap_if)
    [[ -n $apif && $apif != "$STA_IF" ]] || die "热点与上联并发需要独立的 AP 和 STA 接口"

    if [[ $target != - && -z $uuid ]]; then
        uuid=$(nmcli -g connection.uuid con show id "$target" 2>/dev/null) || uuid=
    fi

    local ch="" i
    if sta_is_linked && ap_is_up "$apif"; then
        ch=$(sta_channel)
        if [[ -n $ch && $(ap_channel "$apif") == "$ch" ]] &&
           [[ $target == - || ( -n $uuid && $(sta_uuid) == "$uuid" ) ]] &&
           [[ -z $bssid || $(sta_bssid) == "${bssid,,}" ]]; then
            remember_uplink || log "无法保存上联配置，影响看门狗重连"
            echo online > "$STATE_FILE"
            log "已是联网模式（STA=$(sta_ssid)@$ch，AP@$ch）"
            return 0
        fi
    fi

    nmcli -w 10 con down "$AP_CON" >/dev/null 2>&1 || true
    sleep 2
    if [[ $target != - ]]; then
        prepare_sta || { online_failed "无法启用 $STA_IF"; return 1; }
        local -a ap=()
        if [[ -n $bssid ]]; then
            # 从单热点切回时，wlan0 刚启用，NetworkManager 可能还没有该 BSSID。
            selected_ap_visible "$bssid" || selected_ap_visible "$bssid" ||
                { online_failed "所选接入点已不可见，请重新扫描"; return 1; }
            ap=(ap "$bssid")
        fi
        if [[ -n $uuid ]]; then
            nmcli -w "$TIMEOUT_STA" con up uuid "$uuid" ifname "$STA_IF" "${ap[@]}" ||
                { online_failed "所选 Wi-Fi 连接失败，请检查密码和信号"; return 1; }
        else
            nmcli -w "$TIMEOUT_STA" dev wifi connect "$target" ifname "$STA_IF" ||
                { online_failed "无法按 SSID 连接 $target"; return 1; }
        fi
    fi

    wait_until 10 sta_is_linked || { online_failed "STA 未关联"; return 1; }
    ch=""
    for ((i = 0; i < 15; i++)); do
        ch=$(sta_channel)
        [[ -z $ch ]] || break
        sleep 1
    done
    [[ $ch =~ ^[0-9]+$ ]] || { online_failed "STA 已关联但读不到信道"; return 1; }

    local band=a
    (( ch <= 14 )) && band=bg
    nmcli con modify "$AP_CON" 802-11-wireless.band "$band" 802-11-wireless.channel "$ch" &&
        nmcli -w "$TIMEOUT_AP" con up "$AP_CON" &&
        wait_until "$TIMEOUT_AP" ap_is_up "$apif" ||
        { online_failed "同信道热点恢复失败"; return 1; }

    nmcli dev set "$STA_IF" autoconnect yes >/dev/null ||
        log "无法恢复 $STA_IF 的自动连接"
    remember_uplink || log "无法保存上联配置，影响看门狗重连"
    echo online > "$STATE_FILE"
    log "联网模式就绪：STA=$(sta_ssid)@$ch  AP=$(ap_channel "$apif")"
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

# ---------- 交互菜单 ----------
scan_on_sta() {
    LC_ALL=C nmcli -w 20 -t -e yes -f SIGNAL,CHAN,SECURITY,BSSID,SSID \
        device wifi list ifname "$STA_IF" --rescan yes
}

publish_scan() {
    printf '%s\n' "$1" > "$SCAN_FILE.tmp" && mv -f "$SCAN_FILE.tmp" "$SCAN_FILE"
}

scan_networks() {
    prepare_runtime
    local scan rc=0 restore_online=0 apif old_channel
    local FIELD_CHAN="$FIELD_CHAN"
    if sta_is_linked; then
        if scan=$(scan_on_sta) && [[ -n $scan ]]; then
            publish_scan "$scan"
            return
        fi
        restore_online=1
    else
        apif=$(pick_ap_if)
        old_channel=$(ap_channel "$apif")
        old_channel=${old_channel%\*}
        [[ ! $old_channel =~ ^[1-9][0-9]{0,2}$ ]] || FIELD_CHAN="$old_channel"
    fi

    # 在单热点模式下释放射频，再在恢复热点前抓取扫描结果。
    nmcli -w 10 con down "$AP_CON" >/dev/null 2>&1 || true
    sleep 2
    if prepare_sta; then
        scan=$(scan_on_sta) || rc=$?
    else
        rc=1
    fi

    if (( restore_online )) && sta_is_linked; then
        mode_online -
    else
        mode_field
    fi
    (( rc == 0 )) || die "扫描失败，已恢复热点"
    publish_scan "$scan"
}

scan_is_fresh() {
    [[ -f $SCAN_FILE ]] || return 1
    local scanned_at
    scanned_at=$(stat -c %Y "$SCAN_FILE") || return 1
    (( $(date +%s) - scanned_at < SCAN_MAX_AGE ))
}

start_menu_job() {
    local unit=$1 self
    shift
    self=$(readlink -f "${BASH_SOURCE[0]}") || return 1
    systemd-run --quiet --wait --collect --service-type=exec --unit="$unit" \
        --setenv="FIELD_CHAN=$FIELD_CHAN" /bin/bash "$self" "$@"
}

refresh_scan() {
    printf '\n正在扫描 Wi-Fi。热点可能短暂断开，恢复后重新 SSH，进菜单选 2 即可继续。\n'
    if ! start_menu_job lite3-wifi-scan _scan; then
        echo "扫描任务未完成。可查看 journalctl -u lite3-wifi-scan -n 30。"
        return 1
    fi
}

saved_profile() {
    local ssid=$1 band=$2 bssid=$3 key_mgmt=$4 uuid type preferred first=''
    local -a settings
    preferred=$(cat "$UPLINK_FILE" 2>/dev/null)
    while IFS=: read -r uuid type; do
        [[ $type == wifi || $type == 802-11-wireless ]] || continue
        mapfile -t settings < <(nmcli -e no -g 802-11-wireless.mode,802-11-wireless.ssid,802-11-wireless.band,802-11-wireless.bssid,802-11-wireless-security.key-mgmt con show uuid "$uuid" 2>/dev/null)
        [[ ${settings[0]:-} == infrastructure || -z ${settings[0]:-} ]] || continue
        [[ ${settings[1]:-} == "$ssid" ]] || continue
        [[ -z ${settings[2]:-} || ${settings[2]} == "$band" ]] || continue
        [[ -z ${settings[3]:-} || ${settings[3],,} == "${bssid,,}" ]] || continue
        case "$key_mgmt" in
            open) [[ -z ${settings[4]:-} ]] || continue ;;
            wpa-psk|sae) [[ ${settings[4]:-} == "$key_mgmt" ]] || continue ;;
        esac
        if [[ $uuid == "$preferred" ]]; then
            printf '%s\n' "$uuid"
            return
        fi
        [[ -n $first ]] || first=$uuid
    done < <(nmcli -t -e no -f UUID,TYPE con show)
    printf '%s\n' "$first"
}

keyfile_string() {
    local value=$1
    value=${value//\\/\\\\}
    value=${value// /\\s}
    value=${value//$'\t'/\\t}
    value=${value//$'\r'/\\r}
    printf '%s' "$value"
}

write_profile() {
    local request=$1 uuid=$2 ssid=$3 band=$4 key_mgmt=$5 password=$6
    local -a bytes
    read -r -a bytes <<< "$(printf '%s' "$ssid" | od -An -v -w32 -tu1)"
    (
        umask 077
        {
            printf '[connection]\nid=Lite3 Wi-Fi %s\nuuid=%s\ntype=wifi\ninterface-name=%s\nautoconnect=false\n' \
                "$(keyfile_string "$ssid")" "$uuid" "$STA_IF"
            printf '\n[wifi]\nmode=infrastructure\nband=%s\nssid=' "$band"
            printf '%s;' "${bytes[@]}"
            printf '\n'
            if [[ $key_mgmt != open ]]; then
                printf '\n[wifi-security]\nkey-mgmt=%s\npsk=%s\n' \
                    "$key_mgmt" "$(keyfile_string "$password")"
            fi
            printf '\n[ipv4]\nmethod=auto\n\n[ipv6]\nmethod=auto\n'
        } > "$request"
    )
}

test_uplink() {
    printf '%s | Wi-Fi %q\n' "$(date '+%F %T')" "$(sta_ssid)"
    if ! sta_is_linked; then
        echo "wlan0 未连接，无法测试外网。"
        return 1
    fi
    # 老版 iputils 在 -c 与 -w 一起使用时可能提前退出。
    if timeout 15s ping -4 -n -I "$STA_IF" -c 3 -W 2 baidu.com; then
        echo "公网测试通过。"
    else
        echo "Wi-Fi 已关联，但 baidu.com 的 DNS 解析或 ping 未通过。"
        return 1
    fi
}

record_uplink_test() {
    test_uplink | tee "$CHECK_FILE"
    return "${PIPESTATUS[0]}"
}

connect_selected() (
    # 用独立服务激活配置，SSH 掉线时也能重建热点并清理临时密码文件。
    request=${1:-}
    uuid=$2
    bssid=$3
    kept=0
    profile=''
    cleanup_connection() {
        if [[ -n $profile ]] && (( ! kept )); then
            nmcli con delete uuid "$uuid" >/dev/null 2>&1 || true
            rm -f "$profile"
        fi
        [[ -z $request ]] || rm -f "$request"
    }
    trap cleanup_connection EXIT
    lock_network
    prepare_runtime

    if [[ -n $request ]]; then
        profile="$NM_PROFILE_DIR/lite3-$uuid.nmconnection"
        install -m 600 "$request" "$profile" &&
            nmcli con load "$profile" >/dev/null 2>&1 || die "无法载入新的 Wi-Fi 配置"
        rm -f "$request"
    fi

    rm -f "$CHECK_FILE"
    mode_online "" "$uuid" "$bssid"
    kept=1
    if [[ -n $profile ]]; then
        nmcli con modify uuid "$uuid" connection.autoconnect yes ||
            log "无法启用新 Wi-Fi 配置的自动连接"
    fi
    systemctl start "$WATCHDOG_TIMER" || log "联网成功，但看门狗定时器未启动"
    record_uplink_test || true
)

choose_network() {
    local signal channel security bssid ssid saved band key_mgmt password request choice own_bssid i uuid
    own_bssid=$(iw dev "$AP_IF" info 2>/dev/null | awk '$1 == "addr" { print tolower($2); exit }')
    local -a names macs channels securities
    while true; do
        scan_is_fresh || refresh_scan || return 1
        names=() macs=() channels=() securities=()
        printf '\n扫描时间 %s，输入 r 可刷新。\n' "$(date -r "$SCAN_FILE" '+%F %T')"
        printf '\n%3s  %5s  %5s  %-15s  %s\n' ID 信号 信道 加密 Wi-Fi
        # nmcli 用反斜杠转义冒号和反斜杠，因此此处由 read 解析转义。
        while IFS=: read signal channel security bssid ssid; do
            [[ -n $ssid && $ssid != -- && $ssid != *[[:cntrl:]]* ]] || continue
            [[ $signal =~ ^[0-9]{1,3}$ && $channel =~ ^[1-9][0-9]{0,2}$ ]] || continue
            [[ $bssid =~ ^([[:xdigit:]]{2}:){5}[[:xdigit:]]{2}$ && ${bssid,,} != "$own_bssid" ]] || continue
            names+=("$ssid")
            macs+=("$bssid")
            channels+=("$channel")
            securities+=("$security")
            printf '%3s  %4s%%  %5s  %-15s  %q  [%s]\n' "${#names[@]}" "$signal" "$channel" \
                "${security:---}" "$ssid" "$bssid"
        done < <(sort -t: -k1,1nr "$SCAN_FILE")
        (( ${#names[@]} )) || echo "本次扫描未发现可显示的 Wi-Fi。"
        read -r -p "输入 Wi-Fi ID，或输入 r 重新扫描、0 返回：" choice || return 0
        case "$choice" in
            0) return 0 ;;
            r|R) refresh_scan || return 1; continue ;;
        esac
        if [[ ! $choice =~ ^[1-9][0-9]{0,5}$ ]] || (( choice > ${#names[@]} )); then
            echo "请输入列表中的 ID。"
            continue
        fi

        i=$((choice - 1))
        ssid=${names[i]} bssid=${macs[i]} security=${securities[i]}
        band=a
        (( channels[i] <= 14 )) && band=bg
        case "$security" in
            ''|--) key_mgmt=open ;;
            *802.1X*) key_mgmt=existing ;;
            *WPA2*|*WPA1*) key_mgmt=wpa-psk ;;
            *WPA3*) key_mgmt=sae ;;
            *) key_mgmt=existing ;;
        esac
        saved=$(saved_profile "$ssid" "$band" "$bssid" "$key_mgmt")
        printf '已选 %q（信道 %s）。\n' "$ssid" "${channels[i]}"
        password=''
        case "$key_mgmt" in
            open) ;;
            existing)
                if [[ -z $saved ]]; then
                    echo "这个加密类型需要先在 NetworkManager 中配置。"
                    continue
                fi
                ;;
            *)
                if [[ -n $saved ]]; then
                    printf '输入 Wi-Fi 密码（留空使用已保存密码）：'
                else
                    printf '输入 Wi-Fi 密码（留空返回列表）：'
                fi
                read -rs password || return 0
                printf '\n'
                [[ -n $password || -n $saved ]] || continue
                ;;
        esac

        read -r -p "开始连接？热点可能短暂断开 [y/N]：" choice || return 0
        [[ $choice == [yY] ]] || continue
        request=''
        uuid=$saved
        if [[ -z $saved || -n $password ]]; then
            read -r uuid < /proc/sys/kernel/random/uuid || return 1
            request=$(mktemp "$RUN_DIR/request.XXXXXXXX") || return 1
            if ! write_profile "$request" "$uuid" "$ssid" "$band" "$key_mgmt" "$password"; then
                rm -f "$request"
                return 1
            fi
        fi
        unset password
        echo "切换任务将独立运行。重新连接后打开菜单即可看到公网测试结果。"
        if ! start_menu_job lite3-wifi-connect _connect "$request" "$uuid" "$bssid"; then
            [[ -z $request ]] || rm -f "$request"
            echo "连接任务未完成。可查看 journalctl -u lite3-wifi-connect -n 30。"
        fi
        return 0
    done
}

menu() {
    need_root
    [[ -t 0 ]] || { echo "交互菜单需要终端，请在 SSH 终端运行或使用 ssh -t。" >&2; return 1; }
    prepare_runtime
    local choice
    while true; do
        printf '\nLite3 Wi-Fi\n'
        do_status
        if systemctl is-active --quiet "$WATCHDOG_TIMER"; then
            echo "看门狗      : 已运行"
        else
            echo "看门狗      : 未运行"
        fi
        if [[ -s $CHECK_FILE ]]; then
            printf '\n上次联网测试\n'
            cat "$CHECK_FILE"
        fi
        printf '\n1  单热点（field）\n2  热点 + Wi-Fi（online，启动看门狗）\n3  测试当前 Wi-Fi\n0  退出\n'
        read -r -p "请选择：" choice || return 0
        case "$choice" in
            1)
                read -r -p "切换为单热点？热点可能短暂断开 [y/N]：" choice || return 0
                if [[ $choice == [yY] ]]; then
                    start_menu_job lite3-wifi-field field ||
                        echo "切换未完成。可查看 journalctl -u lite3-wifi-field -n 30。"
                fi ;;
            2) choose_network ;;
            3) record_uplink_test ;;
            0) return 0 ;;
            *) echo "请输入 0、1、2 或 3。" ;;
        esac
    done
}

usage() {
    printf '用法：%s [menu | field | online [连接名或SSID] | status | list]\n' "$0" >&2
    exit 1
}

case "${1:-menu}" in
    menu) menu ;;
    field) lock_network; mode_field ;;
    online) lock_network; mode_online "${2:-}" ;;
    status) do_status ;;
    list) do_list ;;
    _online-uuid) lock_network; mode_online "" "$2" ;;
    _scan) lock_network; scan_networks ;;
    _connect) connect_selected "${@:2}" ;;
    *) usage ;;
esac
