from fastapi.testclient import TestClient

from marketsim import __version__
from marketsim.server.app import create_app


def test_v4_rest_api_endpoints_and_external_bot():
    app = create_app()
    with TestClient(app) as client:
        assert client.get("/").status_code == 200
        assert client.get("/static/charts.js").status_code == 200
        st = client.get("/api/state").json()
        assert st["version"] == __version__
        assert st["sfc_balanced"] is True
        assert st["sfc_sum_cents"] == 0
        assert len(st["tickers"]) == 10
        assert len(st["presets"]) == 12
        assert len(st["scenarios"]) == 15

        # Operator stop/flatten + replay frame (before war/bank shocks can trigger LULD halt on NVDA)
        assert client.post("/api/operator/order", json={"symbol": "NVDA", "action": "BUY", "qty": 5, "order_type": "MARKET"}).status_code == 200
        assert client.post("/api/operator/order", json={"symbol": "NVDA", "action": "SELL", "qty": 5, "order_type": "TRAILING_STOP", "trail_pct": 3.0}).status_code == 200
        assert client.post("/api/operator/flatten").status_code == 200
        assert client.get("/api/replay/frame/0").status_code == 200

        # External bot API (before war shock can halt NVDA)
        ext_t = client.get("/api/ext/tickers").json()
        assert "NVDA" in ext_t["tickers"]
        ext_o = client.post("/api/ext/order", json={"bot_id": "midas_test", "symbol": "NVDA", "action": "BUY", "qty": 5})
        assert ext_o.status_code == 200
        acc = client.get("/api/ext/account/midas_test").json()
        assert acc["positions"]["NVDA"] == 5

        assert client.post("/api/select/GOLD?dte=7&tf=10").json()["tf"] == 10
        assert client.post("/api/disrupt", json={"headline": "Oil tanker hit near Hormuz war fear", "target": "AUTO", "mode": "news"}).status_code == 200
        assert client.post("/api/disrupt", json={"headline": "Fake NVDA rumor pumping on forums", "target": "NVDA", "mode": "rumor"}).status_code == 200
        assert client.post("/api/scenario/banking_liquidity_crunch").status_code == 200

        # A/B circuit-breaker experiment
        ab = client.post("/api/ab_compare", json={"seed": 42, "ticks": 60, "shock": "war_hormuz"}).json()
        assert "cb_on" in ab and "cb_off" in ab

        assert client.get("/api/replay/export").status_code == 200
        assert "ema9" in client.get("/api/replay/csv/NVDA").text
        sample_csv = "Date,Open,High,Low,Close,Volume\n2025-04-01,110,112,109,111,500\n2025-04-02,111,113,107,108,800\n"
        assert client.post("/api/replay/load_csv", json={"symbol": "NVDA", "csv": sample_csv, "ticks_per_bar": 2, "name": "test.csv"}).status_code == 200
        assert client.post("/api/replay/stop_csv").status_code == 200

        # v5 endpoints: preview, policy, bank shock/bailout, checkpoints, timelines, butterfly, causal, agent inspector
        prev = client.post("/api/disrupt/preview", json={"headline": "Oil supply cut", "target": "OIL", "mode": "news"})
        assert prev.status_code == 200 and "impacts" in prev.json()
        assert client.post("/api/economy/policy", json={"corp_tax_pct": 25.0, "cb_regime": "INFLATION_HAWK"}).status_code == 200
        assert client.post("/api/economy/bank_shock?severity=0.3").status_code == 200
        assert client.post("/api/economy/bailout?amount_m=50000").status_code == 200
        cp = client.post("/api/multiverse/checkpoint", json={"label": "t1"}).json()
        assert cp["id"].startswith("cp_")
        tl = client.post("/api/multiverse/timelines", json={"ticks": 20, "checkpoint_id": cp["id"]})
        assert tl.status_code == 200 and len(tl.json()["branches"]) == 4
        bf = client.post("/api/multiverse/butterfly", json={"ticks": 20, "perturbation": "rate_nudge"})
        assert bf.status_code == 200 and len(bf.json()["curve"]) >= 5
        assert client.get("/api/agent/llm_viktor/inspect").status_code == 200

        # v6 endpoints: counterfactual ablation & Monte Carlo fan
        mc = client.post("/api/multiverse/montecarlo", json={"n_runs": 4, "ticks": 16, "shock": "war_hormuz"})
        assert mc.status_code == 200 and mc.json()["n_runs"] == 4
        assert "p50" in mc.json()["spy_pct"]
        nodes = client.get("/api/state").json()["economy"]["causal_recent"]
        if nodes:
            abl = client.post(f"/api/causal/ablate/{nodes[0]['node_id']}", json={"ticks": 16})
            assert abl.status_code == 200 and "delta" in abl.json()
