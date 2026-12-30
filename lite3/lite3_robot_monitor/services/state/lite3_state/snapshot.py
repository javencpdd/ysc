"""Project the active, not-yet-expired fields. No carry-over from any other input."""

from lite3_contracts.snapshot import FIELDS, PRIMARY, UNITS
from .freshness import age_ms, ttl_ns


def field(candidate, name, now, settings):
    key = name if name in PRIMARY else "status"
    reading = candidate.readings.get(key) if candidate else None
    ttl = ttl_ns(key, settings)
    state = "unavailable" if candidate and key in candidate.missing else "waiting"
    value = None
    if reading:
        if now - reading.when >= ttl:
            state = "stale"
        else:
            state = "fresh"
            value = reading.value if key == name else reading.value[name]
    return dict(
        value=value,
        unit=UNITS.get(name, "code"),
        via=candidate.name if candidate else None,
        topic=reading.topic if reading else None,
        origin=reading.origin if reading else None,
        age_ms=age_ms(now, reading.when) if reading else None,
        ttl_ms=ttl // 1_000_000,
        sample_seq=reading.seq if reading else None,
        quality=state,
    )


def snapshot(robot, instance, seq, router, now):
    candidate = router.inputs.get(router.active)
    fields = {key: field(candidate, key, now, router.cfg) for key in FIELDS}
    have = sum(fields[name]["quality"] == "fresh" for name in PRIMARY)
    quality = (
        "ready" if have == len(PRIMARY) else "partial" if have else "offline" if candidate else "waiting"
    )
    source = dict(
        preferred=router.preferred,
        active=router.active,
        quality=quality,
        reason=router.reason,
        revision=router.revision,
        age_ms=age_ms(now, candidate.last_main) if candidate else None,
    )
    return dict(
        schema_version=2,
        robot_id=robot,
        instance_id=instance,
        source_epoch=router.source_epoch,
        seq=seq,
        mono_ns=now,
        source=source,
        fields=fields,
    )
