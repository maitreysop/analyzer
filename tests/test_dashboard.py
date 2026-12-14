"""Tests for the HTML dashboard blueprint.

Every test runs against a fresh Flask app wired to the ``kite-mock``
provider (the committed, Kite-API-shaped mock files) — no network, no
browser.
"""

from __future__ import annotations

import pytest

from analyzer.app import _create_app
from analyzer.stocks.dashboard import create_dashboard_blueprint
from analyzer.stocks.service import create_analysis_service


@pytest.fixture(name="kite_client")
def fixture_kite_client():
    """A test client bound to a dashboard wired to the kite-mock provider."""
    app = _make_dashboard_app()
    app.config["TESTING"] = True
    return app.test_client()


def _make_dashboard_app():
    """Build a minimal Flask app with only the dashboard blueprint."""
    from flask import Flask

    application = Flask(__name__)
    service = create_analysis_service("kite-mock")
    application.register_blueprint(create_dashboard_blueprint(service))
    return application


class TestDashboardPage:
    """The ``GET /stocks`` HTML page."""

    def test_returns_200_html(self, kite_client) -> None:
        response = kite_client.get("/stocks")
        assert response.status_code == 200
        assert "text/html" in response.mimetype

    def test_lists_all_provider_symbols(self, kite_client) -> None:
        html = kite_client.get("/stocks").get_data(as_text=True)
        for symbol in ("TCS", "INFY", "ITC", "RELIANCE", "HDFCBANK", "SBIN"):
            assert symbol in html, f"symbol {symbol} missing from dropdown"

    def test_renders_chart_and_gauge_svg(self, kite_client) -> None:
        html = kite_client.get("/stocks").get_data(as_text=True)
        assert "<svg" in html, "candlestick chart embedded"
        assert "polyline" in html, "channel bands embedded"

    def test_renders_scan_table_with_signals(self, kite_client) -> None:
        html = kite_client.get("/stocks").get_data(as_text=True)
        assert "Universe scan" in html
        assert "SNIPER_PIVOT" in html or "MOMENTUM" in html, "signal chips present"

    def test_renders_breadth_and_stress_panels(self, kite_client) -> None:
        html = kite_client.get("/stocks").get_data(as_text=True)
        assert "Market breadth" in html
        assert "Macro stress" in html

    def test_symbol_query_selects_symbol(self, kite_client) -> None:
        html = kite_client.get("/stocks?symbol=INFY").get_data(as_text=True)
        assert 'value="INFY" selected' in html

    def test_unknown_symbol_falls_back_to_first(self, kite_client) -> None:
        response = kite_client.get("/stocks?symbol=NOT_A_SYMBOL")
        assert response.status_code == 200, "graceful fallback, not a crash"

    def test_provider_error_renders_message(self, monkeypatch) -> None:
        from analyzer.stocks.providers import MockMarketDataProvider, ProviderError

        class Broken(MockMarketDataProvider):
            def available_symbols(self) -> list[str]:
                raise ProviderError("boom")

        from flask import Flask

        app = Flask(__name__)
        service = create_analysis_service("kite-mock")
        service._provider = Broken(symbols=[])
        app.register_blueprint(create_dashboard_blueprint(service))
        app.config["TESTING"] = True
        html = app.test_client().get("/stocks").get_data(as_text=True)
        assert "boom" in html


class TestChartRoute:
    """The ``GET /stocks/chart/<symbol>.svg`` image route."""

    def test_serves_svg_for_known_symbol(self, kite_client) -> None:
        response = kite_client.get("/stocks/chart/TCS.svg")
        assert response.status_code == 200
        assert response.mimetype == "image/svg+xml"
        assert b"<svg" in response.data
        assert b"polyline" in response.data

    def test_unknown_symbol_404(self, kite_client) -> None:
        response = kite_client.get("/stocks/chart/NOPE.svg")
        assert response.status_code == 404


class TestAppFactoryIntegration:
    """The real app factory wires the dashboard by default."""

    def test_default_provider_is_kite_mock_and_dashboard_registered(self, monkeypatch) -> None:
        monkeypatch.delenv("ANALYZER_STOCK_PROVIDER", raising=False)
        client = _create_app().test_client()
        response = client.get("/stocks")
        assert response.status_code == 200
        assert "TCS" in response.get_data(as_text=True)

    def test_env_provider_override(self, monkeypatch) -> None:
        monkeypatch.setenv("ANALYZER_STOCK_PROVIDER", "mock")
        client = _create_app().test_client()
        response = client.get("/stocks")
        assert response.status_code == 200
        html = response.get_data(as_text=True)
        for symbol in ("ALPHA", "BETA"):
            assert symbol in html, "mock-provider universe served"
