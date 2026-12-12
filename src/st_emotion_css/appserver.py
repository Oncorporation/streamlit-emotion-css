"""Start the app from ``[app].start``, wait for its URL, and stop it afterwards."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from pathlib import Path


class AppStartError(RuntimeError):
    """The app command exited or never answered on its URL."""


def url_up(url: str, timeout: float = 2.0) -> bool:
    """True if *url* answers HTTP at all (any status)."""
    try:
        with urllib.request.urlopen(url, timeout=timeout):
            return True
    except urllib.error.HTTPError:
        return True
    except Exception:
        return False


def _stop(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    if os.name == "nt":  # pragma: no cover - Windows only
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
        return
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.wait(timeout=5)


@contextmanager
def running_app(start: str | None, url: str, cwd: Path, timeout_s: int = 120, quiet: bool = False):
    """Run *start* in *cwd* for the duration of the block.

    With no *start*, or when something already answers on *url*, the block
    just attaches to that URL. The app's output goes to a temp log file whose
    tail is shown if it fails to come up.
    """
    if not start:
        yield url
        return
    if url_up(url):
        if not quiet:
            print(f"Note: {url} already answers; attaching instead of starting the app.", file=sys.stderr)
        yield url
        return
    log = tempfile.NamedTemporaryFile(prefix="st-emotion-css-app-", suffix=".log", delete=False)
    kwargs: dict = {"cwd": str(cwd), "stdout": log, "stderr": subprocess.STDOUT, "shell": True}
    if os.name == "nt":  # pragma: no cover
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True
    if not quiet:
        print(f"Starting app: {start}", file=sys.stderr)
    proc = subprocess.Popen(start, **kwargs)
    try:
        deadline = time.monotonic() + timeout_s
        while not url_up(url):
            if proc.poll() is not None:
                raise AppStartError(f"app command exited with {proc.returncode}; log: {log.name}\n{_tail(log.name)}")
            if time.monotonic() > deadline:
                raise AppStartError(f"app did not answer on {url} within {timeout_s}s; log: {log.name}\n{_tail(log.name)}")
            time.sleep(1)
        if not quiet:
            print(f"App is up at {url}", file=sys.stderr)
        yield url
    finally:
        _stop(proc)
        log.close()
        if not quiet:
            print("App stopped.", file=sys.stderr)


def _tail(path: str, n: int = 20) -> str:
    try:
        return "".join(Path(path).read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)[-n:])
    except OSError:
        return ""
