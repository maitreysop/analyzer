# analyzer

This is a sample project.

## Quick start

From the project root:

```bash
uv sync                      # one-time: create .venv and install everything
uv run analyzer-web   # start the web app + API
```

Then open **http://127.0.0.1:5000** in your browser. Stop the server with
`Ctrl+C`.

To try the API without the browser, in another terminal:

```bash
curl -s -X POST http://127.0.0.1:5000/api/heaviest \
  -H 'Content-Type: application/json' \
  -d '{"items": [{"name": "apple", "weight": "150"}, {"name": "grape", "weight": "5"}]}'
# {"heaviest":[{"name":"apple","weight":"150"}]}
```

## Description

Utilities for sorting and analysing weighted items. Weights may be numbers
(`1200.5`) or numeric strings (`"1200.5"`); they are compared as floats.

- `sort_by_weight(items, reverse=False)` — return a **new** list of
  `{'name': ..., 'weight': ...}` dicts sorted by weight.
  - Raises `TypeError` if `items` is not a list.
  - Raises `ValueError` if an item is missing `weight` or has a
    non-numeric weight.
- `get_heaviest(items)` — return all items that share the **highest**
  weight, ties included. Returns `[]` for an empty list.

## Installation

Requires [uv](https://docs.astral.sh/uv/). From the project root:

```bash
uv sync
```

This creates a virtual environment at `.venv/`, installs the package
(editably) and the dev dependencies, and locks them in `uv.lock`.

## Usage

### Command line

```bash
uv run analyzer
```

Prints a small demo dataset sorted by weight, plus the heaviest item(s).

### As a library

```python
from analyzer import sort_by_weight, get_heaviest

data = [
    {"name": "apple", "weight": "150"},
    {"name": "grape", "weight": "5"},
]

sort_by_weight(data)
# [{'name': 'grape', 'weight': '5'}, {'name': 'apple', 'weight': '150'}]

get_heaviest(data)
# [{'name': 'apple', 'weight': '150'}]
```

### Web app & JSON API

```bash
uv run analyzer-web
```

Serves a web frontend at http://127.0.0.1:5000 (paste a JSON array of items,
sort them ascending/descending, or highlight the heaviest) and a JSON API.

#### API

All endpoints accept and return JSON. Errors come back as
`{"error": "<message>"}` with status `400` (bad request), `404` or `405`.

| Endpoint | Method | Body | Response |
|---|---|---|---|
| `/api/sort` | `POST` | `{"items": [...], "reverse": false}` | `{"sorted": [...]}` |
| `/api/heaviest` | `POST` | `{"items": [...]}` | `{"heaviest": [...]}` |
| `/api/health` | `GET` | — | `{"status": "ok"}` |

Example:

```bash
curl -s -X POST http://127.0.0.1:5000/api/heaviest \
  -H 'Content-Type: application/json' \
  -d '{"items": [{"name": "apple", "weight": "150"}, {"name": "grape", "weight": "5"}]}'
# {"heaviest":[{"name":"apple","weight":"150"}]}
```

`items` must be a list of `{...}` objects, each with a (numeric or numeric
string) `weight`. A missing or non-numeric weight returns `400`.

## Stock analysis

The `analyzer.stocks` sub-package ports the analysis core of a crude
NIFTY-500 trading bot (see
[`docs/crude_bot_reference.txt`](docs/crude_bot_reference.txt)) as a clean,
fully tested library: regression-channel z-scores, three signal strategies
(SNIPER_PIVOT / SNIPER / MOMENTUM), market breadth and macro stress.
Design rationale and patterns: [`docs/stock-analysis-design.md`](docs/stock-analysis-design.md).

```bash
uv run analyzer-web   # stocks API served alongside the item-sorting API
```

| Endpoint | Method | Body / query | Response |
|---|---|---|---|
| `/api/stocks/symbols` | GET | — | `{"symbols": [...]}` |
| `/api/stocks/scan` | GET | `?stress=0.0` (optional) | `{"analyses": [...]}` |
| `/api/stocks/analyze` | POST | `{"symbol": "...", "stress": 0.0}` | `{"analysis": {...}}` |
| `/api/stocks/breadth` | GET | — | `{"breadth": {...}}` |
| `/api/stocks/stress` | POST | `{"vix": 1.2, "brent": -0.4}` | `{"stress": {...}}` |

By default the API runs on the committed **kite-mock provider** (see
[Dashboard](#dashboard)); the `mock` provider is a smaller synthetic
fake, and for real third-party data: `uv add yfinance`, then
`ANALYZER_STOCK_PROVIDER=yfinance uv run analyzer-web`.

## Dashboard

The stock dashboard is a **Vue 3 + Vite** single-page app (with
[TradingView Lightweight Charts](https://www.tradingview.com/lightweight-charts/)
for candlesticks) that talks to the analyzer JSON API — the Flask
backend is **API-only**. It shows:

- an interactive **candlestick chart** per symbol with the fitted
  regression channel (solid midline, dashed ±2σ bands);
- a **z-score gauge** (SNIPER / momentum / neutral zones);
- the **universe scan table** (price, change %, z-score, crossover,
  average volume, fired signal) — click a row to switch charts;
- **market breadth** (advances / declines / A-D ratio, health verdict);
- **macro stress** (composite score, halt/pause verdict, components).

### Running it

The compiled build is committed, so the app runs with Python only:

```bash
uv run analyzer-web
# then open http://127.0.0.1:5000/stocks
```

To modify the frontend you need Node ≥ 20:

```bash
cd frontend
npm install
npm run dev        # hot-reload dev server; proxies /api to Flask :5000
npm run build      # rebuild into src/analyzer/stocks/static/dashboard/
```

### Frontend → API mapping

| Dashboard widget | JSON endpoint |
|---|---|
| Symbol dropdown | `GET /api/stocks/symbols` |
| Candlestick chart | `GET /api/stocks/history/<symbol>?days=200` |
| Scan table + z-score + signal | `GET /api/stocks/scan` |
| Breadth panel | `GET /api/stocks/breadth` |
| Stress panel | `GET /api/stocks/stress` |

### Mock data & the provider toggle

`ANALYZER_STOCK_PROVIDER` (in `.env` / the environment) selects the data
source; it defaults to **mock**:

| Value | Data source |
|---|---|
| `kite-mock` *(default)* | committed Kite-API-shaped files in `src/analyzer/stocks/mock_data/` — no network |
| `kite` | **live Kite Connect API** — needs `KITE_API_KEY` + today's `KITE_ACCESS_TOKEN` in `.env` (run `uv run analyzer-kite-login` daily) |
| `mock` | small synthetic in-memory fake |
| `yfinance` | Yahoo Finance adapter (needs `uv add yfinance`) |

With `kite`, the universe comes from `KITE_SYMBOLS` (comma-separated,
defaults to `TCS,INFY,ITC,RELIANCE,HDFCBANK,SBIN`). The mock files are
payload-shaped exactly like the real Kite responses (`/quote`, historical
candle arrays, macro z-scores) for six NSE symbols over ~260 sessions,
generated deterministically by
[`scripts/generate_mock_kite_data.py`](scripts/generate_mock_kite_data.py)
(seed 42, per-symbol price scripts tuned so specific signals fire):

```bash
uv run python scripts/generate_mock_kite_data.py   # regenerate the fixtures
```

## Zerodha Kite authentication

Stock data can come from [Kite Connect](https://kite.trade). Credentials
live in a git-ignored `.env` — copy the sample and fill in your values:

```bash
cp .env.sample .env    # then edit KITE_API_KEY / KITE_API_SECRET
```

The access token is valid for one trading day; obtain it with the
interactive login helper (opens the Kite login URL, asks for the
`request_token` from the redirect, exchanges it via the signed checksum,
and saves `KITE_ACCESS_TOKEN` into `.env`):

```bash
uv run analyzer-kite-login
```

```python
from analyzer.stocks.auth import KiteAuthClient, load_kite_credentials

client = KiteAuthClient(load_kite_credentials())
print(client.login_url)                                   # open in browser
session = client.exchange_request_token("<request_token>")
session.access_token                                      # day's token
```

## Development

Setting up on **Windows**? Follow the step-by-step guide:
[`docs/development-windows.md`](docs/development-windows.md) — toolchain
(Git, Python, pip, uv), running the web app, and testing the API with HTTPie.

```bash
uv add <package>          # add a runtime dependency
uv add --dev <package>    # add a dev dependency
uv run pytest             # run tests (dev group)
uv build                  # build a wheel/sdist into dist/
uv publish                # publish to PyPI
```
