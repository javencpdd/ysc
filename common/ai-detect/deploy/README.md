# deploy — 文件分类与命名由来

> 装机器请按 [`../MIGRATION.md`](../MIGRATION.md)。本页只解释"每个文件是什么、为什么这么叫"。

## 为什么一堆文件带 `m20-` 前缀

`APP_ID` 缺省值是 **`m20`**（ADR-017：保持老部署的文件名字节级不变）。
实际部署时按 `APP_ID` 渲染成 `<app_id>-ai-detect`、`<app_id>-ai-console`——
Lite3 上就是 `lite3-*`。所以 `m20-*` 是**缺省身份下的名字**，不是"只给 M20 用"。

## 四类文件

### 1. 模板（渲染后才用）

| 文件 | 用途 |
|---|---|
| `units/*.tmpl`（4 个） | systemd unit / helper / sudoers 的模板，含 `@@APP_ID@@`、`@@BASE_DIR@@` 等占位符 |
| `m20-ai-detect.env.example`<br>`m20-ai-console.env.example` | **运行时 env 的模板**，由 `render_env.py` 读取并按 `APP_ID` 生成 `<app_id>-ai-detect.env`。名字虽叫 `.example`，但它是渲染输入，不能删 |

### 2. 兜底成品（只在渲染失败且 `APP_ID=m20` 时用）

| 文件 | 说明 |
|---|---|
| `m20-ai-detect.service`<br>`m20-ai-console.service` | 渲染不出 unit 时的退路。`bootstrap.sh` / `console-bootstrap.sh` 里明确：非 m20 身份渲染失败就 `die`，不会硬装 |
| `m20-ai-console-helper`<br>`m20-ai-console.sudoers` | 同上，root 提权 helper 与 sudoers 白名单 |

> 对 Lite3（`APP_ID=lite3`）这 4 个文件**不参与安装**，全部走渲染。

### 3. 配置

| 文件 | 说明 |
|---|---|
| `site.env.example` | 部署前统一配置的模板（目标机/目录/视频源/端口） |
| `site.env` | **需要你从模板复制**：`cp deploy/site.env.example deploy/site.env`。它含内网地址，已被 `.gitignore` 忽略，所以仓库里看不到——**没有是正常的** |
| `profiles/lite3-single.env` | Lite3 单路视频源的 profile，`render_env.py --site` 可直接引用 |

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

## 一条判断规则

看到带 `m20-` 的文件，先问：**它是否在 `render_*` 的输入清单里？**

- 在（`units/*.tmpl`、两个 `*.env.example`）→ 模板，别改名别删；
- 不在（4 个兜底成品）→ 缺省身份的退路，非 m20 部署用不上。
