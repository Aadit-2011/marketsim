from __future__ import annotations

import asyncio
import json
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv
from fastapi import FastAPI, Header, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from ..engine.assets import ASSET_MAP
from ..engine.calendar import SCENARIOS, session_clock
from ..engine.disruptions import DISRUPTION_PRESETS
from ..engine.sim import MarketSimulation
from ..llm.client import LLMConfig, OpenAICompatClient
from ..llm.personas import PERSONAS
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

    def check_ext_auth(self, x_api_key: Optional[str], bot_id: str = "anon") -> None:
        if self.ext_api_key and x_api_key != self.ext_api_key:
            raise HTTPException(status_code=401, detail="Invalid X-API-Key")
        now = time.monotonic()
        bucket = [t for t in self._ext_hits.get(bot_id, []) if now - t < 1.0]
        if len(bucket) >= 15:
            raise HTTPException(status_code=429, detail="Rate limit exceeded (15 req/s)")
        bucket.append(now)
        self._ext_hits[bot_id] = bucket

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
            except Exception:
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

    app = FastAPI(title="MarketSim v4", version="0.4.0", lifespan=lifespan)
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
        llm_parsed = None
        if body.mode == "news" and controller.scheduler.llm_enabled and controller.llm_client.configured:
            llm_parsed = await controller.scheduler.interpret_disruption(body.headline)
        ev = controller.sim.inject_custom(body.headline, target_symbol=body.target, bias=body.bias, mode=body.mode, llm_parsed=llm_parsed)
        controller.scheduler.trigger_event_wave(ev["category"], ev["primary_symbol"], is_rumor=(body.mode == "rumor"))
        await controller.broadcast(full=True)
        return ev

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
    async def ext_tickers(x_api_key: Optional[str] = Header(default=None)):
        controller.check_ext_auth(x_api_key, "tickers")
        return {"tick": controller.sim.tick, "vix": controller.sim.vix, "tickers": controller.sim.ticker_summaries()}

    @app.get("/api/ext/book/{symbol}")
    async def ext_book(symbol: str, depth: int = 12, x_api_key: Optional[str] = Header(default=None)):
        controller.check_ext_auth(x_api_key, f"book_{symbol}")
        sym = symbol.upper()
        if sym not in ASSET_MAP:
            raise HTTPException(status_code=404, detail="Unknown symbol")
        return controller.sim.assets[sym].book.snapshot(depth=min(25, max(1, depth))).to_dict()

    @app.get("/api/ext/account/{bot_id}")
    async def ext_account(bot_id: str, x_api_key: Optional[str] = Header(default=None)):
        controller.check_ext_auth(x_api_key, bot_id)
        aid = controller.sim.ensure_external_bot(bot_id)
        return controller.sim.ledger.accounts[aid].to_summary(controller.sim._marks_cents(), controller.sim._option_marks)

    @app.post("/api/ext/order")
    async def ext_order(body: ExtBotOrderBody, x_api_key: Optional[str] = Header(default=None)):
        controller.check_ext_auth(x_api_key, body.bot_id)
        aid = controller.sim.ensure_external_bot(body.bot_id)
        ok, msg = controller.sim._place_user_order(aid, body.symbol, body.action, body.qty, body.order_type, body.limit_price, body.stop_price, body.trail_pct)
        await controller.broadcast(full=False)
        if not ok:
            raise HTTPException(status_code=400, detail=msg)
        return {"ok": True, "account_id": aid, "message": msg}

    @app.websocket("/ws/ext")
    async def ws_ext(ws: WebSocket):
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
            headers={"Content-Disposition": f'attachment; filename="marketsim_v4_seed{controller.sim.seed}_t{controller.sim.tick}.json"'},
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
                except Exception:
                    pass
        except WebSocketDisconnect:
            controller.clients.pop(ws, None)
        except Exception:
            controller.clients.pop(ws, None)

    app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")
    return app


app = create_app()
