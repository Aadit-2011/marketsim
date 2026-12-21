# MarketSim v4 — Reproducible Benchmark Report

> **Generated:** 2026-12-21T17:09:14+00:00  
> **Mode:** deterministic offline simulation (zero live LLM API spend)  
> **Runtime:** Python 3.11.15 on Windows 10 · MarketSim `0.4.0`  
> **Profile:** `full` · Reproduce via `python benchmarks/run_benchmarks.py`

All numbers below come directly from deterministic offline `MarketSimulation` runs recorded in [`results.json`](results.json). No fabricated or external historical price data is used.

## 1. Calm-Market Stylized Facts (No External Shocks)

Configuration: 5 seeds `[42, 7, 101, 2027, 999]`, `200` ticks each, `auto_calendar=False`, `empty_book_observations = 0`.

| Symbol | Excess Kurtosis (mean ± std) | Vol Clustering ACF1 | Mid-Return ACF1 | Trade-Return ACF1 | Roll Spread (bps) | Skew | Jarque-Bera | Fat-Tail Pass | Vol-Cluster Pass |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: | :---: |
| **NVDA** | 2.06 ± 1.39 | 0.274 ± 0.085 | 0.152 | -0.378 | 45.4 | 0.33 | 57.6 | 4/5 | 5/5 |
| **SPY** | 2.98 ± 2.75 | 0.271 ± 0.045 | -0.081 | -0.425 | 56.4 | -0.10 | 139.2 | 5/5 | 5/5 |
| **GOLD** | 0.65 ± 0.64 | 0.143 ± 0.055 | 0.042 | -0.353 | 28.5 | 0.11 | 8.1 | 1/5 | 4/5 |
| **BTC** | 0.48 ± 0.65 | 0.233 ± 0.103 | 0.292 | -0.391 | 42.0 | 0.04 | 7.2 | 2/5 | 5/5 |

## 2. Crisis Calibration Check vs `CALIBRATION.md`

Configuration: `seed=42`, `20` calm warmup ticks, preset injected, `80` post-shock ticks (`auto_calendar=False`).

### `war_hormuz` (target: `ALL`, max VIX: `85.4`, halts: `3`, liqs: `33`, hash: `7ac9a81424e55b34`)

| Asset | FV Initial | FV End | Trade End | Trade Min / Max | `CALIBRATION.md` Target |
| :--- | ---: | ---: | ---: | ---: | :--- |
| **OIL** | +14.50% | +29.93% | +26.29% | +0.00% / +50.32% | +12.0% (initial +15.5% spike) |
| **LMT** | +3.80% | +15.57% | +13.28% | +0.00% / +26.49% | +3.8% -> +8.5% delayed |
| **GOLD** | +5.60% | +12.87% | +11.63% | +0.00% / +22.05% | +5.5% |
| **TLT** | +3.20% | +6.67% | +1.47% | -1.17% / +18.96% | +3.2% |
| **SPY** | -3.23% | -5.12% | -4.47% | -10.25% / +4.26% | -3.6% |
| **NVDA** | -4.68% | -8.31% | -6.92% | -13.87% / +1.83% | -5.2% |

### `bank_crisis` (target: `JPM`, max VIX: `50.9`, halts: `0`, liqs: `22`, hash: `0a25a6290e221681`)

| Asset | FV Initial | FV End | Trade End | Trade Min / Max | `CALIBRATION.md` Target |
| :--- | ---: | ---: | ---: | ---: | :--- |
| **JPM** | -6.50% | -9.11% | -7.43% | -13.08% / +0.00% | -6.5% (delayed contagion) |
| **SPY** | -3.00% | -2.93% | -4.13% | -6.57% / +0.00% | -3.0% |
| **GOLD** | +6.50% | +8.67% | +7.17% | +0.00% / +18.06% | +6.5% |
| **TLT** | +4.50% | +4.42% | +4.29% | +0.00% / +10.19% | +4.5% |
| **BTC** | -4.20% | +3.52% | +1.85% | -3.98% / +10.22% | dip -4% -> +11% rebound |
| **OIL** | -3.49% | -1.08% | -0.62% | -5.06% / +0.00% | -3.5% |

### `ethical_scandal` (target: `TSLA`, max VIX: `50.6`, halts: `1`, liqs: `26`, hash: `b93c813d9034a25c`)

| Asset | FV Initial | FV End | Trade End | Trade Min / Max | `CALIBRATION.md` Target |
| :--- | ---: | ---: | ---: | ---: | :--- |
| **TSLA** | -13.50% | -20.61% | -18.88% | -24.97% / +0.00% | -13.5% initial + -7.5% delayed |
| **GOLD** | +2.97% | +6.03% | +3.27% | +0.00% / +12.86% | +2.2% |
| **TLT** | +2.16% | +2.71% | +5.91% | -0.58% / +5.91% | +1.6% |
| **SPY** | -3.24% | -4.68% | -3.70% | -6.26% / +0.00% | mild negative |

### `earnings_beat_weak_guide` (target: `NVDA`, max VIX: `30.2`, halts: `1`, liqs: `18`, hash: `c3c4f27ced532c5e`)

| Asset | FV Initial | FV End | Trade End | Trade Min / Max | `CALIBRATION.md` Target |
| :--- | ---: | ---: | ---: | ---: | :--- |
| **NVDA** | +3.50% | -9.44% | -9.55% | -13.82% / +4.85% | +3.5% initial -> -11.5% delayed fade |
| **SPY** | +0.84% | -2.34% | -5.70% | -5.70% / +1.75% | mild tech drag |

## 3. Circuit-Breaker A/B Experiment (`war_hormuz`)

Configuration: 3 seeds `[42, 7, 2027]`, `120` ticks, shock at `t=20`, `auto_calendar=False`.

| Mode | SPY Max Drawdown | NVDA Max Drawdown | SPY End Chg | NVDA End Chg | Max VIX | Halts | Liquidations |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **CB ON** | -11.43% ± 1.76% | -15.12% ± 1.33% | -4.21% | -7.44% | 85.40 | 3.33 | 33.00 |
| **CB OFF** | -10.30% ± 0.92% | -13.13% ± 1.61% | -3.45% | -5.65% | 85.40 | 0.00 | 29.00 |

## 4. Exact Invariants Audit

| Check | Result | Measured Evidence |
| :--- | :---: | :--- |
| **PureAI zero-oracle** | PASS | `fv_drift_symbols=0`, `MM=True`, `Val=True`, `Short=True` |
| **MOC closing-cross conservation** | PASS | `fills=2`, `cash+fee_err=0.0¢`, `share_err=0` |
| **Determinism (SHA-256 `tape_hash`)** | PASS | `seed=2027`, `ticks=40`, `276ec27ffcbd445b` == `276ec27ffcbd445b` |

## 5. Performance & WebSocket Bandwidth Profile

Configuration: `seed=42`, `15` warmup ticks, `120` measured ticks.

| Metric | Value |
| :--- | ---: |
| Throughput | **122.83 ticks/sec** |
| Mean step latency | 8.140 ms |
| p95 step latency | 12.469 ms |
| Max step latency | 21.048 ms |
| WS full snapshot payload | 73.74 KB |
| WS delta payload | 12.20 KB |
| Bandwidth reduction (delta vs full) | **83.5%** |
