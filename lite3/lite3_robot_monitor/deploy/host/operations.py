"""Site operations for the eight V2 services. Only this project's units are changed."""

from contextlib import suppress
import http.client
import json
from pathlib import Path
import ssl
import subprocess
from tempfile import TemporaryDirectory
import time

from .manifest import SERVICES, UNITS, digest, expect, verify
from .provision import CONFIG, KEYS
from .release import atomic_file

HERE = Path(__file__).resolve().parent
LEGACY = ("lite3-monitor.service", "lite3-ros-bridge.service", "lite3-ros1-bridge.service")
VENDOR = "transfer_ros2.service"


def system(*args, check=True):
    return subprocess.run(
        ["systemctl", "--no-pager", *args], check=check, text=True, timeout=90, stdout=subprocess.PIPE
    ).stdout.strip()


def main_pid(unit):
    value = system("show", unit, "--property=MainPID", "--value", check=False)
    return int(value) if value.isnumeric() else 0


def get_json(connection, path):
    try:
        connection.request("GET", path)
        response = connection.getresponse()
        expect(response.status == 200, "HTTP 检查失败 " + path)
        return json.loads(response.read(65536))
    finally:
        connection.close()


def old_api(endpoint):
    return get_json(http.client.HTTPConnection("127.0.0.1", 8000, timeout=2), "/api/" + endpoint)


def check_v1(status):
    expect(
        status.get("enabled") is False
        and status.get("heartbeat_running") is False
        and status.get("lease_remaining") == 0,
        "V1 存在活动控制或租约，停止切换",
    )
    expect(
        all(status.get("current_velocity", {}).get(k) == 0 for k in ("x", "y", "yaw")),
        "V1 的目标速度未清零",
    )
    expect(
        status.get("velocity_invert") == {"x": False, "y": True, "yaw": False},
        "V1 控制方向与设备记录不匹配",
    )


def check_state(summary, robot, source=None, boot=False, video=False, motion=False):
    units = summary["services"]
    expect(summary["robot"] == robot and summary["ready"], "主遥测未就绪")
    expect(
        summary["active"] in ("ros1", "ros2", "sniff") and (not source or summary["active"] == source),
        "未恢复预期的数据源",
    )
    expect(summary["angles"] == 12 and "imu" in summary["fresh"], "等待 12 个关节与 IMU 的新样本")
    expect(
        all(units.get(k) not in (None, "offline") for k in SERVICES if k not in ("state", "gateway")),
        "尚未收齐服务心跳",
    )
    control = summary["control"]
    if motion:
        expect(
            units["control"] in ("locked", "idle", "active")
            and control.get("commissioned") is True
            and control.get("interlock_valid") is True,
            "运动服务或联锁状态异常",
        )
        if boot:
            expect(
                control["sent"] == control["failed"] == 0 and control.get("held") is False,
                "启动后存在控制权或运动报文",
            )
    else:
        expect(
            units["control"] == "disabled"
            and control["sent"] == control["failed"] == 0
            and control.get("commissioned") is False
            and control.get("held") is False
            and control.get("interlock_valid") is True
            and control.get("locked") is True,
            "运动输出未关闭或锁状态无效",
        )
    expect(summary["receivers"] in (0, 1), "检查采集实例数")
    if boot:
        expect(summary["publishers"] == {"ros1": "off", "ros2": "off"}, "启动后存在发布者")
        expect(
            units["video"] == ("idle" if video else "disabled") and not any(summary["video"].values()),
            "媒体进程未按配置空闲启动",
        )


class Host:
    def __init__(self, layout):
        self.fs = layout
        self.target = "lite3-monitor@" + layout.robot + ".target"
        self.instances = tuple("lite3-{}@{}.service".format(key, layout.robot) for key in SERVICES)

    def v2_read(self, build):
        root = self.fs.release(build)
        args = [
            "runuser",
            "-u",
            "lite3-gateway",
            "-g",
            "lite3-ipc",
            "-G",
            "lite3-gateway",
            "--",
            "env",
            "PYTHONPATH=" + str(root / "env/common"),
            "LITE3_ROOT=" + str(root),
            "LITE3_CONFIG_DIR=" + str(self.fs.config),
            "LITE3_PRODUCTION=1",
            "LITE3_RUN_DIR=/run/lite3-monitor/" + self.fs.robot,
            "/usr/bin/python3",
            "-B",
            "-s",
            str(root / "bin/readiness.py"),
        ]
        proc = subprocess.run(
            args, cwd="/", text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=5
        )
        expect(proc.returncode == 0, "读取状态服务失败 " + proc.stderr[-160:])
        return json.loads(proc.stdout)

    def preflight(self, build, profile=None):
        release = self.fs.release(build)
        verify(release, build)
        subprocess.run(
            ["/bin/bash", str(HERE / "preflight.sh"), str(release), str(profile or self.fs.config)],
            check=True,
            timeout=30,
        )
        expect(
            self.fs.control.is_dir() and (self.fs.control / "interlock.json").is_file(), "缺少本地控制锁"
        )
        data = json.loads((self.fs.control / "interlock.json").read_text())
        expect(
            set(data) == {"robot_id", "schema", "locked"}
            and data.get("robot_id") == self.fs.robot
            and type(data.get("schema")) is int
            and data["schema"] == 1
            and data.get("locked") is True,
            "控制锁无法校验，拒绝覆盖",
        )

    def preflight_backup(self, build, folder):
        with TemporaryDirectory(dir=self.fs.config.parent) as temporary:
            profile = Path(temporary) / self.fs.robot
            profile.mkdir(mode=0o700)
            for name in CONFIG + KEYS:
                source = (folder / "settings" if name in CONFIG else self.fs.config) / name
                atomic_file(profile / name, source.read_bytes(), 0o600)
            self.preflight(build, profile)

    def check_disabled(self):
        cfg = json.loads((self.fs.config / "control.json").read_text())
        expect(cfg.get("commissioned") is False, "请在运动通道关闭后切换")
        expect(
            not any(path.exists() or path.is_symlink() for path in self.fs.motion_overrides),
            "请先在主机停用实机运动授权",
        )

    def check_before(self, active):
        vendor = main_pid(VENDOR)
        if active:
            self.check_disabled()
            # An uncommissioned service cannot grant a lease. Its unit also
            # permits only AF_UNIX. Check live state whenever it is available.
            live = None
            with suppress(OSError, ValueError, subprocess.SubprocessError, KeyError):
                live = self.v2_read(active)
            if live:
                expect(live["services"]["control"] in ("disabled", "offline"), "运动服务仍在运行")
            return {"vendor": vendor, "v1": False, "publishers": live.get("publishers") if live else None}
        if main_pid(LEGACY[0]) == 0:
            expect(not any(main_pid(unit) for unit in LEGACY[1:]), "存在旧桥，不能重复启动")
            return {"vendor": vendor, "v1": False}
        expect(
            system("show", LEGACY[0], "-p", "WorkingDirectory", "--value") == "/home/djw/monitor/backend",
            "旧服务路径无法核对",
        )
        check_v1(old_api("control/status"))
        switches = old_api("status-publishers")
        return {
            "vendor": vendor,
            "v1": True,
            "publishers": {k: v["enabled"] for k, v in switches.items()},
            "source": old_api("source").get("mode"),
        }

    def guard_v1(self):
        directory = self.fs.base / "legacy"
        directory.mkdir(exist_ok=True)
        atomic_file(directory / "legacy_readonly.py", (HERE / "legacy_readonly.py").read_bytes())
        config = self.fs.units / "lite3-monitor.service.d"
        config.mkdir(exist_ok=True)
        atomic_file(config / "90-v2-recovery.conf", (HERE / "legacy.conf").read_bytes())
        for unit in LEGACY[1:]:
            dropin = self.fs.units / (unit + ".d")
            dropin.mkdir(exist_ok=True)
            atomic_file(
                dropin / "90-v2-recovery.conf", b"[Unit]\nConditionPathExists=!/opt/lite3-monitor/current\n"
            )

    def quiesce(self, active, prior):
        if active:
            system("stop", self.target, *self.instances)
            expect(not any(main_pid(unit) for unit in self.instances), "仍有旧版本进程")
        elif prior["v1"]:
            self.guard_v1()
            # Do not reload V1 with a changed shutdown path mid-flight.
            check_v1(old_api("control/status"))
            system("stop", *LEGACY)
            expect(not any(main_pid(unit) for unit in LEGACY), "V1 仍有活动进程")
            system("disable", *LEGACY)

    def copy_units(self, source):
        for unit in UNITS:
            atomic_file(self.fs.units / unit, (source / unit).read_bytes())

    def reload(self):
        system("daemon-reload")

    def boot(self, build):
        system("daemon-reload")
        failed = system("list-units", "--failed", "--plain", "--no-legend", *self.instances)
        for line in failed.splitlines():
            if line.split() and line.split()[0] in self.instances:
                system("reset-failed", line.split()[0])
        system("enable", self.target)
        system("start", self.target)
        expect(self.fs.active() == build, "当前版本未切换")

    def quiet_v2(self):
        if (self.fs.units / UNITS[0]).exists():
            system("stop", self.target, *self.instances, check=False)
            expect(not any(main_pid(unit) for unit in self.instances), "V2 未完整停止，禁止重复启动")
            system("disable", self.target, check=False)

    def start_v1(self):
        self.guard_v1()
        if main_pid(LEGACY[0]):
            check_v1(old_api("control/status"))
        # Recovery can be invoked after a power loss before the first stop.
        # Make sure any still-running instance takes the read-only entry point.
        system("stop", *LEGACY)
        system("daemon-reload")
        system("enable", *LEGACY)
        system("start", *LEGACY)
        deadline = time.monotonic() + 35
        while time.monotonic() < deadline:
            try:
                check_v1(old_api("control/status"))
                switches = old_api("status-publishers")
                expect(not any(v["enabled"] for v in switches.values()), "回退未清除旧发布器")
                if old_api("source")["mode"] in ("ros1", "ros2", "sniff"):
                    return
            except (OSError, ValueError, http.client.HTTPException):
                pass
            time.sleep(1)
        raise RuntimeError("V1 回退健康检查未通过")

    def stop_recovery(self):
        system("stop", *LEGACY)
        system("disable", *LEGACY)
        expect(not any(main_pid(unit) for unit in LEGACY), "V1 回退服务仍在运行")

    def check(self, build, source=None, vendor=0, boot=False, timeout=50):
        root = self.fs.release(build)
        for unit in UNITS:
            expect(
                digest(root / "units" / unit) == digest(self.fs.units / unit),
                "单元版本与发布包不一致 " + unit,
            )
        gateway = json.loads((self.fs.config / "gateway.json").read_text())
        video = json.loads((self.fs.config / "video.json").read_text()).get("enabled", False)
        profile = json.loads((root / "defaults/gateway.json").read_text())
        profile.update(gateway)
        ctx = ssl.create_default_context(cafile=str(self.fs.config / "tls.crt"))
        address = profile["host"]
        if address in ("0.0.0.0", "::"):
            address = "127.0.0.1"
        deadline = time.monotonic() + timeout
        last = "尚未启动"
        while True:
            try:
                state = system("is-active", *self.instances, check=False)
                expect(
                    state.splitlines() == ["active"] * len(self.instances), "等待所有 V2 服务进入 active"
                )
                live = get_json(
                    http.client.HTTPSConnection(address, profile["port"], context=ctx, timeout=2),
                    "/api/v2/live",
                )
                expect(live["build"] == build and live["robot_id"] == self.fs.robot, "网关身份或版本不符")
                summary = self.v2_read(build)
                check_state(
                    summary,
                    self.fs.robot,
                    source,
                    boot,
                    video,
                    motion=any(path.exists() or path.is_symlink() for path in self.fs.motion_overrides),
                )
                expect(not vendor or main_pid(VENDOR) == vendor, "厂商 transfer 进程发生变化")
                expect(not any(main_pid(unit) for unit in LEGACY), "V1 实例意外存活")
                return dict(summary, build=build)
            except (
                KeyError,
                OSError,
                ValueError,
                subprocess.SubprocessError,
                http.client.HTTPException,
            ) as exc:
                last = str(exc)
            if time.monotonic() >= deadline:
                raise RuntimeError("设备验收超时 " + last)
            time.sleep(1)
