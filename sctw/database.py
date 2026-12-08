"""SQLite storage: event history, check log, and small key/value state."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    ts      REAL NOT NULL,
    kind    TEXT NOT NULL,
    level   TEXT NOT NULL,
    message TEXT NOT NULL,
    data    TEXT
);
CREATE INDEX IF NOT EXISTS idx_events_ts ON events(ts);
CREATE TABLE IF NOT EXISTS checks (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ts          REAL NOT NULL,
    ok          INTEGER NOT NULL,
    duration_ms INTEGER,
    requests    INTEGER,
    level       INTEGER,
    score       INTEGER,
    error       TEXT
);
CREATE TABLE IF NOT EXISTS kv (
    key   TEXT PRIMARY KEY,
    value TEXT
);
"""


class Database:
    def __init__(self, path):
        self.path = str(path) if path != ":memory:" else ":memory:"
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.executescript(SCHEMA)
            self._conn.commit()

    # ---- events -------------------------------------------------------
    def add_event(self, kind: str, level: str, message: str, data: Optional[dict] = None,
                  ts: Optional[float] = None) -> Dict[str, Any]:
        ts = ts if ts is not None else time.time()
        payload = json.dumps(data, ensure_ascii=False) if data else None
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO events(ts,kind,level,message,data) VALUES (?,?,?,?,?)",
                (ts, kind, level, message, payload))
            self._conn.commit()
            return {"id": cur.lastrowid, "ts": ts, "kind": kind, "level": level,
                    "message": message, "data": data or {}}

    def recent_events(self, limit: int = 300) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM events ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        out = []
        for r in reversed(rows):
            out.append({"id": r["id"], "ts": r["ts"], "kind": r["kind"], "level": r["level"],
                        "message": r["message"], "data": json.loads(r["data"]) if r["data"] else {}})
        return out

    def count_events(self, kind: Optional[str] = None) -> int:
        with self._lock:
            if kind:
                row = self._conn.execute("SELECT COUNT(*) c FROM events WHERE kind=?", (kind,)).fetchone()
            else:
                row = self._conn.execute("SELECT COUNT(*) c FROM events").fetchone()
        return int(row["c"])

    # ---- checks -------------------------------------------------------
    def add_check(self, ok: bool, duration_ms: int, requests: int, level: int, score: int,
                  error: str = "", ts: Optional[float] = None) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO checks(ts,ok,duration_ms,requests,level,score,error) VALUES (?,?,?,?,?,?,?)",
                (ts or time.time(), 1 if ok else 0, duration_ms, requests, level, score, error))
            self._conn.commit()

    def check_totals(self) -> Dict[str, int]:
        with self._lock:
            row = self._conn.execute(
                "SELECT COALESCE(SUM(ok),0) s, COALESCE(SUM(1-ok),0) f FROM checks").fetchone()
        return {"success": int(row["s"]), "failed": int(row["f"])}

    def last_success_ts(self) -> Optional[float]:
        with self._lock:
            row = self._conn.execute("SELECT MAX(ts) t FROM checks WHERE ok=1").fetchone()
        return row["t"]

    # ---- key / value --------------------------------------------------
    def kv_get(self, key: str, default: Any = None) -> Any:
        with self._lock:
            row = self._conn.execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone()
        if not row:
            return default
        try:
            return json.loads(row["value"])
        except Exception:
            return default

    def kv_set(self, key: str, value: Any) -> None:
        with self._lock:
            self._conn.execute("INSERT INTO kv(key,value) VALUES (?,?) "
                               "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                               (key, json.dumps(value, ensure_ascii=False)))
            self._conn.commit()

    # ---- maintenance --------------------------------------------------
    def prune(self, retention_days: int) -> None:
        cutoff = time.time() - retention_days * 86400
        with self._lock:
            self._conn.execute("DELETE FROM events WHERE ts<? AND kind NOT IN ('alert')", (cutoff,))
            self._conn.execute("DELETE FROM checks WHERE ts<?", (cutoff,))
            self._conn.commit()

    def clear_history(self) -> None:
        """Deletes events and check counters. Alert-dedupe state is kept so you are not re-alerted."""
        with self._lock:
            self._conn.execute("DELETE FROM events")
            self._conn.execute("DELETE FROM checks")
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()
