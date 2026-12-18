from __future__ import annotations

import math
from dataclasses import dataclass


def _norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _norm_pdf(x: float) -> float:
    return math.exp(-0.5 * x * x) / math.sqrt(2.0 * math.pi)


EXPIRIES = (7, 21, 60)


@dataclass
class OptionQuote:
    contract: str
    symbol: str
    kind: str
    strike: float
    dte_days: int
    iv: float
    price: float
    delta: float
    gamma: float
    theta: float
    vega: float
    dealer_oi: int

    def to_dict(self) -> dict:
        return {
            "contract": self.contract,
            "symbol": self.symbol,
            "kind": self.kind,
            "strike": round(self.strike, 2),
            "dte": self.dte_days,
            "iv_pct": round(self.iv * 100.0, 1),
            "price": round(self.price, 2),
            "delta": round(self.delta, 3),
            "gamma": round(self.gamma, 4),
            "theta": round(self.theta, 3),
            "vega": round(self.vega, 3),
            "oi": self.dealer_oi,
        }


def bs_price_and_greeks(
    spot: float,
    strike: float,
    t_years: float,
    sigma: float,
    rate: float = 0.042,
    kind: str = "CALL",
) -> tuple[float, float, float, float, float]:
    spot = max(0.01, spot)
    strike = max(0.01, strike)
    t = max(1.0 / 365.0, t_years)
    sig = max(0.08, min(2.8, sigma))
    sq = math.sqrt(t)
    d1 = (math.log(spot / strike) + (rate + 0.5 * sig * sig) * t) / (sig * sq)
    d2 = d1 - sig * sq

    nd1 = _norm_pdf(d1)
    gamma = nd1 / (spot * sig * sq)
    vega = (spot * nd1 * sq) / 100.0
    if kind == "CALL":
        price = spot * _norm_cdf(d1) - strike * math.exp(-rate * t) * _norm_cdf(d2)
        delta = _norm_cdf(d1)
        theta = (-(spot * nd1 * sig) / (2.0 * sq) - rate * strike * math.exp(-rate * t) * _norm_cdf(d2)) / 365.0
    else:
        price = strike * math.exp(-rate * t) * _norm_cdf(-d2) - spot * _norm_cdf(-d1)
        delta = _norm_cdf(d1) - 1.0
        theta = (-(spot * nd1 * sig) / (2.0 * sq) + rate * strike * math.exp(-rate * t) * _norm_cdf(-d2)) / 365.0
    return max(0.01, price), delta, gamma, theta, vega


def _strike_step(spot: float) -> float:
    if spot >= 20000:
        return 2500.0
    if spot >= 1000:
        return 50.0
    if spot >= 300:
        return 10.0
    if spot >= 100:
        return 5.0
    return 2.5


def build_chain(
    symbol: str,
    spot: float,
    base_iv: float,
    sentiment: float,
    dte_days: int = 21,
    risk_free: float = 0.042,
) -> tuple[list[dict], float, list[dict]]:
    """Build a 7-strike Call/Put chain, net dealer GEX ($), and strike GEX walls."""
    step = _strike_step(spot)
    atm = round(spot / step) * step
    strikes = [max(step, atm + k * step) for k in (-3, -2, -1, 0, 1, 2, 3)]
    term_mult = 1.08 if dte_days <= 7 else (1.0 if dte_days <= 21 else 0.93)
    t_years = dte_days / 365.0
    rows: list[dict] = []
    gex_profile: list[dict] = []
    net_gamma_notional = 0.0

    for k in strikes:
        moneyness = (k - spot) / max(spot, 1.0)
        # Realistic volatility smirk (steeper downside puts + squeeze call wing).
        skew = max(-0.07, min(0.36, (-moneyness * 0.52) + (abs(moneyness) ** 1.35) * 0.65))
        if sentiment > 0.30 and moneyness > 0:
            skew += 0.10 * sentiment
        iv = max(0.12, min(2.3, base_iv * term_mult + skew))

        call_px, cd, cg, ct, cv = bs_price_and_greeks(spot, k, t_years, iv, risk_free, "CALL")
        put_px, pd, pg, pt, pv = bs_price_and_greeks(spot, k, t_years, iv + 0.018, risk_free, "PUT")
        # Positive sentiment tilts crowd into OTM calls; panic tilts into puts.
        dist_w = max(0.25, 1.0 - abs(moneyness) * 2.2)
        call_oi = int(round(-(160 + 280 * max(0.0, sentiment)) * dist_w))
        put_oi = int(round(-(140 + 260 * max(0.0, -sentiment)) * dist_w))
        strike_gex = (call_oi * cg - put_oi * pg) * 100.0 * spot
        net_gamma_notional += (call_oi * cg + put_oi * pg) * 100.0 * spot

        c_id = f"{symbol}_{dte_days}D_{int(k)}C"
        p_id = f"{symbol}_{dte_days}D_{int(k)}P"
        rows.append(
            {
                "strike": round(k, 2),
                "dte": dte_days,
                "call": OptionQuote(c_id, symbol, "CALL", k, dte_days, iv, call_px, cd, cg, ct, cv, call_oi).to_dict(),
                "put": OptionQuote(p_id, symbol, "PUT", k, dte_days, iv + 0.018, put_px, pd, pg, pt, pv, put_oi).to_dict(),
            }
        )
        gex_profile.append({
            "strike": round(k, 2),
            "iv_pct": round(iv * 100.0, 1),
            "gex_m": round(strike_gex / 1_000_000.0, 2),
        })
    return rows, net_gamma_notional, gex_profile


def build_term_chains(symbol: str, spot: float, base_iv: float, sentiment: float) -> tuple[dict[str, list[dict]], float, list[dict]]:
    chains: dict[str, list[dict]] = {}
    main_gex = 0.0
    main_profile: list[dict] = []
    for dte in EXPIRIES:
        rows, gex, prof = build_chain(symbol, spot, base_iv, sentiment, dte_days=dte)
        chains[str(dte)] = rows
        if dte == 21:
            main_gex = gex
            main_profile = prof
    return chains, main_gex, main_profile
