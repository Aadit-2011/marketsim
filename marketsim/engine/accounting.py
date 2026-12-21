from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Optional


def _sector_of(acct: str) -> str:
    prefix = acct.split(":", 1)[0]
    return {
        "hh": "Households",
        "firm": "Firms",
        "bank": "Banks",
        "cb": "Central Bank",
        "gov": "Treasury",
        "exch": "Exchange",
        "trader": "Traders",
    }.get(prefix, "Other")


@dataclass(frozen=True)
class JournalEntry:
    entry_id: int
    tick: int
    parent_event_id: Optional[int]
    debit_acct: str
    credit_acct: str
    amount_cents: int
    kind: str
    memo: str = ""

    def to_dict(self) -> dict:
        return {
            "entry_id": self.entry_id,
            "tick": self.tick,
            "parent_event_id": self.parent_event_id,
            "debit": self.debit_acct,
            "credit": self.credit_acct,
            "amount_m": round(self.amount_cents / 100_000_000.0, 4),
            "kind": self.kind,
            "memo": self.memo,
        }


class AccountingJournal:
    """Stock-Flow Consistent (SFC) multi-sector double-entry accounting journal.

    Every economic transaction writes an exact integer-cent Debit and Credit pair,
    guaranteeing sum(all_account_balances) == 0 identically at every tick.
    """

    def __init__(self, max_recent: int = 300) -> None:
        self.balances_cents: dict[str, int] = {}
        self.recent_entries: deque[JournalEntry] = deque(maxlen=max_recent)
        # Rolling directional money flows between sectors (for Sankey visualization).
        self.flow_matrix_cents: dict[tuple[str, str], int] = {}
        self._next_id = 1
        self.total_entries = 0

    def balance_of(self, acct: str) -> int:
        return self.balances_cents.get(acct, 0)

    def post(
        self,
        tick: int,
        kind: str,
        debit_acct: str,
        credit_acct: str,
        amount_cents: int,
        parent_event_id: Optional[int] = None,
        memo: str = "",
    ) -> Optional[JournalEntry]:
        amt = int(round(amount_cents))
        if amt <= 0 or debit_acct == credit_acct:
            return None
        self.balances_cents[debit_acct] = self.balances_cents.get(debit_acct, 0) + amt
        self.balances_cents[credit_acct] = self.balances_cents.get(credit_acct, 0) - amt
        src, dst = _sector_of(credit_acct), _sector_of(debit_acct)
        if src != dst:
            key = (src, dst)
            self.flow_matrix_cents[key] = self.flow_matrix_cents.get(key, 0) + amt
        entry = JournalEntry(
            entry_id=self._next_id,
            tick=tick,
            parent_event_id=parent_event_id,
            debit_acct=debit_acct,
            credit_acct=credit_acct,
            amount_cents=amt,
            kind=kind,
            memo=memo[:96],
        )
        self._next_id += 1
        self.total_entries += 1
        self.recent_entries.append(entry)
        return entry

    def global_sum_cents(self) -> int:
        """Must ALWAYS equal 0 identically across every debit/credit posted."""
        return sum(self.balances_cents.values())

    def is_balanced(self) -> bool:
        return self.global_sum_cents() == 0

    # --- Typed T-account helpers ---
    def record_wage(self, tick: int, firm_sym: str, cohort_id: str, amount_cents: int, parent_id: Optional[int] = None) -> None:
        self.post(tick, "WAGE", f"hh:{cohort_id}:deposit", f"firm:{firm_sym}:deposit", amount_cents, parent_id, f"{firm_sym} payroll")

    def record_consumption(self, tick: int, cohort_id: str, firm_sym: str, amount_cents: int, parent_id: Optional[int] = None) -> None:
        self.post(tick, "CONSUMPTION", f"firm:{firm_sym}:deposit", f"hh:{cohort_id}:deposit", amount_cents, parent_id, f"{cohort_id} spend")

    def record_tax(self, tick: int, payer_acct: str, amount_cents: int, label: str = "tax", parent_id: Optional[int] = None) -> None:
        self.post(tick, "TAX", "gov:tga", payer_acct, amount_cents, parent_id, label)

    def record_gov_spending(self, tick: int, recipient_acct: str, amount_cents: int, label: str = "fiscal", parent_id: Optional[int] = None) -> None:
        self.post(tick, "GOV_SPEND", recipient_acct, "gov:tga", amount_cents, parent_id, label)

    def record_loan_origination(self, tick: int, bank_id: str, borrower_acct: str, amount_cents: int, parent_id: Optional[int] = None) -> None:
        # Loan Asset (+bank) vs Loan Liab (+borrower); Deposit Asset (+borrower) vs Deposit Liab (+bank)
        self.post(tick, "LOAN_ASSET", f"bank:{bank_id}:loans", f"{borrower_acct}:debt", amount_cents, parent_id, "loan principal")
        self.post(tick, "LOAN_DEPOSIT", f"{borrower_acct}:deposit", f"bank:{bank_id}:deposits_liab", amount_cents, parent_id, "deposit created")

    def record_loan_repayment(self, tick: int, bank_id: str, borrower_acct: str, amount_cents: int, parent_id: Optional[int] = None) -> None:
        self.post(tick, "LOAN_REPAY_CASH", f"bank:{bank_id}:reserves", f"{borrower_acct}:deposit", amount_cents, parent_id, "repay cash")
        self.post(tick, "LOAN_REPAY_PRIN", f"{borrower_acct}:debt", f"bank:{bank_id}:loans", amount_cents, parent_id, "reduce loan")

    def record_loan_default(self, tick: int, bank_id: str, borrower_acct: str, amount_cents: int, parent_id: Optional[int] = None) -> None:
        self.post(tick, "LOAN_DEFAULT", f"bank:{bank_id}:loss_prov", f"bank:{bank_id}:loans", amount_cents, parent_id, "default write-off")
        self.post(tick, "DEBT_DISCHARGE", f"{borrower_acct}:debt", f"{borrower_acct}:equity_gain", amount_cents, parent_id, "discharge")

    def record_interest(self, tick: int, payer_acct: str, payee_acct: str, amount_cents: int, parent_id: Optional[int] = None) -> None:
        self.post(tick, "INTEREST", payee_acct, payer_acct, amount_cents, parent_id, "interest")

    def record_dividend(self, tick: int, firm_sym: str, holder_acct: str, amount_cents: int, parent_id: Optional[int] = None) -> None:
        self.post(tick, "DIVIDEND", holder_acct, f"firm:{firm_sym}:deposit", amount_cents, parent_id, f"{firm_sym} div")

    def record_deposit_flight(self, tick: int, from_bank: str, to_bank: str, amount_cents: int, parent_id: Optional[int] = None) -> None:
        self.post(tick, "DEPOSIT_FLIGHT", f"bank:{from_bank}:deposits_liab", f"bank:{to_bank}:deposits_liab", amount_cents, parent_id, "flight liab")
        self.post(tick, "RESERVE_SHIFT", f"bank:{to_bank}:reserves", f"bank:{from_bank}:reserves", amount_cents, parent_id, "flight reserve")

    def record_qe_purchase(self, tick: int, bank_id: str, amount_cents: int, parent_id: Optional[int] = None) -> None:
        self.post(tick, "QE_BONDS", "cb:bonds", f"bank:{bank_id}:bonds", amount_cents, parent_id, "QE buy TLT")
        self.post(tick, "QE_RESERVES", f"bank:{bank_id}:reserves", "cb:reserves_liab", amount_cents, parent_id, "QE reserves")

    def record_trade_settlement(
        self, tick: int, buyer_id: str, seller_id: str, notional_cents: int,
        taker_fee_cents: int, maker_rebate_cents: int = 0, taker_is_buyer: bool = True,
        parent_id: Optional[int] = None,
    ) -> None:
        self.post(tick, "TRADE", f"trader:{seller_id}:cash", f"trader:{buyer_id}:cash", notional_cents, parent_id)
        taker_id = buyer_id if taker_is_buyer else seller_id
        maker_id = seller_id if taker_is_buyer else buyer_id
        if taker_fee_cents > 0:
            self.post(tick, "FEE", "exch:fees", f"trader:{taker_id}:cash", taker_fee_cents, parent_id)
        if maker_rebate_cents > 0:
            self.post(tick, "REBATE", f"trader:{maker_id}:cash", "exch:fees", maker_rebate_cents, parent_id)

    def reset_flows(self) -> None:
        self.flow_matrix_cents.clear()

    def sankey_flows(self, limit: int = 18) -> list[dict]:
        """Top inter-sector flows formatted in $M for Sankey visualization."""
        items = sorted(self.flow_matrix_cents.items(), key=lambda kv: kv[1], reverse=True)[:limit]
        return [
            {"source": s, "target": t, "amount_m": round(v / 100_000_000.0, 2)}
            for (s, t), v in items if v > 0
        ]

    def summary(self) -> dict:
        sectors: dict[str, int] = {}
        for acct, val in self.balances_cents.items():
            sec = _sector_of(acct)
            sectors[sec] = sectors.get(sec, 0) + val
        return {
            "total_entries": self.total_entries,
            "global_sum_cents": self.global_sum_cents(),
            "balanced": self.is_balanced(),
            "sector_net_m": {k: round(v / 100_000_000.0, 2) for k, v in sectors.items()},
            "flows": self.sankey_flows(),
        }
