"""CLI: legacy flags, init, inventory, fix rewriting via a fake observer (no browser)."""

from __future__ import annotations

import json

import pytest

from st_emotion_css import cli, fix
from st_emotion_css.config import CONFIG_NAME

CSS = """/* Card title */
.st-emotion-cache-abc123 { --app-css: "style Card title .abc123"; color: red; }
.st-key-box .st-emotion-cache-def456 > p { margin: 0; }
/* .st-emotion-cache-old999 { color: blue; } */
"""


@pytest.fixture()
def project(tmp_path, monkeypatch):
    (tmp_path / "style.css").write_text(CSS)
    (tmp_path / CONFIG_NAME).write_text('sources = ["*.css"]\n[app]\nurl = "http://127.0.0.1:9"\n')
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_translate_legacy():
    t = cli.translate_legacy
    assert t(["--inventory-only", "--fail-on-untagged"]) == ["inventory", "--fail-on-untagged"]
    assert t(["--snapshot=m.json", "a.py"]) == ["snapshot", "--map", "m.json", "a.py"]
    assert t(["--fix", "--dry-run"]) == ["fix", "--dry-run"]
    assert t(["--url", "http://x", "--scenarios", "all"]) == ["check", "--url", "http://x", "--state", "all"]
    assert t(["inventory"]) == ["inventory"]
    assert t([]) == []


def test_inventory_and_fail_on_untagged(project, capsys):
    assert cli.main(["inventory"]) == 0
    out = capsys.readouterr().out
    assert "Tagged rules: 1" in out and "MISSED rules (no tag and no previous-version comment): 1" in out
    assert "old999" not in out
    assert cli.main(["inventory", "--fail-on-untagged"]) == 1
    assert cli.main(["--inventory-only", "--fail-on-untagged"]) == 1


def test_missing_sources_and_config_errors(project, capsys):
    assert cli.main(["inventory", "nope/*.py"]) == 2
    (project / CONFIG_NAME).write_text("bogus = 1\n")
    assert cli.main(["inventory"]) == 2
    assert "unknown top-level" in capsys.readouterr().err


def test_init(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert cli.main(["init"]) == 0
    assert (tmp_path / CONFIG_NAME).is_file()
    assert cli.main(["init"]) == 2
    assert cli.main(["init", "--force"]) == 0


def test_fix_missing_map_exits_2(project, capsys):
    assert cli.main(["fix", "--url", "http://127.0.0.1:9"]) == 2
    assert "snapshot file not found" in capsys.readouterr().err


def test_fix_end_to_end_with_fake_observer(project, monkeypatch, capsys):
    snap = {
        "format": 1, "viewports": ["1280x900"], "scenarios": ["load"], "sources": ["style.css"],
        "streamlit_version": "1.68.0", "theme_base": "light (default)",
        "hashes": {
            "abc123": {"status": "mapped", "locators": [
                {"selector": "#t", "states": ["load"], "viewports": ["1280x900"], "emotion": ["abc123"]}]},
            "def456": {"status": "not_found", "locators": []},
        },
    }
    (project / ".st-emotion-css").mkdir()
    (project / ".st-emotion-css" / "map.json").write_text(json.dumps(snap))

    def fake_live_observer(url, timeout_ms):
        def observe(vp, st, sels):
            return {s: {"count": 1, "emotion": ["new777"]} for s in sels}
        observe.close = lambda: None
        return observe

    monkeypatch.setattr(cli, "live_observer", fake_live_observer)
    assert cli.main(["fix", "--url", "http://x", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert ".abc123 -> .new777" in out and "not seen: 1" in out and "Diff (dry run" in out
    assert "abc123" in (project / "style.css").read_text()
    assert cli.main(["fix", "--url", "http://x"]) == 0
    text = (project / "style.css").read_text()
    assert ".st-emotion-cache-new777 {" in text and '"style Card title .new777"' in text
    assert "/* .st-emotion-cache-old999" in text


def test_status_label():
    assert fix.status_label("not_found") == "not seen"
    assert fix.status_label("mapped") == "mapped"
