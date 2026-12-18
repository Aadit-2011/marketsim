from pathlib import Path

from marketsim.engine.assets import SYMBOLS
from marketsim.engine.earnings import generate_earnings
from marketsim.engine.memory_db import PersonaMemoryDB
from marketsim.engine.models import OrderRequest, OrderType, Side
from marketsim.engine.order_book import LimitOrderBook
from marketsim.engine.sim import MarketSimulation


def test_stop_trailing_fok_ioc_and_closing_auction():
    ob = LimitOrderBook(10000, symbol="NVDA")
    ob.submit(OrderRequest("m1", "MM", Side.SELL, OrderType.LIMIT, 10, price_ticks=10010, symbol="NVDA"), tick=1)
    ob.submit(OrderRequest("m2", "MM", Side.BUY, OrderType.LIMIT, 10, price_ticks=9990, symbol="NVDA"), tick=1)

    # FOK fails cleanly when insufficient depth.
    _, fills_fok = ob.submit(OrderRequest("t1", "OP", Side.BUY, OrderType.FOK, 50, price_ticks=10020, symbol="NVDA"), tick=2)
    assert fills_fok == []

    # IOC fills available partial without resting remainder.
    rest_ioc, fills_ioc = ob.submit(OrderRequest("t1", "OP", Side.BUY, OrderType.IOC, 15, price_ticks=10020, symbol="NVDA"), tick=2)
    assert len(fills_ioc) == 1 and fills_ioc[0].qty == 10
    assert rest_ioc is not None and rest_ioc.remaining_qty == 5

    # Trailing stop arms, ratchets up, and triggers on drop.
    ob.submit(OrderRequest("op", "OP", Side.SELL, OrderType.TRAILING_STOP, 5, trail_ticks=50, symbol="NVDA"), tick=3)
    ob.last_trade_ticks = 10200
    assert ob.process_conditionals(4) == []
    ob.last_trade_ticks = 10140
    trig = ob.process_conditionals(5)
    assert len(trig) == 1 and trig[0].side == Side.SELL

    # Closing auction clears MOC imbalance + resting book at single maximizing price.
    ob_auc = LimitOrderBook(10000, symbol="NVDA")
    ob_auc.submit(OrderRequest("b1", "MM", Side.BUY, OrderType.LIMIT, 30, price_ticks=10010, symbol="NVDA"), tick=6)
    ob_auc.submit(OrderRequest("s1", "MM", Side.SELL, OrderType.LIMIT, 20, price_ticks=10040, symbol="NVDA"), tick=6)
    px, vol = ob_auc.run_closing_auction(moc_buy_qty=25, moc_sell_qty=30)
    assert vol == 30 and 10000 <= px <= 10040


def test_svb_bank_crisis_two_stage_and_pure_ai_mode():
    sim = MarketSimulation(seed=42, use_memory_db=False)
    btc0 = sim.assets["BTC"].fair_value_ticks
    sim.inject_preset("bank_crisis")
    # Immediate BTC dip on stablecoin-style stress.
    assert sim.assets["BTC"].fair_value_ticks < btc0
    for _ in range(20):
        sim.step()
    # Delayed SVB-style backstop rally flips BTC sharply higher!
    assert sim.assets["BTC"].fair_value_ticks > btc0

    # Pure AI Discovery mode does NOT hard-nudge fair value on headlines.
    sim2 = MarketSimulation(seed=42, use_memory_db=False)
    sim2.params["llm_only_discovery"] = True
    nvda0 = sim2.assets["NVDA"].fair_value_ticks
    sim2.inject_custom("NVDA major fraud coverup", target_symbol="NVDA", mode="news")
    assert sim2.assets["NVDA"].fair_value_ticks == nvda0


def test_earnings_generator_and_memory_db(tmp_path: Path):
    import random
    rep = generate_earnings("NVDA", 1, random.Random(1), force_trap=True)
    assert rep.guidance == "CUT" and "NVDA" in rep.summary

    db = PersonaMemoryDB(db_path=tmp_path / "mem.db")
    db.record_decision("llm_viktor", "TSLA", "SHORT 50 TSLA", 250.0, "Overextended.", "BEAR", "@diamond_chad")
    mems, hr, rival = db.recent_context("llm_viktor")
    assert len(mems) == 1 and "@diamond_chad" in rival and hr == 0.5


def test_llm_credit_guardrails_block_over_budget():
    import asyncio
    from marketsim.llm.client import LLMConfig, OpenAICompatClient

    cfg = LLMConfig(
        base_url="http://127.0.0.1:9999/v1", api_key="test-key",
        model_fast="m1", model_workhorse="m2", model_frontier="m3",
        min_interval_sec=8.0, max_concurrency=1,
        event_only=True, max_calls_session=2, max_tokens_session=1000,
    )
    cli = OpenAICompatClient(cfg)
    assert cli.budget_exhausted_reason() == ""
    cli.budget_calls_used = 2
    assert "Call cap hit" in cli.budget_exhausted_reason()
    res, _ = asyncio.run(cli.complete_json("sys", "usr"))
    assert res is None and cli.calls_ok == 0
    cli.reset_budget()
    assert cli.budget_exhausted_reason() == ""
    cli.budget_tokens_used = 1000
    assert "Token cap hit" in cli.budget_exhausted_reason()
    asyncio.run(cli.aclose())


def test_historical_csv_replay_drives_asset_and_tracks_stats():
    from marketsim.engine.historical import parse_ohlcv_csv

    # Yahoo-style descending dates should auto-sort chronologically.
    csv_txt = (
        "Date,Open,High,Low,Close,Volume\n"
        "2025-04-04,104.0,105.0,96.0,97.0,1200\n"
        "2025-04-03,110.0,111.0,103.0,104.0,900\n"
        "2025-04-02,112.0,113.0,109.0,110.0,800\n"
        "2025-04-01,115.0,116.0,111.0,112.0,700\n"
    )
    bars = parse_ohlcv_csv(csv_txt)
    assert [b.label for b in bars] == ["2025-04-01", "2025-04-02", "2025-04-03", "2025-04-04"]

    sim = MarketSimulation(seed=42, use_memory_db=False)
    sim.params["auto_calendar"] = False
    st = sim.load_historical_csv("NVDA", csv_txt, ticks_per_bar=2, name="nvda_drop.csv")
    assert st["active"] is True and st["total"] == 4
    for _ in range(8):
        sim.step()
    end = sim.historical_replay.status_dict()
    assert end["finished"] is True and end["real_close"] == 97.0 and end["samples"] >= 4
    assert sim.assets["NVDA"].fair_value_ticks == 9700
    assert sim.stop_historical_replay()["active"] is False


def test_pure_ai_mode_eliminates_all_oracle_fair_value_leaks():
    import random
    from marketsim.agents.market_maker import MarketMakerAgent
    from marketsim.agents.rule_agents import FundamentalValueAgent, ShortSellerAgent

    sim = MarketSimulation(seed=42, use_memory_db=False)
    sim.params["llm_only_discovery"] = True
    sim.params["auto_calendar"] = False
    fv_before = {s: st.fair_value_ticks for s, st in sim.assets.items()}
    for _ in range(10):
        sim.step()
    # Fair value must NEVER randomly drift or shift on headlines in PureAI mode.
    assert {s: st.fair_value_ticks for s, st in sim.assets.items()} == fv_before

    # Changing fair_value_ticks dramatically must NOT change MM, Value, or Short behavior in PureAI mode!
    view_a = sim.build_view("NVDA")
    view_b = sim.build_view("NVDA")
    view_b.fair_value_ticks = view_a.fair_value_ticks * 3  # absurd fake oracle jump

    mm = MarketMakerAgent("mm_t", "MM", "NVDA")
    val = FundamentalValueAgent("val_t", "Val", "NVDA")
    sh = ShortSellerAgent("sh_t", "Sh", "NVDA")
    acc = sim.ledger.accounts["mm_NVDA_1"]
    assert mm.on_step(view_a, acc, random.Random(1)).orders == mm.on_step(view_b, acc, random.Random(1)).orders
    assert val.on_step(view_a, acc, random.Random(1)).orders == val.on_step(view_b, acc, random.Random(1)).orders
    assert sh.on_step(view_a, acc, random.Random(1)).orders == sh.on_step(view_b, acc, random.Random(1)).orders


def test_moc_closing_cross_conserves_cash_and_shares_and_mid_acf1():
    from marketsim.engine.analytics import stylized_facts

    sim = MarketSimulation(seed=42, use_memory_db=False)
    sim.params["auto_calendar"] = False
    shares_before = {sym: sum(a.shares_of(sym) for a in sim.ledger.accounts.values()) for sym in SYMBOLS}
    cash_plus_fees_before = sum(a.cash_cents for a in sim.ledger.accounts.values()) + sim.ledger.exchange_fees_cents

    # Run through a full 16:00 ET Closing Cross (tick 130).
    for _ in range(132):
        sim.step()

    shares_after = {sym: sum(a.shares_of(sym) for a in sim.ledger.accounts.values()) for sym in SYMBOLS}
    cash_plus_fees_after = sum(a.cash_cents for a in sim.ledger.accounts.values()) + sim.ledger.exchange_fees_cents
    assert shares_after == shares_before
    # Cash + exchange fees conserved to sub-cent rounding tolerance (carry/paycheck excluded -> check direct auction!).
    auc_events = [e for e in sim.events if e.kind == "AUCTION"]
    assert len(auc_events) == 10 and "fills" in auc_events[0].message

    # Verify direct auction accounting conservation with zero external carry/paycheck.
    sim2 = MarketSimulation(seed=7, use_memory_db=False)
    st = sim2.assets["NVDA"]
    c0 = sum(a.cash_cents for a in sim2.ledger.accounts.values()) + sim2.ledger.exchange_fees_cents
    sh0 = sum(a.shares_of("NVDA") for a in sim2.ledger.accounts.values())
    moc = [
        OrderRequest("whale_1", "Whale / SWF", Side.BUY, OrderType.MARKET, 50, tag="MOC_BUY", symbol="NVDA"),
        OrderRequest("llm_arthur", "Big Mover / Fund", Side.SELL, OrderType.MARKET, 40, tag="MOC_SELL", symbol="NVDA"),
    ]
    _, fills = st.book.execute_closing_auction(moc, tick=130)
    assert len(fills) >= 1
    for f in fills:
        sim2.ledger.apply_fill(f)
    c1 = sum(a.cash_cents for a in sim2.ledger.accounts.values()) + sim2.ledger.exchange_fees_cents
    sh1 = sum(a.shares_of("NVDA") for a in sim2.ledger.accounts.values())
    assert sh1 == sh0
    assert abs(c1 - c0) < 0.01

    facts = stylized_facts(list(sim.assets["NVDA"].metrics.returns), list(sim.assets["NVDA"].metrics.mid_returns))
    assert "mid_return_acf1" in facts and "roll_spread_bps" in facts
    assert abs(facts["mid_return_acf1"]) < abs(facts["return_acf1"]) + 0.15
