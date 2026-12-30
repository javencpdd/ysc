"""Velocities are finite, sign-adjusted once, and limited before encoding."""

import math

from lite3_contracts.errors import require

ZERO = (0.0, 0.0, 0.0)
MAXIMA = (1.0, 0.5, 1.5)


def finite(value):
    return type(value) in (int, float) and -1e9 <= value <= 1e9 and math.isfinite(value)


def clamp(values, limits, invert):
    require(
        isinstance(values, (list, tuple)) and len(values) == 3 and all(map(finite, values)),
        "velocity",
        "速度必须是三个有效的有限数值",
    )
    return tuple(
        max(-cap, min(cap, -val if flip else val)) + 0.0 for val, cap, flip in zip(values, limits, invert)
    )


def check_settings(config):
    limits, flips = config["limits"], config["invert"]
    if (
        len(limits) != 3
        or len(flips) != 3
        or any(type(x) is not bool for x in flips)
        or not all(finite(v) and 0 < v <= cap for v, cap in zip(limits, MAXIMA))
        or type(config["commissioned"]) is not bool
    ):
        raise ValueError("控制轴配置无效")
    times = [config[x] for x in ("heartbeat_seconds", "velocity_seconds", "lease_seconds")]
    if not all(map(finite, times)) or not (
        0.05 <= times[0] <= 0.4 and 0.1 <= times[1] <= 0.5 and 1 <= times[2] <= 10
    ):
        raise ValueError("心跳和有效期配置无效")
