"""Ported from Wrdler's tests/test_check_emotion_css.py (snapshot / fix, no network)."""

from __future__ import annotations

import pytest

from st_emotion_css import core as cec


SOURCE = '''import streamlit as st

CSS = """<style>
/* Grid wrapper spacing */
.st-key-grid .st-emotion-cache-aaa111 {
    --app-css: "ui Grid wrapper spacing .aaa111 @ .st-key-grid";
    margin: 0;
}
/* Untagged button rule */
.st-emotion-cache-bbb222 > span, .st-emotion-cache-ccc333 {
    padding: 0;
}
/* .st-emotion-cache-aaa111 { color: red; } commented-out rule stays */
@media (max-width: 400px) {
    .st-emotion-cache-aaa111 { --app-css: "ui.aaa111 @ .st-key-grid"; gap: 0; }
}
</style>"""
'''


@pytest.fixture()
def src(tmp_path):
    p = tmp_path / "ui.py"
    p.write_text(SOURCE, encoding="utf-8")
    return p


def test_rules_have_spans_and_descriptions(src):
    rules = cec.extract_emotion_rules(src, "--app-css", src.parent)
    assert [r["selector_hashes"] for r in rules] == [["aaa111"], ["bbb222", "ccc333"], ["aaa111"]]
    text = src.read_text()
    for r in rules:
        a, b = r["sel_span"]
        assert "st-emotion-cache-" in text[a:b]
    assert cec.rule_description(rules[0], text) == "Grid wrapper spacing"
    # untagged: falls back to the comment above the rule
    assert cec.rule_description(rules[1], text) == "Untagged button rule"
    # bare tag with no description and no comment directly above
    assert cec.rule_description(rules[2], text) == ""


def test_rewrite_selectors_and_tags_only(src):
    text = src.read_text()
    rules = cec.extract_emotion_rules(src, "--app-css", src.parent)
    out = cec.rewrite_text(text, rules, {"aaa111": "zzz999", "ccc333": "yyy888"}, "--app-css")
    assert ".st-key-grid .st-emotion-cache-zzz999 {" in out
    assert '"ui Grid wrapper spacing .zzz999 @ .st-key-grid"' in out
    assert '"ui.zzz999 @ .st-key-grid"' in out
    assert ".st-emotion-cache-bbb222 > span, .st-emotion-cache-yyy888 {" in out
    # commented-out rule untouched
    assert "/* .st-emotion-cache-aaa111 { color: red; }" in out
    # idempotent with an empty mapping
    assert cec.rewrite_text(text, rules, {}, "--app-css") == text


def test_rewrite_does_not_touch_longer_hash(tmp_path):
    p = tmp_path / "x.css"
    p.write_text(".st-emotion-cache-ab1 {a:b} .st-emotion-cache-ab12 {c:d}\n")
    rules = cec.extract_emotion_rules(p, "--app-css", tmp_path)
    out = cec.rewrite_text(p.read_text(), rules, {"ab1": "new"}, "--app-css")
    assert out == ".st-emotion-cache-new {a:b} .st-emotion-cache-ab12 {c:d}\n"


def test_decide_new_hash():
    assert cec.decide_new_hash("a", ["a"], {"count": 1, "emotion": ["a"]}) == ("ok", "a")
    assert cec.decide_new_hash("a", ["a"], {"count": 1, "emotion": ["b"]}) == ("ok", "b")
    assert cec.decide_new_hash("a", ["x", "a"], {"count": 1, "emotion": ["y", "b"]}) == ("ok", "b")
    assert cec.decide_new_hash("a", ["a"], {"count": 1, "emotion": ["y", "b"]})[0] == "ambiguous"
    assert cec.decide_new_hash("a", ["a"], {"count": 2, "emotion": ["b"]})[0] == "ambiguous"
    assert cec.decide_new_hash("a", ["a"], {"count": 0, "emotion": []})[0] == "unresolved"
    assert cec.decide_new_hash("a", ["a"], {"count": 1, "emotion": []})[0] == "unresolved"


def _snap(locs_by_hash):
    return {
        "viewports": ["1280x900"],
        "scenarios": ["load"],
        "hashes": {
            h: {
                "status": "mapped" if locs else "not_found",
                "locators": [
                    {"selector": s, "states": ["load"], "viewports": ["1280x900"], "emotion": [h]} for s in locs
                ],
            }
            for h, locs in locs_by_hash.items()
        },
    }


def test_plan_fix_statuses():
    snap = _snap({"aaa": ["#a", "#a2"], "bbb": ["#b"], "ccc": ["#c1", "#c2"], "ddd": ["#d"], "eee": []})
    dom = {
        "#a": {"count": 1, "emotion": ["new1"]},
        "#a2": {"count": 1, "emotion": ["new1"]},
        "#b": {"count": 1, "emotion": ["bbb"]},
        "#c1": {"count": 1, "emotion": ["x1"]},
        "#c2": {"count": 1, "emotion": ["x2"]},
        "#d": {"count": 0, "emotion": []},
    }
    plan = cec.plan_fix(snap, lambda vp, st, sels: {s: dom.get(s, {"count": 0}) for s in sels})
    assert plan["aaa"]["status"] == "changed" and plan["aaa"]["new"] == "new1"
    assert plan["bbb"]["status"] == "unchanged"
    assert plan["ccc"]["status"] == "ambiguous"
    assert plan["ddd"]["status"] == "unresolved"
    assert plan["eee"]["status"] == "not_found"


def test_plan_fix_skips_states_not_run():
    snap = _snap({"aaa": ["#a"], "bbb": ["#b"]})
    snap["hashes"]["bbb"]["locators"][0]["states"] = ["settings"]
    snap["hashes"]["aaa"]["locators"].append(
        {"selector": "#a-settings", "states": ["settings"], "viewports": ["1280x900"], "emotion": ["aaa"]}
    )
    calls = []

    def observe(vp, st, sels):
        calls.append((vp, st))
        return {s: {"count": 1, "emotion": ["new"]} for s in sels}

    plan = cec.plan_fix(snap, observe)
    assert calls == [("1280x900", "load")]
    assert plan["aaa"] == {"status": "changed", "new": "new", "detail": ""}
    assert plan["bbb"]["status"] == "skipped"


def test_build_snapshot_with_observer_is_sorted(src):
    def observe(vp, st):
        return {
            "aaa111": {
                "count": 2,
                "locators": [
                    {"anchor": ".st-key-z", "path": "div", "selector": ".st-key-z > div", "unique": True, "emotion": ["aaa111"]},
                    {"anchor": ".st-key-a", "path": "", "selector": ".st-key-a", "unique": True, "emotion": ["aaa111"]},
                ],
            },
            "bbb222": {
                "count": 3,
                "locators": [{"anchor": "html", "path": "body > div", "selector": "html > body > div", "unique": False, "matches": 3, "emotion": ["bbb222"]}],
            },
        }

    data = cec.build_snapshot("http://x", [src], "--app-css", ["load", "played"], [(1280, 900), (390, 844)], 1000, observe=observe)
    a = data["hashes"]["aaa111"]
    assert a["status"] == "mapped"
    assert [l["anchor"] for l in a["locators"]] == [".st-key-a", ".st-key-z"]
    assert a["locators"][0]["states"] == ["load", "played"]
    assert a["locators"][0]["viewports"] == ["1280x900", "390x844"]
    assert data["hashes"]["bbb222"]["status"] == "ambiguous"
    assert data["hashes"]["ccc333"]["status"] == "not_found"
    statuses = [r["status"] for r in data["rules"]]
    assert statuses == ["mapped", "ambiguous", "mapped"]
    assert data["rules"][0]["description"] == "Grid wrapper spacing"
    assert cec.snapshot_flagged(data)


# ---------------------------------------------------------------------------
# Playwright: path building and re-finding on static HTML (skipped if absent)
# ---------------------------------------------------------------------------

HTML = """
<html><body>
<div class="stApp">
  <div data-testid="stVerticalBlock">
    <div class="st-key-grid st-emotion-cache-g1">
      <div data-testid="stHorizontalBlock">
        <div data-testid="stColumn" class="st-emotion-cache-col1">a</div>
        <div data-testid="stColumn" class="st-emotion-cache-col1">b</div>
      </div>
    </div>
    <div data-testid="stHorizontalBlock"><div data-testid="stColumn">other</div></div>
    <div class="app-share"><span><p class="st-emotion-cache-p1">x</p></span></div>
    <div id="react-aria123456-:r1:"><span class="st-emotion-cache-r1">y</span></div>
  </div>
</div>
</body></html>
"""


@pytest.fixture(scope="module")
def page():
    pw = pytest.importorskip("playwright.sync_api")
    try:
        p = pw.sync_playwright().start()
        browser = p.chromium.launch(headless=True)
    except Exception as exc:  # pragma: no cover - environment dependent
        pytest.skip(f"chromium unavailable: {exc}")
    pg = browser.new_page()
    pg.set_content(HTML)
    yield pg
    browser.close()
    p.stop()


def test_locate_and_resolve(page):
    found = cec.locate_hashes(page, ["g1", "col1", "p1", "r1", "missing"], ["app-share"])
    assert "missing" not in found
    assert found["g1"]["locators"][0]["selector"] == ".st-key-grid"
    cols = [l["selector"] for l in found["col1"]["locators"]]
    assert cols == [
        '.st-key-grid > div[data-testid="stHorizontalBlock"] > div[data-testid="stColumn"]:nth-of-type(1)',
        '.st-key-grid > div[data-testid="stHorizontalBlock"] > div[data-testid="stColumn"]:nth-of-type(2)',
    ]
    assert all(l["unique"] for l in found["col1"]["locators"])
    assert found["p1"]["locators"][0]["selector"] == ".app-share > span > p"
    # generated react-aria id is never used as an anchor
    assert "react-aria" not in found["r1"]["locators"][0]["selector"]
    assert found["r1"]["locators"][0]["unique"]

    # Simulate an upgrade: hashes change, structure stays.
    page.evaluate(
        "() => document.querySelectorAll('[class*=st-emotion-cache-col1]').forEach(e => {"
        " e.classList.remove('st-emotion-cache-col1'); e.classList.add('st-emotion-cache-col2'); })"
    )
    res = cec.resolve_selectors(page, cols + [".st-key-nope"])
    assert all(res[s] == {"count": 1, "emotion": ["col2"], "all": [["col2"]]} for s in cols)
    assert res[".st-key-nope"]["count"] == 0


def test_description_drops_tag_file_token_that_differs_from_stem(tmp_path):
    p = tmp_path / "ui_helpers.py"
    p.write_text('CSS = """<style>\n.st-emotion-cache-abc1 { --app-css: "ui_helper Mobile column width .abc1 @ #main"; }\n</style>"""\n')
    rec = cec.extract_emotion_rules(p, "--app-css", tmp_path)[0]
    assert rec["file"] == "ui_helpers"
    assert cec.rule_description(rec, p.read_text()) == "Mobile column width"
