from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class PublicEarningsReport:
    """Published quarterly fundamentals snapshot (ZERO intra-quarter look-ahead!)."""
    symbol: str
    quarter: int
    release_tick: int
    eps_q: float
    revenue_q_m: float
    net_income_q_m: float
    debt_m: float
    cash_m: float
    credit_rating: str
    rev_growth_yoy: float     # decimal, e.g. 0.08 = +8%
    dividend_yield_pct: float
    bankrupt: bool = False

    def to_dict(self) -> dict:
        return {
            "symbol": self.symbol,
            "quarter": self.quarter,
            "release_tick": self.release_tick,
            "eps_q": round(self.eps_q, 2),
            "revenue_q_m": round(self.revenue_q_m, 1),
            "net_income_q_m": round(self.net_income_q_m, 1),
            "debt_m": round(self.debt_m, 1),
            "cash_m": round(self.cash_m, 1),
            "credit_rating": self.credit_rating,
            "rev_growth_pct": round(self.rev_growth_yoy * 100.0, 1),
            "bankrupt": self.bankrupt,
        }


def compute_dcf_price(
    report: PublicEarningsReport,
    ten_year_yield_pct: float,
    credit_spread_bps: float,
    growth_bias: float = 0.0,
    erp_bias: float = 0.0,
    fallback_price: float = 100.0,
) -> float:
    """Public-information Gordon-Growth / excess-return intrinsic value estimate.

    Computes valuation strictly from released quarterly financials, live 10Y yield,
    credit spread, and idiosyncratic investor dispersion (growth_bias, erp_bias).
    """
    if report.bankrupt:
        return 0.01
    ann_eps = report.eps_q * 4.0
    if ann_eps <= 0.05:
        # Loss-making firm valued on distressed revenue / book floor.
        return max(1.0, fallback_price * 0.45)

    rf = max(0.005, ten_year_yield_pct / 100.0)
    lev_penalty = min(0.04, max(0.0, (report.debt_m - report.cash_m) / max(report.revenue_q_m * 12.0, 1.0)) * 0.025)
    erp = max(0.025, 0.042 + (credit_spread_bps / 10000.0) * 0.55 + lev_penalty + erp_bias)
    g = max(-0.04, min(rf + erp - 0.022, 0.032 + report.rev_growth_yoy * 0.25 + growth_bias))
    # Cap forward P/E cleanly to realistic bounds (4x..85x) so extreme rate shocks stay smooth.
    target_pe = max(4.0, min(85.0, 1.0 / max(0.012, (rf + erp - g))))
    return max(0.50, ann_eps * target_pe)
