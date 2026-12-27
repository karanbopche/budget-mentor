import tempfile
import unittest
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
import json
import sqlite3

from budget_mentor.core import (
    BankStatementParser,
    CategoryMapper,
    CounterpartyExtractor,
    DatabasePasswordError,
    EncryptedDatabase,
    LegacyDatabaseMigrator,
    Transaction,
    TransactionRepository,
)
from budget_mentor.core.category_mapper import normalize_narration


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class StatementTests(unittest.TestCase):
    def create_repository(self, path: Path) -> TransactionRepository:
        connection = EncryptedDatabase(path).create("test-password-123")
        return TransactionRepository(connection)

    def test_template_parses_transactions_and_credits(self) -> None:
        transactions = BankStatementParser().parse(PROJECT_ROOT / "resources" / "template_input.txt")

        self.assertEqual(len(transactions), 110)
        self.assertEqual(transactions[0].date, "2026-12-01")
        self.assertEqual(transactions[0].debit, Decimal("86.00"))
        self.assertEqual(sum((item.credit for item in transactions), Decimal(0)), Decimal("18684.00"))

    def test_counterparty_extraction_for_bank_narrations(self) -> None:
        extractor = CounterpartyExtractor()

        self.assertEqual(extractor.extract("UPI-AR PAN MAHAL-******1231@YBL-REF-UPI"), "AR PAN MAHAL")
        self.assertEqual(extractor.extract("ACH D- HDFC BANK LTD-485435653"), "HDFC BANK LTD")
        self.assertEqual(extractor.extract("NEFT CR-CITI0000004-APTIV INDIA PRIVATE LIMITED-SEZ-REF"), "APTIV INDIA PRIVATE LIMITED")
        self.assertEqual(extractor.extract("NWD-416021XXXXXX2278-RH238301-BANGALORE"), "ATM cash withdrawal")

    def test_import_is_duplicate_safe(self) -> None:
        transactions = BankStatementParser().parse(PROJECT_ROOT / "resources" / "template_input.txt")
        with tempfile.TemporaryDirectory() as temporary:
            repository = self.create_repository(Path(temporary) / "transactions.sqlite3")
            self.addCleanup(repository.close)

            self.assertEqual(repository.import_transactions(transactions, "statement.csv"), 110)
            self.assertEqual(repository.import_transactions(transactions, "another-statement.csv"), 0)
            self.assertEqual(len(repository.transactions()), 110)

    def test_transaction_detail_persists(self) -> None:
        transaction = BankStatementParser().parse(PROJECT_ROOT / "resources" / "template_input.txt")[0]
        with tempfile.TemporaryDirectory() as temporary:
            repository = self.create_repository(Path(temporary) / "transactions.sqlite3")
            self.addCleanup(repository.close)
            repository.import_transactions([transaction], "statement.csv")
            saved_transaction = repository.transactions()[0]
            detail = "Lunch with team - project review #1"

            repository.update_detail(saved_transaction, detail)

            self.assertEqual(repository.transactions()[0].detail, detail)

    def test_reference_prevents_duplicate_with_changed_narration(self) -> None:
        transaction = BankStatementParser().parse(PROJECT_ROOT / "resources" / "template_input.txt")[0]
        changed_narration = replace(transaction, narration=f"{transaction.narration} extra descriptor")
        with tempfile.TemporaryDirectory() as temporary:
            repository = self.create_repository(Path(temporary) / "transactions.sqlite3")
            self.addCleanup(repository.close)

            self.assertEqual(repository.import_transactions([transaction], "first.csv"), 1)
            self.assertEqual(repository.import_transactions([changed_narration], "second.csv"), 0)
            self.assertEqual(len(repository.transactions()), 1)

    def test_existing_reference_duplicates_are_removed_on_open(self) -> None:
        transaction = BankStatementParser().parse(PROJECT_ROOT / "resources" / "template_input.txt")[0]
        changed_narration = replace(transaction, narration=f"{transaction.narration} extra descriptor")
        with tempfile.TemporaryDirectory() as temporary:
            database_path = Path(temporary) / "transactions.sqlite3"
            connection = EncryptedDatabase(database_path).create("test-password-123")
            connection.execute(
                """CREATE TABLE transactions (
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
            for item in (transaction, changed_narration):
                connection.execute(
                    """INSERT INTO transactions
                       (date, narration, debit, credit, reference, balance, source)
                       VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (item.date, item.narration, str(item.debit), str(item.credit), item.reference, str(item.balance), "old.csv"),
                )
            connection.commit()
            connection.close()

            connection = EncryptedDatabase(database_path).unlock("test-password-123")
            repository = TransactionRepository(connection)
            self.addCleanup(repository.close)

            self.assertEqual(len(repository.transactions()), 1)

    def test_category_mapper_round_trips(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            database_path = Path(temporary) / "budget.sqlite3"
            narration = " UPI  SAMPLE SHOP "
            repository = self.create_repository(database_path)
            self.addCleanup(repository.close)
            mapper = CategoryMapper(repository.connection)
            mapper.add_category("Household")
            mapper.assign(narration, "Household")

            loaded_mapper = CategoryMapper(repository.connection)

            self.assertIn("Household", loaded_mapper.categories)
            self.assertEqual(loaded_mapper.category_for(normalize_narration(narration)), "Household")

    def test_category_assignment_applies_to_same_party(self) -> None:
        first = "UPI-JUBILANT FOODWORKS L-************AYTM@HDFCBANK-REF100"
        second = "UPI-JUBILANT FOODWORKS L-************AYTM@HDFCBANK-REF200"
        with tempfile.TemporaryDirectory() as temporary:
            repository = self.create_repository(Path(temporary) / "budget.sqlite3")
            self.addCleanup(repository.close)
            mapper = CategoryMapper(repository.connection)

            mapper.assign(first, "Food & Dining")

            self.assertEqual(mapper.category_for(second), "Food & Dining")
            self.assertEqual(
                mapper.mappings,
                {"party:jubilant foodworks l": "Food & Dining"},
            )

    def test_assigning_uncategorized_removes_party_category(self) -> None:
        first = "UPI-SAMPLE MERCHANT-REF100"
        second = "UPI-SAMPLE MERCHANT-REF200"
        with tempfile.TemporaryDirectory() as temporary:
            repository = self.create_repository(Path(temporary) / "budget.sqlite3")
            self.addCleanup(repository.close)
            mapper = CategoryMapper(repository.connection)
            mapper.assign(first, "Shopping")

            mapper.assign(first, "Uncategorized")

            self.assertEqual(mapper.category_for(second), "Uncategorized")
            self.assertNotIn("Uncategorized", mapper.categories)

    def test_selected_transaction_category_overrides_its_party_category(self) -> None:
        first = "UPI-SAMPLE MERCHANT-REF100"
        second = "UPI-SAMPLE MERCHANT-REF200"
        with tempfile.TemporaryDirectory() as temporary:
            repository = self.create_repository(Path(temporary) / "budget.sqlite3")
            self.addCleanup(repository.close)
            repository.import_transactions(
                [
                    Transaction("2026-12-01", first, Decimal("10"), Decimal(0), "100", Decimal("90")),
                    Transaction("2026-12-02", second, Decimal("20"), Decimal(0), "200", Decimal("70")),
                ],
                "statement.csv",
            )
            transactions = {item.narration: item for item in repository.transactions()}
            mapper = CategoryMapper(repository.connection)
            mapper.assign(first, "Food & Dining")
            mapper.assign_transaction(transactions[second], "Shopping")

            self.assertEqual(mapper.category_for_transaction(transactions[first]), "Food & Dining")
            self.assertEqual(mapper.category_for_transaction(transactions[second]), "Shopping")

            reloaded_mapper = CategoryMapper(repository.connection)
            self.assertEqual(reloaded_mapper.category_for_transaction(transactions[second]), "Shopping")

    def test_party_assignment_removes_selected_transaction_override(self) -> None:
        first = "UPI-SAMPLE MERCHANT-REF100"
        second = "UPI-SAMPLE MERCHANT-REF200"
        with tempfile.TemporaryDirectory() as temporary:
            repository = self.create_repository(Path(temporary) / "budget.sqlite3")
            self.addCleanup(repository.close)
            repository.import_transactions(
                [
                    Transaction("2026-12-01", first, Decimal("10"), Decimal(0), "100", Decimal("90")),
                    Transaction("2026-12-02", second, Decimal("20"), Decimal(0), "200", Decimal("70")),
                ],
                "statement.csv",
            )
            transactions = {item.narration: item for item in repository.transactions()}
            mapper = CategoryMapper(repository.connection)
            mapper.assign(first, "Food & Dining")
            mapper.assign_transaction(transactions[second], "Shopping")

            mapper.assign(second, "Groceries")
            mapper.clear_transaction_override(transactions[second])

            self.assertEqual(mapper.category_for_transaction(transactions[first]), "Groceries")
            self.assertEqual(mapper.category_for_transaction(transactions[second]), "Groceries")

    def test_transaction_allocations_round_trip_and_require_full_amount(self) -> None:
        narration = "NWD-416021XXXXXX2278-RH238301-BANGALORE"
        with tempfile.TemporaryDirectory() as temporary:
            repository = self.create_repository(Path(temporary) / "budget.sqlite3")
            self.addCleanup(repository.close)
            repository.import_transactions(
                [Transaction("2026-12-01", narration, Decimal("1000.00"), Decimal(0), "cash-1", Decimal("0"))],
                "statement.csv",
            )
            transaction = repository.transactions()[0]
            mapper = CategoryMapper(repository.connection)
            portions = [("Food & Dining", Decimal("250.00")), ("Uncategorized", Decimal("750.00"))]

            mapper.set_allocations(transaction, portions)

            self.assertEqual(mapper.allocations_for(transaction), portions)
            with self.assertRaisesRegex(ValueError, "full transaction amount"):
                mapper.set_allocations(transaction, [("Food & Dining", Decimal("250.00"))])
            self.assertEqual(mapper.allocations_for(transaction), portions)
            self.assertEqual(
                CategoryMapper(repository.connection).allocations_for(transaction),
                portions,
            )

    def test_credit_transaction_can_be_split_by_full_credit_amount(self) -> None:
        narration = "SALARY-ACME CORP"
        with tempfile.TemporaryDirectory() as temporary:
            repository = self.create_repository(Path(temporary) / "budget.sqlite3")
            self.addCleanup(repository.close)
            repository.import_transactions(
                [Transaction("2026-12-01", narration, Decimal(0), Decimal("2000.00"), "income-1", Decimal("2000.00"))],
                "statement.csv",
            )
            transaction = repository.transactions()[0]
            mapper = CategoryMapper(repository.connection)
            portions = [("Income", Decimal("1500.00")), ("Other", Decimal("500.00"))]

            mapper.set_allocations(transaction, portions)

            self.assertEqual(mapper.allocations_for(transaction), portions)

    def test_deleting_category_keeps_cash_portion_as_uncategorized(self) -> None:
        narration = "NWD-416021XXXXXX2278-RH238301-BANGALORE"
        with tempfile.TemporaryDirectory() as temporary:
            repository = self.create_repository(Path(temporary) / "budget.sqlite3")
            self.addCleanup(repository.close)
            repository.import_transactions(
                [Transaction("2026-12-01", narration, Decimal("1000.00"), Decimal(0), "cash-2", Decimal("0"))],
                "statement.csv",
            )
            transaction = repository.transactions()[0]
            mapper = CategoryMapper(repository.connection)
            mapper.add_category("Temporary")
            mapper.set_allocations(
                transaction,
                [("Temporary", Decimal("400.00")), ("Groceries", Decimal("600.00"))],
            )

            self.assertTrue(mapper.delete_category("Temporary"))
            self.assertEqual(
                mapper.allocations_for(transaction),
                [("Uncategorized", Decimal("400.00")), ("Groceries", Decimal("600.00"))],
            )

    def test_deleting_category_reassigns_its_parties_to_uncategorized(self) -> None:
        first = "UPI-SAMPLE MERCHANT-REF100"
        second = "UPI-SAMPLE MERCHANT-REF200"
        with tempfile.TemporaryDirectory() as temporary:
            repository = self.create_repository(Path(temporary) / "budget.sqlite3")
            self.addCleanup(repository.close)
            mapper = CategoryMapper(repository.connection)
            mapper.add_category("Temporary Dining")
            mapper.assign(first, "Temporary Dining")

            self.assertTrue(mapper.delete_category("Temporary Dining"))
            self.assertEqual(mapper.category_for(second), "Uncategorized")
            self.assertNotIn("Temporary Dining", mapper.categories)

            reloaded_mapper = CategoryMapper(repository.connection)
            self.assertEqual(reloaded_mapper.category_for(first), "Uncategorized")
            self.assertNotIn("Temporary Dining", reloaded_mapper.categories)

    def test_deleting_default_category_persists_after_mapper_reload(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            repository = self.create_repository(Path(temporary) / "budget.sqlite3")
            self.addCleanup(repository.close)
            mapper = CategoryMapper(repository.connection)

            self.assertTrue(mapper.delete_category("Food & Dining"))

            reloaded_mapper = CategoryMapper(repository.connection)
            self.assertNotIn("Food & Dining", reloaded_mapper.categories)
            reloaded_mapper.add_category("Food & Dining")
            restored_mapper = CategoryMapper(repository.connection)
            self.assertIn("Food & Dining", restored_mapper.categories)

    def test_legacy_narration_mapping_migrates_to_party(self) -> None:
        first = "upi-jubilant foodworks l-ref100"
        second = "UPI-JUBILANT FOODWORKS L-ref200"
        with tempfile.TemporaryDirectory() as temporary:
            legacy_path = Path(temporary) / "category_mapper.json"
            repository = self.create_repository(Path(temporary) / "budget.sqlite3")
            self.addCleanup(repository.close)
            legacy_path.write_text(
                json.dumps({"categories": [], "mappings": {normalize_narration(first): "Food & Dining"}}),
                encoding="utf-8",
            )

            mapper = CategoryMapper(repository.connection, legacy_path)

            self.assertEqual(mapper.category_for(second), "Food & Dining")
            self.assertFalse(legacy_path.exists())
            self.assertIn("party:jubilant foodworks l", mapper.mappings)

    def test_encrypted_database_requires_password(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "encrypted.sqlite3"
            connection = EncryptedDatabase(path).create("a-strong-test-password")
            connection.close()

            with self.assertRaises(DatabasePasswordError):
                EncryptedDatabase(path).unlock("wrong-password")

            connection = EncryptedDatabase(path).unlock("a-strong-test-password")
            self.assertEqual(
                connection.execute("SELECT value FROM app_metadata WHERE name = 'format'").fetchone()[0],
                EncryptedDatabase.FORMAT_VERSION,
            )
            connection.close()
            plaintext = sqlite3.connect(path)
            with self.assertRaises(sqlite3.DatabaseError):
                plaintext.execute("SELECT name FROM sqlite_master").fetchall()
            plaintext.close()

    def test_legacy_plaintext_database_migrates(self) -> None:
        transaction = BankStatementParser().parse(PROJECT_ROOT / "resources" / "template_input.txt")[0]
        with tempfile.TemporaryDirectory() as temporary:
            source_path = Path(temporary) / "old.sqlite3"
            source = sqlite3.connect(source_path)
            source.execute(
                """CREATE TABLE transactions (
                    id INTEGER PRIMARY KEY, date TEXT, narration TEXT, debit TEXT,
                    credit TEXT, reference TEXT, balance TEXT, source TEXT
                )"""
            )
            source.execute("CREATE TABLE categories (name TEXT PRIMARY KEY)")
            source.execute("CREATE TABLE category_mappings (mapping_key TEXT PRIMARY KEY, category TEXT)")
            source.execute(
                "INSERT INTO transactions VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (1, transaction.date, transaction.narration, str(transaction.debit), str(transaction.credit), transaction.reference, str(transaction.balance), "old.csv"),
            )
            source.execute("INSERT INTO categories VALUES (?)", ("Food & Dining",))
            source.execute(
                "INSERT INTO category_mappings VALUES (?, ?)",
                ("party:sample shop", "Food & Dining"),
            )
            source.commit()
            source.close()

            connection = EncryptedDatabase(Path(temporary) / "new-encrypted.sqlite3").create("a-strong-test-password")
            repository = TransactionRepository(connection)
            mapper = CategoryMapper(connection)
            self.addCleanup(repository.close)

            imported = LegacyDatabaseMigrator().migrate(source_path, connection)

            self.assertEqual(imported, 2)
            self.assertEqual(len(repository.transactions()), 1)
            migrated_mapper = CategoryMapper(connection)
            self.assertIn("Food & Dining", migrated_mapper.categories)
            self.assertEqual(migrated_mapper.category_for("UPI-SAMPLE SHOP-REF1"), "Food & Dining")
            self.assertFalse(source_path.exists())


if __name__ == "__main__":
    unittest.main()