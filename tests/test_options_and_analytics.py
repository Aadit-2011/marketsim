import math

from marketsim.engine.analytics import correlation_matrix, stylized_facts
from marketsim.engine.options import bs_price_and_greeks, build_term_chains


def test_put_call_parity_approximately_holds():
    s, k, t, sig, r = 140.0, 140.0, 30 / 365.0, 0.35, 0.042
    c, cd, cg, _, _ = bs_price_and_greeks(s, k, t, sig, r, "CALL")
    p, pd, _, _, _ = bs_price_and_greeks(s, k, t, sig, r, "PUT")
    lhs = c - p
    rhs = s - k * math.exp(-r * t)
    assert abs(lhs - rhs) < 0.02
    assert 0.48 < cd < 0.65 and -0.55 < pd < -0.35 and cg > 0


def test_term_chains_have_three_expiries_and_gex():
    chains, gex, prof = build_term_chains("NVDA", 140.0, 0.42, 0.6)
    assert set(chains.keys()) == {"7", "21", "60"}
    assert len(chains["21"]) == 7
    assert len(prof) == 7
    assert gex < 0


def test_correlation_matrix_and_stylized_facts():
    r_a = [0.01, -0.02, 0.015, -0.005, 0.04, -0.05, 0.002, -0.001, 0.003, -0.004, 0.06, -0.07] * 3
    r_b = [-x for x in r_a]
    cm = correlation_matrix(["NVDA", "GOLD"], {"NVDA": r_a, "GOLD": r_b})
    assert cm["matrix"][0][1] < -0.95
    facts = stylized_facts(r_a)
    assert facts["n"] == len(r_a)
    assert "excess_kurtosis" in facts and "jarque_bera" in facts
