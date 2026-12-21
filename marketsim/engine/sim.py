from __future__ import annotations

import csv
import hashlib
import io
import math
import random
from collections import deque
from dataclasses import dataclass, field
from typing import Optional

from .. import __version__
from ..agents.market_maker import MarketMakerAgent
from ..agents.rule_agents import (
    FundamentalValueAgent,
    IndexArbAgent,
    MomentumAgent,
    OptionsDealerHedgeAgent,
    RetailNoiseAgent,
    ShortSellerAgent,
    WhaleAgent,
)
from ..llm.personas import PERSONAS, PersonaSpec, persona_traits
from ..llm.scheduler import PersonaDecision
from .analytics import correlation_matrix, stylized_facts
from .assets import ASSETS, ASSET_MAP, SPY_BASKET, SYMBOLS, AssetSpec, price_to_ticks, ticks_to_price
from .calendar import ECONOMIC_CALENDAR, SCENARIOS, TICKS_PER_DAY, list_scenarios, session_clock, upcoming_calendar
from .disruptions import DISRUPTION_PRESETS, DisruptionEngine
from .earnings import generate_earnings
from .economy import MacroEconomy
from .historical import HistoricalReplaySession, parse_ohlcv_csv
from .ledger import Ledger
from .memory_db import PersonaMemoryDB
from .metrics import MarketMetrics
from .models import DisruptionEvent, Fill, ForumPost, MarketView, OrderRequest, OrderType, Side, SimEvent
from .multiverse import MultiverseManager
from .options import build_term_chains
from .order_book import LimitOrderBook
from .replay import ReplayRecorder
from .valuation import compute_dcf_price


@dataclass
class AssetState:
    spec: AssetSpec
    book: LimitOrderBook
    metrics: MarketMetrics
    fair_value_ticks: int
    open_price_ticks: int
    sentiment: float = 0.0
    vol_fear: float = 0.0
    mm_pull_remaining: int = 0
    halt_remaining: int = 0
    halt_cooldown: int = 0
    halted_permanent: bool = False
    borrow_bps_per_tick: float = 0.012
    mm_agents: list[MarketMakerAgent] = field(default_factory=list)
    rule_agents: list = field(default_factory=list)
    recent_liq_ticks: deque[int] = field(default_factory=lambda: deque(maxlen=25))
    term_chains: dict[str, list[dict]] = field(default_factory=dict)
    gex_profile: list[dict] = field(default_factory=list)
    net_dealer_gamma: float = 0.0
    implied_vol: float = 0.28


class MarketSimulation:
    """MarketSim multi-asset FIFO LOB + SFC macroeconomy simulation."""

    def __init__(self, seed: int = 42, use_memory_db: bool = True) -> None:
        self.seed = int(seed)
        self.memory_db = PersonaMemoryDB() if use_memory_db else None
        self.params: dict = {
            "retail_panic": 1.0,
            "short_leverage": 1.0,
            "mm_fear": 1.0,
            "circuit_breaker": True,
            "auto_calendar": True,
            "llm_only_discovery": False,  # When True, headlines skip scripted FV jump -> pure LLM price discovery!
        }
        self._pending_llm_orders: deque[tuple[PersonaSpec, list[OrderRequest], Optional[tuple[str, str, int]], str]] = deque(maxlen=120)
        self._scenario_queue: list[tuple[int, str, str, str]] = []
        self.active_scenario: str = ""
        self.selected_symbol: str = "NVDA"
        self.selected_dte: int = 21
        self.selected_tf: int = 3
        self.dte_elapsed_days: int = 0
        self.reset(seed=self.seed)

    def reset(self, seed: Optional[int] = None) -> None:
        if seed is not None:
            self.seed = int(seed)
        self.rng = random.Random(self.seed)
        self.tick = 0
        self.quarter_num = 1
        self.dte_elapsed_days = 0
        self.vix = 16.4
        self.active_scenario = ""
        self._scenario_queue.clear()
        self._next_post_id = 1
        self._next_event_id = 1
        self._hasher = hashlib.sha256()
        self._pending_llm_orders.clear()

        self.ledger = Ledger(short_borrow_bps_per_tick=0.012, fee_bps=0.4)
        self.disruptions = DisruptionEngine()
        self.whale = WhaleAgent("whale_1", "Sovereign Whale")
        self.recorder = ReplayRecorder(max_frames=400)
        self.economy = MacroEconomy()
        self.multiverse = MultiverseManager()
        self.strategy_weights: dict[str, float] = {
            "Hedge / Value": 1.0, "Quant Mom": 1.0, "Short Fund": 1.0, "Retail Crowd": 1.0,
        }
        self.recorded_llm_decisions: deque[dict] = deque(maxlen=120)
        self._latest_news_trust: dict[str, float] = {}
        self._dcf_anchor_mult: dict[str, float] = {}

        self.assets: dict[str, AssetState] = {}
        self.tape: deque[Fill] = deque(maxlen=180)
        self.operator_trades: deque[dict] = deque(maxlen=80)
        self.forum: deque[ForumPost] = deque(maxlen=140)
        self.events: deque[SimEvent] = deque(maxlen=420)
        self.headlines: deque[str] = deque(maxlen=28)
        self.earnings_log: deque[str] = deque(maxlen=14)
        self.disruption_log: deque[dict] = deque(maxlen=50)
        self._option_marks: dict[str, float] = {}
        self.equity_curves: deque[dict] = deque(maxlen=140)
        self.historical_replay: Optional[HistoricalReplaySession] = None
        self.historical_replays: dict[str, HistoricalReplaySession] = {}

        init_marks_cents: dict[str, float] = {}
        for spec in ASSETS:
            p_ticks = price_to_ticks(spec.initial_price, spec.tick_cents)
            init_marks_cents[spec.symbol] = float(p_ticks * spec.tick_cents)
            book = LimitOrderBook(p_ticks, symbol=spec.symbol, tick_cents=spec.tick_cents, collar_pct=0.11)
            metrics = MarketMetrics(p_ticks, tick_cents=spec.tick_cents, ticks_per_candle=3, max_candles=150)
            self.assets[spec.symbol] = AssetState(spec=spec, book=book, metrics=metrics, fair_value_ticks=p_ticks, open_price_ticks=p_ticks)

        self._init_accounts_and_agents(init_marks_cents)
        self._init_dcf_anchors()
        self._seed_all_books()
        self._refresh_options_and_vix()
        self._record_equity_point()
        self.recorder.record(0, self.vix, {s: ticks_to_price(st.book.last_trade_ticks, st.spec.tick_cents) for s, st in self.assets.items()}, 0, 0)

        self._add_event("SYSTEM", "ALL", f"MarketSim v{__version__} live (seed={self.seed}): 10 books, SFC ledger, public DCF, VPIN MMs, IndexArb, {len(self.ledger.accounts)} agents.", "info")
        self._add_post(
            "wire_desk", "Market Wire", "Exchange Feed", "@wiredesk",
            "Opening Cross across SPY, NVDA, AAPL, TSLA, JPM, LMT, GOLD, OIL, TLT & BTC. Historical calibration active (SVB, VW, Abqaiq, Micron, GME).",
            "NEWS", "wire", "ALL", price=580.0,
        )

    def _init_accounts_and_agents(self, marks_cents: dict[str, float]) -> None:
        self.ledger.register("whale_1", self.whale.display_name, self.whale.species, 15_000_000, {}, marks_cents, max_leverage=4.0)
        self.ledger.register("operator", "Operator (You)", "Operator", 100_000, {}, marks_cents, max_leverage=3.0, maint_margin_ratio=0.25, can_short=True)

        for spec in ASSETS:
            st = self.assets[spec.symbol]
            lot, sym = spec.lot_size, spec.symbol
            for i in range(2):
                aid = f"mm_{sym}_{i+1}"
                mm = MarketMakerAgent(aid, f"MM-{sym}-{i+1}", sym, spread_mult=1.0 + i * 0.35, levels=5)
                st.mm_agents.append(mm)
                self.ledger.register(aid, mm.display_name, mm.species, 1_200_000, {}, marks_cents, max_leverage=5.0, maint_margin_ratio=0.14)
            for i in range(3):
                aid = f"val_{sym}_{i+1}"
                a = FundamentalValueAgent(aid, f"Val-{sym}-{i+1}", sym, noise_pct=0.012 + i * 0.005)
                st.rule_agents.append(a)
                self.ledger.register(aid, a.display_name, a.species, 450_000, {sym: lot * 5}, marks_cents, max_leverage=2.0)
            for i in range(3):
                aid = f"mom_{sym}_{i+1}"
                a = MomentumAgent(aid, f"Mom-{sym}-{i+1}", sym)
                st.rule_agents.append(a)
                self.ledger.register(aid, a.display_name, a.species, 320_000, {sym: lot * 2}, marks_cents, max_leverage=2.5)
            for i in range(2):
                aid = f"short_{sym}_{i+1}"
                a = ShortSellerAgent(aid, f"Short-{sym}-{i+1}", sym)
                st.rule_agents.append(a)
                notional_d = spec.initial_price * lot * 4
                self.ledger.register(aid, a.display_name, a.species, notional_d * 1.55, {sym: -lot * 4}, marks_cents, max_leverage=3.2, maint_margin_ratio=0.38)
            for i in range(8):
                aid = f"rtl_{sym}_{i+1}"
                a = RetailNoiseAgent(aid, f"Rtl-{sym}-{i+1}", sym)
                st.rule_agents.append(a)
                self.ledger.register(aid, a.display_name, a.species, 65_000, {sym: lot * 3}, marks_cents, max_leverage=1.0, can_short=False)
            dlr_id = f"dlr_{sym}"
            dlr = OptionsDealerHedgeAgent(dlr_id, f"Dealer-{sym}", sym)
            st.rule_agents.append(dlr)
            self.ledger.register(dlr_id, dlr.display_name, dlr.species, 600_000, {}, marks_cents, max_leverage=3.5)

        for i in range(2):
            aid = f"arb_spy_{i+1}"
            self.assets["SPY"].rule_agents.append(IndexArbAgent(aid, f"IndexArb-{i+1}"))
            self.ledger.register(aid, f"IndexArb-{i+1}", "Index Arb", 900_000, {"SPY": 100}, marks_cents, max_leverage=4.0)

        for p in PERSONAS:
            self.ledger.register(p.agent_id, p.name, p.species, p.initial_cash, p.initial_positions, marks_cents, max_leverage=p.max_leverage, maint_margin_ratio=0.25, can_short=p.can_short)

    def _seed_all_books(self) -> None:
        for sym, st in self.assets.items():
            view = self.build_view(sym)
            for mm in st.mm_agents:
                for req in mm.on_step(view, self.ledger.accounts[mm.agent_id], self.rng).orders:
                    st.book.submit(req, tick=0)

    def _marks_cents(self) -> dict[str, float]:
        return {sym: float(st.book.last_trade_ticks * st.spec.tick_cents) for sym, st in self.assets.items()}

    def _marks_dollars(self) -> dict[str, float]:
        return {sym: ticks_to_price(st.book.last_trade_ticks, st.spec.tick_cents) for sym, st in self.assets.items()}

    def _spy_basket_implied_ticks(self) -> float:
        wret = sum(spec.spy_weight * ((self.assets[spec.symbol].book.last_trade_ticks - self.assets[spec.symbol].open_price_ticks) / max(self.assets[spec.symbol].open_price_ticks, 1)) for spec in SPY_BASKET)
        return self.assets["SPY"].open_price_ticks * (1.0 + wret)

    def _record_equity_point(self) -> None:
        marks = self._marks_cents()
        def norm(aid: str) -> float:
            acc = self.ledger.accounts.get(aid)
            if not acc:
                return 0.0
            return round(((acc.equity_cents(marks, self._option_marks) - acc.initial_equity_cents) / max(acc.initial_equity_cents, 1.0)) * 100.0, 2)
        spy = self.assets["SPY"]
        self.equity_curves.append({
            "t": self.tick, "operator": norm("operator"),
            "spy": round(((spy.book.last_trade_ticks - spy.open_price_ticks) / max(spy.open_price_ticks, 1)) * 100.0, 2),
            "citadel": norm("llm_citadel"), "swf": norm("llm_swf"), "viktor": norm("llm_viktor"), "chad": norm("llm_chad"),
        })

    def _add_event(self, kind: str, symbol: str, message: str, severity: str = "info") -> None:
        ev = SimEvent(self._next_event_id, self.tick, kind, symbol, message, severity)  # type: ignore[arg-type]
        self._next_event_id += 1
        self.events.appendleft(ev)

    def _add_post(
        self, author_id: str, author_name: str, role: str, handle: str, text: str, stance: str,
        source: str, symbol: str, action_summary: str = "", confidence: int = 50,
        price: Optional[float] = None, model_used: str = "", reply_to_handle: str = "", reply_to_id: Optional[int] = None,
    ) -> ForumPost:
        px = price if price is not None else (ticks_to_price(self.assets[symbol].book.last_trade_ticks, self.assets[symbol].spec.tick_cents) if symbol in self.assets else 0.0)
        # Organic credibility-weighted engagement (profitable funds get higher traction!).
        cred_likes = 2
        acc = self.ledger.accounts.get(author_id)
        if acc:
            marks = self._marks_cents()
            pnl_pct = ((acc.equity_cents(marks, self._option_marks) - acc.initial_equity_cents) / max(acc.initial_equity_cents, 1.0)) * 100.0
            cred_likes = max(1, int(round(4 + max(-2.0, min(18.0, pnl_pct * 2.5)) + abs(confidence - 50) * 0.14)))
        elif source in {"wire", "user", "rumor"}:
            cred_likes = self.rng.randint(18, 65)
        post = ForumPost(
            self._next_post_id, self.tick, author_id, author_name, role, handle, text,
            stance, source, symbol=symbol, model_used=model_used, action_summary=action_summary,  # type: ignore[arg-type]
            confidence=confidence, price=px, reply_to_handle=reply_to_handle, reply_to_id=reply_to_id, likes=cred_likes,
        )
        self._next_post_id += 1
        self.forum.appendleft(post)
        # Also nudge likes on the parent post if a persona replied!
        if reply_to_id is not None:
            for fp in self.forum:
                if fp.post_id == reply_to_id:
                    fp.likes += 1
                    break
        return post

    def _init_dcf_anchors(self) -> None:
        """Calibrate market-implied DCF baseline at t=0 so public DCF matches opening price
        and responds smoothly to subsequent earnings releases, yield changes, and credit spreads."""
        for sym, rep in self.economy.public_reports.items():
            st = self.assets.get(sym)
            if not st:
                continue
            open_px = ticks_to_price(st.open_price_ticks, st.spec.tick_cents)
            raw0 = compute_dcf_price(rep, self.economy.ten_year_yield_pct, self.economy.credit_spread_bps, fallback_price=open_px)
            self._dcf_anchor_mult[sym] = open_px / max(raw0, 0.5)

    def _public_dcf_ticks(self, sym: str) -> Optional[float]:
        rep = self.economy.public_reports.get(sym)
        st = self.assets.get(sym)
        if rep is None or st is None:
            return None
        if rep.bankrupt:
            return float(price_to_ticks(0.01, st.spec.tick_cents))
        open_px = ticks_to_price(st.open_price_ticks, st.spec.tick_cents)
        raw = compute_dcf_price(rep, self.economy.ten_year_yield_pct, self.economy.credit_spread_bps, fallback_price=open_px)
        cal_px = max(0.50, raw * self._dcf_anchor_mult.get(sym, 1.0))
        return float(price_to_ticks(cal_px, st.spec.tick_cents))

    def _journal_fill(self, f: Fill) -> None:
        """Mirror an exchange fill into the SFC double-entry AccountingJournal (0.0c global sum)."""
        buyer_id = f.taker_id if f.aggressor_side == Side.BUY else f.maker_id
        seller_id = f.maker_id if f.aggressor_side == Side.BUY else f.taker_id
        notional_cents = int(round(f.qty * f.price_ticks * f.tick_cents))
        taker_fee_cents = int(round(notional_cents * (self.ledger.fee_bps / 10000.0)))
        maker_rebate_cents = int(round(notional_cents * (0.15 / 10000.0)))
        self.economy.journal.record_trade_settlement(
            f.tick, buyer_id, seller_id, notional_cents,
            taker_fee_cents, maker_rebate_cents,
            taker_is_buyer=(f.aggressor_side == Side.BUY),
        )

    def enqueue_llm_decision(self, decision: PersonaDecision) -> None:
        p = decision.persona
        self._add_post(
            p.agent_id, p.name, p.role, p.handle, decision.forum_post, decision.stance,
            decision.source, decision.symbol, action_summary=decision.action_summary,
            confidence=decision.confidence, model_used=decision.model_used,
            reply_to_handle=decision.reply_to_handle, reply_to_id=decision.reply_to_id,
        )
        self.recorded_llm_decisions.append({
            "tick": self.tick,
            "agent_id": p.agent_id,
            "symbol": decision.symbol,
            "stance": decision.stance,
            "source": decision.source,
            "confidence": decision.confidence,
            "action_summary": decision.action_summary,
            "model_used": decision.model_used,
            "orders": [
                {"side": r.side.value, "qty": r.qty, "symbol": r.symbol, "type": r.order_type.value, "tag": r.tag}
                for r in (decision.orders or [])
            ],
        })
        if decision.orders or decision.option_trade:
            self._pending_llm_orders.append((p, decision.orders, decision.option_trade, decision.thought))

    def start_scenario(self, scenario_id: str) -> Optional[dict]:
        sc = SCENARIOS.get(scenario_id)
        if not sc:
            return None
        init = sc.init_state or {}
        if init:
            for pk in ("short_leverage", "retail_panic", "mm_fear"):
                if pk in init:
                    self.params[pk] = float(init[pk])
            if "policy_rate_pct" in init:
                self.economy.cb.policy_rate_pct = float(init["policy_rate_pct"])
            if "cb_regime" in init:
                self.economy.cb.regime = str(init["cb_regime"])
            if "ten_year_yield_pct" in init:
                self.economy.ten_year_yield_pct = float(init["ten_year_yield_pct"])
            if "inflation_pct" in init:
                self.economy.inflation_pct = float(init["inflation_pct"])
            if "gdp_growth_pct" in init:
                self.economy.gdp_growth_pct = float(init["gdp_growth_pct"])
            if "unemployment_pct" in init:
                self.economy.unemployment_pct = float(init["unemployment_pct"])
            if "spending_idx" in init:
                self.economy.gov.spending_idx = float(init["spending_idx"])
            for b in self.economy.banks:
                if "bank_duration_mult" in init:
                    b.bond_duration_yrs = round(b.bond_duration_yrs * float(init["bank_duration_mult"]), 2)
                if "bank_uninsured_share" in init:
                    b.uninsured_share = float(init["bank_uninsured_share"])
                if "bank_equity_mult" in init:
                    b.equity_m = max(1000.0, b.equity_m * float(init["bank_equity_mult"]))
                if "bank_default_delta" in init:
                    b.default_rate_pct = max(0.5, b.default_rate_pct + float(init["bank_default_delta"]))
                if "bank_conf_delta" in init:
                    b.confidence = max(10.0, min(95.0, b.confidence + float(init["bank_conf_delta"])))
            if "corp_debt_mult" in init:
                dm = float(init["corp_debt_mult"])
                for c in self.economy.companies.values():
                    c.debt_m = round(c.debt_m * dm, 1)
                    c.update_rating()
        self._scenario_queue = [(self.tick + b.delay_ticks, b.kind, b.payload, b.target) for b in sc.beats]
        self.active_scenario = sc.title
        note = " (balance-sheet preset applied)" if init else ""
        self._add_event("SCENARIO", "ALL", f"Multi-act scenario launched: {sc.title} ({len(sc.beats)} beats){note}.", "warn")
        return {"id": sc.id, "title": sc.title, "beats": len(sc.beats), "initialized": bool(init)}

    def inject_preset(self, code: str, target_symbol: Optional[str] = None, source_tag: str = "preset") -> Optional[dict]:
        if code not in DISRUPTION_PRESETS:
            return None
        tgt = target_symbol or self.selected_symbol
        ev = self.disruptions.build_preset(code, self.tick, selected_symbol=tgt)
        ev.source = source_tag
        if code == "earnings_beat_weak_guide" and ev.primary_symbol in ASSET_MAP:
            rep = generate_earnings(ev.primary_symbol, self.quarter_num, self.rng, force_trap=True)
            self.quarter_num += 1
            self.earnings_log.append(rep.summary)
            ev.headline = rep.summary
        self._apply_disruption(ev)
        return ev.to_dict()

    def inject_custom(self, headline: str, target_symbol: str = "AUTO", bias: Optional[float] = None, mode: str = "news", llm_parsed: Optional[dict] = None) -> dict:
        if mode == "rumor":
            ev = self.disruptions.build_rumor(headline, self.tick, target_symbol=target_symbol, bias=bias)
        elif llm_parsed:
            ev = self.disruptions.apply_llm_parsed(llm_parsed, headline, self.tick)
        else:
            ev = self.disruptions.build_custom(headline, self.tick, target_symbol=target_symbol, bias=bias)
        self._apply_disruption(ev)
        return ev.to_dict()

    def _apply_disruption(self, ev: DisruptionEvent) -> None:
        self.disruption_log.appendleft(ev.to_dict())
        self.headlines.append(ev.headline)
        for sym, pct in ev.impacts.items():
            st = self.assets.get(sym)
            if not st:
                continue
            # In Pure AI Discovery mode (zero-puppeteer), headlines inform LLM personas without hard-nudging FV!
            if not self.params.get("llm_only_discovery", False):
                st.fair_value_ticks = max(10, int(round(st.fair_value_ticks * (1.0 + pct))))
                st.book.update_reference(st.fair_value_ticks, weight=0.42)
                st.sentiment = max(-1.0, min(1.0, st.sentiment + ev.sentiment_impacts.get(sym, pct * 10.0)))
                st.vol_fear = min(2.8, st.vol_fear + ev.vol_fear_delta * (1.0 if sym == ev.primary_symbol or ev.primary_symbol == "ALL" else 0.45))
                if ev.mm_pull_ticks > 0 and (sym == ev.primary_symbol or ev.primary_symbol == "ALL"):
                    st.mm_pull_remaining = max(st.mm_pull_remaining, ev.mm_pull_ticks)
            if abs(pct) >= 0.025 or sym == ev.primary_symbol:
                col = "#f59e0b" if ev.source == "rumor" else ("#ef4444" if pct < 0 else "#22c55e")
                st.metrics.add_marker(self.tick, sym, "RUMOR" if ev.source == "rumor" else "SHOCK", ev.title, col)

        if ev.esg_divest_symbol and ev.esg_divest_symbol in self.assets:
            esg_acc = self.ledger.accounts.get("llm_esg")
            tgt = ev.esg_divest_symbol
            if esg_acc and esg_acc.shares_of(tgt) > 0:
                dump_qty = max(1, int(esg_acc.shares_of(tgt) * 0.65))
                self.whale.queue_sweep(tgt, Side.SELL, dump_qty, slice_size=max(1, dump_qty // 3))
                self._add_event("ESG_EXIT", tgt, f"ESG Mandate forced divestment: {dump_qty} {tgt} → GOLD/TLT!", "danger")
            self.whale.queue_sweep("GOLD", Side.BUY, ASSET_MAP["GOLD"].lot_size * 4, slice_size=ASSET_MAP["GOLD"].lot_size * 2)

        if ev.whale_symbol and ev.whale_side and ev.whale_qty > 0 and ev.whale_symbol in self.assets:
            self.whale.queue_sweep(ev.whale_symbol, ev.whale_side, ev.whale_qty)
            self._add_event("WHALE", ev.whale_symbol, f"Whale sweep queued: {ev.whale_side.value} {ev.whale_qty} {ev.whale_symbol}.", "warn")

        sev = "warn" if ev.source == "rumor" else ("danger" if ev.category in {"ETHICS", "WAR", "BANK", "CYBER", "LIQUIDITY"} else ("bull" if sum(ev.impacts.values()) > 0.04 else "warn"))
        top_imp = sorted(ev.impacts.items(), key=lambda kv: abs(kv[1]), reverse=True)[:3]
        impact_txt = " · ".join(f"{k} {v*100:+.1f}%" for k, v in top_imp)
        self._add_event("RUMOR" if ev.source == "rumor" else "SHOCK", ev.primary_symbol, f"{ev.title}: {ev.headline} [{impact_txt}]", sev)
        p_src = "rumor" if ev.source == "rumor" else ("user" if ev.source == "user" else "wire")
        self._add_post(
            "wire_desk", "Unverified Rumor" if ev.source == "rumor" else ("Operator Wire" if ev.source == "user" else "Breaking Wire"),
            f"{ev.category} ({int(ev.credibility*100)}% cred)", "@fintwit_rumor" if ev.source == "rumor" else ("@operator" if ev.source == "user" else "@breaking_wire"),
            ev.headline, "NEWS", p_src, ev.primary_symbol if ev.primary_symbol in ASSET_MAP else self.selected_symbol, action_summary=impact_txt,
        )

    def ensure_external_bot(self, bot_id: str, cash: float = 100_000.0) -> str:
        aid = f"ext_{bot_id[:20]}"
        if aid not in self.ledger.accounts:
            ext_count = sum(1 for k in self.ledger.accounts if k.startswith("ext_"))
            if ext_count >= 50:
                raise ValueError("External bot account limit reached (50)")
            self.ledger.register(aid, f"Bot:{bot_id[:16]}", "External Bot", cash, {}, self._marks_cents(), max_leverage=3.0, maint_margin_ratio=0.25, can_short=True)
            self._add_event("SYSTEM", "ALL", f"External bot '{aid}' connected (${cash:,.0f}).", "info")
        return aid

    def _place_user_order(
        self, account_id: str, symbol: str, action: str, qty: int, order_type: str = "MARKET",
        limit_price: Optional[float] = None, stop_price: Optional[float] = None, trail_pct: Optional[float] = None,
    ) -> tuple[bool, str]:
        sym = symbol.upper()
        if sym not in self.assets:
            return False, f"Unknown symbol {sym}"
        st = self.assets[sym]
        if st.halted_permanent:
            return False, f"{sym} is bankrupt/delisted and cannot be traded"
        if st.halt_remaining > 0:
            return False, f"{sym} is currently halted"
        act = action.upper()
        if act not in {"BUY", "SELL", "SHORT", "COVER"}:
            return False, "Invalid action"
        if qty <= 0:
            return False, "Qty must be > 0"
        if limit_price is not None and limit_price <= 0:
            return False, "Limit price must be > 0"
        if stop_price is not None and stop_price <= 0:
            return False, "Stop price must be > 0"
        if trail_pct is not None and (trail_pct <= 0 or trail_pct > 50):
            return False, "Trail % must be between 0 and 50"
        acc = self.ledger.accounts[account_id]
        if act == "COVER":
            cur = acc.shares_of(sym)
            if cur >= 0:
                return False, f"No short {sym} to cover"
            qty = min(qty, abs(cur))
        side = Side.BUY if act in {"BUY", "COVER"} else Side.SELL
        try:
            otype = OrderType(order_type.upper())
        except ValueError:
            return False, f"Invalid order type '{order_type}'"

        px_ticks = price_to_ticks(limit_price, st.spec.tick_cents) if limit_price else None
        stp_ticks = price_to_ticks(stop_price, st.spec.tick_cents) if stop_price else None
        trl_ticks = max(1, int(round(st.book.last_trade_ticks * ((trail_pct or 2.0) / 100.0)))) if otype == OrderType.TRAILING_STOP else None

        req = OrderRequest(account_id, acc.species, side, otype, int(qty), price_ticks=px_ticks, stop_ticks=stp_ticks, trail_ticks=trl_ticks, ttl_ticks=120, tag=f"{account_id[:3].upper()}_{act}", symbol=sym)
        if otype in {OrderType.STOP, OrderType.STOP_LIMIT, OrderType.TRAILING_STOP}:
            st.book.submit(req, self.tick)
            self._add_event("OPERATOR" if account_id == "operator" else "EXT_BOT", sym, f"{acc.display_name} armed {otype.value} {act} {qty} {sym}.", "info")
            return True, f"Armed {otype.value} {act} {qty} {sym}"

        marks = self._marks_cents()
        est_cents = float((px_ticks or st.book.last_trade_ticks) * st.spec.tick_cents)
        if not acc.can_submit(sym, side, req.qty, est_cents, marks):
            return False, "Insufficient buying power / margin limit"
        resting, fills = st.book.submit(req, self.tick)
        for f in fills:
            self.ledger.apply_fill(f)
            self._journal_fill(f)
            self.tape.appendleft(f)
            if account_id == "operator":
                self.operator_trades.appendleft({"tick": self.tick, "symbol": sym, "action": act, "qty": f.qty, "price": ticks_to_price(f.price_ticks, st.spec.tick_cents), "kind": otype.value})
        if fills:
            avg_px = sum(f.price_ticks * f.qty for f in fills) / sum(f.qty for f in fills)
            filled_q = sum(f.qty for f in fills)
            px_out = ticks_to_price(int(round(avg_px)), st.spec.tick_cents)
            if account_id == "operator":
                st.metrics.add_marker(self.tick, sym, "OP", f"{act} {filled_q}", "#38bdf8")
            self._add_event("OPERATOR" if account_id == "operator" else "EXT_BOT", sym, f"{acc.display_name} {act} {filled_q} {sym} @ ${px_out:.2f}", "bull" if side == Side.BUY else "warn")
            return True, f"Filled {filled_q} {sym} @ ${px_out:.2f}" + (f" ({resting.remaining_qty} working)" if resting else "")
        if resting and otype == OrderType.LIMIT:
            return True, f"Working LIMIT {act} {qty} {sym} @ ${ticks_to_price(resting.price_ticks or 1, st.spec.tick_cents):.2f}"
        return False, "Order unfilled (FOK/IOC/collar)"

    def operator_order(self, symbol: str, action: str, qty: int, order_type: str = "MARKET", limit_price: Optional[float] = None, stop_price: Optional[float] = None, trail_pct: Optional[float] = None) -> tuple[bool, str]:
        return self._place_user_order("operator", symbol, action, qty, order_type, limit_price, stop_price, trail_pct)

    def operator_flatten_all(self) -> tuple[bool, str]:
        acc = self.ledger.accounts["operator"]
        closed = []
        failed = []
        for sym, qty in list(acc.positions.items()):
            if qty == 0:
                continue
            ok, msg = self.operator_order(sym, "SELL" if qty > 0 else "COVER", abs(qty), "MARKET")
            if ok:
                closed.append(f"{sym}:{qty}")
            else:
                failed.append(f"{sym}({msg})")
        for op in list(acc.option_positions.values()):
            if op.qty > 0:
                # Parse true contract DTE (e.g. NVDA_7D_140C -> 7).
                parsed_dte = self.selected_dte
                for d in (7, 21, 60):
                    if f"_{d}D_" in op.contract:
                        parsed_dte = d
                        break
                ok, msg = self.operator_option_order(op.symbol, op.strike, op.kind, "SELL", op.qty, dte=parsed_dte)
                if ok:
                    closed.append(op.contract)
                else:
                    failed.append(f"{op.contract}({msg})")
        if failed and not closed:
            return False, f"Flatten failed: {', '.join(failed)}"
        if failed:
            return True, f"Flattened: {', '.join(closed)} | Failed: {', '.join(failed)}"
        return True, f"Flattened: {', '.join(closed)}" if closed else "Already flat"

    def operator_cancel(self, symbol: str, order_id: int) -> tuple[bool, str]:
        st = self.assets.get(symbol.upper())
        if not st:
            return False, "Unknown symbol"
        ok = st.book.cancel_order(int(order_id))
        return (True, f"Cancelled #{order_id}") if ok else (False, "Order not found")

    def operator_option_order(self, symbol: str, strike: float, kind: str, side: str, qty: int, dte: int = 21) -> tuple[bool, str]:
        sym = symbol.upper()
        st = self.assets.get(sym)
        if not st:
            return False, f"Unknown symbol {sym}"
        if st.halted_permanent:
            return False, f"{sym} is bankrupt/delisted and options are halted"
        if dte not in (7, 21, 60):
            return False, f"Invalid DTE '{dte}' (expected 7, 21, or 60)"
        if side.upper() not in {"BUY", "SELL"}:
            return False, f"Invalid option side '{side}' (expected BUY or SELL)"
        chain = st.term_chains.get(str(dte)) or []
        k_up = kind.upper()
        row = min(chain, key=lambda r: abs(r["strike"] - strike), default=None)
        if not row or k_up not in {"CALL", "PUT"}:
            return False, "Invalid option"
        if abs(strike - row["strike"]) / max(row["strike"], 1.0) > 0.25:
            return False, f"Strike ${strike} not listed for {sym} {dte}D"
        opt = row["call"] if k_up == "CALL" else row["put"]
        ok, msg = self.ledger.trade_option("operator", opt["contract"], sym, k_up, opt["strike"], side, int(qty), opt["price"])
        if ok:
            self.operator_trades.appendleft({"tick": self.tick, "symbol": sym, "action": f"{side.upper()} {k_up}", "qty": qty, "price": opt["price"], "kind": f"{dte}D OPT"})
            self._add_event("OPTIONS", sym, f"You: {msg}", "bull" if side.upper() == "BUY" else "warn")
        return ok, msg

    def _settle_expiring_options(self) -> None:
        """Real option cash settlement when 7D cycle rolls over."""
        marks = self._marks_dollars()
        for acc in self.ledger.accounts.values():
            for cid, pos in list(acc.option_positions.items()):
                if "_7D_" in cid:
                    spot = marks.get(pos.symbol, pos.strike)
                    intrinsic = max(0.0, spot - pos.strike) if pos.kind == "CALL" else max(0.0, pos.strike - spot)
                    acc.cash_cents += intrinsic * pos.qty * 100.0 * 100.0
                    acc.realized_pnl_cents += (intrinsic - pos.avg_price) * pos.qty * 100.0 * 100.0
                    del acc.option_positions[cid]
                    if acc.agent_id == "operator":
                        self._add_event("OPTIONS", pos.symbol, f"Settled expired {cid}: intrinsic ${intrinsic:.2f}", "info")

    def build_view(self, sym: str) -> MarketView:
        st = self.assets[sym]
        snap = st.book.snapshot(depth=12)
        recent_liqs = sum(1 for t in st.recent_liq_ticks if self.tick - t <= 12)
        clk = session_clock(self.tick)
        params = dict(self.params)
        params[f"_vpin_{sym}"] = st.book.vpin()
        for sp, w in self.strategy_weights.items():
            params[f"_strat_w_{sp}"] = w
        params["_news_trust_mult"] = self._latest_news_trust.get(sym, 1.0)
        dcf_t = self._public_dcf_ticks(sym)
        if dcf_t is not None:
            params[f"_public_dcf_ticks_{sym}"] = dcf_t
        return MarketView(
            tick=self.tick, symbol=sym, tick_cents=st.spec.tick_cents,
            last_price_ticks=st.book.last_trade_ticks, open_price_ticks=st.open_price_ticks,
            fair_value_ticks=st.fair_value_ticks, ref_price_ticks=int(round(st.book.ref_price_ticks)),
            spy_basket_fv_ticks=self._spy_basket_implied_ticks(), book=snap,
            sentiment=st.sentiment, vol_fear=st.vol_fear, realized_vol_bps=st.metrics.realized_vol_bps(20),
            ofi=st.metrics.ofi_normalized(), ret_5_bps=st.metrics.ret_bps(5), ret_20_bps=st.metrics.ret_bps(20),
            ema_fast_ticks=st.metrics.ema_fast, ema_slow_ticks=st.metrics.ema_slow,
            rsi_14=st.metrics.rsi_14(), zscore_20=st.metrics.zscore_20(),
            regime=st.metrics.detect_regime(st.halt_remaining > 0, recent_liqs),
            session_phase=clk["phase"], halted=st.halt_remaining > 0,
            mm_pull_active=st.mm_pull_remaining > 0, vix=self.vix,
            recent_headlines=list(self.headlines), recent_posts=list(self.forum)[:10], params=params,
        )

    def _submit_checked(self, req: OrderRequest, marks_cents: dict[str, float]) -> list[Fill]:
        st = self.assets.get(req.symbol)
        acc = self.ledger.accounts.get(req.agent_id)
        if st is None or acc is None:
            return []
        est_cents = float((req.price_ticks or st.book.last_trade_ticks) * st.spec.tick_cents)
        smult = float(self.params.get("short_leverage", 1.0)) if req.species == "Short Fund" else 1.0
        if not req.is_liquidation and not acc.can_submit(req.symbol, req.side, req.qty, est_cents, marks_cents, extra_leverage=smult):
            return []
        _, fills = st.book.submit(req, self.tick)
        for f in fills:
            self.ledger.apply_fill(f)
            self._journal_fill(f)
            self._hasher.update(f"{f.tick}:{f.symbol}:{f.price_ticks}:{f.qty}:{f.aggressor_side.value}".encode())
        return fills

    def _refresh_options_and_vix(self) -> None:
        ivs, eq_drawdowns = [], []
        self._option_marks.clear()
        rf = max(0.005, self.economy.cb.policy_rate_pct / 100.0)
        for sym, st in self.assets.items():
            if st.halted_permanent:
                st.term_chains, st.net_dealer_gamma, st.gex_profile = {}, 0.0, []
                continue
            spot = ticks_to_price(st.book.last_trade_ticks, st.spec.tick_cents)
            op = ticks_to_price(st.open_price_ticks, st.spec.tick_cents)
            iv = st.metrics.implied_vol(st.spec.base_vol, st.vol_fear)
            st.implied_vol = iv
            if st.spec.asset_class in {"equity", "etf"}:
                ivs.append(iv * 100.0)
                eq_drawdowns.append(max(0.0, (op - spot) / max(op, 0.01) * 100.0))
            term, gamma_notl, gex_prof = build_term_chains(sym, spot, iv, st.sentiment, risk_free=rf)
            st.term_chains, st.net_dealer_gamma, st.gex_profile = term, gamma_notl, gex_prof
            for rows in term.values():
                for row in rows:
                    self._option_marks[row["call"]["contract"]] = row["call"]["price"]
                    self._option_marks[row["put"]["contract"]] = row["put"]["price"]
        if ivs:
            # Avoid double-counting vol_fear (already inside implied_vol) so VIX doesn't peg at 85.4.
            avg_iv = sum(ivs) / len(ivs)
            avg_dd = sum(eq_drawdowns) / max(1, len(eq_drawdowns))
            avg_fear = sum(s.vol_fear for s in self.assets.values()) / max(1, len(self.assets))
            target_vix = max(12.0, min(85.0, avg_iv * 0.72 + avg_dd * 1.15 + avg_fear * 4.5))
            alpha = 0.35 if target_vix > self.vix else 0.14
            self.vix = round((1.0 - alpha) * self.vix + alpha * target_vix, 1)

    def _dynamic_borrow_rates(self) -> dict[str, float]:
        rates = {}
        for sym, st in self.assets.items():
            short_sh = sum(abs(a.shares_of(sym)) for a in self.ledger.accounts.values() if a.shares_of(sym) < 0)
            crowd = short_sh / max(1, st.spec.lot_size * 18)
            rate = 0.012 * (1.0 + max(0.0, crowd - 0.6) * 4.5)
            st.borrow_bps_per_tick = min(0.35, rate)
            rates[sym] = st.borrow_bps_per_tick
        return rates

    def _init_replay_symbol(self, sym: str, csv_text: str, ticks_per_bar: int = 3, name: str = "uploaded.csv") -> HistoricalReplaySession:
        sym = sym.upper()
        if sym not in self.assets:
            raise ValueError(f"Unknown symbol {sym}")
        st = self.assets[sym]
        if st.halted_permanent:
            raise ValueError(f"{sym} is bankrupt/delisted")
        bars = parse_ohlcv_csv(csv_text)
        p0 = price_to_ticks(bars[0].close, st.spec.tick_cents)
        st.open_price_ticks = p0
        st.fair_value_ticks = p0
        st.book = LimitOrderBook(p0, symbol=sym, tick_cents=st.spec.tick_cents, collar_pct=0.14)
        st.metrics = MarketMetrics(p0, tick_cents=st.spec.tick_cents, ticks_per_candle=3, max_candles=150)
        sess = HistoricalReplaySession(sym, bars, ticks_per_bar=ticks_per_bar, name=name)
        sess.seed_tick(self.tick)
        view = self.build_view(sym)
        for mm in st.mm_agents:
            for req in mm.on_step(view, self.ledger.accounts[mm.agent_id], self.rng).orders:
                st.book.submit(req, tick=self.tick)
        return sess

    def _historical_status(self, preferred_sym: Optional[str] = None) -> Optional[dict]:
        if not self.historical_replays:
            return self.historical_replay.status_dict() if self.historical_replay else None
        key = preferred_sym.upper() if (preferred_sym and preferred_sym.upper() in self.historical_replays) else None
        if key is None:
            key = self.selected_symbol if self.selected_symbol in self.historical_replays else next(iter(self.historical_replays))
        primary = self.historical_replays[key].status_dict()
        if len(self.historical_replays) > 1:
            primary["active"] = any(not s.finished for s in self.historical_replays.values())
            primary["finished"] = all(s.finished for s in self.historical_replays.values())
        primary["symbols"] = list(self.historical_replays.keys())
        primary["all"] = {s: sess.status_dict() for s, sess in self.historical_replays.items()}
        return primary

    def load_multi_historical_csv(
        self,
        csv_map: dict[str, str],
        ticks_per_bar: int = 3,
        names: Optional[dict[str, str]] = None,
    ) -> dict:
        if not csv_map:
            raise ValueError("csv_map must contain at least one symbol")
        # Validate all symbols and CSVs up front before mutating any state.
        validated: list[tuple[str, str, str]] = []
        for raw_sym, csv_text in csv_map.items():
            sym = raw_sym.upper()
            if sym not in self.assets:
                raise ValueError(f"Unknown symbol {sym}")
            parse_ohlcv_csv(csv_text)
            nm = (names or {}).get(raw_sym) or (names or {}).get(sym) or f"{sym.lower()}.csv"
            validated.append((sym, csv_text, nm))

        self.historical_replays = {}
        for sym, csv_text, nm in validated:
            self.historical_replays[sym] = self._init_replay_symbol(sym, csv_text, ticks_per_bar=ticks_per_bar, name=nm)

        first_sym = validated[0][0]
        if self.selected_symbol not in self.historical_replays:
            self.selected_symbol = first_sym
        self.historical_replay = self.historical_replays[self.selected_symbol]
        syms_str = ", ".join(self.historical_replays.keys())
        bar_counts = ", ".join(f"{s}:{len(sess.bars)}" for s, sess in self.historical_replays.items())
        self._add_event("SYSTEM", "ALL" if len(validated) > 1 else first_sym, f"Loaded synchronized historical CSV replay ({syms_str}; bars {bar_counts} @ {ticks_per_bar}t/bar).", "bull")
        return self._historical_status(self.selected_symbol) or {"active": False}

    def load_historical_csv(self, symbol: str, csv_text: str | dict[str, str], ticks_per_bar: int = 3, name: str = "uploaded.csv") -> dict:
        if isinstance(csv_text, dict):
            return self.load_multi_historical_csv(csv_text, ticks_per_bar=ticks_per_bar)
        sym = symbol.upper()
        sess = self._init_replay_symbol(sym, csv_text, ticks_per_bar=ticks_per_bar, name=name)
        self.selected_symbol = sym
        self.historical_replays = {sym: sess}
        self.historical_replay = sess
        self._add_event("SYSTEM", sym, f"Loaded historical CSV '{name}' ({len(sess.bars)} bars @ {ticks_per_bar}t/bar) onto {sym}.", "bull")
        return self._historical_status(sym) or sess.status_dict()

    def stop_historical_replay(self) -> dict:
        prev = ", ".join(sess.name for sess in self.historical_replays.values()) if self.historical_replays else (self.historical_replay.name if self.historical_replay else "")
        self.historical_replays.clear()
        self.historical_replay = None
        if prev:
            self._add_event("SYSTEM", "ALL", f"Stopped historical CSV replay ({prev}).", "info")
        return {"active": False}

    def step(self) -> int:
        self.tick += 1
        if self.tick % TICKS_PER_DAY == 0:
            # Authentic account-level 16:00 ET Closing-Cross Batch Auction & DTE roll!
            self.dte_elapsed_days += 1
            marks_pre = self._marks_cents()
            for sym, st in self.assets.items():
                if st.halted_permanent:
                    continue
                lot = max(1, st.spec.lot_size)
                bias = int(round(st.sentiment * lot * 1.5))
                buy_q = max(lot, int(round(lot * 2 + max(0, bias))))
                sell_q = max(lot, int(round(lot * 2 + max(0, -bias))))
                moc_orders: list[OrderRequest] = []
                buyer_acc = self.ledger.accounts.get("whale_1")
                seller_acc = self.ledger.accounts.get("llm_arthur") or self.ledger.accounts.get(f"mm_{sym}_2")
                if buyer_acc and buyer_acc.can_submit(sym, Side.BUY, buy_q, float(st.book.last_trade_ticks * st.spec.tick_cents), marks_pre):
                    moc_orders.append(OrderRequest(buyer_acc.agent_id, buyer_acc.species, Side.BUY, OrderType.MARKET, buy_q, tag="MOC_BUY", symbol=sym))
                if seller_acc and seller_acc.can_submit(sym, Side.SELL, sell_q, float(st.book.last_trade_ticks * st.spec.tick_cents), marks_pre):
                    moc_orders.append(OrderRequest(seller_acc.agent_id, seller_acc.species, Side.SELL, OrderType.MARKET, sell_q, tag="MOC_SELL", symbol=sym))
                px_t, auc_fills = st.book.execute_closing_auction(moc_orders, self.tick)
                if auc_fills:
                    tot_q = 0
                    for f in auc_fills:
                        self.ledger.apply_fill(f)
                        self._journal_fill(f)
                        self.tape.appendleft(f)
                        self._hasher.update(f"MOC:{f.tick}:{f.symbol}:{f.price_ticks}:{f.qty}:{f.maker_id}:{f.taker_id}".encode())
                        tot_q += f.qty
                    self._add_event("AUCTION", sym, f"16:00 ET Closing Cross: {sym} cleared {tot_q} sh ({len(auc_fills)} fills) @ ${ticks_to_price(px_t, st.spec.tick_cents):.2f}", "info")
            if self.dte_elapsed_days % 7 == 0:
                self._settle_expiring_options()
            # Periodic retail paycheck top-up so retail never drains permanently!
            for aid, acc in self.ledger.accounts.items():
                if aid.startswith("rtl_"):
                    acc.cash_cents += 1500_00

        # 1) Multi-act scenarios
        due_beats = [b for b in self._scenario_queue if b[0] <= self.tick]
        if due_beats:
            self._scenario_queue = [b for b in self._scenario_queue if b[0] > self.tick]
            for _, kind, payload, target in due_beats:
                if kind == "preset":
                    self.inject_preset(payload, target_symbol=target, source_tag="scenario")
                else:
                    self.inject_custom(payload, target_symbol=target, mode="news")
            if not self._scenario_queue:
                self.active_scenario = ""

        # 2) Auto economic calendar
        if self.params.get("auto_calendar", True) and not self._scenario_queue:
            mod = self.tick % 420
            for cal in ECONOMIC_CALENDAR:
                if cal.offset_tick == mod and self.tick > 15:
                    self._add_event("CALENDAR", cal.target, f"Calendar Release: {cal.title}!", "warn")
                    self.inject_preset(cal.code, target_symbol=cal.target, source_tag="calendar")

        # 3) Delayed follow-ups (respect PureAI zero-puppeteer flag!)
        pure_ai = bool(self.params.get("llm_only_discovery", False))
        for delayed_imp, sym_tag, msg in self.disruptions.pop_due_delayed(self.tick):
            if not pure_ai:
                for s, pct in delayed_imp.items():
                    st = self.assets.get(s)
                    if st:
                        st.fair_value_ticks = max(10, int(round(st.fair_value_ticks * (1.0 + pct))))
                        st.book.update_reference(st.fair_value_ticks, weight=0.40)
                        st.sentiment = max(-1.0, min(1.0, st.sentiment + (-0.5 if pct < 0 else 0.4)))
                        st.vol_fear = min(2.8, st.vol_fear + 0.45)
            self.headlines.append(msg)
            self._add_event("SHOCK", sym_tag, msg, "danger" if sum(delayed_imp.values()) < 0 else "bull")
            self._add_post("wire_desk", "Breaking Wire", "Follow-Up", "@wiredesk", msg, "NEWS", "wire", sym_tag if sym_tag in ASSET_MAP else "SPY")

        # 4) Periodic organic whale/SWF rebalance & short recall squeeze check
        if self.tick % 28 == 0:
            rsym = self.rng.choice(SYMBOLS)
            rside = self.rng.choice([Side.BUY, Side.SELL])
            rq = max(1, int(ASSET_MAP[rsym].lot_size * self.rng.uniform(2.0, 4.0)))
            self.whale.queue_sweep(rsym, rside, rq, slice_size=max(1, rq // 2))
        if self.tick % 65 == 0:
            crowded = max(self.assets.values(), key=lambda x: x.borrow_bps_per_tick)
            if crowded.borrow_bps_per_tick >= 0.04:
                self._add_event("RECALL", crowded.spec.symbol, f"Short borrow spike ({crowded.borrow_bps_per_tick*1000:.0f} bp/d) — locate recall forces covering!", "warn")
                self.whale.queue_sweep(crowded.spec.symbol, Side.BUY, crowded.spec.lot_size * 5)

        # 5) Real historical CSV replay (single or multi-symbol synchronized) OR correlated macro drift & TTL expiry
        replay_syms: set[str] = set()
        if self.historical_replays:
            for rs, sess in list(self.historical_replays.items()):
                if sess.finished:
                    continue
                rst = self.assets.get(rs)
                if not rst:
                    continue
                rep_step = sess.step(ticks_to_price(rst.book.last_trade_ticks, rst.spec.tick_cents), tick=self.tick)
                if rep_step:
                    cur_bar, prev_bar = rep_step
                    replay_syms.add(rs)
                    rst.fair_value_ticks = price_to_ticks(cur_bar.close, rst.spec.tick_cents)
                    rst.book.update_reference(rst.fair_value_ticks, weight=0.50)
                    if prev_bar and prev_bar.close > 0:
                        ret_pct = (cur_bar.close - prev_bar.close) / prev_bar.close * 100.0
                        if abs(ret_pct) >= 3.0:
                            rst.vol_fear = min(2.8, rst.vol_fear + min(0.8, abs(ret_pct) / 10.0))
                            rst.metrics.add_marker(self.tick, rs, "HIST", f"{cur_bar.label[-5:]} {ret_pct:+.1f}%", "#f59e0b")
                            self._add_event("SYSTEM", rs, f"Historical bar {cur_bar.label}: {rs} real close ${cur_bar.close:.2f} ({ret_pct:+.1f}%).", "warn" if ret_pct < 0 else "bull")
                    if sess.finished:
                        stats = sess.tracking_stats()
                        self._add_event("SYSTEM", rs, f"Historical CSV replay finished ({sess.name}): corr={stats['corr']}, RMSE={stats['rmse_pct']}%.", "info")

        macro_z = self.rng.gauss(0.0, 0.00095)
        for sym, st in self.assets.items():
            if sym not in replay_syms and not pure_ai:
                st.fair_value_ticks = max(10, int(round(st.fair_value_ticks * (1.0 + macro_z * st.spec.beta_spy + self.rng.gauss(0.0, st.spec.base_vol)))))
            st.sentiment *= 0.968
            st.vol_fear *= 0.968
            if st.halt_cooldown > 0:
                st.halt_cooldown -= 1
            st.book.expire_stale(self.tick)

        marks_cents = self._marks_cents()
        fills_by_sym: dict[str, list[Fill]] = {s: [] for s in SYMBOLS}
        new_tick_fills: list[Fill] = []

        # 6) Market makers + conditional triggers (STOP/TRAILING_STOP)
        for sym, st in self.assets.items():
            if st.halted_permanent:
                continue
            if st.halt_remaining > 0:
                st.halt_remaining -= 1
                if st.halt_remaining == 0:
                    st.mm_pull_remaining = 0
                    st.book.update_reference(st.fair_value_ticks, weight=0.55)
                    st.book.purge_outside_collar()
                    self._add_event("RESUME", sym, f"{sym} reopened post-halt.", "info")
                continue
            if st.mm_pull_remaining > 0:
                st.mm_pull_remaining -= 1
            for trig in st.book.process_conditionals(self.tick):
                fs = self._submit_checked(trig, marks_cents)
                fills_by_sym[sym].extend(fs); new_tick_fills.extend(fs)
            view = self.build_view(sym)
            for mm in st.mm_agents:
                intent = mm.on_step(view, self.ledger.accounts[mm.agent_id], self.rng)
                if intent.cancel_all:
                    st.book.cancel_all_for_agent(mm.agent_id)
                for req in intent.orders:
                    fs = self._submit_checked(req, marks_cents)
                    fills_by_sym[sym].extend(fs); new_tick_fills.extend(fs)

        # 7) Spaced LLM persona orders (including pairs + options!)
        while self._pending_llm_orders:
            spec, reqs, opt_t, thought = self._pending_llm_orders.popleft()
            for req in reqs:
                st = self.assets.get(req.symbol)
                if not st or st.halted_permanent or st.halt_remaining > 0:
                    continue
                fs = self._submit_checked(req, marks_cents)
                fills_by_sym[req.symbol].extend(fs); new_tick_fills.extend(fs)
                if fs:
                    avg_t = sum(f.price_ticks * f.qty for f in fs) / sum(f.qty for f in fs)
                    tot_q = sum(f.qty for f in fs)
                    self._add_event("LLM_ORDER", req.symbol, f"{spec.handle} {req.side.value} {tot_q} {req.symbol} @ ${ticks_to_price(int(round(avg_t)), st.spec.tick_cents):.2f}", "bull" if req.side == Side.BUY else "warn")
            if opt_t:
                osym, okind, oqty = opt_t
                st = self.assets.get(osym)
                if st and st.term_chains.get("21"):
                    row = st.term_chains["21"][3]  # ATM strike
                    oq = row["call"] if okind == "CALL" else row["put"]
                    self.ledger.trade_option(spec.agent_id, oq["contract"], osym, okind, oq["strike"], "BUY", oqty, oq["price"])

        # 8) Whale sweeps
        if self.whale.has_pending():
            for req in self.whale.pop_orders(self.rng):
                st = self.assets.get(req.symbol)
                if st and not st.halted_permanent and st.halt_remaining == 0:
                    fs = self._submit_checked(req, marks_cents)
                    fills_by_sym[req.symbol].extend(fs); new_tick_fills.extend(fs)

        # 9) Randomized interleaved rule agents across ALL books!
        all_sym_order = list(SYMBOLS)
        self.rng.shuffle(all_sym_order)
        for sym in all_sym_order:
            st = self.assets[sym]
            if st.halted_permanent or st.halt_remaining > 0:
                continue
            view = self.build_view(sym)
            agents = list(st.rule_agents)
            self.rng.shuffle(agents)
            for agent in agents:
                for req in agent.on_step(view, self.ledger.accounts[agent.agent_id], self.rng).orders:
                    fs = self._submit_checked(req, marks_cents)
                    fills_by_sym[sym].extend(fs); new_tick_fills.extend(fs)

        # Interleave fills into Global Tape so symbols mix organically!
        self.rng.shuffle(new_tick_fills)
        for f in new_tick_fills[:60]:
            self.tape.appendleft(f)

        # 10) Borrow carry + forced liquidations
        marks_cents = self._marks_cents()
        borrow_rates = self._dynamic_borrow_rates()
        self.ledger.charge_carry_and_update(marks_cents, self._option_marks, borrow_rates_by_sym=borrow_rates)
        for acc, req in self.ledger.check_liquidations(marks_cents, short_leverage_mult=float(self.params.get("short_leverage", 1.0))):
            st = self.assets.get(req.symbol)
            if not st or st.halt_remaining > 0:
                continue
            fs = self._submit_checked(req, marks_cents)
            fills_by_sym[req.symbol].extend(fs)
            for f in fs:
                self.tape.appendleft(f)
            st.recent_liq_ticks.append(self.tick)
            done = sum(f.qty for f in fs) or req.qty
            st.metrics.add_marker(self.tick, req.symbol, "LIQ", f"LIQ {done}", "#c084fc")
            self._add_event("LIQUIDATION", req.symbol, f"MARGIN CALL: {acc.display_name} force-{req.side.value} {done} {req.symbol} @ ${ticks_to_price(st.book.last_trade_ticks, st.spec.tick_cents):.2f}!", "danger")

        # 11) Update collars, metrics, halts, economy, newsroom & causal graph
        oil_st = self.assets["OIL"]
        spy_st = self.assets["SPY"]
        oil_chg_pct = ((oil_st.book.last_trade_ticks / max(oil_st.open_price_ticks, 1)) - 1.0) * 100.0
        spy_chg_pct = ((spy_st.book.last_trade_ticks / max(spy_st.open_price_ticks, 1)) - 1.0) * 100.0
        econ_events, lob_actions = self.economy.step(self.tick, self._marks_dollars(), self.vix, oil_chg_pct, spy_chg_pct, rng=self.rng)
        for ee in econ_events:
            self._add_event(ee["kind"], ee["symbol"], ee["message"], ee["severity"])
        for act in lob_actions:
            asym = act.get("symbol", "")
            aside = act.get("side", "")
            aqty = int(act.get("qty", 0))
            st_a = self.assets.get(asym)
            if not st_a:
                continue
            if aside == "HALT_DELIST":
                st_a.halted_permanent = True
                st_a.halt_remaining = 999999
                st_a.book.clear_all()
                st_a.metrics.add_marker(self.tick, asym, "HALT", "DELIST", "#ef4444")
                self._add_event("BANKRUPTCY", asym, f"{asym} trading permanently halted & resting book cleared.", "danger")
            elif aside in {"BUY", "SELL"} and aqty > 0 and not st_a.halted_permanent:
                s_enum = Side.BUY if aside == "BUY" else Side.SELL
                self.whale.queue_sweep(asym, s_enum, aqty, slice_size=max(1, aqty // 2))
                self._add_event(str(act.get("tag", "MACRO_FLOW")), asym, f"Closed-loop {act.get('tag', 'FLOW')}: {aside} {aqty} {asym} queued on LOB.", "warn" if aside == "SELL" else "bull")
        for sym_k in list(self._latest_news_trust):
            self._latest_news_trust[sym_k] = 0.90 * self._latest_news_trust[sym_k] + 0.10 * 1.0
        for art in self.economy.pop_due_articles(self.tick):
            rel = float(art.get("reliability", 0.7))
            art_sym = art["symbol"]
            if art_sym in self.assets:
                self._latest_news_trust[art_sym] = round(0.4 + 0.9 * rel, 3)
            self._add_post(art["outlet"].lower().replace(" ", "_"), art["outlet"], f"{art['style']} ({int(rel*100)}% rel)", art["handle"], f"{art['title']} — {art['body']}", "NEWS", "rumor" if art["style"] == "rumor" else "wire", art_sym)
        if self.tick % 20 == 0:
            marks_tmp = self._marks_cents()
            for r in self.ledger.species_leaderboard(marks_tmp, self._option_marks):
                sp = r["species"]
                if sp in self.strategy_weights:
                    delta = 0.04 if r["pnl_pct"] > 0.5 else (-0.04 if r["pnl_pct"] < -0.5 else 0.0)
                    self.strategy_weights[sp] = round(max(0.5, min(1.6, self.strategy_weights[sp] + delta)), 2)
        for sym, st in self.assets.items():
            fs = fills_by_sym[sym]
            if pure_ai and sym not in replay_syms:
                # Zero oracle anchor in PureAI mode — collar follows real traded price exclusively!
                st.book.update_reference(st.book.last_trade_ticks, weight=0.14)
            else:
                st.book.update_reference(int(round(st.book.last_trade_ticks * 0.72 + st.fair_value_ticks * 0.28)), weight=0.14)
            st.metrics.update(self.tick, st.book.last_trade_ticks, st.fair_value_ticks, fs, mid_ticks=st.book.mid_ticks())
            if self.params.get("circuit_breaker", True) and st.halt_remaining == 0 and st.halt_cooldown == 0:
                if abs(st.metrics.ret_bps(5)) >= 880:
                    st.halt_remaining = 8
                    st.halt_cooldown = 32
                    st.metrics.add_marker(self.tick, sym, "HALT", "HALT", "#ef4444")
                    self._add_event("HALT", sym, f"LULD CIRCUIT BREAKER on {sym} @ ${ticks_to_price(st.book.last_trade_ticks, st.spec.tick_cents):.2f} (8t pause).", "danger")

        if self.tick % 2 == 0:
            self._refresh_options_and_vix()
        if self.tick % 3 == 0:
            self._record_equity_point()
        if self.tick % 10 == 0 and self.memory_db:
            self.memory_db.resolve_calls(self._marks_dollars())
        self.recorder.record(self.tick, self.vix, self._marks_dollars(), len(self.events), sum(a.liquidations_count for a in self.ledger.accounts.values()))
        return len(new_tick_fills)

    @staticmethod
    def run_ab_experiment(seed: int = 42, ticks: int = 120, shock_code: str = "war_hormuz") -> dict:
        """Run exact same seed with Circuit Breaker ON vs OFF and compare crash depth & liqs."""
        results = {}
        for cb in (True, False):
            s = MarketSimulation(seed=seed, use_memory_db=False)
            s.params["circuit_breaker"] = cb
            s.params["auto_calendar"] = False
            peak_vix = s.vix
            for t in range(ticks):
                if t == 20:
                    s.inject_preset(shock_code)
                s.step()
                if s.vix > peak_vix:
                    peak_vix = s.vix
            spy_chg = (s.assets["SPY"].book.last_trade_ticks / s.assets["SPY"].open_price_ticks - 1.0) * 100.0
            nvda_chg = (s.assets["NVDA"].book.last_trade_ticks / s.assets["NVDA"].open_price_ticks - 1.0) * 100.0
            results["cb_on" if cb else "cb_off"] = {
                "spy_chg_pct": round(spy_chg, 2),
                "nvda_chg_pct": round(nvda_chg, 2),
                "max_vix": round(peak_vix, 1),
                "end_vix": round(s.vix, 1),
                "halts": sum(1 for e in s.events if e.kind == "HALT"),
                "liquidations": sum(a.liquidations_count for a in s.ledger.accounts.values()),
                "tape_hash": s.tape_hash(),
            }
        return {"seed": seed, "ticks": ticks, "shock": shock_code, **results}

    def ticker_summaries(self) -> dict[str, dict]:
        out: dict[str, dict] = {}
        for sym, st in self.assets.items():
            px = ticks_to_price(st.book.last_trade_ticks, st.spec.tick_cents)
            op = ticks_to_price(st.open_price_ticks, st.spec.tick_cents)
            fv = ticks_to_price(st.fair_value_ticks, st.spec.tick_cents)
            snap = st.book.snapshot(depth=5)
            recent_liqs = sum(1 for t in st.recent_liq_ticks if self.tick - t <= 12)
            spark = [ticks_to_price(p, st.spec.tick_cents) for p in list(st.metrics.prices)[-18:]]
            out[sym] = {
                "symbol": sym, "name": st.spec.name, "sector": st.spec.sector, "asset_class": st.spec.asset_class,
                "price": px, "open": op, "fair_value": fv,
                "change_pct": round(((px - op) / max(op, 0.01)) * 100.0, 2),
                "ret5_pct": round(st.metrics.ret_bps(5) / 100.0, 2),
                "spread_bps": round(snap.spread_bps, 1),
                "vpin": round(st.book.vpin(), 2),
                "borrow_bps": round(st.borrow_bps_per_tick * 1000, 1),
                "ofi": round(st.metrics.ofi_normalized(), 2),
                "rsi": round(st.metrics.rsi_14(), 1),
                "iv_pct": round(st.implied_vol * 100.0, 1),
                "kurtosis": round(st.metrics.excess_kurtosis(), 2),
                "sentiment": round(st.sentiment, 2),
                "regime": st.metrics.detect_regime(st.halt_remaining > 0, recent_liqs),
                "halted": st.halt_remaining > 0 or st.halted_permanent,
                "delisted": st.halted_permanent,
                "spark": spark,
            }
        return out

    def tape_hash(self) -> str:
        return self._hasher.hexdigest()[:16]

    def export_replay(self) -> dict:
        return {
            "version": __version__, "seed": self.seed, "tick": self.tick, "clock": session_clock(self.tick),
            "vix": self.vix, "tape_hash": self.tape_hash(), "tickers": self.ticker_summaries(),
            "frames": list(self.recorder.frames), "earnings": list(self.earnings_log),
            "correlation": correlation_matrix(SYMBOLS, {s: list(self.assets[s].metrics.returns) for s in SYMBOLS}),
            "disruptions": list(self.disruption_log), "events": [e.to_dict() for e in self.events], "forum": [p.to_dict() for p in self.forum],
        }

    def export_csv(self, symbol: str) -> str:
        st = self.assets.get(symbol.upper(), self.assets["NVDA"])
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=["i", "t0", "t1", "o", "h", "l", "c", "v", "fv", "vwap", "ema9", "ema21"])
        w.writeheader()
        for row in st.metrics.all_candles():
            w.writerow(row)
        return buf.getvalue()

    def ui_state(self, llm_status: dict, running: bool, speed: int, symbol: Optional[str] = None, dte: Optional[int] = None, tf: Optional[int] = None) -> dict:
        sym = symbol.upper() if (symbol and symbol.upper() in self.assets) else self.selected_symbol
        exp = str(dte if dte in (7, 21, 60) else self.selected_dte)
        cur_tf = tf if tf in (1, 3, 10) else self.selected_tf
        st = self.assets[sym]
        marks = self._marks_cents()
        summaries = self.ticker_summaries()
        active = summaries[sym]
        op_acc = self.ledger.accounts["operator"].to_summary(marks, self._option_marks)
        op_open = []
        for s_item in self.assets.values():
            op_open.extend(s_item.book.open_orders_for_agent("operator"))
        persona_rows = [
            {
                **self.ledger.accounts[p.agent_id].to_summary(marks, self._option_marks),
                "handle": p.handle, "role": p.role, "tier": p.tier,
                "traits": persona_traits(p),
                "focus": list(p.focus_symbols),
                "can_short": p.can_short,
            }
            for p in PERSONAS
        ]
        persona_rows.sort(key=lambda r: r["pnl"], reverse=True)
        returns_map = {s: list(self.assets[s].metrics.returns) for s in SYMBOLS}
        recent_p = list(self.forum)[:24]
        bulls = sum(1 for fp in recent_p if fp.stance == "BULL")
        bears = sum(1 for fp in recent_p if fp.stance == "BEAR")
        bull_pct = int(round((bulls / max(1, bulls + bears)) * 100))

        mkt_cap_m = sum(c.market_cap_m for c in self.economy.companies.values())
        avg_spread = sum(t["spread_bps"] for t in summaries.values()) / max(1, len(summaries))
        short_val = sum(abs(a.shares_of(s)) * self.assets[s].book.last_trade_ticks * self.assets[s].spec.tick_cents for a in self.ledger.accounts.values() for s in SYMBOLS if a.shares_of(s) < 0) / 100.0
        tot_eq = sum(max(1.0, a.equity_cents(marks, self._option_marks) / 100.0) for a in self.ledger.accounts.values())
        short_int_pct = min(99.0, (short_val / max(1.0, tot_eq)) * 100.0)
        herd_idx = round(abs(bull_pct - 50) / 50.0, 2)

        active_replay = self.historical_replays.get(sym)
        return {
            "version": __version__, "tick": self.tick, "clock": session_clock(self.tick),
            "calendar": upcoming_calendar(self.tick, limit=4), "scenarios": list_scenarios(),
            "active_scenario": self.active_scenario, "seed": self.seed, "running": running,
            "speed": speed, "vix": self.vix, "bull_consensus_pct": bull_pct,
            "selected": sym, "selected_dte": int(exp), "selected_tf": cur_tf,
            "tape_hash": self.tape_hash(), "total_agents": len(self.ledger.accounts),
            "exchange_fees": round(self.ledger.exchange_fees_cents / 100.0, 2),
            "total_liquidations": sum(a.liquidations_count for a in self.ledger.accounts.values()),
            "replay_index": self.recorder.index(),
            "historical": self._historical_status(sym),
            "tickers": list(summaries.values()),
            "correlation": correlation_matrix(SYMBOLS, returns_map, window=60),
            "equity_curves": list(self.equity_curves),
            "active": {
                **active,
                "vwap": st.metrics.vwap_price(),
                "vol_bps": round(st.metrics.realized_vol_bps(20), 1),
                "vol_fear": round(st.vol_fear, 2),
                "net_dealer_gamma": round(st.net_dealer_gamma / 1_000_000.0, 2),
                "collar": [ticks_to_price(st.book.collar_bounds()[0], st.spec.tick_cents), ticks_to_price(st.book.collar_bounds()[1], st.spec.tick_cents)],
                "book": st.book.snapshot(depth=8).to_dict(),
                "candles": st.metrics.all_candles(tf=cur_tf),
                "markers": st.metrics.recent_markers(),
                "histogram": st.metrics.return_histogram(),
                "facts": stylized_facts(list(st.metrics.returns), list(st.metrics.mid_returns)),
                "options": st.term_chains.get(exp, []),
                "gex_profile": st.gex_profile,
                "real_close": round(active_replay.current_bar().close, 4) if active_replay else None,
                "real_series": list(active_replay.real_history) if active_replay else None,
                "real_stats": active_replay.tracking_stats() if active_replay else None,
                "op_entry": round(self.ledger.accounts["operator"].avg_cost_cents.get(sym, 0.0) / 100.0, 2) if self.ledger.accounts["operator"].shares_of(sym) != 0 else None,
                "op_shares": self.ledger.accounts["operator"].shares_of(sym),
            },
            "tape": [f.to_dict() for f in list(self.tape)[:34]],
            "forum": [p.to_dict() for p in list(self.forum)[:42]],
            "events": [e.to_dict() for e in list(self.events)[:48]],
            "earnings": list(self.earnings_log),
            "disruptions": list(self.disruption_log)[:15],
            "leaderboard": self.ledger.species_leaderboard(marks, self._option_marks),
            "personas": persona_rows,
            "operator": {**op_acc, "open_orders": op_open, "trades": list(self.operator_trades)[:25]},
            "params": dict(self.params),
            "presets": DisruptionEngine.list_presets(),
            "economy": self.economy.to_dict(self.vix, mkt_cap_m, avg_spread, herd_idx, short_int_pct),
            "strategy_weights": dict(self.strategy_weights),
            "recorded_llm_count": len(self.recorded_llm_decisions),
            "delisted": [s for s, st_d in self.assets.items() if st_d.halted_permanent],
            "sfc_balanced": self.economy.journal.is_balanced(),
            "sfc_sum_cents": self.economy.journal.global_sum_cents(),
            "multiverse": {
                "checkpoints": self.multiverse.list_checkpoints(),
                "last_timelines": self.multiverse.last_timelines,
                "last_butterfly": self.multiverse.last_butterfly,
            },
            "llm": llm_status,
        }

    def ui_delta(self, llm_status: dict, running: bool, speed: int, symbol: str, dte: int, tf: int) -> dict:
        """Compact delta payload (~4-6 KB instead of 60 KB!) sent on regular ticks."""
        sym = symbol if symbol in self.assets else self.selected_symbol
        st = self.assets[sym]
        marks = self._marks_cents()
        summaries = self.ticker_summaries()
        slim_tickers = [{k: v for k, v in row.items() if k != "spark"} for row in summaries.values()]
        slim_active = {k: v for k, v in summaries[sym].items() if k != "spark"}
        candles = st.metrics.all_candles(tf=tf)
        op_acc = self.ledger.accounts["operator"].to_summary(marks, self._option_marks)
        op_open = []
        for s_item in self.assets.values():
            op_open.extend(s_item.book.open_orders_for_agent("operator"))
        recent_p = list(self.forum)[:24]
        bulls = sum(1 for fp in recent_p if fp.stance == "BULL")
        bears = sum(1 for fp in recent_p if fp.stance == "BEAR")
        active_replay = self.historical_replays.get(sym)
        return {
            "type": "delta",
            "tick": self.tick, "clock": session_clock(self.tick),
            "calendar": upcoming_calendar(self.tick, limit=2),
            "active_scenario": self.active_scenario, "running": running, "speed": speed,
            "vix": self.vix, "bull_consensus_pct": int(round((bulls / max(1, bulls + bears)) * 100)),
            "selected": sym, "selected_dte": dte, "selected_tf": tf,
            "tape_hash": self.tape_hash(),
            "sfc_balanced": self.economy.journal.is_balanced(),
            "sfc_sum_cents": self.economy.journal.global_sum_cents(),
            "delisted": [s for s, st_d in self.assets.items() if st_d.halted_permanent],
            "total_liquidations": sum(a.liquidations_count for a in self.ledger.accounts.values()),
            "historical": self._historical_status(sym),
            "tickers": slim_tickers,
            "active_patch": {
                **slim_active,
                "vwap": st.metrics.vwap_price(),
                "net_dealer_gamma": round(st.net_dealer_gamma / 1_000_000.0, 2),
                "collar": [ticks_to_price(st.book.collar_bounds()[0], st.spec.tick_cents), ticks_to_price(st.book.collar_bounds()[1], st.spec.tick_cents)],
                "book": st.book.snapshot(depth=8).to_dict(),
                "last_candles": candles[-2:],
                "markers": st.metrics.recent_markers(),
                "real_close": round(active_replay.current_bar().close, 4) if active_replay else None,
                "real_series": list(active_replay.real_history) if active_replay else None,
                "real_stats": active_replay.tracking_stats() if active_replay else None,
                "op_entry": round(self.ledger.accounts["operator"].avg_cost_cents.get(sym, 0.0) / 100.0, 2) if self.ledger.accounts["operator"].shares_of(sym) != 0 else None,
                "op_shares": self.ledger.accounts["operator"].shares_of(sym),
            },
            "tape": [f.to_dict() for f in list(self.tape)[:12]],
            "forum_top": [p.to_dict() for p in list(self.forum)[:5]],
            "events_top": [e.to_dict() for e in list(self.events)[:5]],
            "operator": {**op_acc, "open_orders": op_open, "trades": list(self.operator_trades)[:5]},
            "llm": llm_status,
        }
