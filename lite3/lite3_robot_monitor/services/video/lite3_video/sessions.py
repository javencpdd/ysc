"""Only a validated, expiring tab session can hold a video pipeline."""

from dataclasses import dataclass
import re
import secrets
import time

from lite3_contracts.auth import Actor
from lite3_contracts.errors import require
from .budget import admit

REQUEST = re.compile(r"[a-zA-Z0-9_-]{8,80}\Z")


@dataclass
class View:
    owner: Actor
    request_id: str
    sid: str
    profile: str
    until: int
    revision: int = 1
    state: str = "opening"
    detail: str = "正在建立观看会话"


class Sessions:
    def __init__(self, config, engine, clock=time.monotonic_ns, on_remove=None):
        self.cfg = config
        self.engine = engine
        self.clock = clock
        self.ttl = int(config["lease_seconds"] * 1e9)
        self.active = {}
        self.tombstones = {}
        self.removals = 0
        self.on_remove = on_remove

    def get(self, actor, sid):
        require(isinstance(sid, str), "sid", "观看会话无效")
        view = self.active.get(sid)
        require(
            view and view.owner == actor and self.clock() < view.until,
            "no_view",
            "观看会话不存在或已失效",
            404,
        )
        return view

    def result(self, view):
        return dict(
            sid=view.sid,
            revision=view.revision,
            profile_id=view.profile,
            state=view.state,
            detail=view.detail,
            expires_ms=max(0, (view.until - self.clock()) // 1_000_000),
            metrics=self.engine.metrics(view.sid),
        )

    def capabilities(self):
        cfg = self.cfg
        enabled = cfg["enabled"] and self.engine.available
        return dict(
            enabled=enabled,
            camera_id=cfg["camera_id"],
            profiles=cfg["profiles"],
            default_profile=cfg["default_profile"],
            max_viewers=cfg["max_viewers"],
            max_branches=cfg["max_branches"],
            viewers=len(self.active),
            branches=sorted(set(v.profile for v in self.active.values())),
            detail="可按需开启" if enabled else self.engine.reason or "视频服务未启用",
            lease_seconds=cfg["lease_seconds"],
        )

    def create(self, actor, camera, profile, request_id):
        require(camera == self.cfg["camera_id"], "camera", "相机不存在", 404)
        require(isinstance(request_id, str) and REQUEST.fullmatch(request_id), "request", "请求标识无效")
        require((actor, request_id) not in self.tombstones, "closed", "该观看请求已关闭", 409)
        for item in self.active.values():
            if item.owner == actor and item.request_id == request_id:
                require(item.profile == profile, "conflict", "请勿重复使用请求标识", 409)
                return self.result(item)
        require(self.engine.available, "disabled", self.engine.reason or "视频服务不可用", 503)
        admit(self.cfg, self.active.values(), profile)
        view = View(actor, request_id, secrets.token_urlsafe(18), profile, self.clock() + self.ttl)
        self.active[view.sid] = view
        return self.result(view)

    async def remove(self, view):
        if not self.active.pop(view.sid, None):
            return
        self.tombstones[view.owner, view.request_id] = self.clock() + self.ttl
        if len(self.tombstones) > 1000:
            del self.tombstones[next(iter(self.tombstones))]
        self.removals += 1
        if self.on_remove:
            self.on_remove(view.sid)
        await self.engine.release(view.sid)

    async def change(self, view, profile, revision):
        require(type(revision) is int and view.revision == revision, "conflict", "观看档位已变化", 409)
        if view.profile == profile:
            return self.result(view)
        require(view.state == "playing", "phase", "请等待媒体协商完成", 409)
        admit(self.cfg, self.active.values(), profile, view.sid)
        # The existing viewer is kept until the new encoder is available if budget allows.
        await self.engine.prepare_change(view.sid, profile)
        view.revision += 1
        view.profile = profile
        view.state, view.detail = "playing", "新档位关键帧已发送"
        view.until = self.clock() + self.ttl
        return self.result(view)

    async def signal(self, view, op, body):
        revision = body.get("revision")
        require(type(revision) is int and view.revision == revision, "conflict", "观看代次已变化", 409)
        if op == "start":
            require(view.state == "opening", "phase", "重复建立媒体连接", 409)
            view.state = "offering"
            try:
                sdp = await self.engine.offer(view.sid, view.profile)
            except Exception:
                view.state, view.detail = "error", "视频输入或编码未就绪"
                raise
            view.state = "negotiating"
            return {"type": "offer", "sdp": sdp}
        require(view.state == "negotiating", "phase", "信令顺序不符", 409)
        sdp = body.get("sdp")
        require(
            isinstance(sdp, str)
            and len(sdp) <= 32768
            and sdp.startswith("v=0")
            and sdp.count("m=") == 1
            and "m=video " in sdp,
            "sdp",
            "仅接受单路视频应答",
        )
        view.state = "answering"
        try:
            await self.engine.answer(view.sid, sdp)
        except Exception:
            view.state, view.detail = "error", "视频协商未完成"
            raise
        view.state, view.detail = "playing", "媒体协商完成"
        return {"type": "ready"}

    async def expire(self):
        now = self.clock()
        self.tombstones = {key: t for key, t in self.tombstones.items() if t > now}
        for view in list(self.active.values()):
            if view.until <= now:
                await self.remove(view)

    async def close(self):
        for view in list(self.active.values()):
            await self.remove(view)
        await self.engine.close()
