import pytest

from odinson_switchwright.cli import main
from odinson_switchwright.memory import MAX_CHARS, MAX_NOTES, Memory


def test_add_list_forget_persist(tmp_path):
    path = tmp_path / "d" / "memory.txt"
    Memory(path).add("likes tea")
    Memory(path).add("lives in Ohio")
    assert Memory(path).notes() == ["likes tea", "lives in Ohio"]
    assert Memory(path).forget(1) == "likes tea"
    assert path.read_text(encoding="utf-8") == "lives in Ohio\n"
    assert not list(path.parent.glob("*.tmp"))


def test_limits_and_control_characters(tmp_path):
    m = Memory(tmp_path / "memory.txt")
    for bad in ("   ", "x" * (MAX_CHARS + 1)):
        with pytest.raises(ValueError):
            m.add(bad)
    with pytest.raises(ValueError):
        m.forget(1)
    m.add("one\ntwo \x1b[31mred")
    assert m.notes() == ["one two [31mred"]
    for i in range(MAX_NOTES - 1):
        m.add(f"n{i}")
    with pytest.raises(ValueError):
        m.add("overflow")
    assert len(m.notes()) == MAX_NOTES


def test_unreadable_file_is_never_overwritten(tmp_path):
    path = tmp_path / "memory.txt"
    path.write_bytes(b"\xff\xfe\x00bad")
    with pytest.raises(ValueError):
        Memory(path).add("new")
    assert path.read_bytes() == b"\xff\xfe\x00bad"


def _cli(tmp_path):
    base = ["--config", str(tmp_path / "c.json"), "--base-dir", str(tmp_path)]
    main(base + ["init"])
    return base


def _chat(monkeypatch, base, *lines):
    it = iter(lines)
    monkeypatch.setattr("builtins.input", lambda _="": next(it))
    assert main(base + ["chat"]) == 0


def test_note_reaches_a_later_session_until_forgotten(tmp_path, capsys, monkeypatch):
    base = _cli(tmp_path)
    _chat(monkeypatch, base, "/remember my cat is Nori", "/exit")
    capsys.readouterr()
    _chat(monkeypatch, base, "hello", "/exit")
    assert "my cat is Nori" in capsys.readouterr().out
    assert main(base + ["memory", "forget", "1"]) == 0
    capsys.readouterr()
    _chat(monkeypatch, base, "hello", "/exit")
    assert "Nori" not in capsys.readouterr().out


def test_nothing_is_saved_without_being_asked(tmp_path, monkeypatch):
    base = _cli(tmp_path)
    _chat(monkeypatch, base, "my password is hunter2", "/exit")
    assert not (tmp_path / ".odinson-switchwright" / "memory.txt").exists()


def test_memory_command(tmp_path, capsys):
    base = _cli(tmp_path)
    assert main(base + ["memory", "add", "prefers", "short", "answers"]) == 0
    capsys.readouterr()
    assert main(base + ["memory"]) == 0
    assert capsys.readouterr().out == "1. prefers short answers\n"
    assert main(base + ["memory", "forget", "abc"]) == 1
