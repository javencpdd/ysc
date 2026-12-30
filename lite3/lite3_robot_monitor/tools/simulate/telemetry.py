"""Send deterministic synthetic fixtures only to the process-owned loopback pair."""

import asyncio
import json
from pathlib import Path

FIXTURE = Path(__file__).resolve().parents[2] / "tests/fixtures/telemetry/samples.json"
PACKETS = {name: bytes.fromhex(data) for name, data in json.loads(FIXTURE.read_text()).items()}


async def send_samples(pair, done, period=0.05):
    if not 0.02 <= period <= 2:
        raise ValueError("样本周期超限")
    while not done.is_set():
        for packet in PACKETS.values():
            pair.inject(packet)
        await asyncio.sleep(period)
