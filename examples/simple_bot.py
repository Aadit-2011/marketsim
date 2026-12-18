"""Minimal example external bot trading live inside MarketSim v4."""
import time
import httpx

BASE = "http://127.0.0.1:8787"
BOT_ID = "demo_reverter"

with httpx.Client(base_url=BASE, timeout=5.0) as client:
    for _ in range(12):
        data = client.get("/api/ext/tickers").json()
        nvda = data["tickers"]["NVDA"]
        if nvda["rsi"] < 38:
            r = client.post("/api/ext/order", json={"bot_id": BOT_ID, "symbol": "NVDA", "action": "BUY", "qty": 10})
            print("BUY:", r.json())
        elif nvda["rsi"] > 68:
            r = client.post("/api/ext/order", json={"bot_id": BOT_ID, "symbol": "NVDA", "action": "SHORT", "qty": 10})
            print("SHORT:", r.json())
        acc = client.get(f"/api/ext/account/{BOT_ID}").json()
        print(f"t={data['tick']} NVDA=${nvda['price']:.2f} RSI={nvda['rsi']:.0f} | Equity=${acc['equity']:,.2f} PnL=${acc['pnl']:+,.2f}")
        time.sleep(1.0)
