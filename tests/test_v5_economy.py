from marketsim.engine.economy import MacroEconomy
from marketsim.engine.sim import MarketSimulation
from marketsim.llm.personas import PERSONAS, persona_traits


def test_macro_economy_companies_banks_cb_and_indicators():
    econ = MacroEconomy()
    assert len(econ.companies) == 5
    assert len(econ.cohorts) == 4
    assert len(econ.banks) == 3
    ind = econ.indicators(vix=18.0, total_market_cap_m=5000000, avg_spread_bps=12.0, herd_idx=0.25, short_int_pct=7.5)
    assert len(ind) == 24

    # Bank shock lowers confidence; bailout stabilizes it and emits causal DAG nodes.
    c0 = econ.banks[0].confidence
    econ.apply_bank_shock(10, severity=0.72)
    assert econ.banks[0].confidence < c0
    econ.central_bank_bailout(12, amount_m=50000.0)
    assert any(b.emergency_borrowing_m > 0 for b in econ.banks)
    recent = econ.causal.recent(10)
    assert len(recent) >= 2
    chain = econ.causal.trace_chain(recent[0]["node_id"])
    assert len(chain) >= 1


def test_multiverse_four_way_and_butterfly_and_traits():
    sim = MarketSimulation(seed=42, use_memory_db=False)
    sim.params["auto_calendar"] = False
    for _ in range(12):
        sim.step()
    cp = sim.multiverse.save_checkpoint(sim, "pre-branch")
    tl = sim.multiverse.run_four_way(sim, ticks=20, checkpoint_id=cp["id"])
    assert len(tl["branches"]) == 4
    hashes = {b["tape_hash"] for b in tl["branches"]}
    assert len(hashes) >= 2

    bf = sim.multiverse.run_butterfly(sim, ticks=24, perturbation="one_order")
    assert len(bf["curve"]) >= 6

    for p in PERSONAS:
        tr = persona_traits(p)
        assert len(tr) == 9 and all(0 <= v <= 100 for v in tr.values())
