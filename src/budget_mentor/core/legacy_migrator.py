import sqlite3
from pathlib import Path

from sqlcipher3 import dbapi2 as sqlcipher


class LegacyDatabaseMigrator:
    def migrate(self, source_path: Path, target: sqlcipher.Connection) -> int:
        if not source_path.is_file():
            return 0

        source = sqlite3.connect(f"{source_path.resolve().as_uri()}?mode=ro", uri=True)
        try:
            tables = {
                row[0]
                for row in source.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
            }
            if not tables.intersection({"transactions", "categories", "category_mappings"}):
                return 0

            before = target.total_changes
            if "transactions" in tables:
                target.executemany(
                    """INSERT OR IGNORE INTO transactions
                       (date, narration, debit, credit, reference, balance, source)
                       VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    source.execute(
                        "SELECT date, narration, debit, credit, reference, balance, source FROM transactions"
                    ),
                )

            if "categories" in tables:
                target.executemany(
                    "INSERT OR IGNORE INTO categories (name) VALUES (?)",
                    source.execute("SELECT name FROM categories"),
                )

            if "category_mappings" in tables:
                mappings = source.execute("SELECT mapping_key, category FROM category_mappings")
                for mapping_key, category in mappings:
                    target.execute("INSERT OR IGNORE INTO categories (name) VALUES (?)", (category,))
                    target.execute(
                        "INSERT OR IGNORE INTO category_mappings (mapping_key, category) VALUES (?, ?)",
                        (mapping_key, category),
                    )

            target.commit()
            imported = target.total_changes - before
        finally:
            source.close()

        for suffix in ("", "-wal", "-shm"):
            Path(f"{source_path}{suffix}").unlink(missing_ok=True)
        return imported