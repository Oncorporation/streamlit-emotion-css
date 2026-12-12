"""End-to-end smoke test: the tool starts examples/minimal, snapshots, checks, rechecks.

Needs streamlit, playwright and chromium in the current environment::

    ST_EMOTION_CSS_E2E=1 pytest tests/e2e -q
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(os.environ.get("ST_EMOTION_CSS_E2E") != "1", reason="set ST_EMOTION_CSS_E2E=1"),
]

EXAMPLE = Path(__file__).resolve().parents[2] / "examples" / "minimal"


def run(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    # make "streamlit" in [app].start resolve to this interpreter's environment
    env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env.get("PATH", "")
    proc = subprocess.run(
        [sys.executable, "-m", "st_emotion_css", *args], cwd=cwd, env=env, capture_output=True, text=True, timeout=600
    )
    print(proc.stdout)
    print(proc.stderr, file=sys.stderr)
    return proc


@pytest.fixture()
def app_dir(tmp_path):
    dst = tmp_path / "minimal"
    shutil.copytree(EXAMPLE, dst, ignore=shutil.ignore_patterns(".st-emotion-css"))
    return dst


def test_snapshot_check_recheck(app_dir):
    snap = run(app_dir, "snapshot")
    assert snap.returncode == 0, snap.stdout + snap.stderr
    assert "App stopped." in snap.stderr
    data = json.loads((app_dir / ".st-emotion-css" / "map.json").read_text())
    entry = data["hashes"]["15w91sy"]
    assert entry["status"] == "mapped"
    assert entry["locators"] and entry["locators"][0]["selector"]
    assert data["viewports"] == ["1280x900", "390x844"] and data["scenarios"] == ["load", "details"]

    check = run(app_dir, "check")
    assert check.returncode == 0, check.stdout
    assert "+ .st-emotion-cache-15w91sy" in check.stdout

    recheck = run(app_dir, "recheck")
    assert recheck.returncode == 0, recheck.stdout
    assert "Not seen" in recheck.stdout and ": 0" in recheck.stdout.split("Not seen", 1)[1].splitlines()[0]


def test_fix_repairs_a_stale_hash(app_dir):
    """Simulate a version change: snapshot, then make the source hash stale and fix it."""
    assert run(app_dir, "snapshot").returncode == 0
    map_path = app_dir / ".st-emotion-css" / "map.json"
    data = json.loads(map_path.read_text())
    # Pretend the snapshot was taken when the button hash was 'old0001'.
    data["hashes"]["old0001"] = data["hashes"].pop("15w91sy")
    for loc in data["hashes"]["old0001"]["locators"]:
        loc["emotion"] = ["old0001"]
    map_path.write_text(json.dumps(data))
    app = app_dir / "app.py"
    app.write_text(app.read_text().replace("15w91sy", "old0001"))

    dry = run(app_dir, "fix", "--dry-run")
    assert dry.returncode == 0, dry.stdout
    assert ".old0001 -> .15w91sy" in dry.stdout and "old0001" in app.read_text()

    fixed = run(app_dir, "fix", "--resnapshot")
    assert fixed.returncode == 0, fixed.stdout
    text = app.read_text()
    assert ".st-key-go .st-emotion-cache-15w91sy {" in text and '"app Primary button text .15w91sy @ .st-key-go"' in text
    assert run(app_dir, "recheck").returncode == 0
