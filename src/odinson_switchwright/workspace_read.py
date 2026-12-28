"""One explicitly approved local text read; no config, providers, or tool loop."""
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


def _read(root, path):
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
        if opened.st_size > MAX_BYTES:
            raise ValueError(f"file exceeds {MAX_BYTES} bytes")
        raw = fh.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError(f"file exceeds {MAX_BYTES} bytes")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeError as exc:
        raise ValueError("file is not valid UTF-8") from exc
    if any(not (ch.isprintable() or ch in "\r\n\t") for ch in text):
        raise ValueError("file contains non-text control characters")
    return text


def cmd_read_text(args):
    if not _NAME.fullmatch(args.filename) or _DEVICE.fullmatch(args.filename):
        print("read-text: use a simple .txt filename inside workspace-text/", file=sys.stderr)
        return 1
    if all(stream and stream.isatty() for stream in (sys.stdin, sys.stdout, sys.stderr)):
        root = Path.cwd() / "workspace-text"
        path = root / args.filename
        print(f"Read {str(path)!a} locally (nothing sent to a model)? [y/N] ", end="", file=sys.stderr, flush=True)
        try:
            approved = sys.stdin.readline(16).strip().lower() in {"y", "yes"}
        except (OSError, KeyboardInterrupt):
            approved = False
        if approved:
            try:
                print(json.dumps(_read(root, path)))
                return 0
            except FileNotFoundError:
                detail = "workspace or file not found"
            except OSError:
                detail = "could not read the file"
            except ValueError as exc:
                detail = str(exc)
            print(f"read-text: {detail}", file=sys.stderr)
            return 1
    print("read-text: not approved (an interactive yes is required)", file=sys.stderr)
    return 1
