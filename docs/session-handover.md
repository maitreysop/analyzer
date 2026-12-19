# Session handover — analyzer

This document is meant to let another agent (or a human) pick up this
project on another machine **without the original chat history**. It
summarizes the codebase, the decisions made during the session, and the
gotchas encountered. Read it first; then read `README.md` and
`docs/stock-analysis-design.md` for details.

> **How to use this:** clone the repo, install prerequisites, run
> `uv sync && uv run analyzer-web`, and treat this file plus the README
> as the brief. Anything not written here can be discovered from the
> code — the repo is the source of truth, this doc is just context.

## 1. What the project is

**analyzer** — a stock-analysis web app for the NSE (India):

- Market data from the **Kite Connect** API (Zerodha) **or committed
  mock data** (default, fully offline).
- Regression-channel z-scores, signal strategies, market breadth, and
  a macro stress score.
- A **Vue 3 + Vite** dashboard (candlestick chart, z-score gauge, scan
  table, breadth and stress panels) served by a **Flask JSON API**.

The backend is deliberately **API-only**: Flask serves JSON plus the
compiled static frontend; all rendering happens in the browser.

## 2. Stack & layout

| Piece | Technology / location |
|---|---|
| Backend | Python 3 + Flask, `src/analyzer/` (uv-managed, `pyproject.toml`) |
| Frontend | Vue 3 + Vite + lightweight-charts, `frontend/` |
| Tests | pytest, fully offline/mocked, `tests/` |
| Secrets | git-ignored `.env` (see `.env.sample`) |
| Design doc | `docs/stock-analysis-design.md` (OOP/patterns rationale) |

Key backend modules (`src/analyzer/stocks/`):

- `providers.py` — data providers (`kite-mock`, `kite`, `mock`,
  `yfinance`), selected by env var.
- `service.py` — analysis service orchestrating provider + indicators.
- `indicators.py`, `signals.py`, `market.py`, `models.py` — channel
  z-score math, strategies, breadth/stress, domain models.
- `api.py` — JSON endpoints under `/api/stocks/`.
- `auth.py` — Kite Connect login (checksum-signed token exchange).
- `dashboard.py` — blueprint serving the built frontend at `/`.
- `frontend.py` — builds the Vue app on demand (see §4).
- `mock_data/` — committed Kite-API-shaped fixtures (regenerate with
  `uv run python scripts/generate_mock_kite_data.py`, seed 42).

## 3. Running it

Prerequisites: Python 3 with [uv](https://docs.astral.sh/uv/) and
Node.js ≥ 20 (only needed for the frontend build).

```bash
uv sync                      # create .venv, install deps
cp .env.sample .env          # optional: fill in Kite credentials
uv run analyzer-web          # builds frontend (if missing), serves :5000
```

Open http://127.0.0.1:5000/ — the dashboard is served at the site
**root** (`/`, not `/stocks`).

Useful commands:

```bash
uv run pytest                # full test suite (offline)
uv run analyzer-kite-login   # interactive Kite login; writes access token to .env
uv run python -m analyzer.stocks.frontend --force   # force frontend rebuild
```

## 4. Configuration

Environment variables (`.env` or shell):

| Variable | Meaning |
|---|---|
| `ANALYZER_STOCK_PROVIDER` | `kite-mock` (default) \| `kite` \| `mock` \| `yfinance` |
| `KITE_API_KEY` / `KITE_API_SECRET` | Kite Connect app credentials |
| `KITE_ACCESS_TOKEN` | day's access token (valid one trading day) |
| `KITE_SYMBOLS` | live universe, comma-separated |

**Never commit `.env`** or `src/analyzer/auth.txt` (old scratch file
with credentials). Before committing, check the staged diff for
sequences like the Kite key format — the session convention was
`git diff --cached | grep -c '<key-prefix>'` → expect 0.

## 5. Key decisions made this session

1. **Sample code removed.** The original `sample_analyser` sorting /
   heaviest-item demo (`analyser.py`, `/api/sort`, `/api/heaviest`,
   `templates/`) was deleted; the app is now stock analysis only.
2. **Flask is API-only.** Server-rendered SVG was replaced by a Vue 3
   + Vite SPA; the dashboard moved from `/stocks` to `/`.
3. **Frontend build is not committed.** `src/analyzer/stocks/static/
   dashboard/` is git-ignored; `analyzer-web` runs `npm ci`/`npm run
   build` automatically before serving (skipped when a build exists).
   Dashboard serving tests skip when no build is present.
4. **Mock data by default.** `kite-mock` needs no network or credentials;
   live Kite access is opt-in via the provider toggle.
5. **TradingView attribution logo hidden** via lightweight-charts
   `layout.attributionLogo: false` (user request).
6. **Design patterns**: the stocks module was ported from a crude
   script using Zen-of-Python principles, OOP, and design patterns —
   rationale in `docs/stock-analysis-design.md`; original reference in
   `docs/crude_bot_reference.txt`.

## 6. Session history (condensed)

| Commit | Change |
|---|---|
| `e6dfc19` | Stock-analysis module ported from crude trading bot |
| `9dc1a7b` | Kite Connect auth with `.env`-based secrets |
| `b6a64d1` | Server-rendered stock dashboard + Kite mock data |
| `6958476` | Vue 3 + Vite dashboard replaces server-rendered SVG |
| `6d5559d` | Live `KiteProvider` + provider toggle; chart time-key fix |
| `23c85d6` | Hide TradingView attribution logo |
| `43c8881` | Dashboard moved to `/`; sample sorter removed |
| `839f224` | Frontend build untracked; `analyzer-web` builds on start |

(Earlier commits are the original sample_analyser project — now gone.)

## 7. Gotchas for the next agent

- **Background processes**: in some agent sandboxes, processes started
  in one shell call do not survive to the next. A reliable pattern is a
  single bash call that starts the server with `&`, sleeps, curls the
  endpoints, then `pkill -f analyzer-web`.
- **lightweight-charts v5 API**: `chart.addSeries(CandlestickSeries |
  LineSeries, opts)` (not `addCandlestickSeries`); time keys must be
  UNIX seconds or `'yyyy-mm-dd'` strings.
- **Werkzeug routing**: the dashboard blueprint registers a catch-all
  static rule `/<path:filename>` at root; explicit `/api/...` routes
  still win because they are more specific — verified working.
- **503 hint**: `GET /` returns 503 with a build hint when the frontend
  output is missing (expected on a fresh clone before first run of
  `analyzer-web` — but note `analyzer-web` builds automatically, so
  this only appears when running the app factory directly).
- **Tests**: `uv run pytest` — expect ~100 passed; the 3 dashboard
  serving tests skip if no frontend build exists locally.
- **Secrets hygiene**: grep staged diffs for credential patterns
  before every commit; `.env` and `auth.txt` are git-ignored.

## 8. Suggested next steps

- Test the live `kite` provider (needs `analyzer-kite-login` daily).
- Add browser-level tests for the Vue dashboard (currently only
  compile-time and API tests exist).
- Replace the Flask dev server with a production WSGI server for
  deployment.
