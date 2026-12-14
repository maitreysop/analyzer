"""Tests for the static-serving dashboard blueprint and the APIs it consumes.

The frontend is a Vue 3 + Vite build in ``stocks/static/dashboard/``;
the compiled output is not committed — ``uv run analyzer-web`` builds
it on the fly.  Flask only serves it and the JSON API.  These tests
verify the serving routes (skipped when no build exists) and the
history/stress endpoints the frontend calls — the Vue app itself is
exercised by ``npm run build`` (compile-time) and would be covered by
browser tests out of scope here.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from analyzer.app import _create_app
from analyzer.stocks.dashboard import _DASHBOARD_DIR, create_dashboard_blueprint

#: serving tests need the compiled Vite output, which is not committed
requires_build = pytest.mark.skipif(
    not (_DASHBOARD_DIR / "index.html").is_file(),
    reason="frontend build not present; run `uv run analyzer-web` "
    "or: cd frontend && npm run build",
)


@pytest.fixture(name="client")
def fixture_client():
    """Test client for the real app factory (default kite-mock provider)."""
    app = _create_app()
    app.config["TESTING"] = True
    return app.test_client()


class TestDashboardServing:
    """``GET /`` serves the compiled Vue build."""

    @requires_build
    def test_serves_built_index_html(self, client) -> None:
        response = client.get("/")
        assert response.status_code == 200
        assert "text/html" in response.mimetype

    @requires_build
    def test_index_references_hashed_assets(self, client) -> None:
        html = client.get("/").get_data(as_text=True)
        assert "/assets/index-" in html, "Vite asset URLs present"

    @requires_build
    def test_bundled_assets_are_served(self, client) -> None:
        html = client.get("/").get_data(as_text=True)
        assets = [
            token.split('"')[0]
            for token in html.split('="/assets/')[1:]
        ] + [
            token.split('"')[0]
            for token in html.split('"/assets/')[1:]
        ]
        assert assets, "at least one bundled asset referenced"
        for path in {f"/assets/{a}" for a in assets}:
            response = client.get(path)
            assert response.status_code == 200, path

    def test_missing_build_returns_503(self, monkeypatch, tmp_path: Path) -> None:
        from flask import Flask

        monkeypatch.setattr(
            "analyzer.stocks.dashboard._DASHBOARD_DIR", tmp_path / "absent"
        )
        app = Flask(__name__)
        app.register_blueprint(create_dashboard_blueprint())
        response = app.test_client().get("/")
        assert response.status_code == 503
        assert "npm run build" in response.get_json()["error"]


class TestHistoryApi:
    """``GET /api/stocks/history/<symbol>`` — the charting feed."""

    def test_returns_candles_for_known_symbol(self, client) -> None:
        response = client.get("/api/stocks/history/TCS")
        assert response.status_code == 200
        body = response.get_json()
        assert body["symbol"] == "TCS"
        assert len(body["candles"]) == 200, "default = channel window"
        first = body["candles"][0]
        assert set(first) == {"date", "open", "high", "low", "close", "volume"}
        # oldest-first, ISO dates
        dates = [c["date"] for c in body["candles"]]
        assert dates == sorted(dates)

    def test_days_query_limits_candles(self, client) -> None:
        body = client.get("/api/stocks/history/TCS?days=50").get_json()
        assert len(body["candles"]) == 50
        # the LAST candles match the tail of the full window
        full = client.get("/api/stocks/history/TCS").get_json()["candles"]
        assert body["candles"][-1] == full[-1]

    def test_unknown_symbol_404(self, client) -> None:
        response = client.get("/api/stocks/history/NOPE")
        assert response.status_code == 404
        assert "error" in response.get_json()


class TestGlobalStressApi:
    """``GET /api/stocks/stress`` — provider-backed stress reading."""

    def test_returns_stress_metrics(self, client) -> None:
        response = client.get("/api/stocks/stress")
        assert response.status_code == 200
        stress = response.get_json()["stress"]
        assert "score" in stress and "components" in stress


class TestAppFactoryIntegration:
    """The real app factory serves both API and dashboard."""

    def test_default_provider_is_kite_mock(self, monkeypatch) -> None:
        monkeypatch.delenv("ANALYZER_STOCK_PROVIDER", raising=False)
        client = _create_app().test_client()
        symbols = client.get("/api/stocks/symbols").get_json()["symbols"]
        assert "TCS" in symbols
