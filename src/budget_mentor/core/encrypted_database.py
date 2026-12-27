import os
from pathlib import Path

from sqlcipher3 import dbapi2 as sqlcipher


class DatabasePasswordError(ValueError):
    pass


class EncryptedDatabase:
    FORMAT_VERSION = "budget-mentor-sqlcipher-v1"

    def __init__(self, path: Path) -> None:
        self.path = path

    def create(self, password: str) -> sqlcipher.Connection:
        self._validate_password(password)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        descriptor = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
        os.close(descriptor)
        connection: sqlcipher.Connection | None = None
        try:
            connection = self._connect(password)
            connection.execute(
                "CREATE TABLE app_metadata (name TEXT PRIMARY KEY, value TEXT NOT NULL)"
            )
            connection.execute(
                "INSERT INTO app_metadata (name, value) VALUES (?, ?)",
                ("format", self.FORMAT_VERSION),
            )
            connection.commit()
            return connection
        except Exception:
            if connection is not None:
                connection.close()
            self.path.unlink(missing_ok=True)
            raise

    def unlock(self, password: str) -> sqlcipher.Connection:
        if not self.path.is_file():
            raise FileNotFoundError("The encrypted budget database does not exist.")
        connection = self._connect(password)
        try:
            row = connection.execute(
                "SELECT value FROM app_metadata WHERE name = ?", ("format",)
            ).fetchone()
            if row is None or row[0] != self.FORMAT_VERSION:
                raise DatabasePasswordError("Incorrect password or invalid database.")
        except (sqlcipher.DatabaseError, sqlcipher.OperationalError) as error:
            connection.close()
            raise DatabasePasswordError("Incorrect password or invalid database.") from error
        except Exception:
            connection.close()
            raise
        return connection

    @staticmethod
    def _validate_password(password: str) -> None:
        if len(password) < 8:
            raise ValueError("Use a password with at least 8 characters.")

    def _connect(self, password: str) -> sqlcipher.Connection:
        connection = sqlcipher.connect(str(self.path))
        escaped_password = password.replace("'", "''")
        connection.execute(f"PRAGMA key = '{escaped_password}'")
        connection.execute("PRAGMA cipher_memory_security = ON")
        return connection