# Contributing to MarketSim

Thanks for checking out MarketSim. The codebase is small and keeps runtime dependencies minimal.

## Add a New Agent Archetype
Subclass `marketsim.agents.base.Agent` and return an `AgentIntent` from `on_step(view, account, rng)`. Register it in `MarketSimulation._init_accounts_and_agents()`. Keep `llm_only_discovery=True` (`PureAI`) strictly zero-oracle: do not read `view.fair_value_ticks` in that mode.

## Add a New Asset
Append an `AssetSpec` entry to `ASSETS` in `marketsim/engine/assets.py`. It automatically gets a FIFO limit order book, market makers, value/momentum/short/retail agents, an options chain (`7/21/60 DTE`), a correlation matrix row, and a watchlist entry.

## Add a New Multi-Act Scenario
Add a `ScenarioDef` with `ScenarioBeat` entries in `marketsim/engine/calendar.py`.

## Add a New LLM Persona
Append a `PersonaSpec` to `PERSONAS` in `marketsim/llm/personas.py` with `tier="fast" | "workhorse" | "frontier"`.

## Running Tests and Benchmarks
```bash
pip install -e ".[dev]"
pytest -v
python -m compileall marketsim
python benchmarks/run_benchmarks.py --quick
```

Keep deterministic SHA-256 `tape_hash` reproducibility intact and avoid adding unnecessary runtime dependencies.
