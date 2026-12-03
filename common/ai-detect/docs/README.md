# docs — 迁移手册与关键决策

> **装机器看 [`../MIGRATION.md`](../MIGRATION.md)，日常使用看 [`../USAGE.md`](../USAGE.md)。**
> 这里放两类东西：换主机怎么迁（2 篇）、**改动前必须知道的决策依据**（6 篇 ADR）。

## 一、迁移手册（换主机时读）

| 文件 | 内容 | 行数 |
|---|---|---|
| [迁移到Lite3.md](迁移到Lite3.md) | 部署到 103：部署位选择、先决条件、`site.env`、`APP_ID` 与运行账户的区别 | 390 |
| [迁移到新M20.md](迁移到新M20.md) | 部署到另一套 M20（GOS）：路径四条硬要求、换路径要改的地方、三种传输方式、两种入口、验收与回滚 | 528 |

## 二、仍在生效的 ADR（6 篇）

只保留**排障与改动时会反复查**的六条。编号是历史编号（缺号正常，其余已归档，见第三节）。

| # | 决策 | 什么时候查 |
|---|---|---|
| [ADR-003](ADR-003-GOS出公网路径.md) | GOS 出公网的三连修（死网关 / DNS / 时钟偏移） | 目标机连不上外网、时间戳不对 |
| [ADR-005](ADR-005-可视化控制台.md) | 控制台为什么独立服务、零依赖、5050 的安全边界 | 想给控制台加接口或放宽访问 |
| [ADR-007](ADR-007-终端运维命令aiDetect.md) | `aiDetect` 命令集与 sudoers 白名单（13 条精确命令） | 加运维命令、改提权范围 |
| [ADR-009](ADR-009-受限只读文件浏览.md) | 浏览器里看数据目录：白名单 + 两级路径校验 + `tail` 读大文件 | 改文件浏览的白名单 |
| [ADR-012](ADR-012-相机画面预览.md) | 相机画面卡：raw 优先 / RTSP 兜底、折叠暂停轮询、失败退避（**流量成本**） | 相机画面拉不到、流量异常 |
| [ADR-017](ADR-017-身份与命名.md) | `APP_ID` 派生 unit / env / helper / sudoers 全部对外名字 | 要改服务名或部署第二套 |

## 三、已归档的 ADR（11 条，仅 git 历史保留）

这些决策**已固化进代码**，日常不需要查；代码注释里仍会出现它们的编号。
需要看原文时：

```bash
git log --all --oneline -- "common/ai-detect/docs/ADR-0XX-*"
git show <commit>:common/ai-detect/docs/ADR-0XX-<名字>.md
```

| # | 原主题 | 编号仍出现在 |
|---|---|---|
| 001 | 部署位选择（GOS 104 vs 196/106/227） | `identity.py`、README |
| 002 | 运行时与依赖策略（零第三方依赖） | `README`、`deploy/*.sh` |
| 004 | 车队 PTP 时间基准与软件时钟偏移 | `store.py`、`config.py` |
| 006 | 响应留存与查看（SAVE_MODE / `saved/`） | `store.py`、`config.py` |
| 008 | 目标图片时间轴与 `saved/` 清理 | `store.py`、`webconsole/` |
| 010 | 配置单位语义与启动行为（裸数字、采集默认关闭） | `config.py`、`cli.py` |
| 011 | 关注目标留存过滤与数据清空 | `cli.py`、`sysactions.py` |
| 013 | 控制台中英切换 | `webconsole/static/` |
| 014 | 留存卡按钮语义拆分 | `webconsole/static/` |
| 015 | 卡片折叠与轮询暂停 | `webconsole/static/` |
| 016 | 通用视频源与设备适配（`type://` URI、三级发现） | `sources.py`、`discover.py` |

> 为什么不全删：`src/`、`deploy/`、`webconsole/` 里约 100 处注释用 `ADR-0XX` 标注依据。
> 归档不等于否定——改行为前仍可用上面的 git 命令找回原始论证。

## 四、模板

[`adr-template.md`](adr-template.md) —— 新增决策时照抄：背景 / 决策 / 代价 / 影响面 / 替代方案。

> 约定：改动若推翻某条旧决策，**新增一篇 ADR 写"取代 ADR-0XX"**，不改旧文——
> 历史决策本身就是证据。
