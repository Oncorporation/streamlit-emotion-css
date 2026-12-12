"""Tag lifecycle: write tags (snapshot --tag) and remove confirmed ones (recheck --untag-confirmed).

Tags (a CSS custom property inside a rule) are for humans reading the code; the
JSON map is for the tool. Tags are written before a Streamlit version change
and removed once each rule is confirmed fixed, so the remaining tags point at
rules that still need attention. Plain "previous version rule" comments above
allowlisted rules are permanent: nothing here ever removes a comment.
"""

from __future__ import annotations

import ast
import difflib
import re
from pathlib import Path

from .inventory import (
    HASH_IN_TAG_RE,
    MARKER_LABEL,
    description_above,
    extract_emotion_rules,
    has_marker_above,
    normalize_tag_prop,
    tag_declaration_re,
)
from .snapshot import is_allowed


class TagWriteError(RuntimeError):
    """A tag edit would corrupt a file (or the file can't be edited safely)."""


def clean_description(desc: str) -> str:
    """Make a comment usable inside a double-quoted tag; "" if it can't be (never invent text)."""
    desc = (desc or "").strip().replace('"', "'")
    if not desc:
        return ""
    if any(c in desc for c in "\\{}@;") or "st-emotion-cache" in desc or HASH_IN_TAG_RE.search(desc):
        return ""
    return desc


def location_for(hashes: list[str], hash_entries: dict) -> str | None:
    """The map's anchor for the first mapped hash, in the unquoted form tags use."""
    for h in hashes:
        for loc in (hash_entries.get(h) or {}).get("locators") or []:
            anchor = loc.get("anchor")
            if not anchor or anchor == "html":
                continue
            anchor = re.sub(r'^\[data-testid="([^"]*)"\]$', r"[data-testid=\1]", anchor)
            if any(c in anchor for c in ' "' + "'" + '\\;@'):
                continue
            return anchor
    return None


def build_tag_value(file: str, description: str, hashes: list[str], location: str | None, label: str | None) -> str:
    """"<file>[ <description>] <hashes>[ @ <location>]", plus the allowlist label when not located."""
    hs = " ".join("." + h for h in dict.fromkeys(hashes))
    value = f"{file} {description} {hs}" if description else f"{file}{hs}"
    if location:
        value += f" @ {location}"
    elif label:
        value += " " + label.replace('"', "'")
    return value


def marker_text(label: str, hashes: list[str]) -> str:
    return f"/* {label}: " + " ".join("." + h for h in dict.fromkeys(hashes)) + " */"


def _apply_edits(text: str, edits: list[tuple[int, int, str]]) -> str:
    for a, b, rep in sorted(edits, key=lambda e: (e[0], e[1]), reverse=True):
        text = text[:a] + rep + text[b:]
    return text


def _tag_insertion(text: str, rule: dict, decl: str) -> tuple[int, int, str]:
    """Where and how to put *decl* so that removing that line gives back the original bytes."""
    b0, b1 = rule["body_span"]
    body = text[b0:b1]
    nl = body.find("\n")
    if nl >= 0 and not body[:nl].strip():
        lines = body.split("\n")
        indent = None
        for ln in lines[1:]:
            if ln.strip():
                indent = ln[: len(ln) - len(ln.lstrip())]
                break
        if indent is None:
            last = lines[-1]
            indent = last[: len(last) - len(last.lstrip())] + "  "
        return b0 + nl, b0 + nl, "\n" + indent + decl
    return b0, b0, " " + decl


def tag_text(
    text: str,
    rules: list[dict],
    *,
    tag_prop: str,
    hash_entries: dict,
    rule_status: dict,
    allowed,
    markers,
    stats: dict,
) -> str:
    """Return *text* with a tag added to every untagged rule and a marker comment above allowlisted not-seen rules."""
    prop = normalize_tag_prop(tag_prop)
    edits: list[tuple[int, int, str]] = []
    for r in rules:
        sel0 = r["sel_span"][0]
        not_seen_allowed = bool(allowed) and is_allowed(r["selector_hashes"], allowed) and (
            rule_status.get((r["path"], r["line"], r["selector"])) == "not_found"
        )
        label = None
        if not_seen_allowed:
            label = (allowed.get(frozenset(r["selector_hashes"])) if hasattr(allowed, "get") else None) or MARKER_LABEL
            if not has_marker_above(text, sel0, markers):
                line_start = text.rfind("\n", 0, sel0) + 1
                lead = text[line_start:sel0]
                comment = marker_text(label, r["selector_hashes"])
                rep = comment + "\n" + lead if not lead.strip() else comment + " "
                edits.append((sel0, sel0, rep))
                stats["markers"] = stats.get("markers", 0) + 1
        if r["tagged"]:
            continue
        desc = clean_description(description_above(text, sel0))
        value = build_tag_value(
            r["file"], desc, r["selector_hashes"], location_for(r["selector_hashes"], hash_entries), label
        )
        edits.append(_tag_insertion(text, r, f'{prop}: "{value}";'))
        stats["tags"] = stats.get("tags", 0) + 1
    return _apply_edits(text, edits)


def untag_text(text: str, rules: list[dict], remove: set, tag_prop: str, stats: dict) -> str:
    """Remove the tag declaration of each rule whose (path, line) is in *remove*; comments are never touched."""
    tag_re = tag_declaration_re(tag_prop)
    edits: list[tuple[int, int, str]] = []
    for r in rules:
        if not r["tagged"] or (r["path"], r["line"]) not in remove:
            continue
        b0, b1 = r["body_span"]
        m = tag_re.search(text[b0:b1])
        if not m:
            continue
        s, e = b0 + m.start(), b0 + m.end()
        ls = text.rfind("\n", 0, s) + 1
        le = text.find("\n", e)
        if le < 0:
            le = len(text)
        if not text[ls:s].strip() and not text[e:le].strip():
            edits.append((ls, min(le + 1, len(text)), ""))  # the whole tag line
        else:
            ws = s
            while ws > ls and text[ws - 1] in " \t":
                ws -= 1
            if ws < s:
                edits.append((ws, e, ""))
            else:
                we = e
                while we < le and text[we] in " \t":
                    we += 1
                edits.append((s, we, ""))
        stats["removed"] = stats.get("removed", 0) + 1
    return _apply_edits(text, edits)


def apply_to_sources(sources: list[Path], transform, dry_run: bool) -> list[str]:
    """Run *transform(path, text) -> new_text* over *sources*; return unified diff lines.

    Refuses CRLF files, and refuses a Python file whose edit would no longer parse.
    """
    diff: list[str] = []
    pending: list[tuple[Path, str]] = []
    for path in sources:
        raw = path.read_bytes()
        if b"\r" in raw:
            raise TagWriteError(f"{path}: CRLF line endings are not supported for tag edits")
        text = raw.decode("utf-8")
        new = transform(path, text)
        if new == text:
            continue
        if path.suffix == ".py":
            try:
                ast.parse(text.lstrip(chr(0xFEFF)))
            except SyntaxError:
                pass
            else:
                try:
                    ast.parse(new.lstrip(chr(0xFEFF)))
                except SyntaxError as exc:
                    raise TagWriteError(f"{path}: the edit would break this Python file ({exc.msg}); nothing written") from None
        rel = path.name
        diff.extend(
            difflib.unified_diff(text.splitlines(keepends=True), new.splitlines(keepends=True), f"a/{rel}", f"b/{rel}")
        )
        pending.append((path, new))
    if not dry_run:  # write only after every file passed its checks
        for path, new in pending:
            path.write_bytes(new.encode("utf-8"))
    return diff


def add_tags(sources: list[Path], data: dict, tag_prop: str, allowed, markers, dry_run: bool) -> tuple[list[str], dict]:
    """snapshot --tag: tag every untagged rule; mark allowlisted not-seen rules. Returns (diff, stats)."""
    rule_status = {(r["path"], r["line"], r["selector"]): r["status"] for r in data["rules"]}
    stats: dict = {}

    def transform(path: Path, text: str) -> str:
        rules = extract_emotion_rules(path, tag_prop, markers=markers)
        return tag_text(
            text, rules, tag_prop=tag_prop, hash_entries=data["hashes"], rule_status=rule_status,
            allowed=allowed, markers=markers, stats=stats,
        )

    diff = apply_to_sources(sources, transform, dry_run)
    return diff, stats


def remove_tags(sources: list[Path], remove: set, tag_prop: str, markers, dry_run: bool) -> tuple[list[str], dict]:
    """recheck --untag-confirmed: drop the tag line of each rule in *remove* (a set of (path, line))."""
    stats: dict = {}

    def transform(path: Path, text: str) -> str:
        rules = extract_emotion_rules(path, tag_prop, markers=markers)
        return untag_text(text, rules, remove, tag_prop, stats)

    diff = apply_to_sources(sources, transform, dry_run)
    return diff, stats
