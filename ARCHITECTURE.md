# MarketSim v4 Architecture

```mermaid
flowchart TD
    Scenarios["Multi-Act Scenarios\n& Economic Calendar"] --> Disrupt["Disruption Engine\n(Official Wire vs Rumor · PureAI Toggle)"]
    HistCSV["Historical CSV Replay\n(Single & Multi-Symbol Synchronized)"] --> Books
    LLMParser["Tier-3 LLM Event Parser\n(Optional OpenAI-Compatible)"] --> Disrupt
    ECO["ECO Credit Guardrails\n(80 Calls · 80k Tokens · Event-Only · Idle Auto-Pause)"] --> LLMParser
    ECO --> Personas

    Disrupt --> Books["10 Parallel FIFO Limit Order Books\n(MOC Closing Cross · Collars · TTL · STOP/TRAIL/IOC/FOK · VPIN)"]

    subgraph Agents["218+ Competing Market Participants"]
      MM["VPIN-Aware Market Makers\n(5 Levels + Emergency Backstop)"]
      Rules["Value · Momentum · Short Funds\nRetail · Options Dealers · Whale"]
      Arb["Emergent IndexArb\n(SPY vs Equity Basket)"]
      Personas["24 Named Personas\n(T1 Fast · T2 Workhorse · T3 Frontier + SQLite WAL Memory)"]
      Ext["External Bot API\n(/api/ext/* · /ws/ext) & @operator"]
    end

    MM & Rules & Arb & Personas & Ext --> Ledger["Multi-Asset Margin Ledger\n(Dynamic Borrow · Recall Squeezes · 7D Option Settlement)"]
    Ledger --> Books
    Books --> Options["Black-Scholes 3-Expiry Options\n(7/21/60 DTE · Smile · GEX)"]
    Books --> Analytics["Analytics & Stylized Facts\n(10x10 Corr · Roll Spread · Mid-Price ACF1 · Drawdown VIX · A/B)"]
    Books --> WS["FastAPI + Delta WebSocket Server\n(Full Snapshot every 8t · Compact Delta Ticks)"]
    WS --> UI["Zero-Build 6-Canvas Terminal\n(Real-vs-Sim Overlay · Command Palette)"]
```

## Core Design Invariants
1. **Integer-tick price-time priority**: All prices are exact integers (`tick_cents`), avoiding floating-point drift across continuous matching and the `16:00 ET` MOC closing-cross auction (`execute_closing_auction`).
2. **Stub-quote protection**: Dynamic LULD collars (`±11%` around EMA reference), resting order TTL expiry, and deep MM backstops keep two-sided books intact without `$0.01`/`$5,000` blowups.
3. **Zero-oracle `PureAI` mode**: When `llm_only_discovery=True`, headlines skip hardcoded `fair_value_ticks`/`sentiment` nudges and rule agents anchor on `ema_slow_ticks` instead of reading `fair_value_ticks`, so price discovery comes strictly from live order flow.
4. **ECO credit guardrails and rate-limit-safe routing**: A bounded-concurrency async worker pool with 429 cooldowns and `frontier -> workhorse -> fast` failover keeps LLM latency out of the deterministic tick loop. Default ECO guardrails enforce 80 calls per session, 80,000 estimated tokens per session, event-only live LLM wakeups, and idle auto-pause (`active_check` halts scheduling when paused or when zero WebSocket clients are connected). Without an API key, offline heuristics keep the simulation running without errors.
5. **Microstructure and stylized-facts telemetry**: `analytics.py` computes mid-price return `ACF1` (`mid_return_acf1`), trade-return `ACF1`, Roll effective spread (`roll_spread_bps`), excess kurtosis, volatility clustering (`ACF1` of `|r|`), skewness, Jarque-Bera, and drawdown-linked persistent `VIX`.
6. **Single and multi-symbol historical CSV replay**: `HistoricalReplaySession` supports synchronized bar-by-bar replay of one CSV or a multi-symbol map, exposing real close series alongside simulated bars for real-vs-sim overlay charts, correlation, and RMSE tracking.
7. **Determinism and replay**: Given the same `seed` and injected events, SHA-256 `tape_hash` is bit-for-bit reproducible, enabling apples-to-apples `/api/ab_compare` runs (`Circuit Breaker ON vs OFF`).
8. **Hybrid liquidity model**: The 24 named personas and the disruption interpreter are live LLM agents when configured. About 194 rule agents (MMs, value, momentum, shorts, retail, dealers, `IndexArb`) supply continuous liquidity so order books stay populated between LLM turns.
