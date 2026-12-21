from __future__ import annotations

import logging
import sqlite3
import threading
import time
from pathlib import Path

logger = logging.getLogger(__name__)


class PersonaMemoryDB:
    """Persistent SQLite long-term memory for AI personas (track record, calls, grudges)."""

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or (Path(__file__).resolve().parent.parent.parent / "data" / "persona_memory.db")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=5.0)
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        return conn

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS persona_memories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    agent_id TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    action TEXT NOT NULL,
                    price REAL NOT NULL,
                    thought TEXT NOT NULL,
                    ts REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS persona_calls (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    agent_id TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    stance TEXT NOT NULL,
                    entry_price REAL NOT NULL,
                    resolved INTEGER NOT NULL DEFAULT 0,
                    correct INTEGER NOT NULL DEFAULT 0,
                    ts REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS persona_rivalries (
                    agent_id TEXT NOT NULL,
                    rival_handle TEXT NOT NULL,
                    tension INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (agent_id, rival_handle)
                );
                CREATE INDEX IF NOT EXISTS idx_mem_agent ON persona_memories(agent_id, id DESC);
                """
            )

    def record_decision(self, agent_id: str, symbol: str, action: str, price: float, thought: str, stance: str, rival_handle: str = "") -> None:
        now = time.time()
        try:
            with self._lock, self._connect() as conn:
                conn.execute(
                    "INSERT INTO persona_memories(agent_id, symbol, action, price, thought, ts) VALUES (?,?,?,?,?,?)",
                    (agent_id, symbol, action, price, thought[:240], now),
                )
                if stance in {"BULL", "BEAR"}:
                    conn.execute(
                        "INSERT INTO persona_calls(agent_id, symbol, stance, entry_price, ts) VALUES (?,?,?,?,?)",
                        (agent_id, symbol, stance, price, now),
                    )
                if rival_handle:
                    conn.execute(
                        "INSERT INTO persona_rivalries(agent_id, rival_handle, tension) VALUES (?,?,1) "
                        "ON CONFLICT(agent_id, rival_handle) DO UPDATE SET tension = tension + 1",
                        (agent_id, rival_handle),
                    )
        except sqlite3.Error as exc:
            logger.warning("SQLite error: %s", exc)

    def resolve_calls(self, marks: dict[str, float]) -> None:
        """Score past directional calls (>15s old) against current price to build hit rate."""
        cutoff = time.time() - 15.0
        try:
            with self._lock, self._connect() as conn:
                rows = conn.execute(
                    "SELECT id, symbol, stance, entry_price FROM persona_calls WHERE resolved=0 AND ts < ? LIMIT 40",
                    (cutoff,),
                ).fetchall()
                for cid, sym, stance, ep in rows:
                    cur = marks.get(sym)
                    if cur is None or ep <= 0:
                        continue
                    diff = cur - ep
                    if abs(diff) / ep < 0.002:
                        continue
                    correct = 1 if ((stance == "BULL" and diff > 0) or (stance == "BEAR" and diff < 0)) else 0
                    conn.execute("UPDATE persona_calls SET resolved=1, correct=? WHERE id=?", (correct, cid))
        except sqlite3.Error as exc:
            logger.warning("SQLite error: %s", exc)

    def recent_context(self, agent_id: str, limit: int = 5) -> tuple[list[str], float, str]:
        try:
            with self._lock, self._connect() as conn:
                mems = conn.execute(
                    "SELECT symbol, action, price, thought FROM persona_memories WHERE agent_id=? ORDER BY id DESC LIMIT ?",
                    (agent_id, limit),
                ).fetchall()
                stats = conn.execute(
                    "SELECT COUNT(*), COALESCE(SUM(correct), 0) FROM persona_calls WHERE agent_id=? AND resolved=1",
                    (agent_id,),
                ).fetchone()
                rival = conn.execute(
                    "SELECT rival_handle, tension FROM persona_rivalries WHERE agent_id=? ORDER BY tension DESC LIMIT 1",
                    (agent_id,),
                ).fetchone()
            mem_lines = [f"{a} @ ${p:.2f} | {t[:75]}" if s in a else f"{a} {s} @ ${p:.2f} | {t[:75]}" for s, a, p, t in mems]
            tot, ok = stats if stats else (0, 0)
            hit_rate = (ok / tot) if tot >= 3 else 0.5
            rival_str = f"{rival[0]} (clashes: {rival[1]})" if rival else ""
            return mem_lines, round(hit_rate, 2), rival_str
        except sqlite3.Error as exc:
            logger.warning("SQLite recent_context failed: %s", exc)
            return [], 0.5, ""
