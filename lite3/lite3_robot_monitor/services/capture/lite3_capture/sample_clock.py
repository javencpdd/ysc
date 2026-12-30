"""Convert the original kernel receive time before queueing or decoding."""

import socket
import struct
import time

TIMESTAMP_NS = getattr(socket, "SO_TIMESTAMPNS", 35)
STAMP = struct.Struct("@ll")


def sample_clock(records, wall=time.time_ns, monotonic=time.monotonic_ns):
    now = monotonic()
    current = wall()
    for level, kind, data in records:
        if level == socket.SOL_SOCKET and kind == TIMESTAMP_NS and len(data) >= STAMP.size:
            sec, nsec = STAMP.unpack_from(data)
            stamp = sec * 1_000_000_000 + nsec
            delay = current - stamp
            if not 0 <= delay < 500_000_000:
                return None
            return now - delay, stamp / 1e9
    return None
