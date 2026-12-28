"""Cooperative cancellation shared by the executor, providers and the orchestrator."""
from __future__ import annotations

import threading


class Cancelled(Exception):
    pass


class CancelToken:
    def __init__(self):
        self._ev = threading.Event()
        self.reason = ""

    def cancel(self, reason: str = "cancelled"):
        self.reason = reason
        self._ev.set()

    @property
    def cancelled(self) -> bool:
        return self._ev.is_set()

    def raise_if(self):
        if self._ev.is_set():
            raise Cancelled(self.reason)
