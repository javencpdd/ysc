#!/bin/bash
# find_aos.sh — 按 MAC 在局域网里定位 AOS（M20 Pro 控制台主机）
#
# 背景（2026-10-19）：AOS 的 p2p0 是 DHCP 动态地址，车重启后由 .196 漂移到 .195，
# 表现为"控制台打不开 / SSH 超时"，很容易误判成服务挂了。
# 车侧 MAC 是固定的（p2p0 网卡），所以按 MAC 反查 IP 比记 IP 可靠。
#
# 用法：
#   bash m20Pro/scripts/find_aos.sh                # 扫 192.168.0.1-254
#   bash m20Pro/scripts/find_aos.sh 192.168.1      # 换网段（只给前三段）
#   AOS_MAC=aa-bb-cc-dd-ee-ff bash find_aos.sh     # 换 MAC
#
# 输出：命中的 IP、8080 端口健康检查、可直接用的 ssh / 浏览器地址。
set -uo pipefail

PREFIX="${1:-192.168.0}"
AOS_MAC="${AOS_MAC:-86-fc-14-1b-28-9a}"   # 小写、连字符格式（arp -a 的写法）

# arp -a 在 Windows 输出 86-fc-...，在 Linux 输出 86:fc:...，统一成连字符小写
norm_mac() { tr 'A-Z' 'a-z' | tr ':' '-'; }
MAC_RE="$(printf '%s' "$AOS_MAC" | norm_mac)"

case "$(uname -s)" in
  MINGW*|MSYS*|CYGWIN*) PING=(ping -n 1 -w 300) ;;   # Windows：-n 次数、-w 毫秒
  *)                    PING=(ping -c 1 -W 1)   ;;   # Linux/macOS
esac

echo "==> 扫描 ${PREFIX}.1-254，匹配 MAC ${MAC_RE}"
# 并发 ping 只为把对方逼进本机 ARP 缓存；单台不通不影响整体。
# 整段重定向：Git Bash 下 xargs 并发退出会往 stderr 喷 "Aborted"，属噪音不是错误。
(
  seq 1 254 | xargs -P 32 -I{} "${PING[@]}" "${PREFIX}.{}" >/dev/null 2>&1
) >/dev/null 2>&1 || true

HIT="$(arp -a 2>/dev/null | norm_mac | grep -F "$MAC_RE" | awk '{print $1}' | tr -d '()' | head -1)"

if [ -z "$HIT" ]; then
  echo "[未找到] 没有主机回应该 MAC。排查顺序："
  echo "  1) 车是否开机、是否连上同一个 WiFi/热点（本机网段：$(arp -a 2>/dev/null | awk '{print $1}' | grep -oE '^[0-9]+\.[0-9]+\.[0-9]+' | sort -u | tr '\n' ' '))"
  echo "  2) MAC 是否变了：ip link 看 p2p0，或用 AOS_MAC=... 指定"
  echo "  3) 换网段再扫：bash $0 192.168.1"
  exit 1
fi

echo "[命中] AOS = ${HIT}  (MAC ${MAC_RE})"

# 顺手确认控制台服务活着（8080 /api/v1/health）
if command -v curl >/dev/null 2>&1; then
  HEALTH="$(curl -s -m 5 --noproxy '*' "http://${HIT}:8080/health" 2>/dev/null)"
  if [ -n "$HEALTH" ]; then
    echo "[控制台] 正常：${HEALTH}"
  else
    echo "[控制台] 8080 无响应 —— 服务可能未启动：ssh user@${HIT} 'systemctl is-active m20pro-console'"
  fi
fi

echo
echo "浏览器：http://${HIT}:8080/"
echo "SSH   ：ssh user@${HIT}"
echo "别名  ：更新 ~/.ssh/config 中 m20pro-f20-0-196 的 HostName 为 ${HIT}"
echo
echo "根治：在路由器对该 MAC 做 DHCP 静态绑定（建议绑回 192.168.0.196），"
echo "     这样 ~/.ssh/config、deploy/*.sh、各类口令全部无需再改。"
