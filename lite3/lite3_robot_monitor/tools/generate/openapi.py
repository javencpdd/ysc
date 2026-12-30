#!/usr/bin/env python3
"""Generate the browser contract without starting services, reading secrets or touching ROS."""

import argparse
from pathlib import Path
import json
import yaml

from lite3_contracts.config import Runtime
from lite3_gateway.app import create_app

ROOT = Path(__file__).resolve().parents[2]
STR, NUM, INT, BOOL = ({"type": t} for t in ("string", "number", "integer", "boolean"))


def obj(**fields):
    return dict(type="object", properties=fields, required=list(fields), additionalProperties=False)


def ref(name):
    return {"$ref": "#/components/schemas/" + name}


def array(value):
    return dict(type="array", items=value)


def maybe(value):
    return {"anyOf": [value, {"type": "null"}]}


def mapping(value):
    return dict(type="object", additionalProperties=value)


def schemas():
    path = ROOT / "contracts/state/snapshot.schema.json"
    snapshot = json.loads(path.read_text().replace("#/definitions/", "#/components/schemas/"))
    definitions = snapshot.pop("definitions")
    snapshot.pop("$schema")
    viewer = obj(
        name=STR,
        role={"enum": ["ops", "operator", "viewer", "admin"]},
        video=BOOL,
        robot_id=STR,
        build=STR,
        expires_in=INT,
    )
    report = obj(fresh=BOOL, age_ms=maybe(INT), recovery=INT, restarts=INT, invalid=mapping(INT))
    stats = obj(total=INT, skipped=INT, hz=NUM, age_ms=maybe(INT), p95_ingest_ms=maybe(NUM), last_seq=INT)
    details = obj(
        **report["properties"],
        epoch=maybe(STR),
        topics=mapping(ref("TopicStats")),
        upstream=maybe(obj(epoch=STR, seq=INT)),
    )
    event = obj(id=INT, at_ns=INT, actor=STR, source=maybe(STR), reason=STR, epoch=INT, age_ms=INT)
    service = obj(state=STR, detail=STR, age_ms=maybe(INT))
    service["properties"].update(epoch=STR, metrics=mapping({}))
    gateway = obj(
        viewers=INT,
        frames=INT,
        replaced=INT,
        write_timeouts=INT,
        read_errors=INT,
        hz=NUM,
        p95_encode_ms=maybe(NUM),
        p95_send_ms=maybe(NUM),
        p95_age_ms=maybe(NUM),
        queues=array(obj(depth=INT, replaced=INT, frames=INT)),
    )
    services = mapping(ref("ServiceReport"))
    health = obj(alive=BOOL, build=STR, robot_id=STR, ready=BOOL, active=maybe(STR), services=services)
    health["properties"].update(instance=STR, capture_error=maybe(STR), error=STR)
    diagnostic = obj(
        inputs=mapping(ref("InputStats")),
        services=services,
        source=ref("Sources"),
        events=array(ref("EventRow")),
        event_gap=INT,
        capture_error=maybe(STR),
        gateway=ref("GatewayStats"),
    )
    audit = obj(id=INT, ts=NUM, actor=STR, action=STR, result=STR)
    audit["additionalProperties"] = True
    publisher = obj(
        version=STR,
        enabled=BOOL,
        revision=STR,
        state=STR,
        detail=STR,
        pid=maybe(INT),
        topics=mapping(STR),
        sent=INT,
        replaced=INT,
        dropped=INT,
        failures=INT,
        age_ms=maybe(INT),
    )
    device = obj(
        commissioned=BOOL,
        robot_id=STR,
        interlock_valid=BOOL,
        locked=BOOL,
        audit_ok=BOOL,
        owned=BOOL,
        held=BOOL,
        armed=BOOL,
        acquire_ready=BOOL,
        feedback_ready=BOOL,
        gait=maybe(STR),
        last_motion_mode_sent=dict(
            maybe({"type": "string", "enum": ["原地模式", "移动模式"]}),
            description="控制服务本次运行期间最近发送的运动方式，设备未回报是否生效。",
        ),
        last_speed_source_sent=dict(
            maybe({"type": "string", "enum": ["自主模式", "手动模式"]}),
            description="控制服务本次运行期间最近发送的速度指令来源，设备未回报是否生效。",
        ),
        initialize_ready=BOOL,
        home_ready=BOOL,
        stand_ready=BOOL,
        sit_ready=BOOL,
        initializing=maybe({"type": "string", "enum": ["initialize", "home", "stand", "sit"]}),
        performing=maybe(STR),
        gestures_ready=array(STR),
        velocity_ready=BOOL,
        heartbeat_active=BOOL,
        heartbeat_sent=INT,
        owner=maybe(STR),
        remaining_ms=INT,
        clock_ns=INT,
        limits=array(NUM),
        invert=array(BOOL),
        velocity=array(NUM),
        last_reason=STR,
        last_stop=maybe(obj(zero_sent=INT, stop_sent=INT, confirmed=maybe(BOOL), persisted=BOOL)),
        sent=INT,
        failed=INT,
    )
    device["properties"]["generation"] = STR
    profile = obj(id=STR, fps=INT, width=INT, height=INT, bitrate=INT)
    camera = obj(
        enabled=BOOL,
        camera_id=STR,
        profiles=array(ref("Profile")),
        default_profile=STR,
        max_viewers=INT,
        max_branches=INT,
        viewers=INT,
        branches=array(STR),
        detail=STR,
        lease_seconds=NUM,
    )
    view = obj(
        sid=STR, revision=INT, profile_id=STR, expires_ms=INT, state=STR, detail=STR, metrics=mapping({})
    )
    preset = obj(name=STR, code=INT, value=INT, group=STR, note=STR, danger=BOOL)
    preset["properties"]["disabled_reason"] = dict(type="string", description="暂停发送的原因。")
    return dict(
        definitions,
        Snapshot=snapshot,
        TopicStats=stats,
        InputStats=details,
        EventRow=event,
        ServiceReport=service,
        GatewayStats=gateway,
        Health=health,
        Diagnostics=diagnostic,
        RobotClock=obj(
            monitor_ms=INT,
            master_ms=maybe(INT),
            master_ip=STR,
            source=maybe(STR),
            last_ntp_ms=maybe(INT),
            last_manual_ms=maybe(INT),
            rtc_written=maybe(BOOL),
            paired=BOOL,
            synchronized=BOOL,
            ticket=maybe(STR),
            detail=STR,
        ),
        TimeReceipt=obj(applied_ms=INT, rtc_written=BOOL),
        RawFrames=obj(rows=array(obj(code=STR, data=STR, seq=INT, age_ms=INT)), overwritten=INT),
        AuditRow=audit,
        User=viewer,
        Publisher=publisher,
        Publishers=obj(ros1=ref("Publisher"), ros2=ref("Publisher")),
        Sources=obj(
            preferred={"enum": ["auto", "ros1", "ros2", "sniff"]},
            active=maybe(STR),
            revision=STR,
            reason=STR,
            epoch=INT,
            order=array(STR),
            candidates=mapping(report),
        ),
        Control=device,
        Preset=preset,
        Profile=profile,
        Camera=camera,
        View=view,
        Live=obj(alive=BOOL, robot_id=STR, build=STR, allow_guest=BOOL),
        Error=obj(error=obj(detail=STR, status=INT, code=STR)),
        OK=obj(ok=BOOL),
    )


def main(output=ROOT):
    app = create_app(Runtime(root=ROOT, settings=ROOT / "config/defaults", production=False), accounts={})
    doc = app.openapi()
    doc["components"]["schemas"].update(schemas())
    doc["components"]["securitySchemes"] = {
        "Session": {"type": "apiKey", "in": "cookie", "name": "lite3_monitor"}
    }
    doc["security"] = [{"Session": []}]
    outputs = {
        "/auth/login": "User",
        "/auth/session": "User",
        "/auth/guest": "User",
        "/auth/logout": "OK",
        "/live": "Live",
        "/health": "Health",
        "/clock": "RobotClock",
        "/clock/sync": "TimeReceipt",
        "/diagnostics": "Diagnostics",
        "/diagnostics/raw": "RawFrames",
        "/snapshot": "Snapshot",
        "/sources": "Sources",
        "/sources/preference": "Sources",
        "/publishers": "Publishers",
        "/publishers/{version}": "Publisher",
        "/control/{action}": "Control",
        "/video/cameras": "Camera",
        "/video/sessions": "View",
        "/video/sessions/{sid}": "View",
        "/video/sessions/{sid}/renew": "View",
    }
    for url, methods in doc["paths"].items():
        for method, op in methods.items():
            path = url[len("/api/v2") :]
            if path in ("/auth/login", "/auth/guest", "/live"):
                op["security"] = []
            if (
                path.startswith(("/publishers", "/control", "/video", "/diagnostics", "/clock"))
                or method == "put"
            ):
                op.setdefault("parameters", []).append(
                    dict(name="X-Lite3-Tab", required=True, schema=STR, **{"in": "header"})
                )
            model = "OK" if method == "delete" else outputs.get(path)
            if model:
                op["responses"]["200"]["content"]["application/json"]["schema"] = ref(model)
            elif path == "/control/{category}":
                op["responses"]["200"]["content"]["application/json"]["schema"] = {
                    "anyOf": [ref("Control"), array(ref("Preset")), array(ref("AuditRow"))]
                }
            op["responses"].pop("422", None)
            op["responses"]["default"] = dict(
                description="请求未完成", content={"application/json": {"schema": ref("Error")}}
            )
    folder = output / "contracts/http"
    folder.mkdir(exist_ok=True, parents=True)
    (folder / "openapi.yaml").write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=ROOT)
    main(parser.parse_args().output)
