"""Admission happens before allocating any hardware, including on profile changes."""

from lite3_contracts.errors import require


def admit(settings, active, profile_id, replacing=None):
    profiles = {p["id"]: p for p in settings["profiles"]}
    require(settings["enabled"], "disabled", "当前设备未启用视频服务", 503)
    require(isinstance(profile_id, str) and profile_id in profiles, "profile", "此档位当前不可用")
    others = [entry for entry in active if entry.sid != replacing]
    require(len(others) < settings["max_viewers"], "capacity", "观看人数已达上限", 429)
    used = {entry.profile for entry in others}
    possible = ", ".join(str(profiles[key]["fps"]) + " FPS" for key in sorted(used))
    require(
        len(used | {profile_id}) <= settings["max_branches"],
        "budget",
        "已达到并发编码上限，可选择 " + possible,
        409,
    )
    return profiles[profile_id]
