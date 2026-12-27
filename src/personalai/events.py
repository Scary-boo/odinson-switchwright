"""Structured, append-only JSONL execution log."""
from __future__ import annotations

import json
import threading
import time
import uuid
from pathlib import Path
from typing import Optional


class EventLog:
    """Thread-safe JSONL logger. One line per event; never raises into callers."""

    def __init__(self, path: Optional[Path], run_id: Optional[str] = None):
        self.path = Path(path) if path else None
        self.run_id = run_id or uuid.uuid4().hex[:12]
        self._lock = threading.Lock()
        self.memory: list = []   # kept for tests and in-process inspection
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)

    def emit(self, type_: str, **fields) -> dict:
        rec = {"ts": round(time.time(), 3), "run": self.run_id, "type": type_, **fields}
        with self._lock:
            self.memory.append(rec)
            if self.path:
                try:
                    with open(self.path, "a", encoding="utf-8") as f:
                        f.write(json.dumps(rec, separators=(",", ":"), default=str) + "\n")
                except OSError:
                    pass
        return rec

    @staticmethod
    def read(path: Path, run_id: Optional[str] = None) -> list:
        out = []
        p = Path(path)
        if not p.exists():
            return out
        for line in p.read_text(encoding="utf-8").splitlines():
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if run_id is None or rec.get("run") == run_id:
                out.append(rec)
        return out
