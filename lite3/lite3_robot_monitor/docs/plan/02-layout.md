# 02　仓库、构建产物与设备目录

最近更新于 2026-12-31

[计划书](README.md) · [逐文件迁移清单](migration.csv) · [服务契约](01-architecture.md)

## 1　路径约定

本地工程根为 `/home/jack/云深处/lite3/lite3_robot_monitor/`。以下相对路径以此为准。Git 根在上级，兄弟工程、`../docs/` 设备档案与上层脚本不参与重构。只在实现对应功能时建目录。每份代码有唯一归属，禁止靠拷贝一份到另一进程解决跨包依赖。

### 迁移表的使用方式

[迁移清单](migration.csv)按当前工作树逐个登记 79 个文件，包含未跟踪的新增源码。清单不计本计划、已撤下的旧方案、依赖目录、缓存和构建产物。目标中的竖线分隔多个路径，花括号表示同目录的多个文件。阶段指正式迁移的工作包，投产时间以 M6 验收为准。

| 物理问题 | 目标做法 | 何时移除旧入口 |
|---|---|---|
| `backend/main.py` 同时承载启动、路由、控制和 WS，`source_router.py` 还负责给发布脚本供数 | 路由归 gateway，融合归 state，发布输入归 publishd | 独立重启 gateway 不影响选源或外部订阅 |
| `ControlPanel.vue` 约 1,450 行，选源、操作会话、摇杆和心跳混在一个组件 | 页面只组合，控制生命周期放在 ControlSession，后端 control 独立判定有效期 | 通过两窗口、离页、失租、急停和断线回归 |
| 两份 Python requirements、两种 ROS2 加载方式、两处 tools 入口 | 逐部署单元声明依赖，单独构建 ROS 适配器，开发工具与测试分开 | 新机冷装及无 ROS 环境的离线测试都通过 |
| 安装脚本、增量同步、正式目录与临时产物相互交织 | 单一 manifest 决定构建、安装、验证和回滚的文件集合 | 通过异目录和上版恢复演练，确认前端、文档和单元版本匹配 |

79 个现有文件中，25 个拆分，25 个迁移，10 个重写，7 个归档，4 个合并，3 个替换，2 个退役，其余 3 个分别扩充、限定测试和保留。M5 视频是新增功能，下面的目标树与[视频设计](03-video.md)列出其落点。

### 目标仓库

```text
lite3_robot_monitor/
├── README.md                        集成入口、当前可用功能、计划书
├── pyproject.toml                   开发工具和测试配置，不安装全套运行依赖
├── apps/
│   └── web/                         Vue 3，独立 package.json/lock、Vite、src、tests
├── services/                        每个目录独立打包和启动
│   ├── capture/lite3_capture/        接收、过滤、时间戳、按需分发
│   ├── state/lite3_state/            候选源、选源、融合、新鲜度、快照
│   ├── gateway/lite3_gateway/        唯一网页入口、鉴权、HTTP 和 WS
│   ├── publishd/lite3_publishd/      发布子进程管理与采集订阅
│   ├── control/lite3_control/        唯一运动发送端
│   └── video/lite3_video/            观看会话、GStreamer、WebRTC
├── packages/                        无常驻任务，共享代码单独构建 wheel
│   ├── protocol/lite3_protocol/      原始遥测解码、只读码表与字段
│   ├── contracts/lite3_contracts/    快照、配置和本地消息校验
│   ├── ipc/lite3_ipc/                套接字、消息边界、连接与流控
│   └── ros_adapter/lite3_ros_adapter/  两版 ROS 共用的转换和采样函数
├── contracts/                       跨语言契约源文件
│   ├── http/openapi.yaml
│   ├── ipc/envelope.schema.json
│   ├── state/snapshot.schema.json
│   ├── ros/robot_status.yaml
│   └── config/                       各进程 JSON Schema
├── ros/
│   ├── noetic/                      catkin 工作区源目录
│   └── foxy/                        colcon 工作区源目录
├── config/
│   ├── defaults/                    各进程非敏感默认参数
│   └── examples/                    单机示例、双 ROS、离线回放
├── deploy/
│   ├── systemd/                     服务模板与 target
│   ├── packaging/                   锁定依赖、构建、发布清单
│   ├── host/                        预检、安装、切换、验收、回滚
│   └── policies/                    服务账户、Unix 权限、资源配额
├── tests/                           跨包、跨进程和浏览器级验收
├── tools/                           离线数据、构建生成器与开发工具
├── docs/                            plan、protocol、operations、history
└── out/                             全部构建、临时工作区和验证产物，忽略提交
```

**四个落点例子**　新增 UDP 字段先改 `packages/protocol/lite3_protocol/decode.py`，相应契约落 `contracts/state/snapshot.schema.json`。切源策略只改 `services/state/lite3_state/router.py`。视频编码档位仅在 `config/defaults/video.json` 定义，页面从能力接口读取。摇杆输入在 Web 处理，速度限幅只在 control 执行。

## 2　后端文件职责

每个服务根有 `pyproject.toml`、`tests/` 和同名 Python 包，包内 `__main__.py` 只做启动、依赖装配、关闭。下表路径相对 `services/<服务名>/lite3_<服务名>/`。

| 服务 | 物理文件 | 归属规则 |
|---|---|---|
| capture | `receiver.py`、`frame_filter.py`、`sample_clock.py`、`broker.py`、`diagnostics.py` | 收包时立即标记时间。限定业务接口、来源及消息，尽早排除视频流量。全量和仅补充两类订阅共用接收器 |
| state | `inputs.py`、`router.py`、`freshness.py`、`snapshot.py`、`raw_history.py`、`health.py` | 只有 router 选择主源。合并器只能写许可字段，按类型维护时间和清空策略 |
| gateway | `app.py`、`server.py`、`redirect.py`、`auth.py`、`clients/`、`routes/{state,sources,publishers,control,video,health}.py`、`ws/{sessions,snapshot_writer}.py` | `server.py` 接入 HTTPS 或把 HTTP 连接交给 `redirect.py` 跳转。`app.py` 提供网页和应用接口，静态资源取自当前发布的 web 产物 |
| publishd | `supervisor.py`、`worker.py`、`environment.py`、`input.py` | 为两个固定入口加载隔离环境，用有界管道传样本，按版本维护回执、丢弃数和超时 |
| control | `authority.py`、`lease.py`、`interlock.py`、`velocity.py`、`protocol.py`、`transport.py`、`audit.py` | 所有运动编码和发送留在此处，无测试重放入口。状态查询不顺带续租 |
| video | `sessions.py`、`profiles.py`、`pipeline.py`、`webrtc.py`、`budget.py`、`stats.py` | sessions 管观众与超时，pipeline 管单源和编码分支，budget 拒绝超预算请求。与遥测无依赖 |

共享包内的 `protocol/decode.py`、`protocol/codes.py` 分管二进制和枚举，`contracts/{snapshot,envelope,config}.py` 分管三类模型，`ipc/{framing,client,server}.py` 分管本地通道，`ros_adapter/{sensors,status,sampler}.py` 分管 ROS 换算、补充字段与限频。此处短名对应第 1 节各包的 `lite3_*` 目录。

### ROS 发行版隔离

| 目标 | ROS1 | ROS2 |
|---|---|---|
| 工程与构建 | `ros/noetic/src/lite3_ros1/`，catkin | `ros/foxy/src/lite3_ros2/`，colcon |
| 订阅入口 | `scripts/bridge.py` | `lite3_ros2/bridge.py` |
| 发布入口 | `scripts/publisher.py` | `lite3_ros2/publisher.py` |
| 原生消息工程 | `ros/noetic/src/lite3_msgs/` | `ros/foxy/src/lite3_msgs/` |
| 构建中间件 | `out/ros/noetic/` | `out/ros/foxy/` |

入口路径相对各自工程根。消息工程保留 manifest 和构建描述，`tools/generate/ros_messages.py` 从 `contracts/ros/robot_status.yaml` 生成两份 `msg/RobotStatus.msg` 到隔离的构建工作区，检查字段一致。禁止在同一个 shell 叠加两套 ROS 环境。共用包安装到两版独立前缀，各自匹配系统 Python 和 ROS ABI。无 ROS 的开发机也能运行模型与状态测试。

### 前端按页面和业务拆分

```text
apps/web/src/
├── app/
│   ├── App.vue                         布局与导航
│   ├── routes.ts                       /monitor /video /control /console /diagnostics
│   └── session.ts                      登录状态、设备身份、退出
├── pages/
│   ├── MonitorPage.vue                 状态、曲线、关节、延迟
│   ├── VideoPage.vue                   独立视频页，无运动控制入口
│   ├── ControlPage.vue                 运动状态、独占控制权、急停和低速遥控
│   ├── ConsolePage.vue                 选源、发布开关、对时
│   └── DiagnosticsPage.vue             质量、接收摘要、控制审计
├── features/
│   ├── telemetry/                       RobotStatus.vue IMUChart.vue JointPanel.vue snapshot.ts
│   ├── sources/                         SourceSelector.vue useSources.ts SourceHelp.vue
│   ├── publishers/                      PublisherPanel.vue usePublishers.ts
│   ├── control/                         ControlSession.ts OperatorLease.vue EmergencyStop.vue
│   │                                   Joystick.vue Presets.vue VelocityInput.vue
│   ├── diagnostics/                     TopicHealth.vue PacketTable.vue RawFrames.vue AuditLog.vue
│   └── video/                           Player.vue ProfilePicker.vue StreamStats.vue useVideoSession.ts
├── shared/
│   ├── api/                             http.ts stateSocket.ts generated/
│   ├── ui/                              HoverTip.vue ToastHost.vue useToast.ts
│   └── styles/                          tokens.css base.css
└── main.ts
```

采用 TypeScript，OpenAPI 生成类型放在 `shared/api/generated/`，业务请求留在对应 feature。页面只组合组件。视频页按路由懒加载，离开即销毁会话。离开运动操作页面释放本人控制权，并按停止流程撤销目标。浏览器卸载通知可能丢失，控制进程独立执行失租策略。旁观标签的关闭不会停止操作人的心跳。

### 依赖与测试

- 单向依赖从入口到领域规则，再到契约和适配器。服务间用 IPC 协议，禁止从其他服务包直接 import，禁止通过修改 `sys.path` 拼接运行环境。契约生成代码只读，CI 校验生成物差异。
- Python 单元测试跟随服务或包。Web 组件测试在 `apps/web/tests/`。跨模块放在 `tests/{contracts,integration,browser,performance,hardware}/`。硬件测试需显式选中，普通测试使用模拟传输和回环，禁止默认访问 120。
- `tests/fixtures/{telemetry,ros,video}/` 只存小型合成样本或脱敏数据。离线模拟、解析工具在 `tools/{simulate,inspect}/`。大型样本、录制、测试报告和压缩包放在 `out/` 或独立数据卷。生产包不携带测试、回放程序或开发依赖。

## 3　设备上的物理路径

### 120 运动主机

保留 `/home/ysc/rtsp_stream/`、厂商运动程序和现有服务。V2 在 120 不安装代码、不重复打开相机、不改变已有 `/test` 参数。若后续要源端低码率子流，按独立变更验证消费者、资源与回退。

### 103 感知主机

| 路径 | 内容 | 写入者与保留策略 |
|---|---|---|
| `/opt/lite3-monitor/releases/<build-id>/` | `manifest.json`、`bin/`、`env/`、`ros/{noetic,foxy}/`、`web/`、`defaults/`、`units/`、`docs/` | 安装器创建，服务账户只读。保留当前版本和上一个已验收版本 |
| `/opt/lite3-monitor/current` | 指向单个完整版本的符号链接 | 安装器校验后原子切换。进程启动时解析为固定版本路径 |
| `/etc/lite3-monitor/<robot-id>/` | `device.json`、`capture.json`、`state.json`、`publishers.json`、`gateway.json`、`control.json`、`video.json`、`ros1.env`、`ros2.env` | 运维配置，升级保留。各服务按需只读。相机凭据用单独受限文件，日志和浏览器不返回 |
| `/etc/systemd/system/` | `lite3-monitor@.target` 与八个 `lite3-<服务>@.service`，实例参数为设备 ID | 由版本清单安装并保留上次模板。每台设备一个 gateway，多个浏览器共享。旁路演练另用隔离设备 ID 与只读账户 |
| `/run/lite3-monitor/<robot-id>/<服务>/` | [本地套接字](01-architecture.md)、短期锁、运行代次 | 每进程仅写自己子目录，启动时创建，重启不恢复旧租约。按服务组和对端身份授权 |
| `/var/lib/lite3-monitor/<robot-id>/control/` | 持久急停锁、审计队列 | 仅 control 写入。锁和审计跨发版保留，回滚禁止覆盖 |
| `/var/lib/lite3-monitor/<robot-id>/recordings/` | 以后可选的遥测记录，分配独立配额 | 初期不创建，不录视频。容量不足先停记录 |
| `/var/backups/lite3-monitor/<build-id>/` | 上版清单、配置快照、单元文件及校验值 | 仅部署账户可访问，禁止把密钥混入发布包 |
| systemd journal | 分服务运行日志、代次、延迟和资源计数 | 按容量和时间轮转。禁止记录令牌、原始视频和完整会话描述 |

每个服务独立系统用户，默认无登录 Shell。只有 capture 获得 CAP_NET_RAW。video 只获得已验证所需的硬件设备访问，gateway 无设备访问和服务管理权限。只有 control 有运动写入职责，辅助站点不得另建 control 实例。若需影子验证，在隔离路径使用专用只读单元、单独 UID 和端口，仅授权 state/read.sock 或离线数据，禁止访问生产 admin.sock 和 command.sock。

## 4　构建与配置规则

- 开发机产出 `out/web/`、`out/wheels/`、`out/ros/` 与 `out/release/<build-id>/`。前端静态包本地构建。目标相关二进制在匹配 Jetson 的 arm64 构建环境验证，禁止把笔记本 venv 直接复制到 103。各运行环境在最终版本路径建立，避免虚拟环境移动后解释器路径失效。
- 现场参数仅在 `/etc` 覆盖包内默认值。两个 ROS 环境各从本版本 env 文件获得 Master、Domain 和网络设置，桥和发布器使用同一份配置。禁止在多个 unit、启动脚本和前端重复硬编码机器人地址、帧率或方向开关。
- 配置按 schema 预检，未知键、同名设备、端口冲突与错误的控制方向映射阻止对应功能上线。迁移旧 `config/monitor.json` 时显式核对各速度轴取反设置，未验证不得开放控制。操作台选源、发布开关和观看会话不写现场配置。
- 新发布包只收录清单许可文件。安装、升级、回滚使用同一套 `deploy/host/` 工具。旧 `/home/djw/monitor` 在首次切换前冻结并备份，验收期内保留，不能再作为 V2 的运行时写目录。
