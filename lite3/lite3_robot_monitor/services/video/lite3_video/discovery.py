"""Temporary LAN STUN binding for the browser behind the robot AP's NAT.

GStreamer 1.16 cannot resolve a host-only mDNS candidate across this hotspot.
No TURN, no relay allocations. Only the address observed on authenticated WSS
can request its own mapping, and only during its short negotiation window.
"""

import asyncio
import ipaddress
import struct
import time

from aioice import stun
from lite3_contracts.errors import require


class Binding(asyncio.DatagramProtocol):
    def __init__(self, allowed):
        self.allowed = allowed
        self.transport = None
        self.hits = 0

    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, packet, address):
        if not 20 <= len(packet) <= 512 or packet[:2] != b"\x00\x01" or packet[4:8] != b"\x21\x12\xa4\x42":
            return
        now = time.monotonic()
        if self.hits >= 64 or not any(
            ip == address[0] and until > now for ip, until in self.allowed.values()
        ):
            return
        try:
            message = stun.parse_message(packet)
            if message.message_method != stun.Method.BINDING or message.message_class != stun.Class.REQUEST:
                return
            response = stun.Message(
                stun.Method.BINDING, stun.Class.RESPONSE, transaction_id=message.transaction_id
            )
            response.attributes["XOR-MAPPED-ADDRESS"] = address
            self.transport.sendto(bytes(response), address)
            self.hits += 1
        except (ValueError, IndexError, KeyError, struct.error, UnicodeError, AssertionError):
            return


class Discovery:
    def __init__(self, config):
        self.host = config["ice_address"]
        self.port = config["discovery_port"]
        self.allowed = {}
        self.transport = None
        self.lock = None

    async def open(self, sid, ip):
        try:
            addr = ipaddress.IPv4Address(ip)
        except ValueError:
            return None
        require(addr.is_private, "local", "视频仅可在机器人局域网观看", 403)
        if self.lock is None:
            self.lock = asyncio.Lock()
        async with self.lock:
            if self.transport is None:
                self.transport, _ = await asyncio.get_running_loop().create_datagram_endpoint(
                    lambda: Binding(self.allowed), local_addr=(self.host, self.port)
                )
            self.allowed[sid] = (str(addr), time.monotonic() + 6)
            return f"stun:{self.host}:{self.port}"

    def remove(self, sid=None):
        self.allowed.pop(sid, None)
        now = time.monotonic()
        for key, (_, until) in list(self.allowed.items()):
            if until <= now:
                del self.allowed[key]
        if not self.allowed and self.transport:
            self.transport.close()
            self.transport = None
