# MarketSim v4 — Reproducible Benchmark Report

> **Generated:** 2026-12-18T22:02:17+00:00  
> **Mode:** deterministic offline simulation (zero live LLM API spend)  
> **Runtime:** Python 3.11.15 on Windows 10 · MarketSim `0.4.0`  
> **Profile:** `full` · Reproduce via `python benchmarks/run_benchmarks.py`

All numbers below come directly from deterministic offline `MarketSimulation` runs recorded in [`results.json`](results.json). No fabricated or external historical price data is used.

## 1. Calm-Market Stylized Facts (No External Shocks)

Configuration: 5 seeds `[42, 7, 101, 2027, 999]`, `200` ticks each, `auto_calendar=False`, `empty_book_observations = 0`.

| Symbol | Excess Kurtosis (mean ± std) | Vol Clustering ACF1 | Mid-Return ACF1 | Trade-Return ACF1 | Roll Spread (bps) | Skew | Jarque-Bera | Fat-Tail Pass | Vol-Cluster Pass |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: | :---: |
| **NVDA** | 0.96 ± 0.31 | 0.242 ± 0.031 | 0.089 | -0.359 | 35.4 | 0.09 | 10.4 | 2/5 | 5/5 |
| **SPY** | 1.52 ± 1.73 | 0.264 ± 0.130 | -0.058 | -0.445 | 56.2 | -0.09 | 45.2 | 3/5 | 5/5 |
| **GOLD** | 0.48 ± 0.33 | 0.116 ± 0.071 | 0.019 | -0.368 | 26.8 | -0.19 | 5.2 | 1/5 | 3/5 |
| **BTC** | 0.70 ± 0.62 | 0.084 ± 0.055 | 0.312 | -0.272 | 31.6 | -0.17 | 10.9 | 1/5 | 3/5 |

## 2. Crisis Calibration Check vs `CALIBRATION.md`

Configuration: `seed=42`, `20` calm warmup ticks, preset injected, `80` post-shock ticks (`auto_calendar=False`).

### `war_hormuz` (target: `ALL`, max VIX: `85.4`, halts: `3`, liqs: `30`, hash: `60a6aa143b780053`)

| Asset | FV Initial | FV End | Trade End | Trade Min / Max | `CALIBRATION.md` Target |
| :--- | ---: | ---: | ---: | ---: | :--- |
| **OIL** | +14.50% | +34.57% | +46.14% | +0.00% / +52.14% | +12.0% (initial +15.5% spike) |
| **LMT** | +3.80% | +16.19% | +13.86% | -1.29% / +27.66% | +3.8% -> +8.5% delayed |
| **GOLD** | +5.60% | +11.05% | +10.57% | +0.00% / +20.82% | +5.5% |
| **TLT** | +3.20% | +6.23% | +4.59% | +0.00% / +18.07% | +3.2% |
| **SPY** | -3.23% | -4.81% | -0.99% | -8.22% / +1.35% | -3.6% |
| **NVDA** | -4.68% | -4.42% | -4.75% | -12.93% / +0.00% | -5.2% |

### `bank_crisis` (target: `JPM`, max VIX: `49.3`, halts: `1`, liqs: `17`, hash: `f4e239c3ac404601`)

| Asset | FV Initial | FV End | Trade End | Trade Min / Max | `CALIBRATION.md` Target |
| :--- | ---: | ---: | ---: | ---: | :--- |
| **JPM** | -6.50% | -6.47% | -5.61% | -9.36% / +0.00% | -6.5% (delayed contagion) |
| **SPY** | -3.00% | -1.33% | -2.38% | -7.32% / +0.00% | -3.0% |
| **GOLD** | +6.50% | +7.17% | +5.35% | +0.00% / +13.15% | +6.5% |
| **TLT** | +4.50% | +4.79% | +5.54% | +0.00% / +7.33% | +4.5% |
| **BTC** | -4.20% | +7.16% | +2.53% | -5.98% / +15.84% | dip -4% -> +11% rebound |
| **OIL** | -3.49% | -3.94% | -3.28% | -5.78% / +0.00% | -3.5% |

### `ethical_scandal` (target: `TSLA`, max VIX: `52.8`, halts: `1`, liqs: `22`, hash: `e98e9d2d154c7ed8`)

| Asset | FV Initial | FV End | Trade End | Trade Min / Max | `CALIBRATION.md` Target |
| :--- | ---: | ---: | ---: | ---: | :--- |
| **TSLA** | -13.50% | -21.59% | -20.17% | -26.92% / +0.00% | -13.5% initial + -7.5% delayed |
| **GOLD** | +2.97% | +4.82% | +3.66% | +0.00% / +11.89% | +2.2% |
| **TLT** | +2.16% | +3.25% | +3.45% | +0.00% / +3.56% | +1.6% |
| **SPY** | -3.24% | -3.11% | -3.59% | -5.37% / +0.00% | mild negative |

### `earnings_beat_weak_guide` (target: `NVDA`, max VIX: `38.8`, halts: `0`, liqs: `20`, hash: `97513b05944418f7`)

| Asset | FV Initial | FV End | Trade End | Trade Min / Max | `CALIBRATION.md` Target |
| :--- | ---: | ---: | ---: | ---: | :--- |
| **NVDA** | +3.50% | -12.63% | -11.66% | -14.96% / +5.58% | +3.5% initial -> -11.5% delayed fade |
| **SPY** | +0.84% | -3.19% | -4.59% | -5.69% / +3.58% | mild tech drag |

## 3. Circuit-Breaker A/B Experiment (`war_hormuz`)

Configuration: 3 seeds `[42, 7, 2027]`, `120` ticks, shock at `t=20`, `auto_calendar=False`.

| Mode | SPY Max Drawdown | NVDA Max Drawdown | SPY End Chg | NVDA End Chg | Max VIX | Halts | Liquidations |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **CB ON** | -9.22% ± 0.75% | -13.74% ± 1.43% | -2.53% | -6.10% | 85.40 | 3.67 | 31.00 |
| **CB OFF** | -10.69% ± 1.17% | -15.29% ± 1.21% | -4.23% | -6.78% | 85.40 | 0.00 | 30.67 |

## 4. Exact Invariants Audit

| Check | Result | Measured Evidence |
| :--- | :---: | :--- |
| **PureAI zero-oracle** | PASS | `fv_drift_symbols=0`, `MM=True`, `Val=True`, `Short=True` |
| **MOC closing-cross conservation** | PASS | `fills=2`, `cash+fee_err=0.0¢`, `share_err=0` |
| **Determinism (SHA-256 `tape_hash`)** | PASS | `seed=2027`, `ticks=40`, `52a1c46cf4821244` == `52a1c46cf4821244` |

## 5. Performance & WebSocket Bandwidth Profile

Configuration: `seed=42`, `15` warmup ticks, `120` measured ticks.

| Metric | Value |
| :--- | ---: |
| Throughput | **120.93 ticks/sec** |
| Mean step latency | 8.268 ms |
| p95 step latency | 12.205 ms |
| Max step latency | 14.069 ms |
| WS full snapshot payload | 48.82 KB |
| WS delta payload | 10.24 KB |
| Bandwidth reduction (delta vs full) | **79.0%** |
