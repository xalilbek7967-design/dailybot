"""Who owes me and whom I owe, per person, from the lend / borrow / return entries."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from bot.db import Transaction
from bot.nlp import debt_person

_LENT_PLUS = ("🤝 Qarz berdim", "📋 Menga qarzdor")
_LENT_MINUS = ("🔄 Qarz qaytishi",)
_BORROWED_PLUS = ("🤝 Qarz oldim", "🏦 Kredit oldim", "📋 Mening qarzim")
_BORROWED_MINUS = ("🔄 Qarzimni qaytardim", "🏦 Kredit to'lovi")


@dataclass(frozen=True)
class DebtSummary:
    lent: list[tuple[str, float]]  # they must pay me back, biggest first
    borrowed: list[tuple[str, float]]  # I must pay back, biggest first

    @property
    def total_lent(self) -> float:
        return sum(a for _, a in self.lent)

    @property
    def total_borrowed(self) -> float:
        return sum(a for _, a in self.borrowed)


def summarize_debts(transactions: Sequence[Transaction]) -> DebtSummary:
    """Net amount per person, returns subtracted; settled people are left out."""
    lent: dict[str, float] = {}
    borrowed: dict[str, float] = {}
    for tx in transactions:
        who = debt_person(tx.note)
        if tx.category in _LENT_PLUS:
            lent[who] = lent.get(who, 0.0) + tx.amount
        elif tx.category in _LENT_MINUS:
            lent[who] = lent.get(who, 0.0) - tx.amount
        elif tx.category in _BORROWED_PLUS:
            borrowed[who] = borrowed.get(who, 0.0) + tx.amount
        elif tx.category in _BORROWED_MINUS:
            borrowed[who] = borrowed.get(who, 0.0) - tx.amount

    def open_only(people: dict[str, float]) -> list[tuple[str, float]]:
        return sorted(((w, round(a, 2)) for w, a in people.items() if a > 0.5), key=lambda r: -r[1])

    return DebtSummary(lent=open_only(lent), borrowed=open_only(borrowed))
