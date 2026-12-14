"""API tests: the stocks blueprint over a fully mocked analysis service."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from flask import Flask

from analyzer.app import app as flask_app
from analyzer.stocks.api import create_stocks_blueprint
from analyzer.stocks.models import Bar, Quote
from analyzer.stocks.providers import MockMarketDataProvider, ProviderError
from analyzer.stocks.service import StockAnalysisService


def scripted_bars(symbol: str) -> list[Bar]:
    """220 bars climbing 1.0/bar (slope 1.0, mid_band(220) = 320.0)."""
    return [
        Bar(
            day=date(2024, 1, 1) + timedelta(days=i),
            open=100.0 + i,
            high=101.0 + i,
            low=99.0 + i,
            close=100.0 + i,
            volume=1_000.0,
        )
        for i in range(220)
    ]


def scripted_quote(symbol: str) -> Quote:
    """Neutral quote pinned at the last close (+0.0% day)."""
    return Quote(symbol=symbol, last_price=319.0, previous_close=319.0)


@pytest.fixture()
def stocks_client():
    """Client for the real app: the pre-existing item-sorting endpoints."""
    flask_app.config["TESTING"] = True
    return flask_app.test_client()


@pytest.fixture()
def isolated_client():
    """A fresh Flask app exposing only the stocks blueprint, fully mocked."""
    KNOWN = {"RISER", "BROKEN"}

    def history(symbol: str) -> list[Bar]:
        if symbol == "BROKEN":
            raise ProviderError("vendor down")
        if symbol not in KNOWN:
            raise KeyError(symbol)  # unknown -> ProviderError -> HTTP 404
        return scripted_bars(symbol)

    provider = MockMarketDataProvider(
        history_factory=history,
        quotes_factory=scripted_quote,
        symbols=["RISER", "BROKEN"],
    )
    application = Flask(__name__)
    application.register_blueprint(create_stocks_blueprint(StockAnalysisService(provider)))
    application.config["TESTING"] = True
    return application.test_client()


class TestExistingEndpoints:
    """The pre-existing item-sorting API keeps working."""

    def test_health(self, stocks_client) -> None:
        assert stocks_client.get("/api/health").get_json() == {"status": "ok"}

    def test_sort_still_works(self, stocks_client) -> None:
        response = stocks_client.post(
            "/api/sort",
            json={"items": [{"name": "a", "weight": 2}, {"name": "b", "weight": 1}]},
        )
        assert response.status_code == 200
        assert [i["name"] for i in response.get_json()["sorted"]] == ["b", "a"]


class TestSymbolsEndpoint:
    def test_lists_provider_universe(self, isolated_client) -> None:
        response = isolated_client.get("/api/stocks/symbols")
        assert response.status_code == 200
        assert response.get_json()["symbols"] == ["RISER", "BROKEN"]


class TestScanEndpoint:
    def test_scans_the_universe(self, isolated_client) -> None:
        response = isolated_client.get("/api/stocks/scan")
        assert response.status_code == 200
        analyses = response.get_json()["analyses"]
        assert [a["symbol"] for a in analyses] == ["RISER"]  # BROKEN skipped
        assert analyses[0]["channel"]["slope"] == pytest.approx(1.0)

    def test_accepts_stress_query_arg(self, isolated_client) -> None:
        response = isolated_client.get("/api/stocks/scan?stress=2.5")
        assert response.status_code == 200


class TestAnalyzeEndpoint:
    def test_analyzes_one_symbol(self, isolated_client) -> None:
        response = isolated_client.post("/api/stocks/analyze", json={"symbol": "RISER"})
        assert response.status_code == 200
        analysis = response.get_json()["analysis"]
        assert analysis["symbol"] == "RISER"
        assert analysis["z_score"] is not None

    def test_missing_symbol_is_400(self, isolated_client) -> None:
        response = isolated_client.post("/api/stocks/analyze", json={})
        assert response.status_code == 400

    def test_non_json_body_is_400(self, isolated_client) -> None:
        response = isolated_client.post(
            "/api/stocks/analyze", data="symbol=RISER", content_type="text/plain"
        )
        assert response.status_code == 400

    def test_unknown_symbol_is_404(self, isolated_client) -> None:
        response = isolated_client.post("/api/stocks/analyze", json={"symbol": "NOPE"})
        assert response.status_code == 404


class TestBreadthEndpoint:
    def test_returns_breadth_summary(self, isolated_client) -> None:
        response = isolated_client.get("/api/stocks/breadth")
        assert response.status_code == 200
        breadth = response.get_json()["breadth"]
        # Both scripted quotes are +0.0% days -> unchanged, not healthy.
        assert breadth["advances"] == 0
        assert breadth["unchanged"] == 2
        assert breadth["is_healthy"] is False


class TestStressEndpoint:
    def test_blends_components(self, isolated_client) -> None:
        response = isolated_client.post(
            "/api/stocks/stress", json={"vix": 1.0, "usdinr": 2.0}
        )
        assert response.status_code == 200
        stress = response.get_json()["stress"]
        assert stress["score"] == pytest.approx(0.20 + 0.50)

    def test_non_numeric_component_is_400(self, isolated_client) -> None:
        response = isolated_client.post("/api/stocks/stress", json={"vix": "high"})
        assert response.status_code == 400

    def test_empty_payload_is_400(self, isolated_client) -> None:
        response = isolated_client.post("/api/stocks/stress", json={})
        assert response.status_code == 400
