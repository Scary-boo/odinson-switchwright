"""Lasting memory: a plain UTF-8 text file, one note per line, edited only when the user asks."""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

MAX_NOTES = 50
MAX_CHARS = 500  # per note; with MAX_NOTES this bounds what gets added to a prompt


class Memory:
    # ponytail: no locking; two processes writing at once keep the last write
    def __init__(self, path):
        self.path = Path(path)

    def notes(self) -> list:
        """Read the file each time, so hand edits take effect immediately."""
        try:
            text = self.path.read_text(encoding="utf-8-sig")
        except FileNotFoundError:
            return []
        return [n for n in map(_clean, text.splitlines()) if n]

    def add(self, note: str) -> int:
        note = _clean(note)
        if not note:
            raise ValueError("nothing to remember")
        if len(note) > MAX_CHARS:
            raise ValueError(f"note is longer than {MAX_CHARS} characters")
        notes = self.notes()
        if len(notes) >= MAX_NOTES:
            raise ValueError(f"memory is full ({MAX_NOTES} notes); forget one first")
        self._save(notes + [note])
        return len(notes) + 1

    def forget(self, number: int) -> str:
        notes = self.notes()
        if not 1 <= number <= len(notes):
            raise ValueError(f"no note number {number}")
        removed = notes.pop(number - 1)
        self._save(notes)
        return removed

    def prompt_block(self) -> str:
        notes = self.notes()[:MAX_NOTES]
        if not notes:
            return ""
        lines = "".join(f"- {n[:MAX_CHARS]}\n" for n in notes)
        return f"Notes the user asked you to remember:\n{lines}\n"

    def _save(self, notes):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write("".join(n + "\n" for n in notes))
            os.replace(tmp, self.path)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)


def _clean(note: str) -> str:
    """One line, no control characters (they could drive the terminal when listed)."""
    return "".join(c for c in " ".join(note.split()) if c.isprintable())
