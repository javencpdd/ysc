"""Allow HTTP bookmarks on a TLS port while keeping the ASGI app on TLS."""

import asyncio
import logging
import socket

import uvicorn

from .redirect import HEADER_LIMIT


class SharedPortServer(uvicorn.Server):
    def __init__(self, config, redirect):
        super().__init__(config)
        self.redirect = redirect

    async def startup(self, sockets=None):
        # Run Uvicorn's lifespan startup. Dispatch accepted sockets before it applies TLS.
        await super().startup(sockets=[])
        if self.should_exit:
            return
        listeners = []
        try:
            listeners = sockets or [self.config.bind_socket()]
            for sock in listeners:
                self.servers.append(SharedListener(sock, self.config, self.protocol, self.redirect))
        except BaseException:
            for listener in self.servers:
                listener.close()
                await listener.wait_closed()
            for sock in listeners:
                sock.close()
            await self.lifespan.shutdown()
            raise

    def protocol(self):
        return self.config.http_protocol_class(
            config=self.config, server_state=self.server_state, app_state=self.lifespan.state
        )


class SharedListener:
    def __init__(self, sock, config, protocol, redirect):
        self.sock = sock
        self.tls = config.ssl
        self.protocol = protocol
        self.redirect = redirect
        self.loop = asyncio.get_running_loop()
        self.pending = set()
        self.sock.setblocking(False)
        self.sock.listen(config.backlog)
        self.accepting = self.loop.create_task(self.accept())

    async def accept(self):
        while True:
            if len(self.pending) >= 128:
                await asyncio.wait(self.pending, return_when=asyncio.FIRST_COMPLETED)
            try:
                conn, _ = await self.loop.sock_accept(self.sock)
            except OSError as exc:
                logging.getLogger("uvicorn.error").warning("Shared gateway accept failed: %s", exc)
                await asyncio.sleep(1)
                continue
            task = self.loop.create_task(self.dispatch(conn))
            self.pending.add(task)
            task.add_done_callback(self.pending.discard)

    async def peek(self, conn):
        ready = self.loop.create_future()
        fd = conn.fileno()

        def read_byte():
            if ready.done():
                return
            try:
                first = conn.recv(1, socket.MSG_PEEK)
            except BlockingIOError:
                return
            except OSError as exc:
                ready.set_exception(exc)
            else:
                ready.set_result(first)

        self.loop.add_reader(fd, read_byte)
        try:
            return await asyncio.wait_for(ready, 2)
        finally:
            self.loop.remove_reader(fd)

    async def dispatch(self, conn):
        transferred = False
        try:
            first = await self.peek(conn)
            if first == b"\x16":  # TLS handshake record. Leave the bytes for the SSL transport.
                await self.loop.connect_accepted_socket(
                    self.protocol, conn, ssl=self.tls, ssl_handshake_timeout=5
                )
                transferred = True
            elif first in (b"G", b"H"):
                reader, writer = await asyncio.open_connection(sock=conn, limit=HEADER_LIMIT)
                transferred = True
                await self.redirect(reader, writer)
        except (OSError, asyncio.TimeoutError):
            pass
        finally:
            if not transferred:
                conn.close()

    def close(self):
        self.accepting.cancel()
        self.sock.close()
        for task in self.pending:
            task.cancel()

    async def wait_closed(self):
        await asyncio.gather(self.accepting, *self.pending, return_exceptions=True)
