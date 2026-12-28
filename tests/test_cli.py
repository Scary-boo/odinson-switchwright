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
