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
    rules = (Rule * 10)(
        Rule(0x30, 0, 0, 0),
        Rule(0x15, 0, 7, 0x45),
        Rule(0x30, 0, 0, 9),
        Rule(0x15, 0, 5, socket.IPPROTO_UDP),
        Rule(0x20, 0, 0, 12),
        Rule(0x15, 0, 3, int.from_bytes(source, "big")),
        Rule(0x28, 0, 0, 22),
        Rule(0x15, 0, 1, PORT),
        Rule(0x06, 0, 0, MAX_BYTES),
        Rule(0x06, 0, 0, 0),
    )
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
