from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class AssetSpec:
    symbol: str
    name: str
    sector: str
    asset_class: str  # "equity" | "etf" | "commodity" | "bond" | "crypto"
    initial_price: float
    tick_cents: int
    base_vol: float
    beta_spy: float
    rate_sens: float
    safe_haven: float
    geo_sens: float
    esg_sens: float
    base_spread_bps: float
    lot_size: int
    spy_weight: float = 0.0   # Used by emergent IndexArbAgent (sum of weights = 1.0 over tracked basket)
    keywords: tuple[str, ...] = field(default_factory=tuple)


ASSETS: list[AssetSpec] = [
    AssetSpec("SPY", "S&P 500 ETF", "Index", "etf", 580.00, 1, 0.0008, 1.00, -0.55, -0.45, -0.35, 0.2, 2.5, 14, 0.00, ("market", "index", "sp500", "s&p", "stocks", "equities", "economy", "recession", "wall street")),
    AssetSpec("NVDA", "Nvidia Corp (Sim)", "AI / Semis", "equity", 140.00, 1, 0.0017, 1.45, -0.70, -0.55, -0.25, 0.8, 4.5, 34, 0.28, ("nvda", "nvidia", "chip", "chips", "gpu", "gpus", "semi", "semiconductor", "ai", "blackwell", "export", "china", "memory")),
    AssetSpec("AAPL", "Apple Inc (Sim)", "Consumer Tech", "equity", 235.00, 1, 0.0011, 1.05, -0.45, -0.30, -0.25, 1.1, 3.5, 22, 0.26, ("aapl", "apple", "iphone", "mac", "foxconn", "supply chain", "consumer", "app store")),
    AssetSpec("TSLA", "Tesla Inc (Sim)", "EV / Robotics", "equity", 260.00, 1, 0.0021, 1.55, -0.80, -0.60, -0.20, 1.5, 5.5, 20, 0.16, ("tsla", "tesla", "ev", "autopilot", "musk", "ceo", "factory", "battery", "robotaxi", "recall")),
    AssetSpec("JPM", "JPMorgan Chase (Sim)", "Financials", "equity", 245.00, 1, 0.0012, 1.10, 0.35, -0.35, -0.20, 1.0, 4.0, 22, 0.18, ("jpm", "jpmorgan", "bank", "banks", "banking", "credit", "default", "deposit", "loan", "mortgage")),
    AssetSpec("LMT", "Lockheed Martin (Sim)", "Defence", "equity", 515.00, 1, 0.0011, 0.35, -0.20, 0.30, 1.25, 0.6, 4.5, 12, 0.12, ("lmt", "lockheed", "defense", "defence", "missile", "pentagon", "military", "nato", "war", "airstrike", "drone")),
    AssetSpec("GOLD", "Spot Gold (Sim)", "Precious Metal", "commodity", 2720.00, 10, 0.0008, -0.20, -0.45, 1.15, 0.85, 0.0, 3.0, 5, 0.00, ("gold", "bullion", "xau", "precious", "safe haven", "mine", "mining", "reserve", "central bank")),
    AssetSpec("OIL", "WTI Crude Oil (Sim)", "Energy", "commodity", 74.00, 1, 0.0017, 0.25, -0.10, 0.10, 1.30, 0.9, 5.0, 48, 0.00, ("oil", "crude", "wti", "opec", "barrel", "hormuz", "pipeline", "tanker", "spill", "energy", "gas")),
    AssetSpec("TLT", "20Y Treasury ETF (Sim)", "Bonds / Rates", "bond", 92.00, 1, 0.0008, -0.30, -1.25, 0.85, 0.35, 0.0, 3.0, 46, 0.00, ("tlt", "bond", "bonds", "treasury", "treasuries", "yield", "yields", "fed", "powell", "rates", "cpi", "inflation")),
    AssetSpec("BTC", "Bitcoin Spot (Sim)", "Crypto", "crypto", 96000.00, 100, 0.0023, 1.30, -0.75, -0.25, -0.15, 0.3, 5.0, 2, 0.00, ("btc", "bitcoin", "crypto", "etf", "coin", "blockchain", "binance", "halving", "wallet", "hack")),
]

ASSET_MAP: dict[str, AssetSpec] = {a.symbol: a for a in ASSETS}
SYMBOLS: list[str] = [a.symbol for a in ASSETS]
SPY_BASKET: list[AssetSpec] = [a for a in ASSETS if a.spy_weight > 0]


def price_to_ticks(price: float, tick_cents: int = 1) -> int:
    return max(1, int(round((price * 100.0) / tick_cents)))


def ticks_to_price(ticks: int, tick_cents: int = 1) -> float:
    return round((ticks * tick_cents) / 100.0, 2)
