"""Drive the app into named states before collecting elements.

``load`` (built in) just opens the URL and waits for Streamlit. Every other
state comes from the project's ``.st-emotion-css.toml`` (``[[state]]``): an
optional ``goto`` (query string, path or full URL) followed by a few plain
Playwright steps. A step that fails is noted against its state and the
remaining steps of that state are skipped (unless the step is ``optional``).
"""

from __future__ import annotations

import itertools

LOAD_SCENARIO = "load"

# Filled in by the CLI from the config (see :func:`configure`).
STATES: dict[str, dict] = {}
SETTINGS: dict = {}

# Action keys a step may use. Each step has exactly one of these.
ACTIONS = ("goto", "click", "click_all", "fill", "select", "press", "hover", "wait_for", "wait", "scroll_to")
# Extra keys allowed per action (plus "optional" and "timeout" on every step).
MODIFIERS = {
    "click_all": {"limit", "until", "delay", "ranges"},
    "fill": {"text", "press"},
    "select": {"value"},
}
COMMON = {"optional", "timeout"}


def configure(states: dict[str, dict] | None = None, busy_selector: str | None = None) -> None:
    """Install the config's states and settle options."""
    STATES.clear()
    STATES.update(states or {})
    SETTINGS.clear()
    if busy_selector:
        SETTINGS["busy_selector"] = busy_selector


def step_action(step: dict) -> str:
    """Return the action key of *step*; raise ``ValueError`` if it is malformed."""
    if not isinstance(step, dict):
        raise ValueError(f"step must be a table, got {step!r}")
    if "fill" in step:
        action = "fill"
    else:
        found = [k for k in ACTIONS if k in step]
        if len(found) != 1:
            raise ValueError(f"step needs exactly one of {', '.join(ACTIONS)}: {step!r}")
        action = found[0]
    extra = set(step) - {action} - COMMON - MODIFIERS.get(action, set())
    if extra:
        raise ValueError(f"unknown key(s) {', '.join(sorted(extra))} in {action} step: {step!r}")
    return action


def _settle(page, extra_ms: int = 3000) -> None:
    try:
        page.wait_for_selector(".stApp, [data-testid='stAppViewContainer'], iframe", timeout=30000)
    except Exception:
        pass
    page.wait_for_timeout(extra_ms)
    # Optional app-specific "busy" selector from the config ([app].busy_selector),
    # e.g. a spinner class: wait (up to 15 s) while it matches.
    busy_sel = SETTINGS.get("busy_selector")
    for _ in range(15 if busy_sel else 0):
        try:
            busy = bool(page.query_selector(busy_sel))
        except Exception:
            busy = False
        if not busy:
            break
        page.wait_for_timeout(1000)
    page.wait_for_timeout(1000)
def _goto(page, base: str, query: str, timeout_ms: int) -> None:
    if not query:
        page.goto(base, wait_until="load", timeout=timeout_ms)
    else:
        sep = "" if base.endswith("/") else "/"
        page.goto(base + sep + query, wait_until="load", timeout=timeout_ms)
    _settle(page, 4000)


def _goto_target(page, base: str, target: str, timeout_ms: int) -> None:
    """``_goto`` that also accepts a full URL."""
    if target.startswith(("http://", "https://")):
        page.goto(target, wait_until="load", timeout=timeout_ms)
        _settle(page, 4000)
    else:
        _goto(page, base, target, timeout_ms)


def _click_all(page, step: dict) -> int:
    """Click every match of a selector, re-querying after each click.

    With ``ranges = {r = 6, c = 8}`` the selector is a template
    (``.st-key-cell_{r}_{c} button``) expanded over those ranges in order;
    missing elements are skipped. ``until`` stops as soon as that selector
    matches (e.g. a dialog opened); ``limit`` caps the clicks.
    """
    sel = step["click_all"]
    limit = step.get("limit")
    until = step.get("until")
    delay = int(step.get("delay", 700))
    ranges = step.get("ranges") or {}
    clicked = 0

    if ranges:
        keys = list(ranges)
        combos = itertools.product(*(range(int(ranges[k])) for k in keys))
        getters = ((lambda s=sel.format(**dict(zip(keys, combo))): page.query_selector(s)) for combo in combos)
    else:
        total = len(page.query_selector_all(sel))

        def nth(i: int):
            els = page.query_selector_all(sel)
            return els[i] if i < len(els) else None

        getters = ((lambda i=i: nth(i)) for i in range(total))

    for get in getters:
        if limit is not None and clicked >= int(limit):
            break
        if until and page.query_selector(until):
            break
        el = get()
        if el is None:
            continue
        try:
            el.click(timeout=5000)
        except Exception:
            continue
        clicked += 1
        page.wait_for_timeout(delay)
    return clicked


def run_step(page, base: str, step: dict, timeout_ms: int) -> str:
    """Run one step; return a short note (empty if nothing to report)."""
    action = step_action(step)
    t = int(step.get("timeout", min(timeout_ms, 15000)))
    if action == "goto":
        _goto_target(page, base, str(step["goto"]), timeout_ms)
    elif action == "click":
        page.click(step["click"], timeout=t)
        page.wait_for_timeout(700)
    elif action == "click_all":
        return f"clicked={_click_all(page, step)}"
    elif action == "fill":
        page.fill(step["fill"], str(step.get("text", "")), timeout=t)
        if step.get("press"):
            page.press(step["fill"], str(step["press"]), timeout=t)
            page.wait_for_timeout(700)
    elif action == "select":
        page.select_option(step["select"], str(step.get("value", "")), timeout=t)
        page.wait_for_timeout(700)
    elif action == "press":
        page.keyboard.press(str(step["press"]))
        page.wait_for_timeout(300)
    elif action == "hover":
        page.hover(step["hover"], timeout=t)
        page.wait_for_timeout(300)
    elif action == "wait_for":
        page.wait_for_selector(step["wait_for"], timeout=t)
    elif action == "wait":
        page.wait_for_timeout(int(step["wait"]))
    elif action == "scroll_to":
        page.locator(step["scroll_to"]).first.scroll_into_view_if_needed(timeout=t)
        page.wait_for_timeout(300)
    return ""


def run_state(page, base: str, state: dict, timeout_ms: int) -> str:
    """Open the state's ``goto`` (default: the app URL) and run its steps."""
    _goto_target(page, base, str(state.get("goto") or ""), timeout_ms)
    notes: list[str] = []
    for i, step in enumerate(state.get("steps") or [], 1):
        try:
            note = run_step(page, base, step, timeout_ms)
            if note:
                notes.append(note)
        except Exception as exc:
            action = step_action(step) if isinstance(step, dict) else "?"
            msg = str(exc).strip().splitlines()[0] if str(exc).strip() else type(exc).__name__
            if step.get("optional"):
                notes.append(f"step {i} ({action}) skipped: {msg}")
                continue
            notes.append(f"step {i} ({action}) FAILED: {msg}")
            break
    return " ".join(notes)


def _scenario_states(page, base: str, names: list[str], timeout_ms: int):
    """Yield ``(name, note)`` after driving *page* into each named state.

    ``load`` only opens the URL. Other names come from the config; a name
    starting with ``?`` is opened as a query string. Unknown names load the
    URL and say so in the note.
    """
    for name in names:
        note = ""
        if name in STATES:
            note = run_state(page, base, STATES[name], timeout_ms)
        elif name == LOAD_SCENARIO:
            _goto(page, base, "", timeout_ms)
            note = "page load"
        elif name.startswith("?"):
            _goto(page, base, name, timeout_ms)
            note = f"query {name}"
        else:
            _goto(page, base, "", timeout_ms)
            note = f"unknown state {name!r}; loaded URL"
        yield name, note


def parse_scenarios(value: str | None) -> list[str]:
    """Parse ``--state``. Default (or ``all``): every configured state, else ``load``."""
    value = (value or "").strip()
    if not value or value == "all":
        return list(STATES) or [LOAD_SCENARIO]
    return [s.strip() for s in value.split(",") if s.strip()] or [LOAD_SCENARIO]
