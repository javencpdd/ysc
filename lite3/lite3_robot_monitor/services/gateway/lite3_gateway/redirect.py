"""Keep old bookmarks useful. Never serve the login page over plain HTTP."""

import asyncio
from contextlib import suppress

BOOKMARK_PATHS = ("/monitor", "/video", "/control", "/console", "/diagnostics")
HEADER_LIMIT = 4096


def redirect_handler(cfg):
    async def handle(reader, writer):
        try:
            raw = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 2)
            lines = raw.decode("ascii").split("\r\n")
            if not lines[0].startswith(("GET /", "HEAD /")):
                return
            host = next(
                (
                    line.partition(":")[2].strip().split(":")[0]
                    for line in lines[1:]
                    if line.lower().startswith("host:")
                ),
                "",
            )
            if host not in cfg["allowed_hosts"]:
                return
            path = lines[0].split(" ")[1]
            if path not in BOOKMARK_PATHS:
                path = "/"
            address = f"https://{host}:{cfg['port']}{path}"
            writer.write(
                (
                    "HTTP/1.1 307 Temporary Redirect\r\nLocation: "
                    + address
                    + "\r\nConnection: close\r\nCache-Control: no-store\r\nContent-Length: 0\r\n\r\n"
                ).encode()
            )
            await writer.drain()
        except (
            OSError,
            ValueError,
            asyncio.TimeoutError,
            asyncio.IncompleteReadError,
            asyncio.LimitOverrunError,
        ):
            pass
        finally:
            writer.close()
            with suppress(OSError):
                await writer.wait_closed()

    return handle


async def http_redirect(cfg):
    return await asyncio.start_server(
        redirect_handler(cfg), cfg["host"], cfg["redirect_port"], limit=HEADER_LIMIT
    )
