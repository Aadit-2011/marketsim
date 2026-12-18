from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Literal, Optional

from .assets import ticks_to_price


class Side(str, Enum):
    BUY = "BUY"
    SELL = "SELL"


class OrderType(str, Enum):
    LIMIT = "LIMIT"
    MARKET = "MARKET"
    IOC = "IOC"
    FOK = "FOK"
    STOP = "STOP"
    STOP_LIMIT = "STOP_LIMIT"
    TRAILING_STOP = "TRAILING_STOP"


@dataclass
class Order:
    order_id: int
    agent_id: str
    species: str
    side: Side
    order_type: OrderType
    qty: int
    remaining_qty: int
    price_ticks: Optional[int]
    tick_created: int
    ttl_ticks: int = 35
    is_liquidation: bool = False
    tag: str = ""
    symbol: str = "SPY"

    def to_open_dict(self, tick_cents: int) -> dict:
        return {
            "order_id": self.order_id,
            "symbol": self.symbol,
            "side": self.side.value,
            "qty": self.remaining_qty,
            "orig_qty": self.qty,
            "price": ticks_to_price(self.price_ticks, tick_cents) if self.price_ticks else 0.0,
            "tag": self.tag,
            "tick": self.tick_created,
        }


@dataclass
class OrderRequest:
    agent_id: str
    species: str
    side: Side
    order_type: OrderType
    qty: int
    price_ticks: Optional[int] = None
    stop_ticks: Optional[int] = None
    trail_ticks: Optional[int] = None
    ttl_ticks: int = 35
    is_liquidation: bool = False
    tag: str = ""
    symbol: str = "SPY"


@dataclass
class AgentIntent:
    orders: list[OrderRequest] = field(default_factory=list)
    cancel_all: bool = False
    forum_post: Optional[str] = None
    thought: Optional[str] = None
    stance: Literal["BULL", "BEAR", "NEUTRAL"] = "NEUTRAL"
    confidence: int = 50
    source: Literal["rule", "llm", "system"] = "rule"


@dataclass
class Fill:
    fill_id: int
    tick: int
    symbol: str
    maker_id: str
    maker_species: str
    taker_id: str
    taker_species: str
    aggressor_side: Side
    price_ticks: int
    tick_cents: int
    qty: int
    is_liquidation: bool = False

    def to_dict(self) -> dict:
        return {
            "fill_id": self.fill_id,
            "tick": self.tick,
            "symbol": self.symbol,
            "maker_id": self.maker_id,
            "maker_species": self.maker_species,
            "taker_id": self.taker_id,
            "taker_species": self.taker_species,
            "side": self.aggressor_side.value,
            "price": ticks_to_price(self.price_ticks, self.tick_cents),
            "price_ticks": self.price_ticks,
            "qty": self.qty,
            "is_liquidation": self.is_liquidation,
        }


@dataclass
class BookLevel:
    price_ticks: int
    tick_cents: int
    qty: int
    order_count: int

    def to_dict(self) -> dict:
        return {
            "price": ticks_to_price(self.price_ticks, self.tick_cents),
            "price_ticks": self.price_ticks,
            "qty": self.qty,
            "orders": self.order_count,
        }


@dataclass
class BookSnapshot:
    symbol: str
    tick_cents: int
    bids: list[BookLevel]
    asks: list[BookLevel]
    best_bid_ticks: Optional[int]
    best_ask_ticks: Optional[int]
    mid_ticks: float
    microprice_ticks: float
    spread_bps: float
    imbalance: float

    def to_dict(self) -> dict:
        # Cumulative depth curves for the mountain chart.
        cum_b = 0
        bid_curve = []
        for lvl in self.bids:
            cum_b += lvl.qty
            bid_curve.append({"p": ticks_to_price(lvl.price_ticks, self.tick_cents), "cum": cum_b})
        cum_a = 0
        ask_curve = []
        for lvl in self.asks:
            cum_a += lvl.qty
            ask_curve.append({"p": ticks_to_price(lvl.price_ticks, self.tick_cents), "cum": cum_a})
        return {
            "symbol": self.symbol,
            "bids": [lvl.to_dict() for lvl in self.bids],
            "asks": [lvl.to_dict() for lvl in self.asks],
            "depth_bids": list(reversed(bid_curve)),
            "depth_asks": ask_curve,
            "best_bid": ticks_to_price(self.best_bid_ticks, self.tick_cents) if self.best_bid_ticks else None,
            "best_ask": ticks_to_price(self.best_ask_ticks, self.tick_cents) if self.best_ask_ticks else None,
            "mid": round((self.mid_ticks * self.tick_cents) / 100.0, 2),
            "microprice": round((self.microprice_ticks * self.tick_cents) / 100.0, 2),
            "spread_bps": round(self.spread_bps, 1),
            "imbalance": round(self.imbalance, 3),
        }


@dataclass
class ChartMarker:
    tick: int
    symbol: str
    kind: str    # "SHOCK" | "HALT" | "LIQ" | "OP" | "RUMOR"
    label: str
    color: str

    def to_dict(self) -> dict:
        return {"tick": self.tick, "symbol": self.symbol, "kind": self.kind, "label": self.label, "color": self.color}


@dataclass
class DisruptionEvent:
    event_id: int
    tick: int
    code: str
    title: str
    headline: str
    category: str
    primary_symbol: str
    impacts: dict[str, float]
    sentiment_impacts: dict[str, float]
    vol_fear_delta: float
    mm_pull_ticks: int = 0
    esg_divest_symbol: Optional[str] = None
    delayed_impacts: dict[str, float] = field(default_factory=dict)
    delayed_after_ticks: int = 0
    delayed_headline: str = ""
    whale_symbol: Optional[str] = None
    whale_side: Optional[Side] = None
    whale_qty: int = 0
    source: str = "preset"       # "preset" | "user" | "llm_wire" | "rumor" | "calendar" | "scenario"
    credibility: float = 1.0     # 1.0 = verified official news; 0.35 = unverified rumor!

    def to_dict(self) -> dict:
        return {
            "event_id": self.event_id,
            "tick": self.tick,
            "code": self.code,
            "title": self.title,
            "headline": self.headline,
            "category": self.category,
            "primary_symbol": self.primary_symbol,
            "impacts": {k: round(v * 100, 2) for k, v in self.impacts.items() if abs(v) >= 0.002},
            "source": self.source,
            "credibility": round(self.credibility, 2),
        }


@dataclass
class ForumPost:
    post_id: int
    tick: int
    author_id: str
    author_name: str
    role: str
    handle: str
    text: str
    stance: Literal["BULL", "BEAR", "NEUTRAL", "NEWS"]
    source: Literal["llm", "rule", "user", "wire", "rumor"]
    symbol: str = "SPY"
    model_used: str = ""
    action_summary: str = ""
    confidence: int = 50
    price: float = 0.0
    reply_to_handle: str = ""
    reply_to_id: Optional[int] = None
    likes: int = 0

    def to_dict(self) -> dict:
        return {
            "post_id": self.post_id,
            "tick": self.tick,
            "author_id": self.author_id,
            "author_name": self.author_name,
            "role": self.role,
            "handle": self.handle,
            "text": self.text,
            "stance": self.stance,
            "source": self.source,
            "symbol": self.symbol,
            "model_used": self.model_used,
            "action_summary": self.action_summary,
            "confidence": self.confidence,
            "price": round(self.price, 2),
            "reply_to_handle": self.reply_to_handle,
            "reply_to_id": self.reply_to_id,
            "likes": self.likes,
        }


@dataclass
class Candle:
    index: int
    start_tick: int
    end_tick: int
    open_ticks: int
    high_ticks: int
    low_ticks: int
    close_ticks: int
    volume: int
    fair_value_ticks: int
    vwap_ticks: float
    ema9_ticks: float
    ema21_ticks: float
    tick_cents: int = 1

    def to_dict(self) -> dict:
        tc = self.tick_cents
        return {
            "i": self.index,
            "t0": self.start_tick,
            "t1": self.end_tick,
            "o": ticks_to_price(self.open_ticks, tc),
            "h": ticks_to_price(self.high_ticks, tc),
            "l": ticks_to_price(self.low_ticks, tc),
            "c": ticks_to_price(self.close_ticks, tc),
            "v": self.volume,
            "fv": ticks_to_price(self.fair_value_ticks, tc),
            "vwap": round((self.vwap_ticks * tc) / 100.0, 2),
            "ema9": round((self.ema9_ticks * tc) / 100.0, 2),
            "ema21": round((self.ema21_ticks * tc) / 100.0, 2),
        }


@dataclass
class SimEvent:
    event_id: int
    tick: int
    kind: str
    symbol: str
    message: str
    severity: Literal["info", "warn", "danger", "bull"] = "info"

    def to_dict(self) -> dict:
        return {
            "event_id": self.event_id,
            "tick": self.tick,
            "kind": self.kind,
            "symbol": self.symbol,
            "message": self.message,
            "severity": self.severity,
        }


@dataclass
class MarketView:
    tick: int
    symbol: str
    tick_cents: int
    last_price_ticks: int
    open_price_ticks: int
    fair_value_ticks: int
    ref_price_ticks: int
    spy_basket_fv_ticks: float
    book: BookSnapshot
    sentiment: float
    vol_fear: float
    realized_vol_bps: float
    ofi: float
    ret_5_bps: float
    ret_20_bps: float
    ema_fast_ticks: float
    ema_slow_ticks: float
    rsi_14: float
    zscore_20: float
    regime: str
    session_phase: str
    halted: bool
    mm_pull_active: bool
    vix: float
    recent_headlines: list[str]
    recent_posts: list[ForumPost]
    params: dict
