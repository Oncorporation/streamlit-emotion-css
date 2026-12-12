"""``st-emotion-css`` command line.

Commands: init, inventory, check, snapshot, fix, recheck. The old flag style
of Wrdler's ``tools/check_emotion_css.py`` (``--inventory-only``,
``--snapshot[=FILE]``, ``--fix[=FILE]``, no flag = live check) still works.

Exit codes: 0 clean, 1 something flagged, 2 setup errors (missing files or
config, bad map, app start or Playwright failures).
"""

from __future__ import annotations

import argparse
import json
import sys
from contextlib import nullcontext
from pathlib import Path

from . import __version__, steps
from ._paths import set_project_root
from .appserver import AppStartError, running_app
from .browser import _vp_label, check_url, parse_viewports, print_check
from .config import CONFIG_NAME, DEFAULT_URL, TEMPLATE, Config, ConfigError, load_config
from .fix import apply_fix, live_observer, plan_fix, print_fix
from .inventory import (
    DEFAULT_TAG_PROP,
    MARKER_PHRASES,
    extract_emotion_rules,
    extract_source_hashes,
    normalize_tag_prop,
    print_inventory,
    resolve_sources,
)
from .snapshot import (
    DEFAULT_MAP,
    DEFAULT_SNAPSHOT_VIEWPORTS,
    build_snapshot,
    allowed_label,
    is_allowed,
    print_snapshot,
    refresh_static,
    snapshot_flagged,
    write_map,
)
from .steps import LOAD_SCENARIO, parse_scenarios
from .tags import TagWriteError, add_tags, remove_tags

COMMANDS = ("init", "inventory", "check", "snapshot", "fix", "recheck")
CHECK_VIEWPORT = "1400x900"

PLAYWRIGHT_HELP = (
    "error: Playwright is not installed in this environment. Run:\n"
    '  pip install "streamlit-emotion-css[browser]"   (or: uv add --dev playwright)\n'
    "  python -m playwright install chromium"
)


def translate_legacy(argv: list[str]) -> list[str]:
    """Map the old single-command flags onto subcommands."""
    if not argv or argv[0] in COMMANDS or argv[0] in ("-h", "--help", "--version"):
        return argv
    cmd = "check"
    out: list[str] = []
    for a in argv:
        if a == "--inventory-only":
            cmd = "inventory"
            continue
        for flag in ("--snapshot", "--fix"):
            if a == flag or a.startswith(flag + "="):
                cmd = flag[2:]
                if "=" in a:
                    out += ["--map", a.split("=", 1)[1]]
                break
        else:
            if a == "--scenarios" or a.startswith("--scenarios="):
                a = a.replace("--scenarios", "--state", 1)
            out.append(a)
    return [cmd] + out


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("paths", nargs="*", help="Source files or globs (default: sources from the config).")
    common.add_argument("--config", type=Path, help=f"Config file (default: nearest {CONFIG_NAME}).")
    common.add_argument("--files", nargs="+", action="append", default=[], metavar="PATH",
                        help="Additional source files or globs (repeatable).")
    common.add_argument("--tag-prop", default=None,
                        help=f"CSS custom property used as the tag (default: config tag_prop or {DEFAULT_TAG_PROP}). "
                        "Write --tag-prop app-css or --tag-prop=--app-css.")
    common.add_argument("--fail-on-untagged", action="store_true",
                        help="Exit 1 if any active (non-commented) rule is MISSED: no tag, no previous-version "
                        "comment, and not confirmed (tag removed) in the map.")

    live = argparse.ArgumentParser(add_help=False)
    live.add_argument("--url", default=None,
                      help="Attach to an app already running at this URL (skips [app].start).")
    live.add_argument("--no-start", action="store_true",
                      help="Do not run [app].start; attach to [app].url (default http://localhost:8501).")
    live.add_argument("--viewport", default=None,
                      help="WIDTHxHEIGHT or a comma list. Default: config viewports; snapshot falls back to "
                      f"{DEFAULT_SNAPSHOT_VIEWPORTS}, check to {CHECK_VIEWPORT}; fix uses the map's viewports.")
    live.add_argument("--state", "--scenarios", dest="state", default=None,
                      help="Comma-separated state names (default/'all': every configured state, else 'load'; "
                      "fix defaults to the map's states). '?query' opens a query string.")
    live.add_argument("--timeout", type=int, default=60000, help="Navigation timeout in ms (default 60000).")
    live.add_argument("--screenshots", type=Path, help="check/recheck: directory for one screenshot per state.")
    live.add_argument("--dump", type=Path, help="check/recheck: write JSON element details to this file.")

    mapf = argparse.ArgumentParser(add_help=False)
    mapf.add_argument("--map", type=Path, default=None, help=f"Map file (default: config map or {DEFAULT_MAP}).")

    parser = argparse.ArgumentParser(
        prog="st-emotion-css",
        description="Keep Streamlit .st-emotion-cache-* CSS selectors working across Streamlit version "
        "changes (upgrades and downgrades): inventory, live check, snapshot before the change, fix after, recheck.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")
    p = sub.add_parser("init", help=f"Write a starter {CONFIG_NAME} in the current folder.")
    p.add_argument("--force", action="store_true", help="Overwrite an existing config.")
    sub.add_parser("inventory", parents=[common, mapf],
                   help="List every active hash rule: tagged, previous-version comment, confirmed, or MISSED (no browser).")
    sub.add_parser("check", parents=[common, live, mapf], help="Inventory, then check tagged rules in the live app.")
    p = sub.add_parser("recheck", parents=[common, live, mapf],
                       help="Like check, and also flag rules whose element was never seen in any state.")
    p.add_argument("--untag-confirmed", action="store_true",
                   help="Remove the tag from each rule the live check confirms present at its location "
                   "(keeps tags on not-seen, unused, allowlisted and ambiguous rules; never removes comments).")
    p.add_argument("--dry-run", action="store_true", help="With --untag-confirmed: print the diff; write nothing.")
    p = sub.add_parser("snapshot", parents=[common, live, mapf],
                       help="Before a Streamlit version change: map each hash rule to its live elements.")
    p.add_argument("--tag", action="store_true",
                   help="After the snapshot, write a tag into every untagged active rule (and a previous-version "
                   "comment above allowlisted not-seen rules).")
    p.add_argument("--dry-run", action="store_true", help="With --tag: print the diff; write nothing (not even the map).")
    p = sub.add_parser("fix", parents=[common, live, mapf],
                       help="After a Streamlit version change: re-find mapped elements and rewrite changed hashes.")
    p.add_argument("--dry-run", action="store_true", help="Print the diff; write nothing.")
    p.add_argument("--resnapshot", action="store_true", help="After a clean write, refresh the map.")
    return parser


def cmd_init(args) -> int:
    path = Path.cwd() / CONFIG_NAME
    if path.exists() and not args.force:
        print(f"error: {path} exists (use --force to overwrite)", file=sys.stderr)
        return 2
    path.write_text(TEMPLATE, encoding="utf-8")
    print(f"Wrote {path}. Fill in sources, [app] and [[state]] (see the skill), then run: st-emotion-css inventory")
    return 0


def _app_context(args, cfg: Config):
    """Return (url, context manager) per the start/attach rules."""
    if args.url:
        return args.url, nullcontext(args.url)
    url = cfg.url or DEFAULT_URL
    if args.no_start or not cfg.start:
        return url, nullcontext(url)
    return url, running_app(cfg.start, url, cfg.root, cfg.start_timeout)


def _not_seen_report(all_rules: list[dict], seen_hashes: set[str]) -> list[dict]:
    """Active rules none of whose selector hashes appeared in any state/viewport."""
    return [r for r in all_rules if not r.get("unused") and not (set(r["selector_hashes"]) & seen_hashes)]


def main(argv: list[str] | None = None) -> int:
    argv = translate_legacy(list(sys.argv[1:] if argv is None else argv))
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return 2
    if args.command == "init":
        return cmd_init(args)
    if getattr(args, "resnapshot", False) and args.command != "fix":
        parser.error("--resnapshot needs fix")
    if getattr(args, "dry_run", False) and not (
        args.command == "fix"
        or (args.command == "snapshot" and args.tag)
        or (args.command == "recheck" and args.untag_confirmed)
    ):
        parser.error("--dry-run needs fix, snapshot --tag, or recheck --untag-confirmed")

    try:
        cfg = load_config(args.config)
    except ConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    set_project_root(cfg.root)
    allowed = cfg.known_not_seen
    markers = MARKER_PHRASES + tuple(label for label in cfg.known_not_seen.values() if label)
    steps.configure(cfg.states, cfg.busy_selector)
    tag_prop = normalize_tag_prop(args.tag_prop or cfg.tag_prop or DEFAULT_TAG_PROP)
    is_live = args.command != "inventory"

    def resolve_map_path(p: Path | None) -> Path:
        p = Path(p or cfg.map or DEFAULT_MAP)
        return p if p.is_absolute() else cfg.root / p

    snapshot_data: dict | None = None
    map_path: Path = resolve_map_path(args.map)
    if args.command == "fix":
        try:
            snapshot_data = json.loads(map_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            print(f"error: snapshot file not found: {map_path} (run 'st-emotion-css snapshot' on the old "
                  "Streamlit version first)", file=sys.stderr)
            return 2
        except ValueError as exc:
            print(f"error: snapshot file is not valid JSON: {exc}", file=sys.stderr)
            return 2

    viewports: list[tuple[int, int]] = []
    scenarios: list[str] = []
    if is_live:
        vp_value = args.viewport
        if vp_value is None and snapshot_data is not None:
            vp_value = ",".join(snapshot_data.get("viewports") or [])
        if not vp_value and cfg.viewports:
            vp_value = ",".join(cfg.viewports)
        if not vp_value:
            vp_value = DEFAULT_SNAPSHOT_VIEWPORTS if args.command == "snapshot" else CHECK_VIEWPORT
        try:
            viewports = parse_viewports(vp_value)
        except ValueError:
            parser.error("--viewport must look like 390x844 or 1280x900,390x844")
        scen_value = args.state
        if scen_value is None and snapshot_data is not None:
            scen_value = ",".join(snapshot_data.get("scenarios") or [LOAD_SCENARIO])
        scenarios = parse_scenarios(scen_value)

    extra_files = [p for group in args.files for p in group]
    patterns = list(args.paths) + extra_files
    if not patterns:
        patterns = list(cfg.sources)
    if not patterns and snapshot_data is not None:
        patterns = list(snapshot_data.get("sources") or [])
    if not patterns:
        print(f"error: no source files: add sources = [...] to {CONFIG_NAME} or pass paths", file=sys.stderr)
        return 2
    try:
        sources = resolve_sources(patterns, cfg.root)
    except FileNotFoundError as exc:
        print(f"error: no files matched {exc}", file=sys.stderr)
        return 2
    if not sources:
        print("error: no source files to scan", file=sys.stderr)
        return 2

    if is_live:
        url, app_ctx = _app_context(args, cfg)
        try:
            with app_ctx:
                return _run_live(args, url, sources, tag_prop, scenarios, viewports, snapshot_data, map_path, allowed, markers)
        except AppStartError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2

    rules, _src = _inventory(sources, tag_prop, markers)
    untagged = [r for r in rules if not r["tagged"]]
    missed = print_inventory([r for r in rules if r["tagged"]], untagged, _map_rules(map_path, "mapped"))
    return 1 if (args.fail_on_untagged and missed) else 0


def _report_allowed(data: dict, allowed) -> None:
    """After a snapshot: list allowlist entries that match no not-seen rule (stale entries)."""
    if not allowed:
        return
    not_seen = [r for r in data["rules"] if r["status"] == "not_found" and not r["unused"]]
    allowed_rules = [r for r in not_seen if is_allowed(r["hashes"], allowed)]
    print(f"Not seen (allowed): {len(allowed_rules)} of {len(not_seen)} not-seen active rules")
    stale = [a for a in allowed if not any(frozenset(r["hashes"]) == a for r in not_seen)]
    for a in stale:
        print("  note: known_not_seen entry " + " ".join("." + h for h in sorted(a)) + " matches no not-seen active rule")


def _map_rules(map_path: Path, status: str) -> set:
    """(path, selector) of the rules the map lists with *status*; empty if there is no readable map."""
    try:
        data = json.loads(Path(map_path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    return {(r["path"], r["selector"]) for r in data.get("rules", []) if r.get("status") == status}


def _inventory(sources: list[Path], tag_prop: str, markers=MARKER_PHRASES):
    all_rules: list[dict] = []
    source_hashes: dict[str, list[int]] = {}
    for path in sources:
        all_rules.extend(extract_emotion_rules(path, tag_prop, markers=markers))
        for h, lines in extract_source_hashes(path).items():
            source_hashes.setdefault(h, []).extend(lines)
    return all_rules, source_hashes


def _run_live(
    args, url, sources, tag_prop, scenarios, viewports, snapshot_data, map_path, allowed=(), markers=MARKER_PHRASES
) -> int:
    if args.command == "snapshot":
        try:
            data = build_snapshot(url, sources, tag_prop, scenarios, viewports, args.timeout)
        except ImportError:
            print(PLAYWRIGHT_HELP, file=sys.stderr)
            return 2
        except Exception as exc:
            print(f"error: snapshot of {url} failed: {exc}", file=sys.stderr)
            return 2
        dry = bool(getattr(args, "dry_run", False))
        if not dry:
            write_map(data, map_path)
        tag_result = None
        if args.tag:
            try:
                tag_result = add_tags(sources, data, tag_prop, allowed, markers, dry)
            except TagWriteError as exc:
                print(f"error: {exc}", file=sys.stderr)
                return 2
            if not dry and tag_result[1]:
                refresh_static(data, sources, tag_prop)  # line numbers moved
                write_map(data, map_path)
        print_snapshot(data, map_path, allowed, written=not dry)
        _report_allowed(data, allowed)
        if tag_result is not None:
            diff, stats = tag_result
            print()
            print(f"Tags added: {stats.get('tags', 0)}; previous-version comments added: {stats.get('markers', 0)}")
            _print_diff(diff, dry)
        return 1 if snapshot_flagged(data, allowed) else 0

    if args.command == "fix":
        snapshot_data = dict(snapshot_data)
        snapshot_data["scenarios"] = scenarios
        snapshot_data["viewports"] = [_vp_label(v) for v in viewports]
        try:
            observe = live_observer(url, args.timeout)
        except ImportError:
            print(PLAYWRIGHT_HELP, file=sys.stderr)
            return 2
        try:
            plan = plan_fix(snapshot_data, observe)
        except Exception as exc:
            print(f"error: fix check of {url} failed: {exc}", file=sys.stderr)
            return 2
        finally:
            try:
                observe.close()
            except Exception:
                pass
        src_hashes = {h for p in sources for h in extract_source_hashes(p)}
        groups = print_fix(plan, snapshot_data, src_hashes)
        mapping = {h: p["new"] for h, p in plan.items() if p["status"] == "changed"}
        diff = apply_fix(sources, mapping, tag_prop, dry_run=args.dry_run)
        print()
        if diff:
            print("Diff (dry run, nothing written):" if args.dry_run else "Diff (written):")
            sys.stdout.writelines(diff)
            if diff and not diff[-1].endswith("\n"):
                print()
        else:
            print("No source changes.")
        flagged = bool(groups["ambiguous"] or groups["unresolved"] or groups["not_in_map"])
        if args.resnapshot and not args.dry_run and not flagged:
            try:
                data = build_snapshot(url, sources, tag_prop, scenarios, viewports, args.timeout)
            except Exception as exc:
                print(f"error: resnapshot failed: {exc}", file=sys.stderr)
                return 2
            write_map(data, map_path)
            print()
            print_snapshot(data, map_path, allowed)
            _report_allowed(data, allowed)
            flagged = snapshot_flagged(data, allowed)
        elif args.resnapshot and flagged:
            print("Skipped --resnapshot: resolve the flagged hashes first.")
        return 1 if flagged else 0

    # check / recheck
    all_rules, source_hashes = _inventory(sources, tag_prop, markers)
    tagged = [r for r in all_rules if r["tagged"]]
    untagged = [r for r in all_rules if not r["tagged"]]
    missed = print_inventory(tagged, untagged, _map_rules(map_path, "mapped"))
    status = 1 if (args.fail_on_untagged and missed) else 0
    seen: set[str] = set()
    confirmed: set[tuple[str, int]] = set()
    for vp in viewports:
        multi = len(viewports) > 1
        try:
            result = check_url(
                url,
                tagged,
                set(source_hashes),
                args.timeout,
                viewport=vp,
                scenarios=scenarios,
                screenshots=(args.screenshots / _vp_label(vp)) if args.screenshots and multi else args.screenshots,
                dump=(args.dump.with_name(f"{args.dump.stem}-{_vp_label(vp)}{args.dump.suffix}"))
                if args.dump and multi
                else args.dump,
            )
        except ImportError:
            print(PLAYWRIGHT_HELP, file=sys.stderr)
            return 2
        except Exception as exc:
            print(f"error: failed to check {url}: {exc}", file=sys.stderr)
            return 2
        print_check(result, allowed)
        seen.update(result["source_present"])
        confirmed.update((r["path"], r["line"]) for r in result["rule_results"] if r.get("any_present"))
        if result["missing_hashes"] and any(
            r["tagged"]
            and not r.get("unused")
            and not r["any_present"]
            and not is_allowed(r.get("selector_hashes") or r["hashes"], allowed)
            for r in result["rule_results"]
        ):
            status = 1

    if args.command == "recheck":
        not_seen = _not_seen_report(all_rules, seen)
        print()
        print(f"Not seen (element never on screen in states {', '.join(scenarios)} at "
              f"{', '.join(_vp_label(v) for v in viewports)}): {len(not_seen)}")
        unallowed = []
        for r in not_seen:
            hashes = " ".join(f".{h}" for h in r["selector_hashes"])
            ok = is_allowed(r["selector_hashes"], allowed)
            if not ok:
                unallowed.append(r)
            print(f"  {'not seen (' + allowed_label(r['selector_hashes'], allowed) + ')' if ok else 'not seen'}  {r['path']}:{r['line']}  {hashes}  selector: {r['selector']}")
        if len(unallowed) < len(not_seen):
            print(f"  ({len(not_seen) - len(unallowed)} allowed by known_not_seen in {CONFIG_NAME}; not counted)")
        if unallowed:
            print("Read the code to find what shows each element and add a [[state]] for it, or mark the rule's tag "
                  "'unused' if its target is gone. Then rerun.")
            status = 1

    if args.command == "recheck" and args.untag_confirmed:
        dry = bool(args.dry_run)
        ambiguous = _map_rules(map_path, "ambiguous")
        remove: set[tuple[str, int]] = set()
        kept = {"not seen at its location": 0, "unused": 0, "allowlisted": 0, "ambiguous in the map": 0}
        for r in tagged:
            key = (r["path"], r["line"])
            if r.get("unused"):
                kept["unused"] += 1
            elif is_allowed(r["selector_hashes"], allowed):
                kept["allowlisted"] += 1
            elif (r["path"], r["selector"]) in ambiguous:
                kept["ambiguous in the map"] += 1
            elif key in confirmed:
                remove.add(key)
            else:
                kept["not seen at its location"] += 1
        try:
            diff, stats = remove_tags(sources, remove, tag_prop, markers, dry)
        except TagWriteError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        print()
        print(f"Tags removed: {stats.get('removed', 0)}; kept: {sum(kept.values())} ("
              + ", ".join(f"{n} {why}" for why, n in kept.items() if n) + ")")
        _print_diff(diff, dry)
    return status


def _print_diff(diff: list[str], dry: bool) -> None:
    if not diff:
        print("No source changes.")
        return
    print("Diff (dry run, nothing written):" if dry else "Diff (written):")
    sys.stdout.writelines(diff)
    if not diff[-1].endswith(chr(10)):
        print()
