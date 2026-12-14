"""Unit tests for market breadth and macro stress calculations."""

from __future__ import annotations

import pytest

from analyzer.stocks.market import BreadthThresholds, MarketBreadthCalculator, StressCalculator


class TestMarketBreadthCalculator:
    """MarketBreadthCalculator: classify changes and roll up health."""

    def test_classifies_advances_declines_unchanged(self) -> None:
        breadth = MarketBreadthCalculator().calculate([1.0, -1.0, 0.0, 0.04, -0.04, 2.0, -2.0])
        assert breadth.advances == 2
        assert breadth.declines == 2
        assert breadth.unchanged == 3
        assert breadth.ratio == 1.0
        assert breadth.pct == pytest.approx(28.57, abs=0.01)
        assert breadth.is_healthy is False

    def test_healthy_when_thresholds_pass(self) -> None:
        changes = [1.0] * 60 + [-1.0] * 30  # 2:1 advance/decline, 66.7% advancers
        breadth = MarketBreadthCalculator().calculate(changes)
        assert breadth.ratio == 2.0
        assert breadth.is_healthy is True

    def test_unhealthy_when_ratio_too_low(self) -> None:
        changes = [1.0] * 52 + [-1.0] * 48  # 52% advancers but ratio only ~1.08... still > 1.05?
        # 52 / 48 = 1.083 > 1.05, so use a stricter threshold instead.
        strict = MarketBreadthCalculator(BreadthThresholds(min_ratio=1.2))
        assert strict.calculate(changes).is_healthy is False

    def test_unhealthy_when_advances_do_not_dominate(self) -> None:
        changes = [1.0] * 40 + [-1.0] * 55
        breadth = MarketBreadthCalculator().calculate(changes)
        assert breadth.is_healthy is False

    def test_empty_input_gives_zero_breadth(self) -> None:
        breadth = MarketBreadthCalculator().calculate([])
        assert breadth.advances == breadth.declines == breadth.unchanged == 0
        assert breadth.is_healthy is False


class TestStressCalculator:
    """StressCalculator: weighted blend with halt/pause flags."""

    def test_blends_components_with_default_weights(self) -> None:
        metrics = StressCalculator().calculate({"vix": 1.0, "usdinr": 2.0})
        assert metrics.score == pytest.approx(1.0 * 0.20 + 2.0 * 0.25)

    def test_unknown_components_are_ignored(self) -> None:
        metrics = StressCalculator().calculate({"mystery": 10.0, "vix": 1.0})
        assert metrics.score == pytest.approx(0.20)

    def test_missing_components_contribute_zero(self) -> None:
        assert StressCalculator().calculate({}).score == 0.0

    def test_halt_and_pause_flags(self) -> None:
        # usdinr weight 0.25 -> z of 10 gives score 2.5 (halt) and pause.
        metrics = StressCalculator().calculate({"usdinr": 10.0})
        assert metrics.is_halted is True
        assert metrics.pauses_momentum is True

    def test_pause_without_halt(self) -> None:
        # vix weight 0.20 -> z of 8 gives score 1.6: paused, not halted.
        metrics = StressCalculator().calculate({"vix": 8.0})
        assert metrics.is_halted is False
        assert metrics.pauses_momentum is True
