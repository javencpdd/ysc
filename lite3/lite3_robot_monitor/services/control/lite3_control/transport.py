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
            self._socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self._socket.setblocking(False)
        if self._socket.sendto(packet, self.address) != len(packet):
            raise OSError("发送不完整")

    def close(self):
        if self._socket is not None:
            self._socket.close()
            self._socket = None
