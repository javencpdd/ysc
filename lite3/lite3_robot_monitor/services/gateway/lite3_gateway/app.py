"""HTTP/WS application. The gateway contains no robot protocol or ROS libraries."""

import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.staticfiles import StaticFiles

from lite3_contracts.config import Runtime, read_json
from lite3_contracts.errors import Problem, require
from lite3_ipc.framing import decode
from .auth import Sessions, accounts_from, same_origin
from .clients import Services
from .clock import Clock
from .routes import clock, control, health, publishers, session, sources, state, video
from .ws.snapshot_writer import Hub
from .redirect import http_redirect


def error(exc):
    return JSONResponse(
        status_code=exc.status, content={"error": exc.as_dict()}, headers={"Cache-Control": "no-store"}
    )


def create_app(rt=None, accounts=None, services=None, web=None, redirect=False):
    rt = rt or Runtime()
    cfg = rt.load("gateway")
    manifest = rt.root / "manifest.json"
    web = web or (rt.root / "web" if manifest.is_file() else rt.root / "out/web")
    if accounts is None:
        accounts = accounts_from(rt.config / "accounts.json")

    @asynccontextmanager
    async def lifespan(app):
        job = asyncio.create_task(app.state.hub.run())
        server = None
        try:
            if redirect and cfg["tls"] and cfg["redirect_port"]:
                server = await http_redirect(cfg)
            yield
        finally:
            if server:
                server.close()
                await server.wait_closed()
            job.cancel()
            await asyncio.gather(job, return_exceptions=True)
            app.state.services.close()
            app.state.sessions.active.clear()

    app = FastAPI(
        title="Lite3 Robot Monitor",
        version="2.0.0",
        lifespan=lifespan,
        openapi_url=None,
        docs_url=None,
        redoc_url=None,
    )
    app.state.cfg, app.state.rt = cfg, rt
    app.state.build = read_json(manifest)["build_id"] if manifest.is_file() else "dev"
    app.state.clock = Clock(rt)
    app.state.sessions = Sessions(accounts, cfg)
    app.state.services = services or Services(rt)
    app.state.hub = Hub(app.state.services.snapshots, rt.load("state")["push_hz"], cfg["websocket_timeout"])
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=cfg["allowed_hosts"], www_redirect=False)

    @app.exception_handler(Problem)
    async def problem(request, exc):
        return error(exc)

    @app.exception_handler(RequestValidationError)
    async def bad_input(request, exc):
        return error(Problem("validation", "请求参数不符合接口定义", 422))

    @app.middleware("http")
    async def guard(request: Request, call_next):
        try:
            if request.method not in ("GET", "HEAD"):
                same_origin(request, cfg["tls"])
                size = request.headers.get("content-length", "0")
                require(
                    size.isdecimal()
                    and len(size) < 8
                    and int(size) <= 16384
                    and not request.headers.get("transfer-encoding"),
                    "size",
                    "请求长度超限",
                    413,
                )
                content = await request.body()
                if content:
                    require(
                        request.headers.get("content-type", "").split(";")[0].lower() == "application/json",
                        "media_type",
                        "仅接受 JSON",
                        415,
                    )
                    decode(content + b"\n")
            response = await call_next(request)
        except Problem as exc:
            response = error(exc)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "camera=(),microphone=(),geolocation=()"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; media-src 'self' blob:; connect-src 'self'; frame-ancestors 'none'; "
            "base-uri 'none'; form-action 'self'; object-src 'none'"
        )
        response.headers["Cache-Control"] = (
            "public, max-age=31536000, immutable"
            if request.url.path.startswith("/assets/") and response.status_code == 200
            else "no-store"
        )
        return response

    for module in (session, health, state, sources, publishers, control, video, clock):
        app.include_router(module.router, prefix="/api/v2")
    state.connect(app)
    video.connect(app)

    async def index():
        if not (web / "index.html").is_file():
            return error(Problem("web", "静态资源未构建", 503))
        return FileResponse(web / "index.html")

    if (web / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=web / "assets"), name="assets")
    for path in ("/", "/monitor", "/video", "/console", "/diagnostics", "/login"):
        app.add_api_route(path, index, methods=["GET"], include_in_schema=False)
    return app
