"""Immutable value objects for the stock analysis domain.

This module holds the data model shared by every other module in
:mod:`analyzer.stocks`.  Types here are plain :class:`dataclasses <dataclasses>`
so they are cheap to construct, trivial to serialise to JSON, and carry no
behaviour — behaviour lives in :mod:`analyzer.indicators`,
:mod:`analyzer.signals`, :mod:`analyzer.market` and
:mod:`analyzer.service`.

Classes:
    Bar: one OHLCV candle for a single trading day.
    Quote: the latest price snapshot for a symbol.
    Channel: a fitted linear-regression channel over closing prices.
    Signal: a named, reasoned trading signal produced by a strategy.
    SymbolAnalysis: the full analysis result for one symbol.
    MarketBreadth: advances/declines summary across a universe of symbols.
    StressMetrics: weighted macro-stress score with its components.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date


@dataclass(frozen=True, slots=True)
class Bar:
    """A single daily OHLCV candle.

    Attributes:
        day: the trading date the candle belongs to.
        open: opening price.
        high: highest traded price.
        low: lowest traded price.
        close: closing price.
        volume: number of shares traded.
    """

    day: date
    open: float
    high: float
    low: float
    close: float
    volume: float


@dataclass(frozen=True, slots=True)
class Quote:
    """The latest price snapshot for a symbol.

    Attributes:
        symbol: ticker symbol this quote belongs to.
        last_price: the last traded price (0.0 when unknown).
        previous_close: the previous session's closing price (0.0 when
            unknown).
    """

    symbol: str
    last_price: float
    previous_close: float


@dataclass(frozen=True, slots=True)
class Channel:
    """A linear-regression channel fitted over closing prices.

    The mid band is ``slope * x + intercept`` where ``x`` is the zero-based
    position of the bar in the fitted window.  ``std`` is the standard
    deviation of the residuals around that line, floored so that ultra-flat
    series cannot produce absurdly large z-scores.

    Attributes:
        slope: price change per bar of the fitted line.
        intercept: fitted line value at ``x == 0``.
        std: residual standard deviation (always > 0).
        upper_band: mid band evaluated at the next bar (``x == n``).
        lower_band: not part of the fit; kept for API symmetry.
    """

    slope: float
    intercept: float
    std: float

    def mid_band(self, x: int) -> float:
        """Return the mid-band value at position ``x``.

        Args:
            x: zero-based bar index (``n`` means "today's" projected
                midline, ``n - 1`` yesterday's).

        Returns:
            The mid-band price at position ``x``.
        """
        return self.slope * x + self.intercept


@dataclass(frozen=True, slots=True)
class Signal:
    """A trading signal produced by a strategy.

    Attributes:
        name: short strategy identifier, e.g. ``"SNIPER"``.
        reason: human-readable trigger, e.g. ``"PANIC"`` or ``"LRC_BO"``.
        z_score: the z-score of the current price versus the channel
            midline at the time the signal fired.
        price: the price the signal was evaluated at.
    """

    name: str
    reason: str
    z_score: float
    price: float

    def as_dict(self) -> dict[str, float | str]:
        """Return a JSON-serialisable view of the signal.

        Returns:
            A dict with ``name``, ``reason``, ``z_score`` and ``price``.
        """
        return {
            "name": self.name,
            "reason": self.reason,
            "z_score": round(self.z_score, 4),
            "price": round(self.price, 2),
        }


@dataclass(frozen=True, slots=True)
class SymbolAnalysis:
    """The complete analysis result for one symbol.

    Attributes:
        symbol: the analysed ticker.
        price: the latest price used for the analysis.
        last_close: the previous session's close.
        channel: the fitted regression channel (``None`` when there is
            not enough history).
        z_score: distance of ``price`` from the current midline in units
            of channel standard deviations (``None`` without a channel).
        mid_band: the channel midline projected onto "today"
            (``None`` without a channel).
        prev_mid_band: the channel midline evaluated at "yesterday"
            (``None`` without a channel).
        avg_volume: mean volume over the recent window.
        crossover: True when price crossed from below the previous
            midline to above the current one.
        signal: the firing strategy's signal, or ``None``.
    """

    symbol: str
    price: float
    last_close: float
    channel: Channel | None
    z_score: float | None
    mid_band: float | None
    prev_mid_band: float | None
    avg_volume: float
    crossover: bool
    signal: Signal | None = None

    def as_dict(self) -> dict[str, object]:
        """Return a JSON-serialisable view of the analysis.

        Returns:
            A dict suitable for a Flask JSON response.
        """
        return {
            "symbol": self.symbol,
            "price": round(self.price, 2),
            "last_close": round(self.last_close, 2),
            "channel": (
                {
                    "slope": round(self.channel.slope, 6),
                    "intercept": round(self.channel.intercept, 6),
                    "std": round(self.channel.std, 6),
                }
                if self.channel is not None
                else None
            ),
            "z_score": round(self.z_score, 4) if self.z_score is not None else None,
            "mid_band": round(self.mid_band, 2) if self.mid_band is not None else None,
            "prev_mid_band": (
                round(self.prev_mid_band, 2) if self.prev_mid_band is not None else None
            ),
            "avg_volume": round(self.avg_volume, 2),
            "crossover": self.crossover,
            "signal": self.signal.as_dict() if self.signal else None,
        }


@dataclass(frozen=True, slots=True)
class MarketBreadth:
    """Advances/declines summary across a universe of symbols.

    Attributes:
        advances: symbols up more than +0.05%.
        declines: symbols down more than -0.05%.
        unchanged: symbols within the +/-0.05% dead zone.
        ratio: advances divided by declines (floored at 1 decline).
        pct: percentage of symbols that advanced.
        is_healthy: True when breadth passes the configured health
            thresholds (advances dominate, ratio and pct are high
            enough to allow entries).
    """

    advances: int = 0
    declines: int = 0
    unchanged: int = 0
    ratio: float = 0.0
    pct: float = 0.0
    is_healthy: bool = False

    def as_dict(self) -> dict[str, float | int | bool]:
        """Return a JSON-serialisable view of the breadth summary.

        Returns:
            A dict with every attribute of this dataclass.
        """
        return {
            "advances": self.advances,
            "declines": self.declines,
            "unchanged": self.unchanged,
            "ratio": self.ratio,
            "pct": self.pct,
            "is_healthy": self.is_healthy,
        }


@dataclass(frozen=True, slots=True)
class StressMetrics:
    """A weighted macro-stress score with its per-component contributions.

    Attributes:
        score: the blended stress value (roughly -2..+4; >= 2.0 is
            considered halt-worthy by consumers).
        components: per-component z-scores, e.g.
            ``{"brent": 0.4, "vix": 1.2, ...}``.
        is_halted: True when ``score`` reaches the halt threshold (2.0).
        pauses_momentum: True when ``score`` is high enough to pause
            momentum entries (>= 1.5).
    """

    score: float = 0.0
    components: dict[str, float] = field(default_factory=dict)
    is_halted: bool = False
    pauses_momentum: bool = False

    def as_dict(self) -> dict[str, object]:
        """Return a JSON-serialisable view of the stress metrics.

        Returns:
            A dict with ``score``, ``components``, ``is_halted`` and
            ``pauses_momentum``.
        """
        return {
            "score": round(self.score, 4),
            "components": {k: round(v, 4) for k, v in self.components.items()},
            "is_halted": self.is_halted,
            "pauses_momentum": self.pauses_momentum,
        }
