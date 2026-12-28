import json

from odinson_switchwright.cli import main


def test_init_then_route_and_run_offline(tmp_path, capsys):
    cfg = str(tmp_path / "c.json")
    base = ["--config", cfg, "--base-dir", str(tmp_path)]
    assert main(base + ["init"]) == 0
    capsys.readouterr()
    assert main(base + ["route", "fix a bug"]) == 0
    json.loads(capsys.readouterr().out)
    assert main(base + ["run", "fix a bug"]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True


def test_init_never_overwrites(tmp_path):
    cfg = tmp_path / "c.json"
    cfg.write_text("{}", encoding="utf-8")
    assert main(["--config", str(cfg), "init"]) == 1
    assert cfg.read_text(encoding="utf-8") == "{}"


def test_missing_config_is_readable(tmp_path, capsys):
    assert main(["--config", str(tmp_path / "none.json"), "report"]) == 2
    assert "init" in capsys.readouterr().err


def test_chat_keeps_history_and_exits(tmp_path, capsys, monkeypatch):
    cfg = str(tmp_path / "c.json")
    base = ["--config", cfg, "--base-dir", str(tmp_path)]
    main(base + ["init"])
    capsys.readouterr()
    lines = iter(["first question", "second question", "/exit"])
    monkeypatch.setattr("builtins.input", lambda _="": next(lines))
    assert main(base + ["chat"]) == 0
    replies = [x for x in capsys.readouterr().out.splitlines() if x.startswith("[demo]")]
    assert len(replies) == 2
    assert "User: first question" in replies[1]  # mock echoes the prompt it received
