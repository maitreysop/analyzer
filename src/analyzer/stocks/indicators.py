"""Pure-standard-library statistical indicators.

The crude bot computed its regression channel with ``scipy.stats.linregress``
and ``numpy``; this module reproduces those numbers with plain arithmetic so
the analyzer keeps its dependency footprint to ``flask`` alone.  Every
function here is a pure function of its inputs — no I/O, no globals, no
clock — which makes the module trivially testable (see
``tests/test_indicators.py``).

Public API:
    fit_channel: ordinary least squares over a window of closes.
    z_score: distance of a price from a midline in residual sigmas.
    mean / mean_of_last: small averaging helpers.
"""

from __future__ import annotations

from analyzer.stocks.models import Channel

#: Floor for the channel standard deviation, as a fraction of the last
#: close.  Mirrors the crude bot's ``max(residuals_std, close * 0.002)``.
STD_FLOOR_FRACTION = 0.002

#: Default number of trailing closes fitted by :func:`fit_channel`.
DEFAULT_WINDOW = 200


def mean(values: list[float]) -> float:
    """Return the arithmetic mean of ``values``.

    Args:
        values: the numbers to average.

    Returns:
        The mean, or ``0.0`` for an empty list.

    Examples:
        >>> mean([2.0, 4.0])
        3.0
    """
    if not values:
        return 0.0
    return sum(values) / len(values)


def mean_of_last(values: list[float], window: int) -> float:
    """Return the mean of the final ``window`` items of ``values``.

    Args:
        values: the series to sample from.
        window: how many trailing items to average.

    Returns:
        The mean of the trailing window, or ``0.0`` when either input is
        empty.
    """
    if not values or window <= 0:
        return 0.0
    return mean(values[-window:])


def fit_channel(
    closes: list[float],
    window: int = DEFAULT_WINDOW,
    std_floor_fraction: float = STD_FLOOR_FRACTION,
) -> Channel | None:
    """Fit a linear-regression channel over trailing closes.

    Fits ``close ~ slope * x + intercept`` over the last ``window`` closes
    by ordinary least squares, then computes the residual standard
    deviation.  ``Channel.mid_band(n)`` projects the fit onto the bar
    *after* the last fitted one (i.e. "today"), and ``mid_band(n - 1)``
    onto "yesterday".

    Args:
        closes: closing prices, oldest first.  Must contain at least two
            distinct-x points for a fit.
        window: number of trailing closes to fit; defaults to 200 like
            the crude bot.
        std_floor_fraction: minimum standard deviation as a fraction of
            the last close; prevents flat series from producing huge
            z-scores.

    Returns:
        The fitted :class:`Channel <analyzer.stocks.models.Channel>`, or
        ``None`` when fewer than two closes are supplied.

    Examples:
        >>> ch = fit_channel([1.0, 2.0, 3.0, 4.0])
        >>> round(ch.slope, 6)
        1.0
        >>> round(ch.mid_band(4), 6)
        5.0
    """
    if len(closes) < 2:
        return None

    sample = closes[-window:]
    n = len(sample)
    xs = range(n)

    mean_x = (n - 1) / 2  # mean of range(n)
    mean_y = mean(sample)

    # OLS slope = cov(x, y) / var(x); for x = 0..n-1 var(x) has a closed form.
    cov_xy = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, sample))
    var_x = n * (n * n - 1) / 12
    slope = cov_xy / var_x if var_x else 0.0
    intercept = mean_y - slope * mean_x

    residuals = [y - (slope * x + intercept) for x, y in zip(xs, sample)]
    std = (sum(r * r for r in residuals) / n) ** 0.5
    std = max(std, mean_y * std_floor_fraction, 1e-9)

    return Channel(slope=slope, intercept=intercept, std=std)


def z_score(price: float, midline: float, std: float) -> float:
    """Return the signed distance of ``price`` from ``midline`` in sigmas.

    Args:
        price: the price to score.
        midline: the reference line (typically the channel mid band).
        std: the residual standard deviation; must be positive.

    Returns:
        ``(price - midline) / std``.

    Raises:
        ValueError: if ``std`` is not positive.

    Examples:
        >>> round(z_score(90.0, 100.0, 10.0), 6)
        -1.0
    """
    if std <= 0:
        raise ValueError("std must be positive")
    return (price - midline) / std
