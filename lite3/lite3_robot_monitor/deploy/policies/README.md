# 服务身份与资源边界

最近更新于 2026-12-30

实际策略位于 [systemd 模板](../systemd/) 和 [主机安装器](../host/provision.py)，避免同时维护第二套配置。每个服务使用独立的 `lite3-<service>` 非登录账号，主要组为 `lite3-ipc`。应用通过 Unix 套接字和内核对端身份限制具体操作。每个实例只在自己的运行目录写缓存，服务正常启动无须 root。

| 服务 | 授权与隔离 |
|---|---|
| capture | 仅此单元有 `CAP_NET_RAW`，仅 AF_PACKET 与 AF_UNIX。按需打开被动采集，检查设备地址、方向、协议与报文结构 |
| control | 仅 AF_UNIX，未投运，单独持久化控制锁与审计。无设备网络发送通道 |
| state | 本机状态仲裁与按需采集，独立读出和上报通道 |
| ros1-bridge、ros2-bridge | 只启动对应发行版的固定入口，各有独立消息前缀 |
| publishd | 只监管两版固定发布器，读同一采集服务。客户端断开不影响生产者 |
| video | 可用 video 和 render 组。CPUQuota 125%，MemoryMax 512M，TasksMax 180，Nice 8。进程树回收和观看上限另由服务执行 |
| gateway | 仅此服务账号可读 TLS 私钥和账号校验文件，按登录角色授权 Web 请求。运动命令无直接设备通道 |

版本目录和系统模板由管理员写入。账号校验文件与私钥权限为 root 与网关组 0640，备份目录为 0700。控制锁不打入构建包。资源限额和本地接口的实际检查见 [单元测试](../../tests/integration/deployment/test_units.py) 与 [安装说明](../../docs/operations/deployment.md)。
