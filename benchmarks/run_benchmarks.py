"""Reproducible offline benchmark suite for MarketSim v4.

Runs real deterministic MarketSim simulations (zero live LLM API spend) and
publishes measured metrics to ``benchmarks/results.json`` and
``benchmarks/REPORT.md``.

Usage:
    python benchmarks/run_benchmarks.py
    python benchmarks/run_benchmarks.py --quick
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import platform
import random
import statistics
import sys
import time
from pathlib import Path
from typing import Any

# Ensure repo root is importable when invoked as a script.
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from marketsim import __version__
from marketsim.agents.market_maker import MarketMakerAgent
from marketsim.agents.rule_agents import FundamentalValueAgent, ShortSellerAgent
from marketsim.engine.analytics import stylized_facts
from marketsim.engine.assets import SYMBOLS
from marketsim.engine.models import OrderRequest, OrderType, Side
from marketsim.engine.sim import MarketSimulation

DEFAULT_JSON = ROOT / "benchmarks" / "results.json"
DEFAULT_MD = ROOT / "benchmarks" / "REPORT.md"

DUMMY_LLM_STATUS = {
    "enabled": False,
    "mode": "offline",
    "provider": "none",
    "calls_ok": 0,
    "calls_failed": 0,
    "budget_calls_used": 0,
    "budget_tokens_used": 0,
}


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    k = (len(s) - 1) * (pct / 100.0)
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return s[int(k)]
    return s[f] + (s[c] - s[f]) * (k - f)


def _mean_std(values: list[float]) -> dict[str, float]:
    if not values:
        return {"mean": 0.0, "std": 0.0}
    mean = statistics.fmean(values)
    std = statistics.pstdev(values) if len(values) > 1 else 0.0
    return {"mean": round(mean, 4), "std": round(std, 4)}


def run_calm_stylized_facts(seeds: list[int], ticks: int, symbols: list[str]) -> dict[str, Any]:
    """Multi-seed calm-market stylized facts with auto_calendar=False and no shocks."""
    per_symbol_runs: dict[str, list[dict[str, Any]]] = {s: [] for s in symbols}
    empty_books = 0

    for seed in seeds:
        sim = MarketSimulation(seed=seed, use_memory_db=False)
        sim.params["auto_calendar"] = False
        for _ in range(ticks):
            sim.step()
            for sym in symbols:
                snap = sim.assets[sym].book.snapshot(depth=1)
                if not snap.bids or not snap.asks:
                    empty_books += 1

        for sym in symbols:
            m = sim.assets[sym].metrics
            facts = stylized_facts(list(m.returns), list(m.mid_returns))
            per_symbol_runs[sym].append(facts)

    summary: dict[str, dict[str, Any]] = {}
    metric_keys = [
        "excess_kurtosis",
        "vol_clustering_acf1",
        "mid_return_acf1",
        "return_acf1",
        "roll_spread_bps",
        "skew",
        "jarque_bera",
    ]
    for sym, runs in per_symbol_runs.items():
        agg: dict[str, Any] = {
            "n_runs": len(runs),
            "n_returns_per_run": runs[0]["n"] if runs else 0,
            "fat_tails_pass_count": sum(1 for r in runs if r["fat_tails_pass"]),
            "vol_cluster_pass_count": sum(1 for r in runs if r["vol_cluster_pass"]),
            "runs": runs,
        }
        for key in metric_keys:
            out_key = "trade_return_acf1" if key == "return_acf1" else key
            vals = [float(r[key]) for r in runs]
            agg[out_key] = _mean_std(vals)
        summary[sym] = agg

    return {
        "seeds": seeds,
        "ticks": ticks,
        "symbols": symbols,
        "empty_book_observations": empty_books,
        "by_symbol": summary,
    }


def run_crisis_calibration(seed: int, warm_ticks: int, post_ticks: int) -> dict[str, Any]:
    """Run preset shocks and compare real simulated asset moves against CALIBRATION.md."""
    cases = [
        {
            "name": "war_hormuz",
            "preset": "war_hormuz",
            "target_symbol": None,
            "tracked": ["OIL", "LMT", "GOLD", "TLT", "SPY", "NVDA"],
            "calibration_targets": {
                "OIL": "+12.0% (initial +15.5% spike)",
                "LMT": "+3.8% -> +8.5% delayed",
                "GOLD": "+5.5%",
                "TLT": "+3.2%",
                "SPY": "-3.6%",
                "NVDA": "-5.2%",
            },
        },
        {
            "name": "bank_crisis",
            "preset": "bank_crisis",
            "target_symbol": "JPM",
            "tracked": ["JPM", "SPY", "GOLD", "TLT", "BTC", "OIL"],
            "calibration_targets": {
                "JPM": "-6.5% (delayed contagion)",
                "SPY": "-3.0%",
                "GOLD": "+6.5%",
                "TLT": "+4.5%",
                "BTC": "dip -4% -> +11% rebound",
                "OIL": "-3.5%",
            },
        },
        {
            "name": "ethical_scandal",
            "preset": "ethical_scandal",
            "target_symbol": "TSLA",
            "tracked": ["TSLA", "GOLD", "TLT", "SPY"],
            "calibration_targets": {
                "TSLA": "-13.5% initial + -7.5% delayed",
                "GOLD": "+2.2%",
                "TLT": "+1.6%",
                "SPY": "mild negative",
            },
        },
        {
            "name": "earnings_beat_weak_guide",
            "preset": "earnings_beat_weak_guide",
            "target_symbol": "NVDA",
            "tracked": ["NVDA", "SPY"],
            "calibration_targets": {
                "NVDA": "+3.5% initial -> -11.5% delayed fade",
                "SPY": "mild tech drag",
            },
        },
    ]

    results: list[dict[str, Any]] = []
    for case in cases:
        sim = MarketSimulation(seed=seed, use_memory_db=False)
        sim.params["auto_calendar"] = False
        for _ in range(warm_ticks):
            sim.step()

        pre_last = {s: sim.assets[s].book.last_trade_ticks for s in case["tracked"]}
        pre_fv = {s: sim.assets[s].fair_value_ticks for s in case["tracked"]}

        sim.inject_preset(case["preset"], target_symbol=case["target_symbol"])
        fv_after_inject = {s: sim.assets[s].fair_value_ticks for s in case["tracked"]}

        max_vix = sim.vix
        min_last = dict(pre_last)
        max_last = dict(pre_last)
        for _ in range(post_ticks):
            sim.step()
            max_vix = max(max_vix, sim.vix)
            for s in case["tracked"]:
                px = sim.assets[s].book.last_trade_ticks
                if px < min_last[s]:
                    min_last[s] = px
                if px > max_last[s]:
                    max_last[s] = px

        moves: dict[str, dict[str, Any]] = {}
        for s in case["tracked"]:
            p0 = pre_last[s]
            f0 = pre_fv[s]
            p_end = sim.assets[s].book.last_trade_ticks
            f_end = sim.assets[s].fair_value_ticks
            moves[s] = {
                "fv_initial_pct": round(((fv_after_inject[s] / f0) - 1.0) * 100.0, 2) if f0 else 0.0,
                "fv_end_pct": round(((f_end / f0) - 1.0) * 100.0, 2) if f0 else 0.0,
                "trade_end_pct": round(((p_end / p0) - 1.0) * 100.0, 2) if p0 else 0.0,
                "trade_min_pct": round(((min_last[s] / p0) - 1.0) * 100.0, 2) if p0 else 0.0,
                "trade_max_pct": round(((max_last[s] / p0) - 1.0) * 100.0, 2) if p0 else 0.0,
                "target": case["calibration_targets"][s],
            }

        results.append({
            "scenario": case["name"],
            "preset_code": case["preset"],
            "target_symbol": case["target_symbol"] or "ALL",
            "max_vix": round(max_vix, 2),
            "halts": sum(1 for e in sim.events if e.kind == "HALT"),
            "liquidations": sum(a.liquidations_count for a in sim.ledger.accounts.values()),
            "tape_hash": sim.tape_hash(),
            "moves": moves,
        })

    return {
        "seed": seed,
        "warm_ticks": warm_ticks,
        "post_ticks": post_ticks,
        "cases": results,
    }


def _run_cb_single(seed: int, ticks: int, shock_tick: int, shock_code: str, cb_enabled: bool) -> dict[str, Any]:
    sim = MarketSimulation(seed=seed, use_memory_db=False)
    sim.params["circuit_breaker"] = cb_enabled
    sim.params["auto_calendar"] = False

    spy_open = sim.assets["SPY"].open_price_ticks
    nvda_open = sim.assets["NVDA"].open_price_ticks
    spy_peak = spy_open
    nvda_peak = nvda_open
    spy_max_dd = 0.0
    nvda_max_dd = 0.0
    max_vix = sim.vix

    for t in range(ticks):
        if t == shock_tick:
            sim.inject_preset(shock_code)
        sim.step()
        max_vix = max(max_vix, sim.vix)
        spy_px = sim.assets["SPY"].book.last_trade_ticks
        nvda_px = sim.assets["NVDA"].book.last_trade_ticks
        spy_peak = max(spy_peak, spy_px)
        nvda_peak = max(nvda_peak, nvda_px)
        spy_max_dd = min(spy_max_dd, (spy_px / spy_peak - 1.0) * 100.0)
        nvda_max_dd = min(nvda_max_dd, (nvda_px / nvda_peak - 1.0) * 100.0)

    return {
        "spy_chg_pct": round((sim.assets["SPY"].book.last_trade_ticks / spy_open - 1.0) * 100.0, 2),
        "nvda_chg_pct": round((sim.assets["NVDA"].book.last_trade_ticks / nvda_open - 1.0) * 100.0, 2),
        "spy_max_drawdown_pct": round(spy_max_dd, 2),
        "nvda_max_drawdown_pct": round(nvda_max_dd, 2),
        "max_vix": round(max_vix, 2),
        "end_vix": round(sim.vix, 2),
        "halts": sum(1 for e in sim.events if e.kind == "HALT"),
        "liquidations": sum(a.liquidations_count for a in sim.ledger.accounts.values()),
        "tape_hash": sim.tape_hash(),
    }


def run_circuit_breaker_ab(seeds: list[int], ticks: int, shock_tick: int = 20, shock_code: str = "war_hormuz") -> dict[str, Any]:
    """Circuit-breaker A/B experiment (CB ON vs OFF on war_hormuz)."""
    per_seed: list[dict[str, Any]] = []
    for seed in seeds:
        on_res = _run_cb_single(seed, ticks, shock_tick, shock_code, True)
        off_res = _run_cb_single(seed, ticks, shock_tick, shock_code, False)
        per_seed.append({"seed": seed, "cb_on": on_res, "cb_off": off_res})

    def _agg(side: str, key: str) -> dict[str, float]:
        return _mean_std([float(row[side][key]) for row in per_seed])

    summary = {
        side: {
            "spy_max_drawdown_pct": _agg(side, "spy_max_drawdown_pct"),
            "nvda_max_drawdown_pct": _agg(side, "nvda_max_drawdown_pct"),
            "spy_chg_pct": _agg(side, "spy_chg_pct"),
            "nvda_chg_pct": _agg(side, "nvda_chg_pct"),
            "max_vix": _agg(side, "max_vix"),
            "halts": _agg(side, "halts"),
            "liquidations": _agg(side, "liquidations"),
        }
        for side in ("cb_on", "cb_off")
    }

    return {
        "shock": shock_code,
        "shock_tick": shock_tick,
        "ticks": ticks,
        "seeds": seeds,
        "summary": summary,
        "per_seed": per_seed,
    }


def run_invariants_audit(seed: int = 42, det_ticks: int = 40) -> dict[str, Any]:
    """Audit PureAI zero-oracle, MOC cash+fee/share conservation, and determinism."""
    # 1) PureAI zero-oracle check
    sim_ai = MarketSimulation(seed=seed, use_memory_db=False)
    sim_ai.params["llm_only_discovery"] = True
    sim_ai.params["auto_calendar"] = False
    fv_before = {s: st.fair_value_ticks for s, st in sim_ai.assets.items()}
    sim_ai.inject_custom("NVDA major fraud coverup", target_symbol="NVDA", mode="news")
    for _ in range(10):
        sim_ai.step()
    fv_after = {s: st.fair_value_ticks for s, st in sim_ai.assets.items()}
    fv_drift_count = sum(1 for s in fv_before if fv_before[s] != fv_after[s])

    view_a = sim_ai.build_view("NVDA")
    view_b = sim_ai.build_view("NVDA")
    view_b.fair_value_ticks = view_a.fair_value_ticks * 3
    acc = sim_ai.ledger.accounts["mm_NVDA_1"]
    mm_same = (
        MarketMakerAgent("mm_t", "MM", "NVDA").on_step(view_a, acc, random.Random(1)).orders
        == MarketMakerAgent("mm_t", "MM", "NVDA").on_step(view_b, acc, random.Random(1)).orders
    )
    val_same = (
        FundamentalValueAgent("val_t", "Val", "NVDA").on_step(view_a, acc, random.Random(1)).orders
        == FundamentalValueAgent("val_t", "Val", "NVDA").on_step(view_b, acc, random.Random(1)).orders
    )
    short_same = (
        ShortSellerAgent("sh_t", "Sh", "NVDA").on_step(view_a, acc, random.Random(1)).orders
        == ShortSellerAgent("sh_t", "Sh", "NVDA").on_step(view_b, acc, random.Random(1)).orders
    )
    pure_ai_pass = (fv_drift_count == 0) and mm_same and val_same and short_same

    # 2) Direct MOC closing-cross cash+fee & share conservation
    sim_moc = MarketSimulation(seed=7, use_memory_db=False)
    st = sim_moc.assets["NVDA"]
    c0 = math.fsum(a.cash_cents for a in sim_moc.ledger.accounts.values()) + sim_moc.ledger.exchange_fees_cents
    sh0 = sum(a.shares_of("NVDA") for a in sim_moc.ledger.accounts.values())
    moc_orders = [
        OrderRequest("whale_1", "Whale / SWF", Side.BUY, OrderType.MARKET, 50, tag="MOC_BUY", symbol="NVDA"),
        OrderRequest("llm_arthur", "Big Mover / Fund", Side.SELL, OrderType.MARKET, 40, tag="MOC_SELL", symbol="NVDA"),
    ]
    clear_px_ticks, moc_fills = st.book.execute_closing_auction(moc_orders, tick=130)
    for f in moc_fills:
        sim_moc.ledger.apply_fill(f)
    c1 = math.fsum(a.cash_cents for a in sim_moc.ledger.accounts.values()) + sim_moc.ledger.exchange_fees_cents
    sh1 = sum(a.shares_of("NVDA") for a in sim_moc.ledger.accounts.values())
    cash_fee_error_cents = float(c1 - c0)
    share_error = int(sh1 - sh0)
    moc_pass = (len(moc_fills) >= 1) and (share_error == 0) and (abs(cash_fee_error_cents) < 1e-4)

    # 3) Determinism SHA-256 tape_hash repeat check
    hashes: list[str] = []
    for _ in range(2):
        s_det = MarketSimulation(seed=2027, use_memory_db=False)
        s_det.params["auto_calendar"] = False
        for t in range(det_ticks):
            if t == 10:
                s_det.inject_preset("war_hormuz")
            s_det.step()
        hashes.append(s_det.tape_hash())
    determinism_pass = hashes[0] == hashes[1]

    # 4) SFC Double-entry accounting balance across shocks & trading
    sim_sfc = MarketSimulation(seed=42, use_memory_db=False)
    sim_sfc.params["auto_calendar"] = False
    for t in range(40):
        if t == 12:
            sim_sfc.economy.apply_bank_shock(sim_sfc.tick, severity=0.4)
        sim_sfc.step()
    sfc_sum_cents = sim_sfc.economy.journal.global_sum_cents()
    sfc_pass = sfc_sum_cents == 0 and sim_sfc.economy.journal.total_entries > 0
    mm_pnl = round(sum(
        (a.equity_cents(sim_sfc._marks_cents(), sim_sfc._option_marks) - a.initial_equity_cents) / 100.0
        for aid, a in sim_sfc.ledger.accounts.items() if aid.startswith("mm_")
    ), 2)

    return {
        "pure_ai_zero_oracle": {
            "pass": pure_ai_pass,
            "fv_drift_symbols": fv_drift_count,
            "mm_oracle_invariant": mm_same,
            "value_oracle_invariant": val_same,
            "short_oracle_invariant": short_same,
        },
        "moc_closing_cross": {
            "pass": moc_pass,
            "clearing_price_ticks": clear_px_ticks,
            "fills": len(moc_fills),
            "cash_plus_fee_error_cents": round(cash_fee_error_cents, 8),
            "share_conservation_error": share_error,
        },
        "sfc_accounting": {
            "pass": sfc_pass,
            "global_sum_cents": sfc_sum_cents,
            "entries": sim_sfc.economy.journal.total_entries,
            "mm_aggregate_pnl_usd": mm_pnl,
        },
        "determinism": {
            "pass": determinism_pass,
            "seed": 2027,
            "ticks": det_ticks,
            "hash_run_1": hashes[0],
            "hash_run_2": hashes[1],
        },
        "all_pass": pure_ai_pass and moc_pass and sfc_pass and determinism_pass,
    }


def run_perf_and_bandwidth(seed: int = 42, warmup_ticks: int = 20, measured_ticks: int = 120) -> dict[str, Any]:
    """Measure ticks/sec, mean/p95 step latency (ms), and WS full vs delta payload KB."""
    sim = MarketSimulation(seed=seed, use_memory_db=False)
    sim.params["auto_calendar"] = False

    for _ in range(warmup_ticks):
        sim.step()

    step_ms: list[float] = []
    t_start = time.perf_counter()
    for _ in range(measured_ticks):
        t0 = time.perf_counter()
        sim.step()
        step_ms.append((time.perf_counter() - t0) * 1000.0)
    total_sec = time.perf_counter() - t_start

    full_payload = sim.ui_state(DUMMY_LLM_STATUS, running=True, speed=2, symbol="NVDA", dte=21, tf=3)
    delta_payload = sim.ui_delta(DUMMY_LLM_STATUS, running=True, speed=2, symbol="NVDA", dte=21, tf=3)
    full_bytes = len(json.dumps(full_payload, separators=(",", ":")).encode("utf-8"))
    delta_bytes = len(json.dumps(delta_payload, separators=(",", ":")).encode("utf-8"))

    return {
        "seed": seed,
        "warmup_ticks": warmup_ticks,
        "measured_ticks": measured_ticks,
        "total_sec": round(total_sec, 4),
        "ticks_per_sec": round(measured_ticks / max(total_sec, 1e-9), 2),
        "mean_step_ms": round(statistics.fmean(step_ms), 3),
        "p95_step_ms": round(_percentile(step_ms, 95), 3),
        "max_step_ms": round(max(step_ms), 3),
        "ws_full_kb": round(full_bytes / 1024.0, 2),
        "ws_delta_kb": round(delta_bytes / 1024.0, 2),
        "delta_reduction_pct": round((1.0 - (delta_bytes / max(full_bytes, 1))) * 100.0, 1),
    }


def render_report(data: dict[str, Any]) -> str:
    meta = data["meta"]
    calm = data["calm_stylized_facts"]
    cal = data["crisis_calibration"]
    ab = data["circuit_breaker_ab"]
    inv = data["invariants"]
    perf = data["performance"]

    lines: list[str] = [
        f"# MarketSim v{meta['version']} Reproducible Benchmark Report",
        "",
        f"> **Generated:** {meta['timestamp_utc']}  ",
        f"> **Mode:** {meta['mode']} (zero live LLM API spend)  ",
        f"> **Runtime:** Python {meta['python_version']} on {meta['platform']} · MarketSim `{meta['version']}`  ",
        f"> **Profile:** `{meta['profile']}` · Reproduce via `python benchmarks/run_benchmarks.py" + (" --quick`" if meta["profile"] == "quick" else "`"),
        "",
        "All numbers below come directly from deterministic offline `MarketSimulation` runs recorded in [`results.json`](results.json). No fabricated or external historical price data is used.",
        "",
        "## 1. Calm-Market Stylized Facts (No External Shocks)",
        "",
        f"Configuration: {len(calm['seeds'])} seeds `{calm['seeds']}`, `{calm['ticks']}` ticks each, `auto_calendar=False`, `empty_book_observations = {calm['empty_book_observations']}`.",
        "",
        "| Symbol | Excess Kurtosis (mean ± std) | Vol Clustering ACF1 | Mid-Return ACF1 | Trade-Return ACF1 | Roll Spread (bps) | Skew | Jarque-Bera | Fat-Tail Pass | Vol-Cluster Pass |",
        "| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: | :---: |",
    ]

    for sym in calm["symbols"]:
        row = calm["by_symbol"][sym]
        n = row["n_runs"]
        lines.append(
            f"| **{sym}** "
            f"| {row['excess_kurtosis']['mean']:.2f} ± {row['excess_kurtosis']['std']:.2f} "
            f"| {row['vol_clustering_acf1']['mean']:.3f} ± {row['vol_clustering_acf1']['std']:.3f} "
            f"| {row['mid_return_acf1']['mean']:.3f} "
            f"| {row['trade_return_acf1']['mean']:.3f} "
            f"| {row['roll_spread_bps']['mean']:.1f} "
            f"| {row['skew']['mean']:.2f} "
            f"| {row['jarque_bera']['mean']:.1f} "
            f"| {row['fat_tails_pass_count']}/{n} "
            f"| {row['vol_cluster_pass_count']}/{n} |"
        )

    lines.extend([
        "",
        "## 2. Crisis Calibration Check vs `CALIBRATION.md`",
        "",
        f"Configuration: `seed={cal['seed']}`, `{cal['warm_ticks']}` calm warmup ticks, preset injected, `{cal['post_ticks']}` post-shock ticks (`auto_calendar=False`).",
        "",
    ])

    for case in cal["cases"]:
        lines.extend([
            f"### `{case['scenario']}` (target: `{case['target_symbol']}`, max VIX: `{case['max_vix']}`, halts: `{case['halts']}`, liqs: `{case['liquidations']}`, hash: `{case['tape_hash']}`)",
            "",
            "| Asset | FV Initial | FV End | Trade End | Trade Min / Max | `CALIBRATION.md` Target |",
            "| :--- | ---: | ---: | ---: | ---: | :--- |",
        ])
        for sym, m in case["moves"].items():
            lines.append(
                f"| **{sym}** "
                f"| {m['fv_initial_pct']:+.2f}% "
                f"| {m['fv_end_pct']:+.2f}% "
                f"| {m['trade_end_pct']:+.2f}% "
                f"| {m['trade_min_pct']:+.2f}% / {m['trade_max_pct']:+.2f}% "
                f"| {m['target']} |"
            )
        lines.append("")

    s_on = ab["summary"]["cb_on"]
    s_off = ab["summary"]["cb_off"]
    lines.extend([
        "## 3. Circuit-Breaker A/B Experiment (`war_hormuz`)",
        "",
        f"Configuration: {len(ab['seeds'])} seeds `{ab['seeds']}`, `{ab['ticks']}` ticks, shock at `t={ab['shock_tick']}`, `auto_calendar=False`.",
        "",
        "| Mode | SPY Max Drawdown | NVDA Max Drawdown | SPY End Chg | NVDA End Chg | Max VIX | Halts | Liquidations |",
        "| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        f"| **CB ON** | {s_on['spy_max_drawdown_pct']['mean']:+.2f}% ± {s_on['spy_max_drawdown_pct']['std']:.2f}% | {s_on['nvda_max_drawdown_pct']['mean']:+.2f}% ± {s_on['nvda_max_drawdown_pct']['std']:.2f}% | {s_on['spy_chg_pct']['mean']:+.2f}% | {s_on['nvda_chg_pct']['mean']:+.2f}% | {s_on['max_vix']['mean']:.2f} | {s_on['halts']['mean']:.2f} | {s_on['liquidations']['mean']:.2f} |",
        f"| **CB OFF** | {s_off['spy_max_drawdown_pct']['mean']:+.2f}% ± {s_off['spy_max_drawdown_pct']['std']:.2f}% | {s_off['nvda_max_drawdown_pct']['mean']:+.2f}% ± {s_off['nvda_max_drawdown_pct']['std']:.2f}% | {s_off['spy_chg_pct']['mean']:+.2f}% | {s_off['nvda_chg_pct']['mean']:+.2f}% | {s_off['max_vix']['mean']:.2f} | {s_off['halts']['mean']:.2f} | {s_off['liquidations']['mean']:.2f} |",
        "",
        "## 4. Exact Invariants Audit",
        "",
        "| Check | Result | Measured Evidence |",
        "| :--- | :---: | :--- |",
        f"| **PureAI zero-oracle** | {'PASS' if inv['pure_ai_zero_oracle']['pass'] else 'FAIL'} | `fv_drift_symbols={inv['pure_ai_zero_oracle']['fv_drift_symbols']}`, `MM={inv['pure_ai_zero_oracle']['mm_oracle_invariant']}`, `Val={inv['pure_ai_zero_oracle']['value_oracle_invariant']}`, `Short={inv['pure_ai_zero_oracle']['short_oracle_invariant']}` |",
        f"| **MOC closing-cross conservation** | {'PASS' if inv['moc_closing_cross']['pass'] else 'FAIL'} | `fills={inv['moc_closing_cross']['fills']}`, `cash+fee_err={inv['moc_closing_cross']['cash_plus_fee_error_cents']}c`, `share_err={inv['moc_closing_cross']['share_conservation_error']}` |",
        f"| **SFC double-entry journal** | {'PASS' if inv['sfc_accounting']['pass'] else 'FAIL'} | `global_sum_cents={inv['sfc_accounting']['global_sum_cents']}`, `entries={inv['sfc_accounting']['entries']}`, `mm_pnl=${inv['sfc_accounting']['mm_aggregate_pnl_usd']}` |",
        f"| **Determinism (SHA-256 `tape_hash`)** | {'PASS' if inv['determinism']['pass'] else 'FAIL'} | `seed={inv['determinism']['seed']}`, `ticks={inv['determinism']['ticks']}`, `{inv['determinism']['hash_run_1']}` == `{inv['determinism']['hash_run_2']}` |",
        "",
        "## 5. Performance & WebSocket Bandwidth Profile",
        "",
        f"Configuration: `seed={perf['seed']}`, `{perf['warmup_ticks']}` warmup ticks, `{perf['measured_ticks']}` measured ticks.",
        "",
        "| Metric | Value |",
        "| :--- | ---: |",
        f"| Throughput | **{perf['ticks_per_sec']:.2f} ticks/sec** |",
        f"| Mean step latency | {perf['mean_step_ms']:.3f} ms |",
        f"| p95 step latency | {perf['p95_step_ms']:.3f} ms |",
        f"| Max step latency | {perf['max_step_ms']:.3f} ms |",
        f"| WS full snapshot payload | {perf['ws_full_kb']:.2f} KB |",
        f"| WS delta payload | {perf['ws_delta_kb']:.2f} KB |",
        f"| Bandwidth reduction (delta vs full) | **{perf['delta_reduction_pct']:.1f}%** |",
        "",
    ])
    return "\n".join(lines)


def run_suite(quick: bool = False) -> dict[str, Any]:
    calm_seeds = [42, 7] if quick else [42, 7, 101, 2027, 999]
    calm_ticks = 80 if quick else 200
    ab_seeds = [42] if quick else [42, 7, 2027]
    ab_ticks = 70 if quick else 120
    warm_ticks = 10 if quick else 20
    post_ticks = 45 if quick else 80
    perf_measured = 40 if quick else 120
    det_ticks = 20 if quick else 40

    results = {
        "meta": {
            "version": __version__,
            "profile": "quick" if quick else "full",
            "mode": "deterministic offline simulation",
            "timestamp_utc": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat(),
            "python_version": platform.python_version(),
            "platform": f"{platform.system()} {platform.release()}",
        },
        "calm_stylized_facts": run_calm_stylized_facts(calm_seeds, calm_ticks, ["NVDA", "SPY", "GOLD", "BTC"]),
        "crisis_calibration": run_crisis_calibration(seed=42, warm_ticks=warm_ticks, post_ticks=post_ticks),
        "circuit_breaker_ab": run_circuit_breaker_ab(ab_seeds, ticks=ab_ticks, shock_tick=20, shock_code="war_hormuz"),
        "invariants": run_invariants_audit(seed=42, det_ticks=det_ticks),
        "performance": run_perf_and_bandwidth(seed=42, warmup_ticks=15, measured_ticks=perf_measured),
    }
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run MarketSim v4 reproducible benchmarks.")
    parser.add_argument("--quick", action="store_true", help="Run a fast reduced-size benchmark profile for CI.")
    parser.add_argument("--out-json", type=Path, default=DEFAULT_JSON, help="Path to write JSON results.")
    parser.add_argument("--out-md", type=Path, default=DEFAULT_MD, help="Path to write Markdown report.")
    args = parser.parse_args(argv)

    t0 = time.perf_counter()
    results = run_suite(quick=args.quick)
    elapsed = time.perf_counter() - t0
    results["meta"]["suite_elapsed_sec"] = round(elapsed, 2)

    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(results, indent=2), encoding="utf-8")
    args.out_md.parent.mkdir(parents=True, exist_ok=True)
    args.out_md.write_text(render_report(results), encoding="utf-8")

    inv_ok = results["invariants"]["all_pass"]
    print(
        f"MarketSim benchmarks ({results['meta']['profile']}) completed in {elapsed:.2f}s | "
        f"invariants={'PASS' if inv_ok else 'FAIL'} | "
        f"json={args.out_json} | md={args.out_md}"
    )
    if not inv_ok:
        print("FAILED INVARIANTS:", json.dumps(results["invariants"], indent=2))
    return 0 if inv_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
