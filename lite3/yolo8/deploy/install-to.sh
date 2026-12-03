#!/usr/bin/env bash
# install-to.sh — 把 YOLOv8 部署到指定目录
#
# 用法：
#   bash deploy/install-to.sh /home/djw/yolo8 ysc --install         # 首次部署，一次复制并安装单元
#   bash deploy/install-to.sh /home/djw/yolo8 ysc                  # 只更新代码和模板
#   bash deploy/install-to.sh /home/djw/yolo8 ysc --install --yes   # 跳过确认
#
# 做的事：复制 src/console/deploy/config/model/note → 目标目录，把单元与脚本里写死的
# /home/test/yolo8、User=ysc、HOME=/home/ysc 改写成目标值，建 logs/pic/model/exports。
# 复用已有的运行配置，服务由运维人员在配置完成后启动。
set -euo pipefail

SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
TARGET="${1:-}"
RUN_USER="${2:-$(id -un)}"
DO_INSTALL=0
ASSUME_YES=0

for a in "$@"; do
  case "$a" in
    --install) DO_INSTALL=1 ;;
    --yes|-y)  ASSUME_YES=1 ;;
    -h|--help) sed -n '2,16p' "$0"; exit 0 ;;
  esac
done

die() { printf '✗ %s\n' "$*" >&2; exit 1; }
say() { printf '%s\n' "$*"; }

# ---- 1. 参数校验 ----
[ -n "$TARGET" ] || die "缺目标目录。用法：bash deploy/install-to.sh <目标目录> [运行用户] [--install]"
case "$TARGET" in
  /*) ;;
  *) die "目标目录必须是绝对路径：$TARGET" ;;
esac
TARGET="$(realpath -m -- "$TARGET")"
case "$TARGET" in
  /) die "不能把根目录作为安装目录" ;;
  *" "*) die "路径不能含空格：$TARGET" ;;
  *"#"*|*"&"*) die "路径不能含 # 或 &（会破坏 sed 替换）：$TARGET" ;;
  /tmp/*|/tmp) die "不要装到 /tmp（会被清理）：$TARGET" ;;
esac
if [ "$SRC_DIR" != "$TARGET" ]; then
  command -v rsync >/dev/null || die "缺 rsync，请先在目标机安装 rsync"
fi

# 源目录校验
for d in src console deploy config; do
  [ -d "$SRC_DIR/$d" ] || die "源目录不像 yolo8 工程（缺 $d/）：$SRC_DIR"
done

id "$RUN_USER" >/dev/null 2>&1 || die "运行用户不存在：$RUN_USER"
RUN_HOME="$(getent passwd "$RUN_USER" | cut -d: -f6)"
[ -n "$RUN_HOME" ] || die "取不到 $RUN_USER 的家目录"

say "源目录   : $SRC_DIR"
say "目标目录 : $TARGET"
say "运行用户 : $RUN_USER（HOME=$RUN_HOME）"
say "单元安装 : $([ "$DO_INSTALL" -eq 1 ] && echo '是（写到 /etc/systemd/system，不启动）' || echo '否（只落盘，用于人工检查）')"

if [ "$ASSUME_YES" -ne 1 ]; then
  printf '继续？[y/N] '
  read -r ans || ans=
  case "$ans" in y|Y) ;; *) say "已取消"; exit 0 ;; esac
fi

# ---- 2. 复制 ----
mkdir -p "$TARGET" || die "建不了目标目录：$TARGET"
if [ "$SRC_DIR" = "$TARGET" ]; then
  say "→ 源码已在安装目录，跳过复制"
else
  say "→ 复制代码和模型"
  sources=()
  for item in src console deploy config model note MIGRATION.md INSTALL.md README.md; do
    if [ -e "$SRC_DIR/$item" ]; then sources+=("$SRC_DIR/$item"); fi
  done
  excludes=(
    --exclude=logs/ --exclude=pic/ --exclude=deploy/backup-*
    --exclude=__pycache__/ --exclude='*.pyc' --exclude=.trt-timing-cache
    --exclude=model/exports/ --exclude=model/uploads/
  )
  for config in config/yolo8.json deploy/yolo-publish.env; do
    if [ -e "$TARGET/$config" ]; then
      excludes+=(--exclude="/$config")
      say "  保留已有配置 $TARGET/$config"
    fi
  done
  rsync -a "${excludes[@]}" -- "${sources[@]}" "$TARGET/" || die "复制失败，未安装 systemd 单元"
fi

# ---- 3. 改写写死的路径与用户 ----
say "→ 改写路径：/home/test/yolo8 → $TARGET"
for f in "$TARGET"/deploy/systemd/*.service "$TARGET"/console/systemd/*.service \
         "$TARGET"/deploy/scripts/*.sh "$TARGET/deploy/lite3-publish-ctl.sh" \
         "$TARGET/deploy/install-retention.sh" "$TARGET/deploy/lite3-yolo8.logrotate"; do
  [ -f "$f" ] || continue
  sed -i "s#/home/test/yolo8#${TARGET}#g" "$f"
done

say "→ 改写用户：User=ysc / HOME=/home/ysc → $RUN_USER"
for f in "$TARGET"/deploy/systemd/*.service "$TARGET"/console/systemd/*.service; do
  [ -f "$f" ] || continue
  sed -i "s#^User=.*#User=${RUN_USER}#; s#^Environment=HOME=.*#Environment=HOME=${RUN_HOME}#" "$f"
done

# ---- 4. 建运行目录 ----
mkdir -p "$TARGET/logs" "$TARGET/pic" "$TARGET/model/exports"
say "→ 已建 logs/ pic/ model/exports/"

# ---- 5. 可选的单元安装 ----
if [ "$DO_INSTALL" -eq 1 ]; then
  say "→ 安装单元到 /etc/systemd/system（sudo）"
  for u in "$TARGET"/deploy/systemd/*.service "$TARGET"/console/systemd/*.service; do
    [ -f "$u" ] || continue
    sudo cp -f "$u" /etc/systemd/system/ || die "拷贝失败：$u"
    say "   $(basename "$u")"
  done
  sudo systemctl daemon-reload || die "daemon-reload 失败"
fi

# ---- 6. 收尾提示 ----
say ""
say "完成。接下来必须做："
say "  1) 改配置：$TARGET/config/yolo8.json"
say "       console.token        ← 强令牌（不能留在 CHANGE_ME_ON_TARGET_HOST）"
say "       console.allowed_cidrs← 你的管理网段"
say "       source.rtsp_url      ← 目标机的相机流"
say "       stream.rtmp_url      ← 目标机的 RTMP 地址与 stream key"
if [ "$DO_INSTALL" -eq 1 ]; then
  say "  2) 配置完成后启动控制台：sudo systemctl start lite3-yolo-console.service"
  say "  3) 需要检测和推流时启动：sudo systemctl start lite3-yolo-publish.service"
else
  say "  2) 如需注册服务，在安装目录执行：bash deploy/install-to.sh '$TARGET' '$RUN_USER' --install"
fi
say "  4) 验收：curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8090/   # 期望 200/302"
if ! command -v sudo >/dev/null; then say "  ⚠ 没装 sudo，第 5 步需手工 cp 单元"; fi
