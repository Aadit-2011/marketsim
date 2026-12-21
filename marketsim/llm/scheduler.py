from __future__ import annotations

import asyncio
import random
import time
from collections import deque
from dataclasses import dataclass
from typing import Callable, Optional

from ..engine.assets import ASSET_MAP, SYMBOLS
from ..engine.ledger import Account
from ..engine.memory_db import PersonaMemoryDB
from ..engine.models import ForumPost, OrderRequest, OrderType, Side
from .client import OpenAICompatClient
from .personas import PersonaSpec, persona_traits


_JSON_CONTRACT = (
    "\n\nRespond ONLY with a valid JSON object (no markdown fences, no extra prose):\n"
    '{"symbol":"<SPY|NVDA|AAPL|TSLA|JPM|LMT|GOLD|OIL|TLT|BTC>",'
    '"action":"BUY|SELL|SHORT|COVER|HOLD","qty":<int 0-200>,'
    '"pair_symbol":"<optional hedge ticker or empty>","pair_action":"<BUY|SHORT or empty>",'
    '"option_action":"<BUY_CALL|BUY_PUT or empty>",'
    '"confidence":<int 0-100>,"stance":"BULL|BEAR|NEUTRAL",'
    '"reply_to":"<@handle or empty>","thought":"<sharp desk reasoning <= 160 chars>",'
    '"forum_post":"<memorable in-character post reacting to headlines/earnings/rivals <= 210 chars>"}'
)

_DISRUPT_PROMPT = (
    "You are an institutional macro & equity-risk event analyst calibrated to real history "
    "(SVB Mar 2023, VW Dieselgate -20%, Abqaiq Oil +15%, Ukraine 2022 LMT/GOLD, Micron beat+cut -10%). "
    "Output JSON ONLY:\n"
    '{"category":"ETHICS|WAR|MACRO|EARNINGS|SQUEEZE|SUPPLY|BANK|CYBER|CAPITAL|CUSTOM",'
    '"primary_symbol":"<ticker or ALL>","title":"<2-4 words>","esg_divest":<bool>,'
    '"vol_fear":<0.4-2.0>,"mm_pull_ticks":<0-8>,"impacts":{"SYMBOL":<pct float e.g. -12.5 or +6.0>}}'
)


@dataclass
class PersonaDecision:
    persona: PersonaSpec
    symbol: str
    orders: list[OrderRequest]
    option_trade: Optional[tuple[str, str, int]]  # (symbol, "CALL"|"PUT", qty)
    action_summary: str
    stance: str
    confidence: int
    thought: str
    forum_post: str
    source: str
    model_used: str = ""
    reply_to_handle: str = ""
    reply_to_id: Optional[int] = None


class SpacedLLMScheduler:
    """Multi-tier spaced LLM + SQLite memory + pairs/options + context-aware social wire."""

    def __init__(
        self,
        client: OpenAICompatClient,
        personas: list[PersonaSpec],
        memory_db: PersonaMemoryDB,
        state_provider: Callable[[], tuple[dict, dict[str, Account], list[str], list[ForumPost], float, str, list[str]]],
        on_decision: Callable[[PersonaDecision], None],
        active_check: Optional[Callable[[], bool]] = None,
        pure_ai_check: Optional[Callable[[], bool]] = None,
    ) -> None:
        self.client = client
        self.personas = personas
        self.memory_db = memory_db
        self._state_provider = state_provider
        self._on_decision = on_decision
        self._active_check = active_check
        self._pure_ai_check = pure_ai_check
        self.llm_enabled: bool = client.configured
        self._urgent: deque[tuple[str, Optional[str]]] = deque(maxlen=24)
        self._cursor = 0
        self._last_launch = 0.0
        self._last_rule = 0.0
        self._last_auto_wave = 0.0
        self._rng = random.Random(777)
        self._tasks: set[asyncio.Task] = set()
        self._main_task: Optional[asyncio.Task] = None
        self._running = False

    def arm_smoke_check(self) -> None:
        """Queue 1 cheap verification call on enable so user sees live traffic immediately."""
        self._urgent.appendleft(("llm_apex_pod", "NVDA"))

    def reset(self) -> None:
        self._urgent.clear()
        self._cursor = 0

    def trigger_event_wave(self, category: str, target_symbol: str, is_rumor: bool = False, auto: bool = False) -> None:
        now = time.monotonic()
        if auto and (now - self._last_auto_wave) < 35.0:
            return
        if auto:
            self._last_auto_wave = now
        # Compact 4-persona waves preserve credits while creating crisp multi-voice reactions.
        if is_rumor:
            ids = ["llm_chad", "llm_viktor", "llm_gs", "llm_dave"]
        elif category == "ETHICS":
            ids = ["llm_esg", "llm_viktor", "llm_gs", "llm_dave"]
        elif category == "WAR":
            ids = ["llm_strait", "llm_swf", "llm_elena", "llm_arthur"]
        elif category == "MACRO":
            ids = ["llm_fed", "llm_elena", "llm_citadel", "llm_satoshi"]
        elif category == "BANK":
            ids = ["llm_fed", "llm_viktor", "llm_swf", "llm_satoshi"]
        elif auto:
            ids = ["llm_apex_pod", "llm_viktor", "llm_gs"]
        else:
            ids = ["llm_apex_pod", "llm_citadel", "llm_viktor", "llm_chad"]
        sym = target_symbol if target_symbol in ASSET_MAP else None
        for aid in reversed(ids):
            self._urgent.appendleft((aid, sym))

    def _next_pick(self) -> tuple[PersonaSpec, Optional[str]]:
        while self._urgent:
            aid, sym = self._urgent.popleft()
            for p in self.personas:
                if p.agent_id == aid:
                    return p, sym
        p = self.personas[self._cursor % len(self.personas)]
        self._cursor += 1
        return p, None

    async def interpret_disruption(self, headline: str) -> Optional[dict]:
        if not (self.llm_enabled and self.client.configured) or self.client.budget_exhausted_reason():
            return None
        parsed, _ = await self.client.complete_json(_DISRUPT_PROMPT, f"Breaking headline: {headline}", tier="workhorse", max_tokens=450)
        return parsed

    def start(self) -> None:
        if self._main_task is None or self._main_task.done():
            self._running = True
            self._main_task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        self._running = False
        if self._main_task and not self._main_task.done():
            self._main_task.cancel()
        for t in list(self._tasks):
            t.cancel()
        if self._main_task:
            try:
                await self._main_task
            except asyncio.CancelledError:
                pass

    async def _loop(self) -> None:
        while self._running:
            try:
                now = time.monotonic()
                tickers, accounts, headlines, posts, vix, phase, earnings_notes = self._state_provider()
                if not tickers:
                    await asyncio.sleep(0.4)
                    continue
                is_live_ok = (
                    self.llm_enabled
                    and self.client.configured
                    and not self.client.budget_exhausted_reason()
                    and (self._active_check() if self._active_check else True)
                )
                use_llm = is_live_ok and (not self.client.config.event_only or bool(self._urgent))
                if use_llm:
                    if len(self._tasks) >= self.client.config.max_concurrency:
                        await asyncio.sleep(0.2)
                        continue
                    wait = self.client.config.min_interval_sec - (now - self._last_launch)
                    if wait > 0:
                        await asyncio.sleep(min(wait, 0.35))
                        continue
                    persona, forced_sym = self._next_pick()
                    acc = accounts.get(persona.agent_id)
                    if acc is None:
                        continue
                    self._last_launch = time.monotonic()
                    task = asyncio.create_task(self._execute_llm(persona, forced_sym, tickers, acc, headlines, posts, vix, phase, earnings_notes))
                    self._tasks.add(task)
                    task.add_done_callback(self._tasks.discard)
                else:
                    if (now - self._last_rule) < 1.35:
                        await asyncio.sleep(0.25)
                        continue
                    self._last_rule = now
                    persona, forced_sym = self._next_pick()
                    acc = accounts.get(persona.agent_id)
                    if acc is None:
                        continue
                    dec = self._heuristic(persona, forced_sym, tickers, acc, headlines, posts, vix, earnings_notes)
                    self.memory_db.record_decision(persona.agent_id, dec.symbol, dec.action_summary, tickers[dec.symbol]["price"], dec.thought, dec.stance, dec.reply_to_handle)
                    self._on_decision(dec)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                import logging
                logging.getLogger(__name__).warning("Scheduler loop error: %s", exc)
                await asyncio.sleep(0.6)

    async def _execute_llm(
        self, p: PersonaSpec, forced_sym: Optional[str], tickers: dict, acc: Account,
        headlines: list[str], posts: list[ForumPost], vix: float, phase: str, earnings_notes: list[str],
    ) -> None:
        sym = forced_sym or self._rng.choice(p.focus_symbols)
        pure_ai = bool(self._pure_ai_check()) if self._pure_ai_check else False
        tape_lines = []
        for s in SYMBOLS:
            d = tickers[s]
            fv_txt = f" FV=${d['fair_value']:.2f}" if (p.sees_fair_value_hint and not pure_ai) else ""
            tape_lines.append(f"{s}: ${d['price']:.2f} ({d['change_pct']:+.2f}%, 5t {d['ret5_pct']:+.2f}%, RSI {d['rsi']:.0f}, OFI {d['ofi']:+.2f}{fv_txt})")
        forum_txt = "\n".join(f"- {fp.handle} [{fp.symbol}/{fp.stance}]: {fp.text[:140]}" for fp in posts[:4]) or "(quiet)"
        hl_txt = "\n".join(f"- {h[:120]}" for h in headlines[-3:]) or "(none)"
        earn_txt = "\n".join(f"- {e[:120]}" for e in earnings_notes[-2:]) or "(none)"
        mems, hit_rate, rival = self.memory_db.recent_context(p.agent_id, limit=3)
        marks = {s: tickers[s]["price"] * 100.0 for s in SYMBOLS}
        pnl = (acc.equity_cents(marks) - acc.initial_equity_cents) / 100.0
        pos_txt = ", ".join(f"{k}:{v}" for k, v in acc.positions.items() if v != 0) or "flat"

        tr = persona_traits(p)
        user_prompt = (
            f"Phase:{phase} VIX={vix:.1f} Focus:{sym} Hit:{hit_rate*100:.0f}% PnL:${pnl:+,.0f} Cash:${acc.cash_cents/100:,.0f} Pos:{pos_txt}\n"
            f"Traits: risk={tr['risk_tolerance']} greed={tr['greed']} fear={tr['fear']} herd={tr['herd_mentality']} bankTrust={tr['trust_in_banks']} newsTrust={tr['trust_in_news']}\n"
            + (f"Rival:{rival}\n" if rival else "")
            + "Tape:\n" + "\n".join(tape_lines)
            + f"\nEarn:{earn_txt}\nNews:{hl_txt}\nFeed:\n{forum_txt}\nMem:" + (" | ".join(m[:90] for m in mems) or "fresh")
        )
        data, model_used = await self.client.complete_json(p.system_prompt + _JSON_CONTRACT, user_prompt, tier=p.tier, max_tokens=700)
        if not data:
            dec = self._heuristic(p, forced_sym, tickers, acc, headlines, posts, vix, earnings_notes)
            self._on_decision(dec)
            return

        chosen = str(data.get("symbol", sym)).upper().strip()
        if chosen not in ASSET_MAP:
            chosen = sym
        spec = ASSET_MAP[chosen]
        action = str(data.get("action", "HOLD")).upper().strip()
        if action not in {"BUY", "SELL", "SHORT", "COVER", "HOLD"}:
            action = "HOLD"
        cur_pos = acc.shares_of(chosen)
        if action == "SHORT" and not p.can_short:
            action = "SELL" if cur_pos > 0 else "HOLD"
        if action == "COVER" and cur_pos >= 0:
            action = "HOLD"
        if action == "SELL" and not p.can_short and cur_pos <= 0:
            action = "HOLD"
        try:
            qty = max(0, min(spec.lot_size * 10, int(round(float(data.get("qty", 0))))))
        except (TypeError, ValueError):
            qty = 0
        if action == "HOLD":
            qty = 0
        elif qty == 0:
            qty = max(1, spec.lot_size * 2)
        if action == "COVER":
            qty = min(qty, abs(cur_pos))
        if action == "SELL" and not p.can_short:
            qty = min(qty, cur_pos)

        orders: list[OrderRequest] = []
        summary_parts: list[str] = []
        if action != "HOLD" and qty > 0:
            side = Side.BUY if action in {"BUY", "COVER"} else Side.SELL
            orders.append(OrderRequest(p.agent_id, p.species, side, OrderType.MARKET, qty, tag=f"LLM_{action}", symbol=chosen))
            summary_parts.append(f"{action} {qty} {chosen}")

        # Optional atomic 2nd leg for pairs / macro hedging!
        pair_sym = str(data.get("pair_symbol", "")).upper().strip()
        pair_act = str(data.get("pair_action", "")).upper().strip()
        if pair_sym in ASSET_MAP and pair_sym != chosen and pair_act in {"BUY", "SHORT"}:
            if pair_act == "BUY" or p.can_short:
                pspec = ASSET_MAP[pair_sym]
                pq = max(1, int(pspec.lot_size * 1.6))
                orders.append(OrderRequest(p.agent_id, p.species, Side.BUY if pair_act == "BUY" else Side.SELL, OrderType.MARKET, pq, tag=f"PAIR_{pair_act}", symbol=pair_sym))
                summary_parts.append(f"{pair_act} {pq} {pair_sym}")

        # Optional live option trade!
        opt_trade = None
        opt_act = str(data.get("option_action", "")).upper().strip()
        if opt_act in {"BUY_CALL", "BUY_PUT"}:
            kind = "CALL" if opt_act == "BUY_CALL" else "PUT"
            opt_trade = (chosen, kind, 1)
            summary_parts.append(f"+1 {chosen} {kind[0]}")

        stance = str(data.get("stance", "NEUTRAL")).upper().strip()
        if stance not in {"BULL", "BEAR", "NEUTRAL"}:
            stance = "BULL" if action in {"BUY", "COVER"} else ("BEAR" if action in {"SELL", "SHORT"} else "NEUTRAL")
        thought = str(data.get("thought", "")).strip()[:180]
        post = str(data.get("forum_post", "")).strip()[:230] or thought
        reply_to = str(data.get("reply_to", "")).strip()[:24]
        reply_id = None
        if reply_to:
            if not reply_to.startswith("@"):
                reply_to = "@" + reply_to
            for fp in posts[:12]:
                if fp.handle.lower() == reply_to.lower():
                    reply_id = fp.post_id
                    break
        summary = " / ".join(summary_parts) if summary_parts else "HOLD"
        try:
            conf = max(0, min(100, int(round(float(data.get("confidence", 60))))))
        except (TypeError, ValueError):
            conf = 60

        self.memory_db.record_decision(p.agent_id, chosen, summary, tickers[chosen]["price"], thought, stance, reply_to)
        self._on_decision(PersonaDecision(p, chosen, orders, opt_trade, summary, stance, conf, thought, post, "llm", model_used, reply_to, reply_id))

    def _heuristic(
        self, p: PersonaSpec, forced_sym: Optional[str], tickers: dict, acc: Account,
        headlines: list[str], posts: list[ForumPost], vix: float, earnings_notes: list[str],
    ) -> PersonaDecision:
        sym = forced_sym if (forced_sym in ASSET_MAP) else self._rng.choice(p.focus_symbols)
        d = tickers[sym]
        spec = ASSET_MAP[sym]
        px, fv = d["price"], d["fair_value"]
        gap = (fv - px) / max(px, 0.01)
        r5, chg, sent, rsi = d["ret5_pct"], d["change_pct"], d["sentiment"], d["rsi"]

        rival = next((fp for fp in posts[:8] if fp.author_id != p.agent_id and fp.symbol == sym and fp.stance in {"BULL", "BEAR"}), None)
        reply_to_handle, reply_to_id = "", None
        if rival and self._rng.random() < 0.62:
            reply_to_handle, reply_to_id = rival.handle, rival.post_id

        orders: list[OrderRequest] = []
        opt_trade: Optional[tuple[str, str, int]] = None
        action, stance, conf = "HOLD", "NEUTRAL", 58
        tr = persona_traits(p)
        risk_mult = 0.6 + (tr["risk_tolerance"] / 100.0) * 0.9
        qty = max(1, int(round(spec.lot_size * (2.4 if p.tier == "frontier" else 1.4 if p.tier == "workhorse" else 1.0) * risk_mult)))
        post, thought = "", ""
        hl = (headlines[-1] if headlines else "").lower()
        is_rumor = bool(posts and posts[0].source == "rumor" and posts[0].symbol == sym)

        def pair_hedge(h_sym: str, h_side: Side) -> None:
            hs = ASSET_MAP[h_sym]
            orders.append(OrderRequest(p.agent_id, p.species, h_side, OrderType.MARKET, max(1, hs.lot_size), tag="PAIR_HDG", symbol=h_sym))

        # Sharp, context-aware offline dialogue referencing actual claims/tickers/VIX/earnings!
        if is_rumor and p.agent_id in {"llm_viktor", "llm_gs", "llm_margaret"}:
            action, stance, conf = ("SHORT" if posts[0].stance == "BULL" and p.can_short else "HOLD"), "BEAR", 78
            post = f"Zero SEC/wire confirmation on that {sym} rumor at ${px:,.2f}. Fading speculative chase."
        elif is_rumor and p.agent_id in {"llm_chad", "llm_goblin"}:
            action, stance, conf = ("BUY" if sent >= 0 else ("SHORT" if p.can_short else "SELL")), ("BULL" if sent >= 0 else "BEAR"), 83
            opt_trade = (sym, "CALL" if action == "BUY" else "PUT", 1)
            post = f"Rumor or not, {sym} order book is moving (${px:,.2f}) — slapping a 1-lot option on top!"
        elif p.agent_id == "llm_esg":
            if any(w in hl for w in ("ethic", "scandal", "toxic", "labor", "safety", "vw/boeing")) or sent < -0.55:
                if acc.shares_of(sym) > 0:
                    action, stance, conf, qty = "SELL", "BEAR", 92, min(acc.shares_of(sym), spec.lot_size * 5)
                    pair_hedge("GOLD", Side.BUY)
                    post = f"Mandate breach on {sym} (${px:,.2f}). Dumping {qty} sh & rotating directly into GOLD."
                else:
                    sym = "GOLD"; d = tickers["GOLD"]; spec = ASSET_MAP["GOLD"]; px = d["price"]
                    action, stance, conf, qty = "BUY", "BULL", 80, spec.lot_size * 2
                    post = f"Reallocating screened ESG capital into GOLD @ ${px:,.2f}."
            else:
                post = f"Governance monitoring clean on {sym} ({chg:+.1f}%); ESG score intact."
        elif p.agent_id == "llm_citadel":
            if gap < -0.015 and sym in {"NVDA", "TSLA", "AAPL"}:
                action, stance, conf = "SHORT", "BEAR", 81
                pair_hedge("GOLD", Side.BUY)
                post = f"Pair trade: short {sym} @ ${px:,.2f} vs long GOLD hedge (VIX {vix:.1f}, OFI {d['ofi']:+.2f})."
            elif gap > 0.015:
                action, stance, conf = "BUY", "BULL", 79
                post = f"Pod adding {sym} @ ${px:,.2f} — clean risk/reward vs intrinsic ${fv:,.2f}."
            else:
                post = f"Relative-value spread neutral on {sym} (${px:,.2f}). Running tight VaR."
        elif p.agent_id == "llm_swf":
            if vix > 28 or chg < -4.0:
                sym = "GOLD" if self._rng.random() < 0.6 else "TLT"
                d = tickers[sym]; spec = ASSET_MAP[sym]; px = d["price"]
                action, stance, conf, qty = "BUY", "BULL", 84, spec.lot_size * 3
                post = f"Stress regime (VIX {vix:.1f}): Sovereign fund adding {qty} {sym} @ ${px:,.2f}."
            else:
                sym = self._rng.choice(["SPY", "AAPL", "GOLD"])
                d = tickers[sym]; spec = ASSET_MAP[sym]; px = d["price"]
                action, stance, conf, qty = "BUY", "BULL", 70, max(1, spec.lot_size)
                post = f"Scheduled sovereign rebalance buying {qty} {sym} @ ${px:,.2f}."
        elif p.agent_id == "llm_chad":
            if r5 > 0.4 or chg > 2.0:
                action, stance, conf = "BUY", "BULL", 87
                opt_trade = (sym, "CALL", 1)
                post = f"{sym} {'ripping' if chg >= 0 else 'bouncing'} {chg:+.1f}% to ${px:,.2f}! Buying shares + 1C."
            elif rival and rival.stance == "BEAR":
                action, stance, conf = "BUY", "BULL", 75
                post = f"{rival.handle} keeps calling tops on {sym} (${px:,.2f}). Buying the dip out of spite."
            else:
                post = f"Waiting on {sym} (${px:,.2f}, VIX {vix:.1f}) for the next breakout candle."
        elif p.agent_id == "llm_viktor":
            if rival and rival.stance == "BULL" and (gap < -0.008 or chg > 3.0):
                action, stance, conf = "SHORT", "BEAR", 84
                opt_trade = (sym, "PUT", 1)
                post = f"Love seeing {rival.handle} chase {sym} at ${px:,.2f}. Shorting shares + 1P."
            elif any(w in hl for w in ("probe", "scandal", "fraud", "cut", "guide")):
                action, stance, conf = "SHORT", "BEAR", 86
                post = f"Told everyone about {sym} margin/governance cracks. Pressing short at ${px:,.2f}."
            else:
                post = f"Forensic watch on {sym} (${px:,.2f}, FV gap {gap*100:+.1f}%)."
        elif p.agent_id == "llm_gs":
            if earnings_notes and sym in earnings_notes[-1]:
                en = earnings_notes[-1]
                action = "BUY" if "RAISED" in en else ("SHORT" if "CUT" in en else "HOLD")
                stance = "BULL" if action == "BUY" else ("BEAR" if action == "SHORT" else "NEUTRAL")
                conf = 79
                post = f"POST-CALL NOTE: {en[:145]}"
            elif gap > 0.016:
                action, stance, conf = "BUY", "BULL", 75
                post = f"UPGRADE {sym} → Buy, PT ${fv * 1.07:,.2f} (spot ${px:,.2f})."
            elif gap < -0.016:
                action, stance, conf = "SHORT", "BEAR", 75
                post = f"DOWNGRADE {sym} → Sell, PT ${fv * 0.93:,.2f} on risk-reward skew."
            else:
                post = f"Reiterating Hold on {sym} (${px:,.2f}); spreads {d['spread_bps']:.0f}bp."
        elif p.agent_id == "llm_dave":
            if chg < -5.0 or vix > 28:
                if acc.shares_of(sym) > 0:
                    action, stance, conf, qty = "SELL", "BEAR", 72, max(1, min(acc.shares_of(sym), spec.lot_size))
                post = f"{'Down' if chg < 0 else 'Up'} {abs(chg):.1f}% on {sym} (${px:,.2f}) with VIX at {vix:.1f} - trimming to protect sleep."
            else:
                post = f"Watching {sym} (${px:,.2f}) and GOLD (${tickers['GOLD']['price']:,.2f}) — staying cautious."
        elif p.agent_id == "llm_gamma":
            action = "BUY" if r5 > 0.3 else ("SHORT" if r5 < -0.3 else "HOLD")
            stance = "BULL" if action == "BUY" else ("BEAR" if action == "SHORT" else "NEUTRAL")
            post = f"Dealer gamma hedge active on {sym} @ ${px:,.2f} (IV {d['iv_pct']:.0f}%, VIX {vix:.1f})."
        elif p.agent_id == "llm_wire":
            hot = max(tickers.values(), key=lambda x: abs(x["change_pct"]))
            post = f"WIRE: Leader {hot['symbol']} {hot['change_pct']:+.2f}% (${hot['price']:,.2f}) | VIX {vix:.1f} | GOLD ${tickers['GOLD']['price']:,.2f}."
        elif p.agent_id == "llm_intern":
            post = f"{sym} kurt {d['kurtosis']:+.1f}, OFI {d['ofi']:+.2f}, sprd {d['spread_bps']:.0f}bp. Fat tails alive & well."
        elif p.agent_id == "llm_strait":
            if tickers["OIL"]["change_pct"] > 2.0 or any(w in hl for w in ("war", "hormuz", "abqaiq", "tanker")):
                sym = self._rng.choice(["OIL", "LMT", "GOLD"])
                d = tickers[sym]; spec = ASSET_MAP[sym]; px = d["price"]
                action, stance, conf, qty = "BUY", "BULL", 86, spec.lot_size * 2
                post = f"Geopolitical supply premium active — lifting {sym} @ ${px:,.2f}."
            else:
                post = f"OIL ${tickers['OIL']['price']:.2f} | LMT ${tickers['LMT']['price']:.2f} | GOLD ${tickers['GOLD']['price']:,.2f}."
        elif p.agent_id == "llm_apex_pod":
            bull_p = max(5, min(95, int(round(50 + gap * 780 + sent * 15))))
            if gap > 0.014 or (d["ofi"] > 0.28 and rsi < 66):
                action, stance, conf = "BUY", "BULL", 78
                post = f"IC Memo [{sym}]: Bull {bull_p} / Bear {100-bull_p} — executing BUY {qty} @ ${px:,.2f}."
            elif gap < -0.014 or d["ofi"] < -0.32:
                action, stance, conf = "SHORT", "BEAR", 76
                post = f"IC Memo [{sym}]: Bear {100-bull_p} / Bull {bull_p} — executing SHORT {qty} @ ${px:,.2f}."
            else:
                post = f"IC Memo [{sym}]: No asymmetric edge (RSI {rsi:.0f}). Flat."
        else:
            if gap > 0.012 or (d["ofi"] > 0.26 and rsi < 65):
                action, stance, conf = "BUY", "BULL", 74
                post = f"Adding {sym} @ ${px:,.2f} (OFI {d['ofi']:+.2f}, FV gap {gap*100:+.1f}%)."
            elif gap < -0.012 or (d["ofi"] < -0.26 and rsi > 40):
                action, stance, conf = ("SHORT" if p.can_short else "SELL"), "BEAR", 74
                post = f"Reducing/shorting {sym} @ ${px:,.2f} on rich print vs flow."
            else:
                post = f"Monitoring {sym} (${px:,.2f}) | RSI {rsi:.0f} | VIX {vix:.1f}."

        cur_pos = acc.shares_of(sym)
        if action == "SHORT" and not p.can_short:
            action = "SELL" if cur_pos > 0 else "HOLD"
        if action == "SELL" and not p.can_short and cur_pos <= 0:
            action = "HOLD"
        if action == "SELL" and not p.can_short:
            qty = min(qty, cur_pos)

        parts = []
        if action != "HOLD" and qty > 0:
            orders.insert(0, OrderRequest(p.agent_id, p.species, Side.BUY if action in {"BUY", "COVER"} else Side.SELL, OrderType.MARKET, qty, tag=f"RULE_{action}", symbol=sym))
            parts.append(f"{action} {qty} {sym}")
        for extra in orders[1:] if (action != "HOLD" and qty > 0) else orders:
            parts.append(f"{extra.side.value} {extra.qty} {extra.symbol}")
        if opt_trade:
            parts.append(f"+1 {opt_trade[1][0]}")
        summary = " / ".join(parts) if parts else "HOLD"
        return PersonaDecision(p, sym, orders, opt_trade, summary, stance, conf, thought or f"Context ({sym}, VIX {vix:.1f})", post, "rule", "rules", reply_to_handle, reply_to_id)
