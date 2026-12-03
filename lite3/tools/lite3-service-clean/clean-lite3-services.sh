#!/usr/bin/env bash
# 卸载 Lite3 感知主机上的自研服务，默认预览。
#
#   sudo bash clean-lite3-services.sh
#   sudo bash clean-lite3-services.sh --list
#   sudo bash clean-lite3-services.sh --yes --services yolo,monitor
#   sudo bash clean-lite3-services.sh --yes --purge --services yolo,monitor
#
# 应用目录限 /home/test 和 /home/djw 中的指定部署路径。
# 默认归档到 /var/backups/lite3-service-clean。

set -uo pipefail
umask 077

STAMP=$(date +%Y%m%d-%H%M%S)
BACKUP_DIR=${BACKUP_DIR:-/var/backups/lite3-service-clean}
SERVICES=yolo,monitor,ai
UNIT_DIR=/etc/systemd/system
DO_IT=0
PURGE=0
LIST_ONLY=0
PORTS='8000|8002|8090|9090|5050|43900|43902'

units_for() {
  case "$1" in
    yolo)    printf '%s\n' lite3-yolo-console lite3-yolo-publish lite3-yolo-rosbridge lite3-rosbridge ;;
    monitor) printf '%s\n' lite3-monitor lite3-monitor2 lite3-ros-bridge lite3-ros-bridge2 ;;
    ai)      printf '%s\n' lite3-ai-detect lite3-ai-console ;;
  esac
}

dirs_for() {
  local root=$2
  case "$1" in
    yolo)    printf '%s\n' "$root/yolo8" ;;
    monitor) printf '%s\n' "$root/monitor" "$root/monitor2" ;;
    ai)      printf '%s\n' "$root/lite3-ai-detect" ;;
  esac
}

aux_for() {
  case "$1" in
    yolo) printf '%s\n' /etc/logrotate.d/lite3-yolo8 /etc/systemd/journald.conf.d/lite3-yolo8.conf ;;
    ai)   printf '%s\n' /etc/logrotate.d/lite3-ai-detect /usr/local/sbin/lite3-ai-console-helper /etc/sudoers.d/lite3-ai-console ;;
  esac
}

say() { printf '%s\n' "$*"; }
exists() { [[ -e $1 || -L $1 ]]; }

# 比较规范路径，目录及其父路径都必须处于清单指定位置。
safe_target() {
  local path=$1
  [[ $(realpath -e -- "$path") == "$path" ]] || return 1
  [[ ! -d $path ]] && return 0
  # rm 和 tar 的 --one-file-system 无法单靠设备号识别同盘的绑定挂载。
  awk -v path="$path" '
    $5 == path || index($5, path "/") == 1 { mounted = 1 }
    END { exit mounted }
  ' /proc/self/mountinfo
}

while (( $# )); do
  case "$1" in
    --yes|-y) DO_IT=1 ;;
    --purge|-p) PURGE=1 ;;
    --list|-l) LIST_ONLY=1 ;;
    --services)
      if (( $# < 2 )); then say "缺少 --services 参数"; exit 2; fi
      SERVICES=$2; shift ;;
    --services=*) SERVICES=${1#*=} ;;
    -h|--help) sed -n '2,10p' "$0"; exit 0 ;;
    *) say "未知参数：$1"; exit 2 ;;
  esac
  shift
done

if [[ ! $SERVICES =~ ^(yolo|monitor|ai)(,(yolo|monitor|ai))*$ ]]; then
  say "组件必须是 yolo、monitor、ai 中的一个或多个，用逗号分隔。"
  exit 2
fi
if [[ $(id -u) != 0 ]]; then say "请通过 sudo 运行。"; exit 2; fi

case "$BACKUP_DIR" in
  /*) ;;
  *) say "BACKUP_DIR 需要使用绝对路径。"; exit 2 ;;
esac
if [[ $BACKUP_DIR == /home/ysc || $BACKUP_DIR == /home/ysc/* ]]; then
  say "备份路径位于受保护的 /home/ysc。"
  exit 2
fi
BACKUP_DIR=$(realpath -m -- "$BACKUP_DIR") || exit 2
case "$BACKUP_DIR" in
  /home/test|/home/test/*|/home/djw|/home/djw/*) ;;
  /|/home|/home/*) say "备份路径超出允许范围：$BACKUP_DIR"; exit 2 ;;
esac

report_ports() {
  local ports
  ports=$(ss -ltn) || { say "无法读取监听端口。"; return 1; }
  ports=$(awk 'NR>1{print $4}' <<< "$ports" | grep -E ":($PORTS)$" || true)
  if [[ -n $ports ]]; then
    say "相关端口仍在监听："
    printf '%s\n' "$ports" | sort -u
  else
    say "相关端口无监听。"
  fi
}

clean_component() {
  local component=$1 unit file drop config work d
  local -a units=() files=() dirs=() djw_dirs=() archive=()

  say "[$component]"
  while IFS= read -r unit; do
    file="$UNIT_DIR/$unit.service"
    drop="$file.d"
    if ! exists "$file" && ! exists "$drop"; then continue; fi
    config=$(systemctl show "$unit.service" --no-pager \
      -p WorkingDirectory -p ExecStart -p ExecStartPre -p ExecStartPost \
      -p ExecStop -p ExecStopPost) || {
      say "  无法核对 $unit 的路径，跳过该组件。"
      return 1
    }
    work=$(sed -n 's/^WorkingDirectory=//p' <<< "$config")
    local resolved_work=""
    if [[ $work == /* ]]; then
      resolved_work=$(realpath -m -- "$work") || return 1
    fi
    if [[ $config == *"/home/ysc"* || $resolved_work == /home/ysc || $resolved_work == /home/ysc/* ]]; then
      say "  $unit 引用 /home/ysc，跳过该组件。"
      return 1
    fi
    if [[ $component == ai && $work != /home/test/lite3-ai-detect && $work != /home/djw/lite3-ai-detect ]]; then
      say "  无法确认 $unit 属于允许范围内的 Lite3 AI 部署，跳过该组件。"
      return 1
    fi
    if exists "$file"; then units+=("$unit"); files+=("$file"); fi
    if exists "$drop"; then files+=("$drop"); fi
    while IFS= read -r d; do
      if [[ $work == "$d" || $work == "$d/"* ]]; then djw_dirs+=("$d"); fi
    done < <(dirs_for "$component" /home/djw)
    say "  unit $unit.service"
  done < <(units_for "$component")

  while IFS= read -r d; do
    if exists "$d" && [[ " ${dirs[*]} " != *" $d "* ]]; then
      dirs+=("$d")
      say "  应用 $d"
    fi
  done < <(dirs_for "$component" /home/test; printf '%s\n' "${djw_dirs[@]}")

  if [[ $component != ai || ${#units[@]} -gt 0 ]]; then
    while IFS= read -r file; do
      if exists "$file"; then files+=("$file"); fi
    done < <(aux_for "$component")
  fi

  archive=("${files[@]}" "${dirs[@]}")
  if (( ${#archive[@]} == 0 )); then say "  无清理项。"; return 0; fi

  for file in "${archive[@]}"; do
    if ! safe_target "$file"; then
      say "  路径含链接、挂载或无法核实：$file。跳过该组件。"
      return 1
    fi
    if [[ -d $file && ( $BACKUP_DIR == "$file" || $BACKUP_DIR == "$file/"* ) ]]; then
      say "  备份目录与待处理目录重叠，跳过该组件。"
      return 1
    fi
    if (( ! LIST_ONLY )); then say "  归档 $file"; fi
  done
  if (( LIST_ONLY || ! DO_IT )); then return 0; fi

  local arc
  mkdir -p -- "$BACKUP_DIR" || return 1
  arc=$(mktemp "$BACKUP_DIR/$component-$STAMP-XXXXXXXX.tar.gz") || return 1
  if ! tar --one-file-system --exclude='.venv' --exclude='node_modules' --exclude='__pycache__' \
       -czf "$arc" -- "${archive[@]}"; then
    rm -f -- "$arc"
    say "  归档失败，跳过停止和删除操作。"
    return 1
  fi
  say "  已归档至 $arc"

  for unit in "${units[@]}"; do
    if ! systemctl stop "$unit.service" || ! systemctl disable "$unit.service"; then
      say "  $unit 停止或禁用失败，保留文件。"
      return 1
    fi
  done

  for file in "${files[@]}"; do
    if ! safe_target "$file" || ! rm -rf --one-file-system -- "$file" || exists "$file"; then
      say "  删除失败：$file"
      return 1
    fi
  done
  if (( PURGE )); then
    for d in "${dirs[@]}"; do
      if ! safe_target "$d" || ! rm -rf --one-file-system -- "$d" || exists "$d"; then
        say "  应用目录删除失败：$d"
        return 1
      fi
    done
  fi
  for unit in "${units[@]}"; do systemctl reset-failed "$unit.service" 2>/dev/null || true; done
}

say "目标组件：$SERVICES"
if (( ! LIST_ONLY )); then
  if (( DO_IT )); then say "执行清理。"; else say "预览清理。"; fi
  say "备份目录：$BACKUP_DIR"
  if (( PURGE )); then say "应用目录：归档后删除。"; else say "应用目录：保留。"; fi
fi

failed=0
for component in yolo monitor ai; do
  case ",$SERVICES," in
    *",$component,"*) clean_component "$component" || failed=1 ;;
  esac
done

if (( DO_IT && ! LIST_ONLY )); then
  systemctl daemon-reload || failed=1
  report_ports || failed=1
elif (( ! LIST_ONLY && ! failed )); then
  flags=(--yes)
  if (( PURGE )); then flags+=(--purge); fi
  printf '确认后可执行：'
  printf ' %q' sudo bash "$0" "${flags[@]}" --services "$SERVICES"
  printf '\n'
elif (( LIST_ONLY )); then
  report_ports || failed=1
fi
exit "$failed"
