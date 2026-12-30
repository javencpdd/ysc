# 监控台账号管理

最近更新于 2026-12-30

[操作台](usage.md) · [部署手册](deployment.md)

监控台首次部署会生成 `ops`、`viewer` 和 `operator` 三个独立账号。现场账号由 103 上的 `/etc/lite3-monitor/<设备 ID>/accounts.json` 管理。日常维护需要 SSH 登录 103 并使用 sudo。网页的运维权限用于操作台功能。

| 角色 | 主要权限 |
|---|---|
| `viewer` | 查看监控数据 |
| `operator` | 操作员界面。当前实机运动未投运 |
| `ops` | 切换数据源、启停状态发布器、校时和诊断 |
| `admin` | 拥有网关的全部角色权限 |

`--video on` 允许该账号使用视频监控，设备还需启用视频能力。新增账号默认允许观看，可通过 `--video off` 关闭。

## 准备命令

以下示例使用现场设备 `lite3-01`。其他 Lite3 换成部署时登记的设备 ID 与 SSH 别名。

含账号工具的发布包可在 103 上直接使用 `/opt/lite3-monitor/current/admin/deploy/host/manage_accounts.py`。已部署的 `v2.0.0-20261230.2` 可单独使用同一工具。先在受信工作站的仓库目录上传脚本并登录。

```bash
scp -o StrictHostKeyChecking=yes deploy/host/manage_accounts.py ysc-f20-103:manage_accounts.py
ssh -o StrictHostKeyChecking=yes ysc-f20-103
```

在 103 上将受信仓库的脚本安装到管理员目录。以后直接使用这个路径。

```bash
sudo install -D -o root -g root -m 0644 "$HOME/manage_accounts.py" \
  /usr/local/lib/lite3-monitor/manage_accounts.py
ROBOT=lite3-01
ACCOUNT_TOOL=/usr/local/lib/lite3-monitor/manage_accounts.py
```

使用发布包内的脚本时，将 `ACCOUNT_TOOL` 设为上文的版本内路径。

## 查询、新增、修改和删除

**查询当前账号。** 输出账号名、角色和视频权限。设备只保存用于口令验证的哈希。首次发放的密码可查看部署工作站上的 `out/access/<设备 ID>/登录信息.txt`。忘记当前口令时，用下面的修改命令重置。

```bash
sudo /usr/bin/python3 -IB "$ACCOUNT_TOOL" "$ROBOT" list
```

**新增账号。** 示例创建 `lab-viewer` 并关闭其视频权限。输入两次新口令，终端不会回显。账号名支持 1 至 40 个字母、数字、点、连字符或下划线。口令须为 12 至 128 个字符。

```bash
sudo /usr/bin/python3 -IB "$ACCOUNT_TOOL" "$ROBOT" add lab-viewer --role viewer --video off
```

**修改账号。** 可单独修改一个字段，也可组合。例中改名并开启视频，口令保持原值。带 `--password` 时，按提示输入并确认新口令。

```bash
sudo /usr/bin/python3 -IB "$ACCOUNT_TOOL" "$ROBOT" update lab-viewer --rename lab-ops --role ops --video on
sudo /usr/bin/python3 -IB "$ACCOUNT_TOOL" "$ROBOT" update lab-ops --password
```

**删除账号。** 先用 `list` 核对名称。工具会拒绝删除最后一个 `ops` 或 `admin`，也会拒绝把最后一个运维账号改成普通角色。

```bash
sudo /usr/bin/python3 -IB "$ACCOUNT_TOOL" "$ROBOT" delete lab-ops
```

## 应用与核对

增删改会立即更新配置文件。等本轮变更全部保存后，在维护时段重启网关，让它加载新配置。重启会使当前网页会话失效，观看者需要重新登录并开启视频。只查询账号无需重启。

```bash
sudo /usr/bin/python3 -IB "$ACCOUNT_TOOL" "$ROBOT" list
sudo systemctl restart "lite3-gateway@$ROBOT.service"
systemctl is-active "lite3-gateway@$ROBOT.service"
```

在浏览器重新登录，核对账号角色和视频权限。删除或重置密码后，旧密码仅在账号配置重载之前仍可能有效。首次部署的 `登录信息.txt` 只记录首次发放的口令。新增与重置的口令请通过团队已有的私密渠道保存和交付。

## 恢复上一份账号配置

每次写入之前，工具都将原配置备份至 `/var/backups/lite3-monitor/`，并输出备份的完整路径。选取本站误操作之前的备份，里面的账号、权限和口令都会恢复。下列命令在部署锁内替换配置，成功后重启网关。

```bash
BACKUP='替换为工具输出的备份完整路径'
ACCOUNT_DIR="/etc/lite3-monitor/$ROBOT"
sudo flock -n /run/lock/lite3-monitor.deploy bash -eu -c '
    install -o root -g lite3-gateway -m 0640 "$1" "$2/.accounts.restore"
    mv -T "$2/.accounts.restore" "$2/accounts.json"
' bash "$BACKUP" "$ACCOUNT_DIR" && sudo systemctl restart "lite3-gateway@$ROBOT.service"
```
