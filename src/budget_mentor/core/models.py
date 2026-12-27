from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class Transaction:
    date: str
    narration: str
    debit: Decimal
    credit: Decimal
    reference: str
    balance: Decimal
    id: int | None = None
    detail: str = ""

    @property
    def amount(self) -> Decimal:
        return self.debit if self.debit > 0 else self.credit

    @property
    def kind(self) -> str:
        return "Expense" if self.debit > 0 else "Income"