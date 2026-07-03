# eBay Seller Automation

Automated bookkeeping for a small eBay reselling business. Pulls completed sales from the **eBay Sell APIs** (Fulfillment + Finances) and writes the sale date, gross price, final value fees, promoted listing fees, and shipping label costs into the correct row of a sales tracker — either a live **Google Sheet** or a local **Excel** workbook.

I built this with my son for his eBay reselling business. He tracks every item's purchase cost, listing date, and sale results in a spreadsheet to compute profit, ROI, and sell-through rate — and the tedious, error-prone part was hand-copying fees and shipping costs out of eBay after every sale. This tool eliminates that step.

## How it works

```mermaid
flowchart LR
    A[eBay Fulfillment API<br/>orders + pricing] --> C[Sync Engine]
    B[eBay Finances API<br/>fees + shipping labels] --> C
    C -->|match by SKU or title| D[(sync_state.json<br/>order ↔ row ledger)]
    C --> E[Google Sheets<br/>via service account]
    C --> F[Local Excel<br/>via openpyxl]
```

1. **Fetch** — orders from the last N days (paginated), with gross computed from the order's pricing summary so buyer sales tax that eBay collects and remits never inflates revenue. Fees and shipping label costs come from the Finances API and are allocated across an order's line items in proportion to price.
2. **Match** — each sale is matched to a spreadsheet row by SKU (eBay custom label) first, then by title. Matches are only written when they're *unambiguous*: if two rows could match, the sale is reported and skipped rather than guessed.
3. **Write & remember** — matched rows get status, date, and money columns filled in. A local `sync_state.json` ledger records which order landed in which row, which makes every run idempotent — and lets later runs **update fees on rows already marked Sold**. That matters because shipping labels are usually purchased a day or two *after* the sale; without it, label costs would never sync.

### Design decisions

- **A state ledger instead of extra spreadsheet columns.** The tracker's layout stays untouched (it's full of formulas), and the sync still gets order-level idempotency and late-arriving fee updates.
- **Never guess on ambiguity.** Resellers often carry duplicate items (cards, games). Two rows with the same title produce a warning that asks for a unique SKU, not a coin-flip write into the wrong row.
- **Formula-safe writes.** Dates are written as real dates (`USER_ENTERED` in Sheets, `datetime` in Excel) so downstream Days-on-Market and profit formulas keep working.
- **Read-only eBay scopes.** The app only requests `sell.fulfillment.readonly` and `sell.finances.readonly` — it can never modify listings or orders.

## Setup

Requires Python 3.9+.

```bash
pip install -r requirements.txt
cp config.json.template config.json
```

### 1. eBay API keys

1. Create a free account at the [eBay Developer Portal](https://developer.ebay.com) and generate a **Production** keyset.
2. Copy the **App ID (Client ID)** and **Cert ID (Client Secret)** into `config.json` under `ebay.client_id` / `ebay.client_secret`.
3. Under **User Consent**, find your **RuName** (eBay Redirect URL name — an eBay-assigned identifier, not a URL you invent) and put it in `ebay.ru_name`.

### 2. Google Sheets (live sync)

1. In the [Google Cloud Console](https://console.cloud.google.com), create a project and enable the **Google Sheets API**.
2. Create a **Service Account**, add a JSON key, and save it as `service_account.json` in this folder.
3. Share the tracker spreadsheet with the service account's email address as an **Editor**.
4. Put the spreadsheet ID (the long string in the sheet's URL between `/d/` and `/edit`) in `config.json` under `google_sheets.spreadsheet_id`.

*Prefer a local file? Set `google_sheets.use_google_sheets` to `false` and point `excel.file_path` at your `.xlsx`.*

## Usage

```bash
# One-time: authorize with the eBay seller account (tokens are stored locally,
# refresh automatically, and last ~18 months)
python3 main.py --login

# Preview what would change — always do this first
python3 main.py --dry-run

# Sync for real
python3 main.py

# Look further back than the configured window
python3 main.py --days 30
```

Every run prints a per-sale trace and a summary:

```text
--- Sync Summary ---
Sales processed:      3
Newly matched:        1
Refreshed (fees/etc): 1
Already up to date:   1
Unmatched:            0
Ambiguous (skipped):  0
```

### Scheduling

Run it daily with `cron` (or `launchd` on macOS):

```text
0 6 * * * cd /path/to/ebay-seller-automation && /usr/bin/python3 main.py >> sync.log 2>&1
```

## Tests

The matching and update logic is covered by offline tests that build a synthetic workbook — no API credentials needed:

```bash
python3 tests/test_sync_logic.py   # or: pytest tests/
```

Covered scenarios include: idempotent re-runs, shipping labels purchased after the sale updating an already-Sold row, duplicate titles refusing to guess, unique SKUs resolving duplicates, and dry-run writing nothing.

## Security notes

- `config.json`, `tokens.json`, `service_account.json`, and `sync_state.json` are gitignored — no credentials or personal data belong in the repo.
- The eBay tokens grant read-only access and can be revoked anytime from the eBay account's [third-party app permissions](https://accounts.ebay.com).

## License

[MIT](LICENSE)
