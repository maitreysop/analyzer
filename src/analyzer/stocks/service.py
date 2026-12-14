"""The analysis facade that ties providers, indicators and signals together.

:class:`StockAnalysisService` is the single entry point the Flask layer
talks to (Facade pattern).  It composes, for each symbol:

    provider.get_history → fit_channel → z_score → SignalEngine

and rolls the whole universe up into breadth and stress readings via
:mod:`analyzer.stocks.market`.  It owns no global state and depends only
on abstractions, so any :class:`~analyzer.stocks.providers.MarketDataProvider`
— real or mocked — can be injected (Dependency Inversion).

Public API:
    StockAnalysisService: the facade.
    create_analysis_service: factory wiring a named provider.
"""

from __future__ import annotations

from typing import Callable

from analyzer.stocks.indicators import DEFAULT_WINDOW, fit_channel, mean_of_last, z_score
from analyzer.stocks.market import (
    BreadthThresholds,
    MarketBreadthCalculator,
    StressCalculator,
)
from analyzer.stocks.models import Bar, MarketBreadth, StressMetrics, SymbolAnalysis
from analyzer.stocks.providers import (
    MarketDataProvider,
    MockMarketDataProvider,
    ProviderError,
)
from analyzer.stocks.signals import SignalContext, SignalEngine, SignalStrategy

#: How many trailing bars the average-volume figure samples.
VOLUME_WINDOW = 20


class StockAnalysisService:
    """Facade over the stock-analysis pipeline.

    The service is constructed once (typically at app start) with an
    injected provider and strategy pipeline, and is then safe to share
    across requests: it holds no mutable state.

    Args:
        provider: the market-data gateway to fetch bars and quotes from.
        signal_engine: the strategy pipeline; defaults to the standard
            three strategies from the crude bot.
        breadth_thresholds: optional custom breadth health thresholds.
        channel_window: number of trailing closes the channel fits;
            defaults to 200 like the crude bot.
        stress_loader: optional zero-arg callable returning macro
            component z-scores; used by :meth:`global_stress` when no
            explicit components are passed (e.g. by the dashboard).
    """

    def __init__(
        self,
        provider: MarketDataProvider,
        signal_engine: SignalEngine | None = None,
        breadth_thresholds: BreadthThresholds | None = None,
        channel_window: int = DEFAULT_WINDOW,
        stress_loader: Callable[[], dict[str, float]] | None = None,
    ) -> None:
        """Store collaborators and build default calculators.

        Args:
            provider: the market-data gateway.
            signal_engine: optional strategy pipeline override.
            breadth_thresholds: optional breadth threshold override.
            channel_window: trailing-close window for the channel fit.
            stress_loader: optional macro component z-score source.
        """
        self._provider = provider
        self._engine = signal_engine or SignalEngine()
        self._breadth = MarketBreadthCalculator(breadth_thresholds)
        self._stress = StressCalculator()
        self._channel_window = channel_window
        self._stress_loader = stress_loader

    def analyze_symbol(self, symbol: str, stress: float = 0.0) -> SymbolAnalysis:
        """Run the full pipeline for one symbol.

        Fetches history and a quote, fits the regression channel, computes
        the z-score and crossover flag, then asks the signal engine for a
        signal.

        Args:
            symbol: the ticker to analyse.
            stress: the current macro-stress score; momentum strategies
                read it to stay flat in stressed markets.

        Returns:
            A :class:`SymbolAnalysis
            <analyzer.stocks.models.SymbolAnalysis>`.  ``channel``,
            ``z_score``, ``mid_band``, ``prev_mid_band`` and ``signal``
            are ``None`` when the provider returned fewer than two bars.

        Raises:
            ProviderError: when the provider cannot deliver data for the
                symbol.
        """
        bars = self._provider.get_history(symbol, days=self._channel_window)
        quote = self._provider.get_quotes([symbol])[symbol]
        closes = [b.close for b in bars]
        price = quote.last_price or (closes[-1] if closes else 0.0)
        last_close = quote.previous_close or (closes[-1] if closes else 0.0)

        channel = fit_channel(closes, window=self._channel_window)
        if channel is None:
            return SymbolAnalysis(
                symbol=symbol,
                price=price,
                last_close=last_close,
                channel=None,
                z_score=None,
                mid_band=None,
                prev_mid_band=None,
                avg_volume=mean_of_last([b.volume for b in bars], VOLUME_WINDOW),
                crossover=False,
            )

        n = len(closes)
        mid_band = channel.mid_band(n)
        prev_mid_band = channel.mid_band(n - 1)
        z = z_score(price, mid_band, channel.std)
        crossover = last_close <= prev_mid_band and price > mid_band

        signal = self._engine.evaluate(
            SignalContext(
                z_score=z,
                crossover=crossover,
                stress=stress,
                price=price,
                last_close=last_close,
            )
        )
        return SymbolAnalysis(
            symbol=symbol,
            price=price,
            last_close=last_close,
            channel=channel,
            z_score=z,
            mid_band=mid_band,
            prev_mid_band=prev_mid_band,
            avg_volume=mean_of_last([b.volume for b in bars], VOLUME_WINDOW),
            crossover=crossover,
            signal=signal,
        )

    def analyze_many(self, symbols: list[str], stress: float = 0.0) -> list[SymbolAnalysis]:
        """Analyse several symbols, skipping unusable ones.

        Args:
            symbols: the tickers to analyse.
            stress: macro-stress score passed through to every symbol's
                evaluation.

        Returns:
            Analyses for every symbol the provider could serve; symbols
            raising :class:`ProviderError` are skipped rather than
            failing the whole scan, matching the crude bot's
            per-symbol ``try/except`` in the scanner loop.
        """
        results = []
        for symbol in symbols:
            try:
                results.append(self.analyze_symbol(symbol, stress=stress))
            except ProviderError:
                continue
        return results

    def scan(self, stress: float = 0.0) -> list[SymbolAnalysis]:
        """Analyse every symbol in the provider's universe.

        Args:
            stress: macro-stress score passed through to every symbol's
                evaluation.

        Returns:
            Analyses for all available symbols that returned usable
            data, in provider order.
        """
        return self.analyze_many(self._provider.available_symbols(), stress)

    def market_breadth(self) -> MarketBreadth:
        """Compute advances/declines across the provider's universe.

        Returns:
            A :class:`MarketBreadth
            <analyzer.stocks.models.MarketBreadth>` summary; an empty
            (all-zero) breadth when no symbol could be quoted.
        """
        symbols = self._provider.available_symbols()
        quotes = self._provider.get_quotes(symbols)
        changes = [
            (q.last_price / q.previous_close - 1) * 100
            for q in quotes.values()
            if q.previous_close > 0
        ]
        return self._breadth.calculate(changes)

    def global_stress(self, components: dict[str, float] | None = None) -> StressMetrics:
        """Blend macro component z-scores into the stress score.

        Args:
            components: per-component z-scores (``vix``, ``brent``,
                ``gold``, ``usdinr``, ``us10y``).  When omitted, the
                injected ``stress_loader`` is consulted; with neither,
                all components default to 0.0.

        Returns:
            The weighted :class:`StressMetrics
            <analyzer.stocks.models.StressMetrics>`.
        """
        if components is None:
            components = self._stress_loader() if self._stress_loader else {}
        return self._stress.calculate(components)

    @property
    def strategy_names(self) -> list[str]:
        """Return the registered strategy names in priority order.

        Returns:
            The strategy pipeline's names.
        """
        return self._engine.strategy_names

    def provider_symbols(self) -> list[str]:
        """Return the symbols the injected provider can serve.

        Returns:
            The provider's universe of ticker symbols.
        """
        return self._provider.available_symbols()

    def history_for(self, symbol: str, days: int | None = None) -> list[Bar]:
        """Return raw OHLCV bars for one symbol.

        A thin, read-only facade over the provider's history — the web
        layer uses it to draw charts without reaching into the private
        provider reference.

        Args:
            symbol: the ticker to fetch bars for.
            days: how many trailing bars to return; defaults to the
                service's channel window.

        Returns:
            Bars oldest-first; empty when the symbol has no history.

        Raises:
            ProviderError: when the provider cannot deliver data.
        """
        return self._provider.get_history(symbol, days=days or self._channel_window)


def create_analysis_service(
    provider: str = "mock",
    strategies: list[SignalStrategy] | None = None,
) -> StockAnalysisService:
    """Factory: build a :class:`StockAnalysisService` by provider name.

    Args:
        provider: ``"kite-mock"`` for the committed Kite-API-shaped mock
            files (default for the web app), ``"kite"`` for the live
            Kite Connect API (needs ``KITE_API_KEY`` and today's
            ``KITE_ACCESS_TOKEN`` in ``.env``), ``"mock"`` for the
            synthetic in-memory fake used by tests, or ``"yfinance"``
            for the real third-party adapter.
        strategies: optional strategy pipeline override.

    Returns:
        A fully wired service; when the chosen provider exposes a
        ``stress_components()`` callable it is injected as the service's
        macro-stress source.

    Raises:
        ValueError: when ``provider`` names an unknown backend.
    """
    market_provider: MarketDataProvider
    if provider == "mock":
        market_provider = MockMarketDataProvider(
            symbols=["ALPHA", "BETA", "GAMMA", "DELTA", "EPSILON"]
        )
    elif provider == "kite-mock":
        from analyzer.stocks.providers import KiteMockProvider  # noqa: PLC0415

        market_provider = KiteMockProvider()
    elif provider == "kite":
        from analyzer.stocks.auth import load_kite_api_session  # noqa: PLC0415
        from analyzer.stocks.providers import KiteProvider  # noqa: PLC0415

        api_key, access_token = load_kite_api_session()
        market_provider = KiteProvider(api_key, access_token)
    elif provider == "yfinance":
        from analyzer.stocks.providers import YFinanceProvider  # noqa: PLC0415

        market_provider = YFinanceProvider()
    else:
        raise ValueError(
            f"unknown provider {provider!r}; expected "
            "'kite-mock', 'kite', 'mock' or 'yfinance'"
        )

    stress_loader = getattr(market_provider, "stress_components", None)
    engine = SignalEngine(strategies) if strategies else SignalEngine()
    return StockAnalysisService(
        market_provider, signal_engine=engine, stress_loader=stress_loader
    )
