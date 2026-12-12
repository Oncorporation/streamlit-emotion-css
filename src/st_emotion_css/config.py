"""Per-project config: ``.st-emotion-css.toml``.

Everything app-specific lives here so the tool itself stays generic::

    sources = ["app.py", "pages/*.py", "static/*.css"]
    tag_prop = "--app-css"            # optional tags
    map = ".st-emotion-css/map.json"

    [app]
    start = "streamlit run app.py --server.headless true --server.port 8501"
    url = "http://localhost:8501"
    viewports = ["1280x900", "390x844"]
    busy_selector = ""                # optional: wait while this matches

    [[state]]
    name = "settings"
    goto = "?page=settings"
    steps = [{ click = ".st-key-open_settings button" }]
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover - exercised on 3.10 only
    import tomli as tomllib

from .steps import LOAD_SCENARIO, step_action

CONFIG_NAME = ".st-emotion-css.toml"
DEFAULT_URL = "http://localhost:8501"
TOP_KEYS = {"sources", "tag_prop", "map", "known_not_seen", "app", "state"}
APP_KEYS = {"start", "url", "viewports", "busy_selector", "start_timeout"}
STATE_KEYS = {"name", "goto", "steps", "description"}


class ConfigError(ValueError):
    """The config file is missing, unreadable or malformed."""


@dataclass
class Config:
    root: Path
    path: Path | None = None
    sources: list[str] = field(default_factory=list)
    tag_prop: str | None = None
    map: str | None = None
    start: str | None = None
    url: str | None = None
    viewports: list[str] = field(default_factory=list)
    busy_selector: str | None = None
    start_timeout: int = 120
    states: dict[str, dict] = field(default_factory=dict)
    known_not_seen: dict[frozenset[str], str | None] = field(default_factory=dict)


def find_config(start: Path) -> Path | None:
    """Return the nearest ``.st-emotion-css.toml`` in *start* or its parents."""
    start = start.resolve()
    for folder in (start, *start.parents):
        cand = folder / CONFIG_NAME
        if cand.is_file():
            return cand
    return None


def _str_list(value, key: str) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [v.strip() for v in value.split(",") if v.strip()] if key == "viewports" else [value]
    if isinstance(value, list) and all(isinstance(v, str) for v in value):
        return list(value)
    raise ConfigError(f"{key} must be a string or a list of strings")


def parse_config(data: dict, root: Path, path: Path | None = None) -> Config:
    """Validate a parsed TOML document and return a :class:`Config`."""
    unknown = set(data) - TOP_KEYS
    if unknown:
        raise ConfigError(f"unknown top-level key(s): {', '.join(sorted(unknown))}")
    app = data.get("app") or {}
    if not isinstance(app, dict):
        raise ConfigError("[app] must be a table")
    unknown = set(app) - APP_KEYS
    if unknown:
        raise ConfigError(f"unknown [app] key(s): {', '.join(sorted(unknown))}")
    cfg = Config(
        root=root,
        path=path,
        sources=_str_list(data.get("sources"), "sources"),
        tag_prop=data.get("tag_prop") or None,
        map=data.get("map") or None,
        start=app.get("start") or None,
        url=app.get("url") or None,
        viewports=_str_list(app.get("viewports"), "viewports"),
        busy_selector=app.get("busy_selector") or None,
        start_timeout=int(app.get("start_timeout", 120)),
    )
    known = data.get("known_not_seen") or []
    if not isinstance(known, list):
        raise ConfigError('known_not_seen must be a list, e.g. ["ig7yu6", { rule = "ckafi0 .v4979v", label = "..." }]')
    for k in known:
        label = None
        if isinstance(k, dict):
            unknown = set(k) - {"rule", "label"}
            if unknown or not isinstance(k.get("rule"), str):
                raise ConfigError('known_not_seen tables need rule = "..." and optionally label = "..."')
            if "label" in k and not isinstance(k["label"], str):
                raise ConfigError("known_not_seen label must be a string")
            label = (k.get("label") or "").strip() or None
            k = k["rule"]
        if not isinstance(k, str):
            raise ConfigError('known_not_seen entries must be strings or { rule = "...", label = "..." } tables')
        hashes = frozenset(t.lstrip(".") for t in k.replace(",", " ").split())
        if not hashes:
            raise ConfigError("known_not_seen entries may not be empty")
        cfg.known_not_seen[hashes] = label
    states = data.get("state") or []
    if not isinstance(states, list):
        raise ConfigError("use [[state]] tables for states")
    for i, st in enumerate(states, 1):
        if not isinstance(st, dict) or not isinstance(st.get("name"), str) or not st["name"].strip():
            raise ConfigError(f"[[state]] #{i} needs a name")
        name = st["name"].strip()
        unknown = set(st) - STATE_KEYS
        if unknown:
            raise ConfigError(f"state {name!r}: unknown key(s) {', '.join(sorted(unknown))}")
        if name in cfg.states:
            raise ConfigError(f"state {name!r} is defined twice")
        if "," in name or name == "all":
            raise ConfigError(f"state name {name!r} may not contain ',' or be 'all'")
        steps = st.get("steps") or []
        if not isinstance(steps, list):
            raise ConfigError(f"state {name!r}: steps must be a list of tables")
        for step in steps:
            try:
                step_action(step)
            except ValueError as exc:
                raise ConfigError(f"state {name!r}: {exc}") from None
        cfg.states[name] = {"goto": st.get("goto") or "", "steps": steps}
    return cfg


def load_config(path: Path | str | None = None, cwd: Path | None = None) -> Config:
    """Load *path*, or the nearest config above *cwd*; no file gives an empty config."""
    cwd = Path(cwd or Path.cwd())
    if path is not None:
        cfg_path = Path(path)
        if not cfg_path.is_absolute():
            cfg_path = cwd / cfg_path
        if not cfg_path.is_file():
            raise ConfigError(f"config file not found: {cfg_path}")
    else:
        cfg_path = find_config(cwd)
        if cfg_path is None:
            return Config(root=cwd.resolve())
    try:
        data = tomllib.loads(cfg_path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"cannot read {cfg_path}: {exc}") from None
    return parse_config(data, cfg_path.resolve().parent, cfg_path.resolve())


TEMPLATE = '''# st-emotion-css config. Paths are relative to this file.
# Ask your coding agent to fill this in from your Streamlit code
# (see skills/streamlit-emotion-css/SKILL.md in the streamlit-emotion-css repo).

# Files whose CSS uses .st-emotion-cache-* classes (Python, .css, .html; globs ok).
sources = ["app.py"]

# Optional tag custom property written inside hash rules (never auto-written).
tag_prop = "--app-css"

# Snapshot map, committed with your code.
map = ".st-emotion-css/map.json"

[app]
# The tool starts this, waits for the URL, and stops it afterwards.
# Pass --url (or --no-start) to attach to an app that is already running.
start = "streamlit run app.py --server.headless true --server.port 8501"
url = "http://localhost:8501"
viewports = ["1280x900", "390x844"]
# busy_selector = ".my-spinner"   # optional: wait while this matches

# Named states that bring styled elements on screen. "load" (open the URL)
# is built in. Steps: goto, click, click_all, fill (+text, press), select
# (+value), press, hover, wait_for, wait (ms), scroll_to. Add optional = true
# to keep going if a step fails.
[[state]]
name = "load"

# [[state]]
# name = "settings"
# goto = "?page=settings"
# steps = [
#   { click = ".st-key-open_dialog button" },
#   { wait_for = "[role=dialog]" },
# ]
'''

__all__ = ["CONFIG_NAME", "Config", "ConfigError", "DEFAULT_URL", "LOAD_SCENARIO", "TEMPLATE", "find_config", "load_config", "parse_config"]
