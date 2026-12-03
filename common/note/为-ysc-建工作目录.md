# 为 ysc 建一个工作目录（以 /home/djw 为例）

> 适用：任何一台 Lite3 / M20 主机上，需要给**已登录账户 `ysc`** 准备一个新的工作根目录，
> 而不新建用户。本文的命令与输出均为 2026-12-04 在 103（`ysc@192.168.1.103`）实测。

## 结论先行

**绝大多数情况下一条 `mkdir` 就够了**——如果目标父目录已经带 ACL 授权给 `ysc`，
ysc 免 sudo 就能建子目录，且新建目录自动归 `ysc:ysc`。

```bash
mkdir -p /home/djw/yolo8          # 不用 sudo
ls -ld /home/djw/yolo8            # 期望 drwxrwxr-x+ ysc ysc
```

## 先判断属于哪种情况

```bash
ls -ld /home/djw                  # 看属主与末尾的 "+"
getfacl -p /home/djw 2>/dev/null  # 看有没有 user:ysc 与 default:user:ysc
```

| 现状 | 处理 |
|---|---|
| 属主已是 `ysc` | 直接 `mkdir -p` |
| 属主 `root:root`，但 ACL 有 `user:ysc:rwx` **且** `default:user:ysc:rwx` | 直接 `mkdir -p`（本次 103 就是这种） |
| 属主 `root:root`，**没有** ACL | 二选一：`sudo chown -R ysc:ysc <目录>` 或 `sudo setfacl -R -m u:ysc:rwx` + `-d` 默认 ACL |
| 目录还不存在 | `sudo mkdir -p <目录> && sudo chown ysc:ysc <目录>` |

### 103 的实测现状（`/home/djw`）

```
drwxrwxr-x+ 2 root root 4096 Oct 21 23:50 /home/djw      ← 属主是 root，不是 ysc

user::rwx
user:ysc:rwx              ← 之所以"看起来是 ysc 的"，是这条 ACL
default:user:ysc:rwx      ← 关键：以后新建的子目录/文件，ysc 也有权限
```

所以 `djw` 目录虽然属主是 root，**ysc 实际能完全读写**。实测：

```
$ mkdir -p /home/djw/.acl-probe        # 以 ysc 身份，未用 sudo
  mkdir 成功
$ ls -ld /home/djw/.acl-probe
  drwxrwxr-x+ ysc ysc                   # 新目录自动归 ysc:ysc
$ touch /home/djw/.acl-probe/f
  写文件成功
```

## 建完必须做的三项校验

```bash
ls -ld <目录>                                   # ① 属主是运行用户
getfacl -p <目录> | grep -E "user:ysc|default"   # ② ACL 仍在
sudo -u ysc touch <目录>/.w && rm -f <目录>/.w    # ③ 真能写（比看权限位可靠）
```

第 ③ 步最容易被跳过却最有价值：权限位 `rwx` 不等于"能写"——SELinux、只读挂载、
上层目录缺 `x` 都会让写入失败，而 `ls -ld` 看不出来。

## 与 systemd 的对齐（最容易漏）

unit 里的 `User=` **必须**是能写这个目录的那个账户，两者不一致会直接起不来或写不了日志：

```ini
[Service]
User=ysc
Environment=HOME=/home/ysc
WorkingDirectory=/home/djw/yolo8/src
ExecStart=/home/djw/yolo8/deploy/scripts/run-yolo-publish.sh
StandardOutput=append:/home/djw/yolo8/logs/yolo-publish.log
```

改完核对：

```bash
systemctl show <unit> -p User -p WorkingDirectory -p ExecStart
ls -ld $(systemctl show <unit> -p WorkingDirectory --value)
```

**注意**：`HOME=/home/ysc` 与 `WorkingDirectory=/home/djw/...` 可以不同——程序按 `HOME`
找 `~/.config`、`~/.cache`（TensorRT 的计时缓存就在 `~/.nv/ComputeCache`），
所以 `HOME` 应指向**运行用户真正的家目录**，不要跟着工作目录改。

## 回滚

```bash
sudo rm -rf /home/djw/yolo8      # 只删这个工作目录，不动 /home/djw 本身与它的 ACL
```

若当初是 `chown` 整个父目录，回滚需要把父目录属主改回 `root:root` 并补回 ACL：

```bash
sudo chown root:root /home/djw
sudo setfacl -R -m u:ysc:rwx /home/djw && sudo setfacl -R -d -m u:ysc:rwx /home/djw
```

## 相关

- 需要独立账户（而不是复用 ysc）时，见 [`账号与权限.md`](账号与权限.md)
- 日志/抓拍把磁盘吃满时，见 [`日志与存储.md`](日志与存储.md)
