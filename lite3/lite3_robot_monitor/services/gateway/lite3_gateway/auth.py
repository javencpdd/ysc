"""Local accounts, revocable in-memory browser sessions and tab identity."""

from __future__ import annotations

import asyncio
from collections import defaultdict, deque
from dataclasses import dataclass
import hashlib
import hmac
import re
import secrets
import time

from fastapi import Request
from lite3_contracts.auth import Actor, ROLES
from lite3_contracts.config import read_json
from lite3_contracts.errors import Problem, require

COOKIE = "lite3_monitor"
TAB = re.compile(r"[a-zA-Z0-9_-]{8,80}\Z")


def digest(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 360000).hex()


def account(password, role, video=True):
    if role not in ROLES or not isinstance(password, str) or not password or type(video) is not bool:
        raise ValueError("账号配置无效")
    salt = secrets.token_hex(16)
    return dict(role=role, video=video, salt=salt, digest=digest(password, salt))


def accounts_from(path):
    data = read_json(path)
    if not isinstance(data, dict) or not data:
        raise ValueError("请配置运维账号")
    for name, entry in data.items():
        if (
            not re.fullmatch(r"[A-Za-z0-9_.-]{1,40}", name)
            or not isinstance(entry, dict)
            or entry.get("role") not in ROLES
            or type(entry.get("video")) is not bool
            or not re.fullmatch(r"[0-9a-f]{32}", entry.get("salt", ""))
            or not re.fullmatch(r"[0-9a-f]{64}", entry.get("digest", ""))
        ):
            raise ValueError("本机账号配置不完整")
    return data


@dataclass(frozen=True)
class Session:
    name: str
    role: str
    sid: str
    video: bool
    expires: float

    def actor(self, tab):
        require(isinstance(tab, str) and TAB.fullmatch(tab), "tab", "缺少页面标识")
        return Actor(self.name, self.role, self.sid, tab)


def same_origin(request, secure):
    expected = ("https://" if secure else "http://") + request.headers.get("host", "")
    require(request.headers.get("origin") == expected, "origin", "仅允许同源访问", 403)


class Sessions:
    def __init__(self, accounts, config, clock=time.monotonic):
        self.accounts, self.cfg, self.clock = accounts, config, clock
        self.active = {}
        self.attempts = defaultdict(deque)
        self.semaphore = None

    async def login(self, address, name, password):
        now = self.clock()
        for key, items in list(self.attempts.items()):
            while items and now - items[0] >= 60:
                items.popleft()
            if not items:
                del self.attempts[key]
        require(
            len(self.attempts) < 512 and len(self.attempts[address]) < 8,
            "limited",
            "登录尝试过多，请稍后再试",
            429,
        )
        self.attempts[address].append(now)
        item = self.accounts.get(name)
        if self.semaphore is None:
            self.semaphore = asyncio.Semaphore(2)
        async with self.semaphore:
            salt = item["salt"] if item else "00" * 16
            value = await asyncio.get_running_loop().run_in_executor(None, digest, password, salt)
        require(item and hmac.compare_digest(value, item["digest"]), "login", "账号或口令不正确", 401)
        self.attempts.pop(address, None)
        return self.create(name, item["role"], item["video"])

    def create(self, name, role, video):
        for token in list(self.active):
            self.find(token)
        require(len(self.active) < 256, "capacity", "在线会话已达到上限", 503)
        cookie = secrets.token_urlsafe(32)
        user = Session(name, role, secrets.token_urlsafe(18), video, self.clock() + self.cfg["session_ttl"])
        self.active[cookie] = user
        return cookie, user

    def find(self, cookie):
        user = self.active.get(cookie)
        if user and user.expires <= self.clock():
            self.active.pop(cookie, None)
            return None
        return user

    def get(self, request):
        user = self.find(request.cookies.get(COOKIE))
        if not user:
            raise Problem("unauthorized", "登录已失效，请重新登录", 401)
        return user

    def discard(self, request):
        return self.active.pop(request.cookies.get(COOKIE), None)


def identity(request: Request):
    return request.app.state.sessions.get(request)


def actor(request: Request):
    return identity(request).actor(request.headers.get("x-lite3-tab"))
