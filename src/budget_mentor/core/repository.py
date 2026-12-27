from decimal import Decimal
from typing import Iterable

from sqlcipher3 import dbapi2 as sqlcipher

from .models import Transaction


class TransactionRepository:
    def __init__(self, connection: sqlcipher.Connection) -> None:
        self.connection = connection
        self.connection.execute(
            """CREATE TABLE IF NOT EXISTS transactions (
                id INTEGER PRIMARY KEY,
                date TEXT NOT NULL,
                narration TEXT NOT NULL,
                debit TEXT NOT NULL,
                credit TEXT NOT NULL,
                reference TEXT NOT NULL,
                balance TEXT NOT NULL,
                source TEXT NOT NULL,
                UNIQUE(date, narration, reference, debit, credit)
            )"""
        )
        reference_index = self.connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'index' AND name = 'idx_transactions_reference'"
        ).fetchone()
        if reference_index is None:
            self.connection.execute(
                """DELETE FROM transactions
                   WHERE reference <> ''
                     AND id NOT IN (
                         SELECT MIN(id)
                         FROM transactions
                         WHERE reference <> ''
                         GROUP BY date, reference, debit, credit
                     )"""
            )
            self.connection.execute(
                """CREATE UNIQUE INDEX idx_transactions_reference
                   ON transactions(date, reference, debit, credit)
                   WHERE reference <> ''"""
            )
        self.connection.commit()

    def import_transactions(self, transactions: Iterable[Transaction], source: str) -> int:
        before = self.connection.total_changes
        self.connection.executemany(
            """INSERT OR IGNORE INTO transactions
               (date, narration, debit, credit, reference, balance, source)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            [
                (
                    item.date,
                    item.narration,
                    str(item.debit),
                    str(item.credit),
                    item.reference,
                    str(item.balance),
                    source,
                )
                for item in transactions
            ],
        )
        self.connection.commit()
        return self.connection.total_changes - before

    def transactions(self) -> list[Transaction]:
        rows = self.connection.execute(
            "SELECT date, narration, debit, credit, reference, balance "
            "FROM transactions ORDER BY date DESC, id DESC"
        )
        return [
            Transaction(
                date=row[0],
                narration=row[1],
                debit=Decimal(row[2]),
                credit=Decimal(row[3]),
                reference=row[4],
                balance=Decimal(row[5]),
            )
            for row in rows
        ]

    def close(self) -> None:
        self.connection.close()