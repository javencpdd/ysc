"""Unprivileged LAN endpoint. One signed request per connection, with a fresh server challenge."""

import json
from pathlib import Path
import secrets
import socket
import socketserver
import time

from clock_wire import MAX_LINE, PORT, decode, encode, read_key, valid_target

BASE = Path("/etc/lite3-clock")
RECORD = Path("/var/lib/lite3-clock/last.json")


def now_ms():
    return time.time_ns() // 1000000


def apply(epoch_ms):
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(5)
        sock.connect("/run/lite3-clock-apply.sock")
        sock.sendall(str(epoch_ms).encode("ascii") + b"\n")
        with sock.makefile("rb") as stream:
            return json.loads(stream.readline(256))


def handle(stream, reply, key, robot, update, status, monotonic=time.monotonic):
    nonce = secrets.token_hex(24)
    started = monotonic()
    reply(encode(key, "challenge", dict(robot=robot, nonce=nonce)))
    msg = decode(key, "request", stream.readline(MAX_LINE + 1))
    if msg.get("nonce") != nonce or msg.get("robot") != robot or monotonic() - started > 2:
        raise ValueError("expired or mismatched clock challenge")
    error = None
    if msg.get("action") == "set":
        target = msg.get("epoch_ms")
        if not valid_target(target, now_ms()):
            error = "range"
        elif monotonic() - status["last_change"] < 60:
            error = "busy"
        else:
            try:
                changed = update(target)
                status["last_change"] = monotonic()
                status["info"] = dict(at_ms=changed["at_ms"], rtc=changed["rtc"])
                print(json.dumps(dict(event="adjust", robot=robot, **changed)), flush=True)
            except (OSError, ValueError, KeyError):
                error = "apply"
    elif msg.get("action") != "read":
        raise ValueError("unsupported clock operation")
    reply(
        encode(key, "result", dict(robot=robot, nonce=nonce, error=error, last=status["info"], ms=now_ms()))
    )


class Request(socketserver.StreamRequestHandler):
    timeout = 2

    def handle(self):
        try:
            handle(
                self.rfile, self.wfile.write, self.server.key, self.server.robot, apply, self.server.state
            )
        except (OSError, ValueError):
            return


class ClockServer(socketserver.TCPServer):
    allow_reuse_address = True

    def verify_request(self, request, client_address):
        return client_address[0] == self.allowed


def main():
    config = json.loads((BASE / "site.json").read_text())
    with ClockServer((config["motion_ip"], PORT), Request) as server:
        server.allowed = config["monitor_ip"]
        server.robot = config["robot_id"]
        server.key = read_key(BASE / "clock.key")
        last = json.loads(RECORD.read_text()) if RECORD.exists() else None
        server.state = {"info": last, "last_change": float("-inf")}
        server.serve_forever()


if __name__ == "__main__":
    main()
