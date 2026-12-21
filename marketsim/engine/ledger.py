from __future__ import annotations

from dataclasses import dataclass, field

from .assets import ASSET_MAP
from .models import Fill, OrderRequest, OrderType, Side


@dataclass
class OptionPosition:
    contract: str
    symbol: str
    kind: str        # "CALL" | "PUT"
    strike: float
    qty: int         # positive = long contracts (1 contract = 100 shares notional), negative = short
    avg_price: float # dollars per share premium


@dataclass
class Account:
    agent_id: str
    display_name: str
    species: str
    cash_cents: float
    initial_equity_cents: float
    peak_equity_cents: float
    positions: dict[str, int] = field(default_factory=dict)         # symbol -> signed shares
    avg_cost_cents: dict[str, float] = field(default_factory=dict)  # symbol -> avg cents/share
    option_positions: dict[str, OptionPosition] = field(default_factory=dict)
    max_drawdown_pct: float = 0.0
    realized_pnl_cents: float = 0.0
    fills_count: int = 0
    volume_shares: int = 0
    fees_paid_cents: float = 0.0
    liquidations_count: int = 0
    max_leverage: float = 2.5
    maint_margin_ratio: float = 0.25
    can_short: bool = True
    liquidation_cooldown: int = 0

    def shares_of(self, symbol: str) -> int:
        return self.positions.get(symbol, 0)

    def options_value_cents(self, option_marks: dict[str, float]) -> float:
        total = 0.0
        for cid, pos in self.option_positions.items():
            px = option_marks.get(cid, pos.avg_price)
            total += pos.qty * px * 100.0 * 100.0  # 100 multiplier × cents
        return total

    def gross_notional_cents(self, marks_cents: dict[str, float]) -> float:
        return sum(abs(qty) * marks_cents.get(sym, 0.0) for sym, qty in self.positions.items())

    def equity_cents(self, marks_cents: dict[str, float], option_marks: dict[str, float] | None = None) -> float:
        stock_val = sum(qty * marks_cents.get(sym, 0.0) for sym, qty in self.positions.items())
        opt_val = self.options_value_cents(option_marks) if option_marks else 0.0
        return self.cash_cents + stock_val + opt_val

    def update_drawdown(self, marks_cents: dict[str, float], option_marks: dict[str, float] | None = None) -> None:
        eq = self.equity_cents(marks_cents, option_marks)
        if eq > self.peak_equity_cents:
            self.peak_equity_cents = eq
        if self.peak_equity_cents > 0:
            dd = max(0.0, (self.peak_equity_cents - eq) / self.peak_equity_cents * 100.0)
            if dd > self.max_drawdown_pct:
                self.max_drawdown_pct = dd

    def can_submit(
        self,
        symbol: str,
        side: Side,
        qty: int,
        est_price_cents: float,
        marks_cents: dict[str, float],
        extra_leverage: float = 1.0,
    ) -> bool:
        if qty <= 0 or est_price_cents <= 0:
            return False
        cur = self.positions.get(symbol, 0)
        delta = qty if side == Side.BUY else -qty
        new_pos = cur + delta
        if not self.can_short and new_pos < 0:
            return False
        # Always allow risk-reducing orders on this symbol.
        if abs(new_pos) <= abs(cur):
            return True
        eq = self.equity_cents(marks_cents)
        if eq <= 50000:
            return False
        cur_gross = self.gross_notional_cents(marks_cents)
        new_gross = cur_gross + (abs(new_pos) - abs(cur)) * est_price_cents
        return new_gross <= eq * self.max_leverage * extra_leverage

    def apply_trade(self, symbol: str, side: Side, qty: int, price_cents: float, fee_bps: float = 0.4) -> None:
        signed = qty if side == Side.BUY else -qty
        notional_cents = qty * price_cents
        fee = notional_cents * (fee_bps / 10000.0)
        self.cash_cents -= signed * price_cents
        self.cash_cents -= fee
        self.fees_paid_cents += fee
        self.fills_count += 1
        self.volume_shares += qty

        old = self.positions.get(symbol, 0)
        new = old + signed
        avg = self.avg_cost_cents.get(symbol, 0.0)

        if old == 0:
            self.positions[symbol] = new
            self.avg_cost_cents[symbol] = price_cents
        elif (old > 0 and signed > 0) or (old < 0 and signed < 0):
            total_abs = abs(old) + qty
            self.avg_cost_cents[symbol] = ((abs(old) * avg) + (qty * price_cents)) / total_abs
            self.positions[symbol] = new
        else:
            closed = min(abs(old), qty)
            direction = 1 if old > 0 else -1
            self.realized_pnl_cents += closed * (price_cents - avg) * direction
            if new == 0:
                self.positions.pop(symbol, None)
                self.avg_cost_cents.pop(symbol, None)
            elif (new > 0) != (old > 0):
                self.positions[symbol] = new
                self.avg_cost_cents[symbol] = price_cents
            else:
                self.positions[symbol] = new

    def to_summary(self, marks_cents: dict[str, float], option_marks: dict[str, float] | None = None) -> dict:
        eq = self.equity_cents(marks_cents, option_marks)
        pnl = eq - self.initial_equity_cents
        return {
            "agent_id": self.agent_id,
            "name": self.display_name,
            "species": self.species,
            "cash": round(self.cash_cents / 100.0, 2),
            "equity": round(eq / 100.0, 2),
            "pnl": round(pnl / 100.0, 2),
            "pnl_pct": round((pnl / max(self.initial_equity_cents, 1.0)) * 100.0, 2),
            "realized_pnl": round(self.realized_pnl_cents / 100.0, 2),
            "positions": {k: v for k, v in self.positions.items() if v != 0},
            "options": [
                {"contract": p.contract, "symbol": p.symbol, "kind": p.kind, "strike": p.strike, "qty": p.qty, "avg": round(p.avg_price, 2), "mark": round((option_marks or {}).get(p.contract, p.avg_price), 2)}
                for p in self.option_positions.values()
                if p.qty != 0
            ],
            "max_dd_pct": round(self.max_drawdown_pct, 2),
            "fills": self.fills_count,
            "volume": self.volume_shares,
            "liquidations": self.liquidations_count,
        }


class Ledger:
    """Multi-asset portfolio, margin, short-borrow, option & forced-liquidation ledger."""

    def __init__(self, short_borrow_bps_per_tick: float = 0.012, fee_bps: float = 0.4) -> None:
        self.accounts: dict[str, Account] = {}
        self.short_borrow_bps_per_tick = short_borrow_bps_per_tick
        self.fee_bps = fee_bps
        self.exchange_fees_cents: float = 0.0

    def register(
        self,
        agent_id: str,
        display_name: str,
        species: str,
        initial_cash_dollars: float,
        initial_positions: dict[str, int] | None,
        marks_cents: dict[str, float],
        max_leverage: float = 2.5,
        maint_margin_ratio: float = 0.25,
        can_short: bool = True,
    ) -> Account:
        pos = {k: int(v) for k, v in (initial_positions or {}).items() if v != 0}
        avg = {k: marks_cents.get(k, 10000.0) for k in pos}
        cash_cents = initial_cash_dollars * 100.0
        init_eq = cash_cents + sum(q * marks_cents.get(k, 0.0) for k, q in pos.items())
        acc = Account(
            agent_id=agent_id,
            display_name=display_name,
            species=species,
            cash_cents=cash_cents,
            initial_equity_cents=max(1000.0, init_eq),
            peak_equity_cents=max(1000.0, init_eq),
            positions=pos,
            avg_cost_cents=avg,
            max_leverage=max_leverage,
            maint_margin_ratio=maint_margin_ratio,
            can_short=can_short,
        )
        self.accounts[agent_id] = acc
        return acc

    def apply_fill(self, fill: Fill) -> None:
        px_cents = float(fill.price_ticks * fill.tick_cents)
        taker = self.accounts.get(fill.taker_id)
        maker = self.accounts.get(fill.maker_id)
        taker_side = fill.aggressor_side
        maker_side = Side.SELL if taker_side == Side.BUY else Side.BUY
        # Maker gets 0 bps fee (rebate-neutral), taker pays fee.
        if taker:
            taker.apply_trade(fill.symbol, taker_side, fill.qty, px_cents, fee_bps=self.fee_bps)
            self.exchange_fees_cents += fill.qty * px_cents * (self.fee_bps / 10000.0)
        if maker:
            # Realistic maker rebate (-0.15 bps) helps MMs offset adverse selection!
            maker.apply_trade(fill.symbol, maker_side, fill.qty, px_cents, fee_bps=-0.15)
            self.exchange_fees_cents -= fill.qty * px_cents * (0.15 / 10000.0)

    def trade_option(self, agent_id: str, contract: str, symbol: str, kind: str, strike: float, side: str, qty: int, price: float) -> tuple[bool, str]:
        acc = self.accounts.get(agent_id)
        if acc is None or qty <= 0 or price <= 0:
            return False, "Invalid order"
        cost_cents = qty * price * 100.0 * 100.0
        s_up = side.upper()
        if s_up not in {"BUY", "SELL"}:
            return False, f"Invalid option side '{side}' (expected BUY or SELL)"
        if s_up == "BUY":
            if acc.cash_cents < cost_cents:
                return False, "Insufficient cash for option premium"
            acc.cash_cents -= cost_cents
            cur = acc.option_positions.get(contract)
            if cur:
                total_q = cur.qty + qty
                if total_q == 0:
                    acc.option_positions.pop(contract, None)
                else:
                    cur.avg_price = (abs(cur.qty) * cur.avg_price + qty * price) / abs(total_q) if cur.qty > 0 else price
                    cur.qty = total_q
            else:
                acc.option_positions[contract] = OptionPosition(contract, symbol, kind, strike, qty, price)
            acc.fills_count += 1
            return True, f"Bought {qty}x {contract} @ ${price:.2f}"
        else:
            cur = acc.option_positions.get(contract)
            if not cur or cur.qty < qty:
                return False, "No long contracts to sell (closing only for operator)"
            acc.cash_cents += cost_cents
            acc.realized_pnl_cents += (price - cur.avg_price) * qty * 100.0 * 100.0
            cur.qty -= qty
            if cur.qty <= 0:
                acc.option_positions.pop(contract, None)
            acc.fills_count += 1
            return True, f"Sold {qty}x {contract} @ ${price:.2f}"

    def charge_carry_and_update(self, marks_cents: dict[str, float], option_marks: dict[str, float], borrow_rates_by_sym: dict[str, float] | None = None) -> None:
        for acc in self.accounts.values():
            if acc.liquidation_cooldown > 0:
                acc.liquidation_cooldown -= 1
            for sym, qty in acc.positions.items():
                if qty < 0 and self.short_borrow_bps_per_tick > 0:
                    rate_bps = (borrow_rates_by_sym or {}).get(sym, self.short_borrow_bps_per_tick)
                    acc.cash_cents -= abs(qty) * marks_cents.get(sym, 0.0) * (rate_bps / 10000.0)
            acc.update_drawdown(marks_cents, option_marks)

    def check_liquidations(
        self, marks_cents: dict[str, float], short_leverage_mult: float = 1.0
    ) -> list[tuple[Account, OrderRequest]]:
        actions: list[tuple[Account, OrderRequest]] = []
        for acc in self.accounts.values():
            if not acc.positions or acc.liquidation_cooldown > 0 or acc.agent_id == "operator":
                continue
            eq = acc.equity_cents(marks_cents)
            gross = acc.gross_notional_cents(marks_cents)
            if gross <= 0:
                continue
            req_ratio = acc.maint_margin_ratio / max(0.75, min(1.9, short_leverage_mult * 0.8 + 0.2))
            if eq < gross * req_ratio:
                # Liquidate largest losing/gross position first.
                sym, qty = max(acc.positions.items(), key=lambda kv: abs(kv[1]) * marks_cents.get(kv[0], 0.0))
                spec = ASSET_MAP[sym]
                close_side = Side.BUY if qty < 0 else Side.SELL
                close_qty = max(1, int(abs(qty) * 0.5))
                if close_qty <= 0:
                    continue
                acc.liquidations_count += 1
                acc.liquidation_cooldown = 14
                actions.append(
                    (
                        acc,
                        OrderRequest(
                            agent_id=acc.agent_id,
                            species=acc.species,
                            side=close_side,
                            order_type=OrderType.MARKET,
                            qty=close_qty,
                            is_liquidation=True,
                            tag="MARGIN_CALL",
                            symbol=sym,
                        ),
                    )
                )
        return actions

    def species_leaderboard(self, marks_cents: dict[str, float], option_marks: dict[str, float]) -> list[dict]:
        grouped: dict[str, dict] = {}
        for acc in self.accounts.values():
            if acc.species == "Operator":
                continue
            g = grouped.setdefault(
                acc.species,
                {"species": acc.species, "count": 0, "equity": 0.0, "initial": 0.0, "pnl": 0.0, "volume": 0, "liquidations": 0},
            )
            eq = acc.equity_cents(marks_cents, option_marks) / 100.0
            init = acc.initial_equity_cents / 100.0
            g["count"] += 1
            g["equity"] += eq
            g["initial"] += init
            g["pnl"] += eq - init
            g["volume"] += acc.volume_shares
            g["liquidations"] += acc.liquidations_count
        rows = [
            {
                "species": g["species"],
                "count": g["count"],
                "equity": round(g["equity"], 2),
                "pnl": round(g["pnl"], 2),
                "pnl_pct": round((g["pnl"] / max(g["initial"], 1.0)) * 100.0, 2),
                "volume": g["volume"],
                "liquidations": g["liquidations"],
            }
            for g in grouped.values()
        ]
        rows.sort(key=lambda r: r["pnl"], reverse=True)
        return rows
