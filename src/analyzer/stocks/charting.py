"""Server-rendered SVG charts — no JavaScript, no CDN, no build step.

The dashboard needs candlesticks with the regression-channel overlay.
Instead of pulling in a JS charting library (network dependency, build
tooling), this module renders plain inline SVG on the server: the page
works offline, prints well, and stays a pure-Python concern that is
trivially testable (``tests/test_charting.py`` asserts on SVG structure).

Public API:
    candlestick_chart: candles + channel bands + price axis.
    z_gauge: a horizontal z-score gauge showing where price sits.
"""

from __future__ import annotations

from analyzer.stocks.models import Bar, Channel

#: Displayed candles (the chart shows the most recent slice).
DEFAULT_BARS_SHOWN = 120

#: Channel band half-width, in sigmas.
BAND_SIGMAS = 2.0

#: Colours (dark-theme friendly).
_UP = "#26a69a"
_DOWN = "#ef5350"
_MID = "#42a5f5"
_BAND = "#78909c"
_GRID = "#37474f"
_TEXT = "#b0bec5"

#: Fixed geometry.
WIDTH = 900
HEIGHT = 360
MARGIN_LEFT = 8
MARGIN_RIGHT = 62  # room for price labels
MARGIN_TOP = 10
MARGIN_BOTTOM = 26  # room for date labels


def _scale(value: float, lo: float, hi: float, px_lo: float, px_hi: float) -> float:
    """Map ``value`` from data range ``[lo, hi]`` to pixel range.

    Args:
        value: the data value to project.
        lo: minimum of the data range.
        hi: maximum of the data range.
        px_lo: pixel coordinate for ``lo``.
        px_hi: pixel coordinate for ``hi``.

    Returns:
        The projected pixel coordinate (inverted vertically for SVG).
    """
    if hi <= lo:
        return (px_lo + px_hi) / 2
    frac = (value - lo) / (hi - lo)
    return px_hi - frac * (px_hi - px_lo)


def candlestick_chart(
    bars: list[Bar],
    channel: Channel | None,
    *,
    bars_shown: int = DEFAULT_BARS_SHOWN,
    width: int = WIDTH,
    height: int = HEIGHT,
) -> str:
    """Render candles with the fitted regression channel as inline SVG.

    Shows the most recent ``bars_shown`` candles.  When a channel is
    given, draws the mid band (solid) and the +/-2 sigma bands (dashed),
    extrapolated across the displayed window from the same absolute bar
    indices the analyzer used.

    Args:
        bars: full history, oldest first (the function slices the tail).
        channel: the fitted channel, or ``None`` to skip the overlay.
        bars_shown: how many trailing candles to display.
        width: SVG width in pixels.
        height: SVG height in pixels.

    Returns:
        An ``<svg>`` string ready to embed in HTML.
    """
    if not bars:
        return (
            f'<svg width="{width}" height="{height}" role="img" '
            'aria-label="no data"></svg>'
        )

    shown = bars[-bars_shown:]
    plot_left = MARGIN_LEFT
    plot_right = width - MARGIN_RIGHT
    plot_top = MARGIN_TOP
    plot_bottom = height - MARGIN_BOTTOM
    n_total = len(bars)
    abs_start = n_total - len(shown)  # absolute index of the first shown bar

    # y-range: candle extremes plus (when present) the band extremes.
    values = [v for b in shown for v in (b.high, b.low)]
    if channel is not None:
        for i in range(len(shown) + 1):
            mid = channel.mid_band(abs_start + i)
            values.extend([mid + BAND_SIGMAS * channel.std, mid - BAND_SIGMAS * channel.std])
    lo, hi = min(values), max(values)
    pad = (hi - lo) * 0.05 or 1.0
    lo, hi = lo - pad, hi + pad

    parts: list[str] = [
        f'<svg viewBox="0 0 {width} {height}" width="{width}" height="{height}" '
        'role="img" aria-label="candlestick chart" xmlns='
        '"http://www.w3.org/2000/svg" style="max-width:100%">'
    ]

    # horizontal gridlines + price labels (nice rounded steps)
    n_grid = 5
    for g in range(n_grid + 1):
        value = lo + (hi - lo) * g / n_grid
        y = _scale(value, lo, hi, plot_top, plot_bottom)
        parts.append(
            f'<line x1="{plot_left}" y1="{y:.1f}" x2="{plot_right}" y2="{y:.1f}" '
            f'stroke="{_GRID}" stroke-width="1"/>'
        )
        parts.append(
            f'<text x="{plot_right + 6}" y="{y + 4:.1f}" fill="{_TEXT}" '
            f'font-size="11">{value:,.0f}</text>'
        )

    # candles: one slot per bar, wick + body
    slot = (plot_right - plot_left) / len(shown)
    body_w = max(slot * 0.6, 1.5)
    for i, bar in enumerate(shown):
        cx = plot_left + slot * (i + 0.5)
        color = _UP if bar.close >= bar.open else _DOWN
        parts.append(
            f'<line x1="{cx:.1f}" y1="{_scale(bar.high, lo, hi, plot_top, plot_bottom):.1f}" '
            f'x2="{cx:.1f}" y2="{_scale(bar.low, lo, hi, plot_top, plot_bottom):.1f}" '
            f'stroke="{color}" stroke-width="1"/>'
        )
        y_open = _scale(bar.open, lo, hi, plot_top, plot_bottom)
        y_close = _scale(bar.close, lo, hi, plot_top, plot_bottom)
        top, bot = min(y_open, y_close), max(y_open, y_close)
        parts.append(
            f'<rect x="{cx - body_w / 2:.1f}" y="{top:.1f}" width="{body_w:.1f}" '
            f'height="{max(bot - top, 1.0):.1f}" fill="{color}"/>'
        )

    # channel overlay: mid band solid, +/-2 sigma dashed
    if channel is not None:
        for offset, dash in ((0.0, ""), (BAND_SIGMAS, ' stroke-dasharray="4,3"'),
                             (-BAND_SIGMAS, ' stroke-dasharray="4,3"')):
            points = " ".join(
                f"{plot_left + slot * (i + 0.5):.1f},"
                f"{_scale(channel.mid_band(abs_start + i) + offset * channel.std, lo, hi, plot_top, plot_bottom):.1f}"
                for i in range(len(shown) + 1)
            )
            stroke = _MID if offset == 0 else _BAND
            stroke_width = 2 if offset == 0 else 1
            parts.append(
                f'<polyline fill="none" stroke="{stroke}" '
                f'stroke-width="{stroke_width}"{dash} points="{points}"/>'
            )

    # first/last date labels
    parts.append(
        f'<text x="{plot_left}" y="{height - 8}" fill="{_TEXT}" font-size="11">'
        f'{shown[0].day.isoformat()}</text>'
    )
    parts.append(
        f'<text x="{plot_right - 120}" y="{height - 8}" fill="{_TEXT}" font-size="11">'
        f'{shown[-1].day.isoformat()}</text>'
    )
    parts.append("</svg>")
    return "".join(parts)


def z_gauge(z: float | None, *, width: int = 460, height: int = 46) -> str:
    """Render a horizontal z-score gauge from -3 to +3 sigmas.

    The marker shows where the current price sits relative to the channel
    midline; the SNIPER (-1.1 / -1.5) and momentum (+0.05..+0.7) zones are
    tinted so the thresholds are visible at a glance.

    Args:
        z: the z-score to mark, or ``None`` (renders an empty gauge).
        width: SVG width in pixels.
        height: SVG height in pixels.

    Returns:
        An ``<svg>`` string ready to embed in HTML.
    """
    lo, hi = -3.0, 3.0
    mid_x = width / 2
    scale = (width - 20) / (hi - lo)

    def x(value: float) -> float:
        """Project a z-score onto the gauge's x axis.

        Args:
            value: the z-score.

        Returns:
            The pixel coordinate.
        """
        return mid_x + value * scale

    parts = [
        f'<svg viewBox="0 0 {width} {height}" width="{width}" height="{height}" '
        'role="img" aria-label="z-score gauge" xmlns='
        '"http://www.w3.org/2000/svg" style="max-width:100%">',
        # tinted zones: deep oversold, oversold, momentum band
        f'<rect x="{x(-3):.0f}" y="8" width="{x(-1.5) - x(-3):.0f}" height="14" fill="{_DOWN}" opacity="0.35"/>',
        f'<rect x="{x(-1.5):.0f}" y="8" width="{x(-1.1) - x(-1.5):.0f}" height="14" fill="{_DOWN}" opacity="0.2"/>',
        f'<rect x="{x(0.05):.0f}" y="8" width="{x(0.7) - x(0.05):.0f}" height="14" fill="{_UP}" opacity="0.25"/>',
        f'<line x1="{x(lo):.0f}" y1="15" x2="{x(hi):.0f}" y2="15" stroke="{_GRID}" stroke-width="2"/>',
        f'<line x1="{mid_x:.0f}" y1="6" x2="{mid_x:.0f}" y2="24" stroke="{_TEXT}" stroke-width="2"/>',
        f'<text x="{x(-3):.0f}" y="40" fill="{_TEXT}" font-size="11">-3σ</text>',
        f'<text x="{mid_x - 10:.0f}" y="40" fill="{_TEXT}" font-size="11">0</text>',
        f'<text x="{x(3) - 22:.0f}" y="40" fill="{_TEXT}" font-size="11">+3σ</text>',
    ]
    if z is not None and lo <= z <= hi:
        color = _DOWN if z < 0 else _UP
        parts.append(
            f'<circle cx="{x(z):.1f}" cy="15" r="6" fill="{color}" stroke="#eceff1" stroke-width="2"/>'
        )
    parts.append("</svg>")
    return "".join(parts)
