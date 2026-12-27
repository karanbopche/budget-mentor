from __future__ import annotations

import calendar
from collections.abc import Callable, Mapping, Sequence
from decimal import Decimal
import tkinter as tk
from typing import Literal, Protocol, cast

import ttkbootstrap as tb
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure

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


def _secondary_text_color(palette: ThemePalette) -> str:
    background = palette.bg.removeprefix("#")
    if len(background) == 6:
        red, green, blue = (int(background[index : index + 2], 16) for index in (0, 2, 4))
        if (red * 299 + green * 587 + blue * 114) / 1000 < 128:
            return palette.fg
    return palette.secondary


class MetricCard(tb.Frame):
    def __init__(self, master: tb.Frame, title: str) -> None:
        super().__init__(master, padding=(16, 14))
        tb.Label(self, text=title, bootstyle="secondary").pack(anchor="w")
        self.value_label = tb.Label(self, text="₹0.00", font=("TkDefaultFont", 16, "bold"))
        self.value_label.pack(anchor="w", pady=(7, 0))

    def update_value(self, value: str) -> None:
        self.value_label.configure(text=value)


class ScrollableFrame(tb.Frame):
    def __init__(self, master: tk.Widget, height: int | None = None) -> None:
        super().__init__(master)
        self.canvas = tk.Canvas(self, height=height or 1, highlightthickness=0, borderwidth=0)
        self.scrollbar = tb.Scrollbar(self, orient="vertical", command=self.canvas.yview, bootstyle="round")
        self.content = tb.Frame(self.canvas)
        self.window = self.canvas.create_window((0, 0), window=self.content, anchor="nw")
        self.canvas.configure(yscrollcommand=self.scrollbar.set, background=cast(ThemePalette, tb.Style().colors).bg)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.scrollbar.grid(row=0, column=1, sticky="ns")
        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(0, weight=1)
        self.content.bind("<Configure>", self._content_changed)
        self.canvas.bind("<Configure>", self._canvas_resized)

    def apply_theme(self) -> None:
        self.canvas.configure(background=cast(ThemePalette, tb.Style().colors).bg)

    def _content_changed(self, _event: tk.Event) -> None:
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _canvas_resized(self, event: tk.Event) -> None:
        self.canvas.itemconfigure(self.window, width=event.width)


class SpendingCharts(tb.Frame):
    def __init__(self, master: tb.Frame) -> None:
        super().__init__(master)
        self._totals: Mapping[str, float] = {}
        self._apply_palette()
        self.grid_columnconfigure(0, weight=1)
        self.category_panel = tb.Labelframe(self, text="Expense split by category", padding=(12, 9))
        self.category_panel.grid(row=0, column=0, sticky="ew")
        self.category_panel.grid_columnconfigure(1, weight=1)
        tb.Label(self.category_panel, text="See how spending is distributed across your categories.", bootstyle="secondary").grid(
            row=0, column=0, columnspan=2, sticky="w", padx=5, pady=(0, 5)
        )
        self.category_figure = Figure(figsize=(2.8, 2.3), dpi=100, facecolor=self.background, layout="constrained")
        self.category_axis = self.category_figure.subplots()
        self.category_canvas = FigureCanvasTkAgg(self.category_figure, master=self.category_panel)
        self.category_canvas.get_tk_widget().grid(row=1, column=0, sticky="nsew", padx=(4, 14), pady=4)
        self.category_list = ScrollableFrame(self.category_panel, height=205)
        self.category_list.grid(row=1, column=1, sticky="nsew", pady=4)
        self._category_columns = 1
        self.category_list.canvas.bind("<Configure>", self._category_list_resized, add="+")
        self.category_panel.grid_rowconfigure(1, weight=1)

    def update_data(self, totals: Mapping[str, float]) -> None:
        self._totals = dict(totals)
        self._draw_categories(totals)
        self.category_canvas.draw_idle()

    def apply_theme(self) -> None:
        self._apply_palette()
        self.category_figure.set_facecolor(self.background)
        self.category_list.apply_theme()
        self.update_data(self._totals)

    def _apply_palette(self) -> None:
        palette = cast(ThemePalette, tb.Style().colors)
        self.background = palette.bg
        self.foreground = palette.fg
        self.muted = _secondary_text_color(palette)

    def _category_list_resized(self, event: tk.Event) -> None:
        columns = max(1, (event.width - 12) // 300)
        if columns != self._category_columns:
            self._category_columns = columns
            self._draw_categories(self._totals)
            self.category_canvas.draw_idle()

    def _draw_categories(self, totals: Mapping[str, float]) -> None:
        self.category_axis.clear()
        self.category_axis.set_facecolor(self.background)
        for child in self.category_list.content.winfo_children():
            child.destroy()
        for column in range(self.category_list.content.grid_size()[0]):
            self.category_list.content.grid_columnconfigure(column, weight=0, uniform="")

        if totals:
            categories = sorted(totals.items(), key=lambda entry: entry[1], reverse=True)
            labels, values = zip(*categories)
            self.category_axis.pie(
                values,
                labels=None,
                colors=[CHART_COLORS[index % len(CHART_COLORS)] for index in range(len(values))],
                startangle=90,
                counterclock=False,
                wedgeprops={"width": 0.34, "edgecolor": self.background, "linewidth": 2},
            )
            total = sum(values)
            self.category_axis.text(0, 0.06, self._money(total), ha="center", va="center", fontsize=10, fontweight="bold", color=self.foreground)
            self.category_axis.text(0, -0.15, "total spent", ha="center", va="center", fontsize=8, color=self.muted)
            columns = min(self._category_columns, len(categories))
            for column in range(columns):
                self.category_list.content.grid_columnconfigure(column, weight=1, uniform="category")
            for index, (name, amount) in enumerate(categories):
                percentage = amount / total * 100 if total else 0
                row = tb.Frame(self.category_list.content, padding=(7, 4))
                row.grid(row=index // columns, column=index % columns, sticky="ew")
                row.grid_columnconfigure(0, weight=1)
                details = tb.Frame(row)
                details.grid(row=0, column=0, sticky="ew")
                details.grid_columnconfigure(0, weight=1)
                tb.Label(details, text=name, anchor="w").grid(row=0, column=0, sticky="ew")
                tb.Label(details, text=f"{self._money(amount)}  ·  {percentage:.1f}%", bootstyle="secondary").grid(
                    row=0, column=1, sticky="e", padx=(8, 0)
                )
                tb.Progressbar(
                    row,
                    maximum=100,
                    value=percentage,
                    bootstyle=("success" if index == 0 else "primary"),
                ).grid(row=1, column=0, sticky="ew", pady=(4, 0))
        else:
            self.category_axis.text(0.5, 0.5, "No expenses", ha="center", va="center", color=self.muted, transform=self.category_axis.transAxes)
            tb.Label(self.category_list.content, text="No expenses for this period.", bootstyle="secondary").grid(
                row=0, column=0, sticky="w", padx=10, pady=10
            )
        self.category_axis.set_aspect("equal")
        self.category_axis.axis("off")

    @staticmethod
    def _money(amount: float) -> str:
        return f"₹{Decimal(str(amount)):,.2f}"


class SpendingRhythm(tb.Frame):
    def __init__(self, master: tb.Frame) -> None:
        super().__init__(master)
        self.day_count = 31
        self.start_day = 1
        self.visible_days: int | None = None
        self.selected_month = "All months"
        self._updating_range = False
        self._daily: Mapping[int, float] = {}
        self._month = "All months"
        self._apply_palette()
        self.grid_columnconfigure(0, weight=1)
        self.daily_panel = tb.Labelframe(self, text="Spending rhythm", padding=(12, 9))
        self.daily_panel.grid(row=0, column=0, sticky="ew")
        self.daily_panel.grid_columnconfigure(0, weight=1)
        tb.Label(self.daily_panel, text="Daily outflow for the selected period.", bootstyle="secondary").grid(
            row=0, column=0, sticky="w", padx=5, pady=(0, 3)
        )
        self.daily_figure = Figure(figsize=(8, 2.2), dpi=100, facecolor=self.background, layout="constrained")
        self.daily_axis = self.daily_figure.subplots()
        self.daily_canvas = FigureCanvasTkAgg(self.daily_figure, master=self.daily_panel)
        self.daily_canvas.get_tk_widget().grid(row=1, column=0, sticky="ew", padx=8, pady=(0, 8))
        zoom_controls = tb.Frame(self.daily_panel)
        zoom_controls.grid(row=2, column=0, sticky="ew", padx=8, pady=(0, 7))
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

    def update_data(self, daily: Mapping[int, float], month: str) -> None:
        self._daily = dict(daily)
        self._month = month
        self._draw_daily(daily, month)
        self.daily_canvas.draw_idle()

    def apply_theme(self) -> None:
        self._apply_palette()
        self.daily_figure.set_facecolor(self.background)
        self.update_data(self._daily, self._month)

    def _apply_palette(self) -> None:
        palette = cast(ThemePalette, tb.Style().colors)
        self.background = palette.bg
        self.foreground = palette.fg
        self.muted = _secondary_text_color(palette)
        self.border = palette.border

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

class TransactionTable(tb.Frame):
    PAGE_SIZE = 100

    def __init__(
        self,
        master: tk.Widget,
        on_category: Callable[[Transaction, str], None],
        on_transaction_category: Callable[[Transaction, str], None],
        on_split: Callable[[Transaction], None],
        on_detail: Callable[[Transaction, str], None],
    ) -> None:
        super().__init__(master)
        self.on_category = on_category
        self.on_transaction_category = on_transaction_category
        self.on_split = on_split
        self.on_detail = on_detail
        self.counterparty_extractor = CounterpartyExtractor()
        self.entries: list[tuple[Transaction, str, str, str, str]] = []
        self.categories: list[str] = []
        self.period_count = 0
        self.page = 0
        self.selected_transaction: Transaction | None = None
        self.visible_rows: dict[str, tuple[Transaction, str, str, str, str]] = {}

        title_row = tb.Frame(self)
        title_row.pack(fill="x", padx=12, pady=(9, 6))
        tb.Label(title_row, text="Transactions").pack(side="left")
        self.count_label = tb.Label(title_row, text="")
        self.count_label.pack(side="right")

        table_frame = tb.Frame(self)
        table_frame.pack(fill="both", expand=True, padx=1, pady=(0, 1))
        table_frame.grid_columnconfigure(0, weight=1)
        table_frame.grid_rowconfigure(0, weight=1)
        columns = ("date", "counterparty", "narration", "kind", "amount", "balance", "category", "detail")
        self.tree = tb.Treeview(table_frame, columns=columns, show="headings", selectmode="browse", height=15, bootstyle="primary")
        column_specs: tuple[tuple[str, str, int, Literal["w", "center", "e"]], ...] = (
            ("date", "DATE", 95, "w"),
            ("counterparty", "PARTY", 190, "w"),
            ("narration", "NARRATION", 360, "w"),
            ("kind", "TYPE", 82, "center"),
            ("amount", "AMOUNT", 115, "e"),
            ("balance", "BALANCE", 120, "e"),
            ("category", "CATEGORY", 160, "w"),
            ("detail", "DETAIL", 220, "w"),
        )
        for key, title, width, anchor in column_specs:
            self.tree.heading(key, text=title)
            self.tree.column(key, width=width, minwidth=70, anchor=anchor, stretch=key == "narration")
        self.tree.grid(row=0, column=0, sticky="nsew")
        scrollbar = tb.Scrollbar(table_frame, orient="vertical", command=self.tree.yview, bootstyle="round")
        scrollbar.grid(row=0, column=1, sticky="ns")
        horizontal_scrollbar = tb.Scrollbar(
            table_frame,
            orient="horizontal",
            command=self.tree.xview,
            bootstyle="round",
        )
        horizontal_scrollbar.grid(row=1, column=0, sticky="ew")
        self.tree.configure(
            yscrollcommand=scrollbar.set,
            xscrollcommand=horizontal_scrollbar.set,
        )
        self.tree.bind("<<TreeviewSelect>>", self._on_selection)

        category_row = tb.Frame(self)
        category_row.pack(fill="x", padx=12, pady=(8, 4))
        tb.Label(category_row, text="Selected transaction:").pack(side="left", padx=(0, 6))
        self.selected_label = tb.Label(category_row, text="Select a transaction", anchor="w")
        self.selected_label.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.category_menu = tb.Combobox(category_row, values=[], width=22, state="readonly", bootstyle="primary")
        self.category_menu.pack(side="right", padx=(8, 6))
        self.apply_party_category_button = tb.Button(
            category_row,
            text="Apply to party",
            width=14,
            command=self._apply_category,
            state="disabled",
            bootstyle="success",
        )
        self.apply_party_category_button.pack(side="right")
        self.apply_transaction_category_button = tb.Button(
            category_row,
            text="Only this transaction",
            width=19,
            command=self._apply_transaction_category,
            state="disabled",
            bootstyle="primary",
        )
        self.apply_transaction_category_button.pack(side="right", padx=(0, 6))
        self.split_cash_button = tb.Button(
            category_row,
            text="Split amount",
            width=12,
            command=self._edit_split,
            state="disabled",
            bootstyle="secondary-outline",
        )
        self.split_cash_button.pack(side="right", padx=(0, 6))

        detail_row = tb.Frame(self)
        detail_row.pack(fill="x", padx=12, pady=(4, 4))
        tb.Label(detail_row, text="Expense detail:").pack(side="left", padx=(0, 6))
        self.detail_entry = tb.Entry(detail_row, bootstyle="primary")
        self.detail_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.save_detail_button = tb.Button(
            detail_row,
            text="Save detail",
            command=self._save_detail,
            state="disabled",
            bootstyle="secondary",
        )
        self.save_detail_button.pack(side="right")

        page_row = tb.Frame(self)
        page_row.pack(fill="x", padx=12, pady=(2, 10))
        self.page_label = tb.Label(page_row, text="")
        self.page_label.pack(side="left")
        self.next_button = tb.Button(page_row, text="Next", width=8, command=self.next_page, bootstyle="secondary")
        self.next_button.pack(side="right")
        self.previous_button = tb.Button(page_row, text="Previous", width=10, command=self.previous_page, bootstyle="secondary")
        self.previous_button.pack(side="right", padx=(0, 6))

    def render(
        self,
        entries: Sequence[tuple[Transaction, str, str, str, str]],
        categories: Sequence[str],
        period_count: int,
    ) -> None:
        self.entries = list(entries)
        self.categories = list(categories)
        self.period_count = period_count
        last_page = max(0, (len(self.entries) - 1) // self.PAGE_SIZE)
        self.page = min(self.page, last_page)
        self.category_menu.configure(values=self.categories)
        self._render_page()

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
        self.detail_entry.delete(0, "end")
        self.apply_party_category_button.configure(state="disabled")
        self.apply_transaction_category_button.configure(state="disabled")
        self.split_cash_button.configure(state="disabled")
        self.save_detail_button.configure(state="disabled")
        start = self.page * self.PAGE_SIZE
        end = min(start + self.PAGE_SIZE, len(self.entries))
        for index in range(start, end):
            transaction, category, counterparty, selected_category, detail = self.entries[index]
            item_id = str(index)
            date_label = f"{transaction.date[8:10]} {calendar.month_abbr[int(transaction.date[5:7])] }"
            self.tree.insert(
                "",
                "end",
                iid=item_id,
                values=(
                    date_label,
                    counterparty,
                    transaction.narration,
                    transaction.kind,
                    self._money(transaction.amount),
                    self._money(transaction.balance),
                    category,
                    detail,
                ),
            )
            self.visible_rows[item_id] = (transaction, category, counterparty, selected_category, detail)
        page_count = max(1, (len(self.entries) + self.PAGE_SIZE - 1) // self.PAGE_SIZE)
        self.count_label.configure(text=f"{len(self.entries)} shown · {self.period_count} in period")
        self.page_label.configure(text=f"Page {self.page + 1} of {page_count} · rows {start + 1 if self.entries else 0}-{end}")
        self.previous_button.configure(state="normal" if self.page > 0 else "disabled")
        self.next_button.configure(state="normal" if end < len(self.entries) else "disabled")

    def _on_selection(self, _event: tk.Event) -> None:
        selection = self.tree.selection()
        if not selection:
            return
        selected_row = self.visible_rows[selection[0]]
        transaction = selected_row[0]
        selected_category = selected_row[3]
        detail = selected_row[4]
        self.selected_transaction = transaction
        narration = transaction.narration
        self.selected_label.configure(text=narration if len(narration) <= 68 else narration[:65] + "…")
        self.category_menu.set(selected_category)
        self.detail_entry.delete(0, "end")
        self.detail_entry.insert(0, detail)
        self.apply_party_category_button.configure(state="normal")
        self.apply_transaction_category_button.configure(state="normal")
        self.split_cash_button.configure(state="normal" if transaction.amount > 0 else "disabled")
        self.save_detail_button.configure(state="normal")

    def _apply_category(self) -> None:
        if self.selected_transaction is None:
            return
        category = self.category_menu.get().strip()
        if category:
            self.on_category(self.selected_transaction, category)

    def _apply_transaction_category(self) -> None:
        if self.selected_transaction is None:
            return
        category = self.category_menu.get().strip()
        if category:
            self.on_transaction_category(self.selected_transaction, category)

    def _edit_split(self) -> None:
        if self.selected_transaction is not None:
            self.on_split(self.selected_transaction)

    def _save_detail(self) -> None:
        if self.selected_transaction is not None:
            self.on_detail(self.selected_transaction, self.detail_entry.get())

    def update_detail(self, transaction: Transaction, detail: str) -> None:
        self.entries = [
            (item, category, counterparty, selected_category, detail if item.id == transaction.id else current_detail)
            for item, category, counterparty, selected_category, current_detail in self.entries
        ]
        for item_id, row in tuple(self.visible_rows.items()):
            if row[0].id == transaction.id:
                updated_row = (*row[:4], detail)
                self.visible_rows[item_id] = updated_row
                self.tree.set(item_id, "detail", detail)

    @staticmethod
    def _money(amount: Decimal) -> str:
        return f"₹{amount:,.2f}"