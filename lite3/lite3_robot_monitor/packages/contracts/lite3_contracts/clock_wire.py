"""Small authenticated messages between one 103 gateway and its paired 120 time service."""

import hashlib
import hmac
import json
from pathlib import Path

PORT = 46423
MAX_LINE = 1024
MAX_STEP_MS = 31 * 86400000


def read_key(path):
    key = Path(path).read_bytes()
    if len(key) != 32:
        raise ValueError("invalid clock pairing file")
    return key


def valid_target(epoch_ms, now_ms):
    return (
        type(epoch_ms) is int
        and 1672531200000 <= epoch_ms < 4102444800000
        and abs(epoch_ms - now_ms) <= MAX_STEP_MS
    )


def encode(key, kind, fields):
    body = json.dumps(fields, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")
    tag = hmac.new(key, kind.encode("ascii") + b"|" + body, hashlib.sha256).hexdigest()
    return tag.encode("ascii") + b" " + body + b"\n"


def decode(key, kind, line):
    if not line.endswith(b"\n") or len(line) > MAX_LINE:
        raise ValueError("invalid clock message")
    tag, _, body = line[:-1].partition(b" ")
    expected = hmac.new(key, kind.encode("ascii") + b"|" + body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(tag, expected.encode("ascii")):
        raise ValueError("clock pairing mismatch")
    fields = json.loads(body)
    if not isinstance(fields, dict):
        raise ValueError("invalid clock payload")
    return fields
