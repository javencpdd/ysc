"""Exercise relay policy with an isolated loopback socket and fake systemd/GStreamer."""

import os
from pathlib import Path
import socket
import subprocess
import tempfile
import unittest


TOOLS = Path(__file__).resolve().parents[1]
UNIT = "rtmp-forward.service"


class RelayPolicy(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.mode = self.root / "mode"
        self.calls = self.root / "calls"
        self.probes = self.root / "probes"
        self.env = {
            **os.environ,
            "PATH": str(self.root) + ":" + os.environ["PATH"],
            "LITE3_WIFI_MODE_FILE": str(self.mode),
            "STATE_DIR": str(self.root / "state"),
            "LOG_FILE": str(self.root / "guard.log"),
            "TEST_CALLS": str(self.calls),
            "TEST_PROBES": str(self.probes),
            "TEST_STATE": "inactive",
            "TEST_ENABLED": "yes",
            "PROBE_TIMEOUT": "1",
        }
        listener = self.enter_socket()
        self.env["RTMP_TARGET_URL"] = "rtmp://127.0.0.1:%s/live/test" % listener.getsockname()[1]
        self.env["REFUSED_TARGET"] = (
            "rtmp://127.0.0.1:%s/live/test" % self.enter_socket(False).getsockname()[1]
        )
        self.stub(
            "systemctl",
            """case "$1" in
                 show)
                   case "$3" in
                     ActiveState) printf '%s\\n' "$TEST_STATE" ;;
                     ExecMainStatus) printf '%s\\n' "${TEST_EXIT:-0}" ;;
                   esac ;;
                 is-enabled) test "$TEST_ENABLED" = yes ;;
                 start|stop|restart) printf '%s\\n' "$*" >> "$TEST_CALLS" ;;
                 *) exit 2 ;;
               esac""",
        )
        self.stub("timeout", 'touch "$TEST_PROBES"\nexec /usr/bin/timeout "$@"')
        self.stub(
            "gst-launch-1.0",
            'printf "gst\n" >> "$TEST_CALLS"\nprintf "field\n" > "$LITE3_WIFI_MODE_FILE"',
        )

    def enter_socket(self, listen=True):
        sock = socket.socket()
        self.addCleanup(sock.close)
        sock.bind(("127.0.0.1", 0))
        if listen:
            sock.listen()
        return sock

    def stub(self, name, body):
        path = self.root / name
        path.write_text("#!/bin/bash\n" + body + "\n")
        path.chmod(0o700)

    def invoke(self, script, *args, **override):
        return subprocess.run(
            ["bash", TOOLS / script, *args],
            env={**self.env, **override},
            capture_output=True,
            text=True,
            timeout=8,
        )

    def guard(self, **override):
        result = self.invoke("rtmp-conn-guard.sh", UNIT, **override)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_field_and_missing_mode_skip_tcp(self):
        for mode in (None, "field", "unknown"):
            if mode:
                self.mode.write_text(mode + "\n")
            result = self.invoke("rtmp-network-ready.sh")
            self.assertEqual(result.returncode, 1, result.stderr)
            self.guard()
        self.assertFalse(self.calls.exists())
        self.assertFalse(self.probes.exists())

    def test_field_stops_an_active_relay_or_pending_restart(self):
        self.mode.write_text("field\n")
        self.guard(TEST_STATE="active")
        self.guard(TEST_STATE="activating")
        self.assertEqual(self.calls.read_text().splitlines(), ["stop --no-block " + UNIT] * 2)
        self.assertFalse(self.probes.exists())

    def test_online_requires_a_reachable_target(self):
        self.mode.write_text("online\n")
        override = {"RTMP_TARGET_URL": self.env["REFUSED_TARGET"]}
        result = self.invoke("rtmp-network-ready.sh", **override)
        self.assertEqual(result.returncode, 1)
        self.guard(**override)
        self.assertTrue(self.probes.exists())
        self.assertFalse(self.calls.exists())
        self.assertEqual(self.invoke("rtmp-network-ready.sh").returncode, 0)
        self.guard()
        self.assertEqual(self.calls.read_text(), "start --no-block " + UNIT + "\n")

    def test_disabled_or_invalid_relay_is_not_restarted(self):
        self.mode.write_text("online\n")
        self.guard(TEST_ENABLED="no")
        self.guard(TEST_STATE="failed", TEST_EXIT="2")
        self.assertFalse(self.calls.exists())
        self.assertFalse(self.probes.exists())

    def test_runner_checks_wifi_before_probing_and_does_not_retry_after_field(self):
        self.mode.write_text("field\n")
        self.assertEqual(self.invoke("rtmp_forward.sh").returncode, 0)
        self.assertFalse(self.probes.exists())
        self.assertFalse(self.calls.exists())
        self.mode.write_text("online\n")
        result = self.invoke("rtmp_forward.sh", RETRY_SECONDS="1")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.calls.read_text(), "gst\n")

    def test_connect_failure_returns_control_to_the_guard(self):
        self.mode.write_text("online\n")
        result = self.invoke(
            "rtmp_forward.sh", RTMP_TARGET_URL=self.env["REFUSED_TARGET"], MAX_CONNECT_FAILURES="1"
        )
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertFalse(self.calls.exists())


if __name__ == "__main__":
    unittest.main()
