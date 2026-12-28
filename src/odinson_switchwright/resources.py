"""Resource awareness: avoid heavy local inference while the machine is busy.

A guard is "busy" when any of these is true:
  * the environment variable ODINSON_SWITCHWRIGHT_BUSY is set to 1/true,
  * a configured flag file exists,
  * a configured process name is running (checked with the OS process list).
It only reports; the router decides what to do about it (policy.local_when_busy).
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Callable, Iterable, Optional


def _hidden() -> dict:
    from .providers import hidden_popen_kwargs
    return hidden_popen_kwargs()


def _running_processes() -> set:
    try:
        if sys.platform.startswith("win"):
            out = subprocess.run(["tasklist", "/fo", "csv", "/nh"], capture_output=True, text=True, timeout=10,
                                 **_hidden()).stdout
            return {line.split('","')[0].strip('"').lower() for line in out.splitlines() if line}
        out = subprocess.run(["ps", "-A", "-o", "comm="], capture_output=True, text=True, timeout=10).stdout
        return {Path(p).name.lower() for p in out.splitlines() if p}
    except (OSError, subprocess.SubprocessError):
        return set()


class ResourceGuard:
    def __init__(self, flag_file: Optional[str] = None, busy_processes: Iterable[str] = (),
                 probe: Optional[Callable[[], Optional[str]]] = None):
        self.flag_file = Path(flag_file) if flag_file else None
        self.busy_processes = [p.lower() for p in busy_processes]
        self.probe = probe

    def busy(self) -> Optional[str]:
        """Return a human-readable reason when busy, else None."""
        if os.environ.get("ODINSON_SWITCHWRIGHT_BUSY", "").lower() in ("1", "true", "yes"):
            return "ODINSON_SWITCHWRIGHT_BUSY set"
        if self.flag_file and self.flag_file.exists():
            return f"flag file {self.flag_file.name} present"
        if self.probe:
            r = self.probe()
            if r:
                return r
        if self.busy_processes:
            running = _running_processes()
            for p in self.busy_processes:
                if p in running:
                    return f"process {p} running"
        return None
