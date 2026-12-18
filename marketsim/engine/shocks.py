from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from .models import ShockEvent, Side


@dataclass(frozen=True)
class ShockTemplate:
    code: str
    title: str
    headline: str
    fair_value_delta_pct: float
    sentiment_delta: float
    vol_fear_delta: float
    mm_pull_ticks: int = 0
    delayed_delta_pct: float = 0.0
    delayed_after_ticks: int = 0
    whale_side: Optional[Side] = None
    whale_qty: int = 0


SHOCK_PRESETS: dict[str, ShockTemplate] = {
    "earnings_beat_weak_guide": ShockTemplate(
        code="earnings_beat_weak_guide",
        title="Beat + Weak Guide",
        headline="BREAKING: MSIM smashes EPS by +18%, rallies initially — analysts flag soft next-quarter margin guidance.",
        fair_value_delta_pct=0.035,
        sentiment_delta=0.65,
        vol_fear_delta=0.85,
        delayed_delta_pct=-0.085,
        delayed_after_ticks=14,
    ),
    "sec_probe": ShockTemplate(
        code="sec_probe",
        title="SEC Probe",
        headline="FLASH: Regulators open formal accounting inquiry into MSIM channel-stuffing allegations.",
        fair_value_delta_pct=-0.105,
        sentiment_delta=-0.95,
        vol_fear_delta=1.45,
        mm_pull_ticks=8,
        whale_side=Side.SELL,
        whale_qty=180,
    ),
    "short_squeeze": ShockTemplate(
        code="short_squeeze",
        title="Short Squeeze",
        headline="VIRAL: Retail desk spots massive short float & surprise institutional buyback authorization in MSIM.",
        fair_value_delta_pct=0.055,
        sentiment_delta=0.95,
        vol_fear_delta=1.10,
        whale_side=Side.BUY,
        whale_qty=220,
    ),
    "rate_shock": ShockTemplate(
        code="rate_shock",
        title="Rate Shock",
        headline="MACRO: Central bank surprises with hawkish +50 bps hike; real yields rip higher, risk-off across growth.",
        fair_value_delta_pct=-0.055,
        sentiment_delta=-0.65,
        vol_fear_delta=0.95,
        mm_pull_ticks=4,
    ),
    "flash_crash": ShockTemplate(
        code="flash_crash",
        title="Flash Crash",
        headline="TAPE ALERT: Massive unhedged institutional block sweeps bids; market makers step aside briefly.",
        fair_value_delta_pct=-0.035,
        sentiment_delta=-0.80,
        vol_fear_delta=1.70,
        mm_pull_ticks=12,
        whale_side=Side.SELL,
        whale_qty=380,
    ),
    "liquidity_vacuum": ShockTemplate(
        code="liquidity_vacuum",
        title="Liquidity Vacuum",
        headline="MICROSTRUCTURE: Primary market makers pull quotes amid abnormal toxic order-flow imbalance.",
        fair_value_delta_pct=0.0,
        sentiment_delta=-0.35,
        vol_fear_delta=1.80,
        mm_pull_ticks=24,
    ),
    "whale_buy": ShockTemplate(
        code="whale_buy",
        title="Whale Sweep Buy",
        headline="FLOW: Sovereign fund executes aggressive 320-share market buy sweep through the ask stack.",
        fair_value_delta_pct=0.015,
        sentiment_delta=0.45,
        vol_fear_delta=0.40,
        whale_side=Side.BUY,
        whale_qty=320,
    ),
    "whale_dump": ShockTemplate(
        code="whale_dump",
        title="Whale Dump",
        headline="FLOW: Distressed fund dumps 320-share block into thin bid liquidity.",
        fair_value_delta_pct=-0.015,
        sentiment_delta=-0.45,
        vol_fear_delta=0.55,
        whale_side=Side.SELL,
        whale_qty=320,
    ),
}

_BULL_WORDS = {
    "beat", "beats", "surge", "surges", "soar", "upgrade", "upgraded", "buyback",
    "record", "breakthrough", "deal", "approval", "approved", "cut", "cuts", "stimulus",
    "squeeze", "rally", "bullish", "boom", "partnership", "contract", "acquires", "profit",
    "raise", "raises", "guidance raised", "monster",
}
_BEAR_WORDS = {
    "miss", "misses", "probe", "fraud", "sec", "doj", "lawsuit", "ban", "tariff",
    "tariffs", "downgrade", "downgraded", "crash", "collapse", "hack", "breach",
    "recall", "default", "bankrupt", "short", "weak", "slump", "dump", "investigation",
    "hike", "inflation", "war", "sanction", "sanctions", "halt", "delay", "fire",
}


class ShockEngine:
    def __init__(self) -> None:
        self._next_id = 1
        self._delayed: list[tuple[int, float, str]] = []

    def reset(self) -> None:
        self._next_id = 1
        self._delayed.clear()

    def build_preset(self, code: str, tick: int) -> ShockEvent:
        tpl = SHOCK_PRESETS[code]
        ev = ShockEvent(
            shock_id=self._next_id,
            tick=tick,
            code=tpl.code,
            title=tpl.title,
            headline=tpl.headline,
            fair_value_delta_pct=tpl.fair_value_delta_pct,
            sentiment_delta=tpl.sentiment_delta,
            vol_fear_delta=tpl.vol_fear_delta,
            mm_pull_ticks=tpl.mm_pull_ticks,
            delayed_delta_pct=tpl.delayed_delta_pct,
            delayed_after_ticks=tpl.delayed_after_ticks,
            whale_side=tpl.whale_side,
            whale_qty=tpl.whale_qty,
            source="preset",
        )
        self._next_id += 1
        if ev.delayed_delta_pct and ev.delayed_after_ticks > 0:
            self._delayed.append(
                (tick + ev.delayed_after_ticks, ev.delayed_delta_pct, f"FOLLOW-UP ({tpl.title}): Secondary repricing hits fair value as desks digest full details.")
            )
        return ev

    def build_custom(self, headline: str, tick: int, bias: Optional[float] = None) -> ShockEvent:
        clean = headline.strip()[:220]
        words = {w.strip(".,!?:;\"'()").lower() for w in clean.split()}
        bull_hits = len(words & _BULL_WORDS)
        bear_hits = len(words & _BEAR_WORDS)

        if bias is None:
            raw = (bull_hits - bear_hits)
            if raw == 0:
                direction = 0.0
            else:
                direction = max(-1.0, min(1.0, raw * 0.45))
        else:
            direction = max(-1.0, min(1.0, float(bias)))

        # Custom headlines always inject a realistic volatility burst for LLM agents to debate.
        ev = ShockEvent(
            shock_id=self._next_id,
            tick=tick,
            code="custom_headline",
            title="Breaking Wire",
            headline=clean,
            fair_value_delta_pct=direction * 0.055,
            sentiment_delta=direction * 0.72,
            vol_fear_delta=0.65 + abs(direction) * 0.55,
            mm_pull_ticks=4 if abs(direction) >= 0.7 else 0,
            source="user",
        )
        self._next_id += 1
        return ev

    def pop_due_delayed(self, tick: int) -> list[tuple[float, str]]:
        due = [(delta, msg) for (t, delta, msg) in self._delayed if t <= tick]
        if due:
            self._delayed = [(t, delta, msg) for (t, delta, msg) in self._delayed if t > tick]
        return due

    @staticmethod
    def list_presets() -> list[dict]:
        return [
            {
                "code": tpl.code,
                "title": tpl.title,
                "headline": tpl.headline,
                "fv_delta_pct": round(tpl.fair_value_delta_pct * 100, 1),
            }
            for tpl in SHOCK_PRESETS.values()
        ]
