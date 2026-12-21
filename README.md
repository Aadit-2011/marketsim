# MarketSim v0.7

Multi-asset limit-order-book and closed-loop macroeconomic simulator with a Stock-Flow Consistent double-entry journal (`0.0c` imbalance), non-oracle quarterly DCF valuation, 5 companies, 4 household cohorts, 3 commercial banks with mark-to-market bond books, a Taylor-rule central bank, 4-way parallel timelines, Monte Carlo fans, forward counterfactual stress tests, and a 10-view browser terminal.

[![CI](https://img.shields.io/badge/CI-pytest-22c55e)](#tests) [![Python](https://img.shields.io/badge/python-3.11%2B-38bdf8)](#quick-start) [![License: MIT](https://img.shields.io/badge/License-MIT-f59e0b)](LICENSE)

MarketSim v0.7 runs a single closed-loop economy and FIFO limit order book engine in one Python process. It does not require RabbitMQ, a Rust build, Docker, or an `npm` build step.

| Feature | ABIDES | TradingAgents | TwinMarket | MarketSim v0.7 |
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

## What's New in v0.7.0
- **Critical bug and security fixes**: Blocked stock, option, external-bot, and CSV-replay orders on bankrupt/delisted or halted symbols; fixed `operator_flatten_all()` to parse real contract DTE (`7D`/`21D`/`60D`); rejected negative/invalid order, option, and bailout inputs; fixed `Tracked Mkt Cap` (`$M / 1e6` instead of `/ 1e3`); fixed options GEX sign consistency, Put-Call Parity (matching call/put IV at each strike), and dynamic policy-rate discounting; removed hardcoded private Tailscale URLs; added auth on `/ws/ext`, IP-based rate limiting, `RLock` thread safety around live snapshots, and `.env` newline sanitization.
- **Macro, VIX, and accounting calibration**: Balanced all 3 banks at `t=0` (`loans + reserves + bonds == deposits + equity`); unified SFC journal units (`100_000_000` cents per `$M`), matched `exch:fees` to `Ledger.apply_fill()` taker fees and maker rebates, distributed payroll/consumption across all 4 household cohorts, routed loan defaults to actual borrower firms, computed discrete Lorenz `gini` from cohort income/wealth, added rating-tiered debt spreads, eliminated `vol_fear` double-counting in VIX, and added seeded stochastic macro shocks so Monte Carlo returns real `p10/p50/p90` variance.
- **UI and text polish (`?v=7.0`)**: Fixed mobile (`390x844`) and tablet (`1024x768`) topbar wrapping; renamed `CB` button/checkbox to `Color` and `LULD`; fixed inverted newsroom templates, doubled SQLite memory tickers, negative `-$` formatting, real lender bank names, `Sym` active label, empty search state, reset confirmations, formatted A/B summary, and `README` `csv` payload key.

## What Was Added in v0.6.0
- **Stock-Flow Consistent double-entry accounting** (`marketsim/engine/accounting.py`): Every wage, tax, fiscal transfer, loan, default, deposit flight, QE purchase, and exchange trade posts an integer-cent Debit and Credit pair, verified with `Hypothesis` property tests to keep `global_sum_cents() == 0`.
- **Non-oracle public DCF valuation** (`marketsim/engine/valuation.py`): `FundamentalValueAgent` and `ShortSellerAgent` anchor to quarterly `PublicEarningsReport` snapshots released on fixed offsets (`8, 20, 32, 44, 56` mod `64`) with zero intra-quarter look-ahead, calibrated at `t=0` and reactive to live 10Y Treasury yields and credit spreads.
- **Closed-loop bank balance sheets and bankruptcy** (`marketsim/engine/economy.py`): Commercial banks hold mark-to-market long-duration bond books (`bond_holdings_m`, `bond_duration_yrs`, `mtm_bond_loss_m`, `uninsured_share`), fire-sell `TLT` onto the live order book when reserves drop, and absorb loan write-offs when a bankrupt company triggers `HALT_DELIST` (clearing its resting order book).
- **Wired agent and news hooks**: `strategy_weights` scales order sizes for value, momentum, short, and retail agents; `outlet_trust` updates after 20 ticks from realized directional claim accuracy and scales retail headline reactivity; `recorded_llm_decisions` logs every queued persona decision; `persona_traits` injects numerical traits into LLM prompts and heuristic sizing.
- **Live OmniRoute reasoning-model fix** (`marketsim/llm/client.py`): Uses `max_tokens >= 500` (default `700`), `response_format` JSON mode with HTTP-400 fallback, `reasoning_content` extraction fallback, and explicit `last_raw_preview` diagnostics. Verified live against `atlas-main-v5`.
- **Counterfactual ablation and Monte Carlo** (`marketsim/engine/multiverse.py`, `marketsim/server/app.py`): Added `POST /api/causal/ablate/{node_id}` (twin-universe `WITH` vs `WITHOUT` event delta) and `POST /api/multiverse/montecarlo` (multi-seed `p10/p50/p90` risk fan), plus structural balance-sheet `init_state` presets for 1929, 1970s oil, 1987, 2000, 2008, 2020, 2022, SVB 2023, and false-rumor bank runs.
- **Upgraded 10-view terminal UI (`?v=5.1`)**: Topbar `SFC 0.0c` indicator, Financial Contagion Exposure Network canvas on Banks & CB, Double-Entry Money-Flow Sankey canvas on Economy, quarterly revenue sparklines on Companies, Monte Carlo table on Timelines, and Ablate Event panel on Causality.

## What Was Added in v0.5.0
- **Companies, households, banks, and central bank** (`marketsim/engine/economy.py`): 5 corporate financial statements (`NVDA`, `AAPL`, `TSLA`, `JPM`, `LMT`), 4 household income cohorts, 3 commercial banks with depositor confidence and bank-run contagion, a Taylor-rule central bank (switchable mandates plus bailout + QE), and 5 configurable government policy levers (no elections).
- **24 transaction-derived indicators**: GDP, real GDP growth, CPI inflation, unemployment, policy rate, 10Y yield, yield curve, M2, Debt/GDP, deficit, credit spread, bank capital ratio, financial stress, 90d recession probability, consumer/business confidence, Gini, savings, market cap, aggregate P/E, short interest, average spread, herd index, and Fear & Greed.
- **Multiverse and butterfly-effect lab** (`marketsim/engine/multiverse.py`): Full-state checkpoints with `_clone_sim()`, 4-way parallel timeline branching (Baseline, Rate Cut, Bank Bailout + QE, Austerity/Hike), and controlled-RNG twin-universe perturbation tests.
- **Causal event DAG and NL preview**: Events record `parent_ids` and `state_delta` with backward tracing (`/api/causal/trace/{node_id}`), and the persistent top command bar previews parsed shocks (`/api/disrupt/preview`) before confirming.
- **15 historical-inspired scenarios**: Added 1929, 1970s oil stagflation, 1987 flash crash, 2000 dot-com unwind, 2008 contagion, 2020 pandemic, 2022 inflation tightening, false-rumor bank run, deflationary spiral, and AI productivity boom.
- **Agent psychological profiles and newsroom**: 9 numerical traits (0 to 100) per persona with an Agent Inspector panel, adaptive rule strategy weights (`0.5x` to `1.6x`), and 5 news outlets with reliability ratings and delivery delays.
- **10-view terminal UI (`?v=5.0`)**: Overview, Markets, Companies, Economy, Banks & CB, Agents, Newsroom, Timelines, Causality, and Lab with a persistent left navigation rail and top NL command bar.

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
- **Single-symbol replay**: `POST /api/replay/load_csv` with `{"symbol": "NVDA", "csv": "...", "ticks_per_bar": 3, "name": "nvda.csv"}` (or use the UI uploader).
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
| Calm stylized facts (5 seeds, 200t, no shocks) | `NVDA` kurt / vol ACF1 / mid ACF1 | `1.71 ± 0.58` (`4/5`) / `0.285 ± 0.066` (`5/5`) / `-0.076` |
| Calm stylized facts (5 seeds, 200t, no shocks) | `SPY` kurt / vol ACF1 / mid ACF1 | `1.50 ± 0.89` (`3/5`) / `0.228 ± 0.077` (`5/5`) / `-0.164` |
| Calm stylized facts (5 seeds, 200t, no shocks) | `GOLD` kurt / vol ACF1 / mid ACF1 | `0.58 ± 0.49` (`1/5`) / `0.192 ± 0.048` (`5/5`) / `0.044` |
| Calm stylized facts (5 seeds, 200t, no shocks) | `BTC` kurt / vol ACF1 / mid ACF1 | `0.63 ± 0.23` (`0/5`) / `0.151 ± 0.120` (`4/5`) / `0.315` |
| Calm book health (5 seeds, 200t) | `empty_book_observations` | `0` |
| Circuit-breaker A/B (`war_hormuz`, 3 seeds) | `SPY` max DD (`CB ON` vs `CB OFF`) | `-13.58% ± 0.34%` vs `-12.44% ± 1.37%` |
| Circuit-breaker A/B (`war_hormuz`, 3 seeds) | `Max VIX` / Liquidations (`CB ON` vs `CB OFF`) | `49.03` vs `53.13` / `42.67` vs `46.33` |
| Invariants audit | PureAI zero-oracle / MOC conservation / Determinism | `PASS` / `1.91e-06c` and `0` share err / `3042cb8bc2a05b18` |
| SFC double-entry journal | `global_sum_cents` / entries / MM PnL | `0` (`PASS`) / `5720` / `$2988.43` |
| Throughput (`seed=42`, 120t) | Ticks/sec, mean / p95 step latency | `105.16 ticks/sec`, `9.508 ms` / `14.466 ms` |
| WebSocket bandwidth | Full snapshot vs delta frame | `80.49 KB` vs `12.35 KB` (84.7% reduction) |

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
