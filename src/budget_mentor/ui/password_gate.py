from collections.abc import Callable
from pathlib import Path
from typing import Any

import ttkbootstrap as tb
from ..core import (
    CategoryMapper,
    EncryptedDatabase,
    LegacyDatabaseMigrator,
    TransactionRepository,
)


class DatabasePasswordGate(tb.Toplevel):
    def __init__(
        self,
        master: tb.Window,
        database: EncryptedDatabase,
        legacy_database_path: Path,
        legacy_mapper_path: Path,
        on_ready: Callable[[TransactionRepository], None],
    ) -> None:
        is_new_database = not database.path.exists()
        super().__init__(
            title="Secure Budget Mentor",
            size=(440, 330) if is_new_database else (440, 260),
            resizable=(False, False),
            transient=master,
        )
        self.database = database
        self.legacy_database_path = legacy_database_path
        self.legacy_mapper_path = legacy_mapper_path
        self.on_ready = on_ready
        self.is_new_database = is_new_database

        self.protocol("WM_DELETE_WINDOW", self.cancel)
        self.grab_set()

        panel = tb.Frame(self, padding=22)
        panel.pack(fill="both", expand=True)
        heading = "Create your encrypted budget" if self.is_new_database else "Unlock your budget"
        tb.Label(panel, text=heading).pack(anchor="w", pady=(0, 6))
        guidance = "Set a password of at least 8 characters." if self.is_new_database else "Enter the password for your encrypted database."
        tb.Label(panel, text=guidance).pack(anchor="w", pady=(0, 14))

        tb.Label(panel, text="Password").pack(anchor="w", pady=(0, 3))
        self.password_entry = tb.Entry(panel, show="*", bootstyle="primary")
        self.password_entry.pack(fill="x", pady=(0, 9))
        self.confirm_entry: tb.Entry | None = None
        if self.is_new_database:
            tb.Label(panel, text="Confirm password").pack(anchor="w", pady=(0, 3))
            self.confirm_entry = tb.Entry(panel, show="*", bootstyle="primary")
            self.confirm_entry.pack(fill="x", pady=(0, 9))

        self.status_label = tb.Label(panel, text="", wraplength=390)
        self.status_label.pack(fill="x", pady=(0, 4))
        button_text = "Create encrypted database" if self.is_new_database else "Unlock"
        self.submit_button = tb.Button(panel, text=button_text, command=self._submit, bootstyle="success")
        self.submit_button.pack(fill="x", pady=(3, 0))
        self.bind("<Return>", lambda _event: self._submit())
        self.after_idle(self.password_entry.focus_set)

    def _submit(self) -> None:
        password = self.password_entry.get()
        creating = not self.database.path.exists()
        if creating:
            try:
                self.database._validate_password(password)
            except ValueError as error:
                self.status_label.configure(text=str(error))
                return
            if self.confirm_entry is None or password != self.confirm_entry.get():
                self.status_label.configure(text="The passwords do not match.")
                return

        connection: Any = None
        repository: TransactionRepository | None = None
        try:
            connection = self.database.create(password) if creating else self.database.unlock(password)
            repository = TransactionRepository(connection)
            CategoryMapper(connection, self.legacy_mapper_path)
            LegacyDatabaseMigrator().migrate(self.legacy_database_path, connection)
            self.on_ready(repository)
        except Exception as error:
            if repository is not None:
                repository.close()
            elif connection is not None:
                connection.close()
            self.status_label.configure(text=str(error))
            if not creating:
                self.password_entry.delete(0, "end")
                self.password_entry.focus_set()
            return
        self.destroy()

    def cancel(self) -> None:
        self.master.destroy()