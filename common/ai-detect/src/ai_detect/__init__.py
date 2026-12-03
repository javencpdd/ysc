"""AI Detect，用于机器人视频流采样、AI 检测和结果留存。

设计目标（详见 docs/ 下的 ADR）：
  * 零第三方依赖：只用 Python 标准库，部署 = 拷贝 + systemd，无需 pip/venv/联网安装；
  * 部署配置独立于代码（见 deploy/site.env.example）；
  * 可观测：doctor 子命令在上线前跑完所有门禁检查；
  * 不干扰机器人：命令行与命名刻意避开上游 pkill 的关键词（见 capture.FORBIDDEN_TOKENS）。
"""

__version__ = "0.8.12"
