from __future__ import annotations

import random

from hypothesis import given, settings, strategies as st

from marketsim.agents.rule_agents import FundamentalValueAgent, MomentumAgent
from marketsim.engine.accounting import AccountingJournal
from marketsim.engine.models import OrderRequest, OrderType, Side
from marketsim.engine.multiverse import MultiverseManager
from marketsim.engine.sim import MarketSimulation
from marketsim.engine.valuation import compute_dcf_price
from marketsim.llm.personas import PERSONAS
from marketsim.llm.scheduler import PersonaDecision


OPS = st.sampled_from([
    "wage",
    "consumption",
    "tax",
    "gov_spend",
    "loan_orig",
    "loan_repay",
    "loan_default",
    "interest",
    "dividend",
    "deposit_flight",
    "qe",
    "trade",
])


@settings(max_examples=80, deadline=None)
@given(
    seq=st.lists(
        st.tuples(OPS, st.integers(min_value=1, max_value=500_000_000), st.integers(min_value=0, max_value=2)),
        min_size=1,
        max_size=35,
    )
)
def test_hypothesis_accounting_journal_always_balanced(seq: list[tuple[str, int, int]]) -> None:
    """Every combination of double-entry sector operations preserves global_sum_cents == 0."""
    j = AccountingJournal()
    banks = ["bank_1", "bank_2", "bank_3"]
    firms = ["NVDA", "AAPL", "TSLA"]
    for tick, (op, amt, idx) in enumerate(seq, start=1):
        b = banks[idx]
        b2 = banks[(idx + 1) % 3]
        f = firms[idx]
        if op == "wage":
            j.record_wage(tick, f, "middle", amt)
        elif op == "consumption":
            j.record_consumption(tick, "middle", f, amt)
        elif op == "tax":
            j.record_tax(tick, f"firm:{f}:deposit", amt)
        elif op == "gov_spend":
            j.record_gov_spending(tick, "hh:lower:deposit", amt)
        elif op == "loan_orig":
            j.record_loan_origination(tick, b, f"firm:{f}", amt)
        elif op == "loan_repay":
            j.record_loan_repayment(tick, b, f"firm:{f}", amt)
        elif op == "loan_default":
            j.record_loan_default(tick, b, f"firm:{f}", amt)
        elif op == "interest":
            j.record_interest(tick, f"firm:{f}:deposit", f"bank:{b}:reserves", amt)
        elif op == "dividend":
            j.record_dividend(tick, f, "hh:high:deposit", amt)
        elif op == "deposit_flight":
            j.record_deposit_flight(tick, b, b2, amt)
        elif op == "qe":
            j.record_qe_purchase(tick, b, amt)
        elif op == "trade":
            fee = max(0, amt // 10_000)
            j.record_trade_settlement(tick, "operator", "mm_NVDA_1", amt, fee)
        assert j.global_sum_cents() == 0, f"Imbalance after {op} at tick {tick}: {j.global_sum_cents()}"
    assert j.is_balanced()
    assert j.total_entries >= len(seq)


def test_simulation_sfc_balance_under_shocks() -> None:
    sim = MarketSimulation(seed=42, use_memory_db=False)
    sim.params["auto_calendar"] = False
    for t in range(45):
        if t == 10:
            sim.economy.apply_bank_shock(sim.tick, severity=0.45)
        if t == 25:
            sim.economy.central_bank_bailout(sim.tick, amount_m=55000.0)
        sim.step()
        assert sim.economy.journal.global_sum_cents() == 0
    summary = sim.economy.journal.summary()
    assert summary["balanced"] is True
    assert summary["total_entries"] > 100
    assert len(summary["flows"]) > 0


def test_zero_lookahead_public_earnings_reports() -> None:
    sim = MarketSimulation(seed=7, use_memory_db=False)
    sim.params["auto_calendar"] = False
    # NVDA release_offset is 8; capture report after tick 12.
    for _ in range(12):
        sim.step()
    rep_after_release = sim.economy.public_reports["NVDA"]
    assert rep_after_release.release_tick == 8

    # Advance inside the same quarter; private revenue moves, public report MUST remain frozen.
    for _ in range(28):
        sim.step()
    assert sim.economy.public_reports["NVDA"] == rep_after_release
    assert sim.economy.companies["NVDA"].revenue_q_m != rep_after_release.revenue_q_m


def test_public_dcf_calibrated_and_rate_sensitive() -> None:
    sim = MarketSimulation(seed=42, use_memory_db=False)
    nvda = sim.assets["NVDA"]
    dcf0 = sim._public_dcf_ticks("NVDA")
    assert dcf0 is not None
    # At t=0 calibrated DCF matches opening price within 2 ticks (no fake tick-1 jump).
    assert abs(dcf0 - nvda.open_price_ticks) <= 2

    # Spike 10Y Treasury yield -> DCF valuation falls endogenously.
    sim.economy.ten_year_yield_pct += 3.0
    dcf_high_rate = sim._public_dcf_ticks("NVDA")
    assert dcf_high_rate is not None and dcf_high_rate < dcf0

    # Bankrupt report collapses DCF immediately.
    rep = sim.economy.public_reports["NVDA"]
    assert compute_dcf_price(rep, 4.0, 100.0) > 1.0
    from dataclasses import replace
    assert compute_dcf_price(replace(rep, bankrupt=True), 4.0, 100.0) == 0.01


def test_dead_hooks_wired_end_to_end() -> None:
    sim = MarketSimulation(seed=42, use_memory_db=False)
    sim.params["auto_calendar"] = False

    # 1) strategy_weights affects rule agent order sizing.
    view_low = sim.build_view("NVDA")
    view_low.fair_value_ticks = int(view_low.book.mid_ticks * 1.04)
    view_low.params["_public_dcf_ticks_NVDA"] = int(view_low.book.mid_ticks * 1.04)
    view_high = sim.build_view("NVDA")
    view_high.fair_value_ticks = view_low.fair_value_ticks
    view_high.params["_public_dcf_ticks_NVDA"] = view_low.params["_public_dcf_ticks_NVDA"]
    view_low.params["_strat_w_Hedge / Value"] = 0.5
    view_high.params["_strat_w_Hedge / Value"] = 1.6
    acc = sim.ledger.accounts["val_NVDA_1"]
    ord_low = FundamentalValueAgent("val_t", "Val", "NVDA").on_step(view_low, acc, random.Random(1)).orders
    ord_high = FundamentalValueAgent("val_t", "Val", "NVDA").on_step(view_high, acc, random.Random(1)).orders
    assert ord_low and ord_high and ord_high[0].qty > ord_low[0].qty

    # MomentumAgent respects strategy_weights too.
    mom_a = MomentumAgent("mom_t", "Mom", "NVDA")
    mom_b = MomentumAgent("mom_t", "Mom", "NVDA")
    view_low.ema_fast_ticks = view_low.ema_slow_ticks * 1.02
    view_high.ema_fast_ticks = view_low.ema_fast_ticks
    view_low.params["_strat_w_Quant Mom"] = 0.5
    view_high.params["_strat_w_Quant Mom"] = 1.6
    # Find a seed that triggers a breakout order cleanly.
    found = False
    for s in range(50):
        ol = mom_a.on_step(view_low, sim.ledger.accounts["mom_NVDA_1"], random.Random(s)).orders
        oh = mom_b.on_step(view_high, sim.ledger.accounts["mom_NVDA_1"], random.Random(s)).orders
        if ol and oh and ol[0].tag == "MOM_BRK" and oh[0].tag == "MOM_BRK":
            assert oh[0].qty >= ol[0].qty
            found = True
            break
    assert found

    # 2) outlet_trust evolves after 20+ ticks of directional claims.
    t0_trust = sim.economy.outlet_trust["global_wire"]
    sim.economy.queue_article(0, "global_wire", "Bull Call", "Body", "NVDA", 0.9, "NEWS", stance="BULL", price_at_pub=140.0)
    sim.economy.score_due_claims(25, {"NVDA": 160.0})
    assert sim.economy.outlet_trust["global_wire"] != t0_trust

    # 3) company.bankrupt triggers permanent LOB halt & debt write-off.
    tsla_co = sim.economy.companies["TSLA"]
    tsla_co.cash_m = -20000.0
    tsla_co.debt_m = tsla_co.market_cap_m * 3.0 + 50000.0
    lender_eq_before = next(b for b in sim.economy.banks if b.bank_id == tsla_co.lender_bank_id).equity_m
    for _ in range(8):
        sim.step()
    assert tsla_co.bankrupt is True
    assert sim.assets["TSLA"].halted_permanent is True
    tsla_snap = sim.assets["TSLA"].book.snapshot(depth=5)
    assert not tsla_snap.bids
    assert not tsla_snap.asks
    lender_eq_after = next(b for b in sim.economy.banks if b.bank_id == tsla_co.lender_bank_id).equity_m
    assert lender_eq_after < lender_eq_before
    assert sim.economy.journal.is_balanced()

    # 4) recorded_llm_decisions logs queued decisions.
    p = PERSONAS[0]
    sim.enqueue_llm_decision(PersonaDecision(
        persona=p, symbol="NVDA", stance="BULL", confidence=78,
        forum_post="Testing replay log", thought="Solid margins",
        action_summary="BUY 5 NVDA", orders=[OrderRequest(p.agent_id, p.species, Side.BUY, OrderType.MARKET, 5, symbol="NVDA")],
        option_trade=None, source="rule", model_used="test",
    ))
    assert len(sim.recorded_llm_decisions) == 1
    assert sim.recorded_llm_decisions[0]["symbol"] == "NVDA"


def test_ablation_and_montecarlo_and_scenario_init() -> None:
    sim = MarketSimulation(seed=42, use_memory_db=False)
    sim.params["auto_calendar"] = False
    res_init = sim.start_scenario("banking_liquidity_crunch")
    assert res_init and res_init["initialized"] is True
    assert sim.economy.cb.policy_rate_pct == 5.25
    assert sim.economy.banks[0].uninsured_share == 0.78

    node = sim.economy.causal.record(sim.tick, "BANK_RUN", "JPM", "Test deposit shock", "danger")
    mv = MultiverseManager()
    abl = mv.ablate_event(sim, node.node_id, ticks=24)
    assert "error" not in abl
    assert "delta" in abl
    assert abl["with_event"]["bank_fails"] >= abl["without_event"]["bank_fails"]

    mc = mv.run_montecarlo(sim, n_runs=6, ticks=20, shock="war_hormuz")
    assert mc["n_runs"] == 6
    for k in ("spy_pct", "gdp_growth", "unemployment", "vix"):
        assert mc[k]["p10"] <= mc[k]["p50"] <= mc[k]["p90"]
