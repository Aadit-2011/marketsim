from __future__ import annotations

import random

from ..engine.assets import ASSET_MAP
from ..engine.ledger import Account
from ..engine.models import AgentIntent, MarketView, OrderRequest, OrderType, Side
from .base import Agent


class MarketMakerAgent(Agent):
    """Avellaneda-Stoikov + VPIN-toxicity-aware Market Maker with deep backstop."""

    def __init__(self, agent_id: str, display_name: str, symbol: str, spread_mult: float = 1.0, levels: int = 5) -> None:
        super().__init__(agent_id, display_name, species="Market Maker")
        self.symbol = symbol
        self.spread_mult = spread_mult
        self.levels = levels

    def on_step(self, view: MarketView, account: Account, rng: random.Random) -> AgentIntent:
        spec = ASSET_MAP[self.symbol]
        if view.params.get("llm_only_discovery"):
            ref_f = (view.book.microprice_ticks * 0.55) + (view.ref_price_ticks * 0.45)
        else:
            ref_f = (view.book.microprice_ticks * 0.42) + (view.ref_price_ticks * 0.40) + (view.fair_value_ticks * 0.18)
        ref = max(10, int(round(ref_f)))

        if view.mm_pull_active:
            wide = max(10, int(round(ref * 0.026)))
            qty_b1 = max(1, int(round(spec.lot_size * 0.90)))
            qty_b2 = max(1, int(round(spec.lot_size * 1.80)))
            qty_b3 = max(1, int(round(spec.lot_size * 3.00)))
            return AgentIntent(
                cancel_all=True,
                orders=[
                    OrderRequest(self.agent_id, self.species, Side.BUY, OrderType.LIMIT, qty_b1, price_ticks=max(1, ref - wide), ttl_ticks=3, tag="MM_BK", symbol=self.symbol),
                    OrderRequest(self.agent_id, self.species, Side.SELL, OrderType.LIMIT, qty_b1, price_ticks=ref + wide, ttl_ticks=3, tag="MM_BK", symbol=self.symbol),
                    OrderRequest(self.agent_id, self.species, Side.BUY, OrderType.LIMIT, qty_b2, price_ticks=max(1, int(ref - wide * 1.9)), ttl_ticks=3, tag="MM_BK2", symbol=self.symbol),
                    OrderRequest(self.agent_id, self.species, Side.SELL, OrderType.LIMIT, qty_b2, price_ticks=int(ref + wide * 1.9), ttl_ticks=3, tag="MM_BK2", symbol=self.symbol),
                    OrderRequest(self.agent_id, self.species, Side.BUY, OrderType.LIMIT, qty_b3, price_ticks=max(1, int(ref - wide * 2.9)), ttl_ticks=3, tag="MM_BK3", symbol=self.symbol),
                    OrderRequest(self.agent_id, self.species, Side.SELL, OrderType.LIMIT, qty_b3, price_ticks=int(ref + wide * 2.9), ttl_ticks=3, tag="MM_BK3", symbol=self.symbol),
                ],
            )

        mm_fear = float(view.params.get("mm_fear", 1.0))
        vpin = float(view.params.get(f"_vpin_{self.symbol}", 0.25))
        base_half_bps = spec.base_spread_bps * 0.48 * self.spread_mult
        # VPIN widens spreads when informed one-sided sweeps appear; cap prevents blowouts.
        tox_bps = min(28.0, vpin * 14.0 * mm_fear)
        vol_bps = min(55.0, (view.realized_vol_bps * 0.26) * (1.0 + view.vol_fear * 0.48) * mm_fear)
        half_ticks = max(1, int(round(ref * ((base_half_bps + vol_bps + tox_bps) / 10000.0))))

        shares = account.shares_of(self.symbol)
        inv_units = shares / max(spec.lot_size, 1)
        # Dollar-notional risk awareness (uses private account state only — zero oracle).
        inv_notional_cents = shares * ref * spec.tick_cents
        notional_ratio = inv_notional_cents / max(account.initial_equity_cents, 1.0)
        eff_inv = inv_units + notional_ratio * 2.5
        inv_skew = max(-half_ticks * 4, min(half_ticks * 4, int(round(eff_inv * max(1.0, half_ticks * 0.30)))))
        reservation = max(10, ref - inv_skew)

        # Taper the side adding inventory risk when notional/lot exposure grows.
        risk_p = max(-0.85, min(0.85, eff_inv * 0.14))
        bid_inv_mult = max(0.20, 1.0 - max(0.0, risk_p))
        ask_inv_mult = max(0.20, 1.0 + min(0.0, risk_p))

        qty_scale = max(0.45, min(1.25, 1.0 / (1.0 + view.vol_fear * 0.24 * mm_fear + vpin * 0.38)))
        orders: list[OrderRequest] = []
        for lvl in range(self.levels):
            step = half_ticks + lvl * max(2, int(round(half_ticks * 0.78)))
            bid_p = max(1, reservation - step)
            ask_p = max(bid_p + 1, reservation + step)
            base_lvl_qty = spec.lot_size * (1.0 + lvl * 0.48) * qty_scale
            # Deep levels stay cushioned so books never drain to empty during bursts.
            b_mult = 1.0 if lvl >= 4 else bid_inv_mult
            a_mult = 1.0 if lvl >= 4 else ask_inv_mult
            bid_qty = max(1, int(round(base_lvl_qty * b_mult * rng.uniform(0.88, 1.18))))
            ask_qty = max(1, int(round(base_lvl_qty * a_mult * rng.uniform(0.88, 1.18))))
            orders.append(OrderRequest(self.agent_id, self.species, Side.BUY, OrderType.LIMIT, bid_qty, price_ticks=bid_p, ttl_ticks=4, tag=f"MM_L{lvl+1}", symbol=self.symbol))
            orders.append(OrderRequest(self.agent_id, self.species, Side.SELL, OrderType.LIMIT, ask_qty, price_ticks=ask_p, ttl_ticks=4, tag=f"MM_L{lvl+1}", symbol=self.symbol))
        # Wide safety backstop keeps both sides populated even through extreme sweeps.
        bk_off = max(half_ticks * 6, int(round(ref * 0.032)))
        bk_qty = max(1, int(round(spec.lot_size * 2.4)))
        orders.append(OrderRequest(self.agent_id, self.species, Side.BUY, OrderType.LIMIT, bk_qty, price_ticks=max(1, ref - bk_off), ttl_ticks=4, tag="MM_BK", symbol=self.symbol))
        orders.append(OrderRequest(self.agent_id, self.species, Side.SELL, OrderType.LIMIT, bk_qty, price_ticks=ref + bk_off, ttl_ticks=4, tag="MM_BK", symbol=self.symbol))
        return AgentIntent(orders=orders, cancel_all=True)
