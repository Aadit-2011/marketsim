from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

from .assets import ASSETS, ASSET_MAP, SYMBOLS
from .models import DisruptionEvent, Side


@dataclass(frozen=True)
class DisruptionTemplate:
    code: str
    title: str
    category: str
    default_target: str
    headline: str
    fv_shock: float
    sentiment: float
    vol_fear: float
    mm_pull_ticks: int = 0
    esg_divest: bool = False
    delayed_pct: float = 0.0
    delayed_after: int = 0
    delayed_headline: str = ""
    whale_side: Optional[Side] = None
    whale_notional_mult: float = 0.0


DISRUPTION_PRESETS: dict[str, DisruptionTemplate] = {
    "ethical_scandal": DisruptionTemplate(
        code="ethical_scandal",
        title="Ethics Scandal",
        category="ETHICS",
        default_target="SELECTED",
        headline="INVESTIGATION (VW/Boeing-class): Leaked internal files expose {SYM} covering up unethical labor & safety violations — ESG divestment begins.",
        fv_shock=-0.135,
        sentiment=-0.95,
        vol_fear=1.45,
        mm_pull_ticks=4,
        esg_divest=True,
        delayed_pct=-0.075,
        delayed_after=18,
        delayed_headline="FOLLOW-UP: Pension & ESG funds dump {SYM}; federal probe & class-action suits widen.",
        whale_side=Side.SELL,
        whale_notional_mult=11.0,
    ),
    "war_hormuz": DisruptionTemplate(
        code="war_hormuz",
        title="Hormuz War",
        category="WAR",
        default_target="ALL",
        headline="GEOPOLITICS (Abqaiq/2022-class): Naval clash closes Strait of Hormuz — crude oil spikes, defence & gold surge as equities sell off.",
        fv_shock=-0.038,
        sentiment=-0.88,
        vol_fear=1.55,
        mm_pull_ticks=4,
        delayed_pct=-0.022,
        delayed_after=16,
        delayed_headline="FOLLOW-UP: Tanker insurance triples; NATO lifts defence orders (LMT) & crude stays elevated.",
    ),
    "fed_rate_hike": DisruptionTemplate(
        code="fed_rate_hike",
        title="Fed +50bps Hike",
        category="MACRO",
        default_target="ALL",
        headline="FED SHOCK: Central bank delivers surprise +50 bps hike citing sticky inflation; yields spike, TLT & growth tech tumble.",
        fv_shock=-0.045,
        sentiment=-0.72,
        vol_fear=1.10,
    ),
    "fed_cut_qe": DisruptionTemplate(
        code="fed_cut_qe",
        title="Fed Cut + QE",
        category="MACRO",
        default_target="ALL",
        headline="FED PIVOT: Emergency rate cut & liquidity backstop unleashed — equities, gold, bonds and BTC catch massive bid.",
        fv_shock=0.048,
        sentiment=0.82,
        vol_fear=0.15,
    ),
    "earnings_beat_weak_guide": DisruptionTemplate(
        code="earnings_beat_weak_guide",
        title="Beat + Weak Guide",
        category="EARNINGS",
        default_target="SELECTED",
        headline="EARNINGS (Micron-class): {SYM} smashes EPS consensus (+15%), rallies initially — guide cuts next-quarter margin slope.",
        fv_shock=0.035,
        sentiment=0.60,
        vol_fear=0.95,
        delayed_pct=-0.115,
        delayed_after=14,
        delayed_headline="REPRICING: Street slashes {SYM} price targets post-call; post-earnings fade accelerates.",
    ),
    "short_squeeze": DisruptionTemplate(
        code="short_squeeze",
        title="Short Squeeze",
        category="SQUEEZE",
        default_target="SELECTED",
        headline="VIRAL SQUEEZE: Surprise buyback + massive short interest in {SYM} sparks aggressive retail call buying & forced covering.",
        fv_shock=0.052,
        sentiment=0.95,
        vol_fear=1.10,
        whale_side=Side.BUY,
        whale_notional_mult=12.0,
    ),
    "bank_crisis": DisruptionTemplate(
        code="bank_crisis",
        title="Bank Run Fear",
        category="BANK",
        default_target="JPM",
        headline="CREDIT STRESS (SVB-class): Regional lender freezes withdrawals — contagion hits JPM, GOLD & TLT soar as BTC whipsaws.",
        fv_shock=-0.068,
        sentiment=-0.92,
        vol_fear=1.55,
        mm_pull_ticks=4,
        delayed_pct=0.0,
    ),
    "buyback_program": DisruptionTemplate(
        code="buyback_program",
        title="Buyback + Div",
        category="CAPITAL",
        default_target="SELECTED",
        headline="CAPITAL RETURN: {SYM} authorizes record $30B share buyback & hikes dividend +18% — steady TWAP bid enters book.",
        fv_shock=0.048,
        sentiment=0.78,
        vol_fear=0.35,
        whale_side=Side.BUY,
        whale_notional_mult=10.0,
    ),
    "gold_rush": DisruptionTemplate(
        code="gold_rush",
        title="Gold Supply Shock",
        category="SUPPLY",
        default_target="GOLD",
        headline="COMMODITIES: Central banks double bullion reserve targets after record sovereign demand surge — GOLD breaks higher.",
        fv_shock=0.068,
        sentiment=0.85,
        vol_fear=0.55,
        whale_side=Side.BUY,
        whale_notional_mult=9.0,
    ),
    "cyber_hack": DisruptionTemplate(
        code="cyber_hack",
        title="Major Cyber Breach",
        category="CYBER",
        default_target="SELECTED",
        headline="ALERT: Nation-state breach leaks core source code & customer records at {SYM}; systems temporarily halted.",
        fv_shock=-0.075,
        sentiment=-0.82,
        vol_fear=1.15,
        mm_pull_ticks=5,
        esg_divest=False,
    ),
    "liquidity_vacuum": DisruptionTemplate(
        code="liquidity_vacuum",
        title="Liquidity Vacuum",
        category="LIQUIDITY",
        default_target="SELECTED",
        headline="MICROSTRUCTURE: Primary market makers pull tight quotes on {SYM} amid toxic order-flow imbalance; spreads widen sharply.",
        fv_shock=-0.012,
        sentiment=-0.45,
        vol_fear=1.65,
        mm_pull_ticks=14,
    ),
    "flash_crash": DisruptionTemplate(
        code="flash_crash",
        title="Flash Crash",
        category="LIQUIDITY",
        default_target="SELECTED",
        headline="TAPE ALERT: Fat-finger institutional liquidation sweeps {SYM} bids; market makers step aside briefly.",
        fv_shock=-0.032,
        sentiment=-0.82,
        vol_fear=1.55,
        mm_pull_ticks=8,
        whale_side=Side.SELL,
        whale_notional_mult=18.0,
    ),
}

# Semantic lexicons fixing the v1 audit gap (catches ethics, toxic, lie, coverup, safety, war, tariff, etc.!)
_ETHICS_WORDS = {
    "unethical", "ethics", "scandal", "coverup", "cover-up", "toxic", "waste", "pollution",
    "dumping", "child", "labor", "labour", "slave", "slavery", "bribe", "bribery", "lie",
    "lied", "lies", "lying", "fraud", "faked", "falsified", "falsifying", "safety",
    "corrupt", "corruption", "whistleblower", "boycott", "abuse", "exploitation", "probe",
    "sec", "doj", "lawsuit", "sue", "sued", "fine", "fined", "regulatory", "regulator",
    "regulators", "illegal", "diverted", "smuggling", "insider", "resigns", "fired", "leaked",
    "recall", "defect", "deadly", "killed", "injury", "contamination", "harassment", "ban",
}
_WAR_WORDS = {
    "war", "missile", "missiles", "attack", "attacked", "strike", "airstrike", "invasion",
    "invade", "invades", "nuclear", "conflict", "hormuz", "strait", "tanker", "blockade",
    "sanction", "sanctions", "embargo", "nato", "military", "navy", "drone", "ceasefire",
    "terror", "coup", "escalation", "taiwan", "navy", "bomb", "bombed",
}
_BULL_WORDS = {
    "beat", "beats", "surge", "surges", "soar", "soars", "upgrade", "upgraded", "buyback",
    "record", "breakthrough", "deal", "approval", "approved", "stimulus", "squeeze", "rally",
    "bullish", "boom", "partnership", "contract", "acquire", "acquires", "profit", "raise",
    "raises", "pivot", "qe", "bailout", "discovery", "cure", "launch", "launches", "monster",
}
_BEAR_WORDS = {
    "miss", "misses", "crash", "collapse", "plunge", "dump", "slump", "weak", "downgrade",
    "downgraded", "default", "bankrupt", "bankruptcy", "recession", "layoffs", "hack",
    "hacked", "breach", "outage", "tariff", "tariffs", "inflation", "stagflation", "freeze",
    "halt", "shortage", "delay", "delayed", "debt", "crisis", "run", "panic", "selloff",
}
_RATE_HIKE_WORDS = {"hike", "hikes", "hawkish", "tighten", "tightening", "yield", "yields", "inflation", "cpi"}
_RATE_CUT_WORDS = {"cut", "cuts", "dovish", "easing", "qe", "stimulus", "pivot"}
_SUPPLY_DOWN_WORDS = {"opec", "pipeline", "shortage", "drought", "embargo", "closure", "closed", "mine"}
_SUPPLY_UP_WORDS = {"reserve", "reserves", "discovered", "discovery", "surplus", "glut", "oversupply"}


class DisruptionEngine:
    def __init__(self) -> None:
        self._next_id = 1
        self._delayed: list[tuple[int, dict[str, float], str, str]] = []

    def reset(self) -> None:
        self._next_id = 1
        self._delayed.clear()

    def _cross_asset_ripple(self, primary: str, category: str, base_shock: float) -> tuple[dict[str, float], dict[str, float]]:
        """Translate a primary event into realistic correlated moves across all 10 books."""
        impacts: dict[str, float] = {}
        sents: dict[str, float] = {}

        if category == "WAR":
            for a in ASSETS:
                if a.symbol == "OIL":
                    impacts[a.symbol] = 0.145 if base_shock < 0 else -0.065
                elif a.symbol == "LMT":
                    impacts[a.symbol] = 0.038 if base_shock < 0 else -0.035  # Day-1 realistic (+3.8%), delayed adds +8.5%!
                elif a.symbol == "GOLD":
                    impacts[a.symbol] = 0.056 if base_shock < 0 else -0.025
                elif a.symbol == "TLT":
                    impacts[a.symbol] = 0.032 if base_shock < 0 else -0.015
                else:
                    impacts[a.symbol] = base_shock * max(0.35, a.beta_spy * 0.85)
                sents[a.symbol] = max(-1.0, min(1.0, impacts[a.symbol] * 14.0))
            return impacts, sents

        if category == "MACRO":
            # base_shock < 0 = hawkish hike, > 0 = dovish cut/QE
            for a in ASSETS:
                if base_shock < 0:
                    impacts[a.symbol] = base_shock * (0.65 - a.rate_sens * 0.55)
                else:
                    impacts[a.symbol] = base_shock * (0.65 + (0.65 if a.asset_class in {"equity", "crypto"} else 0.45))
                if a.symbol == "GOLD" and base_shock > 0:
                    impacts[a.symbol] = abs(base_shock) * 0.85
                if a.symbol == "TLT":
                    impacts[a.symbol] = base_shock * 1.15
                if a.symbol == "JPM" and base_shock < 0:
                    impacts[a.symbol] = base_shock * 0.20  # Higher NIM cushions bank initially.
                sents[a.symbol] = max(-1.0, min(1.0, impacts[a.symbol] * 13.0))
            return impacts, sents

        if category == "BANK":
            # Calibrated to SVB March 8-15, 2023: JPM -6.5%, SPY -3%, GOLD +6.5%, TLT +4.5%, OIL -3.5%, BTC dips first!
            for a in ASSETS:
                if a.symbol == "JPM":
                    impacts[a.symbol] = -0.065
                elif a.symbol == "GOLD":
                    impacts[a.symbol] = 0.065
                elif a.symbol == "TLT":
                    impacts[a.symbol] = 0.045
                elif a.symbol == "BTC":
                    impacts[a.symbol] = -0.042  # Initial USDC-style panic dip; delayed follow-up triggers +11% rally!
                elif a.symbol == "OIL":
                    impacts[a.symbol] = -0.035  # Recession/demand fear!
                elif a.symbol == "SPY":
                    impacts[a.symbol] = -0.030
                else:
                    impacts[a.symbol] = -0.022
                sents[a.symbol] = max(-1.0, min(1.0, impacts[a.symbol] * 12.0))
            return impacts, sents

        if primary == "ALL":
            for a in ASSETS:
                impacts[a.symbol] = base_shock * (a.safe_haven * -0.55 if base_shock < 0 else a.beta_spy * 0.7)
                sents[a.symbol] = max(-1.0, min(1.0, impacts[a.symbol] * 12.0))
            return impacts, sents

        # Single-asset shock with realistic flight-to-safety / index spillover!
        spec = ASSET_MAP.get(primary)
        if not spec:
            return impacts, sents
        impacts[primary] = base_shock
        sents[primary] = max(-1.0, min(1.0, base_shock * 11.0))

        for a in ASSETS:
            if a.symbol == primary:
                continue
            if a.symbol == "SPY" and spec.asset_class == "equity":
                impacts[a.symbol] = base_shock * 0.24
            elif a.symbol == "GOLD" and base_shock < -0.04:
                impacts[a.symbol] = abs(base_shock) * 0.22
            elif a.symbol == "TLT" and base_shock < -0.04:
                impacts[a.symbol] = abs(base_shock) * 0.16
            elif a.asset_class == "equity" and spec.asset_class == "equity" and abs(base_shock) > 0.03:
                impacts[a.symbol] = base_shock * (0.14 if a.sector == spec.sector else 0.08)
            else:
                continue
            sents[a.symbol] = max(-1.0, min(1.0, impacts[a.symbol] * 11.0))
        return impacts, sents

    def build_preset(self, code: str, tick: int, selected_symbol: str = "NVDA") -> DisruptionEvent:
        tpl = DISRUPTION_PRESETS[code]
        target = selected_symbol if tpl.default_target == "SELECTED" else tpl.default_target
        if target != "ALL" and target not in ASSET_MAP:
            target = "NVDA"
        headline = tpl.headline.replace("{SYM}", target)
        impacts, sents = self._cross_asset_ripple(target, tpl.category, tpl.fv_shock)
        if tpl.sentiment != 0 and target in sents:
            sents[target] = max(-1.0, min(1.0, tpl.sentiment))

        delayed_impacts: dict[str, float] = {}
        if tpl.delayed_pct and tpl.delayed_after > 0:
            if target == "ALL":
                delayed_impacts, _ = self._cross_asset_ripple("ALL", tpl.category, tpl.delayed_pct)
            else:
                delayed_impacts[target] = tpl.delayed_pct
                if tpl.esg_divest:
                    delayed_impacts["GOLD"] = 0.014

        whale_sym = None
        whale_qty = 0
        if tpl.whale_side is not None and tpl.whale_notional_mult > 0 and target in ASSET_MAP:
            whale_sym = target
            whale_qty = max(2, int(round(ASSET_MAP[target].lot_size * tpl.whale_notional_mult)))

        ev = DisruptionEvent(
            event_id=self._next_id,
            tick=tick,
            code=tpl.code,
            title=tpl.title,
            headline=headline,
            category=tpl.category,
            primary_symbol=target,
            impacts=impacts,
            sentiment_impacts=sents,
            vol_fear_delta=tpl.vol_fear,
            mm_pull_ticks=tpl.mm_pull_ticks,
            esg_divest_symbol=target if tpl.esg_divest and target != "ALL" else None,
            delayed_impacts=delayed_impacts,
            delayed_after_ticks=tpl.delayed_after,
            delayed_headline=tpl.delayed_headline.replace("{SYM}", target),
            whale_symbol=whale_sym,
            whale_side=tpl.whale_side,
            whale_qty=whale_qty,
            source="preset",
        )
        self._next_id += 1
        if ev.delayed_impacts and ev.delayed_after_ticks > 0:
            self._delayed.append((tick + ev.delayed_after_ticks, ev.delayed_impacts, target, ev.delayed_headline))
        if tpl.code == "bank_crisis":
            # Authentic SVB weekend flip: backstop announced -> BTC surges +11%, SPY recovers slightly!
            self._delayed.append((tick + 18, {"BTC": 0.115, "SPY": 0.018, "GOLD": 0.016}, "BTC", "SVB-STYLE BACKSTOP: Emergency deposit backstop flips BTC into anti-bank rally (+11.5%)."))
        if tpl.code == "war_hormuz":
            self._delayed.append((tick + 22, {"LMT": 0.082, "OIL": 0.028}, "LMT", "DEFENCE FOLLOW-THROUGH: Allied weapons replenishment boosts LMT backlog (+8.2%)."))
        return ev

    def build_custom(self, headline: str, tick: int, target_symbol: str = "AUTO", bias: Optional[float] = None) -> DisruptionEvent:
        clean = headline.strip()[:240]
        lower = clean.lower()
        tokens = {w.strip(".,!?:;\"'()—–-") for w in lower.split()}

        # Detect target asset if AUTO using whole-word boundary matching so "bankrupt" != "bank".
        primary = target_symbol.upper() if target_symbol and target_symbol.upper() in ({*SYMBOLS, "ALL"}) else "AUTO"
        if primary == "AUTO":
            best_sym, best_hits = "ALL", 0
            for a in ASSETS:
                hits = sum(1 for kw in a.keywords if re.search(rf"\b{re.escape(kw)}\b", lower))
                if hits > best_hits:
                    best_sym, best_hits = a.symbol, hits
            primary = best_sym

        norm_tokens = set(tokens)
        for tok in list(tokens):
            for suf in ("es", "ed", "ing", "s"):
                if len(tok) > len(suf) + 2 and tok.endswith(suf):
                    norm_tokens.add(tok[: -len(suf)])
        if any(w in norm_tokens for w in ("bankrupt", "bankruptcy", "insolvent", "default", "crash", "collapse", "plunge", "tank")):
            norm_tokens.add("crash")
        if any(w in norm_tokens for w in ("explode", "skyrocket", "soar", "surge", "moon", "breakthrough", "rocket")):
            norm_tokens.add("surge")

        ethics_hits = len(norm_tokens & _ETHICS_WORDS)
        war_hits = len(norm_tokens & _WAR_WORDS)
        bull_hits = len(norm_tokens & _BULL_WORDS)
        bear_hits = len(norm_tokens & _BEAR_WORDS)
        hike_hits = len(norm_tokens & _RATE_HIKE_WORDS)
        cut_hits = len(norm_tokens & _RATE_CUT_WORDS)
        sup_down = len(norm_tokens & _SUPPLY_DOWN_WORDS)
        sup_up = len(norm_tokens & _SUPPLY_UP_WORDS)

        category = "CUSTOM"
        esg_divest = False
        mm_pull = 0
        vol_delta = 0.75
        base_shock = 0.0

        if war_hits > 0:
            category = "WAR"
            base_shock = -0.048 - min(0.03, war_hits * 0.01)
            if "ceasefire" in tokens or "peace" in tokens:
                base_shock = 0.045
            vol_delta = 1.35
            mm_pull = 4
            primary = "ALL"
        elif ethics_hits > 0:
            category = "ETHICS"
            base_shock = -0.068 - min(0.055, ethics_hits * 0.018)
            esg_divest = primary != "ALL"
            vol_delta = 1.20
            mm_pull = 4
        elif hike_hits > 0 and ("fed" in tokens or "rates" in tokens or "rate" in tokens or "cpi" in tokens or "central" in lower):
            category = "MACRO"
            base_shock = -0.045
            primary = "ALL"
            vol_delta = 1.05
        elif cut_hits > 0 and ("fed" in tokens or "rates" in tokens or "rate" in tokens or "qe" in tokens or "stimulus" in tokens):
            category = "MACRO"
            base_shock = 0.048
            primary = "ALL"
            vol_delta = 0.80
        elif primary in {"GOLD", "OIL"} and (sup_up > 0 or sup_down > 0):
            category = "SUPPLY"
            base_shock = -0.065 if sup_up > sup_down else 0.072
            vol_delta = 0.90
        elif re.search(r"\b(bank|banks|banking|deposit|deposits|credit|lender|insolvency)\b", lower) and primary in {"ALL", "JPM"}:
            category = "BANK"
            base_shock = -0.075
            primary = "JPM"
            vol_delta = 1.25
        else:
            raw = bull_hits - bear_hits
            base_shock = max(-0.095, min(0.095, raw * 0.032))
            vol_delta = 0.65 + abs(base_shock) * 7.0

        if bias is not None:
            mag = max(0.035, abs(base_shock))
            base_shock = max(-0.12, min(0.12, float(bias) * mag * 1.15))

        impacts, sents = self._cross_asset_ripple(primary, category, base_shock)
        delayed_impacts: dict[str, float] = {}
        delayed_hl = ""
        if esg_divest and primary in ASSET_MAP:
            delayed_impacts = {primary: -0.035, "GOLD": 0.012}
            delayed_hl = f"ESG FOLLOW-UP: Institutional ethics boards & consumer boycotts intensify pressure on {primary}."
            self._delayed.append((tick + 16, delayed_impacts, primary, delayed_hl))

        ev = DisruptionEvent(
            event_id=self._next_id,
            tick=tick,
            code=f"custom_{category.lower()}",
            title=f"{category.title()} Wire",
            headline=clean,
            category=category,
            primary_symbol=primary,
            impacts=impacts,
            sentiment_impacts=sents,
            vol_fear_delta=vol_delta,
            mm_pull_ticks=mm_pull,
            esg_divest_symbol=primary if esg_divest else None,
            delayed_impacts=delayed_impacts,
            delayed_after_ticks=16 if delayed_impacts else 0,
            delayed_headline=delayed_hl,
            whale_symbol=primary if (primary in ASSET_MAP and abs(base_shock) >= 0.055) else None,
            whale_side=(Side.SELL if base_shock < 0 else Side.BUY) if (primary in ASSET_MAP and abs(base_shock) >= 0.055) else None,
            whale_qty=max(2, int(ASSET_MAP[primary].lot_size * 8)) if (primary in ASSET_MAP and abs(base_shock) >= 0.055) else 0,
            source="user",
        )
        self._next_id += 1
        return ev

    def build_rumor(self, rumor_text: str, tick: int, target_symbol: str = "AUTO", bias: Optional[float] = None) -> DisruptionEvent:
        """Unverified FinTwit rumor: big mood swing, tiny fundamental shift, snaps back if unproven."""
        ev = self.build_custom(rumor_text, tick, target_symbol=target_symbol, bias=bias)
        ev.code = "fintwit_rumor"
        ev.title = "Unverified Rumor"
        ev.source = "rumor"
        ev.credibility = 0.35
        ev.impacts = {k: round(v * 0.25, 4) for k, v in ev.impacts.items()}  # Small true FV impact
        ev.sentiment_impacts = {k: max(-1.0, min(1.0, v * 1.15)) for k, v in ev.sentiment_impacts.items()}
        ev.esg_divest_symbol = None
        ev.whale_qty = max(1, ev.whale_qty // 2) if ev.whale_qty else 0
        # Add delayed rumor-fade counter-impulse so traders who buy rumors blindly feel the hangover.
        if ev.impacts:
            fade = {k: -v * 0.8 for k, v in ev.impacts.items()}
            self._delayed.append((tick + 22, fade, ev.primary_symbol, f"FACT CHECK: Desks cast doubt on earlier {ev.primary_symbol} rumor; positioning unwinds."))
        return ev

    def apply_llm_parsed(self, parsed: dict, headline: str, tick: int) -> DisruptionEvent:
        """Convert an LLM-classified multi-asset disruption JSON into a live DisruptionEvent."""
        raw_impacts = parsed.get("impacts") if isinstance(parsed.get("impacts"), dict) else {}
        impacts: dict[str, float] = {}
        sents: dict[str, float] = {}
        for k, v in raw_impacts.items():
            sym = str(k).upper().strip()
            if sym in ASSET_MAP:
                try:
                    pct = max(-0.14, min(0.14, float(v) / 100.0 if abs(float(v)) > 0.25 else float(v)))
                    impacts[sym] = pct
                    sents[sym] = max(-1.0, min(1.0, pct * 12.0))
                except (TypeError, ValueError):
                    pass
        if not impacts:
            return self.build_custom(headline, tick)
        primary = str(parsed.get("primary_symbol", "ALL")).upper()
        if primary not in {*SYMBOLS, "ALL"}:
            primary = max(impacts, key=lambda k: abs(impacts[k]))
        category = str(parsed.get("category", "CUSTOM")).upper()
        esg = bool(parsed.get("esg_divest", False)) or category == "ETHICS"
        ev = DisruptionEvent(
            event_id=self._next_id,
            tick=tick,
            code=f"llm_{category.lower()}",
            title=str(parsed.get("title", f"{category.title()} Shock"))[:28],
            headline=headline.strip()[:240],
            category=category,
            primary_symbol=primary,
            impacts=impacts,
            sentiment_impacts=sents,
            vol_fear_delta=max(0.4, min(2.0, float(parsed.get("vol_fear", 1.0)))),
            mm_pull_ticks=max(0, min(10, int(parsed.get("mm_pull_ticks", 4 if esg else 0)))),
            esg_divest_symbol=primary if esg and primary in ASSET_MAP else None,
            whale_symbol=primary if primary in ASSET_MAP else None,
            whale_side=Side.SELL if impacts.get(primary, 0.0) < 0 else Side.BUY,
            whale_qty=max(2, int(ASSET_MAP[primary].lot_size * 7)) if primary in ASSET_MAP else 0,
            source="llm_wire",
        )
        self._next_id += 1
        return ev

    def pop_due_delayed(self, tick: int) -> list[tuple[dict[str, float], str, str]]:
        due = [(imp, sym, msg) for (t, imp, sym, msg) in self._delayed if t <= tick]
        if due:
            self._delayed = [(t, imp, sym, msg) for (t, imp, sym, msg) in self._delayed if t > tick]
        return due

    @staticmethod
    def list_presets() -> list[dict]:
        return [
            {
                "code": tpl.code,
                "title": tpl.title,
                "category": tpl.category,
                "default_target": tpl.default_target,
                "headline": tpl.headline,
                "fv_shock_pct": round(tpl.fv_shock * 100, 1),
            }
            for tpl in DISRUPTION_PRESETS.values()
        ]
