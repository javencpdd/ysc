# Lite3 Robot Monitor V2

最近更新于 2026-12-31

通过浏览器查看 Lite3 的姿态、里程计、关节、综合状态与按需视频。103 负责采集、选源、ROS 接入、状态发布、视频转码和 Web 服务。120 运行原有厂商服务，并为 103 提供局域网授时。

**打开 [103 监控台](https://192.168.1.103:8000/)**　连接机器人热点，核对设备证书指纹，用分配的账号登录。旧的 [HTTP 入口](http://192.168.1.103:8000/)会自动跳到同端口的 HTTPS。日常运维使用 `ops`。首次安装的登录信息只保存在部署工作站的受限目录，不进入版本包和 Git。

本站版本为 `v2.0.0-20261231.15`。[103 现场验收记录](docs/plan/05-validation.md)汇总了实测性能、重启、升级与回退结果，以及实机控制的投运条件。

在 103 上进入 `/home/djw/monitor`，运行 `./monitorctl --help` 查看运维命令。工作站同步的手册在同目录的 `docs/` 下。[103 运维入口](docs/operations/deployment.md#103-运维入口)列出了常用命令。

- **看状态与电量**　在「操作台」查看当前生效的来源，再开启同版本状态发布器。两路独立，整套服务重启后都关闭。只想直接查看旁路报文时可固定「手动 sniff」。
- **切换来源**　提供自动、ROS1 优先、ROS2 优先、手动 sniff 四档。首选 ROS 不可用时先尝试另一版，两版主数据都不可用才自动回退到旁路。
- **看视频**　进入「视频监控」后主动开启。上限默认 15 FPS，按需选择 5、10、15、20、30 FPS。103 同时限制输出帧率、分辨率和码率，最后一位观众离开后释放本项目的拉流与编码。实际帧率受原流、设备和网络限制。
- **离线对时**　120 提供局域网时间，103 自动跟随。核对电脑时间后，在「操作台 → 机器人时间」点击「同步电脑时间」并确认。详见[对时与恢复](docs/operations/time.md)。
- **运动控制**　103 已配置开机授权。操作员和管理员接管后点击「开启心跳」。未初始化时手动确认「初始化并站立」。`v2.0.0-20261231.10` 起，站稳后在「步态切换」选择步态并确认，设备回报后即可使用双摇杆或手动发送三轴速度。控制页顶部显示机器人状态、设备步态、心跳和控制权。切换菜单时速度归零，可在弹窗选择保留控制权。[实机控制手册](docs/operations/motion.md)
- **步态与调试**　`v2.0.0-20261231.9` 提供七个普通步态预设和 UDP 报文测试。可以按字段组包或粘贴十六进制，在 103 本机核对回环报文。匹配已开放的预置指令时可以确认实机发送。[步态切换与 UDP 测试](docs/operations/motion.md#步态切换与-udp-测试)

[操作说明](docs/operations/usage.md) · [视频与遥测实测](docs/operations/performance.md) · [ROS 订阅](docs/operations/ros.md) · [故障排查](docs/operations/ros-troubleshooting.md) · [部署与回退](docs/operations/deployment.md) · [迁移说明](docs/operations/migration.md)

## 工程布局

下表的源码路径相对工作站工程目录。

| 目录 | 职责 |
|---|---|
| [apps/web](apps/web/) | Vue 3 与 TypeScript。实时监控、视频监控、运动控制、操作台、诊断按路由加载 |
| [services](services/) | `capture` 单采集、`state` 选源与快照、`publishd` 双发布监管、`gateway` HTTPS 与 WS、`video` WebRTC、`control` 租约与持久闭锁 |
| [packages](packages/) | `protocol` 只读报文与枚举、`contracts` 数据模型与配置、`ipc` 本机通信与身份校验、`ros_adapter` 两版 ROS 共用转换与独立桥入口 |
| [ros](ros/) | Noetic 与 Foxy 的独立工作区源文件，消息定义由同一契约生成 |
| [contracts](contracts/) | HTTP、状态、ROS 和配置契约。来源与单位变更需更新契约和测试 |
| [config](config/) | `defaults` 包内默认值与 `examples` 现场模板，实际配置部署在 103 的 `/etc/lite3-monitor/lite3-01/` |
| [deploy](deploy/) | `site.py` 现场配置、`clock` 双机对时、`packaging` 离线制品、`host` 预检与版本切换、`systemd` 八个服务和启动目标、[权限与资源](deploy/policies/README.md) |
| [tools](tools/) · [验证入口](tests/README.md) | 开发环境、生成器、回环仿真、离线检查、契约与集成测试、浏览器、硬件与视频负载测试 |
| [docs/plan](docs/plan/README.md) | 设计决策、物理路径、[79 项逐文件迁移](docs/plan/migration.csv)与验收规则 |
| [docs/protocol](docs/protocol/lite3-udp-protocol.md) | 厂商协议资料。V1 笔记归档在工作站的 `docs/history/v1/` |
| `out/` | 仅本机使用的构建、报告、回退包与受限配置。该目录不提交，禁止整体上传 |

## 本地开发与验证

修改项目文档内容后，同步更新页首的「最近更新」日期，采用北京时间。

在本目录用 Bash 执行，开发需要 Python 3.10 以上、Node.js 20.19 以上或兼容版本。浏览器验收使用本地 Chrome，`CHROME_BIN` 可指定可执行文件。离线测试不需要 ROS、相机或真实运动设备。

```bash
python3 -m venv out/dev/venv
source tools/dev/env.sh
python3 -m pip install -r tools/dev/requirements.txt
(cd apps/web && npm ci)
python3 -B tools/dev/verify_generated.py
python3 -B tools/dev/verify_layout.py
tools/dev/test.sh -q
(cd apps/web && npm test && npm run build)
tests/browser/run.sh
```

修改 API、状态或消息契约后运行 `tools/generate/update.sh`。类型与字段表由生成器维护。`tests/browser/run.sh` 使用仅回环的合成输入与内存输出，跑完回收模拟器。`tests/hardware/` 与 `tests/performance/video/` 为独立现场验证入口，不会随单元测试连接设备。

## 制作与安装版本包

1. 在开发机执行 `source tools/dev/env.sh`、`python3 -B -m deploy.packaging.fetch` 与 `python3 -B tools/generate/ros_messages.py`。前者校验并补齐锁定的 arm64 wheel 及类型库，后者在 `out/ros/{noetic,foxy}/src` 准备独立工程。
2. 在与 103 匹配的 arm64 构建主机中，以未加载 ROS 的终端使用这两棵生成目录及 `deploy/packaging/`。运行 `deploy/packaging/build-ros.sh out/ros`，然后 `python3 -B deploy/packaging/export_ros.py out/ros out/ros/runtime-arm64.tgz`。将导出的运行时放回开发机的相同位置。消息或 ROS 入口有变更时需重新导出。
3. 在开发机执行 `deploy/packaging/build.sh "$BUILD"`，其中 `BUILD` 为未使用过的构建号。离线检查通过后生成 `out/release/<build-id>.tar.gz` 和 SHA-256 文件。制品包含同版本的 Web、服务、ROS 消息、单元、管理工具及运维文档。
4. 在工作站为每台新机执行 `python3 -B -m deploy.site lite3-02` 和 `python3 -B deploy/clock/prepare.py lite3-02`。按实际地址、网卡和 ROS 环境传参。升级时复用原设备 ID、账号与配对文件。完整命令及首次安装顺序见[部署与回退](docs/operations/deployment.md)。
