from __future__ import annotations

import random
from dataclasses import dataclass

from .assets import ASSETS


@dataclass
class EarningsReport:
    symbol: str
    quarter: str
    eps_actual: float
    eps_est: float
    rev_billions: float
    rev_est_billions: float
    gross_margin_pct: float
    margin_delta_bps: int
    pe_ratio: float
    guidance: str        # "RAISED" | "IN_LINE" | "CUT"
    summary: str

    def to_dict(self) -> dict:
        return {
            "symbol": self.symbol,
            "quarter": self.quarter,
            "eps_actual": self.eps_actual,
            "eps_est": self.eps_est,
            "rev_b": self.rev_billions,
            "rev_est_b": self.rev_est_billions,
            "gm_pct": self.gross_margin_pct,
            "margin_delta_bps": self.margin_delta_bps,
            "pe": self.pe_ratio,
            "guidance": self.guidance,
            "summary": self.summary,
        }


_BASE_FUNDAMENTALS: dict[str, tuple[float, float, float, float]] = {
    # (eps_est, rev_b, gross_margin%, forward P/E)
    "NVDA": (1.12, 46.0, 74.5, 31.0),
    "AAPL": (2.15, 118.0, 46.2, 27.5),
    "TSLA": (0.88, 28.5, 18.8, 58.0),
    "JPM": (4.85, 44.5, 62.0, 12.6),
    "LMT": (7.10, 18.4, 24.5, 18.2),
}


def generate_earnings(symbol: str, quarter_num: int, rng: random.Random, force_trap: bool = False) -> EarningsReport:
    eps_e, rev_e, gm_b, pe_b = _BASE_FUNDAMENTALS.get(symbol, (2.0, 20.0, 40.0, 20.0))
    if force_trap:
        # Calibrated to Micron Dec 18, 2026: massive beat + decelerating guide!
        eps_surprise = rng.uniform(0.06, 0.16)
        rev_surprise = rng.uniform(0.03, 0.08)
        gm_delta = rng.randint(-280, -90)
        guidance = "CUT"
    else:
        eps_surprise = rng.gauss(0.02, 0.075)
        rev_surprise = rng.gauss(0.01, 0.04)
        gm_delta = int(round(rng.gauss(15, 110)))
        guidance = "RAISED" if eps_surprise > 0.04 and gm_delta > -20 else ("CUT" if eps_surprise < -0.03 or gm_delta < -80 else "IN_LINE")

    eps_a = round(eps_e * (1.0 + eps_surprise), 2)
    rev_a = round(rev_e * (1.0 + rev_surprise), 2)
    gm_a = round(max(8.0, gm_b + gm_delta / 100.0), 1)
    q_label = f"Q{((quarter_num - 1) % 4) + 1} FY27"
    pe_new = round(max(6.0, pe_b * (1.0 - eps_surprise * 0.45)), 1)
    beat_txt = "BEAT" if eps_a >= eps_e else "MISS"
    summary = (
        f"{symbol} {q_label} {beat_txt}: EPS ${eps_a:.2f} vs ${eps_e:.2f} ({eps_surprise*100:+.1f}%) | "
        f"Rev ${rev_a:.1f}B vs ${rev_e:.1f}B | GM {gm_a:.1f}% ({gm_delta:+d}bp) | Guide: {guidance} | Fwd P/E {pe_new:.1f}x"
    )
    return EarningsReport(symbol, q_label, eps_a, eps_e, rev_a, rev_e, gm_a, gm_delta, pe_new, guidance, summary)
