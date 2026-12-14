"""Third-party market-data gateways.

This module isolates the "fetch data from the internet" concern behind one
abstract interface (:class:`MarketDataProvider`), an Adapter for the real
third-party API (:class:`YFinanceProvider`), and an in-memory fake for
tests and demos (:class:`MockMarketDataProvider`).

Design notes:
    * The analyzer never imports a concrete provider; it receives one
      via constructor injection (Dependency Inversion).  Swapping the
      data source — or mocking it — changes no analysis code.
    * The real provider is deliberately thin: it translates vendor
      payloads into :mod:`~analyzer.stocks.models` value objects and
      raises :class:`ProviderError` on failure.  Auth/keys are the
      caller's problem, exactly as requested.
    * ``yfinance`` is an *optional* dependency: it is imported lazily
      inside :meth:`YFinanceProvider.get_history` so tests and the mock
      never need it installed.

Public API:
    ProviderError: raised when a provider cannot deliver usable data.
    MarketDataProvider: abstract interface.
    KiteProvider: adapter over the live Kite Connect REST API.
    KiteMockProvider: file-based fake shaped like real Kite responses.
    YFinanceProvider: adapter over the Yahoo Finance API via yfinance.
    MockMarketDataProvider: deterministic, dependency-free fake.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import date, timedelta
import json
from pathlib import Path
from typing import Callable

from analyzer.stocks.models import Bar, Quote


class ProviderError(RuntimeError):
    """Raised when a provider cannot return usable market data."""


class MarketDataProvider(ABC):
    """Abstract gateway for historical bars and live-ish quotes.

    Concrete providers only translate vendor payloads into
    :class:`Bar <analyzer.stocks.models.Bar>` /
    :class:`Quote <analyzer.stocks.models.Quote>` value objects — never
    analyse, never persist.  Errors are reported by raising
    :class:`ProviderError` rather than returning sentinel values, so
    callers cannot silently analyse garbage.
    """

    @abstractmethod
    def available_symbols(self) -> list[str]:
        """Return the symbols this provider can serve.

        Returns:
            A list of ticker symbols.
        """

    @abstractmethod
    def get_history(self, symbol: str, days: int = 200) -> list[Bar]:
        """Return daily bars for ``symbol``, oldest first.

        Args:
            symbol: the ticker to fetch.
            days: how many calendar days of history to request.

        Returns:
            Up to ``days`` worth of daily bars, oldest first, with any
            still-open final candle removed by the provider.

        Raises:
            ProviderError: when the symbol is unknown or the vendor
                call fails.
        """

    @abstractmethod
    def get_quotes(self, symbols: list[str]) -> dict[str, Quote]:
        """Return latest quotes for ``symbols``.

        Args:
            symbols: the tickers to quote.

        Returns:
            A dict mapping each requested symbol to its
            :class:`Quote <analyzer.stocks.models.Quote>`.

        Raises:
            ProviderError: when the vendor call fails outright.
        """


class MockMarketDataProvider(MarketDataProvider):
    """Deterministic, dependency-free provider for tests and demos.

    The fake is configured with two callables, so tests script the exact
    market shape they need without any patching:

    * ``history_factory`` maps a symbol to a list of :class:`Bar`.
    * ``quotes_factory`` maps a symbol to a :class:`Quote`.

    Both default to synthetic series with a mild uptrend, so the provider
    works out of the box for the demo endpoints.

    Args:
        history_factory: optional callable producing bars per symbol.
        quotes_factory: optional callable producing quotes per symbol.
        symbols: optional fixed universe; defaults to the keys of the
            history factory.
    """

    def __init__(
        self,
        history_factory: Callable[[str], list[Bar]] | None = None,
        quotes_factory: Callable[[str], Quote] | None = None,
        symbols: list[str] | None = None,
    ) -> None:
        """Store the test doubles.

        Args:
            history_factory: per-symbol bar factory.
            quotes_factory: per-symbol quote factory.
            symbols: optional explicit universe.
        """
        self._history_factory = history_factory or self._default_history
        self._quotes_factory = quotes_factory or self._default_quote
        self._symbols = symbols

    @staticmethod
    def _default_history(symbol: str) -> list[Bar]:
        """Build a mild-uptrend synthetic series for ``symbol``.

        Args:
            symbol: the symbol to synthesise (used only to seed the
                starting price deterministically).

        Returns:
            220 daily bars ending yesterday.
        """
        start = 100.0 + (sum(map(ord, symbol)) % 50)
        today = date.today()
        bars = []
        for i in range(220):
            day = today - timedelta(days=220 - i)
            close = start + i * 0.5
            bars.append(
                Bar(
                    day=day,
                    open=close - 0.4,
                    high=close + 0.6,
                    low=close - 0.8,
                    close=close,
                    volume=1_000_000 + i * 100,
                )
            )
        return bars

    @staticmethod
    def _default_quote(symbol: str) -> Quote:
        """Build a synthetic at-channel quote for ``symbol``.

        Args:
            symbol: the symbol to synthesise.

        Returns:
            A quote whose last price equals the previous close, i.e. a
            neutral +0.0% day.
        """
        history_len = 220
        base = 100.0 + (sum(map(ord, symbol)) % 50)
        last_close = base + (history_len - 1) * 0.5
        return Quote(symbol=symbol, last_price=last_close, previous_close=last_close)

    def available_symbols(self) -> list[str]:
        """Return the configured universe of symbols.

        Returns:
            The explicit universe if given, otherwise the symbols the
            history factory can serve (discovered lazily, so by default
            an empty list — inject ``symbols`` or factories in tests).
        """
        return list(self._symbols) if self._symbols else []

    def get_history(self, symbol: str, days: int = 200) -> list[Bar]:
        """Return the scripted (or synthetic) bars for ``symbol``.

        Args:
            symbol: the ticker to fetch.
            days: maximum number of trailing bars to return.

        Returns:
            The bars from the history factory, truncated to ``days``
            trailing bars, oldest first.

        Raises:
            ProviderError: when the history factory raises.
        """
        try:
            bars = self._history_factory(symbol)
        except ProviderError:
            raise
        except Exception as exc:  # pragma: no cover - defensive
            raise ProviderError(f"mock history failed for {symbol!r}: {exc}") from exc
        return bars[-days:]

    def get_quotes(self, symbols: list[str]) -> dict[str, Quote]:
        """Return the scripted (or synthetic) quotes for ``symbols``.

        Args:
            symbols: the tickers to quote.

        Returns:
            A dict mapping each requested symbol to its quote.

        Raises:
            ProviderError: when the quotes factory raises.
        """
        try:
            return {s: self._quotes_factory(s) for s in symbols}
        except ProviderError:
            raise
        except Exception as exc:  # pragma: no cover - defensive
            raise ProviderError(f"mock quotes failed: {exc}") from exc


class KiteMockProvider(MarketDataProvider):
    """File-based provider serving committed, Kite-API-shaped mock data.

    The payloads in ``src/analyzer/stocks/mock_data/`` mirror the real
    Kite Connect REST responses exactly (``/quote`` and
    ``/instruments/historical`` candle arrays), so this provider doubles
    as the parser blueprint for a future real ``KiteProvider``: the only
    difference would be reading the JSON over HTTP with an access token
    instead of from disk.

    Files consumed:
        ``kite_historical.json`` — ``{"NSE:SYM": {"candles": [[ts, o, h,
            l, c, v], ...]}}`` per symbol.
        ``kite_quotes.json`` — ``{"NSE:SYM": {"last_price": ...,
            "ohlc": {"close": ...}}}`` per symbol.
        ``kite_macro.json`` — stress component z-scores
            (``vix``, ``brent``, ``gold``, ``usdinr``, ``us10y``).

    Args:
        data_dir: directory holding the mock JSON files; defaults to the
            packaged ``mock_data`` folder.

    Raises:
        ProviderError: when a data file is missing or unparseable.
    """

    def __init__(self, data_dir: Path | None = None) -> None:
        """Load the three Kite-shaped JSON payloads into memory.

        Args:
            data_dir: optional override of the packaged data directory.
        """
        self._data_dir = data_dir or Path(__file__).resolve().parent / "mock_data"
        self._historical = self._load_json("kite_historical.json")
        self._quotes = self._load_json("kite_quotes.json")
        self._macro = self._load_json("kite_macro.json")

    def _load_json(self, name: str) -> dict:
        """Read and decode one mock-data file.

        Args:
            name: file name inside the data directory.

        Returns:
            The decoded JSON object.

        Raises:
            ProviderError: when the file is missing or invalid JSON.
        """
        path = self._data_dir / name
        try:
            return json.loads(path.read_text())
        except (OSError, json.JSONDecodeError) as exc:
            raise ProviderError(f"mock data file {path} is unusable: {exc}") from exc

    def available_symbols(self) -> list[str]:
        """Return the symbols present in the mock historical data.

        Returns:
            Sorted ticker symbols (exchange prefix stripped).
        """
        return sorted(key.split(":", 1)[-1] for key in self._historical)

    def get_history(self, symbol: str, days: int = 200) -> list[Bar]:
        """Return the scripted daily bars for ``symbol``.

        Args:
            symbol: the ticker (with or without the ``NSE:`` prefix).
            days: maximum number of trailing bars to return.

        Returns:
            Completed daily bars, oldest first; a final candle dated
            today is dropped, mirroring the real provider's guard.

        Raises:
            ProviderError: when the symbol is unknown.
        """
        key = symbol if ":" in symbol else f"NSE:{symbol}"
        if key not in self._historical:
            raise ProviderError(f"no mock history for {symbol!r}")
        bars: list[Bar] = []
        for row in self._historical[key]["candles"]:
            bars.append(
                Bar(
                    day=date.fromisoformat(str(row[0])[:10]),
                    open=float(row[1]),
                    high=float(row[2]),
                    low=float(row[3]),
                    close=float(row[4]),
                    volume=float(row[5]),
                )
            )
        if bars and bars[-1].day == date.today():
            bars = bars[:-1]  # drop today's still-open candle
        return bars[-days:]

    def get_quotes(self, symbols: list[str]) -> dict[str, Quote]:
        """Return the scripted quotes for ``symbols``.

        Args:
            symbols: the tickers to quote.

        Returns:
            A dict mapping each requested symbol to its
            :class:`Quote <analyzer.stocks.models.Quote>` (previous close
            taken from the Kite ``ohlc.close`` field).

        Raises:
            ProviderError: when a symbol is unknown.
        """
        quotes: dict[str, Quote] = {}
        for symbol in symbols:
            key = symbol if ":" in symbol else f"NSE:{symbol}"
            if key not in self._quotes:
                raise ProviderError(f"no mock quote for {symbol!r}")
            payload = self._quotes[key]
            quotes[symbol] = Quote(
                symbol=symbol,
                last_price=float(payload["last_price"]),
                previous_close=float(payload.get("ohlc", {}).get("close", 0.0)),
            )
        return quotes

    def stress_components(self) -> dict[str, float]:
        """Return the scripted macro stress component z-scores.

        Returns:
            A dict such as ``{"vix": -0.4, "brent": 0.2, ...}``.
        """
        return {k: float(v) for k, v in self._macro.items()}


class YFinanceProvider(MarketDataProvider):
    """Adapter over Yahoo Finance data via the optional ``yfinance`` package.

    The provider maps vendor frames onto :class:`Bar` and
    :class:`Quote <analyzer.stocks.models.Quote>` value objects and drops
    any still-open final candle, mirroring the crude bot's "drop today's
    incomplete bar" guard.  ``yfinance`` is imported lazily so the rest
    of the app (and the test suite) runs without it.

    Raises:
        ProviderError: when ``yfinance`` is not installed, the symbol is
            unknown, or the vendor call fails.
    """

    def __init__(self) -> None:
        """Initialise the adapter (no network I/O happens here)."""
        self._module = None

    def _yf(self):  # type: ignore[no-untyped-def]
        """Import and cache the ``yfinance`` module lazily.

        Returns:
            The ``yfinance`` module.

        Raises:
            ProviderError: when the optional dependency is missing.
        """
        if self._module is None:
            try:
                import yfinance  # noqa: PLC0415 - deliberate lazy import
            except ImportError as exc:
                raise ProviderError(
                    "yfinance is not installed; run `uv add yfinance` "
                    "or use the MockMarketDataProvider"
                ) from exc
            self._module = yfinance
        return self._module

    def available_symbols(self) -> list[str]:
        """Return the demo universe of NIFTY-ish large caps.

        Returns:
            A static list of Yahoo-compatible ticker symbols.
        """
        return ["^NSEI", "^INDIAVIX", "RELIANCE.NS", "TCS.NS", "INFY.NS", "HDFCBANK.NS"]

    def get_history(self, symbol: str, days: int = 200) -> list[Bar]:
        """Fetch daily bars for ``symbol`` from Yahoo Finance.

        Args:
            symbol: the Yahoo-compatible ticker (e.g. ``"RELIANCE.NS"``).
            days: how many calendar days of history to request.

        Returns:
            Completed daily bars, oldest first.  A final bar dated today
            is dropped, since it is still forming.

        Raises:
            ProviderError: when the vendor call fails or returns no
                usable rows.
        """
        yf = self._yf()
        try:
            frame = yf.Ticker(symbol).history(period=f"{days}d", timeout=15)
        except Exception as exc:
            raise ProviderError(f"history fetch failed for {symbol!r}: {exc}") from exc
        if frame is None or frame.empty or "Close" not in frame:
            raise ProviderError(f"no usable history for {symbol!r}")

        frame = frame.dropna(subset=["Close"])
        if len(frame) > 1 and frame.index[-1].date() == date.today():
            frame = frame.iloc[:-1]  # drop today's still-open candle

        bars = [
            Bar(
                day=row.Index.date(),
                open=float(getattr(row, "Open", row.Close)),
                high=float(getattr(row, "High", row.Close)),
                low=float(getattr(row, "Low", row.Close)),
                close=float(row.Close),
                volume=float(getattr(row, "Volume", 0.0)),
            )
            for row in frame.itertuples()
        ]
        return bars

    def get_quotes(self, symbols: list[str]) -> dict[str, Quote]:
        """Fetch latest quotes for ``symbols`` from Yahoo Finance.

        Args:
            symbols: the Yahoo-compatible tickers to quote.

        Returns:
            A dict mapping each requested symbol to its
            :class:`Quote <analyzer.stocks.models.Quote>`.

        Raises:
            ProviderError: when the vendor call fails outright;
                individual unknown symbols yield a zeroed quote instead.
        """
        yf = self._yf()
        quotes: dict[str, Quote] = {}
        for symbol in symbols:
            try:
                frame = yf.Ticker(symbol).history(period="5d", timeout=15)
                if frame is None or frame.empty:
                    quotes[symbol] = Quote(symbol, 0.0, 0.0)
                    continue
                closes = frame["Close"].dropna()
                last = float(closes.iloc[-1])
                prev = float(closes.iloc[-2]) if len(closes) > 1 else last
                quotes[symbol] = Quote(symbol, last, prev)
            except Exception as exc:
                raise ProviderError(f"quote fetch failed for {symbol!r}: {exc}") from exc
        return quotes


class KiteProvider(MarketDataProvider):
    """Adapter over the live Kite Connect REST API (``api.kite.trade``).

    The fourth ``MarketDataProvider`` implementation: same interface as
    the mock, but reading real payloads over HTTP.  Kite endpoints used:

    * ``GET /quote?i=EXCHANGE:SYMBOL`` — last price and previous close.
    * ``GET /instruments?exchange=…`` — CSV dump mapping trading
      symbols to numeric ``instrument_token``s (fetched once, cached).
    * ``GET /instruments/historical/{token}/day`` — daily OHLCV candles.

    HTTP is behind an injectable ``transport`` callable (same seam as
    :class:`~analyzer.stocks.auth.KiteAuthClient`), so tests fake the
    wire without sockets.  Auth lives in ``.env`` — the factory in
    :mod:`analyzer.stocks.service` reads ``KITE_API_KEY`` and
    ``KITE_ACCESS_TOKEN`` via
    :func:`analyzer.stocks.auth.load_kite_api_session`.

    Args:
        api_key: the app's Kite Connect API key.
        access_token: the day's access token (from ``analyzer-kite-login``).
        symbols: the universe this provider serves, without the
            exchange prefix (``["TCS", ...]``).
        exchange: Kite exchange segment; defaults to ``"NSE"``.
        transport: optional callable ``(url, headers) -> (status, text)``
            replacing HTTP; defaults to a :mod:`urllib` GET.
    """

    BASE_URL = "https://api.kite.trade"

    #: macro z-scores are outside Kite's scope; a neutral gate keeps
    #: momentum strategies active unless another source provides them.
    NEUTRAL_STRESS: dict[str, float] = {
        "vix": 0.0,
        "brent": 0.0,
        "gold": 0.0,
        "usdinr": 0.0,
        "us10y": 0.0,
    }

    def __init__(
        self,
        api_key: str,
        access_token: str,
        symbols: list[str] | None = None,
        exchange: str = "NSE",
        transport: Callable[[str, dict[str, str]], "tuple[int, str]"] | None = None,
    ) -> None:
        """Store credentials and the HTTP stand-in.

        Args:
            api_key: the app's API key.
            access_token: the day's access token.
            symbols: optional universe override; defaults to the same
                six NSE symbols the mock data covers.
            exchange: exchange prefix for Kite requests.
            transport: optional HTTP stand-in for tests.
        """
        import os

        self._api_key = api_key
        self._access_token = access_token
        self._exchange = exchange
        self._symbols = symbols or [
            s.strip()
            for s in os.environ.get(
                "KITE_SYMBOLS", "TCS,INFY,ITC,RELIANCE,HDFCBANK,SBIN"
            ).split(",")
            if s.strip()
        ]
        self._transport = transport or self._urllib_get
        self._instrument_tokens: dict[str, str] | None = None

    @staticmethod
    def _urllib_get(url: str, headers: dict[str, str]) -> tuple[int, str]:
        """Default transport: a plain GET via :mod:`urllib`.

        Args:
            url: the full request URL.
            headers: request headers.

        Returns:
            ``(status, body_text)``.
        """
        import urllib.request

        request = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, response.read().decode()

    def _get(self, path: str) -> dict | str:
        """Authenticated GET returning decoded JSON (or raw CSV text).

        Args:
            path: path *and query* relative to :attr:`BASE_URL`.

        Returns:
            Decoded JSON for JSON endpoints, raw text for the
            instruments CSV.

        Raises:
            ProviderError: on non-200 responses or undecodable bodies.
        """
        url = f"{self.BASE_URL}{path}"
        headers = {
            "X-Kite-Version": "3",
            "Authorization": f"token {self._api_key}:{self._access_token}",
        }
        try:
            status, text = self._transport(url, headers)
        except Exception as exc:  # urllib raises a wide family
            raise ProviderError(f"kite request to {path} failed: {exc}") from exc
        if status != 200:
            raise ProviderError(
                f"kite request to {path} returned {status}: {text[:200]}"
            )
        if path.startswith("/instruments?"):
            return text
        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            raise ProviderError(f"kite response from {path} is not JSON: {exc}") from exc

    def available_symbols(self) -> list[str]:
        """Return the configured universe (exchange prefix stripped).

        Returns:
            Sorted ticker symbols.
        """
        return sorted(self._symbols)

    def get_quotes(self, symbols: list[str]) -> dict[str, Quote]:
        """Fetch last prices and previous closes from ``/quote``.

        Args:
            symbols: tickers, with or without the exchange prefix.

        Returns:
            A dict mapping each requested symbol to its
            :class:`Quote <analyzer.stocks.models.Quote>`.

        Raises:
            ProviderError: when the vendor call fails outright;
                individual unknown symbols yield a zeroed quote instead.
        """
        query = "&".join(
            f"i={self._exchange}:{s.split(':', 1)[-1]}" for s in symbols
        )
        payload = self._get(f"/quote?{query}")
        quotes: dict[str, Quote] = {}
        for symbol in symbols:
            key = symbol if ":" in symbol else f"{self._exchange}:{symbol}"
            entry = (payload.get("data") or {}).get(key)
            if not entry:
                quotes[symbol] = Quote(symbol, 0.0, 0.0)
                continue
            quotes[symbol] = Quote(
                symbol=symbol,
                last_price=float(entry.get("last_price") or 0.0),
                previous_close=float((entry.get("ohlc") or {}).get("close") or 0.0),
            )
        return quotes

    def _token_for(self, symbol: str) -> str:
        """Resolve a trading symbol to Kite's numeric instrument token.

        Args:
            symbol: ticker without the exchange prefix.

        Returns:
            The instrument token as a string.

        Raises:
            ProviderError: when the symbol is absent from the
                exchange's instrument dump.
        """
        if self._instrument_tokens is None:
            csv_text = self._get(f"/instruments?exchange={self._exchange}")
            tokens: dict[str, str] = {}
            lines = str(csv_text).strip().splitlines()
            for line in lines[1:]:  # skip the header row
                fields = line.split(",")
                if len(fields) > 3 and fields[2] and fields[9] == "EQ":
                    tokens[fields[2]] = fields[0]
            self._instrument_tokens = tokens
        if symbol not in self._instrument_tokens:
            raise ProviderError(
                f"unknown kite symbol {symbol!r} on {self._exchange}"
            )
        return self._instrument_tokens[symbol]

    def get_history(self, symbol: str, days: int = 200) -> list[Bar]:
        """Fetch completed daily candles from the historical endpoint.

        Requests a generously padded date range (weekends and holidays
        shrink the trading-day count), then trims to the last ``days``
        completed candles.  A candle dated today is dropped, mirroring
        the other providers.

        Args:
            symbol: the ticker (with or without the ``NSE:`` prefix).
            days: how many completed daily bars to return.

        Returns:
            Bars oldest first.

        Raises:
            ProviderError: when the symbol is unknown or the vendor
                call fails.
        """
        bare = symbol.split(":", 1)[-1]
        token = self._token_for(bare)
        today = date.today()
        # calendar padding: Kite returns only trading days
        from_day = today - timedelta(days=days * 2 + 10)
        path = (
            f"/instruments/historical/{token}/day"
            f"?from={from_day.isoformat()}&to={today.isoformat()}"
        )
        payload = self._get(path)
        candles = (payload.get("data") or {}).get("candles") or []
        bars = [
            Bar(
                day=date.fromisoformat(str(row[0])[:10]),
                open=float(row[1]),
                high=float(row[2]),
                low=float(row[3]),
                close=float(row[4]),
                volume=float(row[5]),
            )
            for row in candles
            if str(row[0])[:10] != today.isoformat()  # drop the open candle
        ]
        return bars[-days:]

    def stress_components(self) -> dict[str, float]:
        """Return neutral macro z-scores (Kite serves no macro data).

        Returns:
            All-zero component z-scores, so the stress gate stays open
            unless a dedicated macro source is configured.
        """
        return dict(self.NEUTRAL_STRESS)
