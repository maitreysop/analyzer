"""Signal strategies extracted from the crude bot's scanner.

The crude program chose strategies with a long ``if/elif`` chain buried in
``job_hybrid_scanner``.  Here each rule is a :class:`SignalStrategy` object
(Strategy pattern) that can be tested, reordered and extended
independently; a :class:`SignalEngine` simply asks each registered strategy
whether it fires.  The first strategy that fires wins, preserving the crude
bot's priority order (pivot before oversold before momentum).

Public API:
    SignalContext: everything a strategy may look at.
    SignalStrategy: abstract base for one firing rule.
    SniperPivotStrategy: deep oversold *and* above yesterday's close.
    SniperPanicStrategy: deep oversold.
    MomentumBreakoutStrategy: regression-channel breakout during calm
        markets.
    SignalEngine: runs registered strategies in priority order.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

from analyzer.stocks.models import Signal

#: Deep-oversold threshold that also requires price > last close (V shape).
PIVOT_Z_THRESHOLD = -1.5

#: Generic oversold threshold for panic entries.
PANIC_Z_THRESHOLD = -1.1

#: Momentum entries are only allowed inside this z-band.
MOMENTUM_Z_MIN = 0.05
MOMENTUM_Z_MAX = 0.7

#: Momentum entries are blocked above this global stress level.
MOMENTUM_STRESS_MAX = 1.5


@dataclass(frozen=True, slots=True)
class SignalContext:
    """Everything a signal strategy is allowed to look at.

    Attributes:
        z_score: price distance from the channel midline in sigmas.
        crossover: True when price moved from at/below the previous
            midline to above the current one.
        stress: the global macro-stress score.
        price: the current (last) price.
        last_close: the previous session's close.
    """

    z_score: float
    crossover: bool
    stress: float
    price: float
    last_close: float


class SignalStrategy(ABC):
    """Base class for one signal-firing rule.

    Subclasses implement :meth:`evaluate` and return a :class:`Signal`
    when their conditions hold, or ``None`` when they do not.  The class
    docstring is reused as the strategy's ``name`` attribute so the
    engine can log which rule fired.
    """

    #: Short unique identifier, overridden by each concrete strategy.
    name: str = "strategy"

    @abstractmethod
    def evaluate(self, ctx: SignalContext) -> Signal | None:
        """Decide whether this strategy fires for ``ctx``.

        Args:
            ctx: the market snapshot to evaluate.

        Returns:
            A :class:`Signal` when the rule fires, otherwise ``None``.
        """


class SniperPivotStrategy(SignalStrategy):
    """Deep oversold with a same-day recovery above yesterday's close.

    Mirrors the crude rule ``z <= -1.5 and ltp > y_close`` ("V-reversal"):
    the stock is stretched far below its regression channel yet has
    already clawed back above the previous close, hinting at a V-shaped
    pivot rather than a falling knife.
    """

    name = "SNIPER_PIVOT"

    def evaluate(self, ctx: SignalContext) -> Signal | None:
        """Fire when ``z`` is deeply negative and price leads the close.

        Args:
            ctx: the market snapshot to evaluate.

        Returns:
            A ``SNIPER_PIVOT / V_REVERSAL`` signal, or ``None``.
        """
        if ctx.z_score <= PIVOT_Z_THRESHOLD and ctx.price > ctx.last_close:
            return Signal(self.name, "V_REVERSAL", ctx.z_score, ctx.price)
        return None


class SniperPanicStrategy(SignalStrategy):
    """Deep oversold without any recovery requirement.

    Mirrors the crude rule ``z <= -1.1``: the price is stretched more than
    1.1 sigmas below the channel midline, a candidate for a mean-reversion
    "panic" buy.
    """

    name = "SNIPER"

    def evaluate(self, ctx: SignalContext) -> Signal | None:
        """Fire when ``z`` is below the panic threshold.

        Args:
            ctx: the market snapshot to evaluate.

        Returns:
            A ``SNIPER / PANIC`` signal, or ``None``.
        """
        if ctx.z_score <= PANIC_Z_THRESHOLD:
            return Signal(self.name, "PANIC", ctx.z_score, ctx.price)
        return None


class MomentumBreakoutStrategy(SignalStrategy):
    """Regression-channel breakout during calm macro conditions.

    Mirrors the crude rule ``stress < 1.5 and crossover and
    MOM_ENTRY_Z_MIN <= z <= MOM_ENTRY_Z_MAX``: price crossed above the
    channel midline while the macro stress score is low, i.e. a fresh
    trend, not a dead-cat bounce in a stressed market.
    """

    name = "MOMENTUM"

    def evaluate(self, ctx: SignalContext) -> Signal | None:
        """Fire on a midline crossover inside the calm z-band.

        Args:
            ctx: the market snapshot to evaluate.

        Returns:
            A ``MOMENTUM / LRC_BO`` signal, or ``None``.
        """
        if (
            ctx.stress < MOMENTUM_STRESS_MAX
            and ctx.crossover
            and MOMENTUM_Z_MIN <= ctx.z_score <= MOMENTUM_Z_MAX
        ):
            return Signal(self.name, "LRC_BO", ctx.z_score, ctx.price)
        return None


class SignalEngine:
    """Runs registered strategies in priority order and returns the first hit.

    The engine owns no state; it is a tiny orchestrator around a list of
    :class:`SignalStrategy` instances.  Registration order defines
    priority, exactly like the crude bot's ``if/elif`` chain.

    Args:
        strategies: the strategies to consult, highest priority first.
            Defaults to ``[SniperPivotStrategy, SniperPanicStrategy,
            MomentumBreakoutStrategy]``.
    """

    def __init__(self, strategies: list[SignalStrategy] | None = None) -> None:
        """Store the strategy pipeline.

        Args:
            strategies: optional override of the default pipeline.
        """
        self._strategies = strategies or [
            SniperPivotStrategy(),
            SniperPanicStrategy(),
            MomentumBreakoutStrategy(),
        ]

    def evaluate(self, ctx: SignalContext) -> Signal | None:
        """Return the first signal produced by the registered strategies.

        Args:
            ctx: the market snapshot to evaluate.

        Returns:
            The first firing :class:`Signal`, or ``None`` when no
            strategy fires.
        """
        for strategy in self._strategies:
            signal = strategy.evaluate(ctx)
            if signal is not None:
                return signal
        return None

    @property
    def strategy_names(self) -> list[str]:
        """Return the names of the registered strategies in priority order.

        Returns:
            A list of strategy names.
        """
        return [s.name for s in self._strategies]
