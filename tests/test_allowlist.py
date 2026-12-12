
"""known_not_seen allowlist: parsing, matching and exit codes (no browser)."""

from __future__ import annotations

import json

import pytest

from st_emotion_css import cli
from st_emotion_css.config import CONFIG_NAME, ConfigError, load_config, parse_config
from st_emotion_css.snapshot import allowed_label, is_allowed, snapshot_flagged
from pathlib import Path

CSS = """.st-emotion-cache-abc123 { --app-css: "style .abc123"; color: red; }
.st-emotion-cache-def456, .st-emotion-cache-eee777 > p { --app-css: "style .def456 .eee777"; margin: 0; }
"""


def test_parse_known_not_seen():
    cfg = parse_config({"known_not_seen": ["ig7yu6", ".ckafi0 .v4979v", "a, b"]}, Path("."))
    assert cfg.known_not_seen == {frozenset({"ig7yu6"}): None, frozenset({"ckafi0", "v4979v"}): None, frozenset({"a", "b"}): None}
    lab = parse_config({"known_not_seen": [{"rule": ".ig7yu6", "label": "previous version rule"}, "abc"]}, Path("."))
    assert lab.known_not_seen == {frozenset({"ig7yu6"}): "previous version rule", frozenset({"abc"}): None}
    assert parse_config({}, Path(".")).known_not_seen == {}
    with pytest.raises(ConfigError, match="known_not_seen"):
        parse_config({"known_not_seen": [1]}, Path("."))
    with pytest.raises(ConfigError, match="rule"):
        parse_config({"known_not_seen": [{"label": "x"}]}, Path("."))
    with pytest.raises(ConfigError, match="empty"):
        parse_config({"known_not_seen": ["  "]}, Path("."))


def test_match_is_by_whole_hash_list():
    allowed = [frozenset({"ckafi0", "v4979v"}), frozenset({"ig7yu6"})]
    assert is_allowed(["v4979v", "ckafi0", "ckafi0"], allowed)
    assert is_allowed(["ig7yu6"], allowed)
    # one hash of a two-hash rule does not allow it, and a superset does not either
    assert not is_allowed(["ckafi0"], allowed)
    assert not is_allowed(["ig7yu6", "zzz"], allowed)
    assert not is_allowed(["ig7yu6"], [])


def _rules(*items):
    return {"rules": [{"status": s, "unused": u, "hashes": h} for s, u, h in items]}


def test_snapshot_flagged_respects_allowlist_and_unused():
    data = _rules(("not_found", False, ["ig7yu6"]), ("mapped", False, ["abc"]))
    assert snapshot_flagged(data)
    assert not snapshot_flagged(data, [frozenset({"ig7yu6"})])
    assert not snapshot_flagged(data, {frozenset({"ig7yu6"}): "previous version rule"})
    # ambiguous is never allowed away
    amb = _rules(("ambiguous", False, ["ig7yu6"]))
    assert snapshot_flagged(amb, [frozenset({"ig7yu6"})])
    assert not snapshot_flagged(_rules(("not_found", True, ["x"])))


@pytest.fixture()
def project(tmp_path, monkeypatch):
    (tmp_path / "style.css").write_text(CSS)
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _write_cfg(project, allow):
    text = 'sources = ["*.css"]\n[app]\nurl = "http://127.0.0.1:9"\n'
    if allow:
        text = 'sources = ["*.css"]\nknown_not_seen = ["def456 .eee777"]\n[app]\nurl = "http://127.0.0.1:9"\n'
    (project / CONFIG_NAME).write_text(text)


def _fake_snapshot(url, sources, tag_prop, scenarios, viewports, timeout_ms):
    return {
        "streamlit_version": "1.68.0", "theme_base": "dark", "url": url,
        "scenarios": scenarios, "viewports": ["1280x900"],
        "summary": {"hashes": {"mapped": 1, "not_found": 2}, "rules": {"mapped": 1, "not_found": 1}},
        "hashes": {"abc123": {"status": "mapped", "locators": []}, "def456": {"status": "not_found", "locators": []},
                    "eee777": {"status": "not_found", "locators": []}},
        "rules": [
            {"status": "mapped", "unused": False, "hashes": ["abc123"], "path": "style.css", "line": 1},
            {"status": "not_found", "unused": False, "hashes": ["def456", "eee777"], "path": "style.css", "line": 2},
        ],
    }


def test_snapshot_exit_code_with_allowlist(project, monkeypatch, capsys):
    monkeypatch.setattr(cli, "build_snapshot", _fake_snapshot)
    _write_cfg(project, allow=False)
    assert cli.main(["snapshot", "--url", "http://x"]) == 1
    _write_cfg(project, allow=True)
    assert cli.main(["snapshot", "--url", "http://x"]) == 0
    out = capsys.readouterr().out
    assert "not seen (allowed)  style.css:2" in out
    (project / CONFIG_NAME).write_text(
        'sources = ["*.css"]\nknown_not_seen = [{ rule = "eee777 def456", label = "previous version rule" }]\n'
    )
    assert cli.main(["snapshot", "--url", "http://x"]) == 0
    assert "not seen (previous version rule)  style.css:2" in capsys.readouterr().out


def _fake_check(seen):
    def check_url(url, records, source_hashes, timeout_ms, viewport=None, scenarios=None, screenshots=None, dump=None):
        results = []
        for rec in records:
            present = bool(set(rec["selector_hashes"]) & seen)
            results.append({**rec, "any_present": present, "status": [(h, present) for h in rec["hashes"]],
                            "present_where": {h: [] for h in rec["hashes"]}})
        return {
            "url": url, "requested_url": url, "viewport": f"{viewport[0]}x{viewport[1]}",
            "scenarios": {s: {"classes": 1, "note": ""} for s in scenarios}, "frame_urls": [],
            "dom_class_count": len(seen),
            "present_hashes": [h for r in records for h in r["hashes"] if set(r["selector_hashes"]) & seen],
            "present_where": {}, "missing_hashes": sorted(source_hashes - seen), "rule_results": results,
            "source_present": sorted(source_hashes & seen), "source_missing": sorted(source_hashes - seen),
        }
    return check_url


def test_check_and_recheck_exit_codes_with_allowlist(project, monkeypatch, capsys):
    monkeypatch.setattr(cli, "check_url", _fake_check({"abc123"}))
    _write_cfg(project, allow=False)
    assert cli.main(["check", "--url", "http://x"]) == 1
    assert cli.main(["recheck", "--url", "http://x"]) == 1
    _write_cfg(project, allow=True)
    assert cli.main(["check", "--url", "http://x"]) == 0
    assert cli.main(["recheck", "--url", "http://x"]) == 0
    out = capsys.readouterr().out
    assert "not seen (allowed)  style.css:2" in out
    assert "missing rule (allowed)" in out
    (project / CONFIG_NAME).write_text(
        'sources = ["*.css"]\nknown_not_seen = [{ rule = "def456 .eee777", label = "previous version rule" }]\n'
    )
    assert cli.main(["recheck", "--url", "http://x"]) == 0
    out = capsys.readouterr().out
    assert "not seen (previous version rule)  style.css:2" in out and "missing rule (previous version rule)" in out
    # an allowlist that does not cover the rule still fails
    (project / CONFIG_NAME).write_text('sources = ["*.css"]\nknown_not_seen = ["def456"]\n')
    assert cli.main(["recheck", "--url", "http://x"]) == 1


def test_fix_resnapshot_exit_code_with_allowlist(project, monkeypatch, capsys):
    (project / "map.json").write_text(json.dumps({
        "format": 1, "viewports": ["1280x900"], "scenarios": ["load"], "sources": ["style.css"],
        "hashes": {"def456": {"status": "not_found", "locators": []},
        "eee777": {"status": "not_found", "locators": []},
        "abc123": {"status": "mapped", "locators": [
            {"selector": "#t", "states": ["load"], "viewports": ["1280x900"], "emotion": ["abc123"]}]}},
    }))

    def fake_live_observer(url, timeout_ms):
        def observe(vp, st, sels):
            return {s: {"count": 1, "emotion": ["abc123"]} for s in sels}
        observe.close = lambda: None
        return observe

    monkeypatch.setattr(cli, "live_observer", fake_live_observer)
    monkeypatch.setattr(cli, "build_snapshot", _fake_snapshot)
    _write_cfg(project, allow=False)
    assert cli.main(["fix", "--map", "map.json", "--url", "http://x", "--resnapshot"]) == 1
    _write_cfg(project, allow=True)
    assert cli.main(["fix", "--map", "map.json", "--url", "http://x", "--resnapshot"]) == 0


def test_example_config_allowlists_wrdler_rules():
    root = Path(__file__).resolve().parent.parent
    cfg = load_config(root / "examples" / "wrdler" / CONFIG_NAME)
    assert set(cfg.known_not_seen) == {
        frozenset({"ig7yu6"}), frozenset({"ckafi0", "v4979v"}), frozenset({"1tj828o"}),
        frozenset({"1hxuzh3"}), frozenset({"1n1mx2j", "1tuyxh3"}), frozenset({"tqxvbr"}),
    }
    assert set(cfg.known_not_seen.values()) == {"previous version rule"}
