"""Config parsing and the state/step runner (fake page, no browser)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover
    import tomli as tomllib

from st_emotion_css import steps
from st_emotion_css.config import CONFIG_NAME, TEMPLATE, ConfigError, find_config, load_config, parse_config

ROOT = Path(__file__).resolve().parent.parent


def test_template_and_examples_parse():
    parse_config(tomllib.loads(TEMPLATE), ROOT)
    wr = load_config(ROOT / "examples" / "wrdler" / CONFIG_NAME)
    assert list(wr.states) == ["initial", "played", "gameover", "leaderboard", "weekly", "hall", "settings"]
    assert wr.sources == ["wrdler/ui.py", "wrdler/ui_helpers.py"]
    assert wr.tag_prop == "--wrdler-css"
    assert wr.viewports == ["1280x900", "390x844"]
    assert wr.states["settings"]["goto"] == "?page=settings"
    mini = load_config(ROOT / "examples" / "minimal" / CONFIG_NAME)
    assert mini.start and mini.url


def test_find_config_walks_up(tmp_path):
    (tmp_path / CONFIG_NAME).write_text('sources = ["a.py"]\n')
    sub = tmp_path / "x" / "y"
    sub.mkdir(parents=True)
    assert find_config(sub) == (tmp_path / CONFIG_NAME).resolve()
    cfg = load_config(cwd=sub)
    assert cfg.root == tmp_path.resolve() and cfg.sources == ["a.py"]


def test_no_config_is_empty(tmp_path):
    cfg = load_config(cwd=tmp_path)
    assert cfg.path is None and cfg.states == {} and cfg.start is None


@pytest.mark.parametrize(
    "data, msg",
    [
        ({"bogus": 1}, "unknown top-level"),
        ({"app": {"port": 1}}, "unknown [app]"),
        ({"state": [{"goto": "?x"}]}, "needs a name"),
        ({"state": [{"name": "a"}, {"name": "a"}]}, "defined twice"),
        ({"state": [{"name": "a", "steps": [{"click": "x", "wait": 1}]}]}, "exactly one"),
        ({"state": [{"name": "a", "steps": [{"click": "x", "text": "y"}]}]}, "unknown key"),
        ({"state": [{"name": "all"}]}, "may not"),
    ],
)
def test_config_errors(data, msg):
    with pytest.raises(ConfigError, match=msg.replace("[", r"\[")):
        parse_config(data, Path("."))


def test_viewports_string_and_step_action():
    cfg = parse_config({"app": {"viewports": "1280x900, 390x844"}}, Path("."))
    assert cfg.viewports == ["1280x900", "390x844"]
    assert steps.step_action({"fill": "input", "text": "a", "press": "Enter"}) == "fill"
    assert steps.step_action({"press": "Escape"}) == "press"


class FakeEl:
    def __init__(self, page, sel):
        self.page, self.sel = page, sel

    def click(self, timeout=None):
        self.page.log.append(("click", self.sel))
        self.page.clicked.add(self.sel)


class FakeKeyboard:
    def __init__(self, page):
        self.page = page

    def press(self, key):
        self.page.log.append(("key", key))


class FakePage:
    """Records calls; elements exist if listed in *present*."""

    def __init__(self, present=(), dialog_after=None):
        self.present = set(present)
        self.log: list = []
        self.clicked: set = set()
        self.dialog_after = dialog_after
        self.keyboard = FakeKeyboard(self)

    def goto(self, url, **kw):
        self.log.append(("goto", url))

    def wait_for_selector(self, sel, timeout=None):
        if sel.startswith(".stApp"):
            return
        if not self.query_selector(sel):
            raise TimeoutError(f"timeout waiting for {sel}")

    def wait_for_timeout(self, ms):
        pass

    def query_selector(self, sel):
        if sel == "[role=dialog]" and self.dialog_after is not None:
            return object() if len(self.clicked) >= self.dialog_after else None
        return FakeEl(self, sel) if sel in self.present else None

    def query_selector_all(self, sel):
        return [FakeEl(self, f"{sel}#{i}") for i in range(3)] if sel == ".many" else []

    def click(self, sel, timeout=None):
        if sel not in self.present:
            raise TimeoutError(f"no {sel}")
        self.log.append(("click", sel))

    def fill(self, sel, text, timeout=None):
        if sel not in self.present:
            raise TimeoutError(f"no {sel}")
        self.log.append(("fill", sel, text))

    def press(self, sel, key, timeout=None):
        self.log.append(("press", sel, key))


@pytest.fixture(autouse=True)
def _reset_states():
    yield
    steps.configure({})


def test_click_all_with_ranges_until_and_limit():
    cells = {f".st-key-cell_{r}_{c} button" for r in range(2) for c in range(3)} - {".st-key-cell_0_1 button"}
    page = FakePage(cells, dialog_after=3)
    step = {"click_all": ".st-key-cell_{r}_{c} button", "ranges": {"r": 2, "c": 3}, "until": "[role=dialog]"}
    assert steps.run_step(page, "http://x", step, 1000) == "clicked=3"
    assert [s for k, s in page.log if k == "click"] == [
        ".st-key-cell_0_0 button", ".st-key-cell_0_2 button", ".st-key-cell_1_0 button"
    ]
    page2 = FakePage(cells)
    assert steps.run_step(page2, "http://x", dict(step, limit=2), 1000) == "clicked=2"
    page3 = FakePage()
    assert steps.run_step(page3, "http://x", {"click_all": ".many"}, 1000) == "clicked=3"


def test_states_goto_steps_and_failures():
    steps.configure({
        "played": {"goto": "", "steps": [
            {"fill": ".guess input", "text": "zzzz", "press": "Enter", "optional": True},
            {"click": ".ok"},
        ]},
        "broken": {"goto": "?page=x", "steps": [{"wait_for": ".never"}, {"click": ".ok"}]},
    })
    page = FakePage({".ok"})
    out = dict(steps._scenario_states(page, "http://app", ["played", "broken", "load", "?page=y", "zzz"], 1000))
    assert "step 1 (fill) skipped" in out["played"]
    assert "step 1 (wait_for) FAILED" in out["broken"]
    assert out["load"] == "page load" and out["?page=y"] == "query ?page=y"
    assert "unknown state" in out["zzz"]
    gotos = [u for k, u, *_ in page.log if k == "goto"]
    assert gotos == ["http://app", "http://app/?page=x", "http://app", "http://app/?page=y", "http://app"]
    # broken state stopped after its failing step: only played clicked .ok
    assert [e for e in page.log if e == ("click", ".ok")] == [("click", ".ok")]


def test_parse_scenarios_defaults():
    assert steps.parse_scenarios(None) == ["load"]
    steps.configure({"a": {}, "b": {}})
    assert steps.parse_scenarios(None) == ["a", "b"]
    assert steps.parse_scenarios("all") == ["a", "b"]
    assert steps.parse_scenarios("b, load") == ["b", "load"]


def test_busy_selector_waits(monkeypatch):
    steps.configure({}, busy_selector=".spin")
    page = FakePage({".spin"})
    calls = []
    page.query_selector = lambda sel: calls.append(sel) or (len(calls) < 3)
    steps._settle(page, 0)
    assert calls == [".spin", ".spin", ".spin"]
