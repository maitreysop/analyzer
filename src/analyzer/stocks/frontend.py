"""Frontend build helper — compiles the Vue dashboard before serving.

The dashboard sources live in ``frontend/`` (Vue 3 + Vite +
lightweight-charts).  The compiled output is **not** committed: running
:func:`ensure_frontend_built` (invoked automatically by
``uv run analyzer-web``) produces it on the fly into
``stocks/static/dashboard/`` so the Flask process can serve it.

This is the only place in the backend that touches Node; at request
time Flask never shells out.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

#: frontend sources, relative to the repository root (three levels up:
#: stocks -> analyzer -> src -> repo root)
_FRONTEND_DIR = Path(__file__).resolve().parents[3] / "frontend"

#: compiled output written by ``npm run build``
BUILD_DIR = Path(__file__).parent / "static" / "dashboard"


def _npm_command() -> str:
    """Locate the ``npm`` executable.

    Returns:
        The absolute path to ``npm`` (or ``npm.cmd`` on Windows).

    Raises:
        SystemExit: when Node.js/npm is not installed.
    """
    for name in ("npm", "npm.cmd"):
        found = shutil.which(name)
        if found:
            return found
    raise SystemExit(
        "error: npm not found — the dashboard frontend must be built with "
        "Node.js (https://nodejs.org). Install Node and re-run, or build "
        "manually: cd frontend && npm install && npm run build"
    )


def _run(command: list[str], cwd: Path) -> None:
    """Run a build command, streaming its output.

    Args:
        command: the argv list to execute.
        cwd: working directory for the command.

    Raises:
        SystemExit: when the command exits non-zero.
    """
    print(f"$ {' '.join(command)}  (cwd: {cwd})", flush=True)
    result = subprocess.run(command, cwd=cwd)
    if result.returncode != 0:
        raise SystemExit(f"error: {' '.join(command)} failed (exit {result.returncode})")


def ensure_frontend_built(force: bool = False) -> bool:
    """Build the Vue dashboard if its compiled output is missing.

    Idempotent: skips the build when ``stocks/static/dashboard/index.html``
    already exists (pass ``force=True`` to rebuild).  Installs npm
    dependencies first when ``node_modules`` is absent.

    Args:
        force: rebuild even when a build already exists.

    Returns:
        ``True`` when a build was performed, ``False`` when skipped.
    """
    if not force and (BUILD_DIR / "index.html").is_file():
        return False
    if not _FRONTEND_DIR.is_dir():
        raise SystemExit(f"error: frontend sources not found at {_FRONTEND_DIR}")

    npm = _npm_command()
    print("==> building analyzer dashboard frontend", flush=True)
    if not (_FRONTEND_DIR / "node_modules").is_dir():
        lockfile = _FRONTEND_DIR / "package-lock.json"
        _run([npm, "ci" if lockfile.is_file() else "install"], _FRONTEND_DIR)
    _run([npm, "run", "build"], _FRONTEND_DIR)
    if not (BUILD_DIR / "index.html").is_file():
        raise SystemExit(
            f"error: build finished but {BUILD_DIR / 'index.html'} is missing"
        )
    return True


if __name__ == "__main__":
    built = ensure_frontend_built(force="--force" in sys.argv)
    print("frontend up to date" if not built else "frontend built")
