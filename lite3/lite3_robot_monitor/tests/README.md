# 验证入口与现场边界

最近更新于 2026-12-31

从[工程根目录](../README.md)执行。`tools/dev/test.sh -q` 跑离线套件，使用回环地址、临时目录、合成消息或内存传输。实机测试均需单独调用。下表对应[阶段验收](../docs/plan/04-delivery.md)。

| 范围 | 入口及证据 |
|---|---|
| C01 至 C04 | [控制权与进程](integration/control/) 和 `services/control/`。验证过期清零、旧代次拒绝、审计、控制锁和强杀后恢复。所有模拟输出留在临时环境 |
| T01 至 T04 | [协议样本](fixtures/telemetry/)、[契约](contracts/)、[选源](integration/state/) 和 [完整链路](integration/test_monitor.py)。独立过期、乱序、空数组、切源和重新连接 |
| R01 至 R03 | [发布与切换](integration/ros/) 及 [隔离 ROS 图](hardware/isolated_ros.py)。外部节点逐字段比较 7 个话题。实际设备另用[只读订阅器](hardware/live_consumer.py) |
| W01 | `tests/browser/run.sh` 启动独立模拟器。确认角色、四个窗口、慢连接、路由和移动端布局。核对运动控制板块顺序、确认步态后直接启用移动、双摇杆与自动归零，以及简单、复杂和原始 UDP 报文的本机回环。报告保存在 `out/reports/browser/` |
| V01 | `services/video/tests/`、[视频测量](performance/video/) 和 [模拟续租](performance/video/lease_lab.py) |
| 内部授时与校准 | [配对、时间回执与新机安装](integration/deployment/test_clock.py)。回环 TCP 和真实网关调用使用模拟改时函数，验证权限、预览失效、联锁、重复提交、时间来源和恢复。浏览器模拟确认与取消，不操作系统时钟 |
| D01 | [安装与切换](integration/deployment/)。临时安装树、故障恢复、完整性、TLS 登录、WSS 与 systemd 模板。`python3 -B -m tools.dev.verify_bundle "$BUILD"` 在临时目录试装实际制品 |

## 隔离验证

在匹配 103 的非 root 环境下，`tests/hardware/release.sh "$RELEASE" "$SITE"` 校验已解包版本和同名设备配置目录，加载八个入口、媒体依赖和两版消息。该脚本使用临时回环 ROS1 Master 和仅本机可见的 ROS2 Domain 63，运行前应确认该测试域没有其他业务节点。模拟数据只能进入这些隔离图。禁止将合成主数据发布到正在使用的图。

## 现场验证

以下入口会占用真实测量窗口。先完成版本检查，确保无人操作、两路发布都关闭、视频无观众。使用工作站受限目录 `out/access/lite3-01/` 中的登录信息和从 103 核实的公开证书 `tls.crt`。不需要复制设备私钥。`--production` 指向本站 HTTPS 8000。视频工具的 `--isolated` 指向测试端口 18443，采用单独的 `out/dev/config/` 登录和证书。两者只可选择其一。

- `python3 -B tests/hardware/console_check.py idle --build "$BUILD"` 只验证冷启动状态。`sources` 检查四种选源模式。`ros2` 与 `dual` 在 `--hold` 指定的秒数内临时开启对应发布器。用[订阅脚本](hardware/live_consumer.py)在 103 的对应干净 ROS 环境中验收，测试结束恢复双关闭和 ROS2 优先。
- `fallback` 与 `restart` 仅配合单元维护演练。前者在脚本提示后停、启两座 V2 桥，后者依次重启 V2 网关与发布管理服务。测试脚本不代替管理员操作 systemd。不要停止厂商服务。若测量异常中断，确认版本后用 `restore` 恢复交付状态，再执行 `idle`。
- `BUILD="$BUILD" node tests/browser/site.mjs --production` 在真实网页上验证三种账号，临时切换手动旁路与 ROS2 发布器。禁止运动和校时写请求，不打开视频。已部署对时服务的本站可加前缀 `EXPECT_CLOCK=1`，检查实际来源、运维账号预览及取消、只读角色不可校准。
- `python3 -B -m tests.performance.telemetry idle --build "$BUILD" --clients 4` 记录网关发送耗时、队列深度、跳帧与客户端间隔。人数可用 0、1、4，场景可改为 `ros2`、`dual`、`sniff` 和 `fallback`。现场测试按场景互斥运行，避免混入其他窗口。
- 将每个场景的输出单独保存到 `tele-*.jsonl`。按下文的方式同步采集 103 八个服务的进程计数，建议每秒采样一次，服务重启后重新读取 PID。执行 `python3 -B -m tests.performance.telemetry_report --host host103*.jsonl --output telemetry.csv tele-*.jsonl` 汇总同一版本的通过场次。双桥停机期间不计算桥进程负载。没有观众时，时延栏留空。
- `ITERATIONS=50 node tests/performance/video/lifecycle.mjs --production --switch --multi --leave` 覆盖正常关闭、维持同一媒体连接换档、多人、拒绝超额、切页、刷新、隐藏和丢失续期。`node tests/performance/video/loss.mjs --production` 仅对其中一个 Chrome 实例施加 WebRTC 丢包，必须观察到实际丢包和正常端稳定解码。
- 另在 103 上以普通用户执行 `tests/performance/video/lease_lab.py --seconds 300`。先设置 `LITE3_ROOT` 指向已解包版本，`PYTHONPATH` 指向该版本的 `env/control` 与 `env/common`。该脚本只使用临时 Unix 套接字、私有锁和内存输出，验证媒体负载下的模拟续租与故意断租。

## 复现视频矩阵

1. 先运行单人组，再运行多人组。每组使用独立结果目录，记下构建、硬件、测量环境和服务 PID。每项预热 30 秒，采样 180 秒，重复 3 次。无需录制媒体。
2. 两台设备同时用 `performance/video/metrics.py` 每 3 秒读取进程、网卡、温度与编解码活动计数。以 `--interface` 和 `--process name=pid` 逐项给出接口与 PID。103 记录 eth0 及 video、gateway、state、ros2，120 记录 eth1、p2p0 及 mediamtx、camera。两条输出分别在工作站经 `python3 -B tests/performance/video/metrics.py --stamp` 加接收时间，落在该组的 `host103.jsonl`、`host120.jsonl`。采样时长需覆盖全部窗口。
3. 在工作站执行下方命令，目录预先创建。单人组的 `original` 直接使用 120 的现有流，其余视频走 103。观众数按同一台工作站的独立 Chrome 窗口计。脚本的输出是计数器，不含相机画面。

```bash
CASES=closed,idle,original,p15,p5,p10,p20,p30 node tests/performance/video/benchmark.mjs --isolated > "$SINGLE/lab.jsonl"
CASES=idle2,two,mixed,idle4,four,mixed4,hd4 node tests/performance/video/benchmark.mjs --isolated > "$MULTI/lab.jsonl"
python3 -B tests/performance/video/report.py --output "$RESULT" "$SINGLE" "$MULTI"
python3 -B tests/performance/video/summary.py "$RESULT"
```

若中断，保留原日志和计数器，将 `RESUME_LOG` 指向已有日志或多份日志的合并副本，新输出使用不同目录。只有满足时长且包含 `accepted` 标记的场次会被跳过。报告命令应依次传入所有原始结果目录，不能只传汇总日志。`--partial` 只用于中间核查，完整验收必须覆盖 45 场。
