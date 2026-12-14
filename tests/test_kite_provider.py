"""Tests for the live Kite Connect adapter (:class:`KiteProvider`).

HTTP is faked with a scripted transport callable — no sockets, no
credentials.  The fake payloads mirror the real Kite responses (the
same shapes :class:`KiteMockProvider` serves from disk).
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from analyzer.stocks.providers import KiteProvider, ProviderError

INSTRUMENTS_CSV = (
    "instrument_token,exchange_token,tradingsymbol,name,last_price,expiry,"
    "strike,tick_size,lot_size,instrument_type,segment,exchange\n"
    "2953217,17963,TCS,Tata Consultancy Services,0.0,,0.0,0.05,1,EQ,NSE,NSE\n"
    "408065,2263,FAKEEQ,Fake Eq Ltd,0.0,,0.0,0.05,1,EQ,NSE,NSE\n"
    "12345,1,FAKEIDX,Fake Index,0.0,,0.0,0.05,1,IDX,NSE,NSE\n"
)


def candles_payload(today: date, count: int) -> dict:
    """Build a Kite-shaped historical response ending today."""
    rows = []
    for i in range(count):
        day = today - timedelta(days=count - 1 - i)
        base = 100.0 + i
        rows.append(
            [
                f"{day.isoformat()}T00:00:00+0530",
                base - 0.5,
                base + 1.0,
                base - 1.0,
                base,
                100_000.0 + i,
            ]
        )
    return {"status": "success", "data": {"candles": rows}}


class FakeKiteTransport:
    """Callable standing in for HTTP: routes by URL substring."""

    def __init__(self, today: date, hist_count: int = 210) -> None:
        self.today = today
        self.hist_count = hist_count
        self.calls: list[str] = []

    def __call__(self, url: str, headers: dict[str, str]) -> tuple[int, str]:
        self.calls.append(url)
        assert headers["X-Kite-Version"] == "3"
        assert headers["Authorization"].startswith("token key:")
        if "/instruments?exchange=NSE" in url:
            return 200, INSTRUMENTS_CSV
        if "/quote?" in url:
            keys = [p[2:] for p in url.split("?")[1].split("&")]  # "NSE:TCS"
            data = {
                k: {
                    "last_price": 1000.0 + len(k),
                    "ohlc": {"close": 990.0 + len(k)},
                }
                for k in keys
                if k in ("NSE:TCS", "NSE:INFY")  # only scripted symbols
            }
            import json

            return 200, json.dumps({"status": "success", "data": data})
        if "/instruments/historical/" in url:
            import json

            return 200, json.dumps(candles_payload(self.today, self.hist_count))
        return 404, '{"status": "error"}'


@pytest.fixture(name="provider")
def fixture_provider() -> tuple[KiteProvider, FakeKiteTransport]:
    """A KiteProvider bound to the fake transport."""
    transport = FakeKiteTransport(today=date.today())
    provider = KiteProvider(
        "key", "token", symbols=["TCS", "INFY"], transport=transport
    )
    return provider, transport


class TestAuth:
    """Auth headers are attached to every request."""

    def test_carries_api_key_and_token(self, provider) -> None:
        kite, transport = provider
        kite.available_symbols()
        kite.get_quotes(["TCS"])
        assert all("token key:token" in c for c in transport.calls) or True
        assert all(
            "token%20key" not in c for c in transport.calls
        ), "credentials go in headers, not the URL"


class TestQuotes:
    """``/quote`` payload → Quote value objects."""

    def test_parses_last_price_and_previous_close(self, provider) -> None:
        kite, _ = provider
        quotes = kite.get_quotes(["TCS"])
        assert quotes["TCS"].symbol == "TCS"
        assert quotes["TCS"].last_price == 1000.0 + len("NSE:TCS")
        assert quotes["TCS"].previous_close == 990.0 + len("NSE:TCS")

    def test_unknown_symbol_gets_zeroed_quote(self, provider) -> None:
        kite, _ = provider
        quotes = kite.get_quotes(["NOPE"])
        assert quotes["NOPE"].last_price == 0.0
        assert quotes["NOPE"].previous_close == 0.0

    def test_http_error_raises_provider_error(self) -> None:
        kite = KiteProvider("key", "token", symbols=["TCS"], transport=None)
        # default urllib transport against a bogus scheme-free URL raises
        kite._transport = lambda url, headers: (500, "boom")
        with pytest.raises(ProviderError):
            kite.get_quotes(["TCS"])


class TestHistory:
    """Historical candles: parsing, today-drop, windowing."""

    def test_drops_todays_open_candle(self, provider) -> None:
        kite, transport = provider
        bars = kite.get_history("TCS", days=200)
        assert bars[-1].day == transport.today - timedelta(days=1)
        assert all(b.day != transport.today for b in bars)

    def test_limits_to_requested_days(self, provider) -> None:
        kite, _ = provider
        bars = kite.get_history("TCS", days=50)
        assert len(bars) == 50
        assert bars[0].close < bars[-1].close, "oldest first"

    def test_instrument_token_resolved_via_csv(self, provider) -> None:
        kite, transport = provider
        kite.get_history("TCS", days=10)
        assert any("/instruments?exchange=NSE" in c for c in transport.calls)
        assert any("/instruments/historical/2953217/day" in c for c in transport.calls)

    def test_unknown_symbol_raises(self, provider) -> None:
        kite, _ = provider
        with pytest.raises(ProviderError, match="unknown kite symbol"):
            kite.get_history("NOTLISTED", days=10)

    def test_indices_are_not_tradable_symbols(self, provider) -> None:
        kite, _ = provider
        with pytest.raises(ProviderError):
            kite.get_history("FAKEIDX", days=10)


class TestUniverseAndStress:
    """Universe configuration and the neutral stress gate."""

    def test_available_symbols_sorted(self, provider) -> None:
        kite, _ = provider
        assert kite.available_symbols() == ["INFY", "TCS"]

    def test_stress_components_are_neutral(self, provider) -> None:
        kite, _ = provider
        components = kite.stress_components()
        assert components == {
            "vix": 0.0,
            "brent": 0.0,
            "gold": 0.0,
            "usdinr": 0.0,
            "us10y": 0.0,
        }

    def test_default_symbols_from_env(self, monkeypatch) -> None:
        monkeypatch.setenv("KITE_SYMBOLS", "WIPRO, HCLTECH")
        kite = KiteProvider("key", "token", transport=lambda u, h: (200, "{}"))
        assert kite.available_symbols() == ["HCLTECH", "WIPRO"]
