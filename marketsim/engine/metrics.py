from __future__ import annotations

import math
from collections import deque
from typing import Optional

from .models import Candle, ChartMarker, Fill, Side


class MarketMetrics:
    """Per-asset OHLCV candles, EMA9/21, RSI, realized vol, OFI, markers & histograms."""

    def __init__(self, initial_price_ticks: int, tick_cents: int = 1, ticks_per_candle: int = 3, max_candles: int = 140) -> None:
        self.initial_price_ticks = initial_price_ticks
        self.tick_cents = tick_cents
        self.ticks_per_candle = ticks_per_candle
        self.max_candles = max_candles
        self.prices: deque[int] = deque([initial_price_ticks] * 25, maxlen=400)
        self.mid_prices: deque[float] = deque([float(initial_price_ticks)] * 25, maxlen=400)
        self.returns: deque[float] = deque(maxlen=320)
        self.mid_returns: deque[float] = deque(maxlen=320)
        self.ofi_window: deque[int] = deque(maxlen=20)
        self.candles: deque[Candle] = deque(maxlen=max_candles)
        self.markers: deque[ChartMarker] = deque(maxlen=40)
        self._current_candle: Optional[Candle] = None
        self._candle_idx = 0
        self._cum_pv = 0.0
        self._cum_vol = 0
        self.ema_fast = float(initial_price_ticks)
        self.ema_slow = float(initial_price_ticks)
        self.ema9 = float(initial_price_ticks)
        self.ema21 = float(initial_price_ticks)
        self._gains: deque[float] = deque(maxlen=14)
        self._losses: deque[float] = deque(maxlen=14)

    def add_marker(self, tick: int, symbol: str, kind: str, label: str, color: str) -> None:
        self.markers.append(ChartMarker(tick, symbol, kind, label[:16], color))

    def update(self, tick: int, mark_ticks: int, fair_value_ticks: int, fills: list[Fill], mid_ticks: Optional[float] = None) -> None:
        prev = self.prices[-1]
        self.prices.append(mark_ticks)
        if prev > 0:
            self.returns.append((mark_ticks - prev) / prev)
            diff = mark_ticks - prev
            self._gains.append(max(0.0, float(diff)))
            self._losses.append(max(0.0, float(-diff)))
        cur_mid = float(mid_ticks) if (mid_ticks is not None and mid_ticks > 0) else float(mark_ticks)
        prev_mid = self.mid_prices[-1]
        self.mid_prices.append(cur_mid)
        if prev_mid > 0:
            self.mid_returns.append((cur_mid - prev_mid) / prev_mid)

        self.ema_fast = (0.28 * mark_ticks) + (0.72 * self.ema_fast)
        self.ema_slow = (0.09 * mark_ticks) + (0.91 * self.ema_slow)
        self.ema9 = (0.20 * mark_ticks) + (0.80 * self.ema9)
        self.ema21 = (2.0 / 22.0) * mark_ticks + (1.0 - 2.0 / 22.0) * self.ema21

        tick_vol = sum(f.qty for f in fills)
        signed_flow = sum(f.qty if f.aggressor_side == Side.BUY else -f.qty for f in fills)
        self.ofi_window.append(signed_flow)

        for f in fills:
            self._cum_pv += f.price_ticks * f.qty
            self._cum_vol += f.qty
        vwap = (self._cum_pv / self._cum_vol) if self._cum_vol > 0 else float(mark_ticks)

        tick_high = max([mark_ticks] + [f.price_ticks for f in fills])
        tick_low = min([mark_ticks] + [f.price_ticks for f in fills])

        if self._current_candle is None or (tick - self._current_candle.start_tick) >= self.ticks_per_candle:
            if self._current_candle is not None:
                self.candles.append(self._current_candle)
            self._candle_idx += 1
            open_t = prev if tick > 0 else mark_ticks
            self._current_candle = Candle(
                index=self._candle_idx,
                start_tick=tick,
                end_tick=tick,
                open_ticks=open_t,
                high_ticks=max(open_t, tick_high),
                low_ticks=min(open_t, tick_low),
                close_ticks=mark_ticks,
                volume=tick_vol,
                fair_value_ticks=fair_value_ticks,
                vwap_ticks=vwap,
                ema9_ticks=self.ema9,
                ema21_ticks=self.ema21,
                tick_cents=self.tick_cents,
            )
        else:
            c = self._current_candle
            c.end_tick = tick
            c.high_ticks = max(c.high_ticks, tick_high)
            c.low_ticks = min(c.low_ticks, tick_low)
            c.close_ticks = mark_ticks
            c.volume += tick_vol
            c.fair_value_ticks = fair_value_ticks
            c.vwap_ticks = vwap
            c.ema9_ticks = self.ema9
            c.ema21_ticks = self.ema21

    def all_candles(self, tf: int = 3) -> list[dict]:
        out = [c.to_dict() for c in self.candles]
        if self._current_candle is not None:
            out.append(self._current_candle.to_dict())
        if tf <= 3 or len(out) < 2:
            return out
        # Dynamic multi-timeframe candle aggregation (e.g., 10t macro view).
        group = max(2, int(round(tf / max(1, self.ticks_per_candle))))
        merged = []
        for i in range(0, len(out), group):
            chunk = out[i : i + group]
            merged.append({
                "i": len(merged) + 1,
                "t0": chunk[0]["t0"],
                "t1": chunk[-1]["t1"],
                "o": chunk[0]["o"],
                "h": max(c["h"] for c in chunk),
                "l": min(c["l"] for c in chunk),
                "c": chunk[-1]["c"],
                "v": sum(c["v"] for c in chunk),
                "fv": chunk[-1]["fv"],
                "vwap": chunk[-1]["vwap"],
                "ema9": chunk[-1]["ema9"],
                "ema21": chunk[-1]["ema21"],
            })
        return merged

    def recent_markers(self) -> list[dict]:
        return [m.to_dict() for m in self.markers]

    def ret_bps(self, lookback: int) -> float:
        if len(self.prices) <= lookback:
            return 0.0
        old = self.prices[-1 - lookback]
        cur = self.prices[-1]
        return 0.0 if old <= 0 else ((cur - old) / old) * 10000.0

    def realized_vol_bps(self, window: int = 20) -> float:
        vals = list(self.returns)[-window:]
        if len(vals) < 3:
            return 0.0
        mean = sum(vals) / len(vals)
        return math.sqrt(sum((x - mean) ** 2 for x in vals) / len(vals)) * 10000.0

    def implied_vol(self, base_vol: float, vol_fear: float) -> float:
        rv_ann = (self.realized_vol_bps(20) / 10000.0) * math.sqrt(252.0 * 12.0)
        floor_iv = max(0.14, base_vol * math.sqrt(252.0 * 22.0))
        return max(0.12, min(1.35, max(floor_iv, rv_ann * 0.62) * (1.0 + min(1.8, vol_fear) * 0.18)))

    def ofi_normalized(self) -> float:
        total_abs = sum(abs(x) for x in self.ofi_window)
        return 0.0 if total_abs == 0 else max(-1.0, min(1.0, sum(self.ofi_window) / total_abs))

    def rsi_14(self) -> float:
        if not self._gains:
            return 50.0
        avg_g = sum(self._gains) / len(self._gains)
        avg_l = sum(self._losses) / len(self._losses)
        return (100.0 if avg_g > 0 else 50.0) if avg_l == 0 else 100.0 - (100.0 / (1.0 + (avg_g / avg_l)))

    def zscore_20(self) -> float:
        vals = list(self.prices)[-20:]
        if len(vals) < 5:
            return 0.0
        mean = sum(vals) / len(vals)
        std = math.sqrt(sum((x - mean) ** 2 for x in vals) / len(vals))
        return 0.0 if std < 1e-6 else (vals[-1] - mean) / std

    def excess_kurtosis(self) -> float:
        vals = list(self.returns)
        if len(vals) < 16:
            return 0.0
        mean = sum(vals) / len(vals)
        var = sum((x - mean) ** 2 for x in vals) / len(vals)
        if var < 1e-12:
            return 0.0
        return (sum((x - mean) ** 4 for x in vals) / len(vals)) / (var * var) - 3.0

    def return_histogram(self, bins: int = 15) -> list[dict]:
        vals = [r * 100.0 for r in self.returns]
        if len(vals) < 10:
            return []
        lo, hi = -3.75, 3.75
        step = (hi - lo) / bins
        counts = [0] * bins
        for v in vals:
            idx = max(0, min(bins - 1, int((v - lo) / step)))
            counts[idx] += 1
        return [{"label": f"{lo + (i + 0.5) * step:+.1f}%", "count": counts[i]} for i in range(bins)]

    def detect_regime(self, halted: bool, recent_liquidations: int) -> str:
        if halted:
            return "HALTED"
        r5 = self.ret_bps(5)
        r12 = self.ret_bps(12)
        vol = self.realized_vol_bps(15)
        if r5 <= -230 or (r12 <= -350 and recent_liquidations > 0):
            return "FLASH CRASH"
        if r5 >= 210 and recent_liquidations > 0:
            return "SHORT SQUEEZE"
        if vol >= 90:
            return "VOLATILE"
        if abs(r12) >= 190:
            return "TRENDING"
        return "CALM"

    def vwap_price(self) -> float:
        if self._cum_vol <= 0:
            return round((self.prices[-1] * self.tick_cents) / 100.0, 2)
        return round(((self._cum_pv / self._cum_vol) * self.tick_cents) / 100.0, 2)
