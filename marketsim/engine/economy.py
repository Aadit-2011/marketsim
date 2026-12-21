from __future__ import annotations

import random
from collections import deque
from dataclasses import dataclass, field
from typing import Optional

from .accounting import AccountingJournal
from .valuation import PublicEarningsReport

RATING_SPREAD_BPS: dict[str, float] = {
    "AAA": 50.0, "AA": 80.0, "A": 115.0, "BBB": 175.0,
    "BB": 320.0, "B": 520.0, "CCC": 850.0, "D": 1500.0,
}

# Exact cents per $1M ($1,000,000 * 100 cents).
_CENTS_PER_M = 100_000_000


@dataclass
class CompanyFinancials:
    symbol: str
    name: str
    industry: str
    employees: int
    revenue_q_m: float
    opex_q_m: float
    cash_m: float
    debt_m: float
    inventory_idx: float
    shares_m: float
    dividend_yield_pct: float
    ceo_confidence: float
    rate_exposure: float
    oil_exposure: float
    demand_beta: float
    release_offset: int = 0
    utilization: float = 0.84
    debt_coupon_pct: float = 4.2
    last_eps: float = 0.0
    net_income_q_m: float = 0.0
    interest_exp_q_m: float = 0.0
    market_cap_m: float = 0.0
    pe_ratio: float = 0.0
    credit_rating: str = "A"
    bankrupt: bool = False
    rev_prev_q_m: float = 0.0
    revenue_history: list[float] = field(default_factory=list)
    low_util_quarters: int = 0
    lender_bank_id: str = "bank_1"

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
            "debt_coupon_pct": round(self.debt_coupon_pct, 2),
            "utilization": round(self.utilization * 100.0, 1),
            "inventory_idx": round(self.inventory_idx, 2),
            "shares_m": round(self.shares_m, 1),
            "market_cap_m": round(self.market_cap_m, 1),
            "eps": round(self.last_eps, 2),
            "pe_ratio": round(self.pe_ratio, 1),
            "dividend_yield_pct": round(self.dividend_yield_pct, 2),
            "ceo_confidence": round(self.ceo_confidence, 1),
            "credit_rating": self.credit_rating,
            "bankrupt": self.bankrupt,
            "lender_bank_id": self.lender_bank_id,
            "revenue_history": [round(x, 1) for x in self.revenue_history[-16:]],
        }


@dataclass
class HouseholdCohort:
    cohort_id: str
    name: str
    share_pct: float
    employment_pct: float
    avg_income_k: float
    savings_k: float
    debt_k: float
    mpc: float
    confidence: float
    floating_debt_share: float = 0.30

    def to_dict(self) -> dict:
        return {
            "cohort_id": self.cohort_id,
            "name": self.name,
            "share_pct": self.share_pct,
            "employment_pct": round(self.employment_pct, 1),
            "avg_income_k": round(self.avg_income_k, 1),
            "savings_k": round(self.savings_k, 1),
            "debt_k": round(self.debt_k, 1),
            "mpc": round(self.mpc, 2),
            "confidence": round(self.confidence, 1),
            "floating_debt_share": round(self.floating_debt_share * 100.0, 0),
        }


@dataclass
class CommercialBank:
    bank_id: str
    name: str
    deposits_m: float
    loans_m: float
    reserves_m: float
    equity_m: float
    confidence: float
    default_rate_pct: float
    bond_holdings_m: float = 48000.0      # Long-duration TLT portfolio
    bond_duration_yrs: float = 11.5       # SVB-style rate exposure!
    mtm_bond_loss_m: float = 0.0
    uninsured_share: float = 0.42
    failed: bool = False
    emergency_borrowing_m: float = 0.0

    @property
    def capital_ratio_pct(self) -> float:
        adj_eq = self.equity_m - max(0.0, self.mtm_bond_loss_m)
        return (adj_eq / max(self.loans_m + self.reserves_m + self.bond_holdings_m * 0.2, 1.0)) * 100.0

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
            "bond_holdings_m": round(self.bond_holdings_m, 1),
            "mtm_bond_loss_m": round(self.mtm_bond_loss_m, 1),
            "capital_ratio_pct": round(self.capital_ratio_pct, 2),
            "reserve_ratio_pct": round(self.reserve_ratio_pct, 2),
            "confidence": round(self.confidence, 1),
            "default_rate_pct": round(self.default_rate_pct, 2),
            "emergency_borrowing_m": round(self.emergency_borrowing_m, 1),
            "failed": self.failed,
        }


@dataclass
class CentralBank:
    policy_rate_pct: float = 4.25
    target_inflation_pct: float = 2.0
    qe_balance_b: float = 120.0
    regime: str = "TAYLOR_RULE"
    last_decision: str = "Holding rates steady at 4.25%."

    def decide(self, inflation_pct: float, unemployment_pct: float, bank_stress: float) -> float:
        prev = self.policy_rate_pct
        if self.regime == "FIXED":
            self.last_decision = f"Fixed mandate: holding at {prev:.2f}%."
            return 0.0
        nat_unemp = 4.2
        if self.regime == "TAYLOR_RULE":
            target = (2.0 + inflation_pct) + 0.5 * (inflation_pct - self.target_inflation_pct) - 0.8 * (unemployment_pct - nat_unemp)
        elif self.regime == "INFLATION_HAWK":
            target = 2.2 + inflation_pct + 1.1 * (inflation_pct - self.target_inflation_pct)
        else:
            target = 1.6 + inflation_pct * 0.7 - 1.3 * (unemployment_pct - nat_unemp)
        if bank_stress > 55.0:
            target -= min(2.0, (bank_stress - 55.0) * 0.04)
        target = max(0.0, min(14.0, target))
        step = max(-0.50, min(0.50, (target - prev) * 0.25))
        self.policy_rate_pct = round(max(0.0, min(14.0, prev + step)), 2)
        if abs(step) >= 0.04:
            self.last_decision = f"{'Hiked' if step > 0 else 'Cut'} {abs(step)*100:.0f} bps to {self.policy_rate_pct:.2f}% (CPI {inflation_pct:.1f}%, Unemp {unemployment_pct:.1f}%)."
        else:
            self.last_decision = f"Held at {self.policy_rate_pct:.2f}% (CPI {inflation_pct:.1f}%, Unemp {unemployment_pct:.1f}%)."
        return round(self.policy_rate_pct - prev, 2)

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
    spending_idx: float = 100.0
    regulation_idx: float = 50.0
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


NEWS_OUTLETS: list[dict] = [
    {"id": "atlas_fin", "name": "Atlas Financial", "handle": "@atlas_financial", "reliability": 0.95, "delay_ticks": 1, "style": "factual"},
    {"id": "the_ledger", "name": "The Ledger", "handle": "@the_ledger", "reliability": 0.92, "delay_ticks": 3, "style": "analytical"},
    {"id": "global_wire", "name": "Global Wire", "handle": "@global_wire", "reliability": 0.85, "delay_ticks": 0, "style": "breaking"},
    {"id": "market_pulse", "name": "Market Pulse", "handle": "@market_pulse", "reliability": 0.55, "delay_ticks": 0, "style": "emotional"},
    {"id": "insider_daily", "name": "Insider Daily", "handle": "@insider_daily", "reliability": 0.35, "delay_ticks": 0, "style": "rumor"},
]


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
    source: str = "system"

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
            "source": self.source,
        }


class CausalGraph:
    """Transaction-linked DAG storing exact parent_ids and state deltas."""

    def __init__(self, maxlen: int = 320) -> None:
        self._nodes: deque[CausalNode] = deque(maxlen=maxlen)
        self._by_id: dict[int, CausalNode] = {}
        self._next_id = 1
        self._last_by_kind: dict[str, int] = {}

    def record(
        self, tick: int, kind: str, symbol: str, summary: str, severity: str = "info",
        parent_ids: Optional[list[int]] = None, state_delta: Optional[dict[str, float]] = None,
        source: str = "system",
    ) -> CausalNode:
        parents = [int(p) for p in (parent_ids or []) if int(p) in self._by_id]
        if not parents:
            for pk in self._fallback_parents(kind):
                pid = self._last_by_kind.get(pk)
                if pid is not None and pid not in parents:
                    parents.append(pid)
        node = CausalNode(
            node_id=self._next_id, tick=tick, kind=kind, symbol=symbol,
            summary=summary[:180], severity=severity,
            parent_ids=parents[:4], state_delta=dict(state_delta or {}), source=source,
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
    def _fallback_parents(kind: str) -> tuple[str, ...]:
        return {
            "LAYOFF": ("EARNINGS", "SHOCK", "RATE_MOVE"),
            "BANK_RUN": ("SHOCK", "RUMOR", "RATE_MOVE"),
            "BANK_FAIL": ("BANK_RUN", "FIRE_SALE", "BANKRUPTCY"),
            "FIRE_SALE": ("BANK_RUN", "RATE_MOVE"),
            "RATE_MOVE": ("SHOCK", "BANK_RUN", "CALENDAR"),
            "BAILOUT": ("BANK_FAIL", "BANK_RUN"),
            "LIQUIDATION": ("HALT", "SHOCK", "FIRE_SALE", "BANKRUPTCY"),
            "HALT": ("SHOCK", "LIQUIDATION", "BANK_RUN"),
            "BANKRUPTCY": ("LAYOFF", "RATE_MOVE", "BANK_FAIL"),
        }.get(kind, ())

    def get(self, node_id: int) -> Optional[CausalNode]:
        return self._by_id.get(node_id)

    def trace_chain(self, node_id: int, max_depth: int = 7) -> list[dict]:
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


class MacroEconomy:
    """Closed-loop real economy backed by an exact SFC double-entry AccountingJournal."""

    def __init__(self) -> None:
        self.journal = AccountingJournal()
        self.companies: dict[str, CompanyFinancials] = {
            "NVDA": CompanyFinancials("NVDA", "Nvidia Corp (Sim)", "Semiconductors", 29600, 35000, 22400, 38500, 8400, 1.0, 24500, 0.03, 84, 0.85, 0.35, 1.25, release_offset=8, debt_coupon_pct=4.1, lender_bank_id="bank_1"),
            "AAPL": CompanyFinancials("AAPL", "Apple Inc (Sim)", "Consumer Tech", 164000, 94900, 69500, 65100, 97000, 1.0, 15200, 0.44, 78, 0.55, 0.30, 1.35, release_offset=20, debt_coupon_pct=3.8, lender_bank_id="bank_1"),
            "TSLA": CompanyFinancials("TSLA", "Tesla Inc (Sim)", "EV / Robotics", 121000, 25200, 22100, 33600, 12800, 1.05, 3200, 0.0, 72, 1.05, 0.25, 1.50, release_offset=32, debt_coupon_pct=4.8, lender_bank_id="bank_2"),
            "JPM": CompanyFinancials("JPM", "JPMorgan Chase (Sim)", "Banking", 316000, 42700, 29400, 98000, 52000, 1.0, 2820, 2.15, 76, -0.35, 0.15, 1.00, release_offset=44, debt_coupon_pct=4.4, lender_bank_id="bank_3"),
            "LMT": CompanyFinancials("LMT", "Lockheed Martin (Sim)", "Aerospace & Defence", 122000, 17100, 14900, 3200, 19800, 0.98, 240, 2.55, 74, 0.25, 0.45, 0.35, release_offset=56, debt_coupon_pct=4.3, lender_bank_id="bank_2"),
        }
        self.cohorts: list[HouseholdCohort] = [
            HouseholdCohort("lower", "Lower Income", 30.0, 91.5, 32.0, 2.4, 14.0, 0.88, 56.0, 0.45),
            HouseholdCohort("middle", "Middle Income", 42.0, 96.2, 68.0, 14.5, 92.0, 0.72, 66.0, 0.32),
            HouseholdCohort("upper", "Upper-Middle", 20.0, 98.1, 138.0, 52.0, 185.0, 0.54, 74.0, 0.25),
            HouseholdCohort("high", "High Income", 8.0, 99.0, 385.0, 240.0, 290.0, 0.32, 81.0, 0.20),
        ]
        # Exact t=0 balance sheets: loans + reserves + bonds == deposits + equity.
        self.banks: list[CommercialBank] = [
            CommercialBank("bank_1", "First National Bank", 279000.0, 215000.0, 42000.0, 32000.0, 82.0, 1.4, 54000.0, 9.5, 0.0, 0.36),
            CommercialBank("bank_2", "Apex Commercial Bank", 233500.0, 162000.0, 24000.0, 20500.0, 77.0, 1.9, 68000.0, 14.5, 0.0, 0.58),
            CommercialBank("bank_3", "Mercantile Trust", 141700.0, 108000.0, 15500.0, 12800.0, 74.0, 2.3, 31000.0, 8.0, 0.0, 0.40),
        ]
        self.cb = CentralBank()
        self.gov = GovPolicy()
        self.causal = CausalGraph()

        self.inflation_pct: float = 2.6
        self.gdp_growth_pct: float = 2.4
        self.nominal_gdp_b: float = 1120.0
        self.unemployment_pct: float = 4.3
        self.base_yield_10y_pct: float = 4.35
        self.ten_year_yield_pct: float = 4.35
        self.credit_spread_bps: float = 118.0
        self.gini: float = 0.41
        self.money_supply_b: float = 605.0
        self.financial_stress: float = 18.0
        self.consumer_confidence: float = 68.0
        self.business_confidence: float = 76.0
        self.recession_prob_pct: float = 12.0
        self.history: deque[dict] = deque(maxlen=160)
        self.news_queue: deque[tuple[int, dict]] = deque(maxlen=40)
        self.outlet_trust: dict[str, float] = {o["id"]: o["reliability"] for o in NEWS_OUTLETS}
        self._pending_claims: deque[dict] = deque(maxlen=80)
        self.public_reports: dict[str, PublicEarningsReport] = {}
        self.quarter_counter = 1
        self._init_company_metrics({"NVDA": 140.0, "AAPL": 235.0, "TSLA": 260.0, "JPM": 245.0, "LMT": 515.0})
        self._push_history(0)

    def _init_company_metrics(self, marks: dict[str, float]) -> None:
        for sym, c in self.companies.items():
            px = marks.get(sym, 100.0)
            c.rev_prev_q_m = c.revenue_q_m * 0.96
            c.interest_exp_q_m = c.debt_m * (c.debt_coupon_pct / 100.0) / 4.0
            ebt = c.revenue_q_m - c.opex_q_m - c.interest_exp_q_m
            c.net_income_q_m = ebt * (1.0 - self.gov.corp_tax_pct / 100.0)
            c.last_eps = c.net_income_q_m / max(c.shares_m, 1.0)
            c.market_cap_m = px * c.shares_m
            c.pe_ratio = min(199.0, px / max(0.05, c.last_eps * 4.0))
            c.update_rating()
            if not c.revenue_history:
                c.revenue_history = [round(c.revenue_q_m, 1)]
            self.public_reports[sym] = self._snapshot_report(c, tick=0)

    def _snapshot_report(self, c: CompanyFinancials, tick: int) -> PublicEarningsReport:
        growth = (c.revenue_q_m - c.rev_prev_q_m) / max(c.rev_prev_q_m, 1.0)
        return PublicEarningsReport(
            symbol=c.symbol, quarter=self.quarter_counter, release_tick=tick,
            eps_q=c.last_eps, revenue_q_m=c.revenue_q_m, net_income_q_m=c.net_income_q_m,
            debt_m=c.debt_m, cash_m=c.cash_m, credit_rating=c.credit_rating,
            rev_growth_yoy=max(-0.5, min(0.8, growth * 4.0)),
            dividend_yield_pct=c.dividend_yield_pct, bankrupt=c.bankrupt,
        )

    def queue_article(self, release_tick: int, outlet_id: str, title: str, body: str, symbol: str, credibility: float, category: str, stance: str = "NEWS", price_at_pub: float = 0.0) -> None:
        outlet = next((o for o in NEWS_OUTLETS if o["id"] == outlet_id), NEWS_OUTLETS[0])
        if stance in {"BULL", "BEAR"} and price_at_pub > 0:
            self._pending_claims.append({
                "outlet_id": outlet["id"], "symbol": symbol, "stance": stance,
                "tick": release_tick, "price": price_at_pub,
            })
        self.news_queue.append((release_tick + outlet["delay_ticks"], {
            "outlet_id": outlet["id"],
            "outlet": outlet["name"],
            "handle": outlet["handle"],
            "reliability": round(self.outlet_trust.get(outlet["id"], outlet["reliability"]), 2),
            "style": outlet["style"],
            "title": title, "body": body, "symbol": symbol,
            "credibility": credibility, "category": category, "tick": release_tick,
        }))

    def score_due_claims(self, tick: int, marks: dict[str, float]) -> None:
        """Score past outlet directional claims to evolve real per-outlet trust scores."""
        still_pending: deque[dict] = deque(maxlen=80)
        while self._pending_claims:
            cl = self._pending_claims.popleft()
            if tick - cl["tick"] < 20:
                still_pending.append(cl)
                continue
            cur = marks.get(cl["symbol"])
            if cur and cl["price"] > 0:
                ret = (cur - cl["price"]) / cl["price"]
                hit = 1.0 if (cl["stance"] == "BULL" and ret > 0.004) or (cl["stance"] == "BEAR" and ret < -0.004) else 0.0
                prev = self.outlet_trust.get(cl["outlet_id"], 0.6)
                self.outlet_trust[cl["outlet_id"]] = round(max(0.10, min(0.99, 0.85 * prev + 0.15 * hit)), 3)
        self._pending_claims = still_pending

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

    def apply_bank_shock(self, tick: int, severity: float = 0.35, target_idx: Optional[int] = None, parent_id: Optional[int] = None) -> list[dict]:
        out = []
        sev = max(0.05, min(0.85, float(severity)))
        targets = [self.banks[target_idx]] if (target_idx is not None and 0 <= target_idx < len(self.banks)) else self.banks
        parent = self.causal.record(tick, "BANK_RUN", "JPM", f"Deposit confidence shock (-{int(sev*60)} pts) hit banking sector.", "danger", [parent_id] if parent_id else None)
        for b in targets:
            b.confidence = max(5.0, b.confidence - sev * 48.0)
            drain = b.deposits_m * min(0.32, sev * 0.25)
            # Balance-sheet conserving deposit outflow: -Deposits == -Reserves.
            b.deposits_m = max(0.0, b.deposits_m - drain)
            b.reserves_m -= drain
            b.default_rate_pct = min(16.0, b.default_rate_pct + sev * 3.2)
            safe_bank = max(self.banks, key=lambda x: x.confidence)
            if safe_bank.bank_id != b.bank_id and drain > 0:
                self.journal.record_deposit_flight(tick, b.bank_id, safe_bank.bank_id, int(drain * _CENTS_PER_M), parent.node_id)
            if (b.reserves_m < -5000.0 or b.capital_ratio_pct < 3.0) and not b.failed:
                b.failed = True
                node = self.causal.record(tick, "BANK_FAIL", "JPM", f"{b.name} failed (cap {b.capital_ratio_pct:.1f}%, conf {b.confidence:.0f}).", "danger", [parent.node_id])
                out.append(node.to_dict())
        return out

    def central_bank_bailout(self, tick: int, amount_m: float = 45000.0, parent_id: Optional[int] = None) -> dict:
        amt = max(1000.0, min(500_000.0, float(amount_m)))
        needy = [b for b in self.banks if b.failed or b.capital_ratio_pct < 8.5 or b.confidence < 60.0]
        if not needy:
            needy = list(self.banks)
        # Split bailout budget across needy banks so total injected == amt exactly.
        per_bank = amt / len(needy)
        rescued = []
        for b in needy:
            b.reserves_m += per_bank
            b.emergency_borrowing_m += per_bank
            # Recapitalize weak equity modestly if insolvent, keeping accounting balanced.
            if b.capital_ratio_pct < 6.0:
                recap = per_bank * 0.25
                b.equity_m += recap
                self.journal.post(tick, "RECAP", "gov:tga", f"bank:{b.bank_id}:equity", int(recap * _CENTS_PER_M), parent_id, "equity recap")
            b.confidence = min(84.0, b.confidence + 28.0)
            b.failed = False
            self.journal.record_qe_purchase(tick, b.bank_id, int(per_bank * _CENTS_PER_M), parent_id)
            rescued.append(b.name)
        self.cb.qe_balance_b = round(self.cb.qe_balance_b + amt / 1000.0, 1)
        self.gov.debt_gdp_pct = round(min(220.0, self.gov.debt_gdp_pct + (amt / max(self.nominal_gdp_b * 1000.0, 1.0)) * 100.0), 1)
        node = self.causal.record(tick, "BAILOUT", "JPM", f"Emergency liquidity backstop (${amt/1000:.1f}B) split across {', '.join(rescued)}.", "warn", [parent_id] if parent_id else None)
        return node.to_dict()

    def bank_network_edges(self) -> list[dict]:
        """Real lender/borrower/policy exposure edges for financial contagion graph."""
        edges = []
        for sym, c in self.companies.items():
            bk = next((b for b in self.banks if b.bank_id == c.lender_bank_id), self.banks[0])
            edges.append({"source": bk.bank_id, "target": sym, "weight_b": round(c.debt_m / 1000.0, 1), "kind": "loan", "stress": c.credit_rating in {"BB", "B", "CCC", "D"} or bk.failed})
        for h in self.cohorts:
            edges.append({"source": "bank_1", "target": f"hh_{h.cohort_id}", "weight_b": round(h.debt_k * h.share_pct * 0.02, 1), "kind": "mortgage", "stress": self.unemployment_pct > 7.5})
        for b in self.banks:
            edges.append({"source": "cb", "target": b.bank_id, "weight_b": round(b.reserves_m / 1000.0, 1), "kind": "reserves", "stress": b.reserve_ratio_pct < 8.0 or b.failed})
            edges.append({"source": "gov", "target": b.bank_id, "weight_b": round(b.bond_holdings_m / 1000.0, 1), "kind": "bonds", "stress": b.mtm_bond_loss_m > b.equity_m * 0.35})
        return edges

    def _compute_gini(self) -> float:
        """Compute discrete Gini coefficient across the 4 household income/wealth cohorts."""
        pts = sorted((h.avg_income_k + h.savings_k * 0.04, h.share_pct / 100.0) for h in self.cohorts)
        total_w = sum(val * w for val, w in pts)
        if total_w <= 0:
            return 0.40
        cum_pop, cum_w, area = 0.0, 0.0, 0.0
        for val, w in pts:
            next_pop = cum_pop + w
            next_w = cum_w + (val * w) / total_w
            area += 0.5 * (cum_w + next_w) * (next_pop - cum_pop)
            cum_pop, cum_w = next_pop, next_w
        return round(max(0.15, min(0.85, 1.0 - 2.0 * area)), 3)

    def step(
        self, tick: int, marks: dict[str, float], vix: float, oil_chg_pct: float,
        spy_chg_pct: float, rng: Optional[random.Random] = None,
    ) -> tuple[list[dict], list[dict]]:
        """Advance closed-loop economy. Returns (events_to_emit, lob_actions)."""
        emitted: list[dict] = []
        lob_actions: list[dict] = []
        self.score_due_claims(tick, marks)
        if tick % 4 != 0:
            return emitted, lob_actions

        g_noise = rng.gauss(0.0, 0.22) if rng else 0.0
        cpi_noise = rng.gauss(0.0, 0.14) if rng else 0.0
        u_noise = rng.gauss(0.0, 0.10) if rng else 0.0

        # 1) Inflation (with realistic persistence so 1970s/2022 inflation doesn't evaporate in 20 ticks)
        oil_push = oil_chg_pct * 0.055
        fiscal_push = (self.gov.spending_idx - 100.0) * 0.032
        rate_drag = (self.cb.policy_rate_pct - 3.5) * 0.12
        tight_labor = max(-1.2, (4.5 - self.unemployment_pct) * 0.22)
        target_inf = max(-1.5, min(14.0, 2.2 + oil_push + fiscal_push + tight_labor - rate_drag + cpi_noise))
        self.inflation_pct = round(max(-2.0, min(15.0, 0.92 * self.inflation_pct + 0.08 * target_inf)), 2)

        # 2) Household demand & unemployment (with exact $M -> cents SFC flows)
        rate_hit = max(0.0, self.cb.policy_rate_pct - 3.0) * 0.18
        tax_hit = (self.gov.income_tax_pct - 24.0) * 0.10
        reg_hit = (self.gov.regulation_idx - 50.0) * 0.015
        ext_boost = (self.gov.external_demand_idx - 100.0) * 0.08
        target_growth = max(-6.5, min(7.5, 2.4 + ext_boost + (self.gov.spending_idx - 100.0) * 0.04 - rate_hit - tax_hit - reg_hit - max(0.0, self.inflation_pct - 3.5) * 0.35 - max(0.0, vix - 28.0) * 0.05 + g_noise))
        self.gdp_growth_pct = round(0.84 * self.gdp_growth_pct + 0.16 * target_growth, 2)
        self.nominal_gdp_b = round(self.nominal_gdp_b * (1.0 + (self.gdp_growth_pct + self.inflation_pct) / 100.0 / 90.0), 1)
        target_unemp = max(2.8, min(18.0, 4.2 + max(-1.0, -self.gdp_growth_pct * 0.85) + max(0.0, (self.cb.policy_rate_pct - 4.5) * 0.25) + max(0.0, (self.gov.regulation_idx - 50.0) * 0.02) + u_noise))
        self.unemployment_pct = round(0.86 * self.unemployment_pct + 0.14 * target_unemp, 2)

        demand_mult = 0.0
        for h in self.cohorts:
            h.employment_pct = max(65.0, min(99.5, 100.0 - self.unemployment_pct * (1.9 if h.cohort_id == "lower" else (1.0 if h.cohort_id == "middle" else 0.45))))
            h.confidence = max(12.0, min(95.0, 72.0 - max(0.0, self.inflation_pct - 2.5) * 4.2 - max(0.0, self.unemployment_pct - 4.2) * 3.8 + max(-8.0, min(8.0, spy_chg_pct * 0.5))))
            net_inc = h.avg_income_k * (1.0 - self.gov.income_tax_pct / 100.0) * (h.employment_pct / 100.0)
            eff_rate = 0.042 * (1.0 - h.floating_debt_share) + (self.cb.policy_rate_pct / 100.0) * h.floating_debt_share
            disp = max(5.0, net_inc - h.debt_k * eff_rate)
            spend = disp * h.mpc * (0.85 + 0.30 * (h.confidence / 100.0))
            h.savings_k = max(0.0, h.savings_k + (disp - spend) / 60.0)
            demand_mult += (spend / max(h.avg_income_k, 1.0)) * (h.share_pct / 100.0)
            # Scaled balanced SFC income tax & fiscal transfer flows ($M -> exact cents).
            tax_m = max(0.1, h.avg_income_k * h.share_pct * self.gov.income_tax_pct * 0.00025)
            xfer_m = max(0.1, self.gov.spending_idx * h.share_pct * 0.0042)
            self.journal.record_tax(tick, f"hh:{h.cohort_id}:deposit", int(tax_m * _CENTS_PER_M), "income tax")
            self.journal.record_gov_spending(tick, f"hh:{h.cohort_id}:deposit", int(xfer_m * _CENTS_PER_M), "fiscal transfer")
        self.consumer_confidence = round(sum(h.confidence * h.share_pct for h in self.cohorts) / 100.0, 1)

        # 3) Signed Mark-to-market Bank Bond Books (losses when yields rise, gains when yields fall!)
        yield_delta_pp = self.ten_year_yield_pct - self.base_yield_10y_pct
        failed_cnt = 0
        for b in self.banks:
            b.mtm_bond_loss_m = round(b.bond_holdings_m * (yield_delta_pp / 100.0) * b.bond_duration_yrs, 1)
            if b.failed:
                failed_cnt += 1
                continue
            target_def = max(0.6, min(12.0, 1.2 + max(0.0, self.unemployment_pct - 4.0) * 0.55 + max(0.0, self.cb.policy_rate_pct - 4.0) * 0.32))
            b.default_rate_pct = 0.85 * b.default_rate_pct + 0.15 * target_def
            loss = b.loans_m * (b.default_rate_pct / 100.0) * 0.008
            nim = b.loans_m * max(0.005, (self.cb.policy_rate_pct - 1.2) / 100.0) * 0.006
            b.equity_m = max(0.0, b.equity_m + nim - loss)
            # Slow organic deposit growth with economy / rates.
            b.deposits_m = max(1000.0, b.deposits_m * (1.0 + (self.gdp_growth_pct - 1.0) / 100.0 / 120.0))
            if loss > 10:
                borrowers = [sym for sym, c in self.companies.items() if c.lender_bank_id == b.bank_id] or ["AAPL"]
                per_loss = int((loss / len(borrowers)) * _CENTS_PER_M)
                for bsym in borrowers:
                    self.journal.record_loan_default(tick, b.bank_id, f"firm:{bsym}", per_loss)
            if b.confidence < 48.0:
                run_frac = ((48.0 - b.confidence) / 48.0) * 0.07 * (0.6 + b.uninsured_share)
                run_amt = b.deposits_m * run_frac
                b.deposits_m = max(0.0, b.deposits_m - run_amt)
                b.reserves_m -= run_amt
                if b.reserve_ratio_pct < 8.0 and b.bond_holdings_m > 5000:
                    lob_actions.append({"symbol": "TLT", "side": "SELL", "qty": 65, "tag": "FIRE_SALE"})
                    b.bond_holdings_m = max(0.0, b.bond_holdings_m - 1800.0)
                    b.reserves_m += 1650.0
                    n_fs = self.causal.record(tick, "FIRE_SALE", "TLT", f"{b.name} fire-sold TLT bonds to raise cash reserves.", "warn")
                    emitted.append({"kind": "FIRE_SALE", "symbol": "TLT", "message": n_fs.summary, "severity": "warn"})
            mtm_pen = max(0.0, (max(0.0, b.mtm_bond_loss_m) / max(b.equity_m, 1.0)) * 2.4)
            b.confidence = max(5.0, min(96.0, b.confidence + (0.45 if b.capital_ratio_pct > 8.5 else -1.6) - mtm_pen - failed_cnt * 1.1))
            if b.reserves_m < -5000 or b.capital_ratio_pct < 3.0:
                b.failed = True
                failed_cnt += 1
                n = self.causal.record(tick, "BANK_FAIL", "JPM", f"{b.name} collapsed (cap {b.capital_ratio_pct:.1f}%, MTM loss ${b.mtm_bond_loss_m/1000:.1f}B).", "danger")
                emitted.append({"kind": "BANK_FAIL", "symbol": "JPM", "message": n.summary, "severity": "danger"})

        avg_bank_conf = sum(b.confidence for b in self.banks) / len(self.banks)
        self.credit_spread_bps = round(max(65.0, min(850.0, 95.0 + max(0.0, 80.0 - avg_bank_conf) * 6.5 + failed_cnt * 140.0 + max(0.0, vix - 18.0) * 3.0)), 1)
        self.financial_stress = round(max(5.0, min(100.0, (vix - 12.0) * 1.05 + max(0.0, self.credit_spread_bps - 100.0) * 0.12 + failed_cnt * 22.0)), 1)
        self.recession_prob_pct = round(max(3.0, min(97.0, 12.0 + max(0.0, 2.0 - self.gdp_growth_pct) * 14.0 + max(0.0, self.financial_stress - 30.0) * 0.65 + (12.0 if self.ten_year_yield_pct < self.cb.policy_rate_pct else 0.0))), 1)

        # 4) Central Bank decision + real QE TLT bid on the exchange
        if tick % 20 == 0:
            delta_r = self.cb.decide(self.inflation_pct, self.unemployment_pct, self.financial_stress)
            if abs(delta_r) >= 0.04:
                n = self.causal.record(tick, "RATE_MOVE", "TLT", f"Central Bank: {self.cb.last_decision}", "warn" if delta_r > 0 else "bull", state_delta={"rate_pct": delta_r})
                emitted.append({"kind": "RATE_MOVE", "symbol": "TLT", "message": self.cb.last_decision, "severity": "warn" if delta_r > 0 else "bull"})
                self.queue_article(tick, "atlas_fin", f"CB Moves Rates to {self.cb.policy_rate_pct:.2f}%", self.cb.last_decision, "TLT", 0.96, "MACRO", "BEAR" if delta_r > 0 else "BULL", marks.get("TLT", 92.0))
                if delta_r < -0.20 and self.financial_stress > 40:
                    lob_actions.append({"symbol": "TLT", "side": "BUY", "qty": 45, "tag": "CB_QE"})

        target_10y = max(0.5, min(12.0, self.cb.policy_rate_pct * 0.58 + self.inflation_pct * 0.42 + 0.65 - (self.financial_stress / 100.0) * 0.5))
        self.ten_year_yield_pct = round(0.90 * self.ten_year_yield_pct + 0.10 * target_10y, 2)

        # 5) Firms: calibrated demand, rating-tiered debt coupons, realistic cash accrual & multi-cohort payroll
        for sym, c in self.companies.items():
            if c.bankrupt:
                continue
            d_factor = (0.89 + demand_mult * 0.22) * (self.gov.external_demand_idx / 100.0)
            c.utilization = max(0.55, min(1.0, 0.84 * d_factor))
            oil_drag = max(0.0, oil_chg_pct) * c.oil_exposure * 0.0020
            reg_drag = (self.gov.regulation_idx - 50.0) * 0.0004
            c.revenue_q_m = max(500.0, c.revenue_q_m * (0.996 + 0.004 * d_factor + (0.0015 if self.gdp_growth_pct > 2.2 else -0.0015)))
            c.opex_q_m = max(350.0, c.opex_q_m * (1.0 + oil_drag + reg_drag))
            # Rating-tiered debt refinancing spread (AAA pays far less than CCC!).
            firm_spread_pct = RATING_SPREAD_BPS.get(c.credit_rating, 175.0) / 100.0
            c.debt_coupon_pct = 0.92 * c.debt_coupon_pct + 0.08 * (self.cb.policy_rate_pct + firm_spread_pct)
            c.interest_exp_q_m = c.debt_m * (c.debt_coupon_pct / 100.0) / 4.0
            ebt = c.revenue_q_m - c.opex_q_m - c.interest_exp_q_m
            corp_tax = max(0.0, ebt * (self.gov.corp_tax_pct / 100.0))
            c.net_income_q_m = ebt - corp_tax
            # Accrue ~1/16 of quarterly net income per 4-tick step (~100% per 64-tick quarter) minus dividend payout!
            div_drain_m = (c.market_cap_m * (c.dividend_yield_pct / 100.0)) / 64.0
            c.cash_m += (c.net_income_q_m / 16.0) - div_drain_m
            c.last_eps = c.net_income_q_m / max(c.shares_m, 1.0)
            px = marks.get(sym, 100.0)
            c.market_cap_m = px * c.shares_m
            c.pe_ratio = min(199.0, max(1.0, px / max(0.05, c.last_eps * 4.0)))
            c.ceo_confidence = max(10.0, min(96.0, 68.0 + (c.net_income_q_m / max(c.revenue_q_m, 1.0)) * 75.0 - self.financial_stress * 0.25))
            c.update_rating()

            # Balanced SFC wage + consumption distributed across ALL 4 household cohorts by population share.
            for h in self.cohorts:
                w_share = h.share_pct / 100.0
                self.journal.record_wage(tick, sym, h.cohort_id, int(c.opex_q_m * 0.01 * w_share * _CENTS_PER_M))
                self.journal.record_consumption(tick, h.cohort_id, sym, int(c.revenue_q_m * 0.01 * w_share * _CENTS_PER_M))
            if corp_tax > 1:
                self.journal.record_tax(tick, f"firm:{sym}:deposit", int(corp_tax * 0.01 * _CENTS_PER_M), f"{sym} corp tax")

            if tick % 64 == c.release_offset:
                self.quarter_counter += 1
                rep = self._snapshot_report(c, tick)
                self.public_reports[sym] = rep
                c.rev_prev_q_m = c.revenue_q_m
                c.revenue_history.append(round(c.revenue_q_m, 1))
                c.revenue_history = c.revenue_history[-16:]
                st_word = "BULL" if rep.rev_growth_yoy > 0.02 and rep.eps_q > 0 else "BEAR"
                self.queue_article(tick, "the_ledger", f"{sym} Q{rep.quarter} Released", f"EPS ${rep.eps_q:.2f} | Rev ${rep.revenue_q_m:,.0f}M ({rep.rev_growth_yoy*100:+.1f}%) | Rating {rep.credit_rating}.", sym, 0.94, "EARNINGS", st_word, px)
                if c.utilization < 0.78:
                    c.low_util_quarters += 1
                else:
                    c.low_util_quarters = 0
                if (c.net_income_q_m < 0 or c.low_util_quarters >= 2) and c.utilization < 0.92 and c.employees > 10000:
                    cuts = max(500, int(c.employees * 0.04))
                    c.employees -= cuts
                    c.opex_q_m *= 0.96
                    n = self.causal.record(tick, "LAYOFF", sym, f"{c.name} cut {cuts:,} jobs (util {c.utilization*100:.0f}%).", "warn")
                    emitted.append({"kind": "LAYOFF", "symbol": sym, "message": n.summary, "severity": "warn"})
                elif c.cash_m > c.opex_q_m * 2.4 and c.pe_ratio < 18.0:
                    lob_actions.append({"symbol": sym, "side": "BUY", "qty": 30, "tag": "BUYBACK"})

            if c.cash_m < -c.revenue_q_m * 0.5 and (c.debt_m > c.market_cap_m * 0.9 or c.cash_m < -c.debt_m):
                c.bankrupt = True
                c.update_rating()
                bk = next((b for b in self.banks if b.bank_id == c.lender_bank_id), None)
                if bk:
                    lgd = c.debt_m * 0.55
                    bk.equity_m = max(0.0, bk.equity_m - lgd * 0.25)
                    self.journal.record_loan_default(tick, bk.bank_id, f"firm:{sym}", int(lgd * _CENTS_PER_M))
                n = self.causal.record(tick, "BANKRUPTCY", sym, f"{c.name} entered restructuring - trading halted.", "danger")
                emitted.append({"kind": "BANKRUPTCY", "symbol": sym, "message": n.summary, "severity": "danger"})
                lob_actions.append({"symbol": sym, "side": "HALT_DELIST", "qty": 0, "tag": "BANKRUPT"})

        self.business_confidence = round(sum(c.ceo_confidence for c in self.companies.values()) / len(self.companies), 1)
        self.gov.deficit_gdp_pct = round(max(-3.0, min(18.0, 2.8 + (self.gov.spending_idx - 100.0) * 0.11 - (self.gov.corp_tax_pct - 21.0) * 0.08 - (self.gov.income_tax_pct - 24.0) * 0.12 + max(0.0, self.unemployment_pct - 4.5) * 0.55)), 1)
        self.gov.debt_gdp_pct = round(max(10.0, min(220.0, self.gov.debt_gdp_pct + self.gov.deficit_gdp_pct / 45.0)), 1)
        self.money_supply_b = round(sum(b.deposits_m for b in self.banks) / 1000.0 + self.cb.qe_balance_b * 0.5, 1)
        self.gini = self._compute_gini()
        self._push_history(tick)
        return emitted, lob_actions

    def _push_history(self, tick: int) -> None:
        self.history.append({
            "t": tick, "gdp_growth": self.gdp_growth_pct, "inflation": self.inflation_pct,
            "unemployment": self.unemployment_pct, "policy_rate": self.cb.policy_rate_pct,
            "stress": self.financial_stress, "recession_prob": self.recession_prob_pct,
            "consumer_conf": self.consumer_confidence,
        })

    def indicators(self, vix: float, total_market_cap_m: float, avg_spread_bps: float, herd_idx: float, short_int_pct: float) -> list[dict]:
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
            {"id": "mkt_cap", "label": "Tracked Mkt Cap", "value": f"${total_market_cap_m/1_000_000:,.2f}T", "group": "Markets", "tone": "neutral"},
            {"id": "avg_pe", "label": "Aggregate P/E", "value": f"{avg_pe:.1f}x", "group": "Markets", "tone": "neutral"},
            {"id": "short_int", "label": "Short Interest", "value": f"{short_int_pct:.1f}%", "group": "Markets", "tone": "warn" if short_int_pct > 15 else "neutral"},
            {"id": "liq", "label": "Avg Spread", "value": f"{avg_spread_bps:.1f} bp", "group": "Markets", "tone": "pos" if avg_spread_bps < 40 else "warn"},
            {"id": "herd", "label": "Herd Index", "value": f"{herd_idx:.2f}", "group": "Psych", "tone": "warn" if herd_idx > 0.6 else "neutral"},
            {"id": "fg", "label": "Fear & Greed", "value": f"{fear_greed}/100", "group": "Psych", "tone": "pos" if fear_greed >= 55 else ("neg" if fear_greed < 35 else "warn")},
        ]

    def to_dict(self, vix: float = 16.4, total_market_cap_m: float = 0.0, avg_spread_bps: float = 0.0, herd_idx: float = 0.3, short_int_pct: float = 8.0) -> dict:
        outlets = [{**o, "reliability": round(self.outlet_trust.get(o["id"], o["reliability"]), 2)} for o in NEWS_OUTLETS]
        return {
            "companies": [c.to_dict() for c in self.companies.values()],
            "cohorts": [h.to_dict() for h in self.cohorts],
            "banks": [b.to_dict() for b in self.banks],
            "central_bank": self.cb.to_dict(),
            "government": self.gov.to_dict(),
            "outlets": outlets,
            "indicators": self.indicators(vix, total_market_cap_m, avg_spread_bps, herd_idx, short_int_pct),
            "history": list(self.history)[-80:],
            "causal_recent": self.causal.recent(60),
            "accounting": self.journal.summary(),
            "network_edges": self.bank_network_edges(),
            "public_reports": {s: r.to_dict() for s, r in self.public_reports.items()},
        }
