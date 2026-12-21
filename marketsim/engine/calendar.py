from __future__ import annotations

from dataclasses import dataclass, field


TICKS_PER_DAY = 130  # ~10 ticks = ~30 minutes of simulated session clock.


def session_clock(tick: int) -> dict:
    """Map simulation tick onto a realistic Wall Street intraday clock (ET)."""
    day = (tick // TICKS_PER_DAY) + 1
    dt = tick % TICKS_PER_DAY
    # 09:30 -> 16:00 (390 minutes mapped across TICKS_PER_DAY)
    mins_since_open = int((dt / TICKS_PER_DAY) * 390)
    total_mins = (9 * 60 + 30) + mins_since_open
    hh, mm = divmod(total_mins, 60)
    if dt < 12:
        phase = "OPENING CROSS"
    elif dt >= TICKS_PER_DAY - 16:
        phase = "POWER HOUR"
    elif 50 <= dt <= 80:
        phase = "MIDDAY LULL"
    else:
        phase = "CONTINUOUS"
    return {
        "day": day,
        "time_et": f"{hh:02d}:{mm:02d} ET",
        "phase": phase,
        "progress": round(dt / TICKS_PER_DAY, 3),
    }


@dataclass(frozen=True)
class CalendarEventDef:
    offset_tick: int
    title: str
    code: str          # disruption preset code or custom
    target: str
    severity: str


ECONOMIC_CALENDAR: list[CalendarEventDef] = [
    CalendarEventDef(55, "CPI Inflation Print", "fed_rate_hike", "ALL", "HIGH"),
    CalendarEventDef(125, "NVDA Earnings Call", "earnings_beat_weak_guide", "NVDA", "HIGH"),
    CalendarEventDef(195, "OPEC+ Output Decision", "gold_rush", "GOLD", "MED"),
    CalendarEventDef(265, "FOMC Rate Decision", "fed_cut_qe", "ALL", "HIGH"),
    CalendarEventDef(340, "SEC Tech Oversight Hearing", "ethical_scandal", "TSLA", "HIGH"),
]


@dataclass(frozen=True)
class ScenarioBeat:
    delay_ticks: int
    kind: str          # "preset" | "custom"
    payload: str
    target: str = "AUTO"


@dataclass(frozen=True)
class ScenarioDef:
    id: str
    title: str
    subtitle: str
    beats: tuple[ScenarioBeat, ...]
    init_state: dict = field(default_factory=dict)


SCENARIOS: dict[str, ScenarioDef] = {
    "ai_memory_bifurcation": ScenarioDef(
        id="ai_memory_bifurcation",
        title="2026 AI Chip Bifurcation",
        subtitle="Record beat + weak guide → export blacklist → rotation into GOLD/TLT → short-covering rebound.",
        beats=(
            ScenarioBeat(2, "preset", "earnings_beat_weak_guide", "NVDA"),
            ScenarioBeat(24, "custom", "Commerce adds 47 AI export blacklist entities — NVDA compliance inspection delays", "NVDA"),
            ScenarioBeat(52, "custom", "Fed warns AI capex inflation may keep rates higher for longer", "ALL"),
            ScenarioBeat(80, "preset", "short_squeeze", "NVDA"),
        ),
    ),
    "hormuz_oil_shock": ScenarioDef(
        id="hormuz_oil_shock",
        title="Strait of Hormuz Crisis",
        subtitle="Tanker standoff → crude & defence rip → inflation fears → emergency Fed pivot.",
        beats=(
            ScenarioBeat(2, "preset", "war_hormuz", "ALL"),
            ScenarioBeat(28, "custom", "Global shipping insurers halt Gulf tanker coverage — OIL supply crunch deepens", "OIL"),
            ScenarioBeat(56, "preset", "fed_rate_hike", "ALL"),
            ScenarioBeat(88, "custom", "NATO announces emergency ceasefire corridor talks — oil retreats, stocks bounce", "ALL"),
        ),
    ),
    "ethics_contagion": ScenarioDef(
        id="ethics_contagion",
        title="ESG Corporate Collapse",
        subtitle="Whistleblower scandal → forced ESG divestment → activist short report → regulatory probe.",
        beats=(
            ScenarioBeat(2, "preset", "ethical_scandal", "TSLA"),
            ScenarioBeat(26, "custom", "Activist short fund releases 80-page dossier alleging falsified TSLA factory safety records", "TSLA"),
            ScenarioBeat(54, "custom", "DOJ & safety regulators open joint criminal probe into TSLA leadership", "TSLA"),
            ScenarioBeat(82, "custom", "TSLA board appoints independent safety chief and announces buyback stabilization", "TSLA"),
        ),
    ),
    "meme_gamma_squeeze": ScenarioDef(
        id="meme_gamma_squeeze",
        title="2021-Style Gamma Squeeze",
        subtitle="Viral squeeze hype → dealer delta hedging → margin calls → flash crash unwind.",
        beats=(
            ScenarioBeat(2, "preset", "short_squeeze", "TSLA"),
            ScenarioBeat(20, "custom", "Retail call option sweep floods TSLA — dealers forced into massive gamma hedge", "TSLA"),
            ScenarioBeat(44, "preset", "short_squeeze", "NVDA"),
            ScenarioBeat(72, "preset", "flash_crash", "TSLA"),
        ),
    ),
    "banking_liquidity_crunch": ScenarioDef(
        id="banking_liquidity_crunch",
        title="SVB 2023 Duration & Bank Run",
        subtitle="Rapid hikes hit long-duration bonds -> uninsured deposit flight -> TLT fire-sales -> Fed backstop.",
        beats=(
            ScenarioBeat(2, "preset", "bank_crisis", "JPM"),
            ScenarioBeat(26, "preset", "liquidity_vacuum", "JPM"),
            ScenarioBeat(54, "preset", "gold_rush", "GOLD"),
            ScenarioBeat(78, "preset", "fed_cut_qe", "ALL"),
        ),
        init_state={
            "policy_rate_pct": 5.25,
            "ten_year_yield_pct": 5.15,
            "inflation_pct": 4.9,
            "bank_duration_mult": 1.35,
            "bank_uninsured_share": 0.78,
            "bank_conf_delta": -18.0,
        },
    ),
    "crash_1929": ScenarioDef(
        id="crash_1929",
        title="1929 Leverage & Bank Bust",
        subtitle="Margin euphoria -> liquidity freeze -> forced liquidation cascade -> bank failures.",
        beats=(
            ScenarioBeat(2, "preset", "short_squeeze", "SPY"),
            ScenarioBeat(18, "preset", "flash_crash", "SPY"),
            ScenarioBeat(40, "preset", "bank_crisis", "JPM"),
            ScenarioBeat(68, "preset", "liquidity_vacuum", "ALL"),
        ),
        init_state={
            "short_leverage": 1.9,
            "retail_panic": 1.65,
            "policy_rate_pct": 6.0,
            "bank_equity_mult": 0.68,
            "corp_debt_mult": 1.35,
        },
    ),
    "oil_1970s": ScenarioDef(
        id="oil_1970s",
        title="1970s Oil Stagflation",
        subtitle="Energy embargo -> crude surges -> persistent inflation -> aggressive rate hikes.",
        beats=(
            ScenarioBeat(2, "preset", "war_hormuz", "OIL"),
            ScenarioBeat(24, "custom", "OPEC cuts output 25% — crude shortages spread across manufacturing", "OIL"),
            ScenarioBeat(48, "preset", "fed_rate_hike", "ALL"),
            ScenarioBeat(76, "preset", "fed_rate_hike", "ALL"),
        ),
        init_state={
            "inflation_pct": 7.8,
            "policy_rate_pct": 8.5,
            "ten_year_yield_pct": 9.1,
            "cb_regime": "INFLATION_HAWK",
            "gdp_growth_pct": 0.6,
        },
    ),
    "black_monday_1987": ScenarioDef(
        id="black_monday_1987",
        title="1987 Automated Flash Crash",
        subtitle="Mechanical selling feedback -> market makers pull quotes -> sharp circuit-breaker cascade.",
        beats=(
            ScenarioBeat(2, "preset", "liquidity_vacuum", "SPY"),
            ScenarioBeat(16, "preset", "flash_crash", "SPY"),
            ScenarioBeat(42, "preset", "fed_cut_qe", "ALL"),
        ),
        init_state={"mm_fear": 1.75, "retail_panic": 1.45, "policy_rate_pct": 7.25},
    ),
    "dotcom_2000": ScenarioDef(
        id="dotcom_2000",
        title="2000 Dot-Com Unwind",
        subtitle="Tech euphoria peaks -> earnings miss -> capital drains from high-beta tech into bonds & gold.",
        beats=(
            ScenarioBeat(2, "preset", "short_squeeze", "NVDA"),
            ScenarioBeat(22, "preset", "earnings_beat_weak_guide", "NVDA"),
            ScenarioBeat(48, "custom", "Tech startups fail to refinance — AI/chip capex orders slashed", "NVDA"),
            ScenarioBeat(74, "preset", "gold_rush", "GOLD"),
        ),
        init_state={"policy_rate_pct": 6.5, "corp_debt_mult": 1.25, "retail_panic": 1.35},
    ),
    "gfc_2008": ScenarioDef(
        id="gfc_2008",
        title="2008 Credit & Contagion",
        subtitle="Loan defaults spike -> bank runs -> global liquidity crunch -> emergency central-bank bailout.",
        beats=(
            ScenarioBeat(2, "preset", "bank_crisis", "JPM"),
            ScenarioBeat(22, "preset", "liquidity_vacuum", "ALL"),
            ScenarioBeat(46, "preset", "flash_crash", "SPY"),
            ScenarioBeat(74, "preset", "fed_cut_qe", "ALL"),
        ),
        init_state={
            "bank_equity_mult": 0.62,
            "bank_default_delta": 2.8,
            "bank_conf_delta": -16.0,
            "corp_debt_mult": 1.45,
            "unemployment_pct": 6.2,
            "short_leverage": 1.6,
        },
    ),
    "pandemic_2020": ScenarioDef(
        id="pandemic_2020",
        title="2020 Supply-Demand Freeze",
        subtitle="Sudden shutdown -> equities dump & oil collapses -> historic QE & liquidity flood.",
        beats=(
            ScenarioBeat(2, "preset", "flash_crash", "ALL"),
            ScenarioBeat(20, "preset", "liquidity_vacuum", "AAPL"),
            ScenarioBeat(44, "preset", "fed_cut_qe", "ALL"),
            ScenarioBeat(70, "preset", "gold_rush", "GOLD"),
        ),
        init_state={"gdp_growth_pct": -1.5, "unemployment_pct": 7.5, "spending_idx": 122.0},
    ),
    "inflation_2022": ScenarioDef(
        id="inflation_2022",
        title="2022 Inflation Tightening",
        subtitle="Hot CPI -> repeated rate hikes -> bonds & high-duration tech sell off together.",
        beats=(
            ScenarioBeat(2, "preset", "fed_rate_hike", "ALL"),
            ScenarioBeat(28, "custom", "Core CPI prints well above consensus — yield curve inverts deeply", "TLT"),
            ScenarioBeat(54, "preset", "fed_rate_hike", "ALL"),
            ScenarioBeat(82, "custom", "Housing affordability plunges as borrowing costs hit 20-year high", "JPM"),
        ),
        init_state={
            "inflation_pct": 8.2,
            "policy_rate_pct": 4.75,
            "ten_year_yield_pct": 4.10,
            "cb_regime": "INFLATION_HAWK",
        },
    ),
    "false_rumor_bank_run": ScenarioDef(
        id="false_rumor_bank_run",
        title="False Rumor Bank Run",
        subtitle="Unverified insolvency rumor hits healthy banks — test whether fear creates real failure.",
        beats=(
            ScenarioBeat(2, "custom", "UNVERIFIED RUMOR: First National Bank allegedly facing emergency deposit freeze", "JPM"),
            ScenarioBeat(22, "preset", "bank_crisis", "JPM"),
            ScenarioBeat(50, "preset", "fed_cut_qe", "ALL"),
        ),
        init_state={"bank_conf_delta": 6.0, "bank_uninsured_share": 0.62, "retail_panic": 1.4},
    ),
    "deflationary_spiral": ScenarioDef(
        id="deflationary_spiral",
        title="Deflationary Demand Spiral",
        subtitle="Weak spending → falling prices → debt burden rises → layoffs deepen the slump.",
        beats=(
            ScenarioBeat(2, "custom", "Consumer spending stalls sharply as household savings drain", "AAPL"),
            ScenarioBeat(28, "preset", "earnings_beat_weak_guide", "TSLA"),
            ScenarioBeat(54, "preset", "fed_cut_qe", "ALL"),
        ),
    ),
    "ai_productivity_boom": ScenarioDef(
        id="ai_productivity_boom",
        title="AI Productivity Boom",
        subtitle="Breakthrough lowers costs → tech capex rips → disinflationary growth lifts markets.",
        beats=(
            ScenarioBeat(2, "preset", "buyback_program", "NVDA"),
            ScenarioBeat(26, "custom", "Breakthrough automation doubles semiconductor yield and cuts energy cost", "NVDA"),
            ScenarioBeat(56, "preset", "short_squeeze", "NVDA"),
        ),
    ),
}


def list_scenarios() -> list[dict]:
    return [
        {"id": s.id, "title": s.title, "subtitle": s.subtitle, "beats": len(s.beats), "has_init": bool(s.init_state)}
        for s in SCENARIOS.values()
    ]


def upcoming_calendar(tick: int, limit: int = 4) -> list[dict]:
    cycle = 420
    cur_mod = tick % cycle
    out = []
    for ev in ECONOMIC_CALENDAR:
        delta = ev.offset_tick - cur_mod
        if delta < 0:
            delta += cycle
        out.append({"title": ev.title, "target": ev.target, "severity": ev.severity, "in_ticks": delta, "code": ev.code})
    out.sort(key=lambda x: x["in_ticks"])
    return out[:limit]
