from __future__ import annotations

import csv
import io
import math
from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class HistoricalBar:
    index: int
    label: str
    open: float
    high: float
    low: float
    close: float
    volume: float


def _pick_col(headers: dict[str, str], candidates: tuple[str, ...]) -> Optional[str]:
    for cand in candidates:
        if cand in headers:
            return headers[cand]
    return None


def _to_float(val: Optional[str]) -> Optional[float]:
    if val is None:
        return None
    s = val.strip().replace(",", "").replace("$", "")
    if not s or s.lower() in {"null", "nan", "n/a", "-"}:
        return None
    try:
        out = float(s)
        return out if math.isfinite(out) else None
    except ValueError:
        return None


def parse_ohlcv_csv(text: str, max_bars: int = 400) -> list[HistoricalBar]:
    """Parse real OHLCV CSV (Yahoo Finance, Alpaca, TradingView, or MarketSim export).

    Accepts flexible column names (`Date`/`Timestamp`/`t0`, `Open`/`o`, `High`/`h`,
    `Low`/`l`, `Close`/`Adj Close`/`c`, `Volume`/`v`). Returns chronological bars.
    """
    cleaned = (text or "").lstrip("\ufeff").strip()
    if not cleaned:
        raise ValueError("CSV content is empty")
    reader = csv.DictReader(io.StringIO(cleaned))
    if not reader.fieldnames:
        raise ValueError("CSV header row missing")

    norm_map = {h.strip().lower(): h for h in reader.fieldnames if h}
    c_date = _pick_col(norm_map, ("date", "datetime", "timestamp", "time", "t0", "i"))
    c_open = _pick_col(norm_map, ("open", "o"))
    c_high = _pick_col(norm_map, ("high", "h"))
    c_low = _pick_col(norm_map, ("low", "l"))
    c_close = _pick_col(norm_map, ("close", "adj close", "adj_close", "c", "price"))
    c_vol = _pick_col(norm_map, ("volume", "vol", "v"))

    if not c_close:
        raise ValueError("CSV must contain a Close (or c / price) column")

    raw_rows: list[tuple[str, float, float, float, float, float]] = []
    for i, row in enumerate(reader):
        cl = _to_float(row.get(c_close))
        if cl is None or cl <= 0:
            continue
        op = _to_float(row.get(c_open)) if c_open else cl
        hi = _to_float(row.get(c_high)) if c_high else max(op or cl, cl)
        lo = _to_float(row.get(c_low)) if c_low else min(op or cl, cl)
        vol = _to_float(row.get(c_vol)) if c_vol else 0.0
        lbl = (row.get(c_date) or f"bar_{i+1}").strip() if c_date else f"bar_{i+1}"
        op_f = op if (op and op > 0) else cl
        hi_f = max(hi if (hi and hi > 0) else cl, op_f, cl)
        lo_f = min(lo if (lo and lo > 0) else cl, op_f, cl)
        raw_rows.append((lbl, op_f, hi_f, lo_f, cl, max(0.0, vol or 0.0)))

    if len(raw_rows) < 2:
        raise ValueError("Need at least 2 valid price rows to replay")

    # Detect descending ISO-like date order and reverse to chronological.
    if c_date and len(raw_rows) >= 2 and raw_rows[0][0] > raw_rows[-1][0] and "-" in raw_rows[0][0]:
        raw_rows.reverse()

    if len(raw_rows) > max_bars:
        raw_rows = raw_rows[-max_bars:]

    return [
        HistoricalBar(index=idx, label=lbl, open=op, high=hi, low=lo, close=cl, volume=vol)
        for idx, (lbl, op, hi, lo, cl, vol) in enumerate(raw_rows)
    ]


class HistoricalReplaySession:
    """Drives one symbol's external catalyst curve from real uploaded OHLCV bars."""

    def __init__(self, symbol: str, bars: list[HistoricalBar], ticks_per_bar: int = 3, name: str = "uploaded.csv") -> None:
        self.symbol = symbol.upper()
        self.bars = bars
        self.ticks_per_bar = max(1, min(20, int(ticks_per_bar)))
        self.name = name[:64]
        self.cursor = 0
        self.sub_tick = 0
        self.finished = False
        self.real_series: list[float] = [bars[0].close]
        self.sim_series: list[float] = [bars[0].close]
        self.real_history: list[dict[str, float | int]] = []

    def current_bar(self) -> HistoricalBar:
        return self.bars[min(self.cursor, len(self.bars) - 1)]

    def seed_tick(self, tick: int) -> None:
        """Record the initial anchor point so charts can draw from replay start."""
        if not self.real_history:
            self.real_history.append({"t": int(tick), "r": round(self.bars[0].close, 4)})

    def step(self, sim_price: float, tick: Optional[int] = None) -> Optional[tuple[HistoricalBar, Optional[HistoricalBar]]]:
        """Advance replay by 1 tick. Returns (current_bar, prev_bar_if_new_bar) or None if finished."""
        if self.finished:
            return None
        prev_bar = self.bars[self.cursor]
        self.sub_tick += 1
        is_new_bar = False
        if self.sub_tick >= self.ticks_per_bar:
            self.sub_tick = 0
            if self.cursor + 1 < len(self.bars):
                self.cursor += 1
                is_new_bar = True
            else:
                self.finished = True
        cur = self.bars[self.cursor]
        self.real_series.append(cur.close)
        self.sim_series.append(sim_price)
        if len(self.real_series) > 250:
            self.real_series.pop(0)
            self.sim_series.pop(0)
        if tick is not None:
            self.real_history.append({"t": int(tick), "r": round(cur.close, 4)})
            if len(self.real_history) > 250:
                self.real_history.pop(0)
        return cur, (prev_bar if is_new_bar else None)

    def tracking_stats(self) -> dict:
        n = min(len(self.real_series), len(self.sim_series))
        if n < 3:
            return {"rmse_pct": 0.0, "corr": 0.0, "samples": n}
        r = self.real_series[-n:]
        s = self.sim_series[-n:]
        rmse_pct = math.sqrt(sum(((sp - rp) / max(rp, 1e-6)) ** 2 for rp, sp in zip(r, s)) / n) * 100.0
        mr, ms = sum(r) / n, sum(s) / n
        num = sum((a - mr) * (b - ms) for a, b in zip(r, s))
        dr = math.sqrt(sum((a - mr) ** 2 for a in r))
        ds = math.sqrt(sum((b - ms) ** 2 for b in s))
        corr = 0.0 if (dr < 1e-9 or ds < 1e-9) else max(-1.0, min(1.0, num / (dr * ds)))
        return {"rmse_pct": round(rmse_pct, 2), "corr": round(corr, 3), "samples": n}

    def status_dict(self) -> dict:
        bar = self.current_bar()
        return {
            "active": not self.finished,
            "finished": self.finished,
            "symbol": self.symbol,
            "name": self.name,
            "cursor": self.cursor + 1,
            "total": len(self.bars),
            "label": bar.label,
            "real_close": round(bar.close, 2),
            "ticks_per_bar": self.ticks_per_bar,
            **self.tracking_stats(),
        }
