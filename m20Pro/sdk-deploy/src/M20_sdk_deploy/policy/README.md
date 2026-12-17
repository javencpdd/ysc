# M20 策略权重台账

> 建立日期：2026-12-16。三份文件均为 **M20 策略**（`obs[1,57] → actions[1,16]`，16 = 12 关节 + 4 轮）。
> 已用维度硬判据排除 Lite3（Lite3 是 `obs[1,45] → actions[1,12]`）。

## 文件清单

| 文件 | 来源 | 大小 | MD5 | 说明 |
|---|---|---:|---|---|
| `policy.onnx` | 上游 GitHub（本地归档） | 785,081 | `88d78c12f903f07dec74c86441ecf13c` | **当前生效版** |
| `policy_NEW_20260729_Workspace.onnx` | 同上（副本） | 785,081 | `88d78c12f903f07dec74c86441ecf13c` | 新版存档，与 `policy.onnx` 内容相同 |
| `policy_OLD_20260225_AOS.onnx` | 真机 AOS `/home/user/sdk_deploy/src/M20_sdk_deploy/policy/policy.onnx` | 785,189 | `eea468e251ed49440308e0dad357f4d5` | **真机在跑的旧版** |

## 关键结论（2026-12-16）

- **真机 AOS 上只有一个 ONNX**：`/home/user/sdk_deploy/src/M20_sdk_deploy/policy/policy.onnx`，
  修改时间 2026-02-25，MD5 `eea468e2…`；NOS(106)/GOS(104) 全盘无 `.onnx`。
- **真机版本 ≠ 本地归档版本**：同为 M20 接口（57→16），但哈希不同、大小差 108 字节，
  属不同训练批次/导出时间，非型号串台。
- 旧版于 2026-12-16 从真机拉取到本目录，命名加 `OLD_20260225_AOS` 标注。
- 本地新版（2026-07-29 归档）复制为 `NEW_20260729_Workspace`，原 `policy.onnx` 保留原名——
  **SDK 代码 `rl_control_state.hpp` 硬编码引用 `policy/policy.onnx`，不得改名**。

## 使用约定

1. **要复现真机当前行为** → 用 `policy_OLD_20260225_AOS.onnx`。
2. **要分析/部署新版策略** → 用 `policy_NEW_20260729_Workspace.onnx`（=`policy.onnx`）。
3. 替换真机策略前先备份旧文件，并把新文件 MD5 登记进本台账。
4. 三份均为第三方/训练产物二进制，按工作区约定按需纳入版本管理。

## 版本核对命令

```bash
md5sum *.onnx
# 真机侧：ssh user@192.168.0.195 'md5sum /home/user/sdk_deploy/src/M20_sdk_deploy/policy/policy.onnx'
```
