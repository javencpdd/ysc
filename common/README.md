# common — 跨机型通用件

只放**与具体机器人型号无关**、两台车（Lite3 / M20 Pro）都会用到的东西。
判断标准：换一台别的机器照样成立 → 放这里；只对某台成立 → 放 `lite3/` 或 `m20Pro/`。

## 目录

| 目录 | 内容 | 入口 |
|---|---|---|
| `ai-detect/` | 云端 AI 检测采样器（抽帧 → HTTP 推理 → JSONL 落库 + 控制台 :5050）。零第三方依赖，profile 覆盖 4 种平台 | [ai-detect/README.md](ai-detect/README.md) |
| `drdds/` | **共享 DDS 消息定义**（Joint/Imu/Battery/NavCmd…），2026-12-16 从 `m20Pro/sdk-deploy/src/drdds/` 迁入；M20 与 Lite3 SDK 构建共用 | [drdds/README.md](drdds/README.md) |
| `docs/` | 通用接口文档：[`视频检测接口.md`](docs/视频检测接口.md)（AI 服务端能力与请求/响应格式） | 直接打开 |
| `note/` | 跨机型操作笔记：建目录 / 账号权限 / 日志存储 / SSH 免密 | [note/README.md](note/README.md) |

## 为什么单独成一层

三件事在两台车上**做法完全一样**，但过去散落在各自的目录里，导致同一份知识被写两遍、
且容易只用一半（例如只给 `-m` 不给 `-d` 默认 ACL，新文件就写不进去）。
抽出来以后，看到问题先来这里找，找不到再回机型目录。

## 收录标准

1. 与机型无关；
2. 可执行（能落到命令或配置）；
3. 写明**怎么验证生效**，而不只是做法。
