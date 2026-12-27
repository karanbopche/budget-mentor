import json
import re
from pathlib import Path
import sqlite3
from collections.abc import Sequence
from decimal import Decimal

from .counterparty import CounterpartyExtractor
from .models import Transaction


DEFAULT_CATEGORIES = (
    "Food & Dining",
    "Groceries",
    "Transport",
    "Bills & Utilities",
    "Shopping",
    "Health",
    "Entertainment",
    "Travel",
    "Investments",
    "Cash Withdrawal",
    "Income",
    "Other",
)


def normalize_narration(narration: str) -> str:
    return re.sub(r"\s+", " ", narration).strip().casefold()


def category_mapping_key(narration: str) -> str:
    party = CounterpartyExtractor().extract(narration)
    if party != CounterpartyExtractor.NOT_AVAILABLE:
        return f"party:{normalize_narration(party)}"
    return f"narration:{normalize_narration(narration)}"


class CategoryMapper:
    def __init__(self, connection: sqlite3.Connection, legacy_path: Path | None = None) -> None:
        self.connection = connection
        self.connection.execute("PRAGMA foreign_keys = ON")
        self.connection.execute(
            "CREATE TABLE IF NOT EXISTS categories (name TEXT PRIMARY KEY COLLATE NOCASE)"
        )
        self.connection.execute(
            "CREATE TABLE IF NOT EXISTS deleted_categories (name TEXT PRIMARY KEY COLLATE NOCASE)"
        )
        self.connection.execute(
            """CREATE TABLE IF NOT EXISTS category_mappings (
                mapping_key TEXT PRIMARY KEY,
                category TEXT NOT NULL REFERENCES categories(name)
            )"""
        )
        self.connection.execute(
            """CREATE TABLE IF NOT EXISTS transaction_category_overrides (
                transaction_id INTEGER PRIMARY KEY REFERENCES transactions(id) ON DELETE CASCADE,
                category TEXT NOT NULL
            )"""
        )
        self.connection.execute(
            """CREATE TABLE IF NOT EXISTS transaction_category_allocations (
                id INTEGER PRIMARY KEY,
                transaction_id INTEGER NOT NULL REFERENCES transactions(id) ON DELETE CASCADE,
                category TEXT NOT NULL,
                amount TEXT NOT NULL
            )"""
        )
        self.connection.executemany(
            "INSERT OR IGNORE INTO categories (name) VALUES (?)",
            [(category,) for category in DEFAULT_CATEGORIES],
        )
        self.connection.execute(
            "DELETE FROM categories WHERE name IN (SELECT name FROM deleted_categories)"
        )
        if legacy_path and legacy_path.exists():
            self._migrate_legacy_file(legacy_path)
        self.connection.commit()
        self._refresh_cache()

    def _migrate_legacy_file(self, path: Path) -> None:
        with path.open("r", encoding="utf-8") as source:
            data = json.load(source)
        for category in data.get("categories", []):
            self._ensure_category(str(category))
        for narration, category in data.get("mappings", {}).items():
            normalized = str(narration).strip()
            if not normalized:
                continue
            if normalized.startswith("party:"):
                key = f"party:{normalize_narration(normalized.removeprefix('party:'))}"
            elif normalized.startswith("narration:"):
                key = f"narration:{normalize_narration(normalized.removeprefix('narration:'))}"
            else:
                key = category_mapping_key(normalized)
            canonical_category = self._ensure_category(str(category))
            self.connection.execute(
                """INSERT INTO category_mappings (mapping_key, category) VALUES (?, ?)
                   ON CONFLICT(mapping_key) DO UPDATE SET category = excluded.category""",
                (key, canonical_category),
            )
        self.connection.commit()
        path.unlink(missing_ok=True)

    def _ensure_category(self, category: str) -> str:
        cleaned = category.strip()
        if not cleaned:
            raise ValueError("Category cannot be empty.")
        self.connection.execute(
            "DELETE FROM deleted_categories WHERE name = ? COLLATE NOCASE", (cleaned,)
        )
        existing = self.connection.execute(
            "SELECT name FROM categories WHERE name = ? COLLATE NOCASE", (cleaned,)
        ).fetchone()
        if existing:
            return str(existing[0])
        self.connection.execute("INSERT INTO categories (name) VALUES (?)", (cleaned,))
        return cleaned

    def _refresh_cache(self) -> None:
        self.categories = [row[0] for row in self.connection.execute("SELECT name FROM categories ORDER BY name")]
        self.mappings = dict(
            self.connection.execute("SELECT mapping_key, category FROM category_mappings").fetchall()
        )
        self.transaction_overrides = {
            int(transaction_id): category
            for transaction_id, category in self.connection.execute(
                "SELECT transaction_id, category FROM transaction_category_overrides"
            )
        }
        self.transaction_allocations: dict[int, list[tuple[str, Decimal]]] = {}
        for transaction_id, category, amount in self.connection.execute(
            "SELECT transaction_id, category, amount FROM transaction_category_allocations ORDER BY id"
        ):
            self.transaction_allocations.setdefault(int(transaction_id), []).append(
                (category, Decimal(amount))
            )

    def category_for(self, narration: str) -> str:
        return self.mappings.get(category_mapping_key(narration), "Uncategorized")

    def category_for_transaction(self, transaction: Transaction) -> str:
        if transaction.id is not None and transaction.id in self.transaction_overrides:
            return self.transaction_overrides[transaction.id]
        return self.category_for(transaction.narration)

    def assign(self, narration: str, category: str) -> None:
        key = category_mapping_key(narration)
        if category.strip().casefold() == "uncategorized":
            self.connection.execute(
                "DELETE FROM category_mappings WHERE mapping_key = ?", (key,)
            )
            self.connection.commit()
            self.mappings.pop(key, None)
            return
        canonical_category = self._ensure_category(category)
        self.connection.execute(
            """INSERT INTO category_mappings (mapping_key, category) VALUES (?, ?)
               ON CONFLICT(mapping_key) DO UPDATE SET category = excluded.category""",
            (key, canonical_category),
        )
        self.connection.commit()
        self.mappings[key] = canonical_category

    def assign_transaction(self, transaction: Transaction, category: str) -> None:
        if transaction.id is None:
            raise ValueError("This transaction has not been saved.")
        cleaned = category.strip()
        if cleaned.casefold() == "uncategorized":
            canonical_category = "Uncategorized"
        else:
            canonical_category = self._ensure_category(cleaned)
        self.connection.execute(
            """INSERT INTO transaction_category_overrides (transaction_id, category)
               VALUES (?, ?)
               ON CONFLICT(transaction_id) DO UPDATE SET category = excluded.category""",
            (transaction.id, canonical_category),
        )
        self.connection.execute(
            "DELETE FROM transaction_category_allocations WHERE transaction_id = ?",
            (transaction.id,),
        )
        self.connection.commit()
        self.transaction_overrides[transaction.id] = canonical_category
        self.transaction_allocations.pop(transaction.id, None)

    def clear_transaction_override(self, transaction: Transaction) -> None:
        if transaction.id is None:
            raise ValueError("This transaction has not been saved.")
        self.connection.execute(
            "DELETE FROM transaction_category_overrides WHERE transaction_id = ?",
            (transaction.id,),
        )
        self.connection.commit()
        self.transaction_overrides.pop(transaction.id, None)

    def allocations_for(self, transaction: Transaction) -> list[tuple[str, Decimal]]:
        if transaction.id is None:
            return []
        return list(self.transaction_allocations.get(transaction.id, ()))

    def set_allocations(
        self,
        transaction: Transaction,
        allocations: Sequence[tuple[str, Decimal]],
    ) -> None:
        if transaction.id is None:
            raise ValueError("This transaction has not been saved.")
        if transaction.amount <= 0:
            raise ValueError("Only transactions with a positive amount can be split.")

        canonical_allocations: list[tuple[str, Decimal]] = []
        for category, amount in allocations:
            cleaned_category = category.strip()
            if not cleaned_category:
                raise ValueError("Choose a category for every portion.")
            if amount <= 0:
                raise ValueError("Each portion must be greater than zero.")
            if cleaned_category.casefold() == "uncategorized":
                canonical_category = "Uncategorized"
            else:
                match = next(
                    (name for name in self.categories if name.casefold() == cleaned_category.casefold()),
                    None,
                )
                if match is None:
                    raise ValueError(f"Unknown category: {cleaned_category}")
                canonical_category = match
            canonical_allocations.append((canonical_category, amount))

        if not canonical_allocations:
            raise ValueError("Add at least one category portion.")
        if sum((amount for _, amount in canonical_allocations), Decimal(0)) != transaction.amount:
            raise ValueError("Category portions must add up to the full transaction amount.")

        self.connection.execute(
            "DELETE FROM transaction_category_allocations WHERE transaction_id = ?",
            (transaction.id,),
        )
        self.connection.executemany(
            """INSERT INTO transaction_category_allocations
               (transaction_id, category, amount) VALUES (?, ?, ?)""",
            [
                (transaction.id, category, str(amount))
                for category, amount in canonical_allocations
            ],
        )
        self.connection.commit()
        self.transaction_allocations[transaction.id] = canonical_allocations

    def clear_allocations(self, transaction: Transaction) -> None:
        if transaction.id is None:
            raise ValueError("This transaction has not been saved.")
        self.connection.execute(
            "DELETE FROM transaction_category_allocations WHERE transaction_id = ?",
            (transaction.id,),
        )
        self.connection.commit()
        self.transaction_allocations.pop(transaction.id, None)

    def add_category(self, category: str) -> None:
        cleaned = category.strip()
        if not cleaned:
            raise ValueError("Category cannot be empty.")
        if any(existing.casefold() == cleaned.casefold() for existing in self.categories):
            raise ValueError("That category already exists.")
        self.connection.execute(
            "DELETE FROM deleted_categories WHERE name = ? COLLATE NOCASE", (cleaned,)
        )
        self.connection.execute("INSERT INTO categories (name) VALUES (?)", (cleaned,))
        self.connection.commit()
        self.categories.append(cleaned)

    def delete_category(self, category: str) -> bool:
        existing = self.connection.execute(
            "SELECT name FROM categories WHERE name = ? COLLATE NOCASE", (category.strip(),)
        ).fetchone()
        if existing is None:
            return False
        canonical_name = str(existing[0])
        self.connection.execute(
            "DELETE FROM category_mappings WHERE category = ? COLLATE NOCASE", (canonical_name,)
        )
        self.connection.execute(
            "DELETE FROM transaction_category_overrides WHERE category = ? COLLATE NOCASE",
            (canonical_name,),
        )
        self.connection.execute(
            """UPDATE transaction_category_allocations
               SET category = 'Uncategorized' WHERE category = ? COLLATE NOCASE""",
            (canonical_name,),
        )
        self.connection.execute(
            "DELETE FROM categories WHERE name = ? COLLATE NOCASE", (canonical_name,)
        )
        self.connection.execute(
            "INSERT OR IGNORE INTO deleted_categories (name) VALUES (?)", (canonical_name,)
        )
        self.connection.commit()
        self.categories = [name for name in self.categories if name.casefold() != canonical_name.casefold()]
        self.mappings = {
            mapping_key: mapped_category
            for mapping_key, mapped_category in self.mappings.items()
            if mapped_category.casefold() != canonical_name.casefold()
        }
        self._refresh_cache()
        return True