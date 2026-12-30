"""Only admit local Lite3 IPv4 telemetry from the configured motion computer.

The application uses a Linux datagram packet socket to share *received* business
data with the vendor ROS transfer. It never binds the vendor's UDP endpoint.
"""

import ctypes
import socket
import struct

PORT = 43897
MAX_BYTES = 20 + 8 + 220
IPV4 = 0x0800


class Rule(ctypes.Structure):
    _fields_ = [
        ("op", ctypes.c_ushort),
        ("yes", ctypes.c_ubyte),
        ("no", ctypes.c_ubyte),
        ("arg", ctypes.c_uint),
    ]


class Program(ctypes.Structure):
    _fields_ = [("size", ctypes.c_ushort), ("rules", ctypes.POINTER(Rule))]


def attach(sock, source):
    # Fixed Linux socket filter. Drop the camera feed and all other traffic
    # in the kernel, before allocating Python objects. Only regular IPv4/UDP.
    # BPF word loads use network byte order. The Lite3 code is little-endian.
    # Reject unrelated high-rate vendor streams before they occupy the socket queue.
    checks = ((0x30, 0, 0x45), (0x30, 9, socket.IPPROTO_UDP),
              (0x20, 12, int.from_bytes(source, "big")), (0x28, 22, PORT))
    codes = (0x0901, 0x0902, 0x0903)
    program = []
    reject = 2 * len(checks) + 1 + len(codes)
    for op, offset, expected in checks:
        program.append(Rule(op, 0, 0, offset))
        program.append(Rule(0x15, 0, reject - len(program) - 1, expected))
    program.append(Rule(0x20, 0, 0, 28))
    for code in codes:
        wire = int.from_bytes(code.to_bytes(4, "little"), "big")
        program.append(Rule(0x15, reject - len(program), 0, wire))
    program.extend((Rule(0x06, 0, 0, 0), Rule(0x06, 0, 0, MAX_BYTES)))
    rules = (Rule * len(program))(*program)
    sock.setsockopt(
        socket.SOL_SOCKET, getattr(socket, "SO_ATTACH_FILTER", 26), bytes(Program(len(rules), rules))
    )


def business_data(packet, source):
    if (
        len(packet) < 28
        or len(packet) > MAX_BYTES
        or packet[0] != 0x45
        or packet[9] != 17
        or packet[12:16] != source
        or packet[6] & 0x3F
        or packet[7]
    ):
        return None
    total = struct.unpack_from("!H", packet, 2)[0]
    port, size = struct.unpack_from("!HH", packet, 22)
    if total != len(packet) or port != PORT or size + 20 != total:
        return None
    return packet[28:]
