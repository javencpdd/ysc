# Lite3 感知主机自研服务清理

用于预览、归档和卸载 Lite3 感知主机上的自研 YOLO8、Monitor 和 AI 服务。

## 处理范围

| 组件 | systemd 单元 | 应用目录 |
| --- | --- | --- |
| YOLO8 | `lite3-yolo-console`、`lite3-yolo-publish`、`lite3-yolo-rosbridge`、`lite3-rosbridge` | `/home/test/yolo8`，或由对应单元识别出的 `/home/djw/yolo8` |
| Monitor | `lite3-monitor`、`lite3-monitor2`、`lite3-ros-bridge`、`lite3-ros-bridge2` | `/home/test/monitor`、`/home/test/monitor2`，或由对应单元识别出的 `/home/djw/monitor`、`/home/djw/monitor2` |
| AI | `lite3-ai-detect`、`lite3-ai-console` | `/home/test/lite3-ai-detect`，或由对应单元识别出的 `/home/djw/lite3-ai-detect` |

**`/home/ysc` 保留。** 单元的工作目录或启停命令引用该目录时，脚本跳过对应组件。脚本检查应用路径和归档目录的位置，跳过通过链接或挂载指向其他目录的清理项。已有的 `/home/ysc/lite3-service-backup` 归档继续保留。

除上表应用外，清理范围包括对应的 systemd 覆盖目录，以及脚本列出的日志配置、助手程序和 sudoers 条目。厂商服务和 ROS 服务保留。遇到归档失败时，对应组件保留。应用归档排除 `.venv`、`node_modules` 和 `__pycache__`。

## 在目标感知主机运行

```bash
# 查看现状
sudo bash clean-lite3-services.sh --list

# 预览操作
sudo bash clean-lite3-services.sh --services yolo,monitor

# 卸载选中的服务，保留应用、虚拟环境和数据
sudo bash clean-lite3-services.sh --yes --services yolo,monitor

# 归档后，同时删除选中的应用目录
sudo bash clean-lite3-services.sh --yes --purge --services yolo,monitor
```

`--services` 默认选择 `yolo,monitor,ai`。新的归档默认存放在 `/var/backups/lite3-service-clean/`，可用 `BACKUP_DIR` 指定其他允许的绝对路径。目标位置须在待清理目录之外。

## 从备份还原

选定需要恢复的备份后，先核对归档内容。下面以恢复 YOLO8 控制台为例。

```bash
sudo ls -l /var/backups/lite3-service-clean/
sudo tar -tzf /var/backups/lite3-service-clean/yolo-<时间戳>-<后缀>.tar.gz
sudo tar -xzf /var/backups/lite3-service-clean/yolo-<时间戳>-<后缀>.tar.gz -C /
sudo systemctl daemon-reload
sudo systemctl enable --now lite3-yolo-console.service
```

归档包含已存在的应用文件、unit 和覆盖配置。使用 `--purge` 后，应用依赖其目录内的虚拟环境时，需要按原部署流程重建环境。

## 旧版预览实测记录（2026-12-03）

```
[yolo]    lite3-yolo-console  enabled=enabled  active=active
          lite3-yolo-publish  enabled=disabled active=inactive
          lite3-yolo-rosbridge enabled=disabled active=inactive
          /home/test/yolo8  77M
[monitor] lite3-monitor       enabled=enabled  active=active
          lite3-monitor2      enabled=disabled active=inactive   ← 死单元
          lite3-ros-bridge    enabled=enabled  active=active
          lite3-ros-bridge2   enabled=disabled active=inactive   ← 死单元
          /home/test/monitor 34M
[ai]      （无）
端口      8000、8090 在监听
```

当时 103 的系统时钟尚未同步，归档文件名和日志时间应按主机时钟解读。YOLO8 归档可能包含 `config/yolo8.json` 里的令牌和历史抓拍。换机时复核令牌和数据恢复范围。
