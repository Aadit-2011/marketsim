from marketsim.engine.assets import SYMBOLS
from marketsim.engine.sim import MarketSimulation


def test_multi_asset_determinism_and_index_arb():
    s1 = MarketSimulation(seed=2027)
    s2 = MarketSimulation(seed=2027)
    for t in range(30):
        if t == 10:
            s1.inject_preset("war_hormuz")
            s2.inject_preset("war_hormuz")
        s1.step()
        s2.step()
    assert s1.tape_hash() == s2.tape_hash()
    assert set(s1.assets.keys()) == set(SYMBOLS)
    assert any(a.species == "Index Arb" for a in s1.ledger.accounts.values())


def test_ethical_scandal_esg_and_gold_hedge():
    sim = MarketSimulation(seed=55)
    tsla0, gold0 = sim.assets["TSLA"].fair_value_ticks, sim.assets["GOLD"].fair_value_ticks
    ev = sim.inject_custom("TSLA CEO caught dumping toxic waste — unethical coverup & safety lies")
    assert ev["category"] == "ETHICS" and ev["primary_symbol"] == "TSLA"
    assert sim.assets["TSLA"].fair_value_ticks < tsla0
    assert sim.assets["GOLD"].fair_value_ticks > gold0
    assert any(e.kind == "ESG_EXIT" for e in sim.events)


def test_war_disruption_rotates_correctly():
    sim = MarketSimulation(seed=88)
    o0, l0, g0, s0 = [sim.assets[k].fair_value_ticks for k in ("OIL", "LMT", "GOLD", "SPY")]
    sim.inject_preset("war_hormuz")
    assert sim.assets["OIL"].fair_value_ticks > o0
    assert sim.assets["LMT"].fair_value_ticks > l0
    assert sim.assets["GOLD"].fair_value_ticks > g0
    assert sim.assets["SPY"].fair_value_ticks < s0


def test_rumor_has_lower_credibility_and_fades():
    sim = MarketSimulation(seed=77)
    nvda0 = sim.assets["NVDA"].fair_value_ticks
    ev = sim.inject_custom("NVDA surprise buyout rumor leaked on Twitter", target_symbol="NVDA", mode="rumor")
    assert ev["source"] == "rumor" and ev["credibility"] < 0.5
    assert sim.assets["NVDA"].fair_value_ticks != nvda0


def test_multi_act_scenario_runs_beats():
    sim = MarketSimulation(seed=12)
    sc = sim.start_scenario("ethics_contagion")
    assert sc is not None and sc["beats"] >= 3
    for _ in range(30):
        sim.step()
    assert len(sim.disruption_log) >= 2


def test_operator_limit_cancel_and_option_roundtrip():
    sim = MarketSimulation(seed=42)
    for _ in range(4):
        sim.step()
    ok, _ = sim.operator_order("NVDA", "BUY", 5, "LIMIT", limit_price=128.0)
    assert ok
    open_o = sim.assets["NVDA"].book.open_orders_for_agent("operator")
    assert len(open_o) == 1
    ok_c, _ = sim.operator_cancel("NVDA", open_o[0]["order_id"])
    assert ok_c
    strike = sim.assets["NVDA"].term_chains["21"][3]["strike"]
    ok_b, _ = sim.operator_option_order("NVDA", strike, "CALL", "BUY", 1, dte=21)
    assert ok_b
    ok_s, _ = sim.operator_option_order("NVDA", strike, "CALL", "SELL", 1, dte=21)
    assert ok_s
    assert len(sim.ledger.accounts["operator"].option_positions) == 0
