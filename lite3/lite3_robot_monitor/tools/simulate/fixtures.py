#!/usr/bin/env python3
"""Offline golden fixture generator. No sockets and no ROS dependencies."""

import json
import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def frames():
    state = struct.pack(
        "<iiiI18dIB3xIidi4B2d",
        6,
        2,
        16,
        0,
        90,
        -45,
        30,
        0.01,
        0.02,
        0.03,
        0.2,
        -0.3,
        9.8,
        1.0,
        2.0,
        0.25,
        0.11,
        0.22,
        0.33,
        0.44,
        0.55,
        0.66,
        0x12,
        1,
        0x80000003,
        2,
        0.63,
        -12,
        1,
        0,
        1,
        0,
        0.88,
        -1.0,
    )
    for code, data in (
        (0x0901, state),
        (0x0902, struct.pack("<12d", *(i * 0.1 for i in range(-6, 6)))),
        (0x0903, struct.pack("<12d", *([0.0] * 12))),
    ):
        yield f"0x{code:04X}", struct.pack("<3I", code, len(data), 1) + data


def save():
    path = ROOT / "tests/fixtures/telemetry"
    path.mkdir(exist_ok=True, parents=True)
    (path / "samples.json").write_text(json.dumps({name: p.hex() for name, p in frames()}, indent=2) + "\n")


if __name__ == "__main__":
    save()
