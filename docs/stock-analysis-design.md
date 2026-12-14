# Stock Analysis Module — Design Document

**Module:** `src/analyzer/stocks/` (sub-package of `analyzer`)
**Source material:** `src/analyzer/crude.txt` — a 1,485-line monolithic NIFTY-500 live-trading bot
**Status:** integrated; the item-sorting API is unchanged and all 59 tests pass.

---

## 1. What was wrong with the crude program

The crude bot is functionally rich but structurally hostile to change:

| Problem | Evidence in `crude.txt` | Consequence |
|---|---|---|
| **Global mutable state** | 40+ module-level globals (`LIVE_PRICE_MAP`, `ACTIVE_POSITIONS`, `MARKET_BREADTH`, `GLOBAL_STRESS_VAL`…) mutated from 15+ threads | Race conditions; impossible to test in isolation |
| **God module** | Data fetching, indicators, signals, order execution, SQLite, websockets, dashboard, scheduling in one file | Every change risks breaking everything |
| **Mixed abstraction levels** | `z = (ltp - mid) / std` sits three lines below `kite.place_order(...)` | Analysis logic can never be reused or tested without a live broker |
| **Silent failure** | ~30 bare `except Exception: pass/continue` blocks | Bad data silently corrupts decisions |
| **Untestable** | `if __name__ == "__main__"` boots the whole world; no dependency seams | Zero tests possible |
| **Heavy deps for light math** | numpy + pandas + scipy for one OLS fit | Install cost, attack surface, and lockfile bloat for ~20 lines of arithmetic |

## 2. What was integrated (and what was deliberately left out)

The analyzer app is an *analysis* tool, so only the **analysis core** was integrated:

| Crude component | Disposition |
|---|---|
| Regression channel + z-score (`fetch_and_cache`) | ✅ Integrated — `indicators.fit_channel`, pure Python |
| Strategy rules in `job_hybrid_scanner` (`if/elif` chain) | ✅ Integrated — `signals.py`, Strategy pattern |
| Market breadth (`update_sector_rankings_logic`) | ✅ Integrated — `market.MarketBreadthCalculator` |
| Macro stress blend (`job_update_metrics`, `background_stress_worker`) | ✅ Integrated — `market.StressCalculator` |
| Third-party data fetching (Kite/yfinance/NSE scraping) | ✅ Integrated *as an abstraction* — `providers.py` (Adapter pattern); a `yfinance` adapter ships, mocked data drives the tests |
| ❌ Live order placement (`execute_trade_pro`, Kite ticker, `sync_holdings_with_kite`) | Left out — an analyzer must never trade |
| ❌ SQLite persistence, threads, schedulers, dashboard, instance-lock | Left out — infrastructure concerns, not analysis |
| ❌ Broker auth (`ENV.ENV`, `KITE_API_KEY`) | Left out, per requirements |

## 3. Architecture

```
providers.py ──► indicators.py ──► signals.py ──► service.py ─┬─► api.py        (JSON API)
 (Adapter)       (pure math)       (Strategy)      (Facade)    └─► dashboard.py  (static build server)
                     ▲                  ▲              │              frontend/ (Vue 3 + Vite)
                     └── models.py ─────┴──────────────┘   market.py (breadth/stress)
                        (immutable dataclasses)
```

Data flow for one symbol:

```
MarketDataProvider.get_history + get_quotes
        │  list[Bar], Quote
        ▼
fit_channel(closes, window=200)          → Channel(slope, intercept, std)
        │
mid_band(n), mid_band(n-1), z_score(...) → z, crossover flag
        │
SignalEngine.evaluate(SignalContext)     → Signal | None
        │
SymbolAnalysis (frozen dataclass)        → JSON via as_dict()
```

### 3.1 Module-by-module logic

#### `models.py` — immutable value objects
Frozen, slotted dataclasses: `Bar`, `Quote`, `Channel`, `Signal`,
`SymbolAnalysis`, `MarketBreadth`, `StressMetrics`. Each has an `as_dict()`
serializer so the web layer never hand-builds JSON. Immutability means
analysis results can be shared across requests without locks — the crude
bot's 15 threads and 6 locks existed precisely because its state was
mutable globals.

#### `indicators.py` — pure statistics (replaces numpy/scipy)
- `fit_channel(closes, window=200)` — ordinary least squares
  `close ~ slope·x + intercept` over trailing closes, closed-form
  (`var(x) = n(n²−1)/12` for `x = 0..n−1`), residual standard deviation
  floored at `mean_y × 0.002` exactly like the crude bot's
  `max(residuals_std, y_close * 0.002)`.
- `Channel.mid_band(n)` projects the fit onto "today"; `mid_band(n−1)` is
  "yesterday's midline", used for crossover detection.
- `z_score(price, midline, std)` — the crude bot's
  `z = (ltp - (slope*200 + intercept)) / std`.
- `mean`, `mean_of_last` — average volume over the trailing 20 bars.

Everything is a pure function of its inputs: no I/O, no clock, no globals.

#### `signals.py` — Strategy pattern
Each crude `if/elif` branch became a `SignalStrategy` subclass:

| Strategy | Fires when | Crude equivalent |
|---|---|---|
| `SniperPivotStrategy` | `z ≤ −1.5` **and** `price > last_close` | `"SNIPER_PIVOT", "V_REVERSAL"` |
| `SniperPanicStrategy` | `z ≤ −1.1` | `"SNIPER", "PANIC"` |
| `MomentumBreakoutStrategy` | crossover **and** `0.05 ≤ z ≤ 0.7` **and** `stress < 1.5` | `"MOMENTUM", "LRC_BO"` |

`SignalEngine` consults registered strategies **in registration order** and
returns the first hit — preserving the crude priority (pivot beats panic
beats momentum) while making new strategies a one-class change. Thresholds
are named module constants (`PIVOT_Z_THRESHOLD = -1.5`, …) instead of magic
numbers.

#### `market.py` — market-wide metrics
- `MarketBreadthCalculator.calculate(changes_pct)` classifies each symbol's
  day-change (±0.05% dead zone → advances/declines/unchanged) and computes
  `ratio`, `pct`, and `is_healthy` (advances dominate **and**
  `ratio ≥ 1.05` **and** `pct ≥ 52.0` — the crude bot's
  `MIN_AD_RATIO_REQUIRED` / `MIN_BREADTH_PCT_REQUIRED`).
- `StressCalculator.calculate(components)` blends component z-scores with
  the crude weights (`vix 0.20, brent 0.15, gold 0.20, usdinr 0.25,
  us10y 0.20`) and derives `is_halted` (score ≥ 2.0) and
  `pauses_momentum` (score ≥ 1.5).

Both calculators are stateless; thresholds are injected (custom
`BreadthThresholds` / weights), so "what is healthy?" is policy, not code.

#### `providers.py` — Adapter + Dependency Inversion
`MarketDataProvider` is the abstract gateway (`available_symbols`,
`get_history`, `get_quotes`). Implementations:

- **`YFinanceProvider`** — real third-party API adapter. Translates vendor
  frames into `Bar`/`Quote`, drops the still-open final candle (the crude
  bot's "drop today's incomplete candle" guard), lazily imports the
  optional `yfinance` package, and raises `ProviderError` on failure
  instead of returning sentinel garbage.
- **`MockMarketDataProvider`** — deterministic in-memory fake configured
  with two callables (`history_factory`, `quotes_factory`). Tests script
  exact market shapes — oversold dips, breakouts, dead vendors — with zero
  patching and zero network.

Auth/keys are explicitly the caller's problem, as requested: no provider
reads env files or secrets.

#### `service.py` — Facade + Factory
`StockAnalysisService` is the single object the web layer talks to. It
composes provider → channel → z-score → engine per symbol, and universe →
breadth / stress across symbols. It holds no mutable state, so one instance
is safely shared across Flask requests. Symbols whose provider raises
`ProviderError` are skipped (the crude scanner's per-symbol `try/except`),
never failing an entire scan.

`create_analysis_service("mock" | "yfinance")` is the Factory: `app.py`
calls it once at startup with the `ANALYZER_STOCK_PROVIDER` environment
variable (default `"mock"`), so the same code runs in demos, tests, and
production without conditionals scattered through the request path.

#### `api.py` — Flask Blueprint (factory + dependency injection)
`create_stocks_blueprint(service)` binds endpoints to an injected service:

| Endpoint | Method | Purpose |
|---|---|---|
| `/api/stocks/symbols` | GET | list the provider's universe |
| `/api/stocks/scan` | GET | analyse every symbol (`?stress=` optional) |
| `/api/stocks/analyze` | POST | analyse one symbol `{"symbol", "stress"}` |
| `/api/stocks/breadth` | GET | advances/declines summary |
| `/api/stocks/stress` | POST | blend component z-scores `{"vix": 1.2, …}` |

Errors follow the app convention: `{"error": "…"}` with 400 (bad payload),
404 (unknown symbol), 500 (provider failure).

#### `auth.py` — Kite Connect login (extracted from `auth.txt`)
The crude snippet hardcoded `API_KEY`/`API_SECRET` in source and used a
top-level `requests.post`.  The integrated version:

* reads `KITE_API_KEY` / `KITE_API_SECRET` from a git-ignored `.env`
  (`load_kite_credentials`; placeholders in committed `.env.sample`),
* `KiteAuthClient.login_url` builds the browser login URL,
* `exchange_request_token(request_token)` computes
  `SHA256(api_key + request_token + api_secret)` and POSTs it to
  `https://api.kite.trade/session/token` via **stdlib `urllib`** (the
  transport is an injectable callable, so tests fake the wire with zero
  network and zero `requests` dependency),
* failures raise a typed `KiteAuthError` instead of printing and hoping,
* `save_access_token()` writes `KITE_ACCESS_TOKEN=` back into `.env`
  (replacing the commented placeholder), and
* `main()` powers the `uv run analyzer-kite-login` entry point — the
  interactive "log in once per day" helper.

Secrets never reach git: `.env` and the credential-bearing `auth.txt` are
both in `.gitignore`.

## 4. Design patterns used

| Pattern | Where | Why |
|---|---|---|
| **Adapter** | `YFinanceProvider`, `MockMarketDataProvider` | wrap vendor-specific payloads behind one interface |
| **Strategy** | `SignalStrategy` subclasses + `SignalEngine` | each trigger rule is pluggable, testable, reorderable |
| **Facade** | `StockAnalysisService` | one simple entry point over a 4-layer pipeline |
| **Factory Method** | `create_analysis_service`, `create_stocks_blueprint`, `create_dashboard_blueprint` | wiring decisions live at composition root only |
| **Dependency Injection** | constructor params throughout | tests inject mocks; prod injects adapters; no global state anywhere |
| **Value Object** | frozen dataclasses in `models.py` | thread-safe, `as_dict()`-ready, no primitive obsession |
| **Null Object (flavour)** | `channel=None` + `z_score=None` on short history | "no data" is a valid, typed answer — not an exception path |
| **Template Method (light)** | `SignalStrategy.evaluate` contract | the engine knows *how* to run strategies; each knows *when* to fire |

## 5. Presentation layer: Vue dashboard and mock data

### 5.1 Separation: API-only backend, JS frontend

The Flask backend serves **JSON only** (`api.py`); the dashboard is a
**Vue 3 + Vite** single-page app in `frontend/` that consumes it.
`dashboard.py` is a dumb static-file server for the compiled build.
Rationale:

- *One obvious way to do it*: every widget maps to a public JSON
  endpoint (see §5.2) — the presentation layer adds no analysis logic.
- Interactive candlestick charting (crosshair, zoom, pan) is a solved
  client-side problem; TradingView's `lightweight-charts` (~45 kB gzip)
  does it better than any server renderer.
- The compiled build is committed, so *running* the app still needs
  only Python; Node is required only to change the frontend.

### 5.2 Frontend ↔ API contract

| Dashboard widget (Vue component) | JSON endpoint |
|---|---|
| Symbol dropdown (`App.vue`) | `GET /api/stocks/symbols` |
| Candlestick chart + channel overlay (`PriceChart.vue`) | `GET /api/stocks/history/<symbol>?days=200` |
| Z-score gauge (`ZGauge.vue`) | z-score from the scan response |
| Scan table | `GET /api/stocks/scan` |
| Breadth panel | `GET /api/stocks/breadth` |
| Stress panel | `GET /api/stocks/stress` (GET = provider-backed global reading; POST = explicit component blend) |

`GET /api/stocks/history/<symbol>` returns exactly the trailing
`channel_window` candles the analysis fits over, so the frontend's
channel overlay (`slope * i + intercept`) aligns index-for-index with
the backend's fit with zero duplicated math.  `service.history_for()`
is the thin public read-only facade behind it.

### 5.3 Kite-shaped mock data (`KiteMockProvider`, `mock_data/`)

`KiteMockProvider` is a `MarketDataProvider` implementation that
serves the committed files in `stocks/mock_data/`.  The payloads are
byte-shaped like real Kite Connect REST responses (`/quote`, historical
candle arrays `[ts, o, h, l, c, v]`), so the same parsing code paths run
in tests and — later — against the live API.  Six NSE symbols, ~260
sessions each, regenerated deterministically by
`scripts/generate_mock_kite_data.py` (seed 42).  The generator tunes each
symbol's price script against the analyzer's *own* `fit_channel`, so the
fixtures exercise every outcome deliberately:

| Symbol | Engineered outcome |
|---|---|
| TCS | z ≈ −1.8 → `SNIPER_PIVOT` fires |
| INFY | z ≈ −1.5 → `SNIPER` fires |
| ITC / RELIANCE | z ≈ 0.2–0.35 + midline crossover → `MOMENTUM` fires |
| HDFCBANK / SBIN | neutral, no signal |

Breadth and macro-stress fixtures are part of the same dataset, so the
dashboard's summary panels run fully offline.  The web app's
`ANALYZER_STOCK_PROVIDER` defaults to `kite-mock`.

### 5.4 The provider toggle and the live `KiteProvider`

`ANALYZER_STOCK_PROVIDER` selects the data source at composition time
(`create_analysis_service`); it defaults to `kite-mock`:

| Value | Source |
|---|---|
| `kite-mock` *(default)* | committed mock files, offline |
| `kite` | live `KiteProvider` → `api.kite.trade` |
| `mock` | small synthetic fake (tests) |
| `yfinance` | Yahoo adapter |

`KiteProvider` is the live counterpart the mock was blueprinting:
`GET /quote` for prices, the `/instruments` CSV (fetched once, cached)
to resolve trading symbols to `instrument_token`s, and
`/instruments/historical/{token}/day` for daily candles.  Like the auth
client, HTTP sits behind an injectable `transport` callable, so its
tests script responses instead of opening sockets.  Credentials come
from `.env` (`KITE_API_KEY` + the day's `KITE_ACCESS_TOKEN`, read by
`load_kite_api_session`); the universe from `KITE_SYMBOLS`.  Kite
serves no macro data, so its `stress_components()` returns neutral
zeros — the stress gate stays open unless a dedicated source exists.

## 6. The Zen of Python, applied

| Zen line | How it shaped the code |
|---|---|
| *Beautiful is better than ugly.* | One concern per module; the 100-line `if/elif` scanner became three named classes. |
| *Explicit is better than implicit.* | No global state, no implicit imports; providers are passed in, stress is a parameter, thresholds are named constants. |
| *Simple is better than complex.* | OLS in ~15 lines of arithmetic replaces numpy + pandas + scipy; the bot's threads/locks/queues are gone because immutability removed the need for them. |
| *Flat is better than nested.* | Strategies are a flat registry; no `if/elif/else` pyramids. |
| *Sparse is better than dense.* | One class per concern; blank-line rhythm and small methods. |
| *Readability counts.* | Named constants (`PIVOT_Z_THRESHOLD = -1.5`) over magic numbers; module docstrings narrate intent. |
| *Errors should never pass silently.* | The crude bot's `except Exception: pass` became `ProviderError` — typed, loud, and handled once at the API boundary. |
| *Unless explicitly silenced.* | The single deliberate swallow is `analyze_many` skipping dead symbols — documented, and mirrors the crude scanner's per-symbol resilience. |
| *Namespaces are one honking great idea.* | `analyzer.stocks.*` — nothing leaks into the item-sorting package. |
| *If the implementation is hard to explain, it's a bad idea.* | The whole pipeline is one diagram (§3) and one data-flow line. |
| *Special cases aren't special enough to break the rules.* | Mock and real providers obey the same ABC; tests need no special paths. |

## 7. Testing strategy (mocked data, no network, no auth)

| File | Covers |
|---|---|
| `tests/test_indicators.py` | OLS slope/intercept on perfect lines, windowing, std floor, z-score sign & `ValueError` on non-positive std |
| `tests/test_signals.py` | every strategy's fire/no-fire boundary, engine priority, stress gate |
| `tests/test_market.py` | breadth classification, health thresholds, weighted stress blend, halt/pause flags |
| `tests/test_service.py` | end-to-end with `MockMarketDataProvider`: scripted V-reversal fires `SNIPER_PIVOT`, short history → `None`, dead symbols skipped, breadth & stress roll-ups, factory |
| `tests/test_api.py` | every endpoint's 200/400/404 paths, plus regression tests proving the original item-sorting API is untouched |
| `tests/test_auth.py` | checksum signing, token exchange and `.env` loading against a fake transport |
| `tests/test_kite_provider.py` | live `KiteProvider` against a scripted transport: quote parsing, instrument-token resolution, today-candle drop, windowing, error paths, neutral stress gate |
| `tests/test_dashboard.py` | static build serving (index + hashed assets, 503 on missing build) and the charting feed `GET /api/stocks/history/…` (candle shape, windowing, 404), global-stress GET |

The mock provider is configured with plain callables, so each test states
its market scenario directly (`history_factory=…, quotes_factory=…`) — no
`unittest.mock.patch`, no fixtures recording network traffic.

## 8. Running it

```bash
uv run pytest                                   # 84 tests, fully mocked
uv run analyzer-web                             # web app; Vue dashboard at /stocks (kite-mock provider)
cd frontend && npm run dev                      # frontend hot-reload dev server (proxies /api to :5000)
ANALYZER_STOCK_PROVIDER=mock uv run analyzer-web       # small synthetic fake
ANALYZER_STOCK_PROVIDER=yfinance uv run analyzer-web   # real third-party data (needs `uv add yfinance`)

# dashboard
open http://127.0.0.1:5000/stocks
curl -s http://127.0.0.1:5000/api/stocks/history/TCS | python3 -m json.tool | head

# JSON API
curl -s http://127.0.0.1:5000/api/stocks/scan | python3 -m json.tool
curl -s -X POST http://127.0.0.1:5000/api/stocks/analyze -H 'Content-Type: application/json' -d '{"symbol": "RELIANCE"}'
curl -s -X POST http://127.0.0.1:5000/api/stocks/stress -H 'Content-Type: application/json' -d '{"vix": 1.2, "brent": -0.4}'
```

## 9. Deliberate limitations / next steps

- **No persistence** — analyses are computed per request; a cache or the
  crude bot's SQLite layer can be added behind another provider-style
  abstraction if scan latency matters.
- **No live prices** — quotes are last-close snapshots from the provider;
  a websocket adapter would be a third `MarketDataProvider` implementation.
- **`yfinance` stays optional** — add it with `uv add yfinance` only when
  pointing `ANALYZER_STOCK_PROVIDER=yfinance`.
- **Sector map** — the crude bot's NIFTY-500 CSV sector map is not ported;
  a `SectorMapper` collaborator can slot into `MarketBreadthCalculator` if
  sector-level screening is wanted.
