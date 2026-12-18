from marketsim.engine.ledger import Ledger
from marketsim.engine.models import OrderRequest, OrderType, Side
from marketsim.engine.order_book import LimitOrderBook
from marketsim.llm.client import extract_json_object


def test_fifo_price_time_priority():
    ob = LimitOrderBook(10000, symbol="NVDA")
    ob.submit(OrderRequest("m1", "MM", Side.SELL, OrderType.LIMIT, 10, price_ticks=10010, symbol="NVDA"), tick=1)
    ob.submit(OrderRequest("m2", "MM", Side.SELL, OrderType.LIMIT, 15, price_ticks=10010, symbol="NVDA"), tick=2)
    ob.submit(OrderRequest("m3", "MM", Side.SELL, OrderType.LIMIT, 20, price_ticks=10005, symbol="NVDA"), tick=3)
    _, fills = ob.submit(OrderRequest("t1", "RTL", Side.BUY, OrderType.MARKET, 25, symbol="NVDA"), tick=4)
    assert [(f.maker_id, f.price_ticks, f.qty) for f in fills] == [("m3", 10005, 20), ("m1", 10010, 5)]
    snap = ob.snapshot()
    assert snap.best_ask_ticks == 10010
    assert snap.asks[0].qty == 20


def test_ttl_expiry_luld_collar_and_open_orders():
    ob = LimitOrderBook(10000, symbol="NVDA", collar_pct=0.10)
    resting, _ = ob.submit(OrderRequest("op", "Operator", Side.BUY, OrderType.LIMIT, 10, price_ticks=100, ttl_ticks=5, symbol="NVDA"), tick=1)
    assert resting is not None and resting.price_ticks == 9000
    assert len(ob.open_orders_for_agent("op")) == 1
    assert ob.expire_stale(tick=6) == 1
    assert ob.open_orders_for_agent("op") == []


def test_depth_curves_monotonic():
    ob = LimitOrderBook(10000, symbol="NVDA")
    ob.submit(OrderRequest("b1", "MM", Side.BUY, OrderType.LIMIT, 10, price_ticks=9990, symbol="NVDA"), tick=1)
    ob.submit(OrderRequest("b2", "MM", Side.BUY, OrderType.LIMIT, 20, price_ticks=9980, symbol="NVDA"), tick=1)
    ob.submit(OrderRequest("s1", "MM", Side.SELL, OrderType.LIMIT, 15, price_ticks=10010, symbol="NVDA"), tick=1)
    ob.submit(OrderRequest("s2", "MM", Side.SELL, OrderType.LIMIT, 25, price_ticks=10020, symbol="NVDA"), tick=1)
    d = ob.snapshot().to_dict()
    assert d["depth_bids"][0]["cum"] == 30 and d["depth_bids"][-1]["cum"] == 10
    assert d["depth_asks"][0]["cum"] == 15 and d["depth_asks"][-1]["cum"] == 40


def test_self_trade_prevention():
    ob = LimitOrderBook(10000, symbol="NVDA")
    ob.submit(OrderRequest("a1", "MM", Side.SELL, OrderType.LIMIT, 10, price_ticks=10000, symbol="NVDA"), tick=1)
    _, fills = ob.submit(OrderRequest("a1", "MM", Side.BUY, OrderType.MARKET, 10, symbol="NVDA"), tick=2)
    assert fills == []
    assert ob.best_ask_ticks() is None


def test_microprice_leans_toward_heavier_side():
    ob = LimitOrderBook(10000, symbol="NVDA")
    ob.submit(OrderRequest("b1", "MM", Side.BUY, OrderType.LIMIT, 90, price_ticks=9990, symbol="NVDA"), tick=1)
    ob.submit(OrderRequest("s1", "MM", Side.SELL, OrderType.LIMIT, 10, price_ticks=10010, symbol="NVDA"), tick=1)
    snap = ob.snapshot()
    assert snap.mid_ticks == 10000.0
    assert snap.microprice_ticks > snap.mid_ticks
    assert snap.imbalance > 0.7


def test_ledger_multi_asset_margin_call():
    marks = {"NVDA": 10_000.0, "GOLD": 270_000.0}
    led = Ledger(short_borrow_bps_per_tick=0.0, fee_bps=0.0)
    led.register("s1", "Short-1", "Short Fund", 40_000, {"NVDA": -300}, marks, max_leverage=3.0, maint_margin_ratio=0.25)
    assert led.accounts["s1"].equity_cents(marks) == 1_000_000
    liqs = led.check_liquidations({"NVDA": 12_000.0, "GOLD": 270_000.0}, short_leverage_mult=1.0)
    assert len(liqs) == 1 and liqs[0][1].symbol == "NVDA" and liqs[0][1].side == Side.BUY


def test_json_extractor_handles_think_and_fences():
    raw = '<think>checking...</think>\n```json\n{"symbol":"GOLD","action":"BUY","qty":10,"stance":"BULL","reply_to":"@kestrel_short"}\n```'
    parsed = extract_json_object(raw)
    assert parsed is not None and parsed["symbol"] == "GOLD" and parsed["reply_to"] == "@kestrel_short"
