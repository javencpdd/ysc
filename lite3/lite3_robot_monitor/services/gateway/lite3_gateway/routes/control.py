import asyncio
from dataclasses import asdict
import socket
from typing import List, Literal, Optional

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field

from lite3_contracts.errors import Problem, require
from ..auth import actor

router = APIRouter(prefix="/control", tags=["control"])
LOOPBACK_MAX_BYTES = 1024
LOOPBACK_TIMEOUT = 0.5


class Command(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)
    generation: Optional[str] = Field(None, max_length=80)
    seq: Optional[int] = Field(None, ge=1, le=2**53 - 1)
    issued_ns: Optional[int] = Field(None, ge=0, lt=2**63)
    confirm: Optional[bool] = None
    name: Optional[str] = Field(None, max_length=60)
    velocity: Optional[List[float]] = Field(None, min_length=3, max_length=3)


class UdpLoopbackPacket(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    packet: str = Field(
        min_length=2, max_length=LOOPBACK_MAX_BYTES * 2, pattern=r"^(?:[0-9a-fA-F]{2})+$"
    )


class UdpLoopbackReceipt(BaseModel):
    packet: str = Field(
        min_length=2, max_length=LOOPBACK_MAX_BYTES * 2, pattern=r"^(?:[0-9a-f]{2})+$"
    )
    bytes: int = Field(ge=1, le=LOOPBACK_MAX_BYTES)


async def _echo_local_udp(packet):
    loop = asyncio.get_running_loop()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender, socket.socket(
        socket.AF_INET, socket.SOCK_DGRAM
    ) as receiver:
        for endpoint in (sender, receiver):
            endpoint.bind(("127.0.0.1", 0))
            endpoint.setblocking(False)
        sender.connect(receiver.getsockname())
        receiver.connect(sender.getsockname())
        # The connected sockets accept packets only from the other ephemeral endpoint.
        await loop.sock_sendall(sender, packet)
        received = await loop.sock_recv(receiver, LOOPBACK_MAX_BYTES + 1)
        await loop.sock_sendall(receiver, received)
        return await loop.sock_recv(sender, LOOPBACK_MAX_BYTES + 1)


@router.get("/{category}")
async def query_control(category: Literal["status", "audit", "presets"], request: Request):
    who = actor(request)
    if category == "audit":
        who.allow("operator", "ops")
    return await request.app.state.services.control_info.call(category, actor=asdict(who))


@router.post("/udp-loopback", response_model=UdpLoopbackReceipt)
async def udp_loopback(body: UdpLoopbackPacket, request: Request):
    """Round-trip a UDP datagram between two ephemeral sockets on 127.0.0.1."""
    actor(request).allow("operator")
    packet = bytes.fromhex(body.packet)
    try:
        received = await asyncio.wait_for(_echo_local_udp(packet), LOOPBACK_TIMEOUT)
    except asyncio.TimeoutError as exc:
        raise Problem("udp_loopback_timeout", "本机 UDP 回环超时", 504) from exc
    except OSError as exc:
        raise Problem("udp_loopback_failed", "本机 UDP 回环失败", 503) from exc
    require(received == packet, "udp_loopback_mismatch", "本机 UDP 回环收到的数据与发送不一致", 503)
    return UdpLoopbackReceipt(packet=received.hex(), bytes=len(received))


@router.post("/{action}")
async def control_action(
    action: Literal[
        "stop",
        "estop",
        "clear_estop",
        "acquire",
        "heartbeat",
        "initialize",
        "home",
        "stand",
        "sit",
        "arm",
        "enable_drive",
        "renew",
        "release",
        "preset",
        "velocity",
    ],
    body: Command,
    request: Request,
):
    who = actor(request)
    clients = request.app.state.services
    if action in ("stop", "estop"):
        who.allow("ops", "operator")
        client = clients.stop
    else:
        who.allow("operator")
        client = clients.control
    return await client.call(action, actor=asdict(who), command=body.model_dump(exclude_none=True))
