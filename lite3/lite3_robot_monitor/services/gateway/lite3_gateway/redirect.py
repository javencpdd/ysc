"""Keep old bookmarks useful. Never serve the login page over plain HTTP."""

import asyncio
from contextlib import suppress


async def http_redirect(cfg):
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
            if path not in ("/monitor", "/console", "/video", "/diagnostics"):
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

    return await asyncio.start_server(handle, cfg["host"], cfg["redirect_port"], limit=4096)
