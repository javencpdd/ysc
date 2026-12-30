# 120 运动控制主机

> **最后更新**：2026-12-31（官方文档编译 / 真机复核）

本目录保存 `ysc-f20-120`（实际 hostname 为 `ysc`）的 Lite3 运动控制、视频、网络和部署审计材料。设备树标识为 Rockchip RK3588 WEB-S3588-YSC-V10，并通过 `192.168.1.0/24` 业务网与 103 感知导航主机协同。

## 专题目录

| 目录 | 内容 | 使用方式 |
| --- | --- | --- |
| [`概览与账户/`](概览与账户/README.md) | `/home/ysc` 模块总览及 `user`/`ysc` 账户关系 | 首次了解运行目录或清理文件前阅读。 |
| [`运动控制与导航/`](运动控制与导航/README.md) | `jy_exe`、Lite3 SDK、导航接入边界及底层部署 | 维护机器人控制、策略、CAN、boot 制品前阅读。 |
| [`视频与流媒体/`](视频与流媒体/README.md) | RTSP、MediaMTX、RTMP 转发与视频发布 | 排查摄像头、流媒体服务或外部推流前阅读。 |
| [`网络与连接/`](网络与连接/README.md) | Wi-Fi 热点、NetworkManager、从机连接脚本 | 调整路由、热点、无线接口前阅读。 |
| [`依赖库与SDK/`](依赖库与SDK/README.md) | 离线依赖库与 SDK 边界 | 更新或清理依赖库前阅读。 |

官方《运动开发指南 V2.2.1》《运动主机通讯接口 V1.1.0》《探索版 SDK 模式 V1.0.0》原文归档在本目录 [`官方原文/`](官方原文/)，要点（坐标系/规格/UDP 指令集/SDK）已并入 [`运动控制与导航/运动控制部署分析.md`](运动控制与导航/运动控制部署分析.md) §7~§9。

## 官方基线与真机现状（2026-12-31 真机核验）

| 项 | 官方基线 | 真机现状 | 差异标注 |
| --- | --- | --- | --- |
| 登录 | `ysc` / `'`（半角单引号），`ysc@192.168.2.1`（SDK 模式默认） | 密码确为 `'`；`eth1` `192.168.1.120/24`（另 `192.168.137.120/24`），`192.168.2.1` 是 `p2p0` 热点网关 | **D1**：按官方示例改 `network.toml` 会破坏控制链 |
| 热点 | WiFi `lite3********` / `12345678` | `YSC-JYML-aw3bal-5G`（`p2p0`，profile `myap50G`）；`wlan0` unmanaged | **D2** |
| `network.toml` | `ip='192.168.2.1'` + `ips/ports` | `ip='192.168.1.103'`、`target_port=43897`、`local_port=43893` | 已在运行链路 |
| UDP/视频 | 收控 `43893`；视频 `rtsp://192.168.1.120:8554/test` | `jy_exe` 监听语义一致；`mediamtx` 监听 8554/1935 | 一致 |
| 日志目录 | `/jy_exe/data` | `/jy_exe/data` 不存在，实际 `/home/ysc/jy_exe/data`（空） | **D3** |
| SDK 组件 | `robot_server ≥ V2.4.23`、`sdk_service`、`Lite3_sdk_deploy` | **均未部署**（`dpkg -l robot_server` 为空，SDK 目录不存在）；运行闭源 `jy_exe` + `jy_rl`/`lora`（failed） | 官方 SDK 流程不适用本机 |
| 服务基线 | 未列 | `jy_exe`/`rtsp_stream` active，`jy_rl`/`lora` failed（enabled），`rtmp-forward` inactive，`wifi.service` disabled | 见 [概览与账户](概览与账户/README.md) |

## 使用方式

1. 日常状态先阅读“概览与账户”及上级跨主机维护说明；
2. 涉及运动、CAN、CPU/IRQ、热点、boot 分区或策略模型的操作必须在维护窗口执行；
3. 二进制、模型、SDK、密钥和厂商制品不构成修改或重新分发授权。
