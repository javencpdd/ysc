"""Own a synthetic-only datagram pair. No configurable interface or target address."""

import socket
import time


class LoopbackReceiver:
    def __init__(self):
        self.stream = self.producer = None

    def open(self):
        if self.stream is not None:
            return
        self.stream = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.producer = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            for endpoint in (self.stream, self.producer):
                endpoint.bind(("127.0.0.1", 0))
                endpoint.setblocking(False)
            self.stream.connect(self.producer.getsockname())
            self.producer.connect(self.stream.getsockname())
        except OSError:
            self.close()
            raise

    def inject(self, sample):
        if self.producer is not None:
            self.producer.send(sample)

    def drain(self, broker):
        for _ in range(64):
            try:
                frame = self.stream.recv(1024)
            except BlockingIOError:
                return
            broker.offer(frame, time.monotonic_ns(), time.time())

    def drops(self):
        return 0

    def close(self):
        for endpoint in (self.stream, self.producer):
            if endpoint is not None:
                endpoint.close()
        self.stream = self.producer = None
