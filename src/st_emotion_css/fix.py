"""``fix``: re-find mapped elements after an upgrade and rewrite changed hashes."""

from __future__ import annotations

import re
from pathlib import Path

from .browser import _new_page, _streamlit_version, _theme_base, parse_viewports, resolve_selectors
from .inventory import _rel, extract_emotion_rules, tag_declaration_re
from ._paths import project_root
from .snapshot import status_label
from .steps import _scenario_states


def decide_new_hash(old: str, recorded: list[str], observed: dict) -> tuple[str, str | None]:
    """Pick the new hash for one re-found element.

    Returns ``(kind, new_hash)``: kind is ``ok``, ``unresolved`` (path
    matched nothing or the element has no emotion class) or ``ambiguous``.
    """
    count = observed.get("count", 0)
    current = observed.get("emotion") or []
    if count <= 0:
        return "unresolved", None
    if count > 1:
        return "ambiguous", None
    if not current:
        return "unresolved", None
    if old in current:
        return "ok", old
    if len(current) == 1:
        return "ok", current[0]
    if old in recorded and len(current) == len(recorded):
        return "ok", current[recorded.index(old)]
    return "ambiguous", None


def plan_fix(snapshot: dict, observe) -> dict:
    """Decide old->new hashes from re-found elements.

    *observe* is ``(viewport_label, scenario, selectors) -> {selector: {count, emotion}}``.
    Returns ``{hash: {status, new, detail}}`` with status one of
    ``changed``, ``unchanged``, ``ambiguous``, ``unresolved``, ``not_found``,
    or ``skipped`` (recorded only in states/viewports this run did not visit).
    A hash is rewritten only if every visited locator re-finds one element
    and all of them agree on a single new hash.
    """
    hashes = snapshot.get("hashes", {})
    # Which selectors to resolve in each (viewport, scenario)
    wanted: dict[tuple[str, str], set[str]] = {}
    for h, entry in hashes.items():
        for loc in entry.get("locators", []):
            for vp in loc["viewports"]:
                for st in loc["states"]:
                    wanted.setdefault((vp, st), set()).add(loc["selector"])
    seen: dict[tuple[str, str], dict] = {}
    for vp in snapshot.get("viewports", []):
        for st in snapshot.get("scenarios", []):
            sels = sorted(wanted.get((vp, st), ()))
            if sels:
                seen[(vp, st)] = observe(vp, st, sels)

    plan: dict[str, dict] = {}
    for h in sorted(hashes):
        entry = hashes[h]
        if entry.get("status") == "not_found" or not entry.get("locators"):
            plan[h] = {"status": entry.get("status", "not_found"), "new": None, "detail": "not in snapshot DOM"}
            if entry.get("status") == "ambiguous":
                plan[h]["detail"] = "ambiguous in snapshot"
            continue
        news: set[str] = set()
        broken: list[str] = []
        clashes: list[str] = []
        visited_any = False
        for loc in entry["locators"]:
            kinds = []
            for vp in loc["viewports"]:
                for st in loc["states"]:
                    if (vp, st) not in seen:
                        continue  # state/viewport not part of this run
                    visited_any = True
                    obs = seen[(vp, st)].get(loc["selector"], {"count": 0})
                    kind, new = decide_new_hash(h, loc.get("emotion") or [h], obs)
                    kinds.append(kind)
                    if kind == "ok":
                        news.add(new)
                    elif kind == "ambiguous":
                        clashes.append(f"{loc['selector']} [{vp} {st}]")
            if kinds and "ok" not in kinds and "ambiguous" not in kinds:
                broken.append(loc["selector"])
        if entry.get("status") == "ambiguous":
            plan[h] = {"status": "ambiguous", "new": None, "detail": "ambiguous in snapshot"}
        elif not visited_any:
            plan[h] = {"status": "skipped", "new": None, "detail": "recorded only in scenarios/viewports not run"}
        elif len(news) > 1 or clashes:
            plan[h] = {
                "status": "ambiguous",
                "new": None,
                "detail": "new hashes: " + " ".join(sorted(news)) + ("; " + "; ".join(clashes[:3]) if clashes else ""),
            }
        elif broken:
            plan[h] = {"status": "unresolved", "new": None, "detail": "path broken: " + "; ".join(broken[:3])}
        elif not news:
            plan[h] = {"status": "unresolved", "new": None, "detail": "no element re-found"}
        else:
            new = next(iter(news))
            plan[h] = {"status": "unchanged" if new == h else "changed", "new": new, "detail": ""}
    return plan


def rewrite_text(text: str, rules: list[dict], mapping: dict[str, str], tag_prop: str) -> str:
    """Rewrite hashes in active rule selectors and in their tag values.

    Only the selector text and the tag declaration of each rule in *rules*
    (records from :func:`extract_emotion_rules` for this file) change;
    comments and commented-out rules are left alone.
    """
    if not mapping:
        return text
    tag_re = tag_declaration_re(tag_prop)
    sel_re = re.compile(r"(\.st-emotion-cache-)(" + "|".join(map(re.escape, mapping)) + r")(?![A-Za-z0-9])")
    tag_tok_re = re.compile(r"(?<![A-Za-z0-9-])(" + "|".join(map(re.escape, mapping)) + r")(?![A-Za-z0-9])")
    edits: list[tuple[int, int, str]] = []
    for r in rules:
        s0, s1 = r["sel_span"]
        sel = text[s0:s1]
        # keep comments inside the selector untouched
        parts = re.split(r"(/\*.*?\*/)", sel, flags=re.DOTALL)
        new_sel = "".join(
            p if p.startswith("/*") else sel_re.sub(lambda m: m.group(1) + mapping[m.group(2)], p) for p in parts
        )
        if new_sel != sel:
            edits.append((s0, s1, new_sel))
        b0, b1 = r["body_span"]
        body = text[b0:b1]
        m = tag_re.search(body)
        if m:
            v0, v1 = b0 + m.start(2), b0 + m.end(2)
            val = text[v0:v1]
            new_val = tag_tok_re.sub(lambda mm: mapping[mm.group(1)], val)
            if new_val != val:
                edits.append((v0, v1, new_val))
    for a, b, rep in sorted(set(edits), reverse=True):
        text = text[:a] + rep + text[b:]
    return text


def apply_fix(sources: list[Path], mapping: dict[str, str], tag_prop: str, dry_run: bool) -> list[str]:
    """Rewrite *sources*; return unified diff lines."""
    import difflib

    diff: list[str] = []
    for path in sources:
        text = path.read_text(encoding="utf-8")
        rules = extract_emotion_rules(path, tag_prop, project_root())
        local = {o: n for o, n in mapping.items() if any(o in r["selector_hashes"] for r in rules)}
        new = rewrite_text(text, rules, local, tag_prop)
        if new == text:
            continue
        rel = _rel(path)
        diff.extend(
            difflib.unified_diff(
                text.splitlines(keepends=True), new.splitlines(keepends=True), f"a/{rel}", f"b/{rel}"
            )
        )
        if not dry_run:
            path.write_text(new, encoding="utf-8")
    return diff


def live_observer(url: str, timeout_ms: int):
    """Return an ``observe(vp, scenario, selectors)`` that drives Playwright.

    Pages are visited per viewport in snapshot order, so one browser per
    viewport is reused. Call ``.close()`` when done.
    """
    from playwright.sync_api import sync_playwright

    state: dict = {"pw": sync_playwright().start(), "vp": None, "browser": None, "page": None}

    def observe(vp: str, scenario: str, selectors: list[str]) -> dict:
        if state["vp"] != vp:
            if state["browser"] is not None:
                state["browser"].close()
            state["browser"], state["page"] = _new_page(state["pw"], parse_viewports(vp)[0], timeout_ms)
            state["vp"] = vp
        for _name, _note in _scenario_states(state["page"], url, [scenario], timeout_ms):
            pass
        return resolve_selectors(state["page"], selectors)

    def close() -> None:
        if state["browser"] is not None:
            state["browser"].close()
        state["pw"].stop()

    observe.close = close  # type: ignore[attr-defined]
    return observe


def print_fix(plan: dict, snapshot: dict, sources_hashes: set[str]) -> dict[str, list[str]]:
    order = ("changed", "unchanged", "ambiguous", "unresolved", "skipped", "not_found")
    groups: dict[str, list[str]] = {k: [] for k in order}
    for h, p in plan.items():
        groups.setdefault(p["status"], []).append(h)
    print(
        f"Snapshot: Streamlit {snapshot.get('streamlit_version')} -> now {_streamlit_version()}, "
        f"theme {snapshot.get('theme_base')} -> {_theme_base()}"
    )
    for k in order:
        print(f"{status_label(k)}: {len(groups[k])}")
        if k in ("unchanged", "not_found", "skipped"):
            if k != "unchanged" and groups[k]:
                why = "never seen during the snapshot" if k == "not_found" else "states/viewports not run"
                print("  " + " ".join(f".{h}" for h in groups[k]) + f"  ({why})")
            continue
        for h in groups[k]:
            p = plan[h]
            arrow = f" -> .{p['new']}" if p.get("new") and p["new"] != h else ""
            detail = f"  {p['detail']}" if p.get("detail") else ""
            print(f"  .{h}{arrow}{detail}")
    extra = sorted(sources_hashes - set(snapshot.get("hashes", {})))
    if extra:
        print(f"not_in_map: {len(extra)} (hashes in the source but not in the snapshot; rerun --snapshot)")
        for h in extra:
            print(f"  .{h}")
    groups["not_in_map"] = extra
    return groups
