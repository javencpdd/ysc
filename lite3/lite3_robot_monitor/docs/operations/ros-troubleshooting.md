# ROS 和旁路排查

最近更新于 2026-12-30

[订阅方法](ros.md) · [操作说明](usage.md) · [升级回退](deployment.md)

先在「诊断」对照桥心跳、主话题年龄和发布器计数，再判断需要调整哪一项。网页的「优先」显示选择策略，「当前生效」显示真正使用的数据源。先查运行状态，避免在正式 ROS 图发布测试数据。

| 观察 | 原因及处理 |
|---|---|
| ROS2 有关节、姿态，状态和步态处是横线 | 厂商主话题不带综合状态。用 ops 在操作台开启 ROS2 状态发布器，检查 `/lite3/robot_status` 有新消息。只想临时看原包可选「手动 sniff」 |
| ROS1 显示等待 Master | 检查是否有目标 Master 和可达的 `ROS_MASTER_URI`。本站默认指向 103 本机 11311，服务不会创建或替换 Master。准备就绪后桥会重试，发布器若已报错可关闭后重新开启 |
| 桥在等待数据 | 已接入对应环境但没有有效主话题。比对 `publishers.json` 的三条输入路径、消息类型及 ROS 图。主话题与补充话题分开检查 |
| 桥显示环境缺失或混用 | 确认 Noetic 或 Foxy 的 setup 文件和本版 `ros/` 运行时存在，检查 `ros1.env` 与 `ros2.env`。不要把另一版环境写入系统级配置 |
| 在 ROS1 优先下仍然显示 ROS2 | ROS1 主数据暂不可用。ROS2 可用时仍会接管。已有正常主源断流默认等待 10 秒再降级，主字段自身只保留 0.5 秒，新鲜补充项只保留 3 秒 |
| 改选后短时间无值 | 切换清除上一代的状态与图表，启动选择窗为 3 秒。自动恢复到优先来源要求连续 3 个有效主样本。手动 sniff 固定到下一次手动改选或状态服务重启 |
| 关节位置可用，角速度为空 | 检查 `/joint_states` 的 `velocity` 数组。若厂商未上报，显示缺失。真实的零值会显示为 0 |
| 提示已经有发布者 | 检查当前图是否还存在旧版发布器或其他节点。确认生产者、设备和数据语义后再处理，勿启动重复转换进程 |
| 报文表为空 | 仅旁路作为主源或发布器有需求时启动项目采集。检查 `capture.json` 中的接口、发送端地址、接收计数与拒绝原因。不要另起进程占用厂商 UDP 端口 |
| 打开后一直没有新状态 | 检查诊断中是否收到 `0x0901`、发布器是否在增长、桥是否订阅相同话题和格式。时间异常、跨设备填入的单调时间、旧代次与重复帧会被丢弃 |
| Foxy 的发布计数增长，但本机其他账号收不到任何状态 | 比较桥输入计数和独立订阅器。103 上不同账号的 Fast DDS 共享内存可能无法互写。本站的桥与发布器在普通网络模式加载版本内的 `defaults/fastdds-udp.xml`，只使用 UDPv4。不需要更改外部节点的环境或放宽共享内存权限。仅本机模式及其他中间件保持原配置 |

## 设备端只读检查

```bash
systemctl status lite3-ros1-bridge@lite3-01 lite3-ros2-bridge@lite3-01 --no-pager
systemctl status lite3-capture@lite3-01 lite3-publishd@lite3-01 --no-pager
sudo journalctl -u lite3-ros1-bridge@lite3-01 -u lite3-ros2-bridge@lite3-01 -u lite3-publishd@lite3-01 -n 80 --no-pager
```

按[订阅方法](ros.md)加载对应环境，再用 `rostopic info /lite3/robot_status` 或 `ros2 topic info /lite3/robot_status` 确认生产者数量。检查主话题时将路径替换为 `/joint_states` 等。注意机器时钟有偏差时按同机相对时间排查。不要将 120 与 103 的墙钟差直接解释为网络延迟。

## 变更接入设置

在操作台先关闭受影响版本的状态发布器。管理员按实际网络在 `/etc/lite3-monitor/lite3-01/` 修改相应文件，每行一个 `KEY=value`，不执行 shell。ROS1 接受 `ROS_MASTER_URI`、`ROS_IP`、`ROS_HOSTNAME`。ROS2 接受 `ROS_DOMAIN_ID`、`ROS_LOCALHOST_ONLY`、`RMW_IMPLEMENTATION`。再重启对应的桥，例如 `sudo systemctl restart lite3-ros1-bridge@lite3-01`。确认主话题后按需重开该版本发布器。若改的是两桥、状态和发布器共用的前缀或话题配置，先做预检，再在维护窗口重启整套监控。

排查过程不需要更改厂商 transfer、相机或任何运动服务。不要通过执行运动命令测试监控是否在线。
