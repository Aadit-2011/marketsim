from __future__ import annotations

import asyncio
import json
import logging
import os
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv
from fastapi import FastAPI, Header, HTTPException, Request, WebSocket, WebSocketDisconnect

logger = logging.getLogger(__name__)
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .. import __version__
from ..engine.assets import ASSET_MAP
from ..engine.calendar import SCENARIOS, session_clock
from ..engine.disruptions import DISRUPTION_PRESETS
from ..engine.sim import MarketSimulation
from ..llm.client import LLMConfig, OpenAICompatClient
from ..llm.personas import PERSONAS, persona_traits
from ..llm.scheduler import SpacedLLMScheduler


WEB_DIR = Path(__file__).resolve().parent.parent / "web"
ROOT_DIR = Path(__file__).resolve().parent.parent.parent


class DisruptBody(BaseModel):
    headline: str = Field(..., min_length=2, max_length=240)
    target: str = "AUTO"
    mode: str = "news"
    bias: Optional[float] = Field(default=None, ge=-1.0, le=1.0)


class ParamsBody(BaseModel):
    retail_panic: Optional[float] = Field(default=None, ge=0.2, le=2.5)
    short_leverage: Optional[float] = Field(default=None, ge=0.4, le=2.5)
    mm_fear: Optional[float] = Field(default=None, ge=0.3, le=2.5)
    circuit_breaker: Optional[bool] = None
    auto_calendar: Optional[bool] = None
    llm_only_discovery: Optional[bool] = None
    speed: Optional[int] = Field(default=None, ge=1, le=8)


class ResetBody(BaseModel):
    seed: Optional[int] = None


class ABBody(BaseModel):
    seed: int = 42
    ticks: int = Field(default=120, ge=30, le=400)
    shock: str = "war_hormuz"


class ReplayCSVBody(BaseModel):
    symbol: str = "NVDA"
    csv: str = Field(..., min_length=10, max_length=2_000_000)
    ticks_per_bar: int = Field(default=3, ge=1, le=20)
    name: str = "uploaded.csv"


class ReplayMultiCSVBody(BaseModel):
    csv_map: dict[str, str] = Field(..., min_length=1)
    ticks_per_bar: int = Field(default=3, ge=1, le=20)
    names: Optional[dict[str, str]] = None


class GovPolicyBody(BaseModel):
    corp_tax_pct: Optional[float] = Field(default=None, ge=0.0, le=60.0)
    income_tax_pct: Optional[float] = Field(default=None, ge=0.0, le=65.0)
    spending_idx: Optional[float] = Field(default=None, ge=60.0, le=180.0)
    regulation_idx: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    external_demand_idx: Optional[float] = Field(default=None, ge=60.0, le=150.0)
    cb_regime: Optional[str] = None
    policy_rate_pct: Optional[float] = Field(default=None, ge=0.0, le=14.0)


class CheckpointBody(BaseModel):
    label: str = ""


class TimelinesBody(BaseModel):
    ticks: int = Field(default=60, ge=16, le=240)
    checkpoint_id: Optional[str] = None
    branches: Optional[list[dict]] = None


class MonteCarloBody(BaseModel):
    n_runs: int = Field(default=16, ge=4, le=40)
    ticks: int = Field(default=50, ge=16, le=180)
    shock: str = "war_hormuz"


class AblateBody(BaseModel):
    ticks: int = Field(default=50, ge=16, le=160)


class ButterflyBody(BaseModel):
    ticks: int = Field(default=60, ge=16, le=240)
    perturbation: str = "one_order"


class OperatorOrderBody(BaseModel):
    symbol: str
    action: str
    qty: int = Field(..., gt=0, le=5000)
    order_type: str = "MARKET"
    limit_price: Optional[float] = None
    stop_price: Optional[float] = None
    trail_pct: Optional[float] = None


class OperatorOptionBody(BaseModel):
    symbol: str
    strike: float
    kind: str
    side: str
    qty: int = Field(..., gt=0, le=200)
    dte: int = 21


class ExtBotOrderBody(BaseModel):
    bot_id: str = Field(..., min_length=1, max_length=24)
    symbol: str
    action: str
    qty: int = Field(..., gt=0, le=5000)
    order_type: str = "MARKET"
    limit_price: Optional[float] = None
    stop_price: Optional[float] = None
    trail_pct: Optional[float] = None


class LLMConfigBody(BaseModel):
    enabled: Optional[bool] = None
    base_url: Optional[str] = None
    api_key: Optional[str] = None
    model_fast: Optional[str] = None
    model_workhorse: Optional[str] = None
    model_frontier: Optional[str] = None
    min_interval_sec: Optional[float] = Field(default=None, ge=1.0, le=60.0)
    max_concurrency: Optional[int] = Field(default=None, ge=1, le=4)
    event_only: Optional[bool] = None
    max_calls_session: Optional[int] = Field(default=None, ge=0, le=10000)
    max_tokens_session: Optional[int] = Field(default=None, ge=0, le=5000000)
    save_env: bool = False


class SimController:
    def __init__(self) -> None:
        load_dotenv(ROOT_DIR / ".env", override=False)
        self.ext_api_key = os.getenv("MARKETSIM_EXT_API_KEY", "").strip()
        self._ext_hits: dict[str, list[float]] = {}
        self.sim = MarketSimulation(seed=42)
        self.llm_client = OpenAICompatClient(LLMConfig.from_env())
        self.scheduler = SpacedLLMScheduler(
            client=self.llm_client,
            personas=PERSONAS,
            memory_db=self.sim.memory_db,
            state_provider=lambda: (
                self.sim.ticker_summaries(),
                self.sim.ledger.accounts,
                list(self.sim.headlines),
                list(self.sim.forum),
                self.sim.vix,
                session_clock(self.sim.tick)["phase"],
                list(self.sim.earnings_log),
            ),
            on_decision=self.sim.enqueue_llm_decision,
            active_check=lambda: self.running and len(self.clients) > 0,
            pure_ai_check=lambda: bool(self.sim.params.get("llm_only_discovery", False)),
        )
        self._last_seen_event_id = 0
        self.running = True
        self.speed = 2
        self.clients: dict[WebSocket, tuple[str, int, int]] = {}  # (sym, dte, tf)
        self.ext_clients: set[WebSocket] = set()
        self._loop_task: Optional[asyncio.Task] = None
        self.sim_lock = threading.RLock()

    def check_ext_auth(self, x_api_key: Optional[str], client_key: str = "anon") -> None:
        if self.ext_api_key and x_api_key != self.ext_api_key:
            raise HTTPException(status_code=401, detail="Invalid X-API-Key")
        now = time.monotonic()
        # Prune stale buckets periodically to keep memory bounded.
        if len(self._ext_hits) > 200:
            stale = [k for k, ts in self._ext_hits.items() if not ts or now - ts[-1] > 10.0]
            for k in stale:
                self._ext_hits.pop(k, None)
        bucket = [t for t in self._ext_hits.get(client_key, []) if now - t < 1.0]
        if len(bucket) >= 15:
            raise HTTPException(status_code=429, detail="Rate limit exceeded (15 req/s)")
        bucket.append(now)
        self._ext_hits[client_key] = bucket

    def llm_status(self) -> dict:
        st = self.llm_client.status_dict()
        st["enabled"] = self.scheduler.llm_enabled
        return st

    def full_payload(self, symbol: Optional[str] = None, dte: Optional[int] = None, tf: Optional[int] = None) -> dict:
        return {"type": "snapshot", **self.sim.ui_state(self.llm_status(), self.running, self.speed, symbol, dte, tf)}

    async def broadcast(self, full: bool = False) -> None:
        if self.clients:
            cache: dict[tuple[str, int, int], str] = {}
            dead: list[WebSocket] = []
            for ws, key in list(self.clients.items()):
                if key not in cache:
                    if full or self.sim.tick % 8 == 0:
                        cache[key] = json.dumps(self.full_payload(key[0], key[1], key[2]))
                    else:
                        cache[key] = json.dumps(self.sim.ui_delta(self.llm_status(), self.running, self.speed, key[0], key[1], key[2]))
                try:
                    await ws.send_text(cache[key])
                except Exception:
                    dead.append(ws)
            for ws in dead:
                self.clients.pop(ws, None)

        if self.ext_clients:
            ext_msg = json.dumps({"tick": self.sim.tick, "vix": self.sim.vix, "tickers": self.sim.ticker_summaries()})
            dead_e = []
            for ws in list(self.ext_clients):
                try:
                    await ws.send_text(ext_msg)
                except Exception:
                    dead_e.append(ws)
            for ws in dead_e:
                self.ext_clients.discard(ws)

    async def run_loop(self) -> None:
        while True:
            try:
                if self.running:
                    with self.sim_lock:
                        self.sim.step()
                    if self.sim.events:
                        top_ev = self.sim.events[0]
                        if top_ev.event_id > self._last_seen_event_id:
                            self._last_seen_event_id = top_ev.event_id
                            if top_ev.kind in {"HALT", "RECALL", "EARNINGS"}:
                                self.scheduler.trigger_event_wave(top_ev.kind, top_ev.symbol, auto=True)
                    await self.broadcast(full=False)
                await asyncio.sleep(max(0.14, 0.72 / max(1, self.speed)))
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("Sim loop error: %s", exc)
                await asyncio.sleep(0.35)

    def start(self) -> None:
        if self._loop_task is None or self._loop_task.done():
            self._loop_task = asyncio.create_task(self.run_loop())
        self.scheduler.start()

    async def shutdown(self) -> None:
        await self.scheduler.stop()
        if self._loop_task and not self._loop_task.done():
            self._loop_task.cancel()
            try:
                await self._loop_task
            except asyncio.CancelledError:
                pass
        await self.llm_client.aclose()


def create_app() -> FastAPI:
    controller = SimController()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        controller.start()
        yield
        await controller.shutdown()

    app = FastAPI(title="MarketSim", version=__version__, lifespan=lifespan)
    app.state.controller = controller

    @app.get("/")
    async def index():
        return FileResponse(WEB_DIR / "index.html")

    @app.get("/api/state")
    async def get_state(symbol: Optional[str] = None, dte: Optional[int] = None, tf: Optional[int] = None):
        return controller.full_payload(symbol, dte, tf)

    @app.post("/api/select/{symbol}")
    async def select_symbol(symbol: str, dte: Optional[int] = None, tf: Optional[int] = None):
        sym = symbol.upper()
        if sym not in ASSET_MAP:
            raise HTTPException(status_code=404, detail="Unknown symbol")
        controller.sim.selected_symbol = sym
        if dte in (7, 21, 60):
            controller.sim.selected_dte = dte
        if tf in (1, 3, 10):
            controller.sim.selected_tf = tf
        for ws in list(controller.clients):
            controller.clients[ws] = (sym, controller.sim.selected_dte, controller.sim.selected_tf)
        await controller.broadcast(full=True)
        return {"selected": sym, "dte": controller.sim.selected_dte, "tf": controller.sim.selected_tf}

    @app.post("/api/control/toggle")
    async def toggle_run():
        controller.running = not controller.running
        await controller.broadcast(full=True)
        return {"running": controller.running}

    @app.post("/api/control/step")
    async def step_once():
        controller.running = False
        controller.sim.step()
        await controller.broadcast(full=True)
        return {"tick": controller.sim.tick}

    @app.post("/api/control/reset")
    async def reset_sim(body: ResetBody):
        controller.sim.reset(seed=body.seed)
        controller.scheduler.reset()
        await controller.broadcast(full=True)
        return {"seed": controller.sim.seed, "tick": controller.sim.tick}

    @app.post("/api/ab_compare")
    async def ab_compare(body: ABBody):
        if body.shock not in DISRUPTION_PRESETS:
            raise HTTPException(status_code=404, detail="Unknown shock")
        return await asyncio.to_thread(MarketSimulation.run_ab_experiment, body.seed, body.ticks, body.shock)

    @app.get("/api/replay/frame/{tick}")
    async def replay_frame(tick: int):
        f = controller.sim.recorder.get_frame(tick)
        if not f:
            raise HTTPException(status_code=404, detail="No replay frame")
        return f

    @app.post("/api/replay/load_csv")
    async def load_replay_csv(body: ReplayCSVBody):
        try:
            st = controller.sim.load_historical_csv(body.symbol, body.csv, body.ticks_per_bar, body.name)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        await controller.broadcast(full=True)
        return st

    @app.post("/api/replay/load_multi_csv")
    async def load_replay_multi_csv(body: ReplayMultiCSVBody):
        try:
            st = controller.sim.load_multi_historical_csv(body.csv_map, body.ticks_per_bar, body.names)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        await controller.broadcast(full=True)
        return st

    @app.post("/api/replay/stop_csv")
    async def stop_replay_csv():
        st = controller.sim.stop_historical_replay()
        await controller.broadcast(full=True)
        return st

    @app.post("/api/shock/{code}")
    async def fire_shock(code: str, target: Optional[str] = None):
        if code not in DISRUPTION_PRESETS:
            raise HTTPException(status_code=404, detail=f"Unknown disruption: {code}")
        ev = controller.sim.inject_preset(code, target_symbol=target)
        if ev:
            controller.scheduler.trigger_event_wave(ev["category"], ev["primary_symbol"])
        await controller.broadcast(full=True)
        return ev

    @app.post("/api/scenario/{scenario_id}")
    async def start_scenario(scenario_id: str):
        if scenario_id not in SCENARIOS:
            raise HTTPException(status_code=404, detail="Unknown scenario")
        out = controller.sim.start_scenario(scenario_id)
        await controller.broadcast(full=True)
        return out

    @app.post("/api/disrupt")
    async def disrupt_world(body: DisruptBody):
        if body.mode not in {"news", "rumor"}:
            raise HTTPException(status_code=400, detail="mode must be 'news' or 'rumor'")
        llm_parsed = None
        if body.mode == "news" and controller.scheduler.llm_enabled and controller.llm_client.configured:
            llm_parsed = await controller.scheduler.interpret_disruption(body.headline)
        ev = controller.sim.inject_custom(body.headline, target_symbol=body.target, bias=body.bias, mode=body.mode, llm_parsed=llm_parsed)
        if llm_parsed:
            if llm_parsed.get("corp_tax_delta"):
                controller.sim.economy.gov.corp_tax_pct = max(0.0, min(60.0, controller.sim.economy.gov.corp_tax_pct + float(llm_parsed["corp_tax_delta"])))
            if llm_parsed.get("rate_delta_pct"):
                controller.sim.economy.cb.policy_rate_pct = max(0.0, min(14.0, controller.sim.economy.cb.policy_rate_pct + float(llm_parsed["rate_delta_pct"])))
            if llm_parsed.get("bank_shock_severity"):
                controller.sim.economy.apply_bank_shock(controller.sim.tick, severity=max(0.1, min(0.7, float(llm_parsed["bank_shock_severity"]))))
        psym = ev["primary_symbol"]
        imps = ev.get("impacts", {})
        prim_imp = imps.get(psym, sum(imps.values()))
        stance = "BULL" if prim_imp > 0.5 else ("BEAR" if prim_imp < -0.5 else "NEWS")
        px_now = controller.sim._marks_dollars().get(psym if psym in ASSET_MAP else "SPY", 0.0)
        controller.sim.economy.causal.record(controller.sim.tick, "RUMOR" if body.mode == "rumor" else "SHOCK", psym, ev["headline"], "warn" if body.mode == "rumor" else "danger", state_delta=imps)
        controller.sim.economy.queue_article(controller.sim.tick, "insider_daily" if body.mode == "rumor" else "global_wire", ev["title"], ev["headline"], psym if psym in ASSET_MAP else "SPY", ev["credibility"], ev["category"], stance=stance, price_at_pub=px_now)
        controller.scheduler.trigger_event_wave(ev["category"], psym, is_rumor=(body.mode == "rumor"))
        await controller.broadcast(full=True)
        return ev

    @app.post("/api/disrupt/preview")
    async def disrupt_preview(body: DisruptBody):
        if body.mode == "rumor":
            ev = controller.sim.disruptions.build_rumor(body.headline, controller.sim.tick, target_symbol=body.target, bias=body.bias)
        else:
            ev = controller.sim.disruptions.build_custom(body.headline, controller.sim.tick, target_symbol=body.target, bias=body.bias)
        return ev.to_dict()

    @app.post("/api/economy/policy")
    async def update_economy_policy(body: GovPolicyBody):
        gov, cb = controller.sim.economy.gov, controller.sim.economy.cb
        for k in ("corp_tax_pct", "income_tax_pct", "spending_idx", "regulation_idx", "external_demand_idx"):
            v = getattr(body, k)
            if v is not None:
                setattr(gov, k, float(v))
        if body.cb_regime is not None:
            if body.cb_regime not in {"TAYLOR_RULE", "INFLATION_HAWK", "EMPLOYMENT_DOVE", "FIXED"}:
                raise HTTPException(status_code=400, detail=f"Invalid cb_regime '{body.cb_regime}'")
            cb.regime = body.cb_regime
        if body.policy_rate_pct is not None:
            cb.policy_rate_pct = float(body.policy_rate_pct)
            cb.last_decision = f"Manual override: {cb.policy_rate_pct:.2f}%."
            controller.sim.economy.causal.record(controller.sim.tick, "RATE_MOVE", "TLT", cb.last_decision, "warn")
        await controller.broadcast(full=True)
        return {"government": gov.to_dict(), "central_bank": cb.to_dict()}

    @app.post("/api/economy/bank_shock")
    async def trigger_bank_shock(severity: float = 0.42):
        if severity <= 0 or severity > 1.0:
            raise HTTPException(status_code=400, detail="severity must be between 0 and 1")
        with controller.sim_lock:
            fails = controller.sim.economy.apply_bank_shock(controller.sim.tick, severity=max(0.1, min(0.85, severity)))
            controller.sim.inject_preset("bank_crisis", target_symbol="JPM")
        await controller.broadcast(full=True)
        return {"failures": fails, "banks": [b.to_dict() for b in controller.sim.economy.banks]}

    @app.post("/api/economy/bailout")
    async def trigger_bailout(amount_m: float = 55000.0):
        if amount_m < 1000.0 or amount_m > 500_000.0:
            raise HTTPException(status_code=400, detail="amount_m must be between 1000 ($1B) and 500000 ($500B)")
        with controller.sim_lock:
            node = controller.sim.economy.central_bank_bailout(controller.sim.tick, amount_m=amount_m)
            controller.sim.inject_preset("fed_cut_qe", target_symbol="ALL")
        await controller.broadcast(full=True)
        return {"node": node, "banks": [b.to_dict() for b in controller.sim.economy.banks]}

    @app.post("/api/multiverse/checkpoint")
    async def save_checkpoint(body: CheckpointBody):
        with controller.sim_lock:
            cp = controller.sim.multiverse.save_checkpoint(controller.sim, label=body.label)
        await controller.broadcast(full=True)
        return cp

    @app.post("/api/multiverse/restore/{checkpoint_id}")
    async def restore_checkpoint(checkpoint_id: str):
        cp = controller.sim.multiverse.get_checkpoint(checkpoint_id)
        if not cp:
            raise HTTPException(status_code=404, detail="Checkpoint not found")
        from ..engine.multiverse import _clone_sim
        with controller.sim_lock:
            restored = _clone_sim(cp.snapshot)
            restored.memory_db = controller.sim.memory_db
            restored.multiverse = controller.sim.multiverse
            controller.sim = restored
        await controller.broadcast(full=True)
        return {"restored": checkpoint_id, "tick": controller.sim.tick}

    @app.post("/api/multiverse/timelines")
    async def run_timelines(body: TimelinesBody):
        from ..engine.multiverse import _clone_sim
        with controller.sim_lock:
            snap = _clone_sim(controller.sim)
        res = await asyncio.to_thread(controller.sim.multiverse.run_four_way, snap, body.ticks, None, body.branches)
        await controller.broadcast(full=True)
        return res

    @app.post("/api/multiverse/montecarlo")
    async def run_montecarlo(body: MonteCarloBody):
        if body.shock and body.shock not in DISRUPTION_PRESETS:
            raise HTTPException(status_code=404, detail="Unknown shock preset")
        with controller.sim_lock:
            base = controller.sim
        res = await asyncio.to_thread(base.multiverse.run_montecarlo, base, body.n_runs, body.ticks, body.shock)
        return res

    @app.post("/api/multiverse/butterfly")
    async def run_butterfly(body: ButterflyBody):
        if body.perturbation not in {"one_order", "rate_nudge", "tax_nudge", "bank_conf"}:
            raise HTTPException(status_code=400, detail=f"Invalid perturbation '{body.perturbation}'")
        from ..engine.multiverse import _clone_sim
        with controller.sim_lock:
            snap = _clone_sim(controller.sim)
        res = await asyncio.to_thread(controller.sim.multiverse.run_butterfly, snap, body.ticks, body.perturbation)
        await controller.broadcast(full=True)
        return res

    @app.get("/api/causal/trace/{node_id}")
    async def causal_trace(node_id: int):
        return {"node_id": node_id, "chain": controller.sim.economy.causal.trace_chain(node_id)}

    @app.post("/api/causal/ablate/{node_id}")
    async def causal_ablate(node_id: int, body: Optional[AblateBody] = None):
        from ..engine.multiverse import _clone_sim
        ticks = body.ticks if body else 50
        with controller.sim_lock:
            if controller.sim.economy.causal.get(node_id) is None:
                raise HTTPException(status_code=404, detail=f"Causal node #{node_id} not found")
            snap = _clone_sim(controller.sim)
        res = await asyncio.to_thread(controller.sim.multiverse.ablate_event, snap, node_id, ticks)
        if "error" in res:
            raise HTTPException(status_code=404, detail=res["error"])
        return res

    @app.get("/api/agent/{agent_id}/inspect")
    async def inspect_agent(agent_id: str):
        spec = next((p for p in PERSONAS if p.agent_id == agent_id), None)
        if not spec:
            raise HTTPException(status_code=404, detail="Persona not found")
        marks = controller.sim._marks_cents()
        acc = controller.sim.ledger.accounts[agent_id].to_summary(marks, controller.sim._option_marks)
        mems, hr, rival = controller.sim.memory_db.recent_context(agent_id, limit=8) if controller.sim.memory_db else ([], 0.5, "")
        return {
            **acc, "handle": spec.handle, "role": spec.role, "tier": spec.tier,
            "prompt": spec.system_prompt, "focus": list(spec.focus_symbols),
            "traits": persona_traits(spec), "memories": mems,
            "hit_rate": round(hr * 100.0, 1), "rivalry": rival,
        }

    @app.post("/api/operator/order")
    async def operator_order(body: OperatorOrderBody):
        ok, msg = controller.sim.operator_order(body.symbol, body.action, body.qty, body.order_type, body.limit_price, body.stop_price, body.trail_pct)
        await controller.broadcast(full=True)
        if not ok:
            raise HTTPException(status_code=400, detail=msg)
        return {"ok": True, "message": msg}

    @app.post("/api/operator/flatten")
    async def operator_flatten():
        ok, msg = controller.sim.operator_flatten_all()
        await controller.broadcast(full=True)
        return {"ok": ok, "message": msg}

    @app.post("/api/operator/cancel/{symbol}/{order_id}")
    async def operator_cancel(symbol: str, order_id: int):
        ok, msg = controller.sim.operator_cancel(symbol, order_id)
        await controller.broadcast(full=True)
        if not ok:
            raise HTTPException(status_code=404, detail=msg)
        return {"ok": True, "message": msg}

    @app.post("/api/operator/option")
    async def operator_option(body: OperatorOptionBody):
        ok, msg = controller.sim.operator_option_order(body.symbol, body.strike, body.kind, body.side, body.qty, dte=body.dte)
        await controller.broadcast(full=True)
        if not ok:
            raise HTTPException(status_code=400, detail=msg)
        return {"ok": True, "message": msg}

    @app.post("/api/params")
    async def update_params(body: ParamsBody):
        for k in ("retail_panic", "short_leverage", "mm_fear", "circuit_breaker", "auto_calendar", "llm_only_discovery"):
            v = getattr(body, k)
            if v is not None:
                controller.sim.params[k] = v
        if body.speed is not None:
            controller.speed = body.speed
        await controller.broadcast(full=True)
        return {"params": controller.sim.params, "speed": controller.speed}

    @app.post("/api/llm/config")
    async def update_llm_config(body: LLMConfigBody):
        was_live = controller.scheduler.llm_enabled and controller.llm_client.configured
        controller.llm_client.configure(
            base_url=body.base_url, api_key=body.api_key, model_fast=body.model_fast,
            model_workhorse=body.model_workhorse, model_frontier=body.model_frontier,
            min_interval_sec=body.min_interval_sec, max_concurrency=body.max_concurrency,
            event_only=body.event_only, max_calls_session=body.max_calls_session,
            max_tokens_session=body.max_tokens_session, save_env=body.save_env,
        )
        if body.enabled is not None:
            controller.scheduler.llm_enabled = bool(body.enabled) and controller.llm_client.configured
        elif body.api_key:
            controller.scheduler.llm_enabled = True
        now_live = controller.scheduler.llm_enabled and controller.llm_client.configured
        if now_live and not was_live:
            controller.scheduler.arm_smoke_check()
        await controller.broadcast(full=True)
        return controller.llm_status()

    @app.post("/api/llm/reset_budget")
    async def reset_llm_budget():
        controller.llm_client.reset_budget()
        await controller.broadcast(full=True)
        return controller.llm_status()

    @app.post("/api/llm/probe")
    async def probe_llm_models():
        models = await controller.llm_client.probe_models()
        return {"models": models, "last_error": controller.llm_client.last_error}

    # --- Hardened External Bot API ---
    @app.get("/api/ext/tickers")
    async def ext_tickers(request: Request, x_api_key: Optional[str] = Header(default=None)):
        ip = request.client.host if request.client else "anon"
        controller.check_ext_auth(x_api_key, ip)
        return {"tick": controller.sim.tick, "vix": controller.sim.vix, "tickers": controller.sim.ticker_summaries()}

    @app.get("/api/ext/book/{symbol}")
    async def ext_book(symbol: str, request: Request, depth: int = 12, x_api_key: Optional[str] = Header(default=None)):
        ip = request.client.host if request.client else "anon"
        controller.check_ext_auth(x_api_key, ip)
        sym = symbol.upper()
        if sym not in ASSET_MAP:
            raise HTTPException(status_code=404, detail="Unknown symbol")
        return controller.sim.assets[sym].book.snapshot(depth=min(25, max(1, depth))).to_dict()

    @app.get("/api/ext/account/{bot_id}")
    async def ext_account(bot_id: str, request: Request, x_api_key: Optional[str] = Header(default=None)):
        ip = request.client.host if request.client else "anon"
        controller.check_ext_auth(x_api_key, ip)
        try:
            aid = controller.sim.ensure_external_bot(bot_id)
        except ValueError as exc:
            raise HTTPException(status_code=429, detail=str(exc))
        return controller.sim.ledger.accounts[aid].to_summary(controller.sim._marks_cents(), controller.sim._option_marks)

    @app.post("/api/ext/order")
    async def ext_order(body: ExtBotOrderBody, request: Request, x_api_key: Optional[str] = Header(default=None)):
        ip = request.client.host if request.client else "anon"
        controller.check_ext_auth(x_api_key, ip)
        try:
            aid = controller.sim.ensure_external_bot(body.bot_id)
        except ValueError as exc:
            raise HTTPException(status_code=429, detail=str(exc))
        ok, msg = controller.sim._place_user_order(aid, body.symbol, body.action, body.qty, body.order_type, body.limit_price, body.stop_price, body.trail_pct)
        await controller.broadcast(full=False)
        if not ok:
            raise HTTPException(status_code=400, detail=msg)
        return {"ok": True, "account_id": aid, "message": msg}

    @app.websocket("/ws/ext")
    async def ws_ext(ws: WebSocket):
        if controller.ext_api_key:
            key = ws.headers.get("x-api-key") or ws.query_params.get("api_key") or ""
            if key != controller.ext_api_key:
                await ws.close(code=1008)
                return
        await ws.accept()
        controller.ext_clients.add(ws)
        try:
            while True:
                await ws.receive_text()
        except Exception:
            controller.ext_clients.discard(ws)

    @app.get("/api/replay/export")
    async def export_replay():
        return JSONResponse(
            content=controller.sim.export_replay(),
            headers={"Content-Disposition": f'attachment; filename="marketsim_v{__version__}_seed{controller.sim.seed}_t{controller.sim.tick}.json"'},
        )

    @app.get("/api/replay/csv/{symbol}")
    async def export_csv(symbol: str):
        sym = symbol.upper()
        if sym not in ASSET_MAP:
            raise HTTPException(status_code=404, detail="Unknown symbol")
        return PlainTextResponse(content=controller.sim.export_csv(sym), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{sym}_candles_seed{controller.sim.seed}.csv"'})

    @app.websocket("/ws")
    async def ws_endpoint(ws: WebSocket):
        await ws.accept()
        controller.clients[ws] = (controller.sim.selected_symbol, controller.sim.selected_dte, controller.sim.selected_tf)
        try:
            await ws.send_text(json.dumps(controller.full_payload(controller.sim.selected_symbol, controller.sim.selected_dte, controller.sim.selected_tf)))
            while True:
                raw = await ws.receive_text()
                try:
                    msg = json.loads(raw)
                    sym = str(msg.get("select", controller.sim.selected_symbol)).upper()
                    dte = int(msg.get("dte", controller.sim.selected_dte))
                    tf = int(msg.get("tf", controller.sim.selected_tf))
                    if sym in ASSET_MAP:
                        controller.sim.selected_symbol = sym
                    if dte in (7, 21, 60):
                        controller.sim.selected_dte = dte
                    if tf in (1, 3, 10):
                        controller.sim.selected_tf = tf
                    controller.clients[ws] = (controller.sim.selected_symbol, controller.sim.selected_dte, controller.sim.selected_tf)
                    await ws.send_text(json.dumps(controller.full_payload(controller.sim.selected_symbol, controller.sim.selected_dte, controller.sim.selected_tf)))
                except Exception as exc:
                    logger.debug("WS message ignored: %s", exc)
        except WebSocketDisconnect:
            controller.clients.pop(ws, None)
        except Exception:
            controller.clients.pop(ws, None)

    app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")
    return app


app = create_app()
