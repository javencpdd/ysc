"""One nonblocking, receive-only input for the vendor telemetry port."""

import socket
import struct
from .frame_filter import IPV4, MAX_BYTES, attach, business_data
from .sample_clock import TIMESTAMP_NS, STAMP, sample_clock


class Receiver:
    def __init__(self, runtime, config):
        self.source = socket.inet_aton(runtime.device["motion_ip"])
        self.interface = config["interface"]
        self.device = None

    def open(self):
        if self.device is not None:
            return
        s = socket.socket(socket.AF_PACKET, socket.SOCK_DGRAM, 0)
        try:
            attach(s, self.source)
            s.setsockopt(socket.SOL_SOCKET, TIMESTAMP_NS, 1)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 262144)
            s.setblocking(False)
            s.bind((self.interface, IPV4))
            self.device = s
        except BaseException:
            s.close()
            raise

    def drain(self, broker):
        for _ in range(256):
            try:
                packet, records, flags, address = self.device.recvmsg(
                    MAX_BYTES, socket.CMSG_SPACE(STAMP.size)
                )
            except BlockingIOError:
                return False
            if address[2] != socket.PACKET_HOST or flags & (socket.MSG_TRUNC | socket.MSG_CTRUNC):
                continue
            payload = business_data(packet, self.source)
            if payload is None:
                continue
            times = sample_clock(records)
            if times is None:
                broker.stats.bad["clock"] += 1
                continue
            broker.offer(payload, *times)
        broker.stats.batch_limit += 1
        return True

    def drops(self):
        # PACKET_STATISTICS returns counters since the previous call.
        return struct.unpack_from("II", self.device.getsockopt(263, 6, 8))[1]

    def close(self):
        if self.device is not None:
            self.device.close()
            self.device = None
