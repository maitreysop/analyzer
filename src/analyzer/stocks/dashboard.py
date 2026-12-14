"""Static-asset blueprint serving the built Vue dashboard.

The frontend lives in ``frontend/`` (Vue 3 + Vite + lightweight-charts)
and is compiled on demand by
:mod:`analyzer.stocks.frontend` (invoked automatically by
``uv run analyzer-web``) into ``stocks/static/dashboard/``.  This
blueprint only serves that build — **all dashboard data flows through
the JSON API in :mod:`analyzer.stocks.api`**, keeping the Flask backend
API-only.

Routes:
    GET /            the built single-page dashboard (site root)
    GET /assets/…    hashed JS/CSS bundles from the Vite build

The compiled output is not committed to git; ``analyzer-web`` builds it
before starting the server.  Flask never needs Node at request time.
"""

from __future__ import annotations

from pathlib import Path

from flask import Blueprint, send_from_directory

#: built frontend, relative to this file (written by
#: :func:`analyzer.stocks.frontend.ensure_frontend_built`)
_DASHBOARD_DIR = Path(__file__).parent / "static" / "dashboard"


def create_dashboard_blueprint() -> Blueprint:
    """Build the blueprint that serves the compiled Vue dashboard.

    Returns:
        A :class:`flask.Blueprint` named ``stocks_dashboard`` that
        serves the dashboard at the site root.  If the frontend has
        not been built yet, ``GET /`` returns 503 with a hint instead
        of a confusing 404.
    """
    bp = Blueprint(
        "stocks_dashboard",
        __name__,
        static_folder="static/dashboard",
        static_url_path="/",
    )

    @bp.get("/")
    def dashboard() -> object:
        """Serve the built single-page dashboard.

        Returns:
            The compiled ``index.html``, or a 503 JSON error when the
            frontend build output is missing.
        """
        index = _DASHBOARD_DIR / "index.html"
        if not index.is_file():
            return (
                {
                    "error": "dashboard frontend not built; "
                    "run: cd frontend && npm install && npm run build"
                },
                503,
            )
        return send_from_directory(_DASHBOARD_DIR, "index.html")

    return bp
