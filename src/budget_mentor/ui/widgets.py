from __future__ import annotations

import calendar
from collections.abc import Callable, Mapping, Sequence
from decimal import Decimal
import tkinter as tk
from tkinter import ttk
from typing import Literal, Protocol, cast

import ttkbootstrap as tb
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure

from ..core.category_mapper import normalize_narration
from ..core.counterparty import CounterpartyExtractor
from ..core.models import Transaction


GREEN = "#197a68"
ORANGE = "#d77b4a"
CHART_COLORS = ["#197a68", "#e09a47", "#5387ae", "#d96f60", "#8a73a6", "#83a84e", "#48a2a0", "#c85b85"]


class ThemePalette(Protocol):
    bg: str
    fg: str
    secondary: str
    border: str


class MetricCard(tb.Frame):
    def __init__(self, master: tb.Frame, title: str) -> None:
        super().__init__(master, padding=(15, 11))
        tb.Label(self, text=title).pack(anchor="w")
        self.value_label = tb.Label(self, text="₹0.00")
        self.value_label.pack(anchor="w", pady=(4, 0))

    def update_value(self, value: str) -> None:
        self.value_label.configure(text=value)


class SpendingCharts(tb.Frame):
    def __init__(self, master: tb.Frame) -> None:
        super().__init__(master)
        self.day_count = 31
        self.start_day = 1
        self.visible_days: int | None = None
        self.selected_month = "All months"
        self._updating_range = False
        self._totals: Mapping[str, float] = {}
        self._daily: Mapping[int, float] = {}
        self._month = "All months"
        self._apply_palette()
        for column in range(2):
            self.grid_columnconfigure(column, weight=1, uniform="chart")
        self.category_panel = self._create_panel("Where it went", "Expense split by category", 0)
        self.daily_panel = self._create_panel("Spending rhythm", "Daily outflow for the selected period", 1)
        self.category_figure = Figure(figsize=(5, 1.8), dpi=100, facecolor=self.background, layout="constrained")
        self.category_axis = self.category_figure.subplots()
        self.category_canvas = FigureCanvasTkAgg(self.category_figure, master=self.category_panel)
        self.category_canvas.get_tk_widget().grid(row=2, column=0, sticky="ew", padx=8, pady=(0, 8))
        self.daily_figure = Figure(figsize=(5, 1.8), dpi=100, facecolor=self.background, layout="constrained")
        self.daily_axis = self.daily_figure.subplots()
        self.daily_canvas = FigureCanvasTkAgg(self.daily_figure, master=self.daily_panel)
        self.daily_canvas.get_tk_widget().grid(row=2, column=0, sticky="ew", padx=8, pady=(0, 8))
        zoom_controls = tb.Frame(self.daily_panel)
        zoom_controls.grid(row=3, column=0, sticky="ew", padx=8, pady=(0, 7))
        zoom_controls.grid_columnconfigure(2, weight=1)
        tb.Label(zoom_controls, text="Visible days").grid(row=0, column=0, padx=(0, 6))
        self.zoom_menu = tb.Combobox(
            zoom_controls,
            values=("7 days", "14 days", "21 days", "Full month"),
            state="readonly",
            width=11,
            bootstyle="primary",
        )
        self.zoom_menu.set("Full month")
        self.zoom_menu.grid(row=0, column=1, padx=(0, 8))
        self.zoom_menu.bind("<<ComboboxSelected>>", self._zoom_changed)
        self.day_scale = tb.Scale(
            zoom_controls,
            from_=1,
            to=1,
            orient="horizontal",
            command=self._start_changed,
            bootstyle="primary",
        )
        self.day_scale.grid(row=0, column=2, sticky="ew")
        self.day_range_label = tb.Label(zoom_controls, text="Days 1-31", width=12, anchor="e")
        self.day_range_label.grid(row=0, column=3, padx=(8, 0))

    def _create_panel(self, title: str, subtitle: str, column: int) -> tb.Labelframe:
        panel = tb.Labelframe(self, text=title, padding=(10, 7))
        panel.grid(row=0, column=column, sticky="ew", padx=(0 if column == 0 else 6, 6 if column == 0 else 0))
        panel.grid_columnconfigure(0, weight=1)
        tb.Label(panel, text=subtitle).grid(row=0, column=0, sticky="w", padx=5, pady=(0, 3))
        return panel

    def update_data(self, totals: Mapping[str, float], daily: Mapping[int, float], month: str) -> None:
        self._totals = dict(totals)
        self._daily = dict(daily)
        self._month = month
        self._draw_categories(totals)
        self._draw_daily(daily, month)
        self.category_canvas.draw_idle()
        self.daily_canvas.draw_idle()

    def apply_theme(self) -> None:
        self._apply_palette()
        self.category_figure.set_facecolor(self.background)
        self.daily_figure.set_facecolor(self.background)
        self.update_data(self._totals, self._daily, self._month)

    def _apply_palette(self) -> None:
        palette = cast(ThemePalette, tb.Style().colors)
        self.background = palette.bg
        self.foreground = palette.fg
        self.muted = palette.secondary
        self.border = palette.border

    def _draw_categories(self, totals: Mapping[str, float]) -> None:
        self.category_axis.clear()
        self.category_axis.set_facecolor(self.background)
        if totals:
            labels, values = zip(*sorted(totals.items(), key=lambda entry: entry[1], reverse=True))
            wedges, _ = self.category_axis.pie(
                values,
                labels=None,
                colors=[CHART_COLORS[index % len(CHART_COLORS)] for index in range(len(values))],
                startangle=90,
                counterclock=False,
                wedgeprops={"width": 0.34, "edgecolor": self.background, "linewidth": 2},
            )
            self.category_axis.text(0, 0.06, self._money(sum(values)), ha="center", va="center", fontsize=10, fontweight="bold", color=self.foreground)
            self.category_axis.text(0, -0.15, "total spent", ha="center", va="center", fontsize=8, color=self.muted)
            legend = [f"{name[:21]}  {amount / sum(values):.0%}" for name, amount in zip(labels[:7], values[:7])]
            self.category_axis.legend(wedges[:len(legend)], legend, loc="center left", bbox_to_anchor=(1.03, 0.5), frameon=False, fontsize=8, handlelength=0.8, handletextpad=0.5)
            if len(labels) > 7:
                self.category_axis.text(1.03, 0.03, f"+ {len(labels) - 7} more", transform=self.category_axis.transAxes, ha="left", va="bottom", fontsize=8, color=self.muted)
        else:
            self.category_axis.text(0.5, 0.5, "No expenses", ha="center", va="center", color=self.muted, transform=self.category_axis.transAxes)
        self.category_axis.set_title("BY CATEGORY", loc="left", fontsize=8, color=self.muted, pad=2)
        self.category_axis.set_aspect("equal")
        self.category_axis.axis("off")

    def _draw_daily(self, daily: Mapping[int, float], month: str) -> None:
        self.daily_axis.clear()
        self.daily_axis.set_facecolor(self.background)
        days = 31
        if month != "All months":
            year, month_number = (int(value) for value in month.split("-"))
            days = calendar.monthrange(year, month_number)[1]
        self.selected_month = month
        x_values = list(range(1, days + 1))
        self.daily_axis.bar(x_values, [daily.get(day, 0) for day in x_values], color=GREEN, width=0.72)
        if daily:
            peak_day = max(daily, key=lambda day: daily[day])
            self.daily_axis.bar([peak_day], [daily[peak_day]], color=ORANGE, width=0.72)
        self.daily_axis.set_title("DAILY OUTFLOW", loc="left", fontsize=8, color=self.muted, pad=2)
        self.daily_axis.spines[["top", "right", "left"]].set_visible(False)
        self.daily_axis.spines["bottom"].set_color(self.border)
        self.daily_axis.tick_params(axis="both", colors=self.muted, labelsize=7, length=0)
        self.day_count = days
        self.daily_axis.grid(axis="y", color=self.border, linewidth=0.6)
        self.daily_axis.set_axisbelow(True)
        self._apply_day_range()

    def _zoom_changed(self, _event: tk.Event | None = None) -> None:
        selected = self.zoom_menu.get()
        self.visible_days = None if selected == "Full month" else int(selected.split()[0])
        self.start_day = 1
        self._apply_day_range()
        self.daily_canvas.draw_idle()

    def _start_changed(self, value: str) -> None:
        if self._updating_range:
            return
        self.start_day = round(float(value))
        self._apply_day_range()
        self.daily_canvas.draw_idle()

    def _apply_day_range(self) -> None:
        window_size = min(self.visible_days or self.day_count, self.day_count)
        maximum_start = max(1, self.day_count - window_size + 1)
        self.start_day = min(max(self.start_day, 1), maximum_start)
        end_day = min(self.start_day + window_size - 1, self.day_count)
        self._updating_range = True
        self.day_scale.configure(from_=1, to=maximum_start, state="normal" if maximum_start > 1 else "disabled")
        self.day_scale.set(self.start_day)
        self._updating_range = False
        self.day_range_label.configure(text=f"Days {self.start_day}-{end_day}")
        self.daily_axis.set_xlim(self.start_day - 0.5, end_day + 0.5)
        days = list(range(self.start_day, end_day + 1))
        show_full_dates = self.visible_days is not None and window_size <= 14
        if show_full_dates and self.selected_month != "All months":
            month_name = calendar.month_abbr[int(self.selected_month[5:7])]
            labels = [f"{day:02d} {month_name}" for day in days]
        else:
            labels = [f"{day:02d}" for day in days]
        self.daily_axis.set_xticks(days)
        self.daily_axis.set_xticklabels(
            labels,
            rotation=40 if show_full_dates else 0,
            ha="right" if show_full_dates else "center",
        )

    @staticmethod
    def _money(amount: float) -> str:
        return f"₹{Decimal(str(amount)):,.2f}"


class TransactionTable(tb.Frame):
    PAGE_SIZE = 50

    def __init__(self, master: tk.Widget, on_category: Callable[[str, str], None]) -> None:
        super().__init__(master)
        self.on_category = on_category
        self.counterparty_extractor = CounterpartyExtractor()
        self.entries: list[tuple[Transaction, str, str]] = []
        self.categories: list[str] = []
        self.period_count = 0
        self.page = 0
        self.selected_transaction: Transaction | None = None
        self.visible_rows: dict[str, tuple[Transaction, str, str]] = {}

        title_row = tb.Frame(self)
        title_row.pack(fill="x", padx=12, pady=(9, 6))
        tb.Label(title_row, text="Transactions").pack(side="left")
        self.count_label = tb.Label(title_row, text="")
        self.count_label.pack(side="right")

        table_frame = tb.Frame(self)
        table_frame.pack(fill="both", expand=True, padx=1, pady=(0, 1))
        table_frame.grid_columnconfigure(0, weight=1)
        table_frame.grid_rowconfigure(0, weight=1)
        columns = ("date", "counterparty", "narration", "kind", "amount", "balance", "category")
        self.tree = tb.Treeview(table_frame, columns=columns, show="headings", selectmode="browse", height=6, bootstyle="primary")
        column_specs: tuple[tuple[str, str, int, Literal["w", "center", "e"]], ...] = (
            ("date", "DATE", 95, "w"),
            ("counterparty", "PARTY", 190, "w"),
            ("narration", "NARRATION", 360, "w"),
            ("kind", "TYPE", 82, "center"),
            ("amount", "AMOUNT", 115, "e"),
            ("balance", "BALANCE", 120, "e"),
            ("category", "CATEGORY", 160, "w"),
        )
        for key, title, width, anchor in column_specs:
            self.tree.heading(key, text=title)
            self.tree.column(key, width=width, minwidth=70, anchor=anchor, stretch=key == "narration")
        self.tree.grid(row=0, column=0, sticky="nsew")
        scrollbar = tb.Scrollbar(table_frame, orient="vertical", command=self.tree.yview, bootstyle="round")
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.tree.bind("<<TreeviewSelect>>", self._on_selection)

        category_row = tb.Frame(self)
        category_row.pack(fill="x", padx=12, pady=(8, 4))
        tb.Label(category_row, text="Selected narration:").pack(side="left", padx=(0, 6))
        self.selected_label = tb.Label(category_row, text="Select a transaction", anchor="w")
        self.selected_label.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.category_menu = tb.Combobox(category_row, values=[], width=22, state="readonly", bootstyle="primary")
        self.category_menu.pack(side="right", padx=(8, 6))
        self.apply_category_button = tb.Button(
            category_row,
            text="Apply category",
            width=16,
            command=self._apply_category,
            state="disabled",
            bootstyle="success",
        )
        self.apply_category_button.pack(side="right")

        page_row = tb.Frame(self)
        page_row.pack(fill="x", padx=12, pady=(2, 10))
        self.page_label = tb.Label(page_row, text="")
        self.page_label.pack(side="left")
        self.next_button = tb.Button(page_row, text="Next", width=8, command=self.next_page, bootstyle="secondary")
        self.next_button.pack(side="right")
        self.previous_button = tb.Button(page_row, text="Previous", width=10, command=self.previous_page, bootstyle="secondary")
        self.previous_button.pack(side="right", padx=(0, 6))

    def render(self, entries: Sequence[tuple[Transaction, str, str]], categories: Sequence[str], period_count: int) -> None:
        self.entries = list(entries)
        self.categories = list(categories)
        self.period_count = period_count
        last_page = max(0, (len(self.entries) - 1) // self.PAGE_SIZE)
        self.page = min(self.page, last_page)
        self.category_menu.configure(values=self.categories)
        self._render_page()

    def update_category(self, narration: str, category: str) -> None:
        normalized = normalize_narration(narration)
        party = self.counterparty_extractor.extract(narration)
        normalized_party = normalize_narration(party)

        def matches(transaction: Transaction, counterparty: str) -> bool:
            if party != CounterpartyExtractor.NOT_AVAILABLE:
                return normalize_narration(counterparty) == normalized_party
            return normalize_narration(transaction.narration) == normalized

        self.entries = [
            (transaction, category if matches(transaction, counterparty) else current_category, counterparty)
            for transaction, current_category, counterparty in self.entries
        ]
        for item_id, (transaction, current_category, counterparty) in tuple(self.visible_rows.items()):
            if matches(transaction, counterparty):
                self.tree.set(item_id, "category", category)
                self.visible_rows[item_id] = (transaction, category, counterparty)
        if self.selected_transaction and matches(
            self.selected_transaction,
            self.counterparty_extractor.extract(self.selected_transaction.narration),
        ):
            self.category_menu.set(category)

    def previous_page(self) -> None:
        if self.page > 0:
            self.page -= 1
            self._render_page()

    def next_page(self) -> None:
        if (self.page + 1) * self.PAGE_SIZE < len(self.entries):
            self.page += 1
            self._render_page()

    def _render_page(self) -> None:
        self.tree.delete(*self.tree.get_children())
        self.visible_rows.clear()
        self.selected_transaction = None
        self.selected_label.configure(text="Select a transaction")
        self.category_menu.set("")
        self.apply_category_button.configure(state="disabled")
        start = self.page * self.PAGE_SIZE
        end = min(start + self.PAGE_SIZE, len(self.entries))
        for index in range(start, end):
            transaction, category, counterparty = self.entries[index]
            item_id = str(index)
            date_label = f"{transaction.date[8:10]} {calendar.month_abbr[int(transaction.date[5:7])] }"
            self.tree.insert(
                "",
                "end",
                iid=item_id,
                values=(date_label, counterparty, transaction.narration, transaction.kind, self._money(transaction.amount), self._money(transaction.balance), category),
            )
            self.visible_rows[item_id] = (transaction, category, counterparty)
        page_count = max(1, (len(self.entries) + self.PAGE_SIZE - 1) // self.PAGE_SIZE)
        self.count_label.configure(text=f"{len(self.entries)} shown · {self.period_count} in period")
        self.page_label.configure(text=f"Page {self.page + 1} of {page_count} · rows {start + 1 if self.entries else 0}-{end}")
        self.previous_button.configure(state="normal" if self.page > 0 else "disabled")
        self.next_button.configure(state="normal" if end < len(self.entries) else "disabled")

    def _on_selection(self, _event: tk.Event) -> None:
        selection = self.tree.selection()
        if not selection:
            return
        transaction, category, _counterparty = self.visible_rows[selection[0]]
        self.selected_transaction = transaction
        narration = transaction.narration
        self.selected_label.configure(text=narration if len(narration) <= 68 else narration[:65] + "…")
        self.category_menu.set(category)
        self.apply_category_button.configure(state="normal")

    def _apply_category(self) -> None:
        if self.selected_transaction is None:
            return
        category = self.category_menu.get().strip()
        if category:
            self.on_category(self.selected_transaction.narration, category)

    @staticmethod
    def _money(amount: Decimal) -> str:
        return f"₹{amount:,.2f}"