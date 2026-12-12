"""Static inventory of ``.st-emotion-cache-*`` CSS rules in source files.

Ported from Wrdler's ``tools/check_emotion_css.py``. No browser is needed here.
"""

from __future__ import annotations

import glob as globlib
import re
from pathlib import Path

from ._paths import project_root

DEFAULT_TAG_PROP = "--app-css"

# A plain CSS comment directly above an allowlisted (known not-seen) rule marks
# it as accounted for, e.g. "/* previous version rule: .ig7yu6 */". These
# comments are permanent: no command removes them.
MARKER_LABEL = "previous version rule"
MARKER_PHRASES = (MARKER_LABEL, "known not seen")


# Hashes in a tag body or a selector: ".zvevec", ".1tj828o", ".1n6tfoc::before"
HASH_IN_TAG_RE = re.compile(r"\.([A-Za-z0-9]+)(?=(?:$|\s|::|:|>|\[))")


# Optional " @ location" and trailing " unused" fields. Location is not
# scanned for hashes, so a value like ".st-key-guess_input" is safe.
TAG_FIELDS_RE = re.compile(
    r"^(?P<body>.*?)(?:\s+@\s+(?P<location>\S+))?(?P<unused>\s+unused)?\s*$",
    re.DOTALL,
)


HASH_IN_SOURCE_RE = re.compile(r"\.st-emotion-cache-([A-Za-z0-9]+)")


CSS_COMMENT_RE = re.compile(r"/\*.*?\*/", re.DOTALL)


STYLE_BLOCK_RE = re.compile(r"<style\b[^>]*>(.*?)</style>", re.DOTALL | re.IGNORECASE)


_CLASS_IN_SELECTOR_RE = re.compile(r"\.(-?[A-Za-z_][A-Za-z0-9_-]*)")


def normalize_tag_prop(name: str) -> str:
    """Return a CSS custom-property name starting with ``--``."""
    name = name.strip()
    if not name.startswith("--"):
        name = "--" + name.lstrip("-")
    return name


def tag_declaration_re(prop: str) -> re.Pattern[str]:
    escaped = re.escape(normalize_tag_prop(prop))
    return re.compile(rf"""{escaped}\s*:\s*(['"])(.*?)\1\s*;""", re.DOTALL)


def _file_label(path: Path) -> str:
    """Short file token used in tags: the file stem (``ui_helpers.py`` -> ``ui_helpers``)."""
    return path.stem.replace("-", "_")


def _rel(path: Path, root: Path | None = None) -> str:
    path = path.resolve()
    for base in filter(None, (root, project_root(), Path.cwd())):
        try:
            return str(path.relative_to(base.resolve()))
        except ValueError:
            continue
    return str(path)


def resolve_sources(patterns: list[str], root: Path) -> list[Path]:
    """Expand path or glob patterns to existing files, preserving order."""
    found: list[Path] = []
    seen: set[Path] = set()
    for pat in patterns:
        matches: list[Path] = []
        raw = Path(pat)
        candidates = []
        if raw.is_absolute():
            candidates.append(raw)
        else:
            candidates.extend([root / pat, Path.cwd() / pat, raw])
        for cand in candidates:
            if cand.is_file():
                matches.append(cand)
                break
        if not matches:
            for base in (root, Path.cwd()):
                try:
                    matches.extend(Path(p) for p in globlib.glob(str(base / pat), recursive=True))
                except (ValueError, OSError):
                    pass
                if not Path(pat).is_absolute():
                    try:
                        matches.extend(base.glob(pat))
                    except NotImplementedError:
                        pass
        files = []
        for m in matches:
            if m.is_file():
                resolved = m.resolve()
                if resolved not in seen:
                    seen.add(resolved)
                    files.append(resolved)
        files.sort(key=lambda p: _rel(p, root))
        if not files:
            raise FileNotFoundError(pat)
        found.extend(files)
    return found


def _skip_comment(s: str, i: int) -> int:
    if s.startswith("/*", i):
        j = s.find("*/", i + 2)
        return len(s) if j < 0 else j + 2
    return i


def _skip_string(s: str, i: int) -> int:
    q = s[i]
    i += 1
    while i < len(s):
        if s[i] == "\\":
            i += 2
            continue
        if s[i] == q:
            return i + 1
        i += 1
    return i


def _matching_brace(s: str, open_at: int) -> int:
    """Return the index of the ``}`` that matches ``s[open_at]``, or -1."""
    depth = 0
    i = open_at
    while i < len(s):
        if s.startswith("/*", i):
            i = _skip_comment(s, i)
            continue
        ch = s[i]
        if ch in ("'", '"'):
            i = _skip_string(s, i)
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return -1


def iter_css_rules(css: str):
    """Yield ``(selector, body, selector_offset)`` for rules in *css*.

    Comments are skipped, so a rule that exists only inside ``/* ... */`` is
    not yielded. Nested ``@media`` / ``@supports`` blocks are walked.
    Other at-rules (``@keyframes``, ``@font-face``, ``@import``, …) are skipped.
    """
    i = 0
    n = len(css)
    while i < n:
        if css.startswith("/*", i):
            i = _skip_comment(css, i)
            continue
        ch = css[i]
        if ch.isspace():
            i += 1
            continue
        if ch == "}":
            # stray closer (e.g. end of an already-consumed at-rule)
            i += 1
            continue
        if ch == "@":
            # Read the at-rule name
            m = re.match(r"@[A-Za-z-]+", css[i:])
            name = m.group(0).lower() if m else "@"
            brace = css.find("{", i)
            semi = css.find(";", i)
            if name in ("@media", "@supports", "@layer", "@container"):
                if brace < 0:
                    break
                close = _matching_brace(css, brace)
                if close < 0:
                    break
                inner = css[brace + 1 : close]
                for sel, body, off in iter_css_rules(inner):
                    yield sel, body, brace + 1 + off
                i = close + 1
                continue
            # Skip other at-rules: either `{ ... }` or up to `;`
            if brace >= 0 and (semi < 0 or brace < semi):
                close = _matching_brace(css, brace)
                i = n if close < 0 else close + 1
            elif semi >= 0:
                i = semi + 1
            else:
                break
            continue
        brace = css.find("{", i)
        if brace < 0:
            break
        # Don't walk into a brace that sits inside a comment between i and brace
        comment = css.find("/*", i, brace)
        if comment >= 0:
            i = _skip_comment(css, comment)
            continue
        close = _matching_brace(css, brace)
        if close < 0:
            break
        selector = css[i:brace]
        body = css[brace + 1 : close]
        yield selector, body, i
        i = close + 1


def _css_regions(path: Path, text: str) -> list[tuple[int, str]]:
    """Return ``(start_offset, css_text)`` regions in *text*."""
    if path.suffix.lower() == ".css":
        return [(0, text)]
    regions = [(m.start(1), m.group(1)) for m in STYLE_BLOCK_RE.finditer(text)]
    # CSS in a Python/HTML string that is not wrapped in <style>, e.g. a
    # variable assignment: still pick up any leftover emotion-cache rules.
    covered = [False] * len(text)
    for start, css in regions:
        for k in range(start, start + len(css)):
            if k < len(covered):
                covered[k] = True
    leftover = []
    for m in HASH_IN_SOURCE_RE.finditer(text):
        if m.start() < len(covered) and covered[m.start()]:
            continue
        leftover.append(m.start())
    if leftover:
        # Parse the whole file as CSS-like text; iter_css_rules will ignore
        # non-CSS. Offsets are file offsets.
        regions.append((0, text))
    return regions


def extract_emotion_rules(
    path: Path, tag_prop: str, root: Path | None = None, markers=MARKER_PHRASES
) -> list[dict]:
    """Return one record per active (non-commented) emotion-cache CSS rule."""
    text = path.read_text(encoding="utf-8")
    prop = normalize_tag_prop(tag_prop)
    tag_re = tag_declaration_re(prop)
    rel = _rel(path, root)
    label = _file_label(path)
    rules: list[dict] = []
    seen_spans: set[tuple[int, int]] = set()
    for start, css in _css_regions(path, text):
        for selector, body, off in iter_css_rules(css):
            sel_abs = start + off
            body_abs = sel_abs + len(selector) + 1  # skip '{'
            span = (sel_abs, body_abs + len(body))
            if span in seen_spans:
                continue
            # Emotion-cache class in the selector, not in a selector comment
            sel_active = CSS_COMMENT_RE.sub(" ", selector)
            hashes = HASH_IN_SOURCE_RE.findall(sel_active)
            if not hashes:
                continue
            seen_spans.add(span)
            tag_match = tag_re.search(body)
            tag = None
            location = None
            unused = False
            tag_hashes: list[str] = []
            if tag_match:
                tag = tag_match.group(2)
                fields = TAG_FIELDS_RE.match(tag)
                body_tag = fields.group("body") if fields else tag
                location = (fields.group("location") if fields else None) or None
                unused = bool(fields and fields.group("unused"))
                tag_hashes = HASH_IN_TAG_RE.findall(body_tag)
            # Line of the first emotion-cache token in the selector
            first = HASH_IN_SOURCE_RE.search(selector)
            token_off = sel_abs + (first.start() if first else 0)
            line = text[:token_off].count("\n") + 1
            selector_one = re.sub(r"\s+", " ", sel_active).strip()
            rules.append(
                {
                    "file": label,
                    "path": rel,
                    "line": line,
                    "selector": selector_one,
                    "hashes": tag_hashes or hashes,
                    "selector_hashes": hashes,
                    "tagged": tag_match is not None,
                    "marked": has_marker_above(text, sel_abs, markers),
                    "tag": tag,
                    "body": (fields.group("body") if tag_match and fields else tag),
                    "location": location,
                    "unused": unused,
                    "offset": sel_abs,
                    "sel_span": (sel_abs, sel_abs + len(selector)),
                    "body_span": (body_abs, body_abs + len(body)),
                }
            )
    return rules


def extract_tags(path: Path, tag_prop: str = DEFAULT_TAG_PROP, root: Path | None = None) -> list[dict]:
    """Return tagged emotion-cache rules in *path* (backward-compatible helper)."""
    return [r for r in extract_emotion_rules(path, tag_prop, root) if r["tagged"]]


def extract_source_hashes(path: Path) -> dict[str, list[int]]:
    """Map each active ``st-emotion-cache`` hash in *path* to line numbers."""
    found: dict[str, list[int]] = {}
    # Use a dummy tag prop so we still walk rules; hashes come from selectors.
    for rec in extract_emotion_rules(path, DEFAULT_TAG_PROP):
        for h in rec["selector_hashes"]:
            found.setdefault(h, []).append(rec["line"])
    return found


def print_inventory(
    tagged: list[dict],
    untagged: list[dict],
    confirmed: set | None = None,
) -> list[dict]:
    """Print the inventory; return the **missed** rules.

    Every active rule is exactly one of: tagged; marked with a previous-version
    comment (no tag); confirmed in the snapshot map (its tag was removed after
    the rule was confirmed fixed); or MISSED (none of those).
    """
    confirmed_keys = set(confirmed or ())  # (path, selector) of rules the map lists as mapped
    marked = [r for r in untagged if r.get("marked")]
    confirmed_rules = [r for r in untagged if not r.get("marked") and (r["path"], r["selector"]) in confirmed_keys]
    missed = [r for r in untagged if r not in marked and r not in confirmed_rules]
    print(f"Tagged rules: {len(tagged)}")
    by_file: dict[str, int] = {}
    unused_n = 0
    for rec in tagged:
        by_file[rec["file"]] = by_file.get(rec["file"], 0) + 1
        if rec["unused"]:
            unused_n += 1
        hashes = " ".join(f".{h}" for h in rec["hashes"]) or "(none)"
        extra = []
        if rec.get("location"):
            extra.append(f"@ {rec['location']}")
        if rec.get("unused"):
            extra.append("unused")
        if rec.get("marked"):
            extra.append("previous-version comment")
        suffix = f"  {' '.join(extra)}" if extra else ""
        print(f"  {rec['path']}:{rec['line']}\t{hashes}{suffix}\t{rec['tag']}")
    if by_file:
        print("By file: " + ", ".join(f"{k}={v}" for k, v in by_file.items()))
    print(f"Unused: {unused_n}; with location: {sum(1 for r in tagged if r.get('location'))}")
    print()
    print(f"Previous-version comment, no tag: {len(marked)}")
    for rec in marked:
        hashes = " ".join(f".{h}" for h in rec["selector_hashes"]) or "(none)"
        print(f"  marked  {rec['path']}:{rec['line']}  {hashes}")
    print(f"Confirmed in the map, tag removed: {len(confirmed_rules)}")
    print()
    print(f"MISSED rules (no tag and no previous-version comment): {len(missed)}")
    if missed:
        for rec in missed:
            hashes = " ".join(f".{h}" for h in rec["selector_hashes"]) or "(none)"
            print(f"  MISSED  {rec['path']}:{rec['line']}  {hashes}  selector: {rec['selector']}")
    else:
        print("  (none)")
    print(
        "Commented-out .st-emotion-cache rules are skipped. Tag a missed rule (snapshot --tag), "
        "or mark it with a previous-version comment if it is a known not-seen rule."
    )
    return missed


def custom_classes(sources: list[Path]) -> list[str]:
    """Non-Streamlit classes used in the CSS of *sources* (project classes such as ``my-card``)."""
    found: set[str] = set()
    for path in sources:
        text = path.read_text(encoding="utf-8")
        for _start, css in _css_regions(path, text):
            for selector, _body, _off in iter_css_rules(css):
                for name in _CLASS_IN_SELECTOR_RE.findall(CSS_COMMENT_RE.sub(" ", selector)):
                    if name.startswith(("st-", "st_")) or re.match(r"^st[A-Z]", name):
                        continue
                    found.add(name)
    return sorted(found)


def _comments_above(text: str, offset: int):
    """Yield (start, end, content) of the comments directly above *offset*, nearest first.

    Only whitespace may separate them from each other and from the rule.
    """
    pos = offset
    while True:
        before = text[:pos].rstrip()
        if not before.endswith("*/"):
            return
        start = before.rfind("/*")
        if start < 0:
            return
        yield start, len(before), before[start + 2 : -2]
        pos = start


def is_marker_comment(content: str, markers=MARKER_PHRASES) -> bool:
    low = content.lower()
    return any(m.lower() in low for m in markers)


def has_marker_above(text: str, offset: int, markers=MARKER_PHRASES) -> bool:
    """True if a previous-version marker comment sits directly above the rule at *offset*."""
    return any(is_marker_comment(c, markers) for _s, _e, c in _comments_above(text, offset))


def description_above(text: str, offset: int, markers=MARKER_PHRASES) -> str:
    """The nearest human comment directly above *offset*, skipping marker comments."""
    for _s, _e, content in _comments_above(text, offset):
        if not is_marker_comment(content, markers):
            return re.sub(r"\s+", " ", content).strip()
    return ""


def rule_description(rec: dict, text: str | None = None) -> str:
    """Description from the tag (minus file label and hashes) or the comment above."""
    body = rec.get("body") or ""
    label = rec.get("file") or ""
    hashes = set(rec.get("selector_hashes") or []) | set(rec.get("hashes") or [])
    desc = ""
    if body:
        if label and body.startswith(label):
            rest = body[len(label):]
        else:
            # Tag format starts with a file token; it may differ from the
            # file stem (e.g. "ui_helper" for ui_helpers.py), so drop it.
            m = re.match(r"[A-Za-z0-9_-]+(?=[\s.]|$)", body)
            rest = body[m.end():] if m else body
        words = []
        for w in rest.split():
            bare = w.lstrip(".").split("::")[0].split(":")[0]
            if w.startswith(".") or bare in hashes:
                break
            words.append(w)
        desc = " ".join(words).strip()
    if not desc and text is not None and rec.get("offset") is not None:
        desc = description_above(text, rec["offset"])
    return desc


def _load_rules(sources: list[Path], tag_prop: str) -> list[dict]:
    rules: list[dict] = []
    for path in sources:
        rules.extend(extract_emotion_rules(path, tag_prop, project_root()))
    return rules


def _text_for(rec: dict, sources: list[Path]) -> str | None:
    for p in sources:
        if _rel(p) == rec["path"]:
            return p.read_text(encoding="utf-8")
    return None
