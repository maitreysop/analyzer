"""Market-wide metrics: breadth and macro stress.

These classes extract the crude bot's ``update_sector_rankings_logic`` and
``job_update_metrics``/``background_stress_worker`` global-variable soup
into stateless calculators: callers pass in the raw numbers, the classes
return :class:`MarketBreadth <analyzer.stocks.models.MarketBreadth>` and
:class:`StressMetrics <analyzer.stocks.models.StressMetrics>` value
objects.

Public API:
    BreadthThresholds: tunable health thresholds for breadth.
    MarketBreadthCalculator: advances/declines summariser.
    STRESS_WEIGHTS: default component weights.
    StressCalculator: weighted blend of component z-scores.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from analyzer.stocks.models import MarketBreadth, StressMetrics

#: A price change inside +/- this percentage counts as "unchanged".
UNCHANGED_BAND_PCT = 0.05

#: Stress score at or above which trading is halted entirely.
HALT_THRESHOLD = 2.0

#: Stress score at or above which momentum entries are paused.
MOMENTUM_PAUSE_THRESHOLD = 1.5

#: Default blend weights for stress components (VIX, crude, gold, FX, rates).
STRESS_WEIGHTS: dict[str, float] = {
    "vix": 0.20,
    "brent": 0.15,
    "gold": 0.20,
    "usdinr": 0.25,
    "us10y": 0.20,
}


@dataclass(frozen=True, slots=True)
class BreadthThresholds:
    """Tunable health thresholds for market breadth.

    Attributes:
        min_ratio: advances must exceed declines by this ratio
            (1.05 = at least 5% more advances than declines).
        min_pct: at least this percentage of the universe must advance.
    """

    min_ratio: float = 1.05
    min_pct: float = 52.0


class MarketBreadthCalculator:
    """Summarises per-symbol percentage changes into a breadth reading.

    The calculator is stateless and immutable; thresholds are injected so
    different users can tune what "healthy" means without touching the
    logic.
    """

    def __init__(self, thresholds: BreadthThresholds | None = None) -> None:
        """Store the health thresholds.

        Args:
            thresholds: custom thresholds; defaults to
                :class:`BreadthThresholds` defaults.
        """
        self._thresholds = thresholds or BreadthThresholds()

    def calculate(self, changes_pct: list[float]) -> MarketBreadth:
        """Classify every change and roll it up into breadth.

        Args:
            changes_pct: one percentage change per symbol (positive when
                the symbol is up versus its previous close).

        Returns:
            A :class:`MarketBreadth` summary.  ``is_healthy`` requires
            advances to dominate *and* both thresholds to pass.
        """
        advances = declines = unchanged = 0
        for change in changes_pct:
            if change > UNCHANGED_BAND_PCT:
                advances += 1
            elif change < -UNCHANGED_BAND_PCT:
                declines += 1
            else:
                unchanged += 1

        total = advances + declines + unchanged
        if total == 0:
            return MarketBreadth()

        ratio = round(advances / max(declines, 1), 2)
        pct = round(advances / total * 100, 2)
        is_healthy = bool(
            advances > declines
            and ratio >= self._thresholds.min_ratio
            and pct >= self._thresholds.min_pct
        )
        return MarketBreadth(
            advances=advances,
            declines=declines,
            unchanged=unchanged,
            ratio=ratio,
            pct=pct,
            is_healthy=is_healthy,
        )


class StressCalculator:
    """Blends component z-scores into one weighted macro-stress score.

    The crude bot mixed VIX, crude oil, gold, USD/INR and US 10Y z-scores
    inside a background thread that mutated globals.  Here the blend is a
    pure, injectable calculation; fetching the z-scores is somebody
    else's job (a :class:`~analyzer.stocks.providers.MarketDataProvider`).

    Args:
        weights: mapping from component name to weight.  Unknown
            components are ignored; missing ones contribute 0.0.
    """

    def __init__(self, weights: dict[str, float] | None = None) -> None:
        """Store the component weights.

        Args:
            weights: optional override of :data:`STRESS_WEIGHTS`.
        """
        self._weights = weights or dict(STRESS_WEIGHTS)

    def calculate(self, components: dict[str, float]) -> StressMetrics:
        """Blend the component z-scores into a stress reading.

        Args:
            components: per-component z-scores, e.g.
                ``{"vix": 1.2, "brent": -0.4}``.

        Returns:
            A :class:`StressMetrics` with the weighted score and the
            derived ``is_halted`` / ``pauses_momentum`` flags.
        """
        score = sum(
            self._weights.get(name, 0.0) * value
            for name, value in components.items()
        )
        return StressMetrics(
            score=round(score, 4),
            components=dict(components),
            is_halted=score >= HALT_THRESHOLD,
            pauses_momentum=score >= MOMENTUM_PAUSE_THRESHOLD,
        )
