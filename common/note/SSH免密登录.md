# SSH 免密登录：直连 → 跳板 → 验证

> 适用：从 Windows 开发机登录 Lite3 / M20 目标主机（U20.04）。**命令一律直接用 IP，不用自定义别名**——少一层抽象，也少一处要同步的配置。
> 全文以 `ysc@192.168.1.103` 为例，换主机只改 IP 与账户。

| 目标 | 地址 | 登录账户 |
|---|---|---|
| 103 感知导航 | `192.168.1.103` | `ysc` |
| 120 运动控制 | `192.168.1.120` | `ysc` |
| M20 AOS（控制台/推流） | `192.168.0.195` | `user` |
| M20 NOS / GOS | `10.21.31.106` / `10.21.31.104` | `user`（经 AOS 跳，见 §2） |

IP 以 `lite3/tools/lite3-robot-ssh/config/hosts.conf` 与目标机 `ip -br address` 实测为准。

**开工前两个前提**：① SSH 免密（由目标账户 `~/.ssh/authorized_keys` 决定）≠ sudo 免密（由 `sudoers` 决定），103/120 的 `ysc` 登录后 sudo **仍要口令**；② 三主机 `authorized_keys` 相同，公钥投一次即可互跳。
前置阅读：[`账号与权限.md`](账号与权限.md)（三个身份 / sudo）、[`为-ysc-建工作目录.md`](为-ysc-建工作目录.md)（目录属主）。

---

## 1. 从零到免密登录目标主机

### 1.0 开工前：只读体检

```bash
ssh -V                                                                  # 本机有 OpenSSH
ssh -G 192.168.1.103 | Select-String '^(hostname|user|identityfile) '    # PowerShell，看现有生效配置
ssh ysc@192.168.1.103 'id -un; ls -ld ~'                                  # 先口令登一次，确认账户与家目录
```

`ssh -G <IP>` 直接看生效配置，不需要先有别名。确认服务端 `PubkeyAuthentication yes`（U20.04 默认即开）。

### 1.1 生成密钥（本机）

```powershell
ssh-keygen -t ed25519 -C "djw@pc-lite3" -f "$env:USERPROFILE\.ssh\id_ed25519_lite3"
```

Git Bash 等价：`ssh-keygen -t ed25519 -C "djw@pc-lite3" -f ~/.ssh/id_ed25519_lite3`。

- `-C` 写清"谁、哪台机器"，回滚时能精确定位那一行；**passphrase 建议设**，自动化场景用 `ssh-agent` 托管，别把口令写进脚本。
- 私钥收紧：`chmod 700 ~/.ssh && chmod 600 ~/.ssh/id_ed25519_lite3`。Windows 报 `UNPROTECTED PRIVATE KEY FILE` 时用 `icacls <私钥> /inheritance:r /grant:r "<当前用户>:(F)"`。
- **私钥绝不进 git**，`.key` / `.pem` / `id_*` 一律本地存放。

### 1.2 投公钥到目标账户

```bash
ssh-copy-id -i ~/.ssh/id_ed25519_lite3.pub ysc@192.168.1.103
```

Windows 原生 OpenSSH **没有** `ssh-copy-id`，用管道：

```powershell
Get-Content "$env:USERPROFILE\.ssh\id_ed25519_lite3.pub" |
  ssh ysc@192.168.1.103 "mkdir -p ~/.ssh && chmod 700 ~/.ssh && cat >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys"
```

Git Bash 缺 `ssh-copy-id` 时，把 `Get-Content ...` 换成 `cat ~/.ssh/id_ed25519_lite3.pub | ssh ysc@<IP> '<同一串远端命令>'`。

★ **必须是 `>>`**：写成 `>` 会冲掉别人的公钥，三主机共用的 `authorized_keys` 一覆盖就断掉互跳。

```bash
ssh ysc@192.168.1.103 'ls -ld ~ ~/.ssh ~/.ssh/authorized_keys; tail -1 ~/.ssh/authorized_keys'
```

期望：家目录不带组写位、`~/.ssh` 为 700、`authorized_keys` 为 600，末行是刚投的 `djw@pc-lite3`。家目录若是 `drwxrwxr-x`（组可写），sshd 的 `StrictModes` 会**直接拒绝公钥**：`chmod go-w ~`。

### 1.3 给这个 IP 挂参数（可选，不引入别名）

`~/.ssh/config` 的 `Host` 后**直接写 IP**，`ssh ysc@192.168.1.103` 就会命中，命令行一个字不用改：

```sshconfig
Host 192.168.1.103
  User ysc
  IdentityFile ~/.ssh/id_ed25519_lite3
  IdentitiesOnly yes
  StrictHostKeyChecking accept-new
  ConnectTimeout 15
```

| 项 | 为什么 |
|---|---|
| `IdentitiesOnly yes` | 只用指定的 key，否则 agent 里一串 key 会打成 `Too many authentication failures` |
| `StrictHostKeyChecking accept-new` | 首次自动收指纹、之后变了拒绝，比 `no` 安全 |
| `ConnectTimeout 15` | 热点/内网偶发不可达，别让脚本挂死 |

Windows 路径 `C:\Users\<你>\.ssh\config`（Git Bash 为 `/c/Users/<你>/.ssh/config`）。**连 config 都不想写**就把参数全放命令行，脚本自包含、不依赖本机状态：

```bash
ssh -i ~/.ssh/id_ed25519_lite3 -o IdentitiesOnly=yes -o ConnectTimeout=15 ysc@192.168.1.103 'id -un'
```

### 1.4 收尾：安全与回滚

- 服务端保持 `PubkeyAuthentication yes`；**不要急着设 `PasswordAuthentication no`**——没有带外/串口/控制台兜底时，私钥丢了或机器重装就彻底进不去。
- sudo 自动化只给 `/etc/sudoers.d` 里**精确到命令行**的 NOPASSWD 白名单并 `visudo -c`，不整脚本提权、不写口令进脚本。
- 记一行变更：谁、何时、把哪把公钥投到哪个账户的哪台机。

**回滚**（先备份，按 `-C` 注释只删自己那一行，别整文件清空）：

```bash
ssh ysc@192.168.1.103 'cp -a ~/.ssh/authorized_keys ~/.ssh/authorized_keys.bak-$(date +%Y%m%d-%H%M%S) && \
  grep -v -F "djw@pc-lite3" ~/.ssh/authorized_keys > ~/.ssh/authorized_keys.tmp && \
  mv ~/.ssh/authorized_keys.tmp ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys'
ssh-keygen -R 192.168.1.103          # 本机：只清 known_hosts 里这台的记录
```

回滚后按 §3.5 复验。

---

## 2. 进阶：中转跳登录主机

M20 的 NOS/GOS 在 `10.21.31.0/24`，PC 不直达，要经 AOS 中转。**跳板也用显式 IP，不定义别名**：

```bash
ssh -o ProxyJump=user@192.168.0.195 user@10.21.31.106
```

隧道在 PC 建立、认证仍由 PC 发起，所以 PC 的公钥有效。

| 坑 | 表现 | 正确做法 |
|---|---|---|
| **在跳板机里二次 `ssh`** | 先登上 AOS，再从 195 里 `ssh user@10.21.31.106` → `Permission denied` | 那次的认证用的是跳板机本机密钥，不是 PC 的；一律用上面的 PC 侧 `ProxyJump` |
| **AOS IP 漂移** | 车侧 `p2p0` 是 DHCP，重启后从 `.196` 变过 `.195`，连不上 | 所有写死 IP 的地方（静态路由、`~/.ssh/config`、部署脚本、浏览器入口）同步改；先 `arp -a | grep 86-fc` 或扫 `192.168.0.190-200` 找新地址 |

★ 别名只是把漂移藏起来，不是解法。根治是在路由器对 MAC `86-fc-14-1b-28-9a` 做 DHCP 静态绑定。

---

## 3. 验证操作

### 3.1 唯一判据

```bash
ssh -o BatchMode=yes ysc@192.168.1.103 'id -un'
```

不提示任何东西、直接打印 `ysc` 才算成功。`BatchMode=yes` 禁掉口令交互——否则 ssh 会悄悄回退到口令，看起来"连上了"，其实免密没配好，部署脚本跑到一半照样卡住。

### 3.2 三层验证

```bash
ssh -o BatchMode=yes ysc@192.168.1.103 'hostname; id -un; echo PASS'       # ① 真的不问口令
ssh -G 192.168.1.103 | grep -E '^(hostname|user|identityfile|identitiesonly) '   # ② 实际生效的配置
ssh -v -o BatchMode=yes ysc@192.168.1.103 true 2>&1 | grep -E 'Offering public key|Server accepts key|Authenticated'  # ③ 服务端真收了这把 key
```

第 ③ 条排除"碰巧 agent 里另一把老 key 生效"的假成功。三台机器各验一遍，别只验一台。

### 3.3 跳板也验

```bash
ssh -o BatchMode=yes -o ProxyJump=user@192.168.0.195 user@10.21.31.106 'hostname; id -un'
```

### 3.4 验证不通过：速查

| 现象 | 判据 | 修法 |
|---|---|---|
| 仍提示输入口令 | `ssh -v` 无 `Offering public key` | 没配 `Host <IP>` 也没带 `-i`；补 `IdentityFile` 或命令行加 `-i` |
| `Permission denied (publickey)` | 目标机 `journalctl -u ssh -n 50` | 权限 700/600、家目录 `go-w`、公钥投到的是不是**登录账户**家目录 |
| `Too many authentication failures` | `ssh -v` 连续多行 `Offering` | 加 `IdentitiesOnly yes` |
| 直连可以、跳板不行 | 从 195 里二次 ssh 失败 | 改用 §2 的 PC 侧 `-o ProxyJump=` |
| 脚本报「主机指纹未知/已变」 | known_hosts 门禁 | 先手工 `ssh ysc@<IP>` 收指纹，或 `ssh-keygen -R <IP>` 清旧记录 |
| IP 突然连不上 | `arp -a` / `ping` / `ssh -G <IP>` | 核对实际地址并同步所有写死 IP 处；根治 DHCP 静态绑定（§2） |
| `sudo` 仍要口令 | 正常，不是没配好 | 交互式 sudo 或精确 NOPASSWD 白名单（§1.4） |
| Windows `bash` 报 `execvpe(/bin/bash) failed` | PowerShell 的 `bash` 指向 WSL | 用 Git Bash 或 `"C:\Program Files\Git\bin\bash.exe"` |

### 3.5 回滚后复验

```bash
ssh -o BatchMode=yes ysc@192.168.1.103 true     # 应该失败，说明公钥确实撤掉了
```

各组件 `MIGRATION.md`（`common/ai-detect`、`lite3/yolo8`、`lite3/lite3_robot_monitor`）都默认本机已配好免密，装新机前先按 §3 验一遍。
