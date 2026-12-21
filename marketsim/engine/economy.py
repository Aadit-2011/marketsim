from __future__ import annotations

import math
import random
from collections import deque
from dataclasses import dataclass, field
from typing import Literal, Optional


# --- 1. Corporate Fundamentals ---

@dataclass
class CompanyFinancials:
    symbol: str
    name: str
    industry: str
    employees: int
    revenue_q_m: float         # quarterly revenue ($M)
    opex_q_m: float            # quarterly operating expenses ($M)
    cash_m: float              # cash reserves ($M)
    debt_m: float              # total debt ($M)
    inventory_idx: float       # 1.0 = balanced
    shares_m: float            # shares outstanding (M)
    dividend_yield_pct: float
    ceo_confidence: float      # 0..100
    rate_exposure: float       # sensitivity to policy rate
    oil_exposure: float        # sensitivity to crude oil costs
    demand_beta: float         # sensitivity to household spending
    last_eps: float = 0.0
    net_income_q_m: float = 0.0
    interest_exp_q_m: float = 0.0
    market_cap_m: float = 0.0
    pe_ratio: float = 0.0
    credit_rating: str = "A"
    bankrupt: bool = False
    revenue_history: list[float] = field(default_factory=list)

    def update_rating(self) -> None:
        if self.bankrupt:
            self.credit_rating = "D"
            return
        lev = self.debt_m / max(self.cash_m + max(0.0, self.net_income_q_m * 4.0) + 1.0, 1.0)
        if lev < 0.45 and self.net_income_q_m > 0:
            self.credit_rating = "AAA" if lev < 0.2 else "AA"
        elif lev < 0.9:
            self.credit_rating = "A"
        elif lev < 1.6:
            self.credit_rating = "BBB"
        elif lev < 2.5:
            self.credit_rating = "BB"
        elif self.cash_m > 50:
            self.credit_rating = "B"
        else:
            self.credit_rating = "CCC"

    def to_dict(self) -> dict:
        margin_pct = (self.net_income_q_m / max(self.revenue_q_m, 1.0)) * 100.0
        return {
            "symbol": self.symbol,
            "name": self.name,
            "industry": self.industry,
            "employees": self.employees,
            "revenue_q_m": round(self.revenue_q_m, 1),
            "opex_q_m": round(self.opex_q_m, 1),
            "net_income_q_m": round(self.net_income_q_m, 1),
            "interest_exp_q_m": round(self.interest_exp_q_m, 1),
            "margin_pct": round(margin_pct, 1),
            "cash_m": round(self.cash_m, 1),
            "debt_m": round(self.debt_m, 1),
            "inventory_idx": round(self.inventory_idx, 2),
            "shares_m": round(self.shares_m, 1),
            "market_cap_m": round(self.market_cap_m, 1),
            "eps": round(self.last_eps, 2),
            "pe_ratio": round(self.pe_ratio, 1),
            "dividend_yield_pct": round(self.dividend_yield_pct, 2),
            "ceo_confidence": round(self.ceo_confidence, 1),
            "credit_rating": self.credit_rating,
            "bankrupt": self.bankrupt,
            "revenue_history": [round(x, 1) for x in self.revenue_history[-16:]],
        }


# --- 2. Household Income Cohorts ---

@dataclass
class HouseholdCohort:
    name: str
    share_pct: float           # share of population
    employment_pct: float      # 0..100
    avg_income_k: float        # annual ($k)
    savings_k: float           # avg liquid savings ($k)
    debt_k: float              # avg debt ($k)
    mpc: float                 # marginal propensity to consume (0..1)
    confidence: float          # 0..100

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "share_pct": self.share_pct,
            "employment_pct": round(self.employment_pct, 1),
            "avg_income_k": round(self.avg_income_k, 1),
            "savings_k": round(self.savings_k, 1),
            "debt_k": round(self.debt_k, 1),
            "mpc": round(self.mpc, 2),
            "confidence": round(self.confidence, 1),
        }


# --- 3. Commercial Banks ---

@dataclass
class CommercialBank:
    bank_id: str
    name: str
    deposits_m: float
    loans_m: float
    reserves_m: float
    equity_m: float
    confidence: float          # depositor confidence 0..100
    default_rate_pct: float
    failed: bool = False
    emergency_borrowing_m: float = 0.0

    @property
    def capital_ratio_pct(self) -> float:
        return (self.equity_m / max(self.loans_m + self.reserves_m, 1.0)) * 100.0

    @property
    def reserve_ratio_pct(self) -> float:
        return (self.reserves_m / max(self.deposits_m, 1.0)) * 100.0

    def to_dict(self) -> dict:
        return {
            "bank_id": self.bank_id,
            "name": self.name,
            "deposits_m": round(self.deposits_m, 1),
            "loans_m": round(self.loans_m, 1),
            "reserves_m": round(self.reserves_m, 1),
            "equity_m": round(self.equity_m, 1),
            "capital_ratio_pct": round(self.capital_ratio_pct, 2),
            "reserve_ratio_pct": round(self.reserve_ratio_pct, 2),
            "confidence": round(self.confidence, 1),
            "default_rate_pct": round(self.default_rate_pct, 2),
            "emergency_borrowing_m": round(self.emergency_borrowing_m, 1),
            "failed": self.failed,
        }


# --- 4. Central Bank & Government Policy Axes (NO elections) ---

@dataclass
class CentralBank:
    policy_rate_pct: float = 4.25
    target_inflation_pct: float = 2.0
    qe_balance_b: float = 120.0
    regime: str = "TAYLOR_RULE"  # "TAYLOR_RULE" | "INFLATION_HAWK" | "EMPLOYMENT_DOVE" | "FIXED"
    last_decision: str = "Holding rates steady at 4.25%."

    def decide(self, inflation_pct: float, unemployment_pct: float, bank_stress: float) -> float:
        prev = self.policy_rate_pct
        if self.regime == "FIXED":
            self.last_decision = f"Fixed mandate: holding at {prev:.2f}%."
            return 0.0
        nat_unemp = 4.2
        if self.regime == "TAYLOR_RULE":
            neutral = 2.0 + inflation_pct
            target = neutral + 0.5 * (inflation_pct - self.target_inflation_pct) - 0.8 * (unemployment_pct - nat_unemp)
        elif self.regime == "INFLATION_HAWK":
            target = 2.2 + inflation_pct + 1.1 * (inflation_pct - self.target_inflation_pct)
        else:  # EMPLOYMENT_DOVE
            target = 1.6 + inflation_pct * 0.7 - 1.3 * (unemployment_pct - nat_unemp)
        if bank_stress > 55.0:
            target -= min(2.0, (bank_stress - 55.0) * 0.04)
        target = max(0.0, min(14.0, target))
        step = max(-0.50, min(0.50, (target - prev) * 0.25))
        self.policy_rate_pct = round(max(0.0, min(14.0, prev + step)), 2)
        if abs(step) >= 0.04:
            dir_word = "Hiked" if step > 0 else "Cut"
            self.last_decision = f"{dir_word} {abs(step)*100:.0f} bps to {self.policy_rate_pct:.2f}% (CPI {inflation_pct:.1f}%, Unemp {unemployment_pct:.1f}%)."
        else:
            self.last_decision = f"Held at {self.policy_rate_pct:.2f}% (CPI {inflation_pct:.1f}%, Unemp {unemployment_pct:.1f}%)."
        return self.policy_rate_pct - prev

    def to_dict(self) -> dict:
        return {
            "policy_rate_pct": round(self.policy_rate_pct, 2),
            "target_inflation_pct": round(self.target_inflation_pct, 2),
            "qe_balance_b": round(self.qe_balance_b, 1),
            "regime": self.regime,
            "last_decision": self.last_decision,
        }


@dataclass
class GovPolicy:
    corp_tax_pct: float = 21.0
    income_tax_pct: float = 24.0
    spending_idx: float = 100.0     # 70..160 baseline=100
    regulation_idx: float = 50.0    # 0..100
    external_demand_idx: float = 100.0
    debt_gdp_pct: float = 84.0
    deficit_gdp_pct: float = 3.2

    def to_dict(self) -> dict:
        return {
            "corp_tax_pct": round(self.corp_tax_pct, 1),
            "income_tax_pct": round(self.income_tax_pct, 1),
            "spending_idx": round(self.spending_idx, 1),
            "regulation_idx": round(self.regulation_idx, 1),
            "external_demand_idx": round(self.external_demand_idx, 1),
            "debt_gdp_pct": round(self.debt_gdp_pct, 1),
            "deficit_gdp_pct": round(self.deficit_gdp_pct, 1),
        }


# --- 5. Newsroom Outlets (Reliability + Delayed Delivery) ---

NEWS_OUTLETS: list[dict] = [
    {"id": "atlas_fin", "name": "Atlas Financial", "handle": "@atlas_financial", "reliability": 0.95, "delay_ticks": 1, "style": "factual"},
    {"id": "the_ledger", "name": "The Ledger", "handle": "@the_ledger", "reliability": 0.92, "delay_ticks": 3, "style": "analytical"},
    {"id": "global_wire", "name": "Global Wire", "handle": "@global_wire", "reliability": 0.85, "delay_ticks": 0, "style": "breaking"},
    {"id": "market_pulse", "name": "Market Pulse", "handle": "@market_pulse", "reliability": 0.55, "delay_ticks": 0, "style": "emotional"},
    {"id": "insider_daily", "name": "Insider Daily", "handle": "@insider_daily", "reliability": 0.35, "delay_ticks": 0, "style": "rumor"},
]


# --- 6. Causal Event DAG ---

@dataclass
class CausalNode:
    node_id: int
    tick: int
    kind: str
    symbol: str
    summary: str
    severity: str
    parent_ids: list[int] = field(default_factory=list)
    state_delta: dict[str, float] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "node_id": self.node_id,
            "tick": self.tick,
            "kind": self.kind,
            "symbol": self.symbol,
            "summary": self.summary,
            "severity": self.severity,
            "parent_ids": list(self.parent_ids),
            "state_delta": {k: round(v, 2) for k, v in self.state_delta.items()},
        }


class CausalGraph:
    """Lightweight DAG recording parent event chains and balance-sheet/market deltas."""

    def __init__(self, maxlen: int = 240) -> None:
        self._nodes: deque[CausalNode] = deque(maxlen=maxlen)
        self._by_id: dict[int, CausalNode] = {}
        self._next_id = 1
        self._last_by_kind: dict[str, int] = {}

    def record(
        self, tick: int, kind: str, symbol: str, summary: str, severity: str = "info",
        parent_ids: Optional[list[int]] = None, state_delta: Optional[dict[str, float]] = None,
    ) -> CausalNode:
        parents = list(parent_ids or [])
        if not parents:
            # Infer direct immediate predecessor links for macro cascades.
            for pk in self._inferred_parent_kinds(kind):
                pid = self._last_by_kind.get(pk)
                if pid is not None and pid not in parents:
                    parents.append(pid)
        node = CausalNode(
            node_id=self._next_id, tick=tick, kind=kind, symbol=symbol,
            summary=summary[:180], severity=severity,
            parent_ids=parents[:3], state_delta=dict(state_delta or {}),
        )
        self._next_id += 1
        if len(self._nodes) == self._nodes.maxlen:
            old = self._nodes[0]
            self._by_id.pop(old.node_id, None)
        self._nodes.append(node)
        self._by_id[node.node_id] = node
        self._last_by_kind[kind] = node.node_id
        return node

    @staticmethod
    def _inferred_parent_kinds(kind: str) -> tuple[str, ...]:
        return {
            "LAYOFF": ("EARNINGS", "SHOCK", "RATE_MOVE"),
            "BANK_RUN": ("SHOCK", "RUMOR", "CREDIT_STRESS"),
            "BANK_FAIL": ("BANK_RUN", "CREDIT_STRESS"),
            "RATE_MOVE": ("INFLATION", "SHOCK", "BANK_RUN", "CALENDAR"),
            "BAILOUT": ("BANK_FAIL", "BANK_RUN"),
            "LIQUIDATION": ("HALT", "SHOCK", "RATE_MOVE", "RUMOR"),
            "HALT": ("SHOCK", "LIQUIDATION", "BANK_RUN"),
            "DIVIDEND_CUT": ("LAYOFF", "EARNINGS"),
            "BANKRUPTCY": ("DIVIDEND_CUT", "CREDIT_STRESS", "BANK_FAIL"),
        }.get(kind, ())

    def trace_chain(self, node_id: int, max_depth: int = 6) -> list[dict]:
        """Trace backwards from any event node to its root contributing events."""
        visited: set[int] = set()
        chain: list[CausalNode] = []
        queue: deque[tuple[int, int]] = deque([(node_id, 0)])
        while queue:
            nid, depth = queue.popleft()
            if nid in visited or depth > max_depth:
                continue
            node = self._by_id.get(nid)
            if not node:
                continue
            visited.add(nid)
            chain.append(node)
            for pid in node.parent_ids:
                queue.append((pid, depth + 1))
        chain.sort(key=lambda x: (x.tick, x.node_id))
        return [c.to_dict() for c in chain]

    def recent(self, limit: int = 60) -> list[dict]:
        items = list(self._nodes)[-limit:]
        items.reverse()
        return [n.to_dict() for n in items]


# --- 7. Economy Engine Orchestrator ---

class MacroEconomy:
    """Closed-loop simplified real economy: 5 companies, 4 household cohorts, 3 banks, 1 CB, 1 Gov."""

    def __init__(self) -> None:
        self.companies: dict[str, CompanyFinancials] = {
            "NVDA": CompanyFinancials("NVDA", "Nvidia Corp (Sim)", "Semiconductors", 29600, 35000, 14500, 38500, 8400, 1.0, 24500, 0.03, 84, 0.85, 0.35, 1.25),
            "AAPL": CompanyFinancials("AAPL", "Apple Inc (Sim)", "Consumer Tech", 164000, 94900, 65000, 65100, 97000, 1.0, 15200, 0.44, 78, 0.55, 0.30, 1.35),
            "TSLA": CompanyFinancials("TSLA", "Tesla Inc (Sim)", "EV / Robotics", 121000, 25200, 22400, 33600, 12800, 1.05, 3200, 0.0, 72, 1.05, 0.25, 1.50),
            "JPM": CompanyFinancials("JPM", "JPMorgan Chase (Sim)", "Banking", 316000, 42700, 24800, 98000, 52000, 1.0, 2820, 2.15, 76, -0.35, 0.15, 1.00),
            "LMT": CompanyFinancials("LMT", "Lockheed Martin (Sim)", "Aerospace & Defence", 122000, 17100, 14600, 3200, 19800, 0.98, 240, 2.55, 74, 0.25, 0.45, 0.35),
        }
        self.cohorts: list[HouseholdCohort] = [
            HouseholdCohort("Lower Income", 30.0, 91.5, 32.0, 2.4, 14.0, 0.88, 56.0),
            HouseholdCohort("Middle Income", 42.0, 96.2, 68.0, 14.5, 92.0, 0.72, 66.0),
            HouseholdCohort("Upper-Middle", 20.0, 98.1, 138.0, 52.0, 185.0, 0.54, 74.0),
            HouseholdCohort("High Income", 8.0, 99.0, 385.0, 240.0, 290.0, 0.32, 81.0),
        ]
        self.banks: list[CommercialBank] = [
            CommercialBank("bank_1", "First National Bank", 280000, 215000, 42000, 32000, 82.0, 1.4),
            CommercialBank("bank_2", "Apex Commercial Bank", 195000, 162000, 24000, 20500, 77.0, 1.9),
            CommercialBank("bank_3", "Mercantile Trust", 130000, 108000, 15500, 12800, 74.0, 2.3),
        ]
        self.cb = CentralBank()
        self.gov = GovPolicy()
        self.causal = CausalGraph()

        # Macro state
        self.inflation_pct: float = 2.6
        self.gdp_growth_pct: float = 2.4
        self.nominal_gdp_b: float = 1120.0
        self.unemployment_pct: float = 4.3
        self.ten_year_yield_pct: float = 4.35
        self.credit_spread_bps: float = 118.0
        self.gini: float = 0.41
        self.money_supply_b: float = 605.0
        self.financial_stress: float = 18.0
        self.consumer_confidence: float = 68.0
        self.business_confidence: float = 76.0
        self.recession_prob_pct: float = 12.0
        self.history: deque[dict] = deque(maxlen=160)
        self.news_queue: deque[tuple[int, dict]] = deque(maxlen=40)  # (release_tick, article)
        self.outlet_trust: dict[str, float] = {o["id"]: o["reliability"] for o in NEWS_OUTLETS}
        self._init_company_metrics({
            "NVDA": 140.0, "AAPL": 235.0, "TSLA": 260.0, "JPM": 245.0, "LMT": 515.0,
        })
        self._push_history(0)

    def _init_company_metrics(self, marks: dict[str, float]) -> None:
        for sym, c in self.companies.items():
            px = marks.get(sym, 100.0)
            c.interest_exp_q_m = c.debt_m * (self.cb.policy_rate_pct / 100.0) / 4.0
            ebt = c.revenue_q_m - c.opex_q_m - c.interest_exp_q_m
            c.net_income_q_m = ebt * (1.0 - self.gov.corp_tax_pct / 100.0)
            c.last_eps = c.net_income_q_m / max(c.shares_m, 1.0)
            c.market_cap_m = px * c.shares_m
            ann_eps = max(0.05, c.last_eps * 4.0)
            c.pe_ratio = min(199.0, px / ann_eps)
            c.update_rating()
            if not c.revenue_history:
                c.revenue_history = [round(c.revenue_q_m, 1)]

    def queue_article(self, release_tick: int, outlet_id: str, title: str, body: str, symbol: str, credibility: float, category: str) -> None:
        outlet = next((o for o in NEWS_OUTLETS if o["id"] == outlet_id), NEWS_OUTLETS[0])
        self.news_queue.append((release_tick + outlet["delay_ticks"], {
            "outlet": outlet["name"],
            "handle": outlet["handle"],
            "reliability": outlet["reliability"],
            "style": outlet["style"],
            "title": title,
            "body": body,
            "symbol": symbol,
            "credibility": credibility,
            "category": category,
            "tick": release_tick,
        }))

    def pop_due_articles(self, tick: int) -> list[dict]:
        due, later = [], deque(maxlen=40)
        while self.news_queue:
            rt, art = self.news_queue.popleft()
            if rt <= tick:
                due.append(art)
            else:
                later.append((rt, art))
        self.news_queue = later
        return due

    def apply_bank_shock(self, tick: int, severity: float = 0.35, target_idx: Optional[int] = None) -> list[dict]:
        """Hit depositor confidence & reserves; emits causal nodes."""
        out = []
        targets = [self.banks[target_idx]] if (target_idx is not None and 0 <= target_idx < len(self.banks)) else self.banks
        parent = self.causal.record(tick, "BANK_RUN", "JPM", f"Deposit confidence shock (-{int(severity*60)} pts) hit banking sector.", "danger")
        for b in targets:
            if b.failed:
                continue
            b.confidence = max(5.0, b.confidence - severity * 48.0)
            drain = b.deposits_m * min(0.32, severity * 0.25)
            b.deposits_m = max(0.0, b.deposits_m - drain)
            b.reserves_m -= drain * 0.72
            b.equity_m -= drain * 0.14
            b.default_rate_pct = min(14.0, b.default_rate_pct + severity * 3.8)
            if b.reserves_m < 0 or b.capital_ratio_pct < 3.0:
                b.failed = True
                node = self.causal.record(tick, "BANK_FAIL", "JPM", f"{b.name} failed (cap {b.capital_ratio_pct:.1f}%, conf {b.confidence:.0f}).", "danger", [parent.node_id])
                out.append(node.to_dict())
        return out

    def central_bank_bailout(self, tick: int, amount_m: float = 45000.0) -> dict:
        rescued = []
        for b in self.banks:
            if b.failed or b.capital_ratio_pct < 7.5 or b.confidence < 50:
                b.reserves_m += amount_m * 0.45
                b.equity_m += amount_m * 0.22
                b.emergency_borrowing_m += amount_m * 0.45
                b.confidence = min(82.0, b.confidence + 28.0)
                b.failed = False
                rescued.append(b.name)
        self.cb.qe_balance_b += amount_m / 1000.0
        self.gov.debt_gdp_pct = min(180.0, self.gov.debt_gdp_pct + 2.4)
        node = self.causal.record(tick, "BAILOUT", "JPM", f"Emergency liquidity backstop (${amount_m/1000:.1f}B) stabilized {', '.join(rescued) or 'sector'}.", "warn")
        return node.to_dict()

    def step(self, tick: int, marks: dict[str, float], vix: float, oil_chg_pct: float, spy_chg_pct: float) -> list[dict]:
        """Advance macro economy by 1 tick; quarterly accounting settles every 18 ticks."""
        emitted: list[dict] = []
        if tick % 4 != 0:
            return emitted

        # 1) Inflation responds to oil prices, government spending, policy rate & unemployment.
        oil_push = oil_chg_pct * 0.045
        fiscal_push = (self.gov.spending_idx - 100.0) * 0.032
        rate_drag = (self.cb.policy_rate_pct - 3.5) * 0.14
        tight_labor = max(-1.2, (4.5 - self.unemployment_pct) * 0.22)
        target_inf = max(-1.5, min(14.0, 2.1 + oil_push + fiscal_push + tight_labor - rate_drag))
        self.inflation_pct = round(0.84 * self.inflation_pct + 0.16 * target_inf, 2)

        # 2) Household demand & unemployment
        rate_hit = max(0.0, self.cb.policy_rate_pct - 3.0) * 0.18
        tax_hit = (self.gov.income_tax_pct - 24.0) * 0.10
        ext_boost = (self.gov.external_demand_idx - 100.0) * 0.08
        target_growth = max(-6.5, min(7.5, 2.4 + ext_boost + (self.gov.spending_idx - 100.0) * 0.04 - rate_hit - tax_hit - max(0.0, self.inflation_pct - 3.5) * 0.35 - max(0.0, vix - 26.0) * 0.06))
        self.gdp_growth_pct = round(0.82 * self.gdp_growth_pct + 0.18 * target_growth, 2)
        self.nominal_gdp_b = round(self.nominal_gdp_b * (1.0 + (self.gdp_growth_pct + self.inflation_pct) / 100.0 / 90.0), 1)
        target_unemp = max(2.8, min(18.0, 4.2 + max(-1.0, -self.gdp_growth_pct * 0.85) + max(0.0, (self.cb.policy_rate_pct - 4.5) * 0.25)))
        self.unemployment_pct = round(0.85 * self.unemployment_pct + 0.15 * target_unemp, 2)

        demand_mult = 0.0
        for h in self.cohorts:
            h.employment_pct = max(65.0, min(99.5, 100.0 - self.unemployment_pct * (1.9 if h.name == "Lower Income" else (1.0 if h.name == "Middle Income" else 0.45))))
            h.confidence = max(12.0, min(95.0, 72.0 - max(0.0, self.inflation_pct - 2.5) * 4.2 - max(0.0, self.unemployment_pct - 4.2) * 3.8 + max(-8.0, min(8.0, spy_chg_pct * 0.6))))
            net_inc = h.avg_income_k * (1.0 - self.gov.income_tax_pct / 100.0) * (h.employment_pct / 100.0)
            debt_svc = h.debt_k * (self.cb.policy_rate_pct / 100.0)
            disp = max(5.0, net_inc - debt_svc)
            spend = disp * h.mpc * (0.85 + 0.30 * (h.confidence / 100.0))
            h.savings_k = max(0.0, h.savings_k + (disp - spend) / 60.0)
            demand_mult += (spend / max(h.avg_income_k, 1.0)) * (h.share_pct / 100.0)
        self.consumer_confidence = round(sum(h.confidence * h.share_pct for h in self.cohorts) / 100.0, 1)

        # 3) Banks & systemic stress
        failed_cnt = 0
        for b in self.banks:
            if b.failed:
                failed_cnt += 1
                continue
            target_def = max(0.6, min(12.0, 1.2 + max(0.0, self.unemployment_pct - 4.0) * 0.55 + max(0.0, self.cb.policy_rate_pct - 4.0) * 0.32))
            b.default_rate_pct = 0.8 * b.default_rate_pct + 0.2 * target_def
            loss = b.loans_m * (b.default_rate_pct / 100.0) * 0.015
            nim = b.loans_m * max(0.005, (self.cb.policy_rate_pct - 1.2) / 100.0) * 0.01
            b.equity_m = max(0.0, b.equity_m + nim - loss)
            if b.confidence < 45.0:
                run_amt = b.deposits_m * ((45.0 - b.confidence) / 45.0) * 0.08
                b.deposits_m = max(0.0, b.deposits_m - run_amt)
                b.reserves_m -= run_amt
            b.confidence = max(5.0, min(96.0, b.confidence + (0.6 if b.capital_ratio_pct > 8.5 else -1.5) - failed_cnt * 1.2))
            if b.reserves_m < -5000 or b.capital_ratio_pct < 3.0:
                b.failed = True
                failed_cnt += 1
                n = self.causal.record(tick, "BANK_FAIL", "JPM", f"{b.name} collapsed (cap {b.capital_ratio_pct:.1f}%).", "danger")
                emitted.append({"kind": "BANK_FAIL", "symbol": "JPM", "message": n.summary, "severity": "danger"})

        avg_bank_conf = sum(b.confidence for b in self.banks) / len(self.banks)
        self.credit_spread_bps = round(max(65.0, min(850.0, 95.0 + max(0.0, 80.0 - avg_bank_conf) * 6.5 + failed_cnt * 140.0 + max(0.0, vix - 18.0) * 3.8)), 1)
        self.financial_stress = round(max(5.0, min(100.0, (vix - 12.0) * 1.15 + max(0.0, self.credit_spread_bps - 100.0) * 0.14 + failed_cnt * 24.0)), 1)
        self.recession_prob_pct = round(max(3.0, min(97.0, 12.0 + max(0.0, 2.0 - self.gdp_growth_pct) * 14.0 + max(0.0, self.financial_stress - 30.0) * 0.65 + (12.0 if self.ten_year_yield_pct < self.cb.policy_rate_pct else 0.0))), 1)

        # 4) Central Bank rate decision every 20 ticks
        if tick % 20 == 0:
            delta_r = self.cb.decide(self.inflation_pct, self.unemployment_pct, self.financial_stress)
            if abs(delta_r) >= 0.04:
                n = self.causal.record(tick, "RATE_MOVE", "TLT", f"Central Bank: {self.cb.last_decision}", "warn" if delta_r > 0 else "bull", state_delta={"rate_pct": delta_r})
                emitted.append({"kind": "RATE_MOVE", "symbol": "TLT", "message": self.cb.last_decision, "severity": "warn" if delta_r > 0 else "bull"})
                self.queue_article(tick, "atlas_fin", f"Central Bank Moves Rates to {self.cb.policy_rate_pct:.2f}%", self.cb.last_decision, "TLT", 0.96, "MACRO")

        self.ten_year_yield_pct = round(max(0.5, min(12.0, self.cb.policy_rate_pct * 0.58 + self.inflation_pct * 0.42 + 0.65 - (self.financial_stress / 100.0) * 0.7)), 2)

        # 5) Company income statements & corporate actions
        for sym, c in self.companies.items():
            if c.bankrupt:
                continue
            d_factor = (0.78 + demand_mult * 0.36) * (self.gov.external_demand_idx / 100.0)
            oil_drag = max(0.0, oil_chg_pct) * c.oil_exposure * 0.0025
            reg_drag = (self.gov.regulation_idx - 50.0) * 0.0008
            c.revenue_q_m = max(100.0, c.revenue_q_m * (0.988 + 0.012 * d_factor + (0.004 if self.gdp_growth_pct > 2.5 else -0.004)))
            c.opex_q_m = max(80.0, c.opex_q_m * (1.0 + oil_drag + reg_drag))
            c.interest_exp_q_m = c.debt_m * ((self.cb.policy_rate_pct + self.credit_spread_bps / 100.0) / 100.0) / 4.0
            ebt = c.revenue_q_m - c.opex_q_m - c.interest_exp_q_m
            c.net_income_q_m = ebt * (1.0 - self.gov.corp_tax_pct / 100.0)
            c.cash_m += c.net_income_q_m * 0.10
            c.last_eps = c.net_income_q_m / max(c.shares_m, 1.0)
            px = marks.get(sym, 100.0)
            c.market_cap_m = px * c.shares_m
            c.pe_ratio = min(199.0, max(1.0, px / max(0.05, c.last_eps * 4.0)))
            c.ceo_confidence = max(10.0, min(96.0, 68.0 + (c.net_income_q_m / max(c.revenue_q_m, 1.0)) * 75.0 - self.financial_stress * 0.28))
            c.update_rating()
            if tick % 24 == 0:
                c.revenue_history.append(round(c.revenue_q_m, 1))
                c.revenue_history = c.revenue_history[-16:]
                if c.net_income_q_m < 0 and c.employees > 10000:
                    cuts = max(500, int(c.employees * 0.04))
                    c.employees -= cuts
                    c.opex_q_m *= 0.96
                    n = self.causal.record(tick, "LAYOFF", sym, f"{c.name} cut {cuts:,} jobs after weak margins.", "warn")
                    emitted.append({"kind": "LAYOFF", "symbol": sym, "message": n.summary, "severity": "warn"})
                    self.queue_article(tick, "global_wire", f"{sym} Cuts {cuts:,} Jobs", n.summary, sym, 0.90, "CORP")
            if c.cash_m < 0 and c.debt_m > c.market_cap_m * 1.5:
                c.bankrupt = True
                c.update_rating()
                n = self.causal.record(tick, "BANKRUPTCY", sym, f"{c.name} filed restructuring (cash depleted).", "danger")
                emitted.append({"kind": "BANKRUPTCY", "symbol": sym, "message": n.summary, "severity": "danger"})

        self.business_confidence = round(sum(c.ceo_confidence for c in self.companies.values()) / len(self.companies), 1)
        self.gov.deficit_gdp_pct = round(max(-3.0, min(18.0, 2.8 + (self.gov.spending_idx - 100.0) * 0.11 - (self.gov.corp_tax_pct - 21.0) * 0.08 - (self.gov.income_tax_pct - 24.0) * 0.12 + max(0.0, self.unemployment_pct - 4.5) * 0.55)), 1)
        self.gov.debt_gdp_pct = round(max(10.0, min(220.0, self.gov.debt_gdp_pct + self.gov.deficit_gdp_pct / 45.0)), 1)
        self.money_supply_b = round(sum(b.deposits_m for b in self.banks) / 1000.0 + self.cb.qe_balance_b * 0.5, 1)
        self.gini = round(max(0.24, min(0.68, 0.41 + max(-0.08, min(0.12, spy_chg_pct * 0.0025)) - (self.gov.income_tax_pct - 24.0) * 0.002)), 3)
        self._push_history(tick)
        return emitted

    def _push_history(self, tick: int) -> None:
        self.history.append({
            "t": tick,
            "gdp_growth": self.gdp_growth_pct,
            "inflation": self.inflation_pct,
            "unemployment": self.unemployment_pct,
            "policy_rate": self.cb.policy_rate_pct,
            "stress": self.financial_stress,
            "recession_prob": self.recession_prob_pct,
            "consumer_conf": self.consumer_confidence,
        })

    def indicators(self, vix: float, total_market_cap_m: float, avg_spread_bps: float, herd_idx: float, short_int_pct: float) -> list[dict]:
        """24 transaction-derived macroeconomic & financial indicators."""
        avg_pe = sum(c.pe_ratio for c in self.companies.values() if not c.bankrupt) / max(1, len(self.companies))
        avg_cap = sum(b.capital_ratio_pct for b in self.banks) / max(1, len(self.banks))
        avg_save = sum(h.savings_k * h.share_pct for h in self.cohorts) / 100.0
        fear_greed = max(0, min(100, int(round(75 - max(0, vix - 15) * 1.4 - (self.financial_stress - 20) * 0.35))))
        return [
            {"id": "nominal_gdp", "label": "Nominal GDP", "value": f"${self.nominal_gdp_b:,.1f}B", "group": "Macro", "tone": "neutral"},
            {"id": "gdp_growth", "label": "Real GDP Growth", "value": f"{self.gdp_growth_pct:+.2f}%", "group": "Macro", "tone": "pos" if self.gdp_growth_pct > 1.5 else ("neg" if self.gdp_growth_pct < 0 else "warn")},
            {"id": "cpi", "label": "CPI Inflation", "value": f"{self.inflation_pct:.2f}%", "group": "Macro", "tone": "pos" if 1.5 <= self.inflation_pct <= 2.8 else "warn" if self.inflation_pct < 4.5 else "neg"},
            {"id": "unemp", "label": "Unemployment", "value": f"{self.unemployment_pct:.2f}%", "group": "Macro", "tone": "pos" if self.unemployment_pct < 5 else ("warn" if self.unemployment_pct < 7.5 else "neg")},
            {"id": "rate", "label": "Policy Rate", "value": f"{self.cb.policy_rate_pct:.2f}%", "group": "Policy", "tone": "neutral"},
            {"id": "yield_10y", "label": "10Y Treasury", "value": f"{self.ten_year_yield_pct:.2f}%", "group": "Policy", "tone": "neutral"},
            {"id": "curve", "label": "Yield Curve", "value": f"{(self.ten_year_yield_pct - self.cb.policy_rate_pct)*100:+.0f} bp", "group": "Policy", "tone": "neg" if self.ten_year_yield_pct < self.cb.policy_rate_pct else "pos"},
            {"id": "m2", "label": "Money Supply (M2)", "value": f"${self.money_supply_b:,.1f}B", "group": "Policy", "tone": "neutral"},
            {"id": "debt_gdp", "label": "Gov Debt / GDP", "value": f"{self.gov.debt_gdp_pct:.1f}%", "group": "Policy", "tone": "warn" if self.gov.debt_gdp_pct > 95 else "neutral"},
            {"id": "deficit", "label": "Fiscal Deficit", "value": f"{self.gov.deficit_gdp_pct:+.1f}% GDP", "group": "Policy", "tone": "neg" if self.gov.deficit_gdp_pct > 6 else "neutral"},
            {"id": "credit_spread", "label": "Credit Spread", "value": f"{self.credit_spread_bps:.0f} bp", "group": "Credit", "tone": "pos" if self.credit_spread_bps < 160 else ("warn" if self.credit_spread_bps < 300 else "neg")},
            {"id": "bank_cap", "label": "Bank Capital Ratio", "value": f"{avg_cap:.1f}%", "group": "Credit", "tone": "pos" if avg_cap > 9 else ("warn" if avg_cap > 6 else "neg")},
            {"id": "stress", "label": "Financial Stress", "value": f"{self.financial_stress:.1f}/100", "group": "Credit", "tone": "pos" if self.financial_stress < 30 else ("warn" if self.financial_stress < 55 else "neg")},
            {"id": "recession", "label": "90d Recession Prob", "value": f"{self.recession_prob_pct:.0f}%", "group": "Credit", "tone": "pos" if self.recession_prob_pct < 25 else ("warn" if self.recession_prob_pct < 50 else "neg")},
            {"id": "cons_conf", "label": "Consumer Conf", "value": f"{self.consumer_confidence:.1f}", "group": "Society", "tone": "pos" if self.consumer_confidence > 65 else ("warn" if self.consumer_confidence > 45 else "neg")},
            {"id": "biz_conf", "label": "Business Conf", "value": f"{self.business_confidence:.1f}", "group": "Society", "tone": "pos" if self.business_confidence > 65 else "warn"},
            {"id": "gini", "label": "Gini Inequality", "value": f"{self.gini:.3f}", "group": "Society", "tone": "warn" if self.gini > 0.45 else "neutral"},
            {"id": "savings", "label": "Avg Household Sav", "value": f"${avg_save:,.1f}k", "group": "Society", "tone": "neutral"},
            {"id": "mkt_cap", "label": "Tracked Mkt Cap", "value": f"${total_market_cap_m/1000:,.2f}T", "group": "Markets", "tone": "neutral"},
            {"id": "avg_pe", "label": "Aggregate P/E", "value": f"{avg_pe:.1f}x", "group": "Markets", "tone": "neutral"},
            {"id": "short_int", "label": "Short Interest", "value": f"{short_int_pct:.1f}%", "group": "Markets", "tone": "warn" if short_int_pct > 15 else "neutral"},
            {"id": "liq", "label": "Avg Spread", "value": f"{avg_spread_bps:.1f} bp", "group": "Markets", "tone": "pos" if avg_spread_bps < 40 else "warn"},
            {"id": "herd", "label": "Herd Index", "value": f"{herd_idx:.2f}", "group": "Psych", "tone": "warn" if herd_idx > 0.6 else "neutral"},
            {"id": "fg", "label": "Fear & Greed", "value": f"{fear_greed}/100", "group": "Psych", "tone": "pos" if fear_greed >= 55 else ("neg" if fear_greed < 35 else "warn")},
        ]

    def to_dict(self, vix: float = 16.4, total_market_cap_m: float = 0.0, avg_spread_bps: float = 0.0, herd_idx: float = 0.3, short_int_pct: float = 8.0) -> dict:
        return {
            "companies": [c.to_dict() for c in self.companies.values()],
            "cohorts": [h.to_dict() for h in self.cohorts],
            "banks": [b.to_dict() for b in self.banks],
            "central_bank": self.cb.to_dict(),
            "government": self.gov.to_dict(),
            "outlets": NEWS_OUTLETS,
            "indicators": self.indicators(vix, total_market_cap_m, avg_spread_bps, herd_idx, short_int_pct),
            "history": list(self.history)[-80:],
            "causal_recent": self.causal.recent(60),
        }
