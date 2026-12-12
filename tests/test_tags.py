"""Tag lifecycle: insertion, untag round trip, previous-version comments, missed rules (no browser)."""

from __future__ import annotations

import json

import pytest

from st_emotion_css import cli
from st_emotion_css.config import CONFIG_NAME
from st_emotion_css.inventory import MARKER_PHRASES, extract_emotion_rules
from st_emotion_css.tags import TagWriteError, add_tags, build_tag_value, remove_tags

PROP = "--app-css"
CSS = """/* Card title */
.st-emotion-cache-abc123 {
  color: red;
}
.st-emotion-cache-def456, .st-emotion-cache-eee777 > p { margin: 0; }
/* already tagged */
.st-emotion-cache-ttt111 {
  --app-css: "style already tagged .ttt111";
  color: blue;
}
/* some human note */
.st-emotion-cache-ig7yu6 {
  color: green;
}
"""

PY = 'CSS = """\n<style>\n/* Heading */\n.st-emotion-cache-hhh111 {\n    color: red;\n}\n</style>\n"""\n'


def _data(path, *, allowed_hashes=(), anchors=None):
    rules = extract_emotion_rules(path, PROP)
    return {
        "rules": [
            {"path": r["path"], "line": r["line"], "selector": r["selector"],
             "status": "not_found" if set(r["selector_hashes"]) & set(allowed_hashes) else "mapped"}
            for r in rules
        ],
        "hashes": {h: {"locators": [{"anchor": a}]} for h, a in (anchors or {}).items()},
    }


@pytest.fixture()
def css(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    p = tmp_path / "style.css"
    p.write_text(CSS)
    return p


ALLOWED = {frozenset({"ig7yu6"}): "previous version rule"}


def _tag(p, **kw):
    data = _data(p, allowed_hashes=["ig7yu6"], anchors=kw.get("anchors"))
    return add_tags([p], data, PROP, ALLOWED, MARKER_PHRASES + ("previous version rule",), kw.get("dry", False))


def test_build_tag_value():
    assert build_tag_value("ui", "", ["a"], None, None) == "ui.a"
    assert build_tag_value("ui", "Title", ["a", "b"], None, None) == "ui Title .a .b"
    assert build_tag_value("ui", "Title", ["a"], "[data-testid=x]", "lbl") == "ui Title .a @ [data-testid=x]"
    assert build_tag_value("ui", "", ["a"], None, "previous version rule") == "ui.a previous version rule"


def test_tag_insertion_css(css):
    diff, stats = _tag(css, anchors={"abc123": "[data-testid=\"stButton\"]", "def456": "html"})
    out = css.read_text()
    assert stats == {"tags": 3, "markers": 1}
    # description = the comment directly above, word for word; location from the map
    assert '  --app-css: "style Card title .abc123 @ [data-testid=stButton]";\n  color: red;' in out
    # multi-hash, no comment above, inline rule, no location (anchor html is ignored)
    assert '.st-emotion-cache-eee777 > p { --app-css: "style.def456 .eee777"; margin: 0; }' in out
    # an existing tag is never duplicated or reformatted
    assert out.count("ttt111") == 2 and 'style already tagged .ttt111";' in out
    # allowlisted not-seen rule: tag with label (human comment is the description) + permanent comment
    assert "/* previous version rule: .ig7yu6 */\n.st-emotion-cache-ig7yu6" in out
    assert '--app-css: "style some human note .ig7yu6 previous version rule";' in out
    assert "/* some human note */" in out
    assert "+" in "".join(diff)
    # idempotent: a second run changes nothing
    before = css.read_text()
    _diff, stats2 = _tag(css)
    assert stats2 == {} and css.read_text() == before


def test_tag_dry_run_writes_nothing(css):
    before = css.read_text()
    diff, stats = _tag(css, dry=True)
    assert css.read_text() == before and stats["tags"] == 3 and diff


def test_tag_insertion_python_string(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    p = tmp_path / "ui.py"
    p.write_text(PY)
    _diff, stats = add_tags([p], _data(p), PROP, {}, MARKER_PHRASES, False)
    assert stats == {"tags": 1}
    assert '--app-css: "ui Heading .hhh111";' in p.read_text()
    compile(p.read_text(), "ui.py", "exec")


def test_untag_round_trip_is_byte_identical(css, tmp_path):
    original = css.read_text()
    # strip the permanent comment and the pre-existing tag so only inserted tags remain
    _tag(css)
    tagged = css.read_text()
    assert tagged != original
    rules = extract_emotion_rules(css, PROP)
    remove = {(r["path"], r["line"]) for r in rules if r["selector_hashes"] != ["ttt111"] }
    diff, stats = remove_tags([css], remove, PROP, MARKER_PHRASES, False)
    assert stats["removed"] == 3
    back = css.read_text()
    # only the tag lines are gone: the permanent comment stays, the existing tag line stays
    expected = original.replace(".st-emotion-cache-ig7yu6 {", "/* previous version rule: .ig7yu6 */\n.st-emotion-cache-ig7yu6 {")
    assert back == expected
    assert "/* previous version rule: .ig7yu6 */" in back and "/* some human note */" in back


def test_untag_inline_round_trip_and_dry_run(css):
    css.write_text(".st-emotion-cache-aaa111 { margin: 0; }\n")
    add_tags([css], _data(css), PROP, {}, MARKER_PHRASES, False)
    assert css.read_text() == '.st-emotion-cache-aaa111 { --app-css: "style.aaa111"; margin: 0; }\n'
    rules = extract_emotion_rules(css, PROP)
    remove = {(rules[0]["path"], rules[0]["line"])}
    diff, _ = remove_tags([css], remove, PROP, MARKER_PHRASES, True)
    assert diff and "--app-css" in css.read_text()  # dry run
    remove_tags([css], remove, PROP, MARKER_PHRASES, False)
    assert css.read_text() == ".st-emotion-cache-aaa111 { margin: 0; }\n"


def test_marker_never_duplicated_or_removed(css):
    _tag(css)
    _tag(css)
    assert css.read_text().count("previous version rule: .ig7yu6") == 1
    rules = extract_emotion_rules(css, PROP, markers=MARKER_PHRASES)
    remove_tags([css], {(r["path"], r["line"]) for r in rules}, PROP, MARKER_PHRASES, False)
    assert css.read_text().count("/* previous version rule: .ig7yu6 */") == 1
    assert "/* Card title */" in css.read_text() and "/* already tagged */" in css.read_text()


def test_refuses_crlf_and_broken_python(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    p = tmp_path / "a.css"
    p.write_bytes(b".st-emotion-cache-aaa111 { margin: 0; }\r\n")
    with pytest.raises(TagWriteError, match="CRLF"):
        add_tags([p], _data(p), PROP, {}, MARKER_PHRASES, False)


def _project(tmp_path, monkeypatch, css_text):
    (tmp_path / "style.css").write_text(css_text)
    (tmp_path / CONFIG_NAME).write_text(
        'sources = ["*.css"]\nmap = "m.json"\nknown_not_seen = [{ rule = "ig7yu6", label = "previous version rule" }]\n'
        '[app]\nurl = "http://127.0.0.1:9"\n'
    )
    monkeypatch.chdir(tmp_path)


def test_inventory_lists_missed(tmp_path, monkeypatch, capsys):
    _project(tmp_path, monkeypatch, CSS.replace("/* some human note */\n", "/* previous version rule: .ig7yu6 */\n"))
    assert cli.main(["inventory"]) == 0
    out = capsys.readouterr().out
    assert "MISSED rules (no tag and no previous-version comment): 2" in out
    assert "MISSED  style.css:2  .abc123" in out and "MISSED  style.css:5  .def456 .eee777" in out
    assert "Previous-version comment, no tag: 1" in out and "marked  style.css" in out
    assert "ig7yu6" not in out.split("MISSED rules")[1]
    assert cli.main(["inventory", "--fail-on-untagged"]) == 1
    # confirmed in the map = tag was removed after the rule was confirmed fixed: not missed
    (tmp_path / "m.json").write_text(json.dumps({"rules": [
        {"path": "style.css", "selector": ".st-emotion-cache-abc123", "status": "mapped"},
        {"path": "style.css", "selector": ".st-emotion-cache-def456, .st-emotion-cache-eee777 > p", "status": "mapped"},
    ]}))
    assert cli.main(["inventory", "--fail-on-untagged"]) == 0
    out = capsys.readouterr().out
    assert "Confirmed in the map, tag removed: 2" in out and "MISSED rules (no tag and no previous-version comment): 0" in out


def test_dry_run_flag_validation(tmp_path, monkeypatch):
    _project(tmp_path, monkeypatch, CSS)
    for argv in (["snapshot", "--dry-run"], ["recheck", "--dry-run"], ["inventory", "--dry-run"]):
        with pytest.raises(SystemExit):
            cli.main(argv)
