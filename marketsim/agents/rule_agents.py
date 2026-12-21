from __future__ import annotations

import random

from ..engine.assets import ASSET_MAP
from ..engine.ledger import Account
from ..engine.models import AgentIntent, MarketView, OrderRequest, OrderType, Side
from .base import Agent


class FundamentalValueAgent(Agent):
    def __init__(self, agent_id: str, display_name: str, symbol: str, noise_pct: float = 0.015) -> None:
        super().__init__(agent_id, display_name, species="Hedge / Value")
        self.symbol = symbol
        self.noise_pct = noise_pct
        self._belief_offset = 0.0

    def on_step(self, view: MarketView, account: Account, rng: random.Random) -> AgentIntent:
        if rng.random() < 0.20:
            self._belief_offset = rng.gauss(0.0, self.noise_pct)
        if rng.random() > 0.36:
            return AgentIntent()
        spec = ASSET_MAP[self.symbol]
        # Public DCF valuation (zero intra-quarter look-ahead) or trailing EMA in PureAI mode.
        pure_ai = bool(view.params.get("llm_only_discovery"))
        pub_dcf = view.params.get(f"_public_dcf_ticks_{self.symbol}")
        if pure_ai:
            base_anchor = float(view.ema_slow_ticks)
        elif pub_dcf is not None and pub_dcf > 0:
            base_anchor = float(pub_dcf)
        else:
            base_anchor = float(view.fair_value_ticks)
        est_fv = base_anchor * (1.0 + self._belief_offset)
        ref = view.book.mid_ticks
        if ref <= 0:
            return AgentIntent()
        gap = (est_fv - ref) / ref
        if abs(gap) < 0.006:
            return AgentIntent()
        side = Side.BUY if gap > 0 else Side.SELL
        strat_w = float(view.params.get(f"_strat_w_{self.species}", 1.0))
        scale = min(2.4, abs(gap) / 0.016) * max(0.5, min(1.6, strat_w))
        qty = max(1, int(round(spec.lot_size * rng.uniform(0.35, 0.85) * scale)))
        if abs(gap) > 0.022:
            return AgentIntent(orders=[OrderRequest(self.agent_id, self.species, side, OrderType.MARKET, qty, tag="VAL_MKT", symbol=self.symbol)])
        off = max(1, int(round(ref * 0.0012)))
        px = int(round(ref - off if side == Side.BUY else ref + off))
        return AgentIntent(orders=[OrderRequest(self.agent_id, self.species, side, OrderType.LIMIT, qty, price_ticks=max(1, px), ttl_ticks=18, tag="VAL_LMT", symbol=self.symbol)])


def _pareto_mult(rng: random.Random, alpha: float = 2.6, cap: float = 4.5) -> float:
    """Bounded power-law size multiplier (Gabaix et al. heavy-tailed order flow)."""
    return min(cap, max(0.4, rng.paretovariate(alpha)))


class MomentumAgent(Agent):
    def __init__(self, agent_id: str, display_name: str, symbol: str) -> None:
        super().__init__(agent_id, display_name, species="Quant Mom")
        self.symbol = symbol
        self._burst = 0.0  # Hawkes-like self-exciting activity intensity

    def on_step(self, view: MarketView, account: Account, rng: random.Random) -> AgentIntent:
        # Volatility feedback: recent moves & OFI excite clustered momentum activity
        # across ALL agents on this symbol simultaneously (zero oracle).
        vol_ratio = view.realized_vol_bps / 32.0
        move_excite = min(1.5, abs(view.ret_5_bps) / 62.0)
        ofi_excite = min(0.55, abs(view.ofi) * 0.60)
        self._burst = min(2.2, self._burst * 0.78 + 0.14 * max(0.0, vol_ratio - 0.60) + 0.22 * move_excite + 0.08 * ofi_excite)

        act_prob = min(0.54, 0.18 + 0.16 * self._burst)
        if rng.random() > act_prob:
            return AgentIntent()
        spec = ASSET_MAP[self.symbol]
        trend_bps = ((view.ema_fast_ticks - view.ema_slow_ticks) / max(view.ema_slow_ticks, 1.0)) * 10000.0
        # Balanced signal keeps lag-1 mid ACF near zero while producing clustered bursts.
        noise_std = 24.0 * (1.0 + 0.35 * self._burst)
        signal = trend_bps * 0.42 + (view.ofi * 9.0) + (view.ret_5_bps * 0.03) + rng.gauss(0.0, noise_std)
        pos = account.shares_of(self.symbol)
        if abs(signal) < 30:
            if abs(pos) >= spec.lot_size and rng.random() < 0.28:
                side = Side.SELL if pos > 0 else Side.BUY
                return AgentIntent(orders=[OrderRequest(self.agent_id, self.species, side, OrderType.MARKET, max(1, min(abs(pos), spec.lot_size // 2)), tag="MOM_FLAT", symbol=self.symbol)])
            return AgentIntent()
        side = Side.BUY if signal > 0 else Side.SELL
        strat_w = float(view.params.get(f"_strat_w_{self.species}", 1.0))
        strength = min(1.9, abs(signal) / 72.0) * max(0.5, min(1.6, strat_w))
        # Quiet baseline sizing keeps calm VIX low (~16-20) and sharpens burst kurtosis.
        base_q = spec.lot_size * rng.uniform(0.11, 0.22) * strength
        # Rare heavy-tailed institutional block sweep initiates endogenous vol clusters.
        block_prob = 0.030 + 0.025 * min(1.4, self._burst)
        if rng.random() < block_prob:
            self._burst = min(2.2, self._burst + 1.1)
            base_q = spec.lot_size * rng.uniform(2.8, 4.5)
        elif self._burst >= 0.70:
            base_q *= min(2.6, 0.85 + 0.38 * _pareto_mult(rng, alpha=2.5, cap=3.8))
        qty = max(1, int(round(base_q)))
        return AgentIntent(orders=[OrderRequest(self.agent_id, self.species, side, OrderType.MARKET, qty, tag="MOM_BRK", symbol=self.symbol)])


class ShortSellerAgent(Agent):
    def __init__(self, agent_id: str, display_name: str, symbol: str) -> None:
        super().__init__(agent_id, display_name, species="Short Fund")
        self.symbol = symbol

    def on_step(self, view: MarketView, account: Account, rng: random.Random) -> AgentIntent:
        if rng.random() > 0.32:
            return AgentIntent()
        spec = ASSET_MAP[self.symbol]
        short_mult = float(view.params.get("short_leverage", 1.0))
        pos = account.shares_of(self.symbol)
        if pos < -spec.lot_size and view.ret_5_bps > 140 and rng.random() < 0.55:
            cover = max(1, int(abs(pos) * rng.uniform(0.25, 0.5)))
            return AgentIntent(orders=[OrderRequest(self.agent_id, self.species, Side.BUY, OrderType.MARKET, cover, tag="SHORT_STOP", symbol=self.symbol)])
        pure_ai = bool(view.params.get("llm_only_discovery"))
        pub_dcf = view.params.get(f"_public_dcf_ticks_{self.symbol}")
        anchor = float(pub_dcf) if (pub_dcf is not None and pub_dcf > 0) else float(view.fair_value_ticks)
        fv_rich = 0.0 if pure_ai else (view.last_price_ticks - anchor) / max(anchor, 1.0)
        strat_w = float(view.params.get(f"_strat_w_{self.species}", 1.0))
        if view.zscore_20 > 1.15 or view.rsi_14 > 66 or fv_rich > 0.022:
            qty = max(1, int(round(spec.lot_size * rng.uniform(0.5, 1.0) * short_mult * max(0.5, min(1.6, strat_w)))))
            return AgentIntent(orders=[OrderRequest(self.agent_id, self.species, Side.SELL, OrderType.MARKET, qty, tag="SHORT_PRESS", symbol=self.symbol)])
        if pos < 0 and (view.zscore_20 < -1.0 or view.rsi_14 < 36):
            qty = max(1, min(abs(pos), int(spec.lot_size * rng.uniform(0.4, 0.9))))
            return AgentIntent(orders=[OrderRequest(self.agent_id, self.species, Side.BUY, OrderType.MARKET, qty, tag="SHORT_TP", symbol=self.symbol)])
        return AgentIntent()


class RetailNoiseAgent(Agent):
    """Herding retail crowd with Hawkes-clustered bursts & heavy-tailed sizing."""

    def __init__(self, agent_id: str, display_name: str, symbol: str) -> None:
        super().__init__(agent_id, display_name, species="Retail Crowd")
        self.symbol = symbol
        self._burst = 0.0  # Self-exciting Hawkes-like retail attention intensity

    def on_step(self, view: MarketView, account: Account, rng: random.Random) -> AgentIntent:
        spec = ASSET_MAP[self.symbol]
        panic_mult = float(view.params.get("retail_panic", 1.0))
        trust_mult = max(0.35, min(1.35, float(view.params.get("_news_trust_mult", 1.0))))
        strat_w = float(view.params.get(f"_strat_w_{self.species}", 1.0))
        vol_excite = min(1.0, max(0.0, (view.realized_vol_bps / 40.0) - 0.60))
        move_excite = min(1.0, abs(view.ret_5_bps) / 105.0)
        self._burst = min(1.9, self._burst * 0.74 + 0.10 * vol_excite + 0.14 * move_excite)
        if rng.random() < 0.028:
            self._burst = min(1.9, self._burst + rng.uniform(0.75, 1.50))

        act_prob = min(0.50, 0.16 + abs(view.sentiment) * 0.14 * panic_mult * trust_mult + 0.14 * self._burst)
        if rng.random() > act_prob:
            return AgentIntent()
        herd = (view.sentiment * 0.38 * trust_mult + (view.ret_5_bps / 340.0) * 0.12 + view.ofi * 0.08) * panic_mult
        score = herd + rng.gauss(0.0, 0.78 * (1.0 + 0.25 * self._burst))
        if abs(score) < 0.18:
            return AgentIntent()
        pos = account.shares_of(self.symbol)
        side = Side.BUY if score > 0 else Side.SELL
        # Avoid silent empty retail — if flat, allow modest dip-buy interest.
        if side == Side.SELL and pos <= 0:
            if rng.random() < 0.45:
                side = Side.BUY
            else:
                return AgentIntent()
        base_q = spec.lot_size * rng.uniform(0.09, 0.24) * (1.25 if abs(score) > 0.75 else 1.0) * max(0.5, min(1.6, strat_w))
        if self._burst >= 0.50:
            # Heavy-tailed burst sweep size (power-law Pareto/Lomax tail).
            base_q *= min(3.0, 0.80 + 0.42 * _pareto_mult(rng, alpha=2.5, cap=4.2))
        qty = max(1, int(round(base_q)))
        if side == Side.SELL:
            qty = min(qty, pos)
        mkt_prob = min(0.74, 0.55 + 0.10 * self._burst)
        if rng.random() < mkt_prob:
            return AgentIntent(orders=[OrderRequest(self.agent_id, self.species, side, OrderType.MARKET, qty, tag="RTL_MKT", symbol=self.symbol)])
        off = max(1, int(round(view.last_price_ticks * rng.uniform(-0.004, 0.002))))
        px = view.last_price_ticks + (off if side == Side.BUY else -off)
        return AgentIntent(orders=[OrderRequest(self.agent_id, self.species, side, OrderType.LIMIT, qty, price_ticks=max(1, px), ttl_ticks=14, tag="RTL_LMT", symbol=self.symbol)])


class OptionsDealerHedgeAgent(Agent):
    """Delta-hedges options dealer short-gamma flow straight into the underlying book."""

    def __init__(self, agent_id: str, display_name: str, symbol: str) -> None:
        super().__init__(agent_id, display_name, species="Options Dealer")
        self.symbol = symbol

    def on_step(self, view: MarketView, account: Account, rng: random.Random) -> AgentIntent:
        if rng.random() > 0.46 or abs(view.ret_5_bps) < 42:
            return AgentIntent()
        spec = ASSET_MAP[self.symbol]
        side = Side.BUY if view.ret_5_bps > 0 else Side.SELL
        mag = min(2.2, abs(view.ret_5_bps) / 130.0)
        qty = max(1, int(round(spec.lot_size * 0.42 * mag)))
        return AgentIntent(orders=[OrderRequest(self.agent_id, self.species, side, OrderType.MARKET, qty, tag="GAMMA_HDG", symbol=self.symbol)])


class IndexArbAgent(Agent):
    """Emergent SPY vs underlying equity-basket statistical arbitrageur.

    When NVDA/AAPL/TSLA/JPM/LMT move sharply, IndexArb buys/sells SPY
    to collapse basis divergence — creating authentic index contagion!
    """

    def __init__(self, agent_id: str, display_name: str) -> None:
        super().__init__(agent_id, display_name, species="Index Arb")

    def on_step(self, view: MarketView, account: Account, rng: random.Random) -> AgentIntent:
        if view.symbol != "SPY" or view.spy_basket_fv_ticks <= 0:
            return AgentIntent()
        basis = (view.spy_basket_fv_ticks - view.book.mid_ticks) / max(view.book.mid_ticks, 1.0)
        if abs(basis) < 0.0028:
            return AgentIntent()
        side = Side.BUY if basis > 0 else Side.SELL
        mag = min(3.0, abs(basis) / 0.008)
        qty = max(2, int(round(ASSET_MAP["SPY"].lot_size * 0.85 * mag)))
        return AgentIntent(orders=[OrderRequest(self.agent_id, self.species, side, OrderType.MARKET, qty, tag="IDX_ARB", symbol="SPY")])


class WhaleAgent(Agent):
    def __init__(self, agent_id: str, display_name: str) -> None:
        super().__init__(agent_id, display_name, species="Whale / SWF")
        self._queues: list[tuple[str, Side, int, int]] = []  # (symbol, side, remaining, slice)

    def queue_sweep(self, symbol: str, side: Side, total_qty: int, slice_size: int = 0) -> None:
        if total_qty <= 0:
            return
        sl = slice_size if slice_size > 0 else max(1, total_qty // 4)
        self._queues.append((symbol, side, int(total_qty), sl))

    def has_pending(self) -> bool:
        return bool(self._queues)

    def clear(self) -> None:
        self._queues.clear()

    def pop_orders(self, rng: random.Random) -> list[OrderRequest]:
        out: list[OrderRequest] = []
        nxt: list[tuple[str, Side, int, int]] = []
        for sym, side, rem, sl in self._queues:
            q = max(1, min(rem, int(round(sl * rng.uniform(0.8, 1.25)))))
            out.append(OrderRequest(self.agent_id, self.species, side, OrderType.MARKET, q, tag="WHALE_SWEEP", symbol=sym))
            if rem - q > 0:
                nxt.append((sym, side, rem - q, sl))
        self._queues = nxt
        return out

    def on_step(self, view: MarketView, account: Account, rng: random.Random) -> AgentIntent:
        return AgentIntent()
