from __future__ import annotations

import math

import pytest
from fastapi.testclient import TestClient

from marketsim.engine.disruptions import DisruptionEngine
from marketsim.engine.memory_db import PersonaMemoryDB
from marketsim.engine.multiverse import MultiverseManager
from marketsim.engine.options import build_chain
from marketsim.engine.sim import MarketSimulation
from marketsim.server.app import create_app


def test_bankrupt_stock_and_options_and_replay_rejected() -> None:
    sim = MarketSimulation(seed=42, use_memory_db=False)
    tsla = sim.assets["TSLA"]
    tsla.halted_permanent = True
    tsla.book.clear_all()
    sim._refresh_options_and_vix()

    ok, msg = sim.operator_order("TSLA", "BUY", 5, "LIMIT", limit_price=250.0)
    assert not ok and "bankrupt" in msg.lower()
    ok, msg = sim.operator_order("TSLA", "BUY", 5, "STOP", stop_price=250.0)
    assert not ok and "bankrupt" in msg.lower()
    ok, msg = sim.operator_option_order("TSLA", 260.0, "CALL", "BUY", 1, dte=21)
    assert not ok and "bankrupt" in msg.lower()
    with pytest.raises(ValueError, match="bankrupt"):
        sim.load_historical_csv("TSLA", "Date,Close\n2025-01-01,250\n2025-01-02,252\n")


def test_operator_flatten_closes_all_dte_options() -> None:
    sim = MarketSimulation(seed=42, use_memory_db=False)
    sim.selected_dte = 21
    for dte in (7, 21, 60):
        ok, _ = sim.operator_option_order("NVDA", 140.0, "CALL", "BUY", 1, dte=dte)
        assert ok
    assert len(sim.ledger.accounts["operator"].option_positions) == 3

    ok, msg = sim.operator_flatten_all()
    assert ok
    assert "NVDA_7D_140C" in msg and "NVDA_60D_140C" in msg
    assert sim.ledger.accounts["operator"].option_positions == {}


def test_invalid_order_and_option_inputs_rejected() -> None:
    sim = MarketSimulation(seed=42, use_memory_db=False)
    assert not sim.operator_order("NVDA", "BUY", 5, "LIMIT", limit_price=-10.0)[0]
    assert not sim.operator_order("NVDA", "BUY", 5, "STOP", stop_price=-10.0)[0]
    assert not sim.operator_order("NVDA", "SELL", 5, "TRAILING_STOP", trail_pct=-50.0)[0]
    assert not sim.operator_order("NVDA", "BUY", 5, "ICEBERG_YOLO")[0]
    assert not sim.operator_option_order("NVDA", 140.0, "CALL", "SHORT", 1, dte=21)[0]
    assert not sim.operator_option_order("NVDA", 99999.0, "CALL", "BUY", 1, dte=21)[0]
    assert not sim.operator_option_order("NVDA", 140.0, "CALL", "BUY", 1, dte=999)[0]


def test_options_put_call_parity_and_gex_sign_consistency() -> None:
    spot, rf, dte = 140.0, 0.05, 21
    rows, net_gex, prof = build_chain("NVDA", spot, 0.30, 0.1, dte_days=dte, risk_free=rf)
    assert abs(sum(r["gex_m"] for r in prof) - (net_gex / 1_000_000.0)) < 0.05
    t_yr = dte / 365.0
    for r in rows:
        k = r["strike"]
        c, p = r["call"]["price"], r["put"]["price"]
        assert r["call"]["iv_pct"] == r["put"]["iv_pct"]
        pcp_err = abs((c - p) - (spot - k * math.exp(-rf * t_yr)))
        assert pcp_err < 0.03, f"Put-call parity broken at K={k}: err={pcp_err}"


def test_bank_t0_balance_and_market_cap_unit_and_bailout_bounds() -> None:
    sim = MarketSimulation(seed=42, use_memory_db=False)
    for b in sim.economy.banks:
        assets = b.loans_m + b.reserves_m + b.bond_holdings_m
        liab_eq = b.deposits_m + b.equity_m
        assert abs(assets - liab_eq) < 0.1, f"{b.name} imbalanced: {assets} vs {liab_eq}"

    mkt_cap_m = sum(c.market_cap_m for c in sim.economy.companies.values())
    inds = sim.economy.indicators(sim.vix, mkt_cap_m, 10.0, 0.2, 5.0)
    mkt_val = next(i["value"] for i in inds if i["id"] == "mkt_cap")
    assert float(mkt_val.replace("$", "").replace("T", "").replace(",", "")) < 50.0

    # Bailout splits budget cleanly instead of giving 45% to every bank.
    before_res = sum(b.reserves_m for b in sim.economy.banks)
    sim.economy.central_bank_bailout(sim.tick, amount_m=55000.0)
    after_res = sum(b.reserves_m for b in sim.economy.banks)
    assert abs((after_res - before_res) - 55000.0) < 1.0


def test_journal_exch_fees_match_ledger() -> None:
    sim = MarketSimulation(seed=42, use_memory_db=False)
    sim.params["auto_calendar"] = False
    for _ in range(30):
        sim.step()
    j_fees = sim.economy.journal.balance_of("exch:fees")
    l_fees = sim.ledger.exchange_fees_cents
    assert j_fees > 0 and l_fees > 0
    # Integer cent rounding across fills may differ by a few cents, never 3.2x!
    ratio = j_fees / l_fees
    assert 0.85 <= ratio <= 1.15, f"Fee mismatch: journal={j_fees} vs ledger={l_fees}"


def test_nl_parser_word_boundaries_and_stemming() -> None:
    de = DisruptionEngine()
    ev = de.build_custom("NVDA invented free teleportation and went bankrupt", tick=1)
    assert ev.primary_symbol == "NVDA", f"Misclassified bankrupt as {ev.primary_symbol}"
    assert ev.impacts.get("NVDA", 0.0) < -0.02

    ev_c = de.build_custom("NVDA crashes on supply miss", tick=2)
    assert ev_c.impacts.get("NVDA", 0.0) < -0.02

    ev_e = de.build_custom("NVDA explodes higher on chip breakthrough", tick=3)
    assert ev_e.impacts.get("NVDA", 0.0) > 0.02


def test_calm_stability_and_svb_mtm_and_montecarlo_variance() -> None:
    sim = MarketSimulation(seed=42, use_memory_db=False)
    sim.params["auto_calendar"] = False
    for _ in range(200):
        sim.step()
    assert sim.vix < 70.0
    for c in sim.economy.companies.values():
        assert math.isfinite(c.cash_m) and math.isfinite(c.revenue_q_m)
        assert c.revenue_q_m > 0

    svb = MarketSimulation(seed=42, use_memory_db=False)
    svb.params["auto_calendar"] = False
    svb.start_scenario("banking_liquidity_crunch")
    for _ in range(12):
        svb.step()
    assert any(b.mtm_bond_loss_m > 0 for b in svb.economy.banks)

    mc = MultiverseManager().run_montecarlo(MarketSimulation(seed=42, use_memory_db=False), n_runs=8, ticks=32, shock="war_hormuz")
    assert mc["gdp_growth"]["p90"] > mc["gdp_growth"]["p10"]


def test_api_security_and_validation_and_ws_auth(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    monkeypatch.setenv("MARKETSIM_EXT_API_KEY", "secret-test-key")
    app = create_app()
    with TestClient(app) as client:
        assert client.post("/api/economy/bailout?amount_m=-50000").status_code == 400
        assert client.post("/api/economy/bailout?amount_m=1000000000").status_code == 400
        assert client.post("/api/economy/policy", json={"cb_regime": "BRRR"}).status_code == 400
        assert client.post("/api/disrupt", json={"headline": "Test", "mode": "hack"}).status_code == 400
        assert client.post("/api/multiverse/butterfly", json={"ticks": 20, "perturbation": "nope"}).status_code == 400
        assert client.get("/api/ext/tickers").status_code == 401
        assert client.get("/api/ext/tickers", headers={"X-API-Key": "secret-test-key"}).status_code == 200
        with pytest.raises(Exception):
            with client.websocket_connect("/ws/ext"):
                pass

    # Memory DB avoids doubled ticker strings.
    db = PersonaMemoryDB(tmp_path / "mem.db")
    db.record_decision("llm_dave", "GOLD", "BUY 15 GOLD", 2720.0, "hedge", "BULL")
    lines, _, _ = db.recent_context("llm_dave", limit=5)
    assert "GOLD GOLD" not in lines[0]
