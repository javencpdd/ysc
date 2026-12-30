"""Persistent emergency latch. An unreadable or uninitialized record blocks motion."""

import json
import os
from pathlib import Path
import tempfile

from lite3_contracts.config import read_json


class Interlock:
    def __init__(self, path: Path, robot: str):
        self.path = path
        self.robot = robot
        self.locked = True
        self.valid = False
        try:
            record = read_json(path)
            if (
                isinstance(record, dict)
                and set(record) == {"robot_id", "schema", "locked"}
                and type(record["schema"]) is int
                and record["schema"] == 1
                and record.get("robot_id") == robot
                and type(record.get("locked")) is bool
            ):
                self.valid = True
                self.locked = record["locked"]
        except (OSError, ValueError):
            pass

    def store(self, locked: bool):
        self.locked, self.valid = True, False
        if type(locked) is not bool:
            raise ValueError("锁状态无效")
        raw = json.dumps(dict(schema=1, robot_id=self.robot, locked=locked))
        with tempfile.NamedTemporaryFile(mode="w", dir=self.path.parent, delete=False) as tmp:
            tmp.write(raw)
            tmp.flush()
            os.fsync(tmp.fileno())
        try:
            os.replace(tmp.name, self.path)
            folder = os.open(self.path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(folder)
            finally:
                os.close(folder)
        finally:
            Path(tmp.name).unlink(missing_ok=True)
        self.locked, self.valid = locked, True

    def lock_on_restart(self):
        """Persist a closed latch while the current process supervises initialization."""
        locked = self.locked
        self.store(True)
        self.locked = locked
