"""Start a fixed entry point with one ROS distribution and one local message prefix."""

import asyncio
from contextlib import suppress
import os
from pathlib import Path
import re
import signal
from urllib.parse import urlsplit
import xmlrpc.client

from lite3_contracts.config import defaults_dir
from lite3_contracts.errors import Problem

DISTROS = {"ros1": "noetic", "ros2": "foxy"}
KEYS = {
    "ros1": {"ROS_MASTER_URI", "ROS_IP", "ROS_HOSTNAME"},
    "ros2": {"ROS_DOMAIN_ID", "ROS_LOCALHOST_ONLY", "RMW_IMPLEMENTATION"},
}
ALLOWED = {
    "LITE3_ROOT",
    "LITE3_CONFIG_DIR",
    "LITE3_RUN_DIR",
    "LITE3_DATA_DIR",
    "LITE3_PRODUCTION",
    "PYTHONPATH",
    "HOME",
    "XDG_RUNTIME_DIR",
    "LITE3_ROS_DIR",
    "ROS_LOG_DIR",
}
SHELL = """
set -e
source "$1" >&2
test "$ROS_VERSION" = "$2"
case "$2" in
1) export ROS_PACKAGE_PATH="$3/share:$ROS_PACKAGE_PATH"
   export PYTHONPATH="$3/lib/python3/dist-packages:$PYTHONPATH" ;;
2) export AMENT_PREFIX_PATH="$3:$AMENT_PREFIX_PATH"
   export PYTHONPATH="$3/lib/python3.8/site-packages:$PYTHONPATH" ;;
esac
export LD_LIBRARY_PATH="$3/lib:${LD_LIBRARY_PATH:-}"
exec /usr/bin/python3 -s -B "$4"
"""


def options(runtime, version):
    env = {k: v for k, v in os.environ.items() if k in ALLOWED}
    env.update(
        PATH="/usr/bin:/bin",
        LANG="C.UTF-8",
        PYTHONNOUSERSITE="1",
        PYTHONUNBUFFERED="1",
        OPENBLAS_NUM_THREADS="1",
        OMP_NUM_THREADS="1",
    )
    main = runtime.config / (version + ".env")
    if main.is_file():
        for line in main.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            key, eq, value = line.partition("=")
            if key not in KEYS[version] or not eq or not re.fullmatch(r"[a-zA-Z0-9_:/.-]{1,180}", value):
                raise Problem("environment", "ROS 环境文件格式或变量名错误")
            env[key] = value
    if version == "ros1":
        uri = env.setdefault("ROS_MASTER_URI", "http://127.0.0.1:11311")
        try:
            parsed = urlsplit(uri)
            if (
                parsed.scheme != "http"
                or not parsed.hostname
                or not parsed.port
                or parsed.path not in ("", "/")
            ):
                raise ValueError
        except ValueError as exc:
            raise Problem("environment", "无效的 ROS_MASTER_URI") from exc
    else:
        domain = env.setdefault("ROS_DOMAIN_ID", "0")
        if (
            not domain.isdecimal()
            or int(domain) > 232
            or env.get("ROS_LOCALHOST_ONLY", "0") not in ("0", "1")
        ):
            raise Problem("environment", "ROS2 网络配置无效")
        # The Foxy bridge and publisher run under different UIDs. Prefer UDP
        # on this graph so discovery cannot succeed while shared memory fails.
        if (
            runtime.production
            and env.get("ROS_LOCALHOST_ONLY", "0") == "0"
            and env.get("RMW_IMPLEMENTATION", "rmw_fastrtps_cpp").startswith("rmw_fastrtps_")
        ):
            profile = defaults_dir(runtime.root) / "fastdds-udp.xml"
            if not profile.is_file():
                raise Problem("environment", "缺少 ROS2 传输配置")
            env["FASTRTPS_DEFAULT_PROFILES_FILE"] = str(profile)
    return env


def command(runtime, settings, version, worker):
    if version not in DISTROS or worker not in ("bridge", "publisher"):
        raise ValueError("未知的 ROS 服务")
    setup = Path(settings["setup"][version])
    if not setup.is_file():
        raise Problem("not_installed", "未找到 " + DISTROS[version] + " 环境", 503)
    root = Path(os.environ.get("LITE3_ROS_DIR", runtime.root / "ros")) / DISTROS[version]
    prefix = root / "install" if (root / "install").is_dir() else root
    filename = worker + ".py"
    script = (
        prefix / "lib/lite3_ros1" / filename
        if version == "ros1"
        else prefix / "lib/python3.8/site-packages/lite3_ros2" / filename
    )
    if not script.is_file() and not runtime.production:
        script = (
            root
            / "src"
            / ("lite3_ros1/scripts" if version == "ros1" else "lite3_ros2/lite3_ros2")
            / filename
        )
    if not script.is_file():
        raise Problem("not_installed", "缺少安装的 ROS 入口", 503)
    return [
        "/bin/bash",
        "--noprofile",
        "--norc",
        "-c",
        SHELL,
        "lite3",
        str(setup),
        version[-1],
        str(prefix),
        str(script),
    ]


class _Transport(xmlrpc.client.Transport):
    def make_connection(self, host):
        client = super().make_connection(host)
        client.timeout = 0.65
        return client


def _master(uri):
    try:
        with xmlrpc.client.ServerProxy(uri, transport=_Transport()) as server:
            code, _, pid = server.getPid("/lite3_monitor_check")
            return pid if code == 1 else None
    except (OSError, xmlrpc.client.Error, ValueError):
        return None


async def master(env):
    if "ROS_MASTER_URI" not in env:
        return None
    return await asyncio.get_running_loop().run_in_executor(None, _master, env["ROS_MASTER_URI"])


async def launch(argv, env):
    return await asyncio.create_subprocess_exec(
        *argv,
        env=env,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        start_new_session=True,
        limit=65536,
    )


async def terminate(proc):
    if not proc:
        return
    if proc.stdin:
        proc.stdin.close()
    if proc.returncode is None:
        with suppress(ProcessLookupError):
            os.killpg(proc.pid, signal.SIGTERM)
        try:
            await asyncio.wait_for(proc.wait(), 1.4)
        except asyncio.TimeoutError:
            with suppress(ProcessLookupError):
                os.killpg(proc.pid, signal.SIGKILL)
            await proc.wait()
