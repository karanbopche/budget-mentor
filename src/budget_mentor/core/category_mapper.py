import json
import re
from pathlib import Path
import sqlite3

from .counterparty import CounterpartyExtractor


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

    def category_for(self, narration: str) -> str:
        return self.mappings.get(category_mapping_key(narration), "Uncategorized")

    def assign(self, narration: str, category: str) -> None:
        canonical_category = self._ensure_category(category)
        key = category_mapping_key(narration)
        self.connection.execute(
            """INSERT INTO category_mappings (mapping_key, category) VALUES (?, ?)
               ON CONFLICT(mapping_key) DO UPDATE SET category = excluded.category""",
            (key, canonical_category),
        )
        self.connection.commit()
        self.mappings[key] = canonical_category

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
        return True