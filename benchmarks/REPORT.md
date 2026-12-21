# MarketSim v0.7.0 Reproducible Benchmark Report

> **Generated:** 2026-12-21T20:22:32+00:00  
> **Mode:** deterministic offline simulation (zero live LLM API spend)  
> **Runtime:** Python 3.11.15 on Windows 10 · MarketSim `0.7.0`  
> **Profile:** `full` · Reproduce via `python benchmarks/run_benchmarks.py`

All numbers below come directly from deterministic offline `MarketSimulation` runs recorded in [`results.json`](results.json). No fabricated or external historical price data is used.

## 1. Calm-Market Stylized Facts (No External Shocks)

Configuration: 5 seeds `[42, 7, 101, 2027, 999]`, `200` ticks each, `auto_calendar=False`, `empty_book_observations = 0`.

| Symbol | Excess Kurtosis (mean ± std) | Vol Clustering ACF1 | Mid-Return ACF1 | Trade-Return ACF1 | Roll Spread (bps) | Skew | Jarque-Bera | Fat-Tail Pass | Vol-Cluster Pass |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: | :---: |
| **NVDA** | 1.71 ± 0.58 | 0.285 ± 0.066 | -0.076 | -0.382 | 121.3 | 0.20 | 29.1 | 4/5 | 5/5 |
| **SPY** | 1.50 ± 0.89 | 0.228 ± 0.077 | -0.164 | -0.394 | 121.1 | 0.01 | 25.4 | 3/5 | 5/5 |
| **GOLD** | 0.58 ± 0.49 | 0.192 ± 0.048 | 0.044 | -0.426 | 31.1 | -0.03 | 6.0 | 1/5 | 5/5 |
| **BTC** | 0.63 ± 0.23 | 0.151 ± 0.120 | 0.315 | -0.292 | 29.5 | 0.08 | 5.7 | 0/5 | 4/5 |

## 2. Crisis Calibration Check vs `CALIBRATION.md`

Configuration: `seed=42`, `20` calm warmup ticks, preset injected, `80` post-shock ticks (`auto_calendar=False`).

### `war_hormuz` (target: `ALL`, max VIX: `58.5`, halts: `3`, liqs: `32`, hash: `af3d8fbed1bb6bec`)

| Asset | FV Initial | FV End | Trade End | Trade Min / Max | `CALIBRATION.md` Target |
| :--- | ---: | ---: | ---: | ---: | :--- |
| **OIL** | +14.50% | +34.47% | +30.40% | -0.42% / +48.85% | +12.0% (initial +15.5% spike) |
| **LMT** | +3.80% | +13.83% | +6.02% | -2.47% / +9.10% | +3.8% -> +8.5% delayed |
| **GOLD** | +5.60% | +12.99% | +9.56% | +0.00% / +21.61% | +5.5% |
| **TLT** | +3.20% | +6.67% | +6.58% | +0.00% / +16.44% | +3.2% |
| **SPY** | -3.23% | -6.45% | -8.07% | -9.49% / +2.20% | -3.6% |
| **NVDA** | -4.68% | -10.88% | -14.51% | -14.59% / +2.57% | -5.2% |

### `bank_crisis` (target: `JPM`, max VIX: `25.9`, halts: `0`, liqs: `23`, hash: `aeec9141e3344314`)

| Asset | FV Initial | FV End | Trade End | Trade Min / Max | `CALIBRATION.md` Target |
| :--- | ---: | ---: | ---: | ---: | :--- |
| **JPM** | -6.50% | -6.21% | +2.57% | -7.44% / +3.36% | -6.5% (delayed contagion) |
| **SPY** | -3.00% | -1.82% | +0.15% | -3.40% / +4.76% | -3.0% |
| **GOLD** | +6.50% | +7.02% | +2.52% | +0.00% / +15.78% | +6.5% |
| **TLT** | +4.50% | +3.91% | +4.70% | +0.00% / +5.81% | +4.5% |
| **BTC** | -4.20% | +9.58% | +6.62% | -7.54% / +15.52% | dip -4% -> +11% rebound |
| **OIL** | -3.50% | -2.98% | -3.68% | -6.80% / +0.00% | -3.5% |

### `ethical_scandal` (target: `TSLA`, max VIX: `28.4`, halts: `1`, liqs: `18`, hash: `4f84618bc8a1506d`)

| Asset | FV Initial | FV End | Trade End | Trade Min / Max | `CALIBRATION.md` Target |
| :--- | ---: | ---: | ---: | ---: | :--- |
| **TSLA** | -13.50% | -22.61% | -15.98% | -19.74% / +0.00% | -13.5% initial + -7.5% delayed |
| **GOLD** | +2.97% | +4.13% | +2.27% | +0.00% / +6.36% | +2.2% |
| **TLT** | +2.16% | +2.12% | +2.69% | +0.00% / +3.10% | +1.6% |
| **SPY** | -3.24% | -4.86% | -4.93% | -4.93% / +0.34% | mild negative |

### `earnings_beat_weak_guide` (target: `NVDA`, max VIX: `19.7`, halts: `0`, liqs: `25`, hash: `771304db3bcedb7a`)

| Asset | FV Initial | FV End | Trade End | Trade Min / Max | `CALIBRATION.md` Target |
| :--- | ---: | ---: | ---: | ---: | :--- |
| **NVDA** | +3.50% | -6.39% | -7.87% | -7.87% / +4.53% | +3.5% initial -> -11.5% delayed fade |
| **SPY** | +0.84% | +0.77% | -1.65% | -1.97% / +3.18% | mild tech drag |

## 3. Circuit-Breaker A/B Experiment (`war_hormuz`)

Configuration: 3 seeds `[42, 7, 2027]`, `120` ticks, shock at `t=20`, `auto_calendar=False`.

| Mode | SPY Max Drawdown | NVDA Max Drawdown | SPY End Chg | NVDA End Chg | Max VIX | Halts | Liquidations |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **CB ON** | -13.58% ± 0.34% | -16.60% ± 1.87% | -10.19% | -15.05% | 49.03 | 2.00 | 42.67 |
| **CB OFF** | -12.44% ± 1.37% | -16.26% ± 2.29% | -8.95% | -13.86% | 53.13 | 0.00 | 46.33 |

## 4. Exact Invariants Audit

| Check | Result | Measured Evidence |
| :--- | :---: | :--- |
| **PureAI zero-oracle** | PASS | `fv_drift_symbols=0`, `MM=True`, `Val=True`, `Short=True` |
| **MOC closing-cross conservation** | PASS | `fills=2`, `cash+fee_err=1.91e-06c`, `share_err=0` |
| **SFC double-entry journal** | PASS | `global_sum_cents=0`, `entries=5720`, `mm_pnl=$2988.43` |
| **Determinism (SHA-256 `tape_hash`)** | PASS | `seed=2027`, `ticks=40`, `3042cb8bc2a05b18` == `3042cb8bc2a05b18` |

## 5. Performance & WebSocket Bandwidth Profile

Configuration: `seed=42`, `15` warmup ticks, `120` measured ticks.

| Metric | Value |
| :--- | ---: |
| Throughput | **105.16 ticks/sec** |
| Mean step latency | 9.508 ms |
| p95 step latency | 14.466 ms |
| Max step latency | 17.566 ms |
| WS full snapshot payload | 80.49 KB |
| WS delta payload | 12.35 KB |
| Bandwidth reduction (delta vs full) | **84.7%** |
