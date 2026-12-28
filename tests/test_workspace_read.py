import io
import json
import os
import stat
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from odinson_switchwright.cli import main


class Terminal(io.StringIO):
    def isatty(self):
        return True


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    root = tmp_path / "workspace-text"
    root.mkdir()
    (root / "note.txt").write_bytes("hello ☃\n".encode())
    return root


def invoke(monkeypatch, filename, answer="yes", *, interactive=True):
    out, err = Terminal(), Terminal()
    with monkeypatch.context() as mp:
        mp.setattr(sys, "stdin", Terminal(answer + "\n") if interactive else io.StringIO(answer + "\n"))
        mp.setattr(sys, "stdout", out)
        mp.setattr(sys, "stderr", err)
        status = main(["read-text", filename])
    return status, out.getvalue(), err.getvalue()


def test_read_text_approved_once_without_config(workspace, monkeypatch):
    status, out, err = invoke(monkeypatch, "note.txt")
    assert status == 0
    assert json.loads(out) == "hello ☃\n"
    assert ascii(str(workspace / "note.txt")) in err
    assert "[y/N]" in err
    assert sorted(p.name for p in workspace.parent.iterdir()) == ["workspace-text"]


@pytest.mark.parametrize("interactive,answer", [(True, "no"), (True, ""), (False, "yes")])
def test_denial_does_not_open_workspace_or_write(workspace, monkeypatch, interactive, answer):
    def forbidden(*args, **kwargs):
        pytest.fail("denial must not open or inspect the workspace")

    with monkeypatch.context() as mp:
        mp.setattr(os, "open", forbidden)
        mp.setattr(os, "lstat", forbidden)
        status, out, err = invoke(mp, "note.txt", answer, interactive=interactive)
    assert status != 0
    assert out == ""
    assert "not approved" in err
    assert (workspace / "note.txt").read_bytes() == "hello ☃\n".encode()
    assert sorted(p.name for p in workspace.parent.iterdir()) == ["workspace-text"]


@pytest.mark.parametrize("name", ["../note.txt", "..\\note.txt", "sub/note.txt", "/note.txt", "C:note.txt", "note.txt:secret", "\\\\server\\share\\note.txt", "NUL.txt", ".env", "note.bin"])
def test_rejects_unsafe_names_before_asking(workspace, monkeypatch, name):
    status, out, err = invoke(monkeypatch, name)
    assert status != 0 and out == ""
    assert "[y/N]" not in err


@pytest.mark.parametrize("payload,expected", [(None, "not found"), (b"x" * 4097, "4096"), (b"\xff", "UTF-8"), (b"\x00", "text")])
def test_read_errors_never_emit_contents(workspace, monkeypatch, payload, expected):
    target = workspace / "bad.txt"
    if payload is not None:
        target.write_bytes(payload)
    status, out, err = invoke(monkeypatch, "bad.txt")
    assert status != 0 and out == ""
    assert expected in err


def test_directory_is_not_a_file(workspace, monkeypatch):
    (workspace / "dir.txt").mkdir()
    assert invoke(monkeypatch, "dir.txt")[:2] == (1, "")


def test_hard_link_is_denied(workspace, monkeypatch):
    outside = workspace.parent / "outside.txt"
    outside.write_text("outside data", encoding="utf-8")
    try:
        os.link(outside, workspace / "link.txt")
    except OSError as exc:
        pytest.skip(f"hard links unavailable: {exc}")
    assert invoke(monkeypatch, "link.txt")[:2] == (1, "")


def test_workspace_link_or_junction_is_denied(workspace, monkeypatch):
    outside = workspace.parent / "outside"
    workspace.rename(outside)
    if os.name == "nt":
        # Fixture only: Windows directory junctions do not require symlink privileges.
        result = subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", str(workspace), str(outside)], capture_output=True)
        assert result.returncode == 0, result.stderr
    else:
        workspace.symlink_to(outside, target_is_directory=True)
    assert invoke(monkeypatch, "note.txt")[:2] == (1, "")


def test_file_symlink_is_denied(workspace, monkeypatch):
    outside = workspace.parent / "outside.txt"
    outside.write_text("outside data", encoding="utf-8")
    try:
        (workspace / "link.txt").symlink_to(outside)
    except OSError as exc:
        pytest.skip(f"file symlinks unavailable: {exc}")
    assert invoke(monkeypatch, "link.txt")[:2] == (1, "")


def test_reported_symlink_is_denied_without_opening(workspace, monkeypatch):
    """Runs where real symlinks can't be created: lstat is faked to report one."""
    real = Path.lstat

    def fake(path):
        if path.name == "note.txt":
            return SimpleNamespace(st_mode=stat.S_IFLNK | 0o777, st_nlink=1)
        return real(path)

    monkeypatch.setattr(Path, "lstat", fake)
    monkeypatch.setattr(os, "open", lambda *a, **k: pytest.fail("a link must not be opened"))
    status, out, err = invoke(monkeypatch, "note.txt")
    assert (status, out) == (1, "")
    assert "without links" in err
