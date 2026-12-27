# Budget Mentor

A local desktop app for importing bank statement CSVs, categorizing spending, and viewing monthly budget trends. The UI uses ttkbootstrap and Matplotlib; pandas reads statement files. Transaction data stays on this device; the app does not run a web server.

Business logic lives in `src/budget_mentor/core`; desktop screens and reusable widgets live in `src/budget_mentor/ui`.

## Run

Use Python 3.11 or newer with Tk support. SQLCipher uses the cross-platform `sqlcipher3` package rather than a Linux-only binding:

```bash
uv sync
uv run budget-mentor
```

The database starts empty. Use **Load statement** to import a `.csv` or `.txt` bank statement with Date, Narration, Debit Amount, Credit Amount, and Closing Balance columns. Re-imports are deduplicated.

Select a transaction to choose **Apply to party** (the shared category for transactions with that party) or **Only this transaction** (a one-transaction override). Enter plain-text notes in **Expense detail** and save them for the selected transaction; details appear in the table and export. Any transaction also has **Split amount**, where you can allocate its amount across categories; portions must add up to the full transaction amount. Expense splits appear under their assigned categories in the expense chart, and splits are exported as separate CSV rows. **Add category** extends the category list. Choose a category in the filter and use **Delete category** to remove it; its transactions become Uncategorized, and the deletion persists. The vertically scrollable dashboard shows each expense category's amount and share, followed by the searchable, filterable transaction table and the daily spending rhythm. **Export period** writes the selected period with categories and transaction details to a spreadsheet-friendly CSV.

## Local data

Transactions, categories, party-to-category mappings, transaction-specific overrides, transaction amount allocations, and transaction details are stored in the SQLCipher-encrypted `.budget_mentor.sqlite3` file at the project root. On first run, create a password of at least 8 characters; later runs require that password before opening any data. The password is not stored, so a forgotten password cannot be recovered.

On first unlock, an existing plaintext database from `~/.local/share/budget-mentor/transactions.sqlite3` and an existing `category_mapper.json` are migrated into the encrypted database. The old files are removed after successful migration. Set `XDG_DATA_HOME` to select the legacy data location to migrate.
