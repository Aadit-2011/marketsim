# MarketSim v0.6.0 Reproducible Benchmark Report

> **Generated:** 2026-12-21T19:42:48+00:00  
> **Mode:** deterministic offline simulation (zero live LLM API spend)  
> **Runtime:** Python 3.11.15 on Windows 10 · MarketSim `0.6.0`  
> **Profile:** `full` · Reproduce via `python benchmarks/run_benchmarks.py`

All numbers below come directly from deterministic offline `MarketSimulation` runs recorded in [`results.json`](results.json). No fabricated or external historical price data is used.

## 1. Calm-Market Stylized Facts (No External Shocks)

Configuration: 5 seeds `[42, 7, 101, 2027, 999]`, `200` ticks each, `auto_calendar=False`, `empty_book_observations = 0`.

| Symbol | Excess Kurtosis (mean ± std) | Vol Clustering ACF1 | Mid-Return ACF1 | Trade-Return ACF1 | Roll Spread (bps) | Skew | Jarque-Bera | Fat-Tail Pass | Vol-Cluster Pass |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: | :---: |
| **NVDA** | -0.18 ± 0.20 | 0.125 ± 0.044 | -0.190 | -0.450 | 164.4 | 0.19 | 1.8 | 0/5 | 4/5 |
| **SPY** | 0.58 ± 0.46 | 0.104 ± 0.044 | -0.209 | -0.351 | 173.1 | -0.05 | 4.8 | 1/5 | 4/5 |
| **GOLD** | 0.34 ± 0.26 | 0.181 ± 0.066 | -0.029 | -0.469 | 33.3 | -0.12 | 3.3 | 0/5 | 5/5 |
| **BTC** | 1.46 ± 0.96 | 0.183 ± 0.050 | 0.326 | -0.276 | 36.3 | 0.15 | 31.4 | 3/5 | 5/5 |

## 2. Crisis Calibration Check vs `CALIBRATION.md`

Configuration: `seed=42`, `20` calm warmup ticks, preset injected, `80` post-shock ticks (`auto_calendar=False`).

### `war_hormuz` (target: `ALL`, max VIX: `85.4`, halts: `5`, liqs: `44`, hash: `27cd38071757cb31`)

| Asset | FV Initial | FV End | Trade End | Trade Min / Max | `CALIBRATION.md` Target |
| :--- | ---: | ---: | ---: | ---: | :--- |
| **OIL** | +14.51% | +38.66% | +43.60% | +0.00% / +55.14% | +12.0% (initial +15.5% spike) |
| **LMT** | +3.80% | +18.04% | +10.34% | -4.01% / +11.55% | +3.8% -> +8.5% delayed |
| **GOLD** | +5.60% | +11.58% | +11.92% | -0.00% / +19.51% | +5.5% |
| **TLT** | +3.20% | +5.18% | +4.43% | -0.48% / +9.12% | +3.2% |
| **SPY** | -3.23% | -3.75% | -7.31% | -12.86% / +0.00% | -3.6% |
| **NVDA** | -4.68% | -6.16% | -11.32% | -15.06% / +0.00% | -5.2% |

### `bank_crisis` (target: `JPM`, max VIX: `69.5`, halts: `0`, liqs: `40`, hash: `416c5ada2c74f139`)

| Asset | FV Initial | FV End | Trade End | Trade Min / Max | `CALIBRATION.md` Target |
| :--- | ---: | ---: | ---: | ---: | :--- |
| **JPM** | -6.50% | -7.12% | -12.23% | -14.74% / +1.31% | -6.5% (delayed contagion) |
| **SPY** | -3.00% | -1.01% | -9.62% | -10.83% / +0.00% | -3.0% |
| **GOLD** | +6.50% | +8.87% | +7.43% | +0.00% / +16.76% | +6.5% |
| **TLT** | +4.50% | +5.01% | +5.87% | +0.00% / +6.99% | +4.5% |
| **BTC** | -4.20% | +5.02% | +6.25% | -7.54% / +12.10% | dip -4% -> +11% rebound |
| **OIL** | -3.50% | -2.37% | -3.29% | -4.49% / +0.00% | -3.5% |

### `ethical_scandal` (target: `TSLA`, max VIX: `69.4`, halts: `1`, liqs: `37`, hash: `784cf6c6a56c0259`)

| Asset | FV Initial | FV End | Trade End | Trade Min / Max | `CALIBRATION.md` Target |
| :--- | ---: | ---: | ---: | ---: | :--- |
| **TSLA** | -13.50% | -21.81% | -25.76% | -27.09% / +0.00% | -13.5% initial + -7.5% delayed |
| **GOLD** | +2.97% | +4.24% | +3.96% | +0.00% / +11.18% | +2.2% |
| **TLT** | +2.16% | +2.20% | +2.30% | +0.00% / +2.86% | +1.6% |
| **SPY** | -3.24% | -5.20% | -10.96% | -12.13% / +0.00% | mild negative |

### `earnings_beat_weak_guide` (target: `NVDA`, max VIX: `60.2`, halts: `0`, liqs: `38`, hash: `ab8071cd747eb41a`)

| Asset | FV Initial | FV End | Trade End | Trade Min / Max | `CALIBRATION.md` Target |
| :--- | ---: | ---: | ---: | ---: | :--- |
| **NVDA** | +3.50% | -6.30% | -9.92% | -11.50% / +3.62% | +3.5% initial -> -11.5% delayed fade |
| **SPY** | +0.84% | +2.52% | -7.51% | -7.60% / +1.03% | mild tech drag |

## 3. Circuit-Breaker A/B Experiment (`war_hormuz`)

Configuration: 3 seeds `[42, 7, 2027]`, `120` ticks, shock at `t=20`, `auto_calendar=False`.

| Mode | SPY Max Drawdown | NVDA Max Drawdown | SPY End Chg | NVDA End Chg | Max VIX | Halts | Liquidations |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **CB ON** | -14.31% ± 0.96% | -18.37% ± 0.72% | -10.11% | -14.41% | 85.40 | 4.00 | 53.33 |
| **CB OFF** | -14.65% ± 0.60% | -19.03% ± 1.44% | -9.11% | -14.16% | 85.40 | 0.00 | 60.00 |

## 4. Exact Invariants Audit

| Check | Result | Measured Evidence |
| :--- | :---: | :--- |
| **PureAI zero-oracle** | PASS | `fv_drift_symbols=0`, `MM=True`, `Val=True`, `Short=True` |
| **MOC closing-cross conservation** | PASS | `fills=2`, `cash+fee_err=0.0c`, `share_err=0` |
| **SFC double-entry journal** | PASS | `global_sum_cents=0`, `entries=5346`, `mm_pnl=$4272.07` |
| **Determinism (SHA-256 `tape_hash`)** | PASS | `seed=2027`, `ticks=40`, `09a5680177d2e9af` == `09a5680177d2e9af` |

## 5. Performance & WebSocket Bandwidth Profile

Configuration: `seed=42`, `15` warmup ticks, `120` measured ticks.

| Metric | Value |
| :--- | ---: |
| Throughput | **105.04 ticks/sec** |
| Mean step latency | 9.519 ms |
| p95 step latency | 13.699 ms |
| Max step latency | 22.714 ms |
| WS full snapshot payload | 80.08 KB |
| WS delta payload | 12.63 KB |
| Bandwidth reduction (delta vs full) | **84.2%** |
