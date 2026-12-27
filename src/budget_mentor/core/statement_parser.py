from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
import re

import pandas as pd

from .models import Transaction


class BankStatementParser:
    REQUIRED_COLUMNS = {"date", "narration", "debit amount", "credit amount", "closing balance"}

    def parse(self, path: Path) -> list[Transaction]:
        try:
            frame = pd.read_csv(
                path,
                dtype=str,
                encoding="utf-8-sig",
                skip_blank_lines=True,
                skipinitialspace=True,
                keep_default_na=False,
            )
        except pd.errors.EmptyDataError as error:
            raise ValueError("The selected file is empty.") from error

        frame.columns = [re.sub(r"\s+", " ", str(column)).strip().casefold() for column in frame.columns]
        missing = self.REQUIRED_COLUMNS.difference(frame.columns)
        if missing:
            raise ValueError("Missing required columns: " + ", ".join(sorted(missing)))

        transactions: list[Transaction] = []
        for row_number in range(len(frame)):
            row = frame.iloc[row_number]
            narration = str(row["narration"]).strip()
            if not narration:
                continue
            date_text = str(row["date"]).strip()
            try:
                date_value = datetime.strptime(date_text, "%d/%m/%y").date()
            except ValueError:
                try:
                    date_value = datetime.strptime(date_text, "%d/%m/%Y").date()
                except ValueError as error:
                    raise ValueError(f"Invalid date on row {row_number + 2}: {date_text!r}") from error

            transactions.append(
                Transaction(
                    date=date_value.isoformat(),
                    narration=narration,
                    debit=self._amount(str(row["debit amount"])),
                    credit=self._amount(str(row["credit amount"])),
                    reference=str(row.get("chq/ref number", "")).strip(),
                    balance=self._amount(str(row["closing balance"])),
                )
            )
        return transactions

    @staticmethod
    def _amount(value: str) -> Decimal:
        cleaned = value.strip().replace(",", "")
        if not cleaned:
            return Decimal("0")
        try:
            return Decimal(cleaned)
        except InvalidOperation as error:
            raise ValueError(f"Invalid amount: {value!r}") from error