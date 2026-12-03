---
name: lite3-robot-ssh
description: Access authorized Lite3 103 and 120 robot hosts over SSH. Use for live service checks, network and video diagnostics, or maintenance when the task requires connecting to Lite3.
---

# Lite3 机器人 SSH

## SSH 连接

1. 查 [主机配置](config/hosts.conf)，核对目标 SSH 用户、地址及热点。103 是感知导航主机，120 是运动控制主机。
2. 在 Linux 热点链路上，用 `bash scripts/lite3-ssh --check <103|120>` 检查实际 SSID、别名和 TCP 端口，再用 `bash scripts/lite3-ssh <103|120> [远端命令]` 登录。两条命令的脚本路径相对此 Skill 目录。预检通过后仍需通过主机密钥检查和账号认证。
3. Windows 原生客户端、MCP 或用户指定的其他管理链路，按 [链路核对方法](references/hosts-ops.md#连接路径核对) 验证该客户端实际路由、目标和 SSH 主机密钥。热点预检失败时先排查该链路；只有存在用户已授权的独立管理链路时才切换路径。

连接后先用 `hostname`、`id -un` 或 `ip -br address` 核实目标。查实际服务状态时，用 [主机运维速查](references/hosts-ops.md) 的只读命令。涉及写文件、网络切换或服务启停时，以用户对具体目标和操作的授权为准。凭据由 SSH 客户端或凭据代理处理，避免进入文档、命令参数和日志。

自定义主机清单用 `LITE3_SSH_CONFIG`。配置格式、依赖和安装见 [README](README.md)。
