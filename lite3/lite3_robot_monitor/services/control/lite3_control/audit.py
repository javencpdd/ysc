"""Bounded local command audit. Never persist cookies, grant tokens or passwords."""

import json
import sqlite3
import time


class Audit:
    def __init__(self, path):
        self.db = sqlite3.connect(str(path), timeout=0.05, isolation_level=None)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.execute("CREATE TABLE IF NOT EXISTS actions(id INTEGER PRIMARY KEY, payload TEXT NOT NULL)")

    def add(self, actor, action, result, **fields):
        entry = dict(
            ts=time.time(), actor=actor.name if actor else "system", action=action, result=result, **fields
        )
        cursor = self.db.execute(
            "INSERT INTO actions(payload) VALUES (?)",
            (json.dumps(entry, ensure_ascii=False, allow_nan=False),),
        )
        if cursor.lastrowid % 64 == 0:
            self.db.execute("DELETE FROM actions WHERE id <= ?", (cursor.lastrowid - 2048,))

    def recent(self, count=40):
        records = self.db.execute(
            "SELECT id,payload FROM actions ORDER BY id DESC LIMIT ?", (min(max(1, count), 50),)
        )
        return [dict(json.loads(row), id=i) for i, row in records]

    def close(self):
        self.db.close()
