"""SQLite-backed usage, allowance, cooldown and reliability store."""
from __future__ import annotations

import math
import sqlite3
import threading
import time
from pathlib import Path
from typing import Optional

from .models import Allowance

SCHEMA = """
CREATE TABLE IF NOT EXISTS calls(
  ts REAL, run TEXT, model_id TEXT, provider TEXT, kind TEXT, ok INTEGER,
  latency REAL, tin INTEGER, tout INTEGER, error_kind TEXT);
CREATE TABLE IF NOT EXISTS allowances(
  provider TEXT PRIMARY KEY, remaining REAL, resets_at REAL, window_hours REAL,
  checked_at REAL, note TEXT);
CREATE TABLE IF NOT EXISTS cooldowns(key TEXT PRIMARY KEY, until REAL, reason TEXT);
"""

STALE_AFTER_S = 15 * 60


class UsageStore:
    def __init__(self, path):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._db = sqlite3.connect(self.path, check_same_thread=False)
        self._db.executescript(SCHEMA)

    def _x(self, sql, args=()):
        with self._lock:
            cur = self._db.execute(sql, args)
            self._db.commit()
            return cur.fetchall()

    # -- calls -------------------------------------------------------------
    def record_call(self, run, model_id, provider, kind, ok, latency, tin=None, tout=None, error_kind=None, ts=None):
        self._x("INSERT INTO calls VALUES(?,?,?,?,?,?,?,?,?,?)",
                (ts or time.time(), run, model_id, provider, kind, int(bool(ok)), float(latency),
                 None if tin is None else max(0, int(tin)), None if tout is None else max(0, int(tout)), error_kind))

    def stats(self, model_id: str, kind: Optional[str] = None) -> dict:
        """Observed history for a model (optionally one task kind)."""
        if kind:
            rows = self._x("SELECT COUNT(*), COALESCE(SUM(ok),0), COALESCE(AVG(latency),0) FROM calls "
                           "WHERE model_id=? AND kind=?", (model_id, kind))
        else:
            rows = self._x("SELECT COUNT(*), COALESCE(SUM(ok),0), COALESCE(AVG(latency),0) FROM calls "
                           "WHERE model_id=?", (model_id,))
        n, ok, lat = rows[0]
        return {"n": n, "ok": int(ok), "avg_latency": float(lat)}

    def summary(self) -> list:
        rows = self._x("SELECT model_id, COUNT(*), SUM(ok), AVG(latency), SUM(tin), SUM(tout), COUNT(tin) "
                       "FROM calls GROUP BY model_id ORDER BY COUNT(*) DESC")
        return [{"model": m, "calls": n, "ok": int(o or 0), "avg_latency_s": round(l or 0, 2),
                 "tokens_in": None if not k else int(ti or 0), "tokens_out": None if not k else int(to or 0),
                 "calls_with_token_counts": k} for m, n, o, l, ti, to, k in rows]   # None = unknown, never 0

    # -- allowances --------------------------------------------------------
    def set_allowance(self, provider, remaining, resets_at=None, window_hours=None, note="", now=None):
        self._x("INSERT OR REPLACE INTO allowances VALUES(?,?,?,?,?,?)",
                (provider, float(remaining), resets_at, window_hours, now or time.time(), note))

    def get_allowance(self, provider) -> Optional[Allowance]:
        rows = self._x("SELECT provider, remaining, resets_at, window_hours, checked_at, note "
                       "FROM allowances WHERE provider=?", (provider,))
        return Allowance(*rows[0]) if rows else None

    # -- cooldowns ---------------------------------------------------------
    def set_cooldown(self, key, seconds, reason="", now=None):
        try:
            seconds = float(seconds)
        except (TypeError, ValueError):
            seconds = 300.0
        if not math.isfinite(seconds):
            seconds = 300.0
        seconds = max(0.0, min(seconds, 86400.0))            # never NaN/inf/negative; at most a day
        self._x("INSERT OR REPLACE INTO cooldowns VALUES(?,?,?)", (key, (now or time.time()) + seconds, reason))

    def cooldown(self, key, now=None) -> Optional[tuple]:
        rows = self._x("SELECT until, reason FROM cooldowns WHERE key=?", (key,))
        if rows and rows[0][0] is not None and rows[0][0] > (now or time.time()):
            return rows[0]
        return None

    def close(self):
        with self._lock:
            self._db.close()
