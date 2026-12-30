import asyncio
import logging

from lite3_contracts.auth import Actor
from lite3_contracts.errors import Problem, require
from lite3_ipc.server import Server
from lite3_ipc.runtime import Health, serve
from .sessions import Sessions
from .discovery import Discovery

logger = logging.getLogger(__name__)


class VideoService:
    def __init__(self, rt, engine):
        config = rt.load("video")
        self.discovery = Discovery(config)
        self.views = Sessions(config, engine, on_remove=self.discovery.remove)
        self.engine = engine
        self.health = Health(rt, "video")
        self.server = Server(rt, "video", "session", self.handle, ["gateway"])
        self.guard = None

    def description(self):
        stats = self.engine.describe()
        views = len(self.views.active)
        state = (
            "disabled"
            if not self.views.capabilities()["enabled"]
            else "error"
            if stats.get("error")
            else "active"
            if views
            else "idle"
        )
        detail = {
            "disabled": self.views.capabilities()["detail"],
            "idle": "暂无观众",
            "active": f"{views} 人观看",
            "error": "媒体源或编码器异常",
        }[state]
        return dict(
            state=state, detail=detail, metrics=dict(stats, viewers=views, removed=self.views.removals)
        )

    async def handle(self, op, body, peer):
        who = Actor.parse(body.get("actor"))
        who.allow("viewer", "operator", "ops")
        if op == "cameras":
            return self.views.capabilities()
        if self.guard is None:
            self.guard = asyncio.Lock()
        if op in ("renew", "status"):
            # A different tab may still be waiting for a new keyframe. Reading
            # a current revision or extending its TTL requires no worker I/O.
            view = self.views.get(who, body.get("sid"))
            if op == "renew":
                view.until = self.views.clock() + self.views.ttl
            error = self.engine.error(view.sid)
            if error:
                view.state, view.detail = "error", error
            return self.views.result(view)
        if op in ("start", "answer"):
            view = self.views.get(who, body.get("sid"))
            try:
                result = await self.views.signal(view, op, body)
                require(
                    self.views.get(who, view.sid).revision == body["revision"],
                    "conflict",
                    "观看代次已更换",
                    409,
                )
                if op == "start":
                    result["ice_server"] = await self.discovery.open(view.sid, body.get("address"))
                    if self.views.active.get(view.sid) is not view:
                        self.discovery.remove(view.sid)
                        raise Problem("closed", "观看已结束", 409)
                else:
                    self.discovery.remove(view.sid)
                return result
            except (OSError, RuntimeError, ValueError, asyncio.TimeoutError) as exc:
                raise Problem("negotiation", "视频协商超时或输入不可用", 503) from exc
        async with self.guard:
            await self.views.expire()
            if op == "disconnect":
                for view in list(self.views.active.values()):
                    if view.owner.session == who.session:
                        await self.views.remove(view)
                return True
            if op == "create":
                return self.views.create(
                    who, body.get("camera_id"), body.get("profile_id"), body.get("request_id")
                )
            sid = body.get("sid")
            if op == "stop" and isinstance(sid, str) and sid not in self.views.active:
                return {"ok": True}
            view = self.views.get(who, sid)
            if op == "stop":
                await self.views.remove(view)
                return {"ok": True}
            if op == "change":
                return await self.views.change(view, body.get("profile_id"), body.get("revision"))
        raise Problem("op", "未知视频请求")

    async def maintain(self):
        if self.guard is None:
            self.guard = asyncio.Lock()
        while True:
            async with self.guard:
                await self.views.expire()
                self.discovery.remove()
                await self.engine.poll()
            await asyncio.sleep(0.2)

    async def run(self, stopping=None):
        await serve(
            [self.server],
            [self.maintain, lambda: self.health.report(self.description)],
            self.views.close,
            stopping,
        )
