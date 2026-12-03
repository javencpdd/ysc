# assets — 诊断包样本

| 文件 | 内容 | 用法 |
|---|---|---|
| `wifi_diag_20261004_011647.tar.gz` | 2026-10-04 的健康态诊断包（388 KB，解压 3.3 MB / 8 文件） | 故障时解开与现场包 `diff -r` 对比，见 [`../无线与热点.md`](../无线与热点.md) §5.2 |

包内文件：`dmesg.txt`、`journal_{all,boots,kern}.txt`、`kern_wifi.txt`、`snapshot.txt`、`syslog_net.txt`、`wifi_watchdog/wifi_watch.log`。

> 这是"正常时的样子"，不是故障证据。**不要覆盖它**——对照价值全靠它保持原样。
