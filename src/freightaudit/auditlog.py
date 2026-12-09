"""Append-only, hash-chained audit log in SQLite.

Every event (extracted, re-rated, routed, reviewed, disputed, approved) is a row whose hash
covers the previous row's hash, so editing or deleting history breaks `verify()`.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL,
  invoice TEXT NOT NULL,
  event TEXT NOT NULL,
  actor TEXT NOT NULL,
  details TEXT NOT NULL,
  prev_hash TEXT NOT NULL,
  hash TEXT NOT NULL
);
"""


def file_sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class AuditLog:
    def __init__(self, path: Path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path))
        self.db.executescript(SCHEMA)

    def _last_hash(self) -> str:
        row = self.db.execute("SELECT hash FROM events ORDER BY id DESC LIMIT 1").fetchone()
        return row[0] if row else "0" * 64

    @staticmethod
    def _hash(prev, ts, invoice, event, actor, details) -> str:
        payload = json.dumps([prev, ts, invoice, event, actor, details], sort_keys=True)
        return hashlib.sha256(payload.encode()).hexdigest()

    def record(self, invoice: str, event: str, details: dict, actor: str = "engine") -> None:
        ts = datetime.now(timezone.utc).isoformat(timespec="seconds")
        d = json.dumps(details, sort_keys=True, default=str)
        prev = self._last_hash()
        h = self._hash(prev, ts, invoice, event, actor, d)
        self.db.execute("INSERT INTO events (ts, invoice, event, actor, details, prev_hash, hash) "
                        "VALUES (?,?,?,?,?,?,?)", (ts, invoice, event, actor, d, prev, h))
        self.db.commit()

    def events(self, invoice: str | None = None) -> list[dict]:
        q = "SELECT id, ts, invoice, event, actor, details, prev_hash, hash FROM events"
        args: tuple = ()
        if invoice:
            q += " WHERE invoice = ?"
            args = (invoice,)
        rows = self.db.execute(q + " ORDER BY id", args).fetchall()
        return [dict(zip(["id", "ts", "invoice", "event", "actor", "details", "prev_hash", "hash"], r))
                for r in rows]

    def verify(self) -> bool:
        prev = "0" * 64
        for e in self.events():
            if e["prev_hash"] != prev:
                return False
            if self._hash(prev, e["ts"], e["invoice"], e["event"], e["actor"], e["details"]) != e["hash"]:
                return False
            prev = e["hash"]
        return True

    def close(self) -> None:
        self.db.close()
