from __future__ import annotations

import csv
import os
import tkinter as tk
from collections import defaultdict
from dataclasses import replace
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog

import ttkbootstrap as tb

from ..core import BankStatementParser, CategoryMapper, CounterpartyExtractor, EncryptedDatabase, Transaction, TransactionRepository
from .widgets import MetricCard, ScrollableFrame, SpendingCharts, SpendingRhythm, TransactionTable


def _app_directory() -> Path:
    data_home = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    directory = data_home / "budget-mentor"
    directory.mkdir(parents=True, exist_ok=True)
    return directory


class BudgetMentorApp:
    def __init__(self, root: tb.Window, repository: TransactionRepository, legacy_mapper_path: Path) -> None:
        self.root = root
        self.root.title("Budget Mentor")
        self.root.geometry("1280x900")
        self.root.minsize(960, 680)
        self.root.grid_rowconfigure(0, weight=1)
        self.root.grid_columnconfigure(0, weight=1)
        self.repository = repository
        self.style = tb.Style()
        self.mapper = CategoryMapper(self.repository.connection, legacy_mapper_path)
        self.statement_parser = BankStatementParser()
        self.counterparty_extractor = CounterpartyExtractor()

        self.all_transactions: list[Transaction] = self.repository.transactions()

        self.month = datetime.now().strftime("%Y-%m")
        self.search_text = ""
        self.category_filter = "All categories"
        self._build_ui()
        self._mousewheel_bindings = (
            self.root.bind("<MouseWheel>", self._scroll_with_mousewheel, add="+"),
            self.root.bind("<Button-4>", self._scroll_with_mousewheel, add="+"),
            self.root.bind("<Button-5>", self._scroll_with_mousewheel, add="+"),
        )
        self.refresh()
        self.root.protocol("WM_DELETE_WINDOW", self.close)

    def _build_ui(self) -> None:
        self.scrollable_page = ScrollableFrame(self.root)
        self.scrollable_page.grid(row=0, column=0, sticky="nsew")
        self.page = self.scrollable_page.content
        self.page.configure(padding=(20, 14))
        self.page.grid_columnconfigure(0, weight=1)

        heading = tb.Frame(self.page)
        heading.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        tb.Label(heading, text="Budget overview", font=("TkDefaultFont", 22, "bold")).pack(anchor="w")
        tb.Label(heading, text="A clear view of your income, spending, and transactions.", bootstyle="secondary").pack(anchor="w", pady=(3, 0))

        controls = tb.Frame(self.page)
        controls.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        tb.Label(controls, text="PERIOD").pack(side="left", padx=(0, 8))
        self.month_menu = tb.Combobox(controls, values=["All months"], state="readonly", width=16, bootstyle="primary")
        self.month_menu.pack(side="left")
        self.month_menu.bind("<<ComboboxSelected>>", lambda _event: self._month_changed(self.month_menu.get()))
        tb.Button(controls, text="Export period", command=self.export_period, bootstyle="secondary-outline").pack(side="left", padx=(12, 8))
        tb.Button(controls, text="Load statement", command=self.load_statement, bootstyle="success").pack(side="left", padx=(0, 16))
        tb.Label(controls, text="THEME").pack(side="left", padx=(0, 7))
        self.theme_menu = tb.Combobox(
            controls,
            values=self.style.theme_names(),
            state="readonly",
            width=20,
            bootstyle="primary",
        )
        self.theme_menu.set(self.style.theme_use())
        self.theme_menu.pack(side="left")
        self.theme_menu.bind("<<ComboboxSelected>>", lambda _event: self._theme_changed(self.theme_menu.get()))

        self.kpi_frame = tb.Frame(self.page)
        self.kpi_frame.grid(row=2, column=0, sticky="ew", pady=(0, 12))
        for column in range(4):
            self.kpi_frame.grid_columnconfigure(column, weight=1, uniform="kpi")
        self.kpi_values: dict[str, MetricCard] = {}
        for index, (key, label) in enumerate((("income", "MONEY IN"), ("spent", "MONEY OUT"), ("net", "NET FLOW"), ("balance", "LATEST BALANCE"))):
            card = MetricCard(self.kpi_frame, label)
            card.grid(row=0, column=index, sticky="ew", padx=(0 if index == 0 else 6, 0 if index == 3 else 6))
            self.kpi_values[key] = card

        charts = tb.Frame(self.page)
        charts.grid(row=3, column=0, sticky="ew", pady=(0, 12))
        charts.grid_columnconfigure(0, weight=1)
        self.charts = SpendingCharts(charts)
        self.charts.grid(row=0, column=0, sticky="ew")

        self.transaction_panel = tb.Labelframe(self.page, text="", padding=8)
        self.transaction_panel.grid(row=4, column=0, sticky="ew", pady=(0, 12))
        self.transaction_panel.grid_columnconfigure(0, weight=1)
        filter_row = tb.Frame(self.transaction_panel)
        filter_row.pack(fill="x", padx=15, pady=(0, 9))
        tb.Label(filter_row, text="Search").pack(side="left", padx=(0, 6))
        self.search_entry = tb.Entry(filter_row, width=32, bootstyle="primary")
        self.search_entry.pack(side="left", padx=(0, 8))
        self.search_entry.bind("<KeyRelease>", self._search_changed)
        self.filter_menu = tb.Combobox(filter_row, values=["All categories"], state="readonly", width=20, bootstyle="primary")
        self.filter_menu.pack(side="left")
        self.filter_menu.bind("<<ComboboxSelected>>", lambda _event: self._filter_changed(self.filter_menu.get()))
        tb.Button(filter_row, text="Add category", command=self.add_category, bootstyle="secondary-outline").pack(side="left", padx=(8, 0))
        self.delete_category_button = tb.Button(
            filter_row,
            text="Delete category",
            command=self.delete_category,
            state="disabled",
            bootstyle="danger-outline",
        )
        self.delete_category_button.pack(side="left", padx=(8, 0))
        self.transaction_table = TransactionTable(
            self.transaction_panel,
            self.assign_category,
            self.assign_transaction_category,
            self.edit_transaction_split,
            self.save_transaction_detail,
        )
        self.transaction_table.pack(fill="both", expand=True)

        rhythm = tb.Frame(self.page)
        rhythm.grid(row=5, column=0, sticky="ew", pady=(0, 12))
        rhythm.grid_columnconfigure(0, weight=1)
        self.spending_rhythm = SpendingRhythm(rhythm)
        self.spending_rhythm.grid(row=0, column=0, sticky="ew")

        footer = tb.Frame(self.page)
        footer.grid(row=6, column=0, sticky="ew")
        self.status_label = tb.Label(footer, text="")
        self.status_label.pack(side="left")
        tb.Label(footer, text="Data stays on this device").pack(side="right")

    def _scroll_with_mousewheel(self, event: tk.Event) -> str | None:
        widget = self.root.winfo_containing(event.x_root, event.y_root)
        scrollable: ScrollableFrame | None = None
        while widget is not None and widget is not self.root:
            if widget is self.transaction_table.tree:
                return None
            if isinstance(widget, ScrollableFrame):
                scrollable = widget
                break
            widget = widget.master
        if scrollable is None:
            scrollable = self.scrollable_page
        if event.num == 4:
            units = -1
        elif event.num == 5:
            units = 1
        else:
            units = -1 if event.delta > 0 else 1
        scrollable.canvas.yview_scroll(units, "units")
        return "break"

    def _month_transactions(self) -> list[Transaction]:
        if self.month == "All months":
            return self.all_transactions
        return [item for item in self.all_transactions if item.date[:7] == self.month]

    def _category(self, transaction: Transaction) -> str:
        return self.mapper.category_for_transaction(transaction)

    def _category_allocations(self, transaction: Transaction) -> list[tuple[str, Decimal]]:
        allocations = self.mapper.allocations_for(transaction)
        if allocations:
            return allocations
        return [(self._category(transaction), transaction.debit)]

    def refresh(self, reload_transactions: bool = False) -> None:
        if reload_transactions:
            self.all_transactions = self.repository.transactions()
        current_month = datetime.now().strftime("%Y-%m")
        months = sorted({current_month, *(item.date[:7] for item in self.all_transactions)}, reverse=True)
        month_options = ["All months", *months]
        if self.month not in month_options:
            self.month = current_month
        self.month_menu.configure(values=month_options)
        self.month_menu.set(self.month)
        category_options = [*self.mapper.categories, "Uncategorized"]
        filter_options = ["All categories", *category_options]
        self.filter_menu.configure(values=filter_options)
        if self.category_filter not in filter_options:
            self.category_filter = "All categories"
        self.filter_menu.set(self.category_filter)
        self._update_delete_category_button()

        period_transactions = self._month_transactions()
        spent = sum((item.debit for item in period_transactions), Decimal(0))
        income = sum((item.credit for item in period_transactions), Decimal(0))
        latest = max(self.all_transactions, key=lambda item: item.date) if self.all_transactions else None
        self.kpi_values["income"].update_value(self._money(income))
        self.kpi_values["spent"].update_value(self._money(spent))
        self.kpi_values["net"].update_value(self._money(income - spent))
        self.kpi_values["balance"].update_value(self._money(latest.balance if latest else Decimal(0)))
        self.refresh_transactions()
        self.refresh_charts()

    def refresh_transactions(self) -> None:
        transactions = self._month_transactions()
        entries: list[tuple[Transaction, str, str, str, str]] = []
        for transaction in transactions:
            category = self._category(transaction)
            allocations = self._category_allocations(transaction)
            categories = {allocation[0] for allocation in allocations}
            if self.category_filter != "All categories" and self.category_filter not in categories:
                continue
            if self.search_text and self.search_text not in transaction.narration.casefold():
                continue
            counterparty = self.counterparty_extractor.extract(transaction.narration)
            display_category = category
            if self.mapper.allocations_for(transaction):
                split_categories = dict.fromkeys(allocation[0] for allocation in allocations)
                display_category = f"Split: {' + '.join(split_categories)}"
            entries.append((transaction, display_category, counterparty, category, transaction.detail))
        self.transaction_table.render(entries, [*self.mapper.categories, "Uncategorized"], len(transactions))

    def refresh_charts(self) -> None:
        totals: dict[str, float] = defaultdict(float)
        daily: dict[int, float] = defaultdict(float)
        for transaction in self._month_transactions():
            if transaction.debit > 0:
                for category, amount in self._category_allocations(transaction):
                    totals[category] += float(amount)
                daily[int(transaction.date[8:10])] += float(transaction.debit)

        self.charts.update_data(totals)
        self.spending_rhythm.update_data(daily, self.month)

    def assign_category(self, transaction: Transaction, category: str) -> None:
        self.mapper.assign(transaction.narration, category)
        self.mapper.clear_transaction_override(transaction)
        self.status_label.configure(text=f"Saved {category} as the party default.")
        self.refresh_transactions()
        self.refresh_charts()

    def assign_transaction_category(self, transaction: Transaction, category: str) -> None:
        self.mapper.assign_transaction(transaction, category)
        self.status_label.configure(text=f"Saved {category} for this transaction only.")
        self.refresh()

    def save_transaction_detail(self, transaction: Transaction, detail: str) -> None:
        self.repository.update_detail(transaction, detail)
        self.all_transactions = [
            replace(item, detail=detail) if item.id == transaction.id else item
            for item in self.all_transactions
        ]
        self.transaction_table.update_detail(transaction, detail)
        self.status_label.configure(text="Saved transaction detail.")

    def edit_transaction_split(self, transaction: Transaction) -> None:
        allocations = self.mapper.allocations_for(transaction)
        if not allocations:
            allocations = [(self._category(transaction), transaction.amount)]

        dialog = tb.Toplevel(title="Split transaction amount")
        dialog.transient(self.root)
        dialog.resizable(False, False)
        dialog.grab_set()
        content = tb.Frame(dialog, padding=16)
        content.pack(fill="both", expand=True)
        tb.Label(
            content,
            text=f"Allocate the full transaction amount of {self._money(transaction.amount)}.",
        ).pack(anchor="w", pady=(0, 10))
        portions = tb.Frame(content)
        portions.pack(fill="x")
        tb.Label(portions, text="CATEGORY", width=25, anchor="w").grid(row=0, column=0, padx=(0, 8))
        tb.Label(portions, text="AMOUNT", width=16, anchor="w").grid(row=0, column=1, padx=(0, 8))
        rows: list[tuple[tb.Frame, tb.Combobox, tb.Entry]] = []
        category_options = [*self.mapper.categories, "Uncategorized"]

        def add_portion(category: str = "Uncategorized", amount: str = "") -> None:
            row = tb.Frame(portions)
            row.grid_columnconfigure(0, weight=1)
            row.grid(row=len(rows) + 1, column=0, columnspan=3, sticky="ew", pady=2)
            category_menu = tb.Combobox(
                row,
                values=category_options,
                state="readonly",
                width=25,
                bootstyle="primary",
            )
            category_menu.set(category)
            category_menu.pack(side="left", padx=(0, 8))
            amount_entry = tb.Entry(row, width=16)
            amount_entry.insert(0, amount)
            amount_entry.pack(side="left", padx=(0, 8))

            def remove_portion() -> None:
                rows.remove((row, category_menu, amount_entry))
                row.destroy()
                for index, row_parts in enumerate(rows, start=1):
                    remaining_row = row_parts[0]
                    remaining_row.grid_configure(row=index)

            tb.Button(
                row,
                text="Remove",
                command=remove_portion,
                bootstyle="danger-outline",
            ).pack(side="left")
            rows.append((row, category_menu, amount_entry))

        for category, amount in allocations:
            add_portion(category, str(amount))

        tb.Button(
            content,
            text="Add portion",
            command=add_portion,
            bootstyle="secondary-outline",
        ).pack(anchor="w", pady=(8, 12))

        def close_and_refresh(status: str) -> None:
            dialog.destroy()
            self.status_label.configure(text=status)
            self.refresh()

        def save_split() -> None:
            try:
                portions_to_save = [
                    (row_parts[1].get(), Decimal(row_parts[2].get().strip()))
                    for row_parts in rows
                ]
                self.mapper.set_allocations(transaction, portions_to_save)
            except (InvalidOperation, ValueError) as error:
                messagebox.showerror("Could not save split", str(error), parent=dialog)
                return
            close_and_refresh("Saved transaction category portions.")

        def clear_split() -> None:
            self.mapper.clear_allocations(transaction)
            close_and_refresh("Cleared the transaction split.")

        actions = tb.Frame(content)
        actions.pack(fill="x")
        tb.Button(actions, text="Clear split", command=clear_split, bootstyle="danger-outline").pack(side="left")
        tb.Button(actions, text="Save split", command=save_split, bootstyle="success").pack(side="right")
        tb.Button(
            actions,
            text="Cancel",
            command=dialog.destroy,
            bootstyle="secondary-outline",
        ).pack(side="right", padx=(0, 8))

    def add_category(self) -> None:
        category = simpledialog.askstring("Add category", "Category name:", parent=self.root)
        if category is None:
            return
        category = category.strip()
        if not category:
            return
        try:
            self.mapper.add_category(category)
        except ValueError as error:
            messagebox.showinfo("Category not added", str(error), parent=self.root)
            return
        self.status_label.configure(text=f"Added category: {category}.")
        self.refresh()

    def delete_category(self) -> None:
        category = self.filter_menu.get()
        if category in ("", "All categories", "Uncategorized"):
            return
        confirmed = messagebox.askyesno(
            "Delete category",
            f"Delete {category}? Transactions assigned to it will become Uncategorized.",
            parent=self.root,
        )
        if not confirmed:
            return
        if not self.mapper.delete_category(category):
            return
        if self.category_filter == category:
            self.category_filter = "All categories"
        self.status_label.configure(text=f"Deleted {category}; its transactions are now Uncategorized.")
        self.refresh()

    def _update_delete_category_button(self) -> None:
        category = self.filter_menu.get()
        can_delete = category in self.mapper.categories
        self.delete_category_button.configure(state="normal" if can_delete else "disabled")

    def load_statement(self) -> None:
        filename = filedialog.askopenfilename(
            parent=self.root,
            title="Load bank statement",
            filetypes=(("CSV and text statements", "*.csv *.txt"), ("All files", "*")),
        )
        if not filename:
            return
        try:
            transactions = self.statement_parser.parse(Path(filename))
            inserted = self.repository.import_transactions(transactions, Path(filename).name)
        except (OSError, UnicodeError, ValueError) as error:
            messagebox.showerror("Could not load statement", str(error), parent=self.root)
            return
        self.status_label.configure(text=f"Imported {inserted} new transactions ({len(transactions)} rows read).")
        self.refresh(reload_transactions=True)

    def export_period(self) -> None:
        filename = filedialog.asksaveasfilename(
            parent=self.root,
            title="Export categorized transactions",
            defaultextension=".csv",
            initialfile="budget-mentor-transactions.csv",
            filetypes=(("CSV files", "*.csv"),),
        )
        if not filename:
            return
        transactions = self._month_transactions()
        exported_rows = 0
        try:
            with Path(filename).open("w", encoding="utf-8-sig", newline="") as destination:
                writer = csv.writer(destination)
                writer.writerow(("Date", "Narration", "Type", "Debit Amount", "Credit Amount", "Category", "Detail", "Chq/Ref Number", "Closing Balance"))
                for transaction in transactions:
                    allocations = self.mapper.allocations_for(transaction)
                    if allocations:
                        for category, amount in allocations:
                            writer.writerow((
                                transaction.date,
                                transaction.narration,
                                transaction.kind,
                                amount if transaction.debit > 0 else Decimal(0),
                                amount if transaction.credit > 0 else Decimal(0),
                                category,
                                transaction.detail,
                                transaction.reference,
                                transaction.balance,
                            ))
                            exported_rows += 1
                    else:
                        writer.writerow((
                            transaction.date,
                            transaction.narration,
                            transaction.kind,
                            transaction.debit,
                            transaction.credit,
                            self._category(transaction),
                            transaction.detail,
                            transaction.reference,
                            transaction.balance,
                        ))
                        exported_rows += 1
        except OSError as error:
            messagebox.showerror("Could not export data", str(error), parent=self.root)
            return
        self.status_label.configure(
            text=f"Exported {exported_rows} rows for {len(transactions)} transactions to {Path(filename).name}."
        )

    def _month_changed(self, value: str) -> None:
        self.month = value
        self.refresh()

    def _theme_changed(self, value: str) -> None:
        self.style.theme_use(value)
        self.scrollable_page.apply_theme()
        self.charts.apply_theme()
        self.spending_rhythm.apply_theme()
        self.root.update_idletasks()

    def _filter_changed(self, value: str) -> None:
        self.category_filter = value
        self._update_delete_category_button()
        self.refresh_transactions()

    def _search_changed(self, _event: tk.Event) -> None:
        self.search_text = self.search_entry.get().strip().casefold()
        self.refresh_transactions()

    @staticmethod
    def _money(amount: Decimal) -> str:
        return f"₹{amount:,.2f}"

    def close(self) -> None:
        for sequence, binding_id in zip(("<MouseWheel>", "<Button-4>", "<Button-5>"), self._mousewheel_bindings):
            if binding_id:
                self.root.unbind(sequence, binding_id)
        self.repository.close()
        self.root.destroy()


def run() -> None:
    from .password_gate import DatabasePasswordGate

    root = tb.Window(themename="darkly")
    root.title("Budget Mentor")
    root.geometry("1280x900")
    root.minsize(960, 680)
    locked_panel = tb.Frame(root, padding=24)
    locked_panel.pack(expand=True)
    tb.Label(locked_panel, text="Budget Mentor").pack(pady=(0, 8))
    tb.Label(locked_panel, text="Unlock your database to view your budget.").pack()
    app_directory = _app_directory()
    database_path = Path(__file__).resolve().parents[3] / ".budget_mentor.sqlite3"

    def show_budget(repository: TransactionRepository) -> None:
        locked_panel.destroy()
        BudgetMentorApp(root, repository, app_directory / "category_mapper.json")

    gate = DatabasePasswordGate(
        root,
        EncryptedDatabase(database_path),
        app_directory / "transactions.sqlite3",
        app_directory / "category_mapper.json",
        show_budget,
    )
    root.mainloop()