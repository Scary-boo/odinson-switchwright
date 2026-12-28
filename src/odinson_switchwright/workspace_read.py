"""One explicitly approved, bounded local text read. Never reads without a fresh yes."""
from __future__ import annotations

import json
import os
import re
import stat
import sys
from pathlib import Path

MAX_BYTES = 4096
_NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,79}\.txt", re.ASCII | re.IGNORECASE)
_DEVICE = re.compile(r"(?:con|prn|aux|nul|com[0-9]|lpt[0-9])\.txt", re.IGNORECASE)
_REPARSE = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)


def _plain(info, kind):
    return kind(info.st_mode) and not (getattr(info, "st_file_attributes", 0) & _REPARSE)


def _file(info):
    if not _plain(info, stat.S_ISREG) or info.st_nlink != 1:
        raise ValueError("only ordinary files without links are allowed")
    return info


def _directory(path):
    info = path.lstat()
    if not _plain(info, stat.S_ISDIR):
        raise ValueError("workspace must be an ordinary directory without links")
    return info


def _check_drive(cwd):
    if os.name == "nt":
        from ctypes import WinDLL, c_wchar_p

        if not re.fullmatch(r"[A-Za-z]:", cwd.drive):
            raise ValueError("a local drive-letter workspace is required")
        # Removable, fixed, and RAM disks only; deny UNC and mapped network drives.
        if WinDLL("kernel32").GetDriveTypeW(c_wchar_p(cwd.anchor)) not in (2, 3, 6):
            raise ValueError("a local disk workspace is required")


def _read(root, path, max_bytes=MAX_BYTES):
    _check_drive(root.parent)
    # Skip the volume root, but reject reparse points/symlinks in the rest of the path.
    parents = [p for p in reversed(root.parents) if p != p.parent] + [root]
    workspace = [_directory(p) for p in parents]
    before = _file(path.lstat())
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    flags |= getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags), "rb") as fh:
        opened = _file(os.fstat(fh.fileno()))
        if (not os.path.samestat(before, opened)
                or any(not os.path.samestat(old, _directory(p)) for old, p in zip(workspace, parents))
                or not os.path.samestat(opened, _file(path.lstat()))):
            raise ValueError("workspace or file changed before reading")
        if opened.st_size > max_bytes:
            raise ValueError(f"file exceeds {max_bytes} bytes")
        raw = fh.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise ValueError(f"file exceeds {max_bytes} bytes")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeError as exc:
        raise ValueError("file is not valid UTF-8") from exc
    if any(not (ch.isprintable() or ch in "\r\n\t") for ch in text):
        raise ValueError("file contains non-text control characters")
    return text, raw


def read_with_approval(filename, notice, *, with_bytes=False, max_bytes=MAX_BYTES):
    """Return approved text (optionally with the original bytes), or raise a safe ValueError."""
    if not _NAME.fullmatch(filename) or _DEVICE.fullmatch(filename):
        raise ValueError("use a simple .txt filename inside workspace-text/")
    approved = False
    if all(stream and stream.isatty() for stream in (sys.stdin, sys.stdout, sys.stderr)):
        root = Path.cwd() / "workspace-text"
        path = root / filename
        print(f"{notice.format(path=ascii(str(path)))} [y/N] ", end="", file=sys.stderr, flush=True)
        try:
            answer = sys.stdin.readline(16)
            approved = answer.endswith("\n") and answer.strip().lower() in {"y", "yes"}
            print(file=sys.stderr)
        except (OSError, KeyboardInterrupt):
            pass
    if not approved:
        raise ValueError("not approved (an interactive yes is required)")
    try:
        text, raw = _read(root, path, max_bytes)
        return (text, raw) if with_bytes else text
    except FileNotFoundError:
        raise ValueError("workspace or file not found") from None
    except OSError:
        raise ValueError("could not read the file") from None


def cmd_read_text(args):
    try:
        print(json.dumps(read_with_approval(args.filename, "Read {path} locally (nothing sent to a model)?")))
    except ValueError as exc:
        print(f"read-text: {exc}", file=sys.stderr)
        return 1
    return 0
