# 120 主机无线双模（野外独占 / 联网共存）

> 目标：野外没有可用 WiFi 时，热点仍能稳定工作；需要时又能切去连 WiFi。
> 结论：**可行，两种模式互斥切换。** 已在 2026-11-20 实测验证。

## 1 为什么不能"既要又要"

120 主机的无线网卡是 **RTL8822CE**（驱动 `rtl88x2ce`，out-of-tree，模块名 `8822ce`）。
它只有**一套射频前端**，`wlan0`(STA) 和 `p2p0`(AP) 是这张卡上的两个虚拟接口（同一 phy0，
MAC 仅差末位 `54:ef:33:9e:ab:75` / `56:ef:33:9e:ab:75`）。

驱动向内核上报的接口组合能力：

```
valid interface combinations:
     * #{ managed, P2P-client } <= 2, #{ AP, P2P-GO } <= 1,
       total <= 2, #channels <= 1
```

`#channels <= 1` 是关键——**同一 phy 上所有并发接口只能共用一个信道**。

再叠加 802.11 协议要求：AP 必须持续发 Beacon，Beacon 携带 `DS Parameter Set`
（信道号），所以 `start_ap` 启动时**必须传入确切信道**，没有"待定"这个选项。

于是形成一条硬约束链：

1. AP 启动 → 要一个确切信道
2. 驱动去看射频当前在哪个信道
3. STA 未关联 → 射频在扫描游走，没有确定信道（wpa_supplicant 报的 `channel 6` 只是占位值）
4. `start_ap` 失败 → `p2p0` 卡在 `type managed`，热点起不来

**所以"必须连一个 WiFi"的本质是"必须有一个东西把射频钉在某个信道上"。**

## 2 实测证据（2026-11-20 15:17）

### 2.1 p2p0 是否依赖 wlan0

探针把 `wlan0` 关掉后观察 7 秒：

| 观测项 | wlan0 down 之后 |
|---|---|
| `p2p0` netdev | 存在（`/sys/class/net/p2p0`） |
| `p2p0` operstate | `up` |
| `p2p0` type | **仍是 `type AP`** |
| AP 客户端数 | 2（没被踢） |
| `p2p0` channel | **空**（驱动不上报） |

**结论**：`p2p0` 生命周期独立于 `wlan0`，独占模式在驱动层成立；
但 STA 一退场，射频失去信道锚点，AP 变成"没有信道的 AP"，必须让它自己重新 `start_ap` 选信道。

### 2.2 野外模式能否真正起来

`wifi_mode.sh field` 执行后，PC 侧扫描结果：

```
BSSID    : 56:ef:33:9e:ab:75        <- p2p0 的 MAC
Band     : 5 GHz
Channel  : 149                       <- 自选信道，与腾达 ch40 无关
Signal   : 93%
```

**结论**：完全不依赖任何外部 WiFi，AP 在自选信道稳定启动。

### 2.3 真正的病原：看门狗在野外模式主动踢人

v1 版 `/usr/local/sbin/wifi_watchdog.sh` 的判定条件是
`[ -z "$ap_state" ] || [ "$sta_link" -eq 0 ]` —— 把"STA 未连"一律当故障。
而在 field 模式下 STA 本就该关，于是它**每分钟**执行一次：

```bash
nmcli con up myap50G           # 重建 AP —— 踢掉全部客户端
nmcli con up Tenda_FCFA20_5G   # 唤醒 wlan0 —— 直接摧毁 field 模式
```

实测记录（2026-11-20）：

```
15:22:00 [持续异常 219s] ap=AP_UP sta_connected=0
15:22:00 SOFT_RECOVERY_FAILED 软件层自愈无效，需人工重启
15:23:00 SOFT_RECOVERY_FAILED
15:24:00 SOFT_RECOVERY_FAILED
15:25:00 SOFT_RECOVERY_FAILED
```

同期主日志里 `ap_clients` 在 `0 / 1 / 2` 之间反复跳变——每次自愈都踢人。

**停掉 timer 后，同一环境连续 2 分钟采样：**

```
15:26:25  type=AP clients=2 wlan0=down
15:26:37  type=AP clients=2 wlan0=down
   ...                     （10/10 全部一致）
15:28:13  type=AP clients=2 wlan0=down
```

本地 `ping -n 60 192.168.2.1`：**0% 丢包，平均 2ms**。

**这解释了"连上 WiFi 热点就恢复"的历史假象**：不是 WiFi 治好了热点，
而是 `sta_connected=1` 之后看门狗不再动手。**看门狗一直在制造故障。**

### 2.4 修正后的完整归因

| 层 | 问题 | 状态 |
|---|---|---|
| 硬件 | RTL8822CE 单射频 `#channels <= 1` | 客观约束，不可改 |
| 协议 | AP 启动必须带确切信道 | 客观约束，不可改 |
| 驱动 | 概率性 efuse 初始化失败 → 设备消失 | 未处置，靠驱动重载兜底 |
| **运维** | **看门狗把"STA 未连"当故障，每分钟踢一次 AP** | **已修复（v2）** |
| 配置 | ch36/ch40 失配、开机重建连接用旧信道 | 已修复 |

## 3 两种模式

| | `field` 野外模式 | `online` 联网模式 |
|---|---|---|
| STA(wlan0) | 关闭并 down | 关联指定 WiFi |
| AP(p2p0) | **独占射频，用配置的固定信道** | 对齐到 STA 的信道，共存 |
| 信道来源 | 脚本里的 `FIELD_CHAN`（默认 149） | 跟随 STA |
| 依赖外部 WiFi | **不依赖** | 依赖 |
| `192.168.0.197` 带外通道 | **没有** | 有 |
| 唯一入口 | 热点 `192.168.2.1` | 热点 或 197 |
| 适用 | 野外、实验室无路由器 | 办公网需要直连 120 |

## 4 用法

脚本位置：`/usr/local/sbin/wifi_mode.sh`（本地源：`lite3/tools/lite3-wifi-mode/wifi_mode.sh`）

### 交互菜单

```bash
sudo /usr/local/sbin/wifi_mode.sh
```

菜单启动时显示当前模式、热点与上联状态、看门狗状态和上次联网测试结果。

- **1 单热点**：切到 `field`，适合户外仅通过机器人热点操作。已运行的 v2 看门狗在这个模式下只检查热点。
- **2 热点 + Wi-Fi**：扫描周边网络，按信号从强到弱显示 ID、信道和加密方式。输入 ID 后选择密码，输入过程不回显。已有配置可留空复用。可新建开放网络以及 WPA/WPA2-PSK、WPA3-SAE 配置。需要企业认证的网络可复用已配置的连接。
- **3 测试当前 Wi-Fi**：通过 `wlan0` 执行 `ping -4 baidu.com`，显示丢包和延迟。公网测试失败时保留已经关联的 Wi-Fi，便于继续检查 DNS 或网络。

单热点模式的扫描需要短暂停 AP。扫描任务由 systemd 独立执行，扫完会恢复热点。如果 SSH 断开，重新连接后打开菜单并选 **2**，会显示最近五分钟的扫描列表。输入 `r` 可重新扫描，输入 `0` 可返回。

选好网络后的切换也由 systemd 独立完成。切换成功后热点对齐上游频段和信道，菜单启动已有的 `wifi-watchdog.timer`，看门狗会按记住的配置 UUID 重连。关联或重开热点失败时，脚本会尝试恢复 `field`。重新登录后可在菜单查看测试结果，或用 `sudo journalctl -u lite3-wifi-connect -n 30` 查看操作日志。

更新主机时一并安装 `wifi_mode.sh` 和 `wifi_watchdog_v2.sh`，后者的安装路径为 `/usr/local/sbin/wifi_watchdog.sh`。这两份脚本共用同一个操作锁，因此扫描或切换期间看门狗会让出网卡。

目标机缺少看门狗单元时，从当前目录安装配套文件：

```bash
sudo install -m 0644 wifi-watchdog.service wifi-watchdog.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now wifi-watchdog.timer
```

无线故障发生后可运行 `sudo bash wifi_diag_collect.sh` 采集诊断信息。报告默认写入 `/var/tmp/lite3-wifi-diag`，可通过 `OUT_DIR` 修改。报告包含系统日志，归档前请核对内容。

### 命令行用法

```bash
# 看状态
wifi_mode.sh status

# 切野外（AP 独占，热点自选信道 149）
sudo wifi_mode.sh field

# 切联网（连腾达，AP 自动跟随同信道）
sudo wifi_mode.sh online
sudo wifi_mode.sh online MyPhoneHotspot     # 指定别的已保存连接

# 看周边有哪些 WiFi 可连
wifi_mode.sh list
```

野外换信道：

```bash
sudo FIELD_CHAN=36 wifi_mode.sh field
```

### 4.1 开机自动判决

`lite3-wifi-mode.service`（已 enable）在开机时跑 `/usr/local/sbin/wifi_boot.sh`：

1. 等 NetworkManager 自动连已知 WiFi（默认 45s，可用 `BOOT_WAIT` 覆盖）
2. 连上了 → `online` 模式，**沿用该上联**（`wifi_mode.sh online -`），AP 对齐到它的信道
3. 没连上 → `field` 模式，AP 独占射频自选信道

于是野外开机会自动落到 `field`，办公环境开机自动落到 `online`，不需要人工干预。

两个脚本都带幂等快速路径：已在目标状态时直接返回，**不会重建 AP、不会踢客户端**，
所以开机服务与每分钟的看门狗可以安全地重复调用。

5G 可选信道（CN 域）：`36 40 44 48 52~64 100~104 149~165`。
默认选 149 是为了避开室内路由器常用的 36~48。

## 5 注意事项

1. **切换有中断窗口**。`field → online` 需要先停 AP 让 STA 扫描关联，热点会断约
   15~30 秒；反之亦然。PC 会自动重连（同 SSID），但 SSH 会话必断。
2. **`field` 模式下 `192.168.0.197` 不存在**。这是设计使然，不是故障。
   要恢复带外通道，进热点 SSH 后执行 `sudo wifi_mode.sh online`。
3. **`field` 模式下 `iw dev p2p0 info` 不显示 channel**。这是 `rtl88x2ce` 的显示层缺陷，
   不是 AP 没工作。`status` 会用 `*` 标注"取自配置而非实测"，要实测信道请用客户端扫描。
4. **PC 侧访问 103 需要路由**。热点只发 `192.168.2.0/24`，到 `192.168.1.0/24` 需在 PC 上加：
   ```
   route -p add 192.168.1.0 mask 255.255.255.0 192.168.2.1
   ```
   或管理员运行 `lite3/tools/add-lite3-route.bat`。缺这条路由时 ping 103 会走默认网关
   （手机热点 metric 更低），表现为"热点连上了但访问不到 103"。
5. **`myap50G` 的 `autoconnect` 是 `no`**（`ap_start.sh` 硬编码）。开机热点靠
   `host_start2.sh` 调 `ap_start.sh` 拉起，不靠 NM 自动重连。

## 6 相关文件

| 路径 | 作用 |
|---|---|
| `/usr/local/sbin/wifi_mode.sh` | 双模管理脚本（本目录 `wifi_mode.sh`） |
| `/home/ysc/host/ap_start.sh` | 开机建热点（`host_start2.sh` 第 18 行调用），`channel=40` |
| `/usr/local/bin/ap_start.sh` | PATH 副本，**与上面不是同一份**（`/26` 网段、SN 命名 SSID） |
| `/usr/local/sbin/wifi_watchdog.sh` | 每分钟巡检 + 抓证 + 自愈（**已升级 v2，模式感知**） |
| `/usr/local/sbin/wifi_watchdog.sh.bak-2026-11-20` | v1 备份（有野外模式踢人缺陷，勿恢复） |
| `lite3/tools/lite3-wifi-mode/ap_exclusive_probe.sh` | 独占可行性探针（一次性验证用） |
| `lite3/tools/lite3-wifi-mode/wifi_deadman.sh` | 死手恢复脚本（配 `systemd-run --on-active` 用） |
| `lite3/tools/lite3-wifi-mode/wifi_watchdog_v2.sh` | 看门狗 v2 源（模式感知版） |

## 7 已完成 / 待办

已完成：

- [x] 看门狗按模式接管：`field` 下不再要求 STA 在线（v2 已上线 2026-11-20 15:28）
- [x] 看门狗增加"设备消失 → `modprobe -r 8822ce && modprobe 8822ce`"分支（v2 L1）
- [x] 看门狗在拉起 AP 前由 `wifi_mode.sh` 读 STA 实际信道做对齐（v2 调 `wifi_mode.sh online`）

待办：

- [ ] `ap_start.sh` 起 AP 前判断当前模式，避免开机把 field 模式顶回 online
- [ ] `myap50G` 的 `autoconnect` 是否改 `yes`（作为 AP 自恢复的第一道保险）需评估
- [ ] PC 侧 `192.168.1.0/24` 路由需管理员权限持久化（`route -p add`）
