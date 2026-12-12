"""Project root used to shorten paths in reports and the map (the config's folder)."""

from __future__ import annotations

from pathlib import Path

_ROOT: Path | None = None


def set_project_root(root: Path | None) -> None:
    global _ROOT
    _ROOT = Path(root).resolve() if root is not None else None


def project_root() -> Path:
    """The folder holding ``.st-emotion-css.toml``, or the current directory."""
    return _ROOT if _ROOT is not None else Path.cwd()
