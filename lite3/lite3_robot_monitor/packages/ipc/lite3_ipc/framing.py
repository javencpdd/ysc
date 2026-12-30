"""One bounded UTF-8 JSON object per line. Reject non-standard JSON and duplicate keys."""

import json
import math

from lite3_contracts.errors import Problem

MAX_BYTES = 65536


def _pairs(values):
    item = dict(values)
    if len(item) != len(values):
        raise ValueError("duplicate key")
    return item


def _number(text):
    n = float(text)
    if not math.isfinite(n):
        raise ValueError("nonfinite")
    return n


def encode(data):
    try:
        raw = json.dumps(data, allow_nan=False, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    except (TypeError, ValueError, RecursionError) as exc:
        raise Problem("encode", "本地消息编码失败") from exc
    if len(raw) >= MAX_BYTES:
        raise Problem("too_large", "本地消息过大", 413)
    return raw + b"\n"


def decode(raw):
    if len(raw) > MAX_BYTES or not raw.endswith(b"\n"):
        raise Problem("framing", "本地消息长度或边界错误")
    try:
        obj = json.loads(
            raw.decode("utf-8"), parse_constant=_number, parse_float=_number, object_pairs_hook=_pairs
        )
        if not isinstance(obj, dict):
            raise ValueError("object required")
        return obj
    except (ValueError, RecursionError) as exc:
        raise Problem("invalid_json", "本地消息格式错误") from exc
