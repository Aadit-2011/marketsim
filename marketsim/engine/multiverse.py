from __future__ import annotations

import copy
import time
from dataclasses import dataclass
from typing import Any, Optional

from .models import Side


@dataclass
class Checkpoint:
    checkpoint_id: str
    label: str
    tick: int
    seed: int
    created_at: float
    snapshot: Any


def _clone_sim(sim: Any) -> Any:
    """Deep-clone simulation preserving SHA-256 hash state while skipping DB/nested checkpoints."""
    memo: dict[int, Any] = {}
    if getattr(sim, "memory_db", None) is not None:
        memo[id(sim.memory_db)] = None
    if getattr(sim, "multiverse", None) is not None:
        memo[id(sim.multiverse)] = None
    if getattr(sim, "_hasher", None) is not None:
        memo[id(sim._hasher)] = sim._hasher.copy()
    snap = copy.deepcopy(sim, memo)
    return snap


class MultiverseManager:
    """Full-state checkpoints, 4-way parallel timeline comparisons, and controlled-RNG butterfly diffs."""

    def __init__(self, max_checkpoints: int = 8) -> None:
        self.max_checkpoints = max_checkpoints
        self.checkpoints: list[Checkpoint] = []
        self.last_timelines: Optional[dict] = None
        self.last_butterfly: Optional[dict] = None
        self._seq = 1

    def save_checkpoint(self, sim: Any, label: str = "") -> dict:
        cid = f"cp_{self._seq}"
        self._seq += 1
        snap = _clone_sim(sim)
        cp = Checkpoint(
            checkpoint_id=cid,
            label=(label or f"Day {(sim.tick // 130) + 1} · t{sim.tick}")[:48],
            tick=sim.tick,
            seed=sim.seed,
            created_at=time.time(),
            snapshot=snap,
        )
        self.checkpoints.append(cp)
        if len(self.checkpoints) > self.max_checkpoints:
            self.checkpoints.pop(0)
        return {"id": cp.checkpoint_id, "label": cp.label, "tick": cp.tick, "seed": cp.seed}

    def get_checkpoint(self, checkpoint_id: str) -> Optional[Checkpoint]:
        return next((c for c in self.checkpoints if c.checkpoint_id == checkpoint_id), None)

    def list_checkpoints(self) -> list[dict]:
        return [{"id": c.checkpoint_id, "label": c.label, "tick": c.tick, "seed": c.seed} for c in reversed(self.checkpoints)]

    def run_four_way(
        self,
        base_sim: Any,
        ticks: int = 80,
        checkpoint_id: Optional[str] = None,
        branches: Optional[list[dict]] = None,
    ) -> dict:
        """Clone one exact state into up to 4 parallel timelines and compare outcomes side-by-side."""
        cp = self.get_checkpoint(checkpoint_id) if checkpoint_id else None
        source = cp.snapshot if cp else base_sim
        defs = branches or [
            {"id": "baseline", "label": "Baseline (No Action)", "action": "none"},
            {"id": "rate_cut", "label": "Aggressive Rate Cut", "action": "rate_cut"},
            {"id": "bailout", "label": "Bank Bailout + QE", "action": "bailout"},
            {"id": "fiscal_tight", "label": "Austerity / Hike", "action": "tighten"},
        ]
        defs = defs[:4]
        results = []
        for b in defs:
            s = _clone_sim(source)
            s.params["auto_calendar"] = False
            act = b.get("action", "none")
            if act == "rate_cut":
                s.economy.cb.policy_rate_pct = max(0.0, s.economy.cb.policy_rate_pct - 2.0)
                s.economy.cb.regime = "EMPLOYMENT_DOVE"
                s.inject_preset("fed_cut_qe")
            elif act == "bailout":
                s.economy.central_bank_bailout(s.tick, amount_m=60000.0)
                s.inject_preset("fed_cut_qe")
            elif act == "tighten":
                s.economy.cb.policy_rate_pct = min(14.0, s.economy.cb.policy_rate_pct + 2.0)
                s.economy.gov.spending_idx = max(70.0, s.economy.gov.spending_idx - 15.0)
                s.inject_preset("fed_rate_hike")
            elif act == "oil_shock":
                s.inject_preset("war_hormuz")
            elif act == "bank_run":
                s.economy.apply_bank_shock(s.tick, severity=0.45)
                s.inject_preset("bank_crisis")

            spy0 = s.assets["SPY"].book.last_trade_ticks
            series = []
            for t in range(ticks):
                s.step()
                if t % 4 == 0 or t == ticks - 1:
                    spy_pct = ((s.assets["SPY"].book.last_trade_ticks / max(spy0, 1)) - 1.0) * 100.0
                    series.append({
                        "t": t + 1,
                        "spy_pct": round(spy_pct, 2),
                        "gdp": s.economy.gdp_growth_pct,
                        "unemp": s.economy.unemployment_pct,
                        "inf": s.economy.inflation_pct,
                        "vix": s.vix,
                        "stress": s.economy.financial_stress,
                    })
            spy_end = ((s.assets["SPY"].book.last_trade_ticks / max(spy0, 1)) - 1.0) * 100.0
            results.append({
                "id": b.get("id", act),
                "label": b.get("label", act),
                "spy_pct": round(spy_end, 2),
                "gdp_growth": s.economy.gdp_growth_pct,
                "unemployment": s.economy.unemployment_pct,
                "inflation": s.economy.inflation_pct,
                "bank_failures": sum(1 for bk in s.economy.banks if bk.failed),
                "debt_gdp": s.economy.gov.debt_gdp_pct,
                "vix": s.vix,
                "stress": s.economy.financial_stress,
                "liquidations": sum(a.liquidations_count for a in s.ledger.accounts.values()),
                "tape_hash": s.tape_hash(),
                "series": series,
            })
        self.last_timelines = {
            "base_tick": source.tick,
            "seed": source.seed,
            "ticks": ticks,
            "checkpoint": cp.checkpoint_id if cp else "live",
            "branches": results,
        }
        return self.last_timelines

    def run_butterfly(
        self,
        base_sim: Any,
        ticks: int = 80,
        perturbation: str = "one_order",
    ) -> dict:
        """Clone identical universe with controlled RNG, alter ONE tiny variable, measure divergence."""
        a = _clone_sim(base_sim)
        b = _clone_sim(base_sim)
        a.params["auto_calendar"] = False
        b.params["auto_calendar"] = False

        # Apply exactly ONE tiny perturbation to universe B.
        desc = "Whale buys 1 extra share of NVDA"
        if perturbation == "rate_nudge":
            b.economy.cb.policy_rate_pct = round(b.economy.cb.policy_rate_pct + 0.10, 2)
            desc = "Policy rate nudged +0.10% (10 bps)"
        elif perturbation == "tax_nudge":
            b.economy.gov.corp_tax_pct = round(b.economy.gov.corp_tax_pct + 0.5, 1)
            desc = "Corporate tax nudged +0.5%"
        elif perturbation == "bank_conf":
            b.economy.banks[0].confidence = max(10.0, b.economy.banks[0].confidence - 4.0)
            desc = "First National depositor confidence -4 pts"
        elif perturbation == "one_order":
            b.whale.queue_sweep("NVDA", Side.BUY, 1, slice_size=1)
        else:
            raise ValueError(f"Unknown perturbation '{perturbation}'")

        curve = []
        diverged_at: Optional[int] = None
        for t in range(ticks):
            a.step()
            b.step()
            pa = a.assets["NVDA"].book.last_trade_ticks
            pb = b.assets["NVDA"].book.last_trade_ticks
            sa = a.assets["SPY"].book.last_trade_ticks
            sb = b.assets["SPY"].book.last_trade_ticks
            nvda_diff_bps = ((pb - pa) / max(pa, 1)) * 10000.0
            spy_diff_bps = ((sb - sa) / max(sa, 1)) * 10000.0
            vix_diff = b.vix - a.vix
            if diverged_at is None and (abs(nvda_diff_bps) >= 5.0 or abs(spy_diff_bps) >= 2.0):
                diverged_at = t + 1
            if t % 2 == 0 or t == ticks - 1:
                curve.append({
                    "t": t + 1,
                    "nvda_diff_bps": round(nvda_diff_bps, 1),
                    "spy_diff_bps": round(spy_diff_bps, 1),
                    "vix_diff": round(vix_diff, 2),
                })

        self.last_butterfly = {
            "perturbation": perturbation,
            "description": desc,
            "base_tick": base_sim.tick,
            "seed": base_sim.seed,
            "ticks": ticks,
            "diverged_at_tick": diverged_at,
            "hash_a": a.tape_hash(),
            "hash_b": b.tape_hash(),
            "final_nvda_diff_bps": curve[-1]["nvda_diff_bps"] if curve else 0.0,
            "final_spy_diff_bps": curve[-1]["spy_diff_bps"] if curve else 0.0,
            "curve": curve,
        }
        return self.last_butterfly

    def ablate_event(self, base_sim: Any, node_id: int, ticks: int = 50) -> dict:
        """Forward counterfactual stress comparison: twin universes WITH vs WITHOUT re-applying event."""
        node = base_sim.economy.causal.get(node_id)
        if node is None:
            return {"error": f"Causal node #{node_id} not found"}
        a = _clone_sim(base_sim)
        b = _clone_sim(base_sim)
        a.params["auto_calendar"] = False
        b.params["auto_calendar"] = False
        spy0_a = a.assets["SPY"].book.last_trade_ticks
        spy0_b = b.assets["SPY"].book.last_trade_ticks
        # World A re-applies the recorded shock/policy forward; World B skips it.
        if node.kind == "BANK_RUN":
            a.economy.apply_bank_shock(a.tick, severity=0.40)
        elif node.kind == "RATE_MOVE":
            delta = float(node.state_delta.get("rate_pct", 0.5))
            a.economy.cb.policy_rate_pct = max(0.0, min(14.0, a.economy.cb.policy_rate_pct + delta))
        elif node.kind == "BAILOUT":
            a.economy.central_bank_bailout(a.tick, amount_m=50000.0)
        elif node.kind in {"SHOCK", "RUMOR"} and node.symbol in a.assets:
            a.inject_preset("war_hormuz" if "oil" in node.summary.lower() else "flash_crash", target_symbol=node.symbol)
        else:
            a.inject_preset("liquidity_vacuum", target_symbol=node.symbol if node.symbol in a.assets else "SPY")

        for _ in range(ticks):
            a.step()
            b.step()

        spy_a = (a.assets["SPY"].book.last_trade_ticks / max(spy0_a, 1) - 1.0) * 100.0
        spy_b = (b.assets["SPY"].book.last_trade_ticks / max(spy0_b, 1) - 1.0) * 100.0
        return {
            "node_id": node_id,
            "method": "forward_twin_reapplication",
            "kind": node.kind,
            "symbol": node.symbol,
            "summary": node.summary,
            "ticks": ticks,
            "with_event": {"spy_pct": round(spy_a, 2), "gdp": a.economy.gdp_growth_pct, "unemp": a.economy.unemployment_pct, "vix": a.vix, "bank_fails": sum(1 for x in a.economy.banks if x.failed)},
            "without_event": {"spy_pct": round(spy_b, 2), "gdp": b.economy.gdp_growth_pct, "unemp": b.economy.unemployment_pct, "vix": b.vix, "bank_fails": sum(1 for x in b.economy.banks if x.failed)},
            "delta": {
                "spy_pp": round(spy_a - spy_b, 2),
                "gdp_pp": round(a.economy.gdp_growth_pct - b.economy.gdp_growth_pct, 2),
                "unemp_pp": round(a.economy.unemployment_pct - b.economy.unemployment_pct, 2),
                "vix_diff": round(a.vix - b.vix, 1),
                "bank_fails_diff": sum(1 for x in a.economy.banks if x.failed) - sum(1 for x in b.economy.banks if x.failed),
            },
        }

    def run_montecarlo(self, base_sim: Any, n_runs: int = 16, ticks: int = 50, shock: str = "war_hormuz") -> dict:
        """Multi-seed Monte Carlo fan (p10 / p50 / p90) with zero LLM spend and zero live-sim clone race."""
        import statistics
        sim_cls = type(base_sim)
        base_seed = int(base_sim.seed)
        base_params = dict(base_sim.params)
        n = max(4, min(40, int(n_runs)))
        spy_ends, gdp_ends, unemp_ends, vix_ends, rec_cnt = [], [], [], [], 0
        for i in range(n):
            s = sim_cls(seed=base_seed + i * 31, use_memory_db=False)
            s.params.update(base_params)
            s.params["auto_calendar"] = False
            if shock:
                s.inject_preset(shock)
            for _ in range(ticks):
                s.step()
            spy_ends.append((s.assets["SPY"].book.last_trade_ticks / max(s.assets["SPY"].open_price_ticks, 1) - 1.0) * 100.0)
            gdp_ends.append(s.economy.gdp_growth_pct)
            unemp_ends.append(s.economy.unemployment_pct)
            vix_ends.append(s.vix)
            if s.economy.gdp_growth_pct < 0 or s.economy.recession_prob_pct > 50:
                rec_cnt += 1

        def pcts(vals: list[float]) -> dict:
            sv = sorted(vals)
            return {
                "p10": round(sv[max(0, int(len(sv) * 0.1))], 2),
                "p50": round(statistics.median(sv), 2),
                "p90": round(sv[min(len(sv) - 1, int(len(sv) * 0.9))], 2),
                "mean": round(sum(sv) / len(sv), 2),
            }

        return {
            "n_runs": n, "ticks": ticks, "shock": shock,
            "recession_share_pct": round((rec_cnt / n) * 100.0, 1),
            "spy_pct": pcts(spy_ends),
            "gdp_growth": pcts(gdp_ends),
            "unemployment": pcts(unemp_ends),
            "vix": pcts(vix_ends),
        }
