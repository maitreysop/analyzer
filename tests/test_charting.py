"""Tests for the server-rendered SVG charting helpers.

The charts are pure functions from data to SVG strings — no browser,
no JavaScript — so these tests assert on the SVG *structure*: candle
counts, channel overlays, band dashes and degenerate inputs.
"""

from __future__ import annotations

from datetime import date, timedelta

from analyzer.stocks.charting import candlestick_chart, z_gauge
from analyzer.stocks.indicators import fit_channel
from analyzer.stocks.models import Bar

N_BARS = 60
BASE = 100.0


def make_bars(count: int = N_BARS, base: float = BASE) -> list[Bar]:
    """Build ``count`` bars climbing 1.0/bar from ``base``."""
    today = date.today()
    return [
        Bar(
            day=today - timedelta(days=count - i),
            open=base + i - 0.4,
            high=base + i + 0.6,
            low=base + i - 0.8,
            close=base + float(i),
            volume=1_000.0,
        )
        for i in range(count)
    ]


class TestCandlestickChart:
    """Structural checks on ``candlestick_chart`` output."""

    def test_is_svg_document(self) -> None:
        svg = candlestick_chart(make_bars(), None)
        assert svg.startswith("<svg")
        assert svg.rstrip().endswith("</svg>")

    def test_one_wick_and_body_per_candle(self) -> None:
        bars = make_bars()
        svg = candlestick_chart(bars, None, bars_shown=30)
        # wick lines are the only <line> elements stroked in candle colours
        wicks = sum(
            1
            for chunk in svg.split("<line ")
            if chunk[:1] == "x" and ("#26a69a" in chunk[:120] or "#ef5350" in chunk[:120])
        )
        assert wicks == 30, "one coloured wick line per shown candle"
        assert svg.count("<rect ") == 30, "one body rect per shown candle"

    def test_bars_shown_limits_output(self) -> None:
        bars = make_bars()
        full = candlestick_chart(bars, None, bars_shown=len(bars))
        trimmed = candlestick_chart(bars, None, bars_shown=10)
        assert full.count("<rect ") == len(bars)
        assert trimmed.count("<rect ") == 10
        assert len(trimmed) < len(full)

    def test_up_and_down_candles_use_distinct_colours(self) -> None:
        bars = make_bars()
        bars[5] = Bar(
            day=bars[5].day,
            open=bars[5].open + 2.0,
            high=bars[5].high + 2.0,
            low=bars[5].low,
            close=bars[5].close - 1.0,  # down candle
            volume=1_000.0,
        )
        svg = candlestick_chart(bars, None)
        assert "#26a69a" in svg, "up colour present"
        assert "#ef5350" in svg, "down colour present"

    def test_channel_overlays_mid_and_two_dashed_bands(self) -> None:
        bars = make_bars()
        channel = fit_channel([b.close for b in bars])
        assert channel is not None
        svg = candlestick_chart(bars, channel)
        assert svg.count("<polyline ") == 3, "mid band + 2 sigma bands"
        assert svg.count('stroke-dasharray="4,3"') == 2, "both bands dashed"

    def test_empty_bars_produce_valid_empty_svg(self) -> None:
        svg = candlestick_chart([], None)
        assert svg.startswith("<svg")
        assert svg.rstrip().endswith("</svg>")
        assert "<rect " not in svg

    def test_no_channel_skips_polylines(self) -> None:
        svg = candlestick_chart(make_bars(), None)
        assert "<polyline " not in svg


class TestZGauge:
    """Structural checks on the z-score gauge."""

    def test_is_svg_document(self) -> None:
        svg = z_gauge(-1.8)
        assert svg.startswith("<svg")
        assert svg.rstrip().endswith("</svg>")

    def test_zone_rects_present(self) -> None:
        svg = z_gauge(0.0)
        assert svg.count("<rect ") >= 3, "sniper / caution / momentum zones"

    def test_negative_z_tints_left_zone(self) -> None:
        deep = z_gauge(-2.0)
        shallow = z_gauge(-1.0)
        assert deep.count("#ef5350") > shallow.count("#ef5350") or (
            'opacity="0.35"' in deep
        )

    def test_positive_z_tints_momentum_zone(self) -> None:
        svg = z_gauge(0.4)
        assert "#26a69a" in svg, "momentum zone colour present"
