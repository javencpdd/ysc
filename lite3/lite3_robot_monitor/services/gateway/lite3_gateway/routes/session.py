from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from lite3_contracts.errors import require
from ..auth import COOKIE, identity

router = APIRouter(prefix="/auth", tags=["session"])


class Credentials(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    name: str = Field(min_length=1, max_length=40)
    password: str = Field(min_length=1, max_length=128)


def info(request, user):
    data = request.app.state
    return dict(
        name=user.name,
        role=user.role,
        video=user.video,
        robot_id=data.rt.robot,
        build=data.build,
        expires_in=max(0, int(user.expires - data.sessions.clock())),
    )


async def grant(request, response, cookie, user):
    data = request.app.state
    previous = data.sessions.discard(request)
    await data.services.revoke(previous)
    response.set_cookie(
        COOKIE,
        cookie,
        max_age=data.cfg["session_ttl"],
        httponly=True,
        secure=data.cfg["tls"],
        samesite="strict",
        path="/",
    )
    return info(request, user)


@router.post("/login")
async def login(body: Credentials, request: Request, response: Response):
    sessions = request.app.state.sessions
    cookie, user = await sessions.login(
        request.client.host if request.client else "local", body.name, body.password
    )
    return await grant(request, response, cookie, user)


@router.post("/guest")
async def guest(request: Request, response: Response):
    data = request.app.state
    require(data.cfg["allow_guest"], "guest", "访客入口已关闭", 403)
    cookie, user = data.sessions.create("guest", "viewer", False)
    return await grant(request, response, cookie, user)


@router.get("/session")
async def current(request: Request):
    return info(request, identity(request))


@router.post("/logout")
async def logout(request: Request, response: Response):
    data = request.app.state
    await data.services.revoke(data.sessions.discard(request))
    response.delete_cookie(COOKIE, path="/", secure=data.cfg["tls"], httponly=True, samesite="strict")
    return {"ok": True}
