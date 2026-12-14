# analyzer

Stock analysis app: market data via [Kite Connect](https://kite.trade)
(or committed mock data), regression-channel z-scores, signal
strategies, market breadth and macro stress — with a Vue dashboard and
a JSON API.

## Quick start

From the project root:

```bash
uv sync              # one-time: create .venv and install everything
uv run analyzer-web  # build the dashboard (first run; needs Node) and serve
```

Then open **http://127.0.0.1:5000/** in your browser. Stop the server
with `Ctrl+C`.

The compiled Vue build is **not** committed: `analyzer-web` compiles
the frontend into `src/analyzer/stocks/static/dashboard/` automatically
before starting the server (skipped when a build already exists), so
you need [Node.js ≥ 20](https://nodejs.org) installed once.

## The dashboard

A **Vue 3 + Vite** single-page app (with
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

The compiled build is git-ignored. To modify the frontend you need
Node ≥ 20:

```bash
cd frontend
npm install
npm run dev        # hot-reload dev server; proxies /api to Flask :5000
npm run build      # rebuild into src/analyzer/stocks/static/dashboard/
rm -rf ../src/analyzer/stocks/static/dashboard   # or let analyzer-web rebuild
```

### Frontend → API mapping

| Dashboard widget | JSON endpoint |
|---|---|
| Symbol dropdown | `GET /api/stocks/symbols` |
| Candlestick chart | `GET /api/stocks/history/<symbol>?days=200` |
| Scan table + z-score + signal | `GET /api/stocks/scan` |
| Breadth panel | `GET /api/stocks/breadth` |
| Stress panel | `GET /api/stocks/stress` |

## JSON API

All endpoints accept and return JSON. Errors come back as
`{"error": "<message>"}`.

| Endpoint | Method | Body / query | Response |
|---|---|---|---|
| `/api/stocks/symbols` | GET | — | `{"symbols": [...]}` |
| `/api/stocks/scan` | GET | `?stress=0.0` (optional) | `{"analyses": [...]}` |
| `/api/stocks/analyze` | POST | `{"symbol": "...", "stress": 0.0}` | `{"analysis": {...}}` |
| `/api/stocks/breadth` | GET | — | `{"breadth": {...}}` |
| `/api/stocks/stress` | GET | — | `{"stress": {...}}` (global reading) |
| `/api/stocks/stress` | POST | `{"vix": 1.2, "brent": -0.4}` | `{"stress": {...}}` (blend components) |
| `/api/stocks/history/<symbol>` | GET | `?days=200` (optional) | `{"symbol": "...", "candles": [...]}` |

Example:

```bash
curl -s http://127.0.0.1:5000/api/stocks/scan | python3 -m json.tool
```

## Data sources (mock vs live)

`ANALYZER_STOCK_PROVIDER` (in `.env` / the environment) selects the
data source; it defaults to **mock**:

| Value | Data source |
|---|---|
| `kite-mock` *(default)* | committed Kite-API-shaped files in `src/analyzer/stocks/mock_data/` — no network |
| `kite` | **live Kite Connect API** — needs `KITE_API_KEY` + today's `KITE_ACCESS_TOKEN` in `.env` (run `uv run analyzer-kite-login` daily) |
| `mock` | small synthetic in-memory fake |
| `yfinance` | Yahoo Finance adapter (needs `uv add yfinance`) |

With `kite`, the universe comes from `KITE_SYMBOLS` (comma-separated,
defaults to `TCS,INFY,ITC,RELIANCE,HDFCBANK,SBIN`). The mock files are
payload-shaped exactly like the real Kite responses (`/quote`,
historical candle arrays, macro z-scores) for six NSE symbols over
~260 sessions, generated deterministically by
[`scripts/generate_mock_kite_data.py`](scripts/generate_mock_kite_data.py)
(seed 42, per-symbol price scripts tuned so specific signals fire):

```bash
uv run python scripts/generate_mock_kite_data.py   # regenerate the fixtures
```

## Kite authentication

Credentials live in a git-ignored `.env` — copy the sample and fill in
your values:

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

```bash
uv add <package>          # add a runtime dependency
uv add --dev <package>    # add a dev dependency
uv run pytest             # run tests (all offline, fully mocked)
uv build                  # build a wheel/sdist into dist/
```

Design rationale and patterns for the stocks package:
[`docs/stock-analysis-design.md`](docs/stock-analysis-design.md).

Setting up on **Windows**? Follow the step-by-step guide:
[`docs/development-windows.md`](docs/development-windows.md).
