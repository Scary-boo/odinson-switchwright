"""Human approval safeguards.

Actions are classified; anything above `auto_max` needs an explicit yes. The default
gate DENIES when no human is available (non-interactive): safe by default.
"""
from __future__ import annotations

import sys
from typing import Callable, Optional

LEVELS = {"read": 0, "local_write": 1, "network": 2, "spend": 3, "publish": 3, "destructive": 3, "system": 3}


class ApprovalDenied(Exception):
    pass


class ApprovalGate:
    def __init__(self, ask: Optional[Callable[[str, str], bool]] = None, auto_max: str = "local_write", events=None):
        self.ask, self.auto_max, self.events = ask, LEVELS[auto_max], events
        self.log: list = []

    def check(self, action: str, detail: str = "") -> bool:
        lvl = LEVELS.get(action)
        if lvl is None:
            lvl = LEVELS["system"]                 # unknown actions are treated as the most sensitive
        if lvl <= self.auto_max:
            ok, how = True, "auto"
        elif self.ask is None:
            ok, how = False, "denied (no approver)"
        else:
            ok, how = bool(self.ask(action, detail)), "asked"
        rec = {"action": action, "detail": detail[:200], "approved": ok, "how": how}
        self.log.append(rec)
        if self.events:
            self.events.emit("approval", **rec)
        return ok

    def require(self, action: str, detail: str = "") -> None:
        if not self.check(action, detail):
            raise ApprovalDenied(f"{action} not approved: {detail}")


def console_ask(action: str, detail: str) -> bool:
    if not sys.stdin or not sys.stdin.isatty():
        return False
    return input(f"Approve {action}? {detail} [y/N] ").strip().lower() in ("y", "yes")
