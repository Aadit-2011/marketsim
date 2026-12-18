from __future__ import annotations

from collections import deque


class ReplayRecorder:
    """Compact in-memory + exportable tick-by-tick snapshot buffer for scrubbing & A/B diffs."""

    def __init__(self, max_frames: int = 360) -> None:
        self.frames: deque[dict] = deque(maxlen=max_frames)

    def reset(self) -> None:
        self.frames.clear()

    def record(self, tick: int, vix: float, prices: dict[str, float], events_count: int, liqs: int) -> None:
        self.frames.append({
            "t": tick,
            "vix": round(vix, 1),
            "p": {k: round(v, 2) for k, v in prices.items()},
            "ev": events_count,
            "liqs": liqs,
        })

    def get_frame(self, tick: int) -> dict | None:
        if not self.frames:
            return None
        return min(self.frames, key=lambda f: abs(f["t"] - tick))

    def index(self) -> dict:
        if not self.frames:
            return {"min_tick": 0, "max_tick": 0, "count": 0}
        return {"min_tick": self.frames[0]["t"], "max_tick": self.frames[-1]["t"], "count": len(self.frames)}
