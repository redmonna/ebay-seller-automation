import os
import json
from datetime import datetime

import openpyxl
import gspread
from google.oauth2.service_account import Credentials

# Column maps are 1-indexed and mirror the tab layouts in the
# "Redmonna Command Center" workbook.

# Main CM Center: headers on row 4, data starts row 6
COLS_MAIN = {
    "item_name": 1,        # A
    "status": 4,           # D
    "sku": 8,              # H (Bulk or Single)
    "date_sold": 14,       # N
    "gross_sale": 15,      # O
    "platform_fees": 16,   # P
    "ad_fees": 17,         # Q
    "shipping_label": 18,  # R
}

# Clothing: extra Brand/Size columns shift everything right; data starts row 5
COLS_CLOTHING = {
    "item_name": 1,        # A
    "status": 6,           # F
    "sku": 10,             # J (Bulk or Single)
    "date_sold": 15,       # O
    "gross_sale": 16,      # P
    "platform_fees": 17,   # Q
    "ad_fees": 18,         # R
    "shipping_label": 19,  # S
}

# Standard category tabs (Cards, Decor, Books, Electronics, Video Games); data starts row 5
COLS_STANDARD = {
    "item_name": 1,        # A
    "status": 4,           # D
    "sku": 8,              # H (Bulk or Single)
    "date_sold": 13,       # M
    "gross_sale": 14,      # N
    "platform_fees": 15,   # O
    "ad_fees": 16,         # P
    "shipping_label": 17,  # Q
}

INVENTORY_SHEETS = [
    "Main CM Center", "Clothing", "Cards", "Decor",
    "Books", "Electronics", "Video Games",
]

# Values in the "Bulk or Single" column that are lot markers, not unique SKUs
GENERIC_SKUS = {"", "single", "bulk"}

# Substring name matches shorter than this are too likely to be coincidental
MIN_SUBSTRING_LEN = 10

# Fields the sync writes and later refreshes when eBay data changes
# (e.g. a shipping label bought days after the sale)
WRITTEN_FIELDS = ["date_sold", "gross_sale", "platform_fees", "ad_fees", "shipping_label"]


def get_sheet_cols(sheet_name):
    """Return (column_map, first_data_row) for an inventory tab, or (None, None)."""
    if sheet_name == "Main CM Center":
        return COLS_MAIN, 6
    if sheet_name == "Clothing":
        return COLS_CLOTHING, 5
    if sheet_name in ("Cards", "Decor", "Books", "Electronics", "Video Games"):
        return COLS_STANDARD, 5
    return None, None


def sku_matches(sheet_sku, ebay_sku):
    if not sheet_sku or not ebay_sku:
        return False
    a = str(ebay_sku).strip().lower()
    b = str(sheet_sku).strip().lower()
    if a in GENERIC_SKUS or b in GENERIC_SKUS:
        return False
    return a == b


def name_matches(sheet_item, ebay_title):
    if not sheet_item or not ebay_title:
        return False
    a = str(sheet_item).strip().lower()
    b = str(ebay_title).strip().lower()
    if a == b:
        return True
    if min(len(a), len(b)) >= MIN_SUBSTRING_LEN and (a in b or b in a):
        return True
    return False


def _values_equal(old, new):
    try:
        return abs(float(old) - float(new)) < 0.005
    except (TypeError, ValueError):
        return str(old) == str(new)


class SyncState:
    """Remembers which sheet row each eBay sale was written to, and what values
    were written. This makes the sync idempotent and lets later runs refresh
    fees/shipping on rows already marked Sold (shipping labels are usually
    purchased after the sale, so the first sync never sees their cost)."""

    def __init__(self, path):
        self.path = path
        self.data = {}
        if os.path.exists(path):
            with open(path, "r") as f:
                self.data = json.load(f)

    @staticmethod
    def key(sale):
        return f"{sale['order_id']}:{sale.get('line_item_id', '')}"

    def get(self, key):
        return self.data.get(key)

    def claimed_rows(self):
        return {(e["sheet"], e["row"]) for e in self.data.values()}

    def record(self, key, sheet, row, item_name, written):
        self.data[key] = {
            "sheet": sheet,
            "row": row,
            "item_name": item_name,
            "written": written,
        }

    def save(self):
        with open(self.path, "w") as f:
            json.dump(self.data, f, indent=2)


class BaseSheetUpdater:
    """Matching and update logic shared by the Excel and Google Sheets backends.

    Subclasses implement load(), read_rows() and write_fields().
    """

    def __init__(self, state):
        self.state = state

    def load(self):
        raise NotImplementedError

    def read_rows(self, sheet_name):
        """Yield (row_number, item_name, sku, status) for each data row."""
        raise NotImplementedError

    def write_fields(self, sheet_name, row, cols, values):
        """Write {field_name: value} to the given row."""
        raise NotImplementedError

    def apply_sale(self, sale, dry_run=False):
        """Sync one eBay sale into the workbook.

        Returns one of: "new", "refreshed", "unchanged", "unmatched", "ambiguous".
        """
        entry = self.state.get(SyncState.key(sale))
        if entry:
            return self._refresh(entry, sale, dry_run)
        return self._match_new(sale, dry_run)

    def _refresh(self, entry, sale, dry_run):
        sheet, row = entry["sheet"], entry["row"]
        cols, _ = get_sheet_cols(sheet)

        # Guard against the row having moved (e.g. rows inserted above it)
        current_name = self._item_name_at(sheet, row)
        if str(current_name or "").strip() != str(entry["item_name"]).strip():
            print(f"  [WARNING] Row {row} in '{sheet}' no longer holds "
                  f"'{entry['item_name']}' — re-matching from scratch.")
            return self._match_new(sale, dry_run)

        changed = {f: sale[f] for f in WRITTEN_FIELDS
                   if not _values_equal(entry["written"].get(f), sale[f])}
        if not changed:
            return "unchanged"

        print(f"  Refreshing '{sheet}' row {row}: {', '.join(changed)} changed on eBay.")
        if not dry_run:
            self.write_fields(sheet, row, cols, changed)
            entry["written"].update(changed)
        return "refreshed"

    def _match_new(self, sale, dry_run):
        claimed = self.state.claimed_rows()
        strong, weak = [], []

        for sheet in INVENTORY_SHEETS:
            cols, _ = get_sheet_cols(sheet)
            if not cols:
                continue
            for row, item_name, sku, status in self.read_rows(sheet):
                if not item_name or (sheet, row) in claimed:
                    continue
                candidate = (sheet, row, str(item_name).strip(), status)
                if sku_matches(sku, sale["sku"]):
                    strong.append(candidate)
                elif name_matches(item_name, sale["item_name"]):
                    weak.append(candidate)

        candidates = strong if strong else weak
        open_candidates = [c for c in candidates if str(c[3] or "").strip() != "Sold"]

        if len(open_candidates) == 1:
            sheet, row, item_name, _ = open_candidates[0]
            via = "SKU" if strong else "name"
            print(f"  Matched by {via} to '{sheet}' row {row}: '{item_name}'")
            written = {f: sale[f] for f in WRITTEN_FIELDS}
            if not dry_run:
                cols, _ = get_sheet_cols(sheet)
                self.write_fields(sheet, row, cols, dict(written, status="Sold"))
            self.state.record(SyncState.key(sale), sheet, row, item_name, written)
            return "new"

        if not open_candidates:
            if candidates:
                print(f"  [SKIPPED] Only matched rows already marked Sold "
                      f"(assuming recorded manually): "
                      f"{[(c[0], c[1]) for c in candidates]}")
            else:
                print("  [WARNING] No spreadsheet row matches this eBay sale.")
            return "unmatched"

        print(f"  [AMBIGUOUS] {len(open_candidates)} rows match — not writing. "
              f"Add a unique SKU (eBay custom label) to disambiguate:")
        for sheet, row, item_name, status in open_candidates:
            print(f"    - '{sheet}' row {row}: '{item_name}' ({status})")
        return "ambiguous"

    def _item_name_at(self, sheet_name, row):
        for r, item_name, _, _ in self.read_rows(sheet_name):
            if r == row:
                return item_name
        return None


class LocalExcelUpdater(BaseSheetUpdater):
    def __init__(self, file_path, state):
        super().__init__(state)
        self.file_path = file_path
        self.wb = None

    def load(self):
        if not os.path.exists(self.file_path):
            print(f"Error: Local Excel file {self.file_path} not found.")
            return False
        self.wb = openpyxl.load_workbook(self.file_path, data_only=False)
        return True

    def save(self):
        self.wb.save(self.file_path)
        print(f"Saved changes to local Excel file: {self.file_path}")

    def read_rows(self, sheet_name):
        if sheet_name not in self.wb.sheetnames:
            return
        cols, start_row = get_sheet_cols(sheet_name)
        ws = self.wb[sheet_name]
        for r in range(start_row, ws.max_row + 1):
            yield (
                r,
                ws.cell(row=r, column=cols["item_name"]).value,
                ws.cell(row=r, column=cols["sku"]).value,
                ws.cell(row=r, column=cols["status"]).value,
            )

    def write_fields(self, sheet_name, row, cols, values):
        ws = self.wb[sheet_name]
        for field, value in values.items():
            if field == "date_sold" and isinstance(value, str):
                # Write a real date so Days On Market formulas keep working
                value = datetime.strptime(value, "%Y-%m-%d")
            ws.cell(row=row, column=cols[field], value=value)


class GoogleSheetsUpdater(BaseSheetUpdater):
    def __init__(self, spreadsheet_id, credentials_file, state):
        super().__init__(state)
        self.spreadsheet_id = spreadsheet_id
        self.credentials_file = credentials_file
        self.spreadsheet = None
        self._worksheets = {}
        self._rows_cache = {}

    def load(self):
        if not os.path.exists(self.credentials_file):
            print(f"Error: Google Service Account file {self.credentials_file} not found.")
            return False
        try:
            creds = Credentials.from_service_account_file(
                self.credentials_file,
                scopes=["https://www.googleapis.com/auth/spreadsheets"],
            )
            client = gspread.authorize(creds)
            self.spreadsheet = client.open_by_key(self.spreadsheet_id)
            self._worksheets = {ws.title: ws for ws in self.spreadsheet.worksheets()}
            return True
        except Exception as e:
            print(f"Error connecting to Google Sheets API: {e}")
            return False

    def read_rows(self, sheet_name):
        ws = self._worksheets.get(sheet_name)
        if ws is None:
            return
        cols, start_row = get_sheet_cols(sheet_name)
        if sheet_name not in self._rows_cache:
            # One bulk read per tab per run keeps us well under API quotas
            self._rows_cache[sheet_name] = ws.get_all_values()
        for idx, row in enumerate(self._rows_cache[sheet_name]):
            r = idx + 1
            if r < start_row:
                continue

            def cell(col):
                return row[col - 1] if len(row) >= col else ""

            yield r, cell(cols["item_name"]), cell(cols["sku"]), cell(cols["status"])

    def write_fields(self, sheet_name, row, cols, values):
        ws = self._worksheets[sheet_name]
        updates = [
            {"range": gspread.utils.rowcol_to_a1(row, cols[field]), "values": [[value]]}
            for field, value in values.items()
        ]
        # USER_ENTERED so dates land as real dates, not text
        ws.batch_update(updates, value_input_option="USER_ENTERED")
        self._rows_cache.pop(sheet_name, None)
