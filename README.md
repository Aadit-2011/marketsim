# MarketSim v4

Multi-asset limit-order-book simulator with 3-expiry Black-Scholes options, calibrated shock scenarios, persistent LLM personas, and a local browser terminal.

[![CI](https://img.shields.io/badge/CI-pytest-22c55e)](#tests) [![Python](https://img.shields.io/badge/python-3.11%2B-38bdf8)](#quick-start) [![License: MIT](https://img.shields.io/badge/License-MIT-f59e0b)](LICENSE)

MarketSim v4 combines a FIFO limit order book engine with calibrated crisis scenarios and optional LLM market participants in one Python process. It does not require RabbitMQ, a Rust build, or an `npm` build step.

| Feature | ABIDES | TradingAgents | TwinMarket | MarketSim v4 |
| :--- | :---: | :---: | :---: | :---: |
| FIFO limit order book, MOC closing cross, collars | Yes | No | Partial | Yes (10 books) |
| Conditional orders (`STOP`, `STOP_LIMIT`, `TRAIL`, `IOC`, `FOK`) | Partial | No | No | Yes |
| SQLite-backed LLM personas and social feed | No | Desk only | Yes | Yes (24 threaded) |
| `PureAI` zero-oracle discovery toggle | No | No | No | Yes |
| Black-Scholes options, IV smile, GEX, 7D settlement | No | No | No | Yes (7/21/60 DTE) |
| Cross-asset shock calibration (`CALIBRATION.md`) | No | No | No | Yes (SVB/VW/Abqaiq/Micron) |
| Single and multi-symbol historical CSV replay | Replay only | Backtest | Partial | Yes (real-vs-sim overlay) |
| Built-in LLM credit guardrails (`ECO` mode) | N/A | Manual | Manual | Yes (80 calls / 80k tok) |
| Deterministic A/B experiments (`CB ON vs OFF`) | Partial | No | No | Yes |
| External bot REST and WS API (`X-API-Key` + rate limit) | No | No | No | Yes |

> Comparison reflects publicly documented capabilities of each project at the time of writing. Each tool targets a different workflow: ABIDES focuses on low-latency LOB research, TradingAgents on multi-agent equity research, and TwinMarket on social-sentiment simulation.

---

## Overview
- **10 parallel FIFO order books** (`SPY`, `NVDA`, `AAPL`, `TSLA`, `JPM`, `LMT`, `GOLD`, `OIL`, `TLT`, `BTC`) with integer-tick prices, LULD `±11%` collars, TTL order expiry, `16:00 ET` MOC closing-cross auctions, VPIN toxicity tracking, dynamic borrow fees, short recall squeezes, and emergent `IndexArb`.
- **218+ competing participants**: VPIN-aware market makers (5 levels plus emergency backstops), value funds, momentum quants, leveraged short funds, herding retail with paycheck top-ups, options dealers delta-hedging short gamma, a sovereign whale, 24 named personas backed by SQLite WAL memory (`data/persona_memory.db`), and your `@operator` `$100,000` desk.
- **Disruption console and historical data**: Trigger one-click calibrated shocks (SVB two-stage `BTC` dip then rally, VW/Boeing fraud fade, Abqaiq/Ukraine oil and defense shock, Micron-class beat plus weak-guide trap, buyback program, liquidity vacuum), inject free-form official wire or unverified FinTwit rumor headlines, or replay historical CSV bars.
- **Browser terminal**: Six-canvas UI with no build step, inline sparklines, colorblind (`CB`) and density (`Fit`/`Comf`) modes, `1t/3t/10t` timeframes, wheel zoom, marker popovers, fullscreen chart (`F`), `Ctrl+K` command palette, `Trades` sub-tab, `25%/50%/MAX` and `FLATTEN` controls, delta WebSocket frames, and resizable split panes.
- **Analytics**: Drawdown-linked `VIX`, excess kurtosis, volatility clustering (`ACF1` of `|r|`), mid-price return `ACF1`, Roll effective spread (`roll_spread_bps`), skewness, Jarque-Bera, SHA-256 deterministic `tape_hash`, A/B seed comparison, frame replay, and JSON/CSV exports.

## Quick Start

```powershell
cd F:\Trading\MarketSim
.\.venv\Scripts\python.exe -m marketsim
```

This opens `http://127.0.0.1:8787`. On Windows you can also double-click `run_marketsim.bat`.

No API key is required. Without one, offline rule agents and heuristic personas keep all 10 order books active and deterministic.

## `PureAI` Zero-Oracle Mode
Toggle `PureAI` (`params.llm_only_discovery = true`) when you want unscripted price discovery:
- Injected headlines skip hardcoded `fair_value_ticks` and `sentiment` nudges.
- Rule-based agents (market makers and fundamental/value participants) anchor to `ema_slow_ticks` instead of reading `fair_value_ticks`.
- Price changes come from LLM persona and order-flow interaction only.

## `ECO` Credit Guardrails and 3-Tier LLM Router
Click `RULES (24)` (or copy `.env.example` to `.env`) to connect OmniRoute, OpenAI, OpenRouter, or local Ollama (`http://localhost:11434/v1`):
- **Tier 1 (`model_fast`)**: Small, fast models for FinTwit and retail crowd chatter.
- **Tier 2 (`model_workhorse`)**: Analysts, quants, dealers, journalists, and macro specialists.
- **Tier 3 (`model_frontier`)**: Mega-funds, Fed desk, IC committee, and the disruption parser.

Click **Probe Models** to discover `/v1/models`, check **Enable Live LLM Personas**, and tick **Save to .env** to store credentials locally.

Default `ECO` guardrails cap API usage out of the box:

| Guardrail | Default | Env Var | Behavior |
| :--- | :---: | :--- | :--- |
| Session call cap | `80` calls | `MARKETSIM_LLM_MAX_CALLS` | Stops live LLM calls when reached (`POST /api/llm/reset_budget` resets it). |
| Session token cap | `80,000` tokens | `MARKETSIM_LLM_MAX_TOKENS` | Stops live LLM calls once estimated prompt+completion tokens hit the cap. |
| Event-only mode | `true` | `MARKETSIM_LLM_EVENT_ONLY` | Calls live LLMs only on urgent events or headlines; calm ticks use zero-cost heuristics. |
| Idle auto-pause | Always on | (none) | `SpacedLLMScheduler` halts live calls when the sim is paused or `0` browser WS clients are connected. |

## Historical CSV Replay (Single and Multi-Symbol)
Load OHLCV CSV files (`date,close` or `date,open,high,low,close,volume`) to compare simulated runs against real price paths:
- **Single-symbol replay**: `POST /api/replay/load_csv` with `{"symbol": "NVDA", "csv_text": "...", "ticks_per_bar": 3, "name": "nvda.csv"}` (or use the UI uploader).
- **Multi-symbol synchronized replay**: Send a `{symbol: csv_text}` map to replay multiple tickers tick-for-tick in lockstep via `POST /api/replay/load_multi_csv` (or select multiple CSV files in the UI uploader).
- **Stop replay**: `POST /api/replay/stop_csv`.
- **Overlay**: Active replay draws real close prices on top of simulated candles with live `REAL vs SIM` correlation and `RMSE%` readouts.

## External Bot API
```text
GET  /api/ext/tickers
GET  /api/ext/book/{SYMBOL}?depth=12
GET  /api/ext/account/{BOT_ID}
POST /api/ext/order
  {"bot_id":"mybot","symbol":"NVDA","action":"BUY","qty":20,"order_type":"MARKET"}
WS   /ws/ext
```
Setting `MARKETSIM_EXT_API_KEY` enables `X-API-Key` authentication and a 15 req/s per-bot rate limit on `/api/ext/*`.

## Keyboard Shortcuts
`Ctrl+K` command palette | `Space` pause/resume | `F` fullscreen chart | `1-9, 0` switch assets | `/` focus disruption input | `Esc` close modal

## Measured Benchmarks

All values below come verbatim from deterministic offline runs in [`benchmarks/REPORT.md`](benchmarks/REPORT.md) ([`results.json`](benchmarks/results.json)), with zero live LLM API spend. Reproduce with `python benchmarks/run_benchmarks.py`.

| Benchmark | Metric | Measured Value |
| :--- | :--- | :--- |
| Calm stylized facts (5 seeds, 200t, no shocks) | `NVDA` kurt / vol ACF1 / mid ACF1 | `0.96 ± 0.31` / `0.242 ± 0.031` (`5/5`) / `0.089` |
| Calm stylized facts (5 seeds, 200t, no shocks) | `SPY` kurt / vol ACF1 / mid ACF1 | `1.52 ± 1.73` / `0.264 ± 0.130` (`5/5`) / `-0.058` |
| Calm book health (5 seeds, 200t) | `empty_book_observations` | `0` |
| Circuit-breaker A/B (`war_hormuz`, 3 seeds) | `SPY` max DD (`CB ON` vs `CB OFF`) | `-9.22% ± 0.75%` vs `-10.69% ± 1.17%` |
| Circuit-breaker A/B (`war_hormuz`, 3 seeds) | `NVDA` max DD (`CB ON` vs `CB OFF`) | `-13.74% ± 1.43%` vs `-15.29% ± 1.21%` |
| Invariants audit | PureAI zero-oracle / MOC conservation / Determinism | `PASS` / `0.0¢` and `0` share err / `52a1c46cf4821244` |
| Throughput (`seed=42`, 120t) | Ticks/sec, mean / p95 step latency | `120.93 ticks/sec`, `8.268 ms` / `12.205 ms` |
| WebSocket bandwidth | Full snapshot vs delta frame | `48.82 KB` vs `10.24 KB` (79.0% reduction) |

See [benchmarks/REPORT.md](benchmarks/REPORT.md) for the full crisis calibration tables (`war_hormuz`, `bank_crisis`, `ethical_scandal`, `earnings_beat_weak_guide`), `GOLD`/`BTC` stylized facts, and Roll spreads.

## Tests
```powershell
.\.venv\Scripts\python.exe -m pytest -v
.\.venv\Scripts\python.exe benchmarks/run_benchmarks.py --quick
```

## Limitations
- **Simulation sandbox only**: MarketSim does not connect to a brokerage or execute real-money trades. Simulated prices are scaled digital twins, not live quotes or financial advice.
- **Hybrid agent mix**: In default mode, about 194 rule-based agents provide continuous liquidity around the 24 LLM personas. That keeps books liquid and deterministic, but the rule agents are simplified proxies for real institutional desks.
- **Simplified options and borrow model**: Options use Black-Scholes with heuristic IV smile adjustments and simplified dealer gamma hedging rather than full stochastic-volatility surface calibration.
- **Calibration scope**: Shock reactions in [CALIBRATION.md](CALIBRATION.md) reference a small set of historical episodes (SVB, VW/Boeing, Abqaiq/Ukraine, COVID VIX, Micron, GameStop). They are directional references, not forecasts.
- **Single-node Python server**: Built for local experiments, demos, and bot testing rather than distributed high-frequency workloads.

See [CALIBRATION.md](CALIBRATION.md), [ARCHITECTURE.md](ARCHITECTURE.md), and [CONTRIBUTING.md](CONTRIBUTING.md). Licensed under MIT.
