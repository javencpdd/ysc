import uvicorn
from .app import create_app


def main():
    app = create_app(redirect=True)
    rt, cfg = app.state.rt, app.state.cfg
    tls = {}
    if cfg["tls"]:
        tls = dict(ssl_certfile=str(rt.config / "tls.crt"), ssl_keyfile=str(rt.config / "tls.key"))
    uvicorn.run(
        app,
        host=cfg["host"],
        port=cfg["port"],
        proxy_headers=False,
        access_log=False,
        log_level="warning",
        server_header=False,
        ws="websockets",
        ws_max_size=65536,
        ws_max_queue=4,
        ws_per_message_deflate=False,
        timeout_graceful_shutdown=4,
        **tls,
    )


if __name__ == "__main__":
    main()
