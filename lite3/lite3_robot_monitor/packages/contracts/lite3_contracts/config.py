"""Load only the defaults and override belonging to a service."""

from __future__ import annotations

import json
import os
from pathlib import Path

from jsonschema import Draft7Validator, FormatChecker


def reject(value):
    raise ValueError("不允许非有限数值 " + value)


def object_unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("配置包含重复键")
    return obj


def read_json(path: Path):
    return json.loads(
        path.read_text(encoding="utf-8"), parse_constant=reject, object_pairs_hook=object_unique
    )


def defaults_dir(root):
    """Source checkouts and installed releases keep the same defaults in different places."""
    defaults = root / "config" / "defaults"
    return defaults if defaults.is_dir() else root / "defaults"


class Runtime:
    def __init__(self, root=None, settings=None, run=None, data=None, production=None):
        self.root = Path(root or os.environ.get("LITE3_ROOT", "/opt/lite3-monitor/current")).resolve()
        self.config = Path(settings or os.environ.get("LITE3_CONFIG_DIR", "/etc/lite3-monitor/lite3-01"))
        self.run = Path(run or os.environ.get("LITE3_RUN_DIR", "/run/lite3-monitor/lite3-01"))
        self.data = Path(data or os.environ.get("LITE3_DATA_DIR", "/var/lib/lite3-monitor/lite3-01"))
        self.production = os.environ.get("LITE3_PRODUCTION") == "1" if production is None else production
        self.device = self.load("device")
        self.robot = self.device["robot_id"]
        if self.production and self.config.name != self.robot:
            raise ValueError("设备标识与部署目录不一致")

    def socket(self, service, name):
        return self.run / service / (name + ".sock")

    def load(self, service):
        value = read_json(defaults_dir(self.root) / (service + ".json"))
        override = self.config / (service + ".json")
        if override.exists():
            obj = read_json(override)
            if not isinstance(obj, dict):
                raise ValueError(f"{service} 配置必须为对象")
            value.update(obj)
        schema = read_json(self.root / "contracts" / "config" / (service + ".schema.json"))
        Draft7Validator(schema, format_checker=FormatChecker()).validate(value)
        if service == "state" and value["stale_seconds"] < value["main_ttl"]:
            raise ValueError("断流确认时间不得短于主字段有效期")
        if service == "publishers" and not value["native"] and value["status_input"] == "native":
            raise ValueError("启用原生订阅前需安装两版消息包")
        if service == "gateway" and self.production and not value["tls"]:
            raise ValueError("生产网关要求 TLS")
        if service == "gateway" and (
            value["port"] == value["redirect_port"] or (value["redirect_port"] and not value["tls"])
        ):
            raise ValueError("网关的引导端口与 TLS 设置冲突")
        if service == "video":
            if value["ice_max_port"] - value["ice_min_port"] + 1 < value["max_viewers"] * 2:
                raise ValueError("媒体端口数量少于并发需求")
            if value["ice_min_port"] <= value["discovery_port"] <= value["ice_max_port"]:
                raise ValueError("媒体端口和地址发现端口冲突")
            profiles = value["profiles"]
            ids = {p["id"] for p in profiles}
            if (
                len(ids) != len(profiles)
                or value["default_profile"] not in ids
                or any(p["width"] % 2 or p["height"] % 2 for p in profiles)
            ):
                raise ValueError("视频档位无效")
        return value
