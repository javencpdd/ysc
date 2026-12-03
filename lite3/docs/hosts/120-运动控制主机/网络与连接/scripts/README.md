# scripts — 120 无线相关脚本（仓库副本）

| 文件 | 用途 | 机器上的位置 |
|---|---|---|
| `wifi_diag_collect.sh` | 一键取证：`snapshot` / `kern_wifi` / `syslog_net` / `journal_*` / `wifi_watch.log` | `/usr/local/sbin/wifi_diag_collect.sh` |
| `wifi_watchdog.sh` | 看门狗 v2（模式感知，按 `/var/lib/lite3-wifi/mode` 判定） | `/usr/local/sbin/wifi_watchdog.sh` |

以 120 上的实际文件为准；这两个副本用于"机器上丢了能补回来"。
取证流程见 [`../无线与热点.md`](../无线与热点.md) §5，双模方案见 [`../../../tools/lite3-wifi-mode/`](../../../../../tools/lite3-wifi-mode/README.md)。
