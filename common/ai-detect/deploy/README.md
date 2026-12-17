# AI Detect 部署目录

日常部署和换机只编辑 `site.env`。同步、安装和验收命令见 [迁移说明](../MIGRATION.md)。

## 部署身份

`APP_ID` 决定生成的服务和运行配置前缀。Lite3 使用 `lite3`，M20 使用 `m20`。

## 四类文件

### 1. 模板（渲染后才用）

| 文件 | 用途 |
|---|---|
| `units/ai-detect.service.tmpl` | 采集器的 systemd 服务 |
| `units/ai-console.service.tmpl` | Web 控制台的 systemd 服务 |
| `units/ai-console-helper.tmpl` | 控制台调用的运维命令助手 |
| `units/ai-console.sudoers.tmpl` | 助手的提权白名单 |
| `ai-detect.env.example`<br>`ai-console.env.example` | `render_env.py` 据此生成采集和控制台两份运行配置 |

安装和升级脚本用这四份模板生成目标机上的单元、助手和 sudoers，自动填入部署身份、路径和运行账号。

### 2. 兜底成品（只在渲染失败且 `APP_ID=m20` 时用）

| 文件 | 说明 |
|---|---|
| `ai-detect.service`<br>`ai-console.service` | 渲染不出 unit 时的退路。`bootstrap.sh` / `console-bootstrap.sh` 里明确：非 m20 身份渲染失败就 `die`，不会硬装 |
| `ai-console-helper`<br>`ai-console.sudoers` | 同上，root 提权 helper 与 sudoers 白名单 |

> 对 Lite3（`APP_ID=lite3`）这 4 个文件**不参与安装**，全部走渲染。

### 3. 配置

| 文件 | 说明 |
|---|---|
| `site.env.example` | 部署前统一配置的模板（目标机/目录/视频源/端口） |
| `site.env` | **需要你从模板复制**：`cp deploy/site.env.example deploy/site.env`。它含内网地址，已被 `.gitignore` 忽略，所以仓库里看不到——**没有是正常的** |
| `profiles/lite3-single.env` | Lite3 单路 RTSP 预设。直接运行 `bootstrap.sh` 时，已识别为 Lite3 且缺少采集配置才会使用 |
| `profiles/m20pro-dual.env` | M20 Pro 前后相机参考配置，默认启用前视 |
| `profiles/ipc-generic.env` | 网络相机或 NVR 的 RTSP 参考配置 |
| `profiles/local-usb.env` | USB 直连相机参考配置 |

常规安装从 `site.env` 生成运行配置。需要单独使用某个预设时，可将其作为 `render_env.py --site` 的输入。

### 4. 脚本

| 文件 | 谁执行 | 作用 |
|---|---|---|
| `preflight.sh` | 目标机（只读） | 7 组 ~20 项体检，`PASS/WARN/FAIL` + 退出码 |
| `install.sh` | 开发机 | 推送代码 + 渲染 env + 远端导入自检（`--check` / `--no-restart` / `--with-env`） |
| `install-local.sh` | 目标机 | 离线就地更新（先拷过来，再白名单覆盖 + 自检 + 重启） |
| `bootstrap.sh` | 目标机 | 首次部署：目录、`lite3-ai-detect.service`、logrotate、`doctor` 依赖检查 |
| `console-bootstrap.sh` | 目标机 | 控制台 unit、helper、sudoers、`aiDetect` 命令、冒烟 |
| `render_env.py` | 两侧均可 | `site.env` + env 模板 → 远端 env；`--app-id` 改名 |
| `render_units.py` | 目标机 | `units/*.tmpl` → unit/helper/sudoers（`--check` 可查漂移） |
| `identity.sh` | 两侧均可 | bash 侧身份解析（与 `identity.py` 逐条对齐）+ 现场渲染 |
| `env_upsert.py` | 目标机 | env 键级 upsert（迁移核心，可单测） |
| `migrate-rename.sh` | 目标机 | 老部署改名：dry-run → `--apply` → `--switch` → `--purge-legacy` |
| `aiDetect` | 目标机 | 终端运维命令（`up/down/restart/enable/disable/reset/status/log`） |
