"""Unit tests for the signal strategies and the engine's priority order."""

from __future__ import annotations

from analyzer.stocks.signals import (
    MomentumBreakoutStrategy,
    SignalContext,
    SignalEngine,
    SniperPanicStrategy,
    SniperPivotStrategy,
)


def make_ctx(
    z: float = 0.0,
    crossover: bool = False,
    stress: float = 0.0,
    price: float = 100.0,
    last_close: float = 100.0,
) -> SignalContext:
    """Build a SignalContext with sensible defaults for tests."""
    return SignalContext(
        z_score=z, crossover=crossover, stress=stress, price=price, last_close=last_close
    )


class TestSniperPivotStrategy:
    """SNIPER_PIVOT: deep oversold with same-day recovery."""

    def test_fires_on_deep_oversold_recovery(self) -> None:
        signal = SniperPivotStrategy().evaluate(make_ctx(z=-1.6, price=98.0, last_close=95.0))
        assert signal is not None
        assert signal.name == "SNIPER_PIVOT"
        assert signal.reason == "V_REVERSAL"

    def test_does_not_fire_when_price_below_last_close(self) -> None:
        signal = SniperPivotStrategy().evaluate(make_ctx(z=-2.0, price=94.0, last_close=95.0))
        assert signal is None

    def test_does_not_fire_when_oversold_but_shallow(self) -> None:
        signal = SniperPivotStrategy().evaluate(make_ctx(z=-1.4, price=98.0, last_close=95.0))
        assert signal is None


class TestSniperPanicStrategy:
    """SNIPER: oversold without recovery requirement."""

    def test_fires_below_panic_threshold(self) -> None:
        signal = SniperPanicStrategy().evaluate(make_ctx(z=-1.2))
        assert signal is not None
        assert signal.name == "SNIPER"
        assert signal.reason == "PANIC"

    def test_does_not_fire_above_threshold(self) -> None:
        assert SniperPanicStrategy().evaluate(make_ctx(z=-1.05)) is None


class TestMomentumBreakoutStrategy:
    """MOMENTUM: calm-market midline breakout."""

    def test_fires_on_crossover_in_band_and_calm(self) -> None:
        ctx = make_ctx(z=0.4, crossover=True, stress=0.5)
        signal = MomentumBreakoutStrategy().evaluate(ctx)
        assert signal is not None
        assert signal.name == "MOMENTUM"
        assert signal.reason == "LRC_BO"

    def test_blocked_when_stressed(self) -> None:
        assert MomentumBreakoutStrategy().evaluate(make_ctx(z=0.4, crossover=True, stress=1.6)) is None

    def test_blocked_without_crossover(self) -> None:
        assert MomentumBreakoutStrategy().evaluate(make_ctx(z=0.4, crossover=False)) is None

    def test_blocked_outside_z_band(self) -> None:
        assert MomentumBreakoutStrategy().evaluate(make_ctx(z=1.2, crossover=True)) is None
        assert MomentumBreakoutStrategy().evaluate(make_ctx(z=0.0, crossover=True)) is None


class TestSignalEngine:
    """Engine: first registered strategy to fire wins."""

    def test_default_priority_pivot_before_panic(self) -> None:
        engine = SignalEngine()
        signal = engine.evaluate(make_ctx(z=-2.0, price=98.0, last_close=95.0))
        assert signal is not None
        assert signal.name == "SNIPER_PIVOT"

    def test_panic_when_no_recovery(self) -> None:
        engine = SignalEngine()
        signal = engine.evaluate(make_ctx(z=-2.0, price=94.0, last_close=95.0))
        assert signal is not None
        assert signal.name == "SNIPER"

    def test_no_signal_when_nothing_fires(self) -> None:
        assert SignalEngine().evaluate(make_ctx(z=0.0)) is None

    def test_strategy_names_reflect_priority(self) -> None:
        assert SignalEngine().strategy_names == ["SNIPER_PIVOT", "SNIPER", "MOMENTUM"]
