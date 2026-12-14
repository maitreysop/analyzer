"""Flask web app: JSON API + built Vue dashboard.

Run with:
    uv run analyzer-web

which compiles the Vue frontend (if not built yet) and then serves
the API and dashboard.
"""

from __future__ import annotations

import os

from flask import Flask, jsonify
from werkzeug.exceptions import HTTPException

from .stocks import create_analysis_service
from .stocks.api import create_stocks_blueprint
from .stocks.dashboard import create_dashboard_blueprint
from .stocks.frontend import ensure_frontend_built


def _create_app() -> Flask:
    """Build the Flask app with all blueprints registered.

    The stock-analysis provider is chosen from the
    ``ANALYZER_STOCK_PROVIDER`` environment variable (``kite-mock`` by
    default: the committed Kite-API-shaped mock data; ``kite`` for the
    live Kite Connect API; ``mock`` for the synthetic fake;
    ``yfinance`` for the real third-party API), so production
    configuration never touches analysis code.

    Returns:
        The configured :class:`flask.Flask` application.
    """
    application = Flask(__name__)
    stock_service = create_analysis_service(
        os.environ.get("ANALYZER_STOCK_PROVIDER", "kite-mock")
    )
    application.register_blueprint(create_stocks_blueprint(stock_service))
    application.register_blueprint(create_dashboard_blueprint())
    return application


app = _create_app()


@app.get("/api/health")
def health() -> tuple[dict[str, str], int]:
    """Liveness probe.

    Returns:
        ``{"status": "ok"}`` with HTTP 200.
    """
    return {"status": "ok"}, 200


@app.errorhandler(HTTPException)
def json_error(exc: HTTPException) -> tuple[dict, int]:
    """Return errors (404, 405, ...) as JSON, not HTML.

    Args:
        exc: the HTTP exception raised during dispatch.

    Returns:
        A JSON error body plus the exception's status code.
    """
    return jsonify(error=exc.description), exc.code


def main() -> None:
    """Build the dashboard frontend (when missing) and start the server."""
    ensure_frontend_built()
    app.run(host="127.0.0.1", port=5000)


if __name__ == "__main__":
    main()
