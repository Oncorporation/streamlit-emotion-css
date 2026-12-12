"""Live DOM checks with Playwright (imported lazily, so inventory works without it)."""

from __future__ import annotations

from pathlib import Path

from ._paths import project_root
from .steps import LOAD_SCENARIO, _scenario_states

MAX_LOCATORS_PER_HASH = 16


ELEMENT_INFO_JS = """
() => {
  const short = (el) => {
    let t = el.tagName.toLowerCase();
    const tid = el.getAttribute('data-testid');
    if (tid) t += '[data-testid=' + tid + ']';
    const keys = [...el.classList].filter(c => c.startsWith('st-key-'));
    if (keys.length) t += '.' + keys.join('.');
    const em = [...el.classList].filter(c => c.startsWith('st-emotion-cache-'));
    if (em.length) t += '.' + em.join('.');
    if (el.id) t += '#' + el.id;
    return t;
  };
  const out = {};
  for (const el of document.querySelectorAll('*')) {
    if (!el.classList) continue;
    for (const c of el.classList) {
      if (!c.startsWith('st-emotion-cache-')) continue;
      const chain = [];
      let a = el.parentElement;
      while (a && chain.length < 6) { chain.push(short(a)); a = a.parentElement; }
      const rec = out[c] || (out[c] = {count: 0, samples: []});
      rec.count += 1;
      if (rec.samples.length < 2) {
        rec.samples.push({
          element: short(el),
          classes: [...el.classList].join(' '),
          text: (el.innerText || '').trim().slice(0, 40),
          children: [...el.children].slice(0, 4).map(short),
          ancestors: chain,
          width: Math.round(el.getBoundingClientRect().width),
        });
      }
    }
  }
  return out;
}
"""


HASH_AT_LOCATION_JS = """
({hash, location}) => {
  const sel = '.st-emotion-cache-' + hash;
  const found = (root) => {
    if (!root) return false;
    if (root.matches && root.matches(sel)) return true;
    if (root.querySelector && root.querySelector(sel)) return true;
    return false;
  };
  if (!location) {
    return !!document.querySelector(sel);
  }
  let nodes;
  try { nodes = [...document.querySelectorAll(location)]; }
  catch (e) { return false; }
  for (const el of nodes) {
    if (found(el)) return true;
    let a = el.parentElement, d = 0;
    while (a && d < 8) {
      if (a.matches && a.matches(sel)) return true;
      a = a.parentElement; d++;
    }
    const empty = (!el.childElementCount) || (el.offsetWidth < 2 && el.offsetHeight < 2);
    if (empty) {
      let n = el, depth = 0;
      while (n && depth < 8) {
        let sib = n.nextElementSibling;
        while (sib) {
          if (found(sib)) return true;
          sib = sib.nextElementSibling;
        }
        n = n.parentElement; depth++;
      }
    }
  }
  return false;
}
"""


# Find every element that carries one of *hashes*, and for each one record the
# nearest unique stable anchor plus a short child path that re-finds it.
LOCATE_HASHES_JS = r"""
({hashes, customClasses, maxPerHash}) => {
  const custom = new Set(customClasses || []);
  const EMO = 'st-emotion-cache-';
  const esc = (s) => (window.CSS && CSS.escape) ? CSS.escape(s) : s;
  const count = (sel) => { try { return document.querySelectorAll(sel).length; } catch (e) { return -1; } };
  const emo = (el) => [...el.classList].filter(c => c.startsWith(EMO)).map(c => c.slice(EMO.length));
  const anchorFor = (el) => {
    const cands = [];
    // Skip generated ids (react-aria-*, ':r1:' style, long digit runs): they change per load.
    if (el.id && !/^react-aria|:|\d{4,}/.test(el.id)) cands.push('#' + esc(el.id));
    for (const k of [...el.classList].filter(c => c.startsWith('st-key-')).sort()) cands.push('.' + esc(k));
    for (const k of [...el.classList].filter(c => custom.has(c)).sort()) cands.push('.' + esc(k));
    const tid = el.getAttribute('data-testid');
    if (tid) cands.push('[data-testid="' + tid + '"]');
    for (const s of cands) if (count(s) === 1) return s;
    return null;
  };
  const step = (el) => {
    let s = el.tagName.toLowerCase();
    const keys = [...el.classList].filter(c => c.startsWith('st-key-')).sort();
    const tid = el.getAttribute('data-testid');
    if (keys.length) s += '.' + esc(keys[0]);
    else if (tid) s += '[data-testid="' + tid + '"]';
    const parent = el.parentElement;
    if (parent) {
      const sibs = [...parent.children].filter(x => { try { return x.matches(s); } catch (e) { return false; } });
      if (sibs.length > 1) {
        const sameTag = [...parent.children].filter(x => x.tagName === el.tagName);
        s += ':nth-of-type(' + (sameTag.indexOf(el) + 1) + ')';
      }
    }
    return s;
  };
  const locate = (el) => {
    const steps = [];
    let n = el, anchor = null;
    while (n) {
      if (n === document.documentElement) { anchor = 'html'; break; }
      anchor = anchorFor(n);
      if (anchor) break;
      steps.unshift(step(n));
      n = n.parentElement;
    }
    const path = steps.join(' > ');
    const selector = path ? anchor + ' > ' + path : anchor;
    let matches = [];
    try { matches = [...document.querySelectorAll(selector)]; } catch (e) {}
    return {
      anchor, path, selector,
      matches: matches.length,
      unique: matches.length === 1 && matches[0] === el,
      emotion: emo(el),
    };
  };
  const out = {};
  for (const h of hashes) {
    let els = [];
    try { els = [...document.querySelectorAll('.' + EMO + h)]; } catch (e) {}
    if (!els.length) continue;
    out[h] = {count: els.length, locators: els.slice(0, maxPerHash).map(locate)};
  }
  return out;
}
"""


# Re-find elements by selector and return their current emotion hashes.
RESOLVE_SELECTORS_JS = r"""
(selectors) => {
  const EMO = 'st-emotion-cache-';
  const out = {};
  for (const s of selectors) {
    let els = [];
    try { els = [...document.querySelectorAll(s)]; } catch (e) { out[s] = {count: -1, emotion: []}; continue; }
    out[s] = {
      count: els.length,
      emotion: els.length ? [...els[0].classList].filter(c => c.startsWith(EMO)).map(c => c.slice(EMO.length)) : [],
      all: els.slice(0, 4).map(el => [...el.classList].filter(c => c.startsWith(EMO)).map(c => c.slice(EMO.length))),
    };
  }
  return out;
}
"""


def _collect_elements(page) -> dict:
    """Return {class: {count, samples}} for every frame in *page*."""
    merged: dict = {}
    for frame in page.frames:
        try:
            found = frame.evaluate(ELEMENT_INFO_JS)
        except Exception:
            continue
        for cls, rec in found.items():
            cur = merged.setdefault(cls, {"count": 0, "samples": []})
            cur["count"] += rec["count"]
            cur["samples"].extend(rec["samples"][: max(0, 2 - len(cur["samples"]))])
    return merged


def _hash_at_location(page, hash_id: str, location: str | None) -> bool:
    """True if ``.st-emotion-cache-<hash>`` is in *location* (or anywhere if none)."""
    for frame in page.frames:
        try:
            if frame.evaluate(HASH_AT_LOCATION_JS, {"hash": hash_id, "location": location}):
                return True
        except Exception:
            continue
    return False


def _full_screenshot(page, path: Path, viewport: tuple[int, int]) -> None:
    """Screenshot the whole Streamlit page (it scrolls inside ``stMain``)."""
    try:
        height = page.evaluate(
            "() => { const m = document.querySelector('[data-testid=stMain]');"
            " return m ? m.scrollHeight : document.documentElement.scrollHeight; }"
        )
        page.set_viewport_size({"width": viewport[0], "height": max(viewport[1], min(int(height), 3000))})
        page.wait_for_timeout(500)
    except Exception:
        pass
    page.screenshot(path=str(path), full_page=True)
    try:
        page.set_viewport_size({"width": viewport[0], "height": viewport[1]})
    except Exception:
        pass


def parse_viewports(value: str) -> list[tuple[int, int]]:
    """Parse ``1280x900,390x844`` into a list of ``(w, h)``."""
    out: list[tuple[int, int]] = []
    for part in (value or "").split(","):
        part = part.strip().lower()
        if not part:
            continue
        w, h = (int(v) for v in part.split("x"))
        out.append((w, h))
    if not out:
        raise ValueError("no viewport")
    return out


def _vp_label(vp: tuple[int, int]) -> str:
    return f"{vp[0]}x{vp[1]}"


def _theme_base() -> str | None:
    for base in (project_root(), Path.cwd()):
        cfg = base / ".streamlit" / "config.toml"
        if cfg.is_file():
            try:
                import tomllib

                data = tomllib.loads(cfg.read_text(encoding="utf-8"))
                return (data.get("theme") or {}).get("base") or "light (default)"
            except Exception:
                return None
    return "light (default)"


def _streamlit_version() -> str | None:
    try:
        from importlib.metadata import version

        return version("streamlit")
    except Exception:
        return None


def _frames_evaluate(page, js: str, arg):
    """Evaluate *js* in every frame; return the list of results."""
    results = []
    for frame in page.frames:
        try:
            results.append(frame.evaluate(js, arg))
        except Exception:
            continue
    return results


def locate_hashes(page, hashes: list[str], custom: list[str], max_per_hash: int = MAX_LOCATORS_PER_HASH) -> dict:
    """Return ``{hash: {count, locators: [...]}}`` merged over frames."""
    merged: dict = {}
    for res in _frames_evaluate(
        page, LOCATE_HASHES_JS, {"hashes": hashes, "customClasses": custom, "maxPerHash": max_per_hash}
    ):
        for h, rec in (res or {}).items():
            cur = merged.setdefault(h, {"count": 0, "locators": []})
            cur["count"] += rec["count"]
            cur["locators"].extend(rec["locators"])
    return merged


def resolve_selectors(page, selectors: list[str]) -> dict:
    """Return ``{selector: {count, emotion}}``; first frame with a match wins."""
    out: dict = {s: {"count": 0, "emotion": [], "all": []} for s in selectors}
    for res in _frames_evaluate(page, RESOLVE_SELECTORS_JS, list(selectors)):
        for s, rec in (res or {}).items():
            if out[s]["count"] <= 0 and rec["count"] != 0:
                out[s] = rec
    return out


def _new_page(p, viewport, timeout_ms):
    browser = p.chromium.launch(headless=True)
    page = browser.new_page(viewport={"width": viewport[0], "height": viewport[1]})
    page.set_default_timeout(timeout_ms)
    return browser, page


def check_url(
    url: str,
    records: list[dict],
    source_hashes: set[str],
    timeout_ms: int,
    viewport: tuple[int, int] = (1400, 900),
    scenarios: list[str] | None = None,
    screenshots: Path | None = None,
    dump: Path | None = None,
) -> dict:
    import json

    from playwright.sync_api import sync_playwright

    scenarios = scenarios or [LOAD_SCENARIO]
    base = url
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": viewport[0], "height": viewport[1]})
        page.set_default_timeout(timeout_ms)

        per_scenario: dict[str, set[str]] = {}
        notes: dict[str, str] = {}
        elements: dict[str, dict] = {}
        frame_urls: list[str] = []
        located: dict[int, dict[str, list[str]]] = {
            i: {h: [] for h in rec["hashes"]} for i, rec in enumerate(records)
        }
        for name, note in _scenario_states(page, base, scenarios, timeout_ms):
            found = _collect_elements(page)
            per_scenario[name] = {
                c[len("st-emotion-cache-") :] for c in found
            }
            notes[name] = note
            for cls, rec in found.items():
                cur = elements.setdefault(cls, {"scenarios": {}, "samples": []})
                cur["scenarios"][name] = rec["count"]
                if len(cur["samples"]) < 3:
                    cur["samples"].extend(
                        dict(s, scenario=name) for s in rec["samples"][:1]
                    )
            for i, rec in enumerate(records):
                if rec.get("unused") or not rec.get("tagged", True):
                    continue
                for h in rec["hashes"]:
                    if _hash_at_location(page, h, rec.get("location")):
                        located[i][h].append(name)
            frame_urls = [f.url for f in page.frames]
            if screenshots is not None:
                screenshots.mkdir(parents=True, exist_ok=True)
                _full_screenshot(page, screenshots / f"{name}.png", viewport)
        final_url = page.url
        browser.close()

    dom_hashes: set[str] = set().union(*per_scenario.values()) if per_scenario else set()

    def seen_in(h: str) -> list[str]:
        return [n for n, hs in per_scenario.items() if h in hs]

    present_hashes: list[str] = []
    missing_hashes: list[str] = []
    seen: set[str] = set()
    rule_results: list[dict] = []
    for i, rec in enumerate(records):
        status_hashes = []
        any_present = False
        for h in rec["hashes"]:
            if rec.get("unused") or not rec.get("tagged", True):
                is_present = bool(seen_in(h))
            else:
                is_present = bool(located[i][h])
            if rec.get("tagged", True) and not rec.get("unused") and h not in seen:
                seen.add(h)
                (present_hashes if is_present else missing_hashes).append(h)
            status_hashes.append((h, is_present))
            any_present = any_present or is_present
        rule_results.append({
            **rec,
            "any_present": any_present,
            "status": status_hashes,
            "present_where": {h: located[i][h] for h in rec["hashes"]},
        })

    result = {
        "url": final_url,
        "requested_url": url,
        "viewport": f"{viewport[0]}x{viewport[1]}",
        "scenarios": {n: {"classes": len(hs), "note": notes.get(n, "")} for n, hs in per_scenario.items()},
        "frame_urls": frame_urls,
        "dom_class_count": len(dom_hashes),
        "present_hashes": present_hashes,
        "present_where": {
            h: sorted({
                sc
                for i, rec in enumerate(records)
                if rec.get("tagged", True) and not rec.get("unused")
                for sc in located[i].get(h, [])
            })
            for h in present_hashes
        },
        "missing_hashes": missing_hashes,
        "rule_results": rule_results,
        "source_present": sorted(h for h in source_hashes if h in dom_hashes),
        "source_missing": sorted(h for h in source_hashes if h not in dom_hashes),
    }
    if dump is not None:
        dump.write_text(json.dumps({"result": result, "elements": elements}, indent=1))
    return result


def print_check(result: dict, allowed=()) -> None:
    print()
    print(f"URL: {result['requested_url']}")
    if result["url"] != result["requested_url"]:
        print(f"Final URL: {result['url']}")
    print(f"Viewport: {result['viewport']}")
    print("Scenarios:")
    for name, info in result["scenarios"].items():
        print(f"  {name}: {info['classes']} emotion classes {info['note']}".rstrip())
    print(f"Frames ({len(result['frame_urls'])}):")
    for fu in result["frame_urls"]:
        print(f"  {fu}")
    print(f"st-emotion-cache classes in DOM: {result['dom_class_count']}")
    print()
    unused_rules = [r for r in result["rule_results"] if r.get("unused")]
    active = [
        r for r in result["rule_results"]
        if r.get("tagged", True) and not r.get("unused")
    ]
    print("Unused rules (target no longer in the app; not counted as missing):")
    if unused_rules:
        for rec in unused_rules:
            hashes = " ".join(f".{h}" for h in rec["hashes"])
            print(f"  unused  {rec['path']}:{rec['line']}  {hashes}  {rec['tag']}")
    else:
        print("  (none)")
    print()
    print("Tagged hashes present at their rule location:")
    if result["present_hashes"]:
        for h in result["present_hashes"]:
            where = ", ".join(result["present_where"].get(h, []))
            extra = f"  [{where}]" if where else ""
            print(f"  + .st-emotion-cache-{h}{extra}")
    else:
        print("  (none)")
    print("Tagged hashes missing at their rule location:")
    if result["missing_hashes"]:
        for h in result["missing_hashes"]:
            print(f"  - .st-emotion-cache-{h}")
    else:
        print("  (none)")
    print()
    present_rules = sum(1 for r in active if r["any_present"])
    missing_rules = sum(1 for r in active if not r["any_present"])
    print(f"Active rules with at least one listed hash at location: {present_rules}")
    print(f"Active rules with every listed hash missing at location: {missing_rules}")
    for rec in active:
        if rec["any_present"]:
            continue
        hashes = " ".join(f".{h}" for h in rec["hashes"])
        loc = f"  look {rec['location']}" if rec.get("location") else ""
        key = frozenset(rec.get("selector_hashes") or rec["hashes"])
        mark = f" ({(allowed.get(key) if allowed else None) or 'allowed'})" if allowed and key in allowed else ""
        print(f"  missing rule{mark}  {rec['path']}:{rec['line']}  {hashes}{loc}  {rec['tag']}")
    print()
    unused_hashes = {h for r in unused_rules for h in r["hashes"]}
    print("Source .st-emotion-cache classes present in DOM:")
    for h in result["source_present"]:
        print(f"  + .st-emotion-cache-{h}")
    print("Source .st-emotion-cache classes absent from DOM:")
    for h in result["source_missing"]:
        only_unused = h in unused_hashes and not any(
            (not r.get("unused") and h in r["hashes"]) for r in result["rule_results"]
        )
        print(f"  - .st-emotion-cache-{h}" + ("  (unused rule only)" if only_unused else ""))
    print()
    print(
        "Note: a hash can be missing because Streamlit changed the class name, "
        "or because the element is not on the current page (for example a "
        "dialog). Unused rules are kept in the CSS for history and are listed "
        "above, not as missing. When a tag has @ location, the checker looks "
        "for the hash in or next to that element."
    )
