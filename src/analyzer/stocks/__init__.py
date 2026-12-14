"""Stock analysis for the analyzer app.

This subpackage integrates the analysis core of the crude NIFTY-500
trading bot (``src/analyzer/crude.txt``) as a clean, testable library:

    providers → indicators → signals → market → service → api

Only the *analysis* layer was integrated.  Order execution, broker
authentication, websocket tickers, background threads and the SQLite
persistence layer of the crude bot are deliberately out of scope — see
``docs/stock-analysis-design.md`` for the rationale and the design
patterns used at each seam.

Quick start::

    from analyzer.stocks import create_analysis_service

    service = create_analysis_service("mock")
    for analysis in service.scan():
        print(analysis.symbol, analysis.z_score, analysis.signal)
"""

from analyzer.stocks.auth import (
    KiteAuthClient,
    KiteAuthError,
    KiteCredentials,
    KiteSession,
    load_kite_credentials,
)
from analyzer.stocks.indicators import fit_channel, z_score
from analyzer.stocks.market import (
    BreadthThresholds,
    MarketBreadthCalculator,
    StressCalculator,
)
from analyzer.stocks.models import (
    Bar,
    Channel,
    MarketBreadth,
    Quote,
    Signal,
    StressMetrics,
    SymbolAnalysis,
)
from analyzer.stocks.providers import (
    KiteMockProvider,
    KiteProvider,
    MarketDataProvider,
    MockMarketDataProvider,
    ProviderError,
    YFinanceProvider,
)
from analyzer.stocks.service import StockAnalysisService, create_analysis_service
from analyzer.stocks.signals import (
    MomentumBreakoutStrategy,
    SignalContext,
    SignalEngine,
    SignalStrategy,
    SniperPanicStrategy,
    SniperPivotStrategy,
)

__all__ = [
    "Bar",
    "BreadthThresholds",
    "Channel",
    "KiteAuthClient",
    "KiteAuthError",
    "KiteCredentials",
    "KiteSession",
    "KiteMockProvider",
    "KiteProvider",
    "MarketBreadth",
    "MarketBreadthCalculator",
    "MarketDataProvider",
    "MockMarketDataProvider",
    "MomentumBreakoutStrategy",
    "ProviderError",
    "Quote",
    "Signal",
    "SignalContext",
    "SignalEngine",
    "SignalStrategy",
    "SniperPanicStrategy",
    "SniperPivotStrategy",
    "StockAnalysisService",
    "StressCalculator",
    "StressMetrics",
    "SymbolAnalysis",
    "YFinanceProvider",
    "create_analysis_service",
    "fit_channel",
    "z_score",
]
