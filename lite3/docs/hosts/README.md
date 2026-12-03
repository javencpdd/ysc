# 主机审计文档

按主机角色与专题保存只读审计报告。**这里回答"这台机器上有什么、跑着什么、能改到哪里"。**

## 主机分组

| 目录 | 实际 hostname | 角色 | 入口 |
|---|---|---|---|
| `103-感知导航主机/` | `lite` | NVIDIA Jetson NX / ROS 感知、定位、建图、导航、视频检测 | [README](103-感知导航主机/README.md) |
| `120-运动控制主机/` | `ysc` | Rockchip RK3588 / `jy_exe` 运动控制、相机流、外推、无线热点 | [README](120-运动控制主机/README.md) |

另有一份跨仓审计：[`103-home-test-上传GitHub审计清单.md`](103-home-test-上传GitHub审计清单.md)
——把 103 的 `/home/test` 上传 GitHub 前的合规与体积清理清单，仅在上传前查阅。

## 跨主机基线（原 `operations/host-maintenance.md` 的结论）

两机在 `192.168.1.0/24` 业务网互补，控制链与视频链各一条：

```
103（lite）  传感器 / ROS2 Transfer / 定位导航资产
  ├─ 状态：UDP 103:43897  <->  120:43893（jy_exe 收控制、回状态）
  └─ 视频：拉 rtsp://192.168.1.120:8554/test
120（ysc）   jy_exe（运动控制）+ rtsp_stream（MediaMTX + 相机）+ track（视觉跟随）
```

| 维度 | 103（`lite`） | 120（`ysc`） |
|---|---|---|
| 平台 | L4T R35.4.1 / 6 核 ARMv8 | RK3588 / 8 核 A55 |
| 内存 / 根盘 | 6.7 GiB / 116 G（约 65% 已用） | 3.8 GiB / 27.9 G（约 40% 已用） |
| 业务网 | `eth0` 192.168.1.103 | `eth1` 192.168.1.120（另 `wlan0` .197、`p2p0` 192.168.2.1） |
| 常驻服务 | `transfer_ros2`；导航/建图需手工起 | `jy_exe`、`rtsp_stream`、`track`、`rtmp-forward` |
| ROS / GPU | Foxy + Noetic 双栈；CUDA 11.4 / TRT 8.5.2.2 | 无 ROS；无 CUDA（有 MPP / RKNN） |

**七条已知差异**：

1. 别名与实际 hostname 不一致（`ysc-f20-103` 实际是 `lite`），连之前用 `hostname` 二次确认；
2. 两机软件栈不同，**Tegra 的包不能拷到 RK3588，反之亦然**；
3. 103 采集时**无默认路由**，出网依赖 120 的 `MASQUERADE`（`host_start2.sh` 开机恢复，存在窗口期）；
4. 120 热点是 NetworkManager `shared/NAT`，**不要并行启动 hostapd / 系统 dnsmasq**；
5. 120 有两个已启用但失败的服务（`jy_rl`、`lora`，路径缺失），未明确用途前别删别补；
6. 103 只有 `transfer_ros2` 自启，导航/建图/传感器需按序手工 bring-up；
7. **地图与 IP 被硬编码**（`lite3.yaml`/`lite3.pcd`、`.103/.120`、UDP 端口），改地址要两端同步审计。

### 操作红线

| 场景 | 应做 | 不要做 |
|---|---|---|
| 机器人服务变更 | 先记 `systemctl status`、`ip route`、`ss -lntup`，在维护窗口操作 | 把 MotionSDK 示例、`jy_exe` 恢复脚本当"无副作用"的测试工具 |
| 120 网络/热点 | 备份 NM profile、路由、iptables，备好串口/本地回退 | flush 防火墙、关 `ip_forward`、把 `p2p0` 改成普通 STA、建 bridge |
| 103 ROS | 先确认 Foxy/Noetic 与 `transfer_ros2` 状态 | 因非交互 shell 找不到 `ros2` 就断定 ROS 没装 |
| 地图更新 | YAML/PGM 与 PCD 成对保存版本 | 直接跑会覆盖 `lite3` 地图的脚本 |
| 存储清理 | 先确认 ROS 构建产物、地图、日志、容器用途 | 因目录名相似删错 `/home/user` 与 `/home/ysc` 的副本 |

## 使用约定

1. 先进入目标主机 `README.md`，再按专题下沉；
2. 服务状态、地址、端口**会变**，引用时保留采集时间，变更前重新实测；
3. 涉及两机控制链、端口或运行基线，看上面「跨主机基线」一节；
4. 需要从笔记跳到代码时，看 [`../../README.md`](../../README.md) 的目录分工。

> 历史副本目录 `103-home-test-docs/` 已于 2026-12-04 删除：与 `../../yolo8/` 同文且内含明文令牌。
> 需要追溯用 `git show HEAD:"lite3/docs/hosts/103-home-test-docs/..."`。

不要将历史报告中的命令、地址或状态直接当作生产变更依据。
