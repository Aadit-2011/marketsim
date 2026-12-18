# Empirical Market Shock Calibration (`MarketSim v4`)

Preset shocks, cross-asset spillover matrices, and multi-act scenarios in `MarketSim v4` are anchored to documented historical cross-asset moves rather than arbitrary numbers.

| Event Archetype | Historical Benchmark | Observed Real-World Move | `MarketSim v4` Calibration |
| :--- | :--- | :--- | :--- |
| **Regional / banking stress** | SVB collapse (Mar 8-15, 2023) | `SPY` about `-3%` then recovered; `JPM` `-1%` to `-4%` (regionals `-20%+`); `GOLD` `+7%`; 2Y Treasury yield `-39 bps` (10Y `-40 bps`); `BTC` dipped on USDC panic then rallied `+20%` to `+30%`; `OIL` fell on recession risk. | `bank_crisis`: `JPM -6.5%` (delayed `-4%` contagion / backstop bounce), `SPY -3.0%`, `GOLD +6.5%`, `TLT +4.5%`, `BTC` dip `-4%` then `+11%` rebound, `OIL -3.5%`. |
| **Corporate ethics / fraud** | Volkswagen Dieselgate (Sep 2015) and Boeing 737 MAX warnings | Single-day `-20%` (VW), `-30%` to `-40%` multi-week; Boeing warning days around `-10%`. | `ethical_scandal`: target `-13.5%` immediate plus ESG divestment and delayed `-7.5%` probe/lawsuit follow-up; `GOLD +2.2%`, `TLT +1.6%`. |
| **Oil supply attack** | Abqaiq-Khurais Saudi strikes (Sep 2019, ~5.7M bbl/d offline) | Brent spiked `+19%` intraday and settled `+10%` to `+15%`. | `oil_supply_shock` / `war_hormuz`: `OIL +15.5%` initial (partial fade on SPR talks), `LMT +3.5%` then delayed `+6.5%`. |
| **Full-scale war onset** | Russia-Ukraine (Feb 24, 2022) | `LMT` `+2%` to `+3%` day 1, then `+18%` to `+20%` over the opening weeks; Brent above `$100`; `GOLD` above `$1,900`; equities initially fell then swung sharply. | `war_hormuz`: `OIL +12%`, `LMT +3.8%` (delayed `+8.5%`), `GOLD +5.5%`, `TLT +3.2%`, `SPY -3.6%`, `NVDA/TSLA -5.2%`. |
| **Panic volatility ceiling** | COVID-19 crash (Mar 16, 2020) | VIX closed `82.69` (intraday peak `85.47`). | `VIX` floor around `13-17`, persistent drawdown linkage, crisis ceiling `85.5`. |
| **Beat + weak guidance** | Micron FQ1 (Dec 18, 2026) | Record beat (+366% YoY), popped initially, then fell about `10%` on decelerating guidance and export headwinds. | `earnings_beat_weak_guide`: `+3.5%` initial pop, then delayed `-11.5%` fade on guidance compression. |
| **Retail gamma squeeze** | GameStop (Jan 2021) | High short interest, call gamma, and rising borrow fees drove a rapid squeeze followed by a steep unwind. | `short_squeeze` plus dynamic borrow spike (`20-80%` ann.) and dealer gamma hedging from live contract OI. |

> Note: Simulated ticker prices are illustrative scaled digital twins (`SPY`, `NVDA`, `AAPL`, `TSLA`, `JPM`, `LMT`, `GOLD`, `OIL`, `TLT`, `BTC`), not live market quotes or financial advice. See [benchmarks/REPORT.md](benchmarks/REPORT.md) for deterministic measured simulation outcomes versus these calibration targets.
