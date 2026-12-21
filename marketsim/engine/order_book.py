from __future__ import annotations

from bisect import bisect_left, insort
from collections import deque
from dataclasses import dataclass
from typing import Optional

from .assets import ticks_to_price
from .models import BookLevel, BookSnapshot, Fill, Order, OrderRequest, OrderType, Side


@dataclass
class ConditionalOrder:
    order_id: int
    agent_id: str
    species: str
    side: Side
    order_type: OrderType   # STOP | STOP_LIMIT | TRAILING_STOP
    qty: int
    stop_ticks: int
    limit_ticks: Optional[int]
    trail_ticks: int
    extreme_ticks: int
    tick_created: int
    symbol: str
    tag: str = ""

    def to_open_dict(self, tick_cents: int) -> dict:
        return {
            "order_id": self.order_id,
            "symbol": self.symbol,
            "side": self.side.value,
            "qty": self.qty,
            "orig_qty": self.qty,
            "price": ticks_to_price(self.stop_ticks, tick_cents),
            "tag": f"{self.order_type.value}",
            "tick": self.tick_created,
        }


class LimitOrderBook:
    """Hardened FIFO LOB with LULD collars, TTL, STOP/STOP_LIMIT/TRAILING_STOP, IOC/FOK & Batch Auction."""

    def __init__(self, initial_mid_ticks: int = 10000, symbol: str = "SPY", tick_cents: int = 1, collar_pct: float = 0.11) -> None:
        self.symbol = symbol
        self.tick_cents = tick_cents
        self.collar_pct = collar_pct
        self._bids: dict[int, deque[Order]] = {}
        self._asks: dict[int, deque[Order]] = {}
        self._bid_prices: list[int] = []
        self._ask_prices: list[int] = []
        self._orders_by_id: dict[int, Order] = {}
        self._conditionals: dict[int, ConditionalOrder] = {}
        self._agent_orders: dict[str, set[int]] = {}
        self._next_order_id = 1
        self._next_fill_id = 1
        self.last_trade_ticks: int = initial_mid_ticks
        self.ref_price_ticks: float = float(initial_mid_ticks)
        self.self_trade_prevention: bool = True
        # Rolling VPIN-inspired flow toxicity bucket: list of (buy_vol, sell_vol)
        self._vpin_buckets: deque[tuple[int, int]] = deque(maxlen=16)

    def _book_and_prices(self, side: Side) -> tuple[dict[int, deque[Order]], list[int]]:
        return (self._bids, self._bid_prices) if side == Side.BUY else (self._asks, self._ask_prices)

    def collar_bounds(self) -> tuple[int, int]:
        ref = max(10.0, self.ref_price_ticks)
        lo = max(1, int(round(ref * (1.0 - self.collar_pct))))
        hi = max(lo + 2, int(round(ref * (1.0 + self.collar_pct))))
        return lo, hi

    def update_reference(self, target_ticks: int, weight: float = 0.18) -> None:
        self.ref_price_ticks = (1.0 - weight) * self.ref_price_ticks + weight * max(1, target_ticks)

    def vpin(self) -> float:
        """Rolling toxicity estimate in [0, 1] (high = informed one-sided sweep)."""
        if len(self._vpin_buckets) < 4:
            return 0.18
        total_imb = sum(abs(b - s) for b, s in self._vpin_buckets)
        total_vol = sum(b + s for b, s in self._vpin_buckets)
        return 0.0 if total_vol <= 0 else max(0.0, min(1.0, total_imb / total_vol))

    def _record_vpin(self, fills: list[Fill]) -> None:
        bv = sum(f.qty for f in fills if f.aggressor_side == Side.BUY)
        sv = sum(f.qty for f in fills if f.aggressor_side == Side.SELL)
        if bv + sv > 0:
            self._vpin_buckets.append((bv, sv))

    def _remove_price_if_empty(self, side: Side, price_ticks: int) -> None:
        book, prices = self._book_and_prices(side)
        queue = book.get(price_ticks)
        if queue is not None and not queue:
            del book[price_ticks]
            idx = bisect_left(prices, price_ticks)
            if idx < len(prices) and prices[idx] == price_ticks:
                prices.pop(idx)

    def _add_resting(self, order: Order) -> None:
        assert order.price_ticks is not None
        book, prices = self._book_and_prices(order.side)
        if order.price_ticks not in book:
            book[order.price_ticks] = deque()
            insort(prices, order.price_ticks)
        book[order.price_ticks].append(order)
        self._orders_by_id[order.order_id] = order
        self._agent_orders.setdefault(order.agent_id, set()).add(order.order_id)

    def expire_stale(self, tick: int) -> int:
        expired = [oid for oid, o in self._orders_by_id.items() if o.ttl_ticks > 0 and (tick - o.tick_created) >= o.ttl_ticks]
        for oid in expired:
            self.cancel_order(oid)
        return len(expired)

    def purge_outside_collar(self) -> int:
        lo, hi = self.collar_bounds()
        stale = [oid for oid, o in self._orders_by_id.items() if o.price_ticks is not None and (o.price_ticks < lo or o.price_ticks > hi)]
        for oid in stale:
            self.cancel_order(oid)
        return len(stale)

    def cancel_order(self, order_id: int) -> bool:
        if order_id in self._conditionals:
            c = self._conditionals.pop(order_id)
            self._agent_orders.get(c.agent_id, set()).discard(order_id)
            return True
        order = self._orders_by_id.pop(order_id, None)
        if order is None:
            return False
        order.remaining_qty = 0
        self._agent_orders.get(order.agent_id, set()).discard(order_id)
        if order.price_ticks is not None:
            book, _ = self._book_and_prices(order.side)
            queue = book.get(order.price_ticks)
            if queue is not None:
                try:
                    queue.remove(order)
                except ValueError:
                    pass
                self._remove_price_if_empty(order.side, order.price_ticks)
        return True

    def cancel_all_for_agent(self, agent_id: str) -> int:
        return sum(1 for oid in list(self._agent_orders.get(agent_id, ())) if self.cancel_order(oid))

    def clear_all(self) -> None:
        """Clear all resting and conditional orders (used on bankruptcy / delisting)."""
        self._bids.clear()
        self._asks.clear()
        self._bid_prices.clear()
        self._ask_prices.clear()
        self._orders_by_id.clear()
        self._conditionals.clear()
        self._agent_orders.clear()

    def open_orders_for_agent(self, agent_id: str) -> list[dict]:
        out = []
        for oid in sorted(self._agent_orders.get(agent_id, ())):
            if oid in self._orders_by_id:
                out.append(self._orders_by_id[oid].to_open_dict(self.tick_cents))
            elif oid in self._conditionals:
                out.append(self._conditionals[oid].to_open_dict(self.tick_cents))
        return out

    def best_bid_ticks(self) -> Optional[int]:
        return self._bid_prices[-1] if self._bid_prices else None

    def best_ask_ticks(self) -> Optional[int]:
        return self._ask_prices[0] if self._ask_prices else None

    def mid_ticks(self) -> float:
        bid, ask = self.best_bid_ticks(), self.best_ask_ticks()
        if bid is not None and ask is not None:
            return (bid + ask) / 2.0
        return float(bid if bid is not None else (ask if ask is not None else self.last_trade_ticks))

    def _available_liquidity(self, side: Side, limit_ticks: Optional[int], lo: int, hi: int) -> int:
        opp_side = Side.SELL if side == Side.BUY else Side.BUY
        opp_book, opp_prices = self._book_and_prices(opp_side)
        total = 0
        iterable = opp_prices if side == Side.BUY else reversed(opp_prices)
        for p in iterable:
            if p < lo or p > hi:
                continue
            if limit_ticks is not None:
                if side == Side.BUY and p > limit_ticks:
                    break
                if side == Side.SELL and p < limit_ticks:
                    break
            total += sum(o.remaining_qty for o in opp_book[p])
        return total

    def submit(self, req: OrderRequest, tick: int) -> tuple[Optional[Order], list[Fill]]:
        if req.qty <= 0:
            return None, []

        # Conditional orders park safely until price trigger fires!
        if req.order_type in {OrderType.STOP, OrderType.STOP_LIMIT, OrderType.TRAILING_STOP}:
            oid = self._next_order_id
            self._next_order_id += 1
            cur = self.last_trade_ticks
            trail = max(1, int(req.trail_ticks or 0))
            if req.order_type == OrderType.TRAILING_STOP:
                stop_t = max(1, cur - trail) if req.side == Side.SELL else cur + trail
            else:
                stop_t = max(1, int(req.stop_ticks or req.price_ticks or cur))
            cond = ConditionalOrder(
                order_id=oid, agent_id=req.agent_id, species=req.species, side=req.side,
                order_type=req.order_type, qty=int(req.qty), stop_ticks=stop_t,
                limit_ticks=req.price_ticks if req.order_type == OrderType.STOP_LIMIT else None,
                trail_ticks=trail, extreme_ticks=cur, tick_created=tick, symbol=self.symbol, tag=req.tag,
            )
            self._conditionals[oid] = cond
            self._agent_orders.setdefault(req.agent_id, set()).add(oid)
            return None, []

        lo, hi = self.collar_bounds()
        price_ticks = None
        if req.order_type in {OrderType.LIMIT, OrderType.IOC, OrderType.FOK}:
            if req.price_ticks is None or req.price_ticks < 1:
                if req.order_type == OrderType.LIMIT:
                    return None, []
            else:
                price_ticks = max(lo, min(hi, int(req.price_ticks)))

        if req.order_type == OrderType.FOK:
            if self._available_liquidity(req.side, price_ticks, lo, hi) < req.qty:
                return None, []

        order = Order(
            order_id=self._next_order_id, agent_id=req.agent_id, species=req.species, side=req.side,
            order_type=req.order_type, qty=int(req.qty), remaining_qty=int(req.qty),
            price_ticks=price_ticks, tick_created=tick, ttl_ticks=req.ttl_ticks,
            is_liquidation=req.is_liquidation, tag=req.tag, symbol=self.symbol,
        )
        self._next_order_id += 1
        fills = self._match(order, tick, lo, hi)
        if fills:
            self._record_vpin(fills)
        if req.order_type == OrderType.LIMIT and order.remaining_qty > 0:
            self._add_resting(order)
            return order, fills
        return (None if order.remaining_qty == 0 else order), fills

    def process_conditionals(self, tick: int) -> list[OrderRequest]:
        """Update trailing stops and emit triggered STOP/STOP_LIMIT/TRAILING_STOP orders."""
        triggered: list[OrderRequest] = []
        px = self.last_trade_ticks
        for oid, c in list(self._conditionals.items()):
            if c.order_type == OrderType.TRAILING_STOP:
                if c.side == Side.SELL and px > c.extreme_ticks:
                    c.extreme_ticks = px
                    c.stop_ticks = max(1, px - c.trail_ticks)
                elif c.side == Side.BUY and px < c.extreme_ticks:
                    c.extreme_ticks = px
                    c.stop_ticks = px + c.trail_ticks
            hit = (c.side == Side.SELL and px <= c.stop_ticks) or (c.side == Side.BUY and px >= c.stop_ticks)
            if hit:
                self._conditionals.pop(oid, None)
                self._agent_orders.get(c.agent_id, set()).discard(oid)
                ot = OrderType.LIMIT if (c.order_type == OrderType.STOP_LIMIT and c.limit_ticks) else OrderType.MARKET
                triggered.append(OrderRequest(c.agent_id, c.species, c.side, ot, c.qty, price_ticks=c.limit_ticks, tag=f"TRIG_{c.order_type.value}", symbol=self.symbol))
        return triggered

    def run_closing_auction(self, moc_buy_qty: int = 0, moc_sell_qty: int = 0) -> tuple[int, int]:
        """Compute single volume-maximizing crossing price (simulated 16:00 ET close).

        Supports both resting crossed limit orders and Market-on-Close (MOC) imbalance orders.
        """
        candidates = sorted(set(self._bid_prices[-8:] + self._ask_prices[:8] + [self.last_trade_ticks]))
        if not candidates:
            return self.last_trade_ticks, 0
        best_px, best_vol = self.last_trade_ticks, 0
        for p in candidates:
            buy_vol = moc_buy_qty + sum(sum(o.remaining_qty for o in self._bids[bp]) for bp in self._bid_prices if bp >= p)
            sell_vol = moc_sell_qty + sum(sum(o.remaining_qty for o in self._asks[ap]) for ap in self._ask_prices if ap <= p)
            matched = min(buy_vol, sell_vol)
            if matched > best_vol or (matched == best_vol and abs(p - self.last_trade_ticks) < abs(best_px - self.last_trade_ticks)):
                best_vol = matched
                best_px = p
        if best_vol > 0:
            self.last_trade_ticks = best_px
        return best_px, best_vol

    def execute_closing_auction(self, moc_orders: list[OrderRequest], tick: int) -> tuple[int, list[Fill]]:
        """Execute a real account-level 16:00 ET MOC closing cross with exact fills.

        Matches queued Market-on-Close orders against each other first, then fills any
        residual imbalance against eligible resting limit orders at the single clearing
        price (removing filled resting orders cleanly). Every returned Fill maps two
        real accounts so Ledger cash & share conservation holds exactly.
        """
        moc_buys = [[o, int(o.qty)] for o in moc_orders if o.side == Side.BUY and o.qty > 0]
        moc_sells = [[o, int(o.qty)] for o in moc_orders if o.side == Side.SELL and o.qty > 0]
        mb_qty = sum(q for _, q in moc_buys)
        ms_qty = sum(q for _, q in moc_sells)
        if mb_qty == 0 and ms_qty == 0:
            return self.last_trade_ticks, []

        clear_px, _ = self.run_closing_auction(moc_buy_qty=mb_qty, moc_sell_qty=ms_qty)
        lo, hi = self.collar_bounds()
        clear_px = max(lo, min(hi, int(clear_px)))
        fills: list[Fill] = []

        # 1) Cross MOC buyers vs MOC sellers directly (skip self-trades cleanly).
        for b_entry in moc_buys:
            b_req, _ = b_entry
            for s_entry in moc_sells:
                if b_entry[1] <= 0:
                    break
                s_req, _ = s_entry
                if s_entry[1] <= 0 or b_req.agent_id == s_req.agent_id:
                    continue
                q = min(b_entry[1], s_entry[1])
                b_entry[1] -= q
                s_entry[1] -= q
                fills.append(Fill(
                    fill_id=self._next_fill_id, tick=tick, symbol=self.symbol,
                    maker_id=s_req.agent_id, maker_species=s_req.species,
                    taker_id=b_req.agent_id, taker_species=b_req.species,
                    aggressor_side=Side.BUY, price_ticks=clear_px,
                    tick_cents=self.tick_cents, qty=q, is_liquidation=False,
                ))
                self._next_fill_id += 1

        # 2) Fill residual MOC buys against resting asks <= clear_px.
        for b_req, rem in moc_buys:
            while rem > 0 and self._ask_prices and self._ask_prices[0] <= clear_px:
                ap = self._ask_prices[0]
                queue = self._asks[ap]
                while rem > 0 and queue:
                    resting = queue[0]
                    if self.self_trade_prevention and resting.agent_id == b_req.agent_id:
                        break
                    q = min(rem, resting.remaining_qty)
                    rem -= q
                    resting.remaining_qty -= q
                    fills.append(Fill(
                        fill_id=self._next_fill_id, tick=tick, symbol=self.symbol,
                        maker_id=resting.agent_id, maker_species=resting.species,
                        taker_id=b_req.agent_id, taker_species=b_req.species,
                        aggressor_side=Side.BUY, price_ticks=clear_px,
                        tick_cents=self.tick_cents, qty=q, is_liquidation=False,
                    ))
                    self._next_fill_id += 1
                    if resting.remaining_qty == 0:
                        queue.popleft()
                        self._orders_by_id.pop(resting.order_id, None)
                        self._agent_orders.get(resting.agent_id, set()).discard(resting.order_id)
                self._remove_price_if_empty(Side.SELL, ap)
                if queue and self.self_trade_prevention and queue[0].agent_id == b_req.agent_id:
                    break

        # 3) Fill residual MOC sells against resting bids >= clear_px.
        for s_req, rem in moc_sells:
            while rem > 0 and self._bid_prices and self._bid_prices[-1] >= clear_px:
                bp = self._bid_prices[-1]
                queue = self._bids[bp]
                while rem > 0 and queue:
                    resting = queue[0]
                    if self.self_trade_prevention and resting.agent_id == s_req.agent_id:
                        break
                    q = min(rem, resting.remaining_qty)
                    rem -= q
                    resting.remaining_qty -= q
                    fills.append(Fill(
                        fill_id=self._next_fill_id, tick=tick, symbol=self.symbol,
                        maker_id=resting.agent_id, maker_species=resting.species,
                        taker_id=s_req.agent_id, taker_species=s_req.species,
                        aggressor_side=Side.SELL, price_ticks=clear_px,
                        tick_cents=self.tick_cents, qty=q, is_liquidation=False,
                    ))
                    self._next_fill_id += 1
                    if resting.remaining_qty == 0:
                        queue.popleft()
                        self._orders_by_id.pop(resting.order_id, None)
                        self._agent_orders.get(resting.agent_id, set()).discard(resting.order_id)
                self._remove_price_if_empty(Side.BUY, bp)
                if queue and self.self_trade_prevention and queue[0].agent_id == s_req.agent_id:
                    break

        if fills:
            self.last_trade_ticks = clear_px
            self._record_vpin(fills)
        return clear_px, fills

    def _match(self, incoming: Order, tick: int, lo: int, hi: int) -> list[Fill]:
        fills: list[Fill] = []
        opp_side = Side.SELL if incoming.side == Side.BUY else Side.BUY
        opp_book, opp_prices = self._book_and_prices(opp_side)

        while incoming.remaining_qty > 0 and opp_prices:
            best_opp_price = opp_prices[0] if incoming.side == Side.BUY else opp_prices[-1]
            if best_opp_price < lo or best_opp_price > hi:
                break
            if incoming.price_ticks is not None and incoming.order_type in {OrderType.LIMIT, OrderType.IOC, OrderType.FOK}:
                if incoming.side == Side.BUY and best_opp_price > incoming.price_ticks:
                    break
                if incoming.side == Side.SELL and best_opp_price < incoming.price_ticks:
                    break

            queue = opp_book[best_opp_price]
            while incoming.remaining_qty > 0 and queue:
                resting = queue[0]
                if self.self_trade_prevention and resting.agent_id == incoming.agent_id:
                    queue.popleft()
                    resting.remaining_qty = 0
                    self._orders_by_id.pop(resting.order_id, None)
                    self._agent_orders.get(resting.agent_id, set()).discard(resting.order_id)
                    continue

                trade_qty = min(incoming.remaining_qty, resting.remaining_qty)
                incoming.remaining_qty -= trade_qty
                resting.remaining_qty -= trade_qty
                self.last_trade_ticks = best_opp_price

                fill = Fill(
                    fill_id=self._next_fill_id, tick=tick, symbol=self.symbol,
                    maker_id=resting.agent_id, maker_species=resting.species,
                    taker_id=incoming.agent_id, taker_species=incoming.species,
                    aggressor_side=incoming.side, price_ticks=best_opp_price,
                    tick_cents=self.tick_cents, qty=trade_qty, is_liquidation=incoming.is_liquidation,
                )
                self._next_fill_id += 1
                fills.append(fill)

                if resting.remaining_qty == 0:
                    queue.popleft()
                    self._orders_by_id.pop(resting.order_id, None)
                    self._agent_orders.get(resting.agent_id, set()).discard(resting.order_id)

            self._remove_price_if_empty(opp_side, best_opp_price)

        return fills

    def snapshot(self, depth: int = 12) -> BookSnapshot:
        bids = [BookLevel(p, self.tick_cents, sum(o.remaining_qty for o in self._bids[p]), len(self._bids[p])) for p in reversed(self._bid_prices[-depth:])]
        asks = [BookLevel(p, self.tick_cents, sum(o.remaining_qty for o in self._asks[p]), len(self._asks[p])) for p in self._ask_prices[:depth]]
        best_bid, best_ask, mid = self.best_bid_ticks(), self.best_ask_ticks(), self.mid_ticks()
        if best_bid is not None and best_ask is not None:
            bq, aq = (bids[0].qty if bids else 1), (asks[0].qty if asks else 1)
            micro = ((best_ask * bq) + (best_bid * aq)) / max(1, bq + aq)
            spread_bps = ((best_ask - best_bid) / max(mid, 1.0)) * 10000.0
        else:
            micro, spread_bps = mid, 0.0
        top_b, top_a = sum(l.qty for l in bids[:5]), sum(l.qty for l in asks[:5])
        imb = (top_b - top_a) / max(1, top_b + top_a) if (top_b + top_a) > 0 else 0.0
        return BookSnapshot(self.symbol, self.tick_cents, bids, asks, best_bid, best_ask, mid, micro, spread_bps, imb)
