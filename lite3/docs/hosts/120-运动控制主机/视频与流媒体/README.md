# 视频与流媒体

120 的相机采集、MediaMTX 发布、RTSP→RTMP 外推。**先看 `推流链路.md`**，其余按需。

| 文件 | 内容 | 什么时候用 |
|---|---|---|
| [推流链路.md](推流链路.md) | **主文档**：两条链路、端口、目录角色、P0/P1/P2 遗留问题、五条维护红线 | 任何时候先读这篇 |
| [运维-RTSP转RTMP外推.md](运维-RTSP转RTMP外推.md) | 外推的换地址、重启、排障、系统级迁移、失败保护（`MAX_CONNECT_FAILURES`） | 远端看不到画面 / 要改推流目标 |
| [参考-RTSP协议与MediaMTX.md](参考-RTSP协议与MediaMTX.md) | RTSP 信令、SDP、会话释放、鉴权、可观察性（协议级） | 做协议级诊断 |
| [方案-SRS迁移.md](方案-SRS迁移.md) | 推 SRS 的可行性与改造（路径 A：ZLMediaKit `addStreamPusherProxy` 零代码转推） | 要换服务端 |
| [方案-4G公网图传.md](方案-4G公网图传.md) | 4G/5G 公网回传：SRT 推 + WebRTC 播、latency 调优、排障表 | 要出公网 |
| `push_video_4g.sh` | 4G 版推流脚本（`probe`/`srt`/`rtmp` 三模式） | 公网回传实验 |

**红线**：`rtsp_stream.service` 运行时**不要**手工再起一份 `mediamtx`，也不要启用备用 MediaMTX（抢端口/抢相机）。
