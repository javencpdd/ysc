"""Only motor output for this application. A disabled instance creates no socket."""

import socket


class MotorOutput:
    def __init__(self, ip, port, commissioned):
        self.address = ip, port
        self.enabled = commissioned is True
        self._socket = None

    def send(self, packet):
        if not self.enabled:
            raise PermissionError("运动写入未投运")
        if self._socket is None:
            socket.inet_pton(socket.AF_INET, self.address[0])
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                sock.setblocking(False)
                sock.connect(self.address)
            except OSError:
                sock.close()
                raise
            self._socket = sock
        if self._socket.send(packet) != len(packet):
            raise OSError("发送不完整")

    def close(self):
        if self._socket is not None:
            self._socket.close()
            self._socket = None
