"""Generate deterministic, Kite-API-shaped mock data for the dashboard.

Run from the repo root::

    uv run python scripts/generate_mock_kite_data.py

Writes three files into ``src/analyzer/stocks/mock_data/`` that mirror the
real Kite Connect REST payloads:

* ``kite_historical.json`` — ``GET /instruments/historical/{token}/{interval}``
  shape: ``{"data": {"candles": [["<ISO ts>", o, h, l, c, v], ...]}}``,
  keyed by exchange symbol (``"NSE:RELIANCE"``).
* ``kite_quotes.json`` — ``GET /quote?i=NSE:RELIANCE`` shape:
  ``{"data": {"NSE:RELIANCE": {"last_price": ..., "ohlc": {...}}}}``.
* ``kite_macro.json`` — stress component z-scores (vix, brent, gold,
  usdinr, us10y) as the crude bot's macro worker would have produced.

Each scripted symbol ends in a state that exercises exactly one analysis
outcome, so the dashboard shows all three signals at once:

    RELIANCE  -> MOMENTUM (midline crossover, z ~ +0.35)
    TCS       -> SNIPER_PIVOT (z ~ -1.8, price above last close)
    INFY      -> SNIPER (z ~ -1.5, price below last close)
    HDFCBANK  -> no signal (neutral, z ~ 0)
    SBIN      -> no signal (mild decline)
    ITC       -> uptrend, breadth variety

Prices are tuned with the analyzer's own channel fit so the intended
z-scores are exact regardless of the random noise.
"""

from __future__ import annotations

import json
import math
import random
from datetime import date, timedelta
from pathlib import Path

from analyzer.stocks.indicators import fit_channel

OUT_DIR = Path(__file__).resolve().parents[1] / "src" / "analyzer" / "stocks" / "mock_data"
N_DAYS = 260
END_DATE = date.today()

# symbol -> (base_price, daily_slope, noise, target_z, prev_close_offset_sigmas)
SCRIPTS: dict[str, dict[str, float]] = {
    "RELIANCE": {"base": 2400.0, "slope": 2.0, "noise": 8.0, "z": 0.35, "prev_z": 0.0},
    "TCS": {"base": 3400.0, "slope": 3.0, "noise": 10.0, "z": -1.8, "prev_z": -2.3},
    "INFY": {"base": 1500.0, "slope": 1.5, "noise": 9.0, "z": -1.5, "prev_z": -1.0},
    "HDFCBANK": {"base": 1550.0, "slope": 0.3, "noise": 6.0, "z": 0.05, "prev_z": 0.3},
    "SBIN": {"base": 600.0, "slope": -0.8, "noise": 5.0, "z": 0.03, "prev_z": 0.0},
    "ITC": {"base": 400.0, "slope": 1.2, "noise": 4.0, "z": 0.2, "prev_z": 0.0},
}

CHANNEL_WINDOW = 200  # matches the analyzer's default fit window


def make_candles(symbol: str, spec: dict[str, float], rng: random.Random) -> list[list]:
    """Build one symbol's candle rows in Kite's ``[ts, o, h, l, c, v]`` shape.

    Args:
        symbol: ticker used only to seed the RNG deterministically.
        spec: base/slope/noise parameters for the synthetic series.
        rng: the seeded random source.

    Returns:
        ``N_DAYS`` candle rows, oldest first, ending *today* (the
        provider drops that still-open candle, exactly like the real
        API would present it before market close).
    """
    rows = []
    for i in range(N_DAYS):
        day = END_DATE - timedelta(days=N_DAYS - 1 - i)
        close = spec["base"] + spec["slope"] * i + rng.uniform(-spec["noise"], spec["noise"])
        open_ = close - rng.uniform(0, spec["noise"] / 2)
        high = max(open_, close) + rng.uniform(0, spec["noise"] / 2)
        low = min(open_, close) - rng.uniform(0, spec["noise"] / 2)
        volume = int(500_000 + 400_000 * abs(spec["slope"]) + rng.randint(-50_000, 50_000))
        ts = f"{day.isoformat()}T09:15:00+0530"
        rows.append([ts, round(open_, 2), round(high, 2), round(low, 2), round(close, 2), volume])
    return rows


def tune_quote(rows: list[list], spec: dict[str, float]) -> dict:
    """Set the final candle and the quote so the target z-scores hold exactly.

    Replicates exactly what the analyzer will see: the provider drops the
    final candle dated *today*, then the service fits its channel over the
    trailing 200 of the remaining closes and projects ``mid_band(n)`` onto
    "today".  Placing ``last_price`` and the previous close at the
    requested sigma offsets from *those* midlines makes the intended
    z-scores exact.

    Args:
        rows: the candle rows built by :func:`make_candles` (mutated in
            place: the final close is aligned with the previous close).
        spec: the symbol's script including target ``z`` and ``prev_z``.

    Returns:
        A Kite ``/quote``-shaped dict for this symbol.
    """
    closes_seen = [row[4] for row in rows[:-1]]  # provider drops today's candle
    channel = fit_channel(closes_seen[-CHANNEL_WINDOW:], window=CHANNEL_WINDOW)
    assert channel is not None

    mid_today = channel.mid_band(CHANNEL_WINDOW)
    mid_yesterday = channel.mid_band(CHANNEL_WINDOW - 1)
    # Floor-round the previous close: plain rounding could nudge it a
    # fraction ABOVE the midline and silently break the crossover check.
    previous_close = math.floor((mid_yesterday + spec["prev_z"] * channel.std) * 100) / 100
    last_price = round(mid_today + spec["z"] * channel.std, 2)

    # Align the final candle with the scripted previous close for coherence.
    rows[-1][4] = previous_close
    rows[-1][3] = min(rows[-1][3], previous_close)
    rows[-1][2] = max(rows[-1][2], previous_close)

    return {
        "last_price": last_price,
        "ohlc": {
            "open": rows[-1][1],
            "high": rows[-1][2],
            "low": rows[-1][3],
            "close": previous_close,
        },
        "volume": rows[-1][5],
    }


def main() -> None:
    """Generate and write the three mock-data JSON files."""
    rng = random.Random(42)  # deterministic output, safe to commit

    historical: dict[str, dict] = {}
    quotes: dict[str, dict] = {}
    for symbol, spec in SCRIPTS.items():
        rows = make_candles(symbol, spec, rng)
        quotes[f"NSE:{symbol}"] = tune_quote(rows, spec)
        historical[f"NSE:{symbol}"] = {"candles": rows}
        print(f"{symbol}: {len(rows)} candles, last={quotes[f'NSE:{symbol}']['last_price']}")

    macro = {"vix": -0.4, "brent": 0.2, "gold": -0.1, "usdinr": 0.3, "us10y": 0.1}

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "kite_historical.json").write_text(json.dumps(historical, indent=1))
    (OUT_DIR / "kite_quotes.json").write_text(json.dumps(quotes, indent=1))
    (OUT_DIR / "kite_macro.json").write_text(json.dumps(macro, indent=1))
    print(f"\nWrote 3 files to {OUT_DIR}")


if __name__ == "__main__":
    main()
