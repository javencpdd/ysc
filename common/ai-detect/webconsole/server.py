"""HTTP 壳：JSON API + 静态单页。

路由（全部 JSON，错误统一 {"ok": false, "error": "..."}）：
  GET  /                    静态页
  GET  /api/status          服务状态 + 磁盘 + journal 占用(字节) + 时钟偏移 + 版本
  POST /api/service         {"action": start|stop|restart}
  GET  /api/config          当前 env（脱敏）+ 生效配置 + AI 能力列表
  POST /api/config          {"updates": {...}} 校验→写 env→（按需）重启
  GET  /api/sources         当前视频源列表（含停用源）+ allow_local_device + env 原文
  POST /api/sources         {"action": add|update|remove|enable|disable, ...}
  POST /api/sources/discover  {"scope": local|auto|host:<ip>[:port]} 三级发现器
  GET  /api/logs            ?level=&q=&n=   过滤后的 journal 行
  POST /api/detect          单帧检测（body 为 JPEG，?cap=&include_image=1&save=1）
  GET  /api/recent          ?n=    今日 JSONL 尾部真实检测记录（解析后）
  GET  /api/snapshot        ?cam=   相机画面单帧（raw 最新帧优先/即时抓帧兜底，ADR-012）
  GET  /api/saved           ?n=&cam=   目标图片时间轴（saved/ 成对文件汇总，ADR-008）
  GET  /api/saved/img       ?cam=&frame=  单张留存图片（JPEG 二进制）
  GET  /api/response        ?frame=&cam=&redetect=1   单帧响应详情（已留存直读/原帧重测）
  GET  /api/retention       当前留存策略（含「关注目标」与今日检出标签统计）
  POST /api/retention       混合保存（env 级 + root helper 级 + 数据清空 + 按需重启采集）
  GET  /api/files           ?dir=&n=&match=  只读文件浏览（限白名单根，ADR-009）
  GET  /api/file            ?path=&tail=&dl=1 单文件只读（文本可 tail 末尾 N 行）

提权与安全见 sysactions 模块 docstring 与 docs/ADR-005。
响应留存与查看见 docs/ADR-006；时间轴与 saved/ 清理见 docs/ADR-008；
受限只读文件浏览见 docs/ADR-009；关注目标与数据清空见 docs/ADR-011；
相机画面预览见 docs/ADR-012；视频源管理与发现见 docs/ADR-016。
"""
from __future__ import annotations

import base64
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Optional, Tuple

from . import __version__, envfile, i18n, logfilter, sysactions
from ai_detect.config import (
    NAME_RE,
    Config,
    ConfigError,
    Source,
    dump_sources,
    parse_sources,
)
from ai_detect.discover import discover as discover_sources
from ai_detect.identity import Identity, discover_app_id, resolve_env_file

STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
INDEX_HTML = os.path.join(STATIC_DIR, "index.html")


# ---------------------------------------------------------------- 配置
class ConsoleConfig:
    """控制台自身配置（M20AIC_* 环境变量，由 systemd EnvironmentFile 注入）。"""

    def __init__(self, env: Optional[Dict[str, str]] = None) -> None:
        env = os.environ if env is None else env
        self.bind = env.get("M20AIC_BIND", "0.0.0.0")
        self.port = int(env.get("M20AIC_PORT", "5050"))
        self.token = env.get("M20AIC_TOKEN", "").strip()
        self.base_dir = env.get("M20AIC_BASE_DIR", "/home/djw/m20-ai-detect")

        # ---- 身份（ADR-017）：服务名 / helper / env 文件名全部由 app_id 派生 ----
        # 鸡生蛋：env 文件名依赖 app_id，而 app_id 写在 env 文件里。
        # 解法：先在 base_dir 里扫 *-ai-detect.env 反查，再用它拼出最终文件名。
        # 不配任何东西时 app_id=m20 ⇒ 拼出来的文件名与改造前**完全相同**。
        app_id = discover_app_id(self.base_dir, env)
        explicit_env = (env.get("M20AIC_ENV_FILE") or "").strip()
        if explicit_env:
            self.env_file = explicit_env
        else:
            self.env_file = (
                resolve_env_file(self.base_dir, app_id)
                or os.path.join(self.base_dir, "%s-ai-detect.env" % app_id)
            )
        self.app_id = app_id
        # helper 缺省随 app_id 走；显式 M20AIC_HELPER 优先（旧部署仍写死路径也能用）
        self.helper = env.get("M20AIC_HELPER", "").strip() or (
            "/usr/local/sbin/%s-ai-console-helper" % app_id
        )

    @property
    def sampler_cfg(self) -> Config:
        return Config.from_env(envfile.read_env(self.env_file))

    @property
    def identity(self) -> Identity:
        """身份：app_id 用已确定的那个，展示名/profile 从当前 env 读。"""
        env_now = dict(envfile.read_env(self.env_file))
        env_now["M20AI_APP_ID"] = self.app_id  # 已解析的结果优先，避免再绕一圈
        return Identity.from_env(env_now, base_dir=self.base_dir)

    @property
    def unit_name(self) -> str:
        """采样器 unit 名（journalctl -u / systemctl 用）。"""
        return "%s-ai-detect" % self.app_id


def _redact(env: Dict[str, str]) -> Dict[str, str]:
    out = dict(env)
    for key in list(out):
        if any(s in key for s in ("PASS", "TOKEN", "SECRET", "KEY")):
            out[key] = "***"
    if "M20AI_AI_BASE" in out and "@" in out["M20AI_AI_BASE"]:
        out["M20AI_AI_BASE"] = "***@" + out["M20AI_AI_BASE"].split("@", 1)[1]
    return out


def _capabilities(cfg: Config) -> Tuple[List[Dict[str, Any]], str]:
    """拉 AI 服务能力列表。失败返回 ([], 错误信息)——不阻断页面。"""
    url = cfg.ai_base.rstrip("/") + "/api/v1/capabilities"
    try:
        with urllib.request.urlopen(url, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        items = [
            {
                "id": it.get("id", ""),
                "title": it.get("title") or it.get("id", ""),
                "group": it.get("group", ""),
                "ready": bool(it.get("model_ready")),
            }
            for it in data.get("items", [])
            if it.get("id")
        ]
        return items, ""
    except Exception as exc:  # 网络失败不该打爆控制台
        return [], "%s: %s" % (type(exc).__name__, exc)


def _today_counts(base_dir: str) -> Tuple[int, int]:
    """今日（本机日历日）帧数与告警数——直接数 results/YYYYMMDD.jsonl，不构造 Store。"""
    from datetime import datetime

    path = os.path.join(
        base_dir, "results", datetime.now().strftime("%Y%m%d") + ".jsonl"
    )
    frames = alerts = 0
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                if not line.strip():
                    continue
                frames += 1
                if '"alert": true' in line:
                    alerts += 1
    except OSError:
        pass
    return frames, alerts


def _disk_stats(cfg: ConsoleConfig) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for name in ("spool", "raw", "results", "alerts", "saved", "log"):
        path = os.path.join(cfg.base_dir, name)
        total = 0
        for root, _dirs, files in os.walk(path):
            for f in files:
                try:
                    total += os.path.getsize(os.path.join(root, f))
                except OSError:
                    pass
        out[name + "_mb"] = round(total / 1048576.0, 1)
    try:
        statvfs = getattr(os, "statvfs", None)  # Windows 无此函数（开发机跑测试用）
        if statvfs is None:
            out["disk_free_gb"] = None
        else:
            usage = statvfs(cfg.base_dir)
            out["disk_free_gb"] = round(usage.f_bavail * usage.f_frsize / 1073741824.0, 1)
    except OSError:
        out["disk_free_gb"] = None
    return out


# ---------------------------------------------------------------- 视频源管理（ADR-016）
#: POST /api/sources 支持的动作
SOURCE_ACTIONS = ("add", "update", "remove", "enable", "disable")

#: discover 的 scope 白名单（local / auto / host:<ip>[:port]）
_SCOPE_RE = re.compile(r"^(?:local|auto|host:[A-Za-z0-9._:-]+)$")


def read_sources(cfg: "ConsoleConfig") -> Tuple[List[Source], Dict[str, str]]:
    """读当前源列表与 env 原文。

    env 里有 ``M20AI_SOURCES`` 就走新语法；老部署没有该键时，用**生效的
    cameras**（旧两槽位 ENABLE_F/ENABLE_B 回落的结果）直接当列表返回 ——
    网页上看到的就是生效配置；第一次保存时由 ``dump_sources`` 原地升级成
    新语法（旧键仍在 env 里，但 Config 优先 SOURCES，不会再被读到）。
    """
    env = envfile.read_env(cfg.env_file)
    raw = (env.get("M20AI_SOURCES") or "").strip()
    if raw:
        return parse_sources(raw), env
    return list(cfg.sampler_cfg.cameras), env


def _as_bool(v: Any) -> bool:
    """body 里的布尔宽松判定：True/"1"/"true"/"on"/"yes" 都算开。"""
    if isinstance(v, bool):
        return v
    return str(v).strip().lower() in ("1", "true", "yes", "on")


def _as_extra(v: Any) -> Tuple[str, ...]:
    """extra 接受数组或逗号分隔串（与 env 语法一致）；逐项 strip，丢空。"""
    if isinstance(v, (list, tuple)):
        items = [str(x) for x in v]
    else:
        items = str(v or "").split(",")
    return tuple(s.strip() for s in items if s.strip())


def mutate_sources(
    sources: List[Source], action: str, body: Dict[str, Any]
) -> List[Source]:
    """按 action 返回新列表（不改入参）。参数健全性由调用方提前校验。

    只做列表运算；配置级校验（fps 区间、device:// 闸门、源名重复、
    至少一路启用）统一交给写盘前的 ``validate_env``，保证网页保存与
    手写 env 走同一条校验路径。
    """
    name = str(body.get("name", "")).strip()
    out = list(sources)
    idx = next((i for i, s in enumerate(out) if s.name == name), -1)

    if action == "add":
        uri = str(body.get("uri", "")).strip()
        if not uri:
            raise ConfigError("源 %r 的地址为空（正确写法：%s=rtsp://host/path）" % (name, name))
        fps_raw = body.get("fps")
        out.append(
            Source(
                name=name,
                uri=uri,
                transport=str(body.get("transport", "auto")).strip() or "auto",
                # fps 已由调用方归一成 float / None（None = 继承全局）
                fps=fps_raw if isinstance(fps_raw, float) else None,
                extra=_as_extra(body.get("extra")),
                enabled=_as_bool(body.get("enabled", True)),
                note=str(body.get("note", "")).strip(),
            )
        )
        return out

    if idx < 0:
        raise ConfigError("源 %r 不存在（现有：%s）" % (name, ", ".join(s.name for s in out)))
    old = out[idx]

    if action == "remove":
        del out[idx]
        return out

    # update/enable/disable 共用同一套字段覆盖
    uri = str(body.get("uri", old.uri)).strip() or old.uri
    fps_raw = body.get("fps", old.fps)
    fps: Optional[float] = None
    if fps_raw not in (None, ""):
        try:
            fps = float(fps_raw)
        except (TypeError, ValueError):
            raise ConfigError("源 %r 的 fps=%r 不是数字" % (name, fps_raw))
    enabled = _as_bool(body["enabled"]) if "enabled" in body else old.enabled
    if action == "disable":
        enabled = False
    elif action == "enable":
        enabled = True
    out[idx] = replace(
        old,
        uri=uri,
        transport=str(body.get("transport", old.transport)).strip() or "auto",
        fps=fps,
        extra=_as_extra(body["extra"]) if body.get("extra") not in (None, "") else old.extra,
        enabled=enabled,
        note=str(body.get("note", old.note)).strip(),
    )
    return out


# ---------------------------------------------------------------- 单帧检测
def detect_single_frame(
    cfg: Config,
    jpeg: bytes,
    cap: str = "",
    include_image: bool = True,
    save: bool = False,
    clock_offset: Optional[float] = None,
) -> Dict[str, Any]:
    """单帧检测：直接调 AI 接口，不落库不进环形缓冲。

    save=True 时（ADR-006）把标注结果图 + 原始响应对落 saved/console/，
    与采样器的条件留存同一格式，便于控制台「单帧检测」也能留证据；
    留存 JSON 带 ``_saved_at``（真实时钟，来自 clock_offset）供时间轴显示（ADR-008）。
    """
    from datetime import datetime

    from ai_detect.detect import Detector, strip_result_image
    from ai_detect.store import Store

    if cap:
        cfg = replace(cfg, cap_id=cap)
    det = Detector(cfg)
    res = det.detect(jpeg, "console-single.jpg")
    if not res.ok:
        return {"ok": False, "error": res.error, "http_status": res.http_status}
    payload = res.payload or {}
    items = ((payload.get("results") or {}).get("items")) or []
    out: Dict[str, Any] = {
        "ok": True,
        "capability": payload.get("capability", cfg.cap_id),
        "elapsed_ms": payload.get("elapsed_ms"),
        "e2e_ms": res.wall_ms,
        "device": payload.get("device"),
        "n_items": len(items),
        "items": [
            {k: it.get(k) for k in ("label", "score", "box") if k in it} for it in items
        ],
        # 原始响应（剥掉 base64 大图字段）——控制台直接展示"接口回了什么"
        "raw_response": strip_result_image(payload),
    }
    if include_image:
        img = det.decode_result_image(payload)
        if img:
            out["result_image"] = "data:image/jpeg;base64," + base64.b64encode(img).decode()
    if save:
        from datetime import datetime, timedelta

        stem = "console_%s" % datetime.now().strftime("%Y%m%d_%H%M%S")
        ts = ""
        if clock_offset is not None:
            ts = (datetime.now() + timedelta(seconds=clock_offset)).isoformat(
                timespec="milliseconds"
            )
        img_rel, json_rel = Store(cfg).save_pair(
            "console",
            stem,
            det.decode_result_image(payload),
            payload,
            meta={"_saved_at": ts},
        )
        if img_rel:
            out["saved_image"] = img_rel
        if json_rel:
            out["resp_path"] = json_rel
    return out


# ---------------------------------------------------------------- 数据清空（ADR-011）
#: purge 字段可接受的类别（与 Store.PURGE_KINDS 一致）。
PURGE_SCOPES = ("saved", "raw", "results", "spool")

_PURGE_SCOPE_LABEL = {
    "saved": "saved/ 留存图片",
    "raw": "raw/ 原始帧",
    "results": "results/ 检测记录",
    "spool": "spool/ 积压帧",
}


def _fmt_bytes(nbytes: int) -> str:
    if nbytes < 1024:
        return "%d B" % nbytes
    if nbytes < 1048576:
        return "%.1f KB" % (nbytes / 1024.0)
    return "%.1f MB" % (nbytes / 1048576.0)


def _purge_with_restart(
    cfg: ConsoleConfig,
    kinds: List[str],
    runner=sysactions.default_runner,
    lang: str = "zh",
) -> Tuple[bool, str]:
    """清空所选数据（2026-10-16 新增，ADR-011）：停采集（仅当在运行）→ 清空 → 恢复采集。

    提权模型（与 ADR-005 一致）：
      * 启停走 sudoers 白名单里的 svc-stop/svc-start（root helper）；
      * 删文件本身**不提权**——spool/raw/results/saved 归 user，控制台与采样器同 user；
      * 采集**原本未运行则不启动**（ADR-010：采集开关由用户掌握，清数据不改变它）；
      * 采集状态无法确认（无 systemctl / 超时）时不碰服务直接清——各写入点均为
        短 open/write/close 或整文件写入，与运行中采集的竞争最坏损失极少量新记录；
      * 停采集失败即中止（未清任何数据，避免与写入竞争、保证"清得干净"）。
    返回 (ok, note)；note 含每类删除统计与采集恢复结果。全程 logger 留痕。
    """
    from ai_detect.store import Store

    was_active = sysactions.service_is_active(runner, service=cfg.unit_name)
    if was_active is True:
        ok, msg = sysactions.service_action("stop", cfg.helper, runner)
        if not ok:
            return False, i18n.fmt("purge.stop_fail", lang, msg=msg)
    try:
        stats = Store(cfg.sampler_cfg).purge(kinds)
    except (OSError, ValueError) as exc:
        if was_active is True:
            sysactions.service_action("start", cfg.helper, runner)  # 别把采集落在停止态
            return False, i18n.fmt("purge.fail_restored", lang, e=exc)
        return False, i18n.fmt("purge.fail", lang, e=exc)

    parts = []
    total_files = 0
    total_bytes = 0
    for kind in kinds:
        files, nbytes = stats.get(kind, (0, 0))
        total_files += files
        total_bytes += nbytes
        label = i18n.fmt("purge.kind." + kind, lang)
        parts.append(i18n.fmt("purge.part", lang, label=label, files=files, size=_fmt_bytes(nbytes)))
    note = i18n.fmt("purge.head", lang, parts=("、" if lang != "en" else ", ").join(parts))
    if was_active is True:
        ok2, msg2 = sysactions.service_action("start", cfg.helper, runner)
        if ok2:
            note += i18n.fmt("purge.restarted", lang)
        else:
            note += i18n.fmt("purge.restore_fail", lang, msg=msg2)
    elif was_active is False:
        note += i18n.fmt("purge.idle", lang)
    else:
        note += i18n.fmt("purge.unknown", lang)
    try:
        runner(
            [
                "logger",
                "-t",
                "m20-ai-console",
                "purge %s: %d file(s), %d bytes" % (",".join(kinds), total_files, total_bytes),
            ],
            10,
        )
    except Exception:
        pass
    return True, note


# ---------------------------------------------------------------- 最近检测记录
def _recent_records(base_dir: str, n: int = 12) -> List[Dict[str, Any]]:
    """读今日 JSONL 尾部 n 条真实检测记录（解析后，给「最近检测」卡用）。"""
    from datetime import datetime

    n = max(1, min(n, 100))
    path = os.path.join(
        base_dir, "results", datetime.now().strftime("%Y%m%d") + ".jsonl"
    )
    try:
        with open(path, encoding="utf-8") as fh:
            lines = fh.readlines()[-n:]
    except OSError:
        return []
    out: List[Dict[str, Any]] = []
    for ln in lines:
        try:
            r = json.loads(ln)
        except json.JSONDecodeError:
            continue
        out.append(
            {
                "ts": r.get("ts"),
                "cam": r.get("cam"),
                "frame": r.get("frame"),
                "n_items": r.get("n_items"),
                "items": r.get("items") or [],
                "alert": bool(r.get("alert")),
                "elapsed_ms": r.get("elapsed_ms"),
                "e2e_ms": r.get("e2e_ms"),
                "saved_image": r.get("saved_image"),
                "resp_path": r.get("resp_path"),
                "http": r.get("http"),
            }
        )
    return out


# ---------------------------------------------------------------- 关注目标（ADR-011）
#: 标签合法性：英文字母/数字与 . _ -（覆盖 YOLO 标签集），单个最长 40 字符。
_LABEL_RE = re.compile(r"^[A-Za-z0-9_.-]{1,40}$")

#: 单次接受的标签数上限
_LABEL_MAX = 32

#: 今日检出标签统计缓存（60s TTL；清空 results/ 后由 _post_retention 主动失效）。
_label_stats_cache: Dict[str, Any] = {"t": 0.0, "base": "", "data": []}


def _label_stats(
    base_dir: str, max_bytes: int = 4 * 1024 * 1024, top: int = 20
) -> List[Dict[str, Any]]:
    """今日 JSONL 尾部按 label 聚合计数（降序 top N）——网页「关注目标」的备选清单。

    只读尾部 max_bytes（防 any 模式大文件拖慢页面）；首行可能被截断，丢弃。
    60s 内重复调用走缓存；解析失败的行静默跳过（与 _recent_records 一致）。
    """
    cache = _label_stats_cache
    now = time.time()
    if cache["base"] == base_dir and now - cache["t"] < 60.0:
        return cache["data"]  # type: ignore[return-value]

    from datetime import datetime

    path = os.path.join(base_dir, "results", datetime.now().strftime("%Y%m%d") + ".jsonl")
    data = b""
    truncated = False
    try:
        with open(path, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            size = fh.tell()
            truncated = size > max_bytes
            if truncated:
                fh.seek(size - max_bytes)
            else:
                fh.seek(0)  # 不截断时必须回到文件头，否则 read() 从 EOF 读到空
            data = fh.read()
    except OSError:
        data = b""
    lines = data.decode("utf-8", errors="ignore").splitlines()
    if truncated and lines:
        lines = lines[1:]  # 首行可能被截断
    counts: Dict[str, int] = {}
    for ln in lines:
        ln = ln.strip()
        if not ln:
            continue
        try:
            rec = json.loads(ln)
        except json.JSONDecodeError:
            continue
        for it in rec.get("items") or []:
            label = it.get("label")
            if label:
                key = str(label)
                counts[key] = counts.get(key, 0) + 1
    out = [
        {"label": k, "count": v}
        for k, v in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:top]
    ]
    cache.update(t=now, base=base_dir, data=out)
    return out


def _safe_component(s: str) -> bool:
    """帧名/相机名只允许安全字符（防路径穿越）。"""
    return bool(re.fullmatch(r"[A-Za-z0-9._-]+", s or "")) and ".." not in s


# ---------------------------------------------------------------- 受限只读文件浏览（ADR-009）
#: 只读浏览允许进入的**一级目录**。工程代码、env 文件、systemd 配置一律不在列。
FILE_ROOTS = ("saved", "raw", "results", "spool", "log")

#: 单文件整读上限（超过必须改用 tail=N，避免把 200MB 的 jpg/大 jsonl 灌进内存）
FILE_MAX_BYTES = 32 * 1024 * 1024

#: tail 最大行数
FILE_TAIL_MAX = 5000

_FILE_EXT_TYPES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".gif": "image/gif",
    ".json": "application/json; charset=utf-8",
    ".jsonl": "text/plain; charset=utf-8",
    ".log": "text/plain; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".md": "text/plain; charset=utf-8",
    ".yml": "text/plain; charset=utf-8",
    ".yaml": "text/plain; charset=utf-8",
}


def _safe_rel_path(rel: str) -> bool:
    """只读浏览的相对路径校验：逐级检查字符、禁止 ..、首段必须落在白名单根。"""
    if not rel or rel.startswith("/") or "\\" in rel or ".." in rel:
        return False
    parts = [p for p in rel.split("/") if p]
    if not parts or len(parts) > 8:
        return False
    for p in parts:
        if not _safe_component(p):
            return False
    return parts[0] in FILE_ROOTS


def _resolve_under(base_dir: str, rel: str) -> Optional[str]:
    """把 rel 解析成 base_dir 下的绝对路径；越界/穿越一律返回 None。

    除字符校验外再补一次 realpath 前缀比对，堵住符号链接指向工程外的可能。
    """
    if not _safe_rel_path(rel):
        return None
    root = os.path.realpath(base_dir)
    full = os.path.realpath(os.path.join(root, rel))
    if full != root and not full.startswith(root + os.sep):
        return None
    return full


def _tail_bytes(path: str, n: int) -> bytes:
    """取文本文件末尾 n 行：只回读尾部若干块，不整读大文件。"""
    with open(path, "rb") as fh:
        fh.seek(0, os.SEEK_END)
        pos = fh.tell()
        chunk = 65536
        buf = b""
        while pos > 0 and buf.count(b"\n") <= n:
            start = max(0, pos - chunk)
            fh.seek(start)
            buf = fh.read(pos - start) + buf
            pos = start
    lines = buf.splitlines()
    return b"\n".join(lines[-n:]) + (b"\n" if lines else b"")


def _file_list(base_dir: str, rel: str = "", limit: int = 300, match: str = "") -> Dict[str, Any]:
    """列出只读目录内容（ADR-009）。rel 为空时只列出白名单根。"""
    limit = max(1, min(int(limit), 2000))
    if rel:
        target = _resolve_under(base_dir, rel)
        if target is None:
            return {"ok": False, "error": "路径不在只读白名单内"}
        if not os.path.isdir(target):
            return {"ok": False, "error": "不是目录"}
        cur = rel.strip("/")
    else:
        target, cur = os.path.realpath(base_dir), ""
    try:
        names = sorted(os.listdir(target))
    except OSError as exc:
        return {"ok": False, "error": "目录不可读：%s" % exc}
    if not cur:
        names = [n for n in names if n in FILE_ROOTS]
    dirs: List[Dict[str, Any]] = []
    files: List[Dict[str, Any]] = []
    for name in names:
        if match and match.lower() not in name.lower():
            continue
        p = os.path.join(target, name)
        try:
            st = os.stat(p)
        except OSError:
            continue
        node = {
            "name": name,
            "path": ("%s/%s" % (cur, name)) if cur else name,
            "type": "dir" if os.path.isdir(p) else "file",
            "ts": _iso_from_epoch(st.st_mtime),
        }
        if node["type"] == "dir":
            dirs.append(node)
        else:
            node["size"] = st.st_size
            files.append(node)
    files.sort(key=lambda e: e["ts"], reverse=True)  # 新文件在前
    ordered = dirs + files
    return {
        "ok": True,
        "dir": cur,
        "parent": "/".join(cur.split("/")[:-1]) if cur else "",
        "roots": list(FILE_ROOTS),
        "entries": ordered[:limit],
        "count": len(ordered),
        "truncated": len(ordered) > limit,
    }


# ---------------------------------------------------------------- 目标图片时间轴
def _iso_from_epoch(epoch: float) -> str:
    from datetime import datetime

    return datetime.fromtimestamp(epoch).isoformat(timespec="milliseconds")


def _saved_gallery(
    base_dir: str,
    limit: int = 1000,
    cam: str = "",
    offset_sec: Optional[float] = None,
) -> Dict[str, Any]:
    """目标图片时间轴（ADR-008）：汇总 saved/<cam>/ 成对文件，最新 limit 条倒序返回。

    * 以 .jpg 为驱动（时间轴只展示图片；只有 .json 的留存不算条目）；
    * ts 优先取留存 JSON 的 ``_saved_at``（采样时写入的真实时钟，含偏移修正）；
      老文件没有该字段时退化为 文件 mtime + 时钟偏移(offset_sec)；
    * 只读操作，不修改任何文件；单个文件读取失败跳过（清理竞态下属正常）。
    """
    saved_root = os.path.join(base_dir, "saved")
    limit = max(1, min(int(limit), 5000))
    off = offset_sec or 0.0
    try:
        cams = sorted(
            n for n in os.listdir(saved_root) if os.path.isdir(os.path.join(saved_root, n))
        )
    except OSError:
        cams = []
    entries = []  # (mtime, cam, stem, jpg_path, json_path)
    for cname in cams:
        if not _safe_component(cname):
            continue
        d = os.path.join(saved_root, cname)
        try:
            # 递归一层日期目录（saved/<cam>/<YYYY-MM-DD>/），同时兼容旧的平铺文件
            for dirpath, _dirs, names in os.walk(d):
                for name in names:
                    if not name.endswith(".jpg"):
                        continue
                    jpg = os.path.join(dirpath, name)
                    try:
                        mtime = os.stat(jpg).st_mtime
                    except OSError:
                        continue
                    stem = name[:-4]
                    entries.append(
                        (mtime, cname, stem, jpg, os.path.join(dirpath, stem + ".json"))
                    )
        except OSError:
            continue
    cams_present = sorted({e[1] for e in entries})
    total = len(entries)
    if cam:
        entries = [e for e in entries if e[1] == cam]
    entries.sort(key=lambda e: e[0], reverse=True)  # 最新在前；ts 缺失时以其为排序依据
    records: List[Dict[str, Any]] = []
    for mtime, cname, stem, _jpg, js in entries[:limit]:
        ts = ""
        items: List[Dict[str, Any]] = []
        alert = False
        try:
            with open(js, encoding="utf-8") as fh:
                doc = json.load(fh)
            ts = str(doc.get("_saved_at") or "")
            alert = bool(doc.get("_alert"))
            raw_items = ((doc.get("results") or {}).get("items")) or []
            items = [
                {"label": it.get("label"), "score": it.get("score")}
                for it in raw_items
                if isinstance(it, dict)
            ][:6]
        except (OSError, json.JSONDecodeError, AttributeError):
            pass
        if not ts:
            ts = _iso_from_epoch(mtime + off)
        records.append(
            {
                "cam": cname,
                "stem": stem,
                "frame": stem + ".jpg",  # 与 /api/response 的 frame 约定一致
                "ts": ts,
                "n_items": len(items),
                "items": items,
                "alert": alert,
                "url": "/api/saved/img?cam=%s&frame=%s" % (cname, stem + ".jpg"),
            }
        )
    records.sort(key=lambda r: r["ts"], reverse=True)  # ISO 串字典序 = 时间序
    return {
        "records": records,
        "cams": cams_present,
        "total": total,
        "scanned": len(entries),
        "oldest": records[-1]["ts"] if records else "",
        "newest": records[0]["ts"] if records else "",
    }


# ---------------------------------------------------------------- 响应详情
def _stem_day(stem: str) -> str:
    """从帧名里的 ``YYYYMMDD_HHMMSS`` 取出 ``YYYY-MM-DD``；不匹配返回空串。"""
    m = re.search(r"(\d{8})_\d{6}", stem or "")
    if not m:
        return ""
    d = m.group(1)
    return "%s-%s-%s" % (d[:4], d[4:6], d[6:])


def _find_under(root: str, name: str, day: str = "") -> Optional[str]:
    """在 root 下定位 name：先平铺，再 ``<day>/``，最后递归兜底。

    raw/ 与 saved/ 从 2026-12-05 起按天分目录（``raw/<cam>/<YYYY-MM-DD>/``），
    这里同时兼容旧部署留下的平铺文件，老数据不需要迁移。
    """
    flat = os.path.join(root, name)
    if os.path.isfile(flat):
        return flat
    if day:
        cand = os.path.join(root, day, name)
        if os.path.isfile(cand):
            return cand
    try:
        for dirpath, _dirs, files in os.walk(root):
            if name in files:
                return os.path.join(dirpath, name)
    except OSError:
        pass
    return None


def _response_detail(
    cfg: ConsoleConfig, frame: str, cam: str, redetect: bool
) -> Dict[str, Any]:
    """单帧响应详情（ADR-006）。

    优先读 saved/<cam>/<stem>.json（SAVE_MODE 触发过才存在）；
    未留存且 redetect=1 时，用 raw/<cam>/<frame> 里的原帧重新调一次 AI 服务，
    拿完整响应（原帧在 200MB 环形缓冲内可回放近几小时）。
    """
    from ai_detect.detect import Detector, strip_result_image

    if not _safe_component(frame) or not _safe_component(cam):
        return {"ok": False, "error": "frame/cam 含非法字符"}
    stem = os.path.splitext(frame)[0]
    base = cfg.base_dir

    jpath = _find_under(os.path.join(base, "saved", cam), stem + ".json", _stem_day(stem))
    if jpath:
        try:
            with open(jpath, encoding="utf-8") as fh:
                doc = json.load(fh)
        except (OSError, json.JSONDecodeError) as exc:
            return {"ok": False, "error": "已留存响应读取失败：%s" % exc}
        img_data = ""
        img_rel = doc.get("_result_image")
        if img_rel:
            p = os.path.normpath(os.path.join(base, str(img_rel)))
            if p.startswith(base + os.sep):  # 防留存文件被改出工作区
                try:
                    with open(p, "rb") as fh:
                        img_data = "data:image/jpeg;base64," + base64.b64encode(fh.read()).decode()
                except OSError:
                    pass
        return {
            "ok": True,
            "source": "saved",
            "frame": frame,
            "cam": cam,
            "raw": doc,
            "result_image": img_data,
        }

    if not redetect:
        return {
            "ok": False,
            "saved": False,
            "error": "该帧未留存响应（SAVE_MODE 未触发或已被清理）；可点「重新检测」用原帧重调",
        }

    raw_path = _find_under(os.path.join(base, "raw", cam), frame, _stem_day(stem))
    try:
        with open(raw_path or "", "rb") as fh:
            jpeg = fh.read()
    except OSError:
        return {
            "ok": False,
            "saved": False,
            "error": "原帧不在 raw/ 环形缓冲（已被覆盖或路径不存在）：raw/%s/%s"
            % (cam, frame),
        }
    try:
        scfg = cfg.sampler_cfg
        det = Detector(scfg)
        res = det.detect(jpeg, frame)
    except Exception as exc:  # 配置错误/网络异常都不该打爆控制台
        return {"ok": False, "error": "重新检测失败：%s" % exc}
    if not res.ok:
        return {"ok": False, "error": "重新检测失败：%s" % res.error}
    payload = res.payload or {}
    items = ((payload.get("results") or {}).get("items")) or []
    img = det.decode_result_image(payload)
    return {
        "ok": True,
        "source": "redetect",
        "frame": frame,
        "cam": cam,
        "raw": strip_result_image(payload),
        "n_items": len(items),
        "items": [{k: it.get(k) for k in ("label", "score", "box") if k in it} for it in items],
        "elapsed_ms": payload.get("elapsed_ms"),
        "e2e_ms": res.wall_ms,
        "result_image": (
            "data:image/jpeg;base64," + base64.b64encode(img).decode() if img else ""
        ),
    }


# ---------------------------------------------------------------- HTTP 壳
class Handler(BaseHTTPRequestHandler):
    server_version = "m20-ai-console/" + __version__
    protocol_version = "HTTP/1.1"

    # ---- 基础工具 ----
    def _send_json(self, obj: Any, status: int = 200) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_html(self, text: str) -> None:
        body = text.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    # ---- 语言（ADR-013：中英适配；前端 api() 每次带 X-Lang 头）----
    def _lang(self) -> str:
        return i18n.pick_lang(self.headers)

    def _t(self, key: str, **params: Any) -> str:
        return i18n.fmt(key, self._lang(), **params)

    def _sep(self, kind: str) -> str:
        """列表/子句连接符按语言取：枚举 、/ , ；子句 ；/ ;。"""
        table = {
            "enum": ({"en": ", ", "zh": "、"}),
            "clause": ({"en": "; ", "zh": "；"}),
        }
        return table[kind][self._lang()]

    def _err(self, status: int, msg: str) -> None:
        self._send_json({"ok": False, "error": msg}, status)

    def _authorized(self) -> bool:
        token = self.server.cfg.token  # type: ignore[attr-defined]
        if not token:
            return True
        supplied = self.headers.get("X-Console-Token") or self._query().get("token", "")
        return supplied == token

    def _query(self) -> Dict[str, str]:
        from urllib.parse import parse_qs, urlparse

        parsed = urlparse(self.path)
        self._q = {k: v[0] for k, v in parse_qs(parsed.query).items()}
        return self._q

    def _body_json(self) -> Tuple[Optional[Dict[str, Any]], str]:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return None, self._t("err.cl_bad")
        if length <= 0:
            return {}, ""
        if length > 32 * 1024 * 1024:
            return None, self._t("err.body_big")
        raw = self.rfile.read(length)
        try:
            obj = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            return None, "JSON 解析失败：%s" % exc
        if not isinstance(obj, dict):
            return None, self._t("err.body_json")
        return obj, ""

    def log_message(self, fmt: str, *args: Any) -> None:  # 走 journal，不重复 stderr
        pass

    # ---- 路由 ----
    def do_GET(self) -> None:
        try:
            path = self.path.split("?", 1)[0]
            if path == "/":
                return self._get_index()  # 首页不校验 token，API 才校验
            if not self._authorized():
                return self._err(401, self._t("err.token"))
            if path == "/api/status":
                return self._get_status()
            if path == "/api/config":
                return self._get_config()
            if path == "/api/sources":
                return self._get_sources()
            if path == "/api/logs":
                return self._get_logs()
            if path == "/api/recent":
                return self._get_recent()
            if path == "/api/snapshot":
                return self._get_snapshot()
            if path == "/api/stream":
                return self._get_stream()
            if path == "/api/saved/img":
                return self._get_saved_img()
            if path == "/api/saved":
                return self._get_saved()
            if path == "/api/response":
                return self._get_response()
            if path == "/api/retention":
                return self._get_retention()
            if path == "/api/files":
                return self._get_files()
            if path == "/api/file":
                return self._get_file()
            self._err(404, "not found")
        except Exception as exc:  # 全局兜底：任何异常都不许打爆服务
            self._err(500, "%s: %s" % (type(exc).__name__, exc))

    def do_POST(self) -> None:
        try:
            path = self.path.split("?", 1)[0]
            if not self._authorized():
                return self._err(401, self._t("err.token"))
            if path == "/api/service":
                return self._post_service()
            if path == "/api/config":
                return self._post_config()
            if path == "/api/sources":
                return self._post_sources()
            if path == "/api/sources/discover":
                return self._post_sources_discover()
            if path == "/api/detect":
                return self._post_detect()
            if path == "/api/retention":
                return self._post_retention()
            self._err(404, "not found")
        except Exception as exc:
            self._err(500, "%s: %s" % (type(exc).__name__, exc))

    # ---- GET 实现 ----
    def _get_index(self) -> None:
        try:
            with open(INDEX_HTML, encoding="utf-8") as fh:
                self._send_html(fh.read())
        except OSError:
            self._err(500, self._t("err.index_missing"))

    def _get_status(self) -> None:
        cfg: ConsoleConfig = self.server.cfg  # type: ignore[attr-defined]
        scfg = cfg.sampler_cfg
        offset = self.server.cached_offset()  # type: ignore[attr-defined]
        frames, alerts = _today_counts(scfg.base_dir)
        self._send_json(
            {
                "ok": True,
                "version": __version__,
                "service": sysactions.service_status(service=cfg.unit_name),
                "clock_offset_sec": offset,
                "journal_bytes": sysactions.journal_disk_bytes(),
                "disk": _disk_stats(cfg),
                "frames_today": frames,
                "alerts_today": alerts,
                "sampler": {
                    "cap_id": scfg.cap_id,
                    "cameras": [c.name for c in scfg.enabled_cameras],
                    "fps": scfg.fps,
                    "base_dir": scfg.base_dir,
                },
            }
        )

    def _get_config(self) -> None:
        cfg: ConsoleConfig = self.server.cfg  # type: ignore[attr-defined]
        env = envfile.read_env(cfg.env_file)
        scfg = cfg.sampler_cfg
        ident = cfg.identity
        caps, cap_err = _capabilities(scfg)
        self._send_json(
            {
                "ok": True,
                "env": _redact(env),
                "effective": {
                    # 页面顶栏：显式 M20AI_PLATFORM_NAME > profile 兜底 > app_id
                    "platform_name": ident.platform_name,
                    "display": ident.display,
                    "profile": scfg.profile,
                    # 顶栏副标题：显式 M20AI_CONSOLE_SUB 优先，留空则由前端自动生成
                    "console_sub": (env.get("M20AI_CONSOLE_SUB") or "").strip(),
                    "cap_id": scfg.cap_id,
                    "cameras": [
                        {"name": c.name, "src": c.src} for c in scfg.cameras
                    ],
                    "fps": scfg.fps,
                    "alert_labels": list(scfg.alert_labels),
                    "alert_score": scfg.alert_score,
                    "params": scfg.params,
                    "ring_max_mb": round(scfg.ring_max_bytes / 1048576.0, 1),
                    "results_keep_days": scfg.results_keep_days,
                    "ts_offset_sec": scfg.ts_offset_sec,
                    "save_result_image": scfg.save_result_image,
                    "save_mode": scfg.save_mode,
                },
                "capabilities": caps,
                "capabilities_error": cap_err,
            }
        )

    def _get_sources(self) -> None:
        """当前视频源列表（ADR-016）。停用源也在列表里——UI 要能重新启用。"""
        cfg: ConsoleConfig = self.server.cfg
        sources, env = read_sources(cfg)
        scfg = cfg.sampler_cfg
        self._send_json(
            {
                "ok": True,
                "sources": [s.to_dict() for s in sources],
                "allow_local_device": bool(scfg.allow_local_device),
                "raw": (env.get("M20AI_SOURCES") or "").strip(),
                "fps_global": scfg.fps,
            }
        )

    def _get_logs(self) -> None:
        cfg: ConsoleConfig = self.server.cfg  # type: ignore[attr-defined]
        q = self._query()
        level = q.get("level", "all")
        if level not in logfilter.LEVELS:
            level = "all"
        try:
            n = int(q.get("n", "300"))
        except ValueError:
            n = 300
        lines = sysactions.journal_lines(n, service=cfg.unit_name)
        lines = logfilter.filter_lines(lines, level, q.get("q", ""))
        out = [{"raw": ln, "level": logfilter.classify(ln)} for ln in lines[-500:]]
        self._send_json({"ok": True, "lines": out, "total": len(lines)})

    def _get_recent(self) -> None:
        cfg: ConsoleConfig = self.server.cfg  # type: ignore[attr-defined]
        q = self._query()
        try:
            n = int(q.get("n", "12"))
        except ValueError:
            n = 12
        records = _recent_records(cfg.sampler_cfg.base_dir, n)
        self._send_json(
            {
                "ok": True,
                "records": list(reversed(records)),  # 最新在前
                "save_mode": cfg.sampler_cfg.save_mode,
            }
        )

    def _get_saved(self) -> None:
        cfg: ConsoleConfig = self.server.cfg  # type: ignore[attr-defined]
        q = self._query()
        try:
            n = int(q.get("n", "1000"))
        except ValueError:
            n = 1000
        scfg = cfg.sampler_cfg
        offset = self.server.cached_offset()  # type: ignore[attr-defined]
        if offset is None:
            offset = scfg.ts_offset_sec
        out = _saved_gallery(scfg.base_dir, n, q.get("cam", ""), offset)
        out["ok"] = True
        out["save_mode"] = scfg.save_mode
        self._send_json(out)

    def _get_saved_img(self) -> None:
        cfg: ConsoleConfig = self.server.cfg  # type: ignore[attr-defined]
        q = self._query()
        cam, frame = q.get("cam", ""), q.get("frame", "")
        if not _safe_component(cam) or not _safe_component(frame):
            return self._err(400, self._t("err.illegal_char"))
        stem = os.path.splitext(frame)[0]
        path = _find_under(
            os.path.join(cfg.sampler_cfg.base_dir, "saved", cam),
            stem + ".jpg",
            _stem_day(stem),
        )
        if not path:
            return self._err(404, self._t("err.img_gone"))
        try:
            with open(path, "rb") as fh:
                data = fh.read()
        except OSError:
            return self._err(404, self._t("err.img_gone"))
        self.send_response(200)
        self.send_header("Content-Type", "image/jpeg")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "private, max-age=3600")  # 留存文件不改写，可缓存
        self.end_headers()
        self.wfile.write(data)

    def _get_files(self) -> None:
        """只读目录列表（ADR-009）。"""
        cfg: ConsoleConfig = self.server.cfg  # type: ignore[attr-defined]
        q = self._query()
        try:
            n = int(q.get("n", "300") or 300)
        except ValueError:
            return self._err(400, self._t("err.n_int"))
        out = _file_list(
            cfg.sampler_cfg.base_dir, q.get("dir", ""), n, q.get("match", "")
        )
        self._send_json(out, 200 if out.get("ok") else 400)

    def _get_file(self) -> None:
        """单文件只读（ADR-009）：图片/JSON 直出，大文本用 tail=N 读末尾。"""
        cfg: ConsoleConfig = self.server.cfg  # type: ignore[attr-defined]
        q = self._query()
        rel = q.get("path", "")
        if not rel:
            return self._err(400, self._t("err.no_path"))
        full = _resolve_under(cfg.sampler_cfg.base_dir, rel)
        if full is None:
            return self._err(
                400, self._t("err.path_not_allowed", roots=", ".join(FILE_ROOTS))
            )
        if not os.path.isfile(full):
            return self._err(404, self._t("err.file_gone"))
        try:
            size = os.path.getsize(full)
            tail = int(q.get("tail", "0") or 0)
        except (OSError, ValueError):
            return self._err(400, self._t("err.bad_param"))
        try:
            if tail > 0:
                if tail > FILE_TAIL_MAX:
                    return self._err(
                        400, self._t("err.tail_max", n=FILE_TAIL_MAX)
                    )
                data = _tail_bytes(full, tail)
            else:
                if size > FILE_MAX_BYTES:
                    return self._err(
                        413,
                        self._t(
                            "err.file_too_big",
                            size="%.1f" % (size / 1048576.0),
                            max="%.0f" % (FILE_MAX_BYTES / 1048576.0),
                        ),
                    )
                with open(full, "rb") as fh:
                    data = fh.read()
        except OSError as exc:
            return self._err(500, self._t("err.read_fail", e=exc))
        ctype = _FILE_EXT_TYPES.get(
            os.path.splitext(full)[1].lower(), "application/octet-stream"
        )
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        if q.get("dl", "0") == "1":
            self.send_header(
                "Content-Disposition", 'attachment; filename="%s"' % os.path.basename(full)
            )
        self.end_headers()
        self.wfile.write(data)

    def _get_response(self) -> None:
        cfg: ConsoleConfig = self.server.cfg  # type: ignore[attr-defined]
        q = self._query()
        frame = q.get("frame", "")
        cam = q.get("cam", "front")
        if not frame:
            return self._err(400, self._t("err.no_frame"))
        redetect = q.get("redetect", "0") == "1"
        out = _response_detail(cfg, frame, cam, redetect)
        if not out.get("ok"):
            status = 404 if out.get("saved") is False else 400
            return self._err(status, out.get("error") or self._t("err.query_fail"))
        self._send_json(out)

    def _get_snapshot(self) -> None:
        """相机画面：raw/ 最新帧优先，ffmpeg 单次抓帧兜底（ADR-012）。"""
        from ai_detect.snapshot import snapshot_frame

        cfg: ConsoleConfig = self.server.cfg  # type: ignore[attr-defined]
        cam = (self._query().get("cam") or "").strip()
        out = snapshot_frame(cfg.sampler_cfg, cam or None)
        if not out.get("ok"):
            code = 400 if out.get("bad_request") else 502
            if out.get("code"):
                params = {k: out[k] for k in ("cam", "cams", "src") if k in out}
                if isinstance(params.get("cams"), list):
                    params["cams"] = self._sep("enum").join(params["cams"])
                msg = self._t("snap." + str(out["code"]), **params)
            else:
                msg = out.get("error") or ""
            return self._err(code, msg or self._t("err.snap_fail"))
        self._send_json(out)

    def _get_stream(self) -> None:
        """相机画面 · 实时流（MJPEG over HTTP）。

        浏览器不能直接播 RTSP，因此由服务端拉流并转成
        ``multipart/x-mixed-replace``：``<img src="/api/stream?cam=x">`` 就能连续出画。
        每路一个常驻 ffmpeg + 一个 HTTP 连接，并发上限 2 路（目标机还要跑导航）。
        """
        import subprocess

        from ai_detect.capture import build_stream_cmd

        cfg: ConsoleConfig = self.server.cfg  # type: ignore[attr-defined]
        cam_name = (self._query().get("cam") or "").strip()
        cams = {c.name: c for c in cfg.sampler_cfg.enabled_cameras}
        if not cam_name or cam_name not in cams:
            return self._err(400, self._t("err.stream_cam"))
        try:
            fps = float(self._query().get("fps") or 5)
            width = int(self._query().get("w") or 640)
        except ValueError:
            fps, width = 5.0, 640
        fps = min(max(fps, 1.0), 15.0)
        width = min(max(width, 320), 1280)

        slots = self.server.stream_slots  # type: ignore[attr-defined]
        if not slots.acquire(blocking=False):
            return self._err(503, self._t("err.stream_busy"))
        proc = None
        try:
            cmd = build_stream_cmd(cams[cam_name], cfg.sampler_cfg, fps=fps, width=width)
            try:
                proc = subprocess.Popen(
                    cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0
                )
            except OSError:
                return self._err(503, self._t("err.stream_fail"))

            buf = bytearray()

            def next_frame() -> Optional[bytes]:
                """从 ffmpeg 的 mjpeg pipe 按 ``FFD8..FFD9`` 切一帧（阻塞）。"""
                while True:
                    start = buf.find(b"\xff\xd8")
                    if start >= 0:
                        end = buf.find(b"\xff\xd9", start + 2)
                        if end >= 0:
                            frame = bytes(buf[start : end + 2])
                            del buf[: end + 2]
                            return frame
                        del buf[:start]
                    elif len(buf) > 1:
                        del buf[:-1]
                    chunk = proc.stdout.read(65536)  # type: ignore[union-attr]
                    if not chunk:
                        return None
                    buf.extend(chunk)

            first = next_frame()
            if first is None:
                return self._err(502, self._t("err.stream_fail"))
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            for frame in [first]:
                self._write_frame(frame)
            while True:
                frame = next_frame()
                if frame is None:
                    break
                self._write_frame(frame)
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass  # 浏览器关掉 <img> / 切走页面：正常断开，安静收尾
        finally:
            if proc is not None:
                try:
                    proc.kill()
                    proc.wait(timeout=3)
                except Exception:
                    pass
            slots.release()

    def _write_frame(self, frame: bytes) -> None:
        """写一个 multipart part（一次 write 拼好，避免多段写被中断造成半帧）。"""
        self.wfile.write(
            b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
            + str(len(frame)).encode()
            + b"\r\n\r\n"
            + frame
            + b"\r\n"
        )
        self.wfile.flush()

    def _get_retention(self) -> None:
        cfg: ConsoleConfig = self.server.cfg  # type: ignore[attr-defined]
        scfg = cfg.sampler_cfg
        self._send_json(
            {
                "ok": True,
                "ring_max_mb": round(scfg.ring_max_bytes / 1048576.0, 1),
                "results_keep_days": scfg.results_keep_days,
                "save_mode": scfg.save_mode,
                "alert_labels": list(scfg.alert_labels),
                "alert_score": scfg.alert_score,
                "label_stats": _label_stats(cfg.base_dir),
                "saved_max_mb": round(scfg.saved_max_bytes / 1048576.0, 1),
                "saved_keep_days": scfg.saved_keep_days,
                "journal_bytes": sysactions.journal_disk_bytes(),
                "journal_service": sysactions.journal_service_usage(cfg.unit_name),
                "journald_managed": _read_journald_block(),
                "logrotate_rotate": _read_logrotate_rotate(),
                "note": self._t("ret.note"),
            }
        )

    # ---- POST 实现 ----
    def _post_service(self) -> None:
        cfg: ConsoleConfig = self.server.cfg  # type: ignore[attr-defined]
        body, err = self._body_json()
        if err:
            return self._err(400, err)
        action = str(body.get("action", ""))
        ok, msg = sysactions.service_action(action, cfg.helper)
        if not ok:
            return self._err(500, msg or self._t("svc.fail"))
        self._send_json({"ok": True, "action": action, "detail": msg})

    def _restart_note(self, restart: bool) -> str:
        """改动后的重启说明。语义与 POST /api/config 完全一致（ADR-010：
        采集运行中才重启使其生效；采集关着**绝不拉起**，只提示下次生效）。"""
        cfg: ConsoleConfig = self.server.cfg  # type: ignore[attr-defined]
        if not restart:
            return self._t("cfg.no_restart")
        active = sysactions.service_is_active(service=cfg.unit_name)
        if active is True:
            ok, msg = sysactions.service_action("restart", cfg.helper)
            return self._t("cfg.restarted") if ok else self._t("cfg.restart_fail", msg=msg)
        if active is False:
            return self._t("cfg.not_running")
        return self._t("cfg.unknown_state")

    def _post_config(self) -> None:
        cfg: ConsoleConfig = self.server.cfg  # type: ignore[attr-defined]
        body, err = self._body_json()
        if err:
            return self._err(400, err)
        updates = body.get("updates")
        if not isinstance(updates, dict) or not updates:
            return self._err(400, self._t("err.updates_obj"))
        clean = {str(k): str(v) for k, v in updates.items()}
        if not all(k.startswith("M20AI_") for k in clean):
            return self._err(400, self._t("err.m20ai_only"))
        current = envfile.read_env(cfg.env_file)
        ok, errors = envfile.validate_env(current, clean)
        if not ok:
            return self._err(400, self._t("err.validate", detail=self._sep("clause").join(errors)))
        try:
            envfile.set_env_keys(cfg.env_file, clean)
        except (OSError, ValueError) as exc:
            return self._err(500, self._t("err.env_write", e=exc))
        restart = bool(body.get("restart", True))
        detail = self._t("cfg.written") + self._restart_note(restart)
        self._send_json({"ok": True, "detail": detail, "applied": sorted(clean)})

    def _post_sources(self) -> None:
        """视频源增删改启停（ADR-016）。

        闭环：读当前源（老部署无 M20AI_SOURCES 时用生效 cameras 兜底）
        → 列表运算 → dump_sources 整份序列化 → validate_env 合并整份校验
        → 落盘 →（按需）重启采集。网页保存与手写 env 走同一条校验路径，
        非法配置绝不落盘。
        """
        cfg: ConsoleConfig = self.server.cfg  # type: ignore[attr-defined]
        body, err = self._body_json()
        if err:
            return self._err(400, err)
        action = str(body.get("action", "")).strip().lower()
        if action not in SOURCE_ACTIONS:
            return self._err(
                400, self._t("src.action_bad", actions="/".join(SOURCE_ACTIONS))
            )
        name = str(body.get("name", "")).strip()
        if not name:
            return self._err(400, self._t("src.name_required"))
        if not NAME_RE.match(name):
            return self._err(400, self._t("src.name_bad", name=name))

        sources, _env = read_sources(cfg)
        if action == "add" and any(s.name == name for s in sources):
            return self._err(400, self._t("src.dup", name=name))
        if action == "remove" and len(sources) <= 1:
            return self._err(400, self._t("src.last_one"))

        # fps 归一：float 或 None（清空 = 继承全局）；非数字早拒，消息可操作
        fps_raw = body.get("fps")
        if fps_raw not in (None, "") and action in ("add", "update"):
            try:
                body["fps"] = float(fps_raw)
            except (TypeError, ValueError):
                return self._err(400, self._t("src.fps_bad", v=fps_raw))

        try:
            new_sources = mutate_sources(sources, action, body)
            raw_text = dump_sources(new_sources)
        except ConfigError as exc:
            return self._err(400, str(exc))
        if not new_sources:  # 兜底：任何路径都不许把源列表清空
            return self._err(400, self._t("src.last_one"))

        current = envfile.read_env(cfg.env_file)
        ok, errors = envfile.validate_env(current, {"M20AI_SOURCES": raw_text})
        if not ok:
            return self._err(400, self._t("err.validate", detail=self._sep("clause").join(errors)))
        try:
            envfile.set_env_keys(cfg.env_file, {"M20AI_SOURCES": raw_text})
        except (OSError, ValueError) as exc:
            return self._err(500, self._t("err.env_write", e=exc))

        detail = self._t("src.written") + self._restart_note(bool(body.get("restart", True)))
        self._send_json(
            {
                "ok": True,
                "sources": [s.to_dict() for s in new_sources],
                "raw": raw_text,
                "detail": detail,
            }
        )

    def _post_sources_discover(self) -> None:
        """三级发现器入口（ADR-016 §3）：local / auto / host:<ip>[:port]。

        只读探测（读配置 + 起短命 ffmpeg/curl 探测），不改任何配置；
        候选列表连同 verdict 一起返回，勾选后再走 POST /api/sources 落盘。
        """
        cfg: ConsoleConfig = self.server.cfg  # type: ignore[attr-defined]
        body, err = self._body_json()
        if err:
            return self._err(400, err)
        scope = str(body.get("scope", "local")).strip() or "local"
        if not _SCOPE_RE.match(scope):
            return self._err(400, self._t("src.scope_bad"))
        try:
            timeout = float(body.get("timeout_s", 3.0))
            budget = float(body.get("budget_s", 20.0))
        except (TypeError, ValueError):
            return self._err(400, self._t("src.timeout_bad"))
        paths = body.get("paths")
        if isinstance(paths, str):
            paths = [p.strip() for p in paths.split(",") if p.strip()]
        elif isinstance(paths, (list, tuple)):
            paths = [str(p).strip() for p in paths if str(p).strip()]
        else:
            paths = []
        scfg = cfg.sampler_cfg
        out = discover_sources(
            scope=scope,
            ffmpeg_bin=scfg.ffmpeg_bin,
            paths=list(paths)[:64],
            base_dir=scfg.base_dir,
            timeout=min(max(timeout, 0.5), 10.0),
            budget_s=min(max(budget, 1.0), 60.0),
        )
        out["ok"] = True
        self._send_json(out)

    def _post_detect(self) -> None:
        cfg: ConsoleConfig = self.server.cfg  # type: ignore[attr-defined]
        q = self._query()
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return self._err(400, self._t("err.cl_bad"))
        if length <= 0 or length > 20 * 1024 * 1024:
            return self._err(400, self._t("err.img_size"))
        jpeg = self.rfile.read(length)
        try:
            result = detect_single_frame(
                cfg.sampler_cfg,
                jpeg,
                cap=q.get("cap", ""),
                include_image=q.get("include_image", "1") != "0",
                save=q.get("save", "0") == "1",
                clock_offset=self.server.cached_offset(),  # type: ignore[attr-defined]
            )
        except Exception as exc:
            return self._err(500, self._t("err.detect_fail", e=exc))
        if not result.get("ok"):
            return self._err(502, result.get("error") or self._t("err.detect_bad"))
        self._send_json(result)

    def _post_retention(self) -> None:
        cfg: ConsoleConfig = self.server.cfg  # type: ignore[attr-defined]
        body, err = self._body_json()
        if err:
            return self._err(400, err)
        notes: List[str] = []
        restart_collect = bool(body.get("restart_collect"))

        # ---- env 级（ring / results keep / save mode / 关注目标）----
        env_updates = {}
        if "ring_max_mb" in body:
            env_updates["M20AI_RING_MAX_MB"] = str(body["ring_max_mb"])
        if "results_keep_days" in body:
            env_updates["M20AI_RESULTS_KEEP_DAYS"] = str(body["results_keep_days"])
        if "saved_max_mb" in body:
            env_updates["M20AI_SAVED_MAX_MB"] = str(body["saved_max_mb"])
        if "saved_keep_days" in body:
            env_updates["M20AI_SAVED_KEEP_DAYS"] = str(body["saved_keep_days"])
        if "save_mode" in body:
            mode = str(body["save_mode"]).strip().lower()
            if mode not in ("off", "alert", "any", "all"):
                return self._err(400, self._t("err.save_mode"))
            env_updates["M20AI_SAVE_MODE"] = mode
        if "alert_labels" in body:
            raw = body["alert_labels"]
            if isinstance(raw, (list, tuple)):
                labels = [str(x).strip() for x in raw]
            else:
                labels = [s.strip() for s in str(raw).split(",")]
            uniq: List[str] = []
            for s in labels:
                if s and s not in uniq:
                    uniq.append(s)
            if len(uniq) > _LABEL_MAX:
                return self._err(
                    400,
                    self._t("err.labels_max", max=_LABEL_MAX, n=len(uniq)),
                )
            bad = [s for s in uniq if not _LABEL_RE.match(s)]
            if bad:
                return self._err(
                    400,
                    self._t("err.label_bad", bad=self._sep("enum").join(bad[:5])),
                )
            env_updates["M20AI_ALERT_LABELS"] = ",".join(uniq)
        if "alert_score" in body:
            env_updates["M20AI_ALERT_SCORE"] = str(body["alert_score"]).strip()
        if env_updates:
            current = envfile.read_env(cfg.env_file)
            ok, errors = envfile.validate_env(current, env_updates)
            if not ok:
                return self._err(400, self._t("err.validate", detail=self._sep("clause").join(errors)))
            try:
                envfile.set_env_keys(cfg.env_file, env_updates)
            except (OSError, ValueError) as exc:
                return self._err(500, self._t("err.env_write", e=exc))
            if not restart_collect:
                notes.append(self._t("ret.env_written"))

        # ---- root 级（helper）----
        if "journal_vacuum" in body:
            fields = body["journal_vacuum"] or {}
            err = sysactions.check_vacuum(fields)
            if err:
                return self._err(400, err)
            ok, msg = sysactions.call_helper(
                "journal-vacuum", fields, cfg.base_dir, cfg.helper
            )
            notes.append(self._t("helper.vacuum_ok") if ok else self._t("helper.vacuum_fail", msg=msg))
        if "journald_limits" in body:
            fields = body["journald_limits"] or {}
            err = sysactions.check_journald_limits(fields)
            if err:
                return self._err(400, err)
            ok, msg = sysactions.call_helper(
                "journald-limits", fields, cfg.base_dir, cfg.helper
            )
            notes.append(self._t("helper.journald_ok") if ok else self._t("helper.journald_fail", msg=msg))
        if "logrotate_rotate" in body:
            fields = {"rotate": str(body["logrotate_rotate"])}
            err = sysactions.check_logrotate(fields)
            if err:
                return self._err(400, err)
            ok, msg = sysactions.call_helper(
                "logrotate-rotate", fields, cfg.base_dir, cfg.helper
            )
            notes.append(self._t("helper.logrotate_ok") if ok else self._t("helper.logrotate_fail", msg=msg))

        # ---- 数据清空（停采集 → 清空 → 恢复原状态；ADR-011）----
        kinds: List[str] = []
        if "purge" in body:
            raw_kinds = body["purge"]
            if not isinstance(raw_kinds, list) or not raw_kinds:
                return self._err(
                    400,
                    self._t("err.purge_array", scopes="/".join(PURGE_SCOPES)),
                )
            badk = [str(k) for k in raw_kinds if str(k) not in PURGE_SCOPES]
            if badk:
                return self._err(
                    400,
                    self._t(
                        "err.purge_kind",
                        bad=self._sep("enum").join(badk),
                        scopes="/".join(PURGE_SCOPES),
                    ),
                )
            for k in raw_kinds:
                if str(k) not in kinds:
                    kinds.append(str(k))
        if body.get("spool_clear") and "spool" not in kinds:  # 兼容旧字段
            kinds.append("spool")
        purged = False
        if kinds:
            ok, msg = _purge_with_restart(cfg, kinds, lang=self._lang())
            if not ok:
                return self._err(500, msg)
            notes.append(msg)
            purged = True
            _label_stats_cache["base"] = ""  # 今日标签统计缓存立即失效

        # ---- 采集重启（让 env 级改动即时生效；purge 已恢复过采集则跳过）----
        if restart_collect and not purged:
            active = sysactions.service_is_active(service=cfg.unit_name)
            if active is True:
                ok, msg = sysactions.service_action("restart", cfg.helper)
                if ok:
                    notes.append(
                        self._t("ret.restarted_env") if env_updates else self._t("ret.restarted")
                    )
                else:
                    notes.append(self._t("ret.restart_fail", msg=msg))
            elif active is False:
                notes.append(self._t("ret.not_running"))
            else:
                notes.append(self._t("ret.unknown_state"))

        if not notes:
            return self._err(400, self._t("err.nothing"))
        self._send_json({"ok": True, "notes": notes})


# ---------------------------------------------------------------- journald/logrotate 读取
def _read_journald_block() -> Dict[str, str]:
    """读 journald.conf 里控制台管理的标记块。"""
    out: Dict[str, str] = {}
    try:
        with open("/etc/systemd/journald.conf", encoding="utf-8") as fh:
            text = fh.read()
    except OSError:
        return out
    m = re_search_block(text)
    for line in m.splitlines():
        if "=" in line and not line.strip().startswith("#"):
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def re_search_block(text: str) -> str:
    m = re.search(
        r"# m20-ai-console managed begin\n(.*?)# m20-ai-console managed end",
        text,
        re.S,
    )
    return m.group(1) if m else ""


def _read_logrotate_rotate() -> Optional[int]:
    try:
        with open("/etc/logrotate.d/m20-ai-detect", encoding="utf-8") as fh:
            text = fh.read()
    except OSError:
        return None
    m = re.search(r"^\s*rotate\s+(\d+)", text, re.M)
    return int(m.group(1)) if m else None


# ---------------------------------------------------------------- 入口
class Console(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, cfg: ConsoleConfig) -> None:
        self.cfg = cfg
        self._offset_cache: Tuple[float, Optional[float]] = (0.0, None)
        # 实时流并发上限：每路一个常驻 ffmpeg，目标机（103）还要跑导航与定位
        self.stream_slots = threading.Semaphore(2)
        super().__init__((cfg.bind, cfg.port), Handler)

    def cached_offset(self) -> Optional[float]:
        """时钟偏移缓存 60s（每次 status 都测会浪费 AI 服务配额）。"""
        now = time.time()
        ts, val = self._offset_cache
        if now - ts > 60:
            val = self._measure_offset()
            self._offset_cache = (now, val)
        return val

    def _measure_offset(self) -> Optional[float]:
        try:
            from ai_detect.detect import measure_clock_offset

            return measure_clock_offset(self.cfg.sampler_cfg)
        except Exception:
            return None


def main(argv: Optional[List[str]] = None) -> int:
    cfg = ConsoleConfig()
    srv = Console(cfg)
    print(
        "m20-ai-console v%s listening on %s:%d (token %s)"
        % (__version__, cfg.bind, cfg.port, "on" if cfg.token else "off"),
        flush=True,
    )
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
