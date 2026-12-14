"""Integration tests for the StockAnalysisService with a mocked provider.

Scripted market: 200 bars climbing 1.0/bar from 100.0.  Over the default
200-bar window this fits ``slope = 1.0``, ``intercept = 100.0``, so
``mid_band(200) = 300.0``, ``prev_mid_band(199) = 299.0``, and the
zero-residual std is floored to ``mean(100..299) * 0.002 = 0.399``.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from analyzer.stocks.models import Bar, Quote
from analyzer.stocks.providers import MockMarketDataProvider, ProviderError
from analyzer.stocks.service import StockAnalysisService, create_analysis_service

SYMBOLS = ["RISER", "DIPPER"]
N_BARS = 200
BASE = 100.0
LAST_CLOSE = BASE + (N_BARS - 1)  # 299.0
MID_TODAY = BASE + N_BARS  # 300.0
MID_YESTERDAY = BASE + (N_BARS - 1)  # 299.0
STD_FLOOR = 199.5 * 0.002  # ~0.399


def rising_closes(symbol: str) -> list[Bar]:
    """200 bars climbing 1.0/bar from 100.0."""
    today = date.today()
    return [
        Bar(
            day=today - timedelta(days=N_BARS - i),
            open=BASE + i - 0.4,
            high=BASE + i + 0.6,
            low=BASE + i - 0.8,
            close=BASE + float(i),
            volume=1_000.0,
        )
        for i in range(N_BARS)
    ]


def flat_closes(symbol: str) -> list[Bar]:
    """200 bars pinned at 100.0: slope 0, mid band 100."""
    today = date.today()
    return [
        Bar(
            day=today - timedelta(days=N_BARS - i),
            open=100.0,
            high=100.5,
            low=99.5,
            close=100.0,
            volume=1_000.0,
        )
        for i in range(N_BARS)
    ]


def quote(symbol: str) -> Quote:
    """Neutral quote: last price equals previous close (+0.0% day)."""
    return Quote(symbol=symbol, last_price=LAST_CLOSE, previous_close=LAST_CLOSE)


@pytest.fixture()
def provider() -> MockMarketDataProvider:
    """A mock provider serving the scripted rising series."""
    return MockMarketDataProvider(
        history_factory=rising_closes, quotes_factory=quote, symbols=list(SYMBOLS)
    )


@pytest.fixture()
def service(provider: MockMarketDataProvider) -> StockAnalysisService:
    """A service wired to the scripted provider."""
    return StockAnalysisService(provider)


class TestAnalyzeSymbol:
    """analyze_symbol: provider -> channel -> z-score -> signal."""

    def test_channel_and_z_score_are_consistent(self, service: StockAnalysisService) -> None:
        analysis = service.analyze_symbol("RISER")
        assert analysis.channel is not None
        assert analysis.channel.slope == pytest.approx(1.0)
        assert analysis.channel.intercept == pytest.approx(BASE)
        assert analysis.mid_band == pytest.approx(MID_TODAY)
        assert analysis.prev_mid_band == pytest.approx(MID_YESTERDAY)
        # Neutral quote sits one sigma-window below the projected midline:
        # z = (299 - 300) / 0.399
        assert analysis.z_score == pytest.approx((LAST_CLOSE - MID_TODAY) / STD_FLOOR)

    def test_sniper_pivot_fires_on_oversold_recovery(
        self, service: StockAnalysisService
    ) -> None:
        # Slightly above yesterday's close (299.0) but ~2 sigmas below the
        # projected midline (300.0) -> V-reversal.
        recovery = Quote(symbol="RISER", last_price=299.2, previous_close=LAST_CLOSE)
        p = MockMarketDataProvider(
            history_factory=rising_closes,
            quotes_factory=lambda s: recovery,
            symbols=["RISER"],
        )
        analysis = StockAnalysisService(p).analyze_symbol("RISER")
        assert analysis.signal is not None
        assert analysis.signal.name == "SNIPER_PIVOT"

    def test_no_signal_for_neutral_price_on_flat_series(self) -> None:
        flat_quote = Quote(symbol="FLAT", last_price=100.0, previous_close=100.0)
        p = MockMarketDataProvider(
            history_factory=flat_closes,
            quotes_factory=lambda s: flat_quote,
            symbols=["FLAT"],
        )
        analysis = StockAnalysisService(p).analyze_symbol("FLAT")
        assert analysis.z_score == pytest.approx(0.0)
        assert analysis.signal is None

    def test_crossover_requires_price_above_midline(
        self, service: StockAnalysisService
    ) -> None:
        # price == last_close == 299.0 is NOT above the 300.0 midline.
        analysis = service.analyze_symbol("RISER")
        assert analysis.crossover is False

    def test_insufficient_history_returns_empty_analysis(self) -> None:
        one_bar = MockMarketDataProvider(
            history_factory=lambda s: rising_closes(s)[:1],
            quotes_factory=quote,
            symbols=["RISER"],
        )
        analysis = StockAnalysisService(one_bar).analyze_symbol("RISER")
        assert analysis.channel is None
        assert analysis.z_score is None
        assert analysis.signal is None
        assert analysis.avg_volume == pytest.approx(1_000.0)

    def test_unknown_symbol_raises_provider_error(self) -> None:
        def strict_history(symbol: str) -> list[Bar]:
            if symbol not in SYMBOLS:
                raise KeyError(symbol)
            return rising_closes(symbol)

        p = MockMarketDataProvider(
            history_factory=strict_history, quotes_factory=quote, symbols=list(SYMBOLS)
        )
        with pytest.raises(ProviderError):
            StockAnalysisService(p).analyze_symbol("UNKNOWN")


class TestScan:
    """scan / analyze_many: universe-wide analysis with graceful skips."""

    def test_scan_covers_whole_universe(self, service: StockAnalysisService) -> None:
        results = service.scan()
        assert [r.symbol for r in results] == SYMBOLS

    def test_scan_skips_failing_symbols(self) -> None:
        def history(symbol: str) -> list[Bar]:
            if symbol == "BROKEN":
                raise ProviderError("vendor down")
            return rising_closes(symbol)

        p = MockMarketDataProvider(
            history_factory=history, quotes_factory=quote, symbols=["RISER", "BROKEN"]
        )
        results = StockAnalysisService(p).scan()
        assert [r.symbol for r in results] == ["RISER"]

    def test_high_stress_never_yields_momentum_signals(
        self, service: StockAnalysisService
    ) -> None:
        for analysis in service.scan(stress=5.0):
            assert analysis.signal is None or analysis.signal.name != "MOMENTUM"


class TestMarketBreadth:
    """market_breadth: quotes rolled up through the breadth calculator."""

    def test_breadth_from_mocked_quotes(self) -> None:
        quotes = {
            "UP1": Quote("UP1", 110.0, 100.0),
            "UP2": Quote("UP2", 102.0, 100.0),
            "DOWN": Quote("DOWN", 90.0, 100.0),
        }
        p = MockMarketDataProvider(
            history_factory=rising_closes,
            quotes_factory=lambda s: quotes[s],
            symbols=list(quotes),
        )
        breadth = StockAnalysisService(p).market_breadth()
        assert breadth.advances == 2
        assert breadth.declines == 1
        assert breadth.pct == pytest.approx(66.67, abs=0.01)


class TestGlobalStress:
    """global_stress: passthrough to the stress calculator."""

    def test_score_is_weighted_blend(self, service: StockAnalysisService) -> None:
        metrics = service.global_stress({"vix": 1.0, "usdinr": 2.0})
        assert metrics.score == pytest.approx(1.0 * 0.20 + 2.0 * 0.25)
        assert metrics.is_halted is False


class TestFactory:
    """create_analysis_service: named-provider factory."""

    def test_mock_provider_is_default(self) -> None:
        service = create_analysis_service()
        assert service.provider_symbols() == [
            "ALPHA",
            "BETA",
            "GAMMA",
            "DELTA",
            "EPSILON",
        ]

    def test_unknown_provider_is_rejected(self) -> None:
        with pytest.raises(ValueError):
            create_analysis_service("bloomberg")
