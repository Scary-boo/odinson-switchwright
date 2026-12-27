"""Persistent project context: shared notes, task records and artifacts (SQLite)."""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from pathlib import Path
from typing import Optional

SCHEMA = """
CREATE TABLE IF NOT EXISTS notes(id INTEGER PRIMARY KEY, ts REAL, project TEXT, author TEXT, topic TEXT, body TEXT);
CREATE TABLE IF NOT EXISTS tasks(id TEXT PRIMARY KEY, ts REAL, project TEXT, title TEXT, owner TEXT,
                                 status TEXT, parent TEXT, result TEXT);
CREATE TABLE IF NOT EXISTS artifacts(id INTEGER PRIMARY KEY, ts REAL, project TEXT, task TEXT, name TEXT, path TEXT);
CREATE TABLE IF NOT EXISTS claims(path TEXT PRIMARY KEY, owner TEXT, ts REAL);
"""


class ProjectContext:
    def __init__(self, path, project: str = "default"):
        self.project = project
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._db.executescript(SCHEMA)

    def _x(self, sql, args=()):
        with self._lock:
            cur = self._db.execute(sql, args)
            self._db.commit()
            return cur.fetchall()

    def add_note(self, author, topic, body):
        self._x("INSERT INTO notes(ts,project,author,topic,body) VALUES(?,?,?,?,?)",
                (time.time(), self.project, author, topic, body))

    def notes(self, topic: Optional[str] = None, limit: int = 20) -> list:
        q, a = "SELECT author, topic, body FROM notes WHERE project=?", [self.project]
        if topic:
            q += " AND topic=?"; a.append(topic)
        q += " ORDER BY id DESC LIMIT ?"; a.append(limit)
        return [{"author": r[0], "topic": r[1], "body": r[2]} for r in reversed(self._x(q, a))]

    def summary_text(self, max_chars: int = 1500) -> str:
        parts = [f"[{n['author']}/{n['topic']}] {n['body']}" for n in self.notes(limit=12)]
        s = "\n".join(parts)
        return s[-max_chars:]

    def upsert_task(self, tid, title, owner="", status="pending", parent=None, result=None):
        self._x("INSERT OR REPLACE INTO tasks VALUES(?,?,?,?,?,?,?,?)",
                (tid, time.time(), self.project, title, owner, status, parent,
                 json.dumps(result) if result is not None else None))

    def tasks(self) -> list:
        rows = self._x("SELECT id,title,owner,status,parent,result FROM tasks WHERE project=? ORDER BY ts", (self.project,))
        return [{"id": r[0], "title": r[1], "owner": r[2], "status": r[3], "parent": r[4],
                 "result": json.loads(r[5]) if r[5] else None} for r in rows]

    def add_artifact(self, task, name, path):
        self._x("INSERT INTO artifacts(ts,project,task,name,path) VALUES(?,?,?,?,?)",
                (time.time(), self.project, task, name, str(path)))

    # -- file claims: one writer per path at a time -------------------------
    CLAIM_TTL = 900.0           # a crashed agent cannot hold a path forever

    @staticmethod
    def _norm(path: str) -> str:
        return os.path.normcase(os.path.realpath(path))

    def claim(self, path: str, owner: str) -> bool:
        """Atomically take exclusive write ownership of a path. Same owner may re-claim (refreshes the TTL)."""
        key, now = self._norm(path), time.time()
        with self._lock:
            self._db.execute("DELETE FROM claims WHERE ts < ?", (now - self.CLAIM_TTL,))
            self._db.execute("INSERT OR IGNORE INTO claims VALUES(?,?,?)", (key, owner, now))
            row = self._db.execute("SELECT owner FROM claims WHERE path=?", (key,)).fetchone()
            if row and row[0] == owner:
                self._db.execute("UPDATE claims SET ts=? WHERE path=?", (now, key))
            self._db.commit()
            return bool(row and row[0] == owner)

    def release(self, path: str, owner: str):
        self._x("DELETE FROM claims WHERE path=? AND owner=?", (self._norm(path), owner))
