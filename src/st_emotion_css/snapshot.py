"""``snapshot``: map every hash rule to its live elements before a Streamlit upgrade."""

from __future__ import annotations

from pathlib import Path

from .browser import MAX_LOCATORS_PER_HASH, _new_page, _streamlit_version, _theme_base, _vp_label, locate_hashes
from .inventory import _load_rules, _rel, _text_for, custom_classes, normalize_tag_prop, rule_description
from .steps import _scenario_states

DEFAULT_MAP = ".st-emotion-css/map.json"


def status_label(status: str) -> str:
    """Report label for a map status: ``not_found`` is shown as ``not seen``."""
    return "not seen" if status == "not_found" else status


MAP_FORMAT_VERSION = 1


DEFAULT_SNAPSHOT_VIEWPORTS = "1280x900,390x844"




def build_snapshot(
    url: str,
    sources: list[Path],
    tag_prop: str,
    scenarios: list[str],
    viewports: list[tuple[int, int]],
    timeout_ms: int,
    observe=None,
) -> dict:
    """Load the app and build the emotion-css map (see ``--snapshot``).

    *observe* is an optional callable ``(viewport_label, scenario) -> dict``
    used by tests instead of Playwright; it must return the same shape as
    :func:`locate_hashes`.
    """
    rules = _load_rules(sources, tag_prop)
    hashes = sorted({h for r in rules for h in r["selector_hashes"]})
    custom = custom_classes(sources)
    # (anchor, path) -> info, per hash
    found: dict[str, dict] = {h: {"count": 0, "locs": {}} for h in hashes}

    def absorb(vp_label: str, scenario: str, data: dict) -> None:
        for h, rec in data.items():
            if h not in found:
                continue
            slot = found[h]
            slot["count"] = max(slot["count"], rec["count"])
            for loc in rec["locators"]:
                key = (loc["anchor"], loc["path"])
                cur = slot["locs"].setdefault(
                    key,
                    {
                        "anchor": loc["anchor"],
                        "path": loc["path"],
                        "selector": loc["selector"],
                        "states": set(),
                        "viewports": set(),
                        "emotion": loc.get("emotion") or [h],
                        "unique": True,
                        "matches": 1,
                    },
                )
                cur["states"].add(scenario)
                cur["viewports"].add(vp_label)
                if not loc.get("unique", True):
                    cur["unique"] = False
                    cur["matches"] = max(cur["matches"], loc.get("matches", 0))

    if observe is not None:
        for vp in viewports:
            for name in scenarios:
                absorb(_vp_label(vp), name, observe(_vp_label(vp), name))
    else:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            for vp in viewports:
                browser, page = _new_page(p, vp, timeout_ms)
                try:
                    for name, _note in _scenario_states(page, url, scenarios, timeout_ms):
                        absorb(_vp_label(vp), name, locate_hashes(page, hashes, custom))
                finally:
                    browser.close()

    rule_keys: dict[str, list[str]] = {}
    for r in rules:
        for h in r["selector_hashes"]:
            rule_keys.setdefault(h, []).append(f"{r['path']}:{r['line']}")

    hash_entries: dict[str, dict] = {}
    for h in hashes:
        slot = found[h]
        locs = sorted(slot["locs"].values(), key=lambda d: (d["anchor"], d["path"]))
        entry: dict = {"rules": sorted(set(rule_keys.get(h, [])))}
        if not locs:
            entry.update(status="not_found", element_count=0, locators=[])
        else:
            bad = [d for d in locs if not d["unique"]]
            good = [d for d in locs if d["unique"]]
            entry["element_count"] = slot["count"]
            entry["locators"] = [
                {
                    "anchor": d["anchor"],
                    "path": d["path"],
                    "selector": d["selector"],
                    "states": sorted(d["states"]),
                    "viewports": sorted(d["viewports"]),
                    "emotion": d["emotion"],
                }
                for d in good[:MAX_LOCATORS_PER_HASH]
            ]
            if bad:
                entry["status"] = "ambiguous"
                entry["candidates"] = [
                    {"selector": d["selector"], "matches": d["matches"]} for d in bad[:MAX_LOCATORS_PER_HASH]
                ]
            else:
                entry["status"] = "mapped"
        hash_entries[h] = entry

    rule_entries = []
    for r in rules:
        sts = [hash_entries[h]["status"] for h in r["selector_hashes"]]
        if "ambiguous" in sts:
            status = "ambiguous"
        elif "mapped" in sts:
            status = "mapped"
        else:
            status = "not_found"
        rule_entries.append(
            {
                "path": r["path"],
                "file": r["file"],
                "line": r["line"],
                "selector": r["selector"],
                "hashes": list(dict.fromkeys(r["selector_hashes"])),
                "description": rule_description(r, _text_for(r, sources)),
                "tag": r.get("tag"),
                "unused": bool(r.get("unused")),
                "status": status,
            }
        )
    rule_entries.sort(key=lambda d: (d["path"], d["line"], d["selector"]))

    def count_by(items, key="status"):
        out: dict[str, int] = {}
        for it in items:
            out[it[key]] = out.get(it[key], 0) + 1
        return dict(sorted(out.items()))

    return {
        "format": MAP_FORMAT_VERSION,
        "streamlit_version": _streamlit_version(),
        "theme_base": _theme_base(),
        "url": url,
        "tag_prop": normalize_tag_prop(tag_prop),
        "scenarios": list(scenarios),
        "viewports": [_vp_label(v) for v in viewports],
        "sources": sorted(_rel(p) for p in sources),
        "summary": {"hashes": count_by(hash_entries.values()), "rules": count_by(rule_entries)},
        "hashes": hash_entries,
        "rules": rule_entries,
    }


def write_map(data: dict, path: Path) -> None:
    import json

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")


def is_allowed(hashes, allowed) -> bool:
    """True if a rule's selector hash list (as a set) is in ``known_not_seen``."""
    return bool(allowed) and frozenset(hashes) in allowed


def allowed_label(hashes, allowed) -> str:
    """Report text for an allowlisted rule: its label, or ``allowed`` if it has none."""
    return (allowed.get(frozenset(hashes)) if allowed else None) or "allowed"


def print_snapshot(data: dict, path: Path, allowed=(), written: bool = True) -> None:
    print(f"Snapshot written: {path}" if written else f"Snapshot (dry run, map not written): {path}")
    print(f"Streamlit {data.get('streamlit_version')}, theme {data.get('theme_base')}, url {data.get('url')}")
    print(f"Scenarios: {', '.join(data['scenarios'])}; viewports: {', '.join(data['viewports'])}")
    print("Hashes: " + ", ".join(f"{status_label(k)}={v}" for k, v in data["summary"]["hashes"].items()))
    print("Rules:  " + ", ".join(f"{status_label(k)}={v}" for k, v in data["summary"]["rules"].items()))
    for r in data["rules"]:
        if r["status"] != "mapped":
            flag = " (unused)" if r["unused"] else ""
            if not r["unused"] and r["status"] == "not_found" and is_allowed(r["hashes"], allowed):
                flag = f" ({allowed_label(r['hashes'], allowed)})"
            print(f"  {status_label(r['status'])}{flag}  {r['path']}:{r['line']}  {' '.join('.' + h for h in r['hashes'])}")


def refresh_static(data: dict, sources: list[Path], tag_prop: str) -> None:
    """Update line numbers, tags and descriptions in *data* after the sources were edited (no browser)."""
    rules = _load_rules(sources, tag_prop)
    by_key: dict[tuple, list[dict]] = {}
    for r in rules:
        by_key.setdefault((r["path"], r["selector"]), []).append(r)
    rule_keys: dict[str, list[str]] = {}
    for entry in data["rules"]:
        found = by_key.get((entry["path"], entry["selector"]))
        if not found:
            continue
        r = found.pop(0)
        entry["line"] = r["line"]
        entry["tag"] = r.get("tag")
        entry["unused"] = bool(r.get("unused"))
        entry["description"] = rule_description(r, _text_for(r, sources))
    data["rules"].sort(key=lambda d: (d["path"], d["line"], d["selector"]))
    for entry in data["rules"]:
        for h in entry["hashes"]:
            rule_keys.setdefault(h, []).append(f"{entry['path']}:{entry['line']}")
    for h, entry in data["hashes"].items():
        entry["rules"] = sorted(set(rule_keys.get(h, [])))


def snapshot_flagged(data: dict, allowed=()) -> bool:
    """True if an active (not ``unused``) rule is ambiguous or not found.

    Not-found rules whose hash list is in *allowed* (``known_not_seen``) do not count.
    """
    return any(
        r["status"] != "mapped"
        and not r["unused"]
        and not (r["status"] == "not_found" and is_allowed(r["hashes"], allowed))
        for r in data["rules"]
    )
