"""Offline tests for the matching and update logic.

Builds a small workbook with the same tab layouts as the real tracker, so no
eBay or Google credentials are needed. Run with pytest, or directly:

    python3 tests/test_sync_logic.py
"""
import os
import sys
import tempfile

import openpyxl

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sheet_updater import LocalExcelUpdater, SyncState, get_sheet_cols


def make_sale(order_id, title, sku="", shipping=0.0, line_item_id="li-1"):
    return {
        "order_id": order_id,
        "line_item_id": line_item_id,
        "date_sold": "2026-07-01",
        "item_name": title,
        "sku": sku,
        "quantity": 1,
        "gross_sale": 50.00,
        "platform_fees": 7.50,
        "ad_fees": 1.00,
        "shipping_label": shipping,
        "status": "Sold",
    }


def build_workbook(path):
    wb = openpyxl.Workbook()
    wb.remove(wb.active)

    def add_tab(name, items):
        ws = wb.create_sheet(name)
        cols, start_row = get_sheet_cols(name)
        for i, (item_name, sku, status) in enumerate(items):
            r = start_row + i
            ws.cell(row=r, column=cols["item_name"], value=item_name)
            ws.cell(row=r, column=cols["sku"], value=sku)
            ws.cell(row=r, column=cols["status"], value=status)

    add_tab("Main CM Center", [
        ("LEGO Minecraft 21163 The Redstone Battle", "Single", "Sold"),
        ("LEGO Star Wars 75257 Millennium Falcon", "Single", "Listed"),
    ])
    add_tab("Clothing", [
        ("Nike Vintage Windbreaker Jacket", "Single", "Listed"),
        ("Carhartt Detroit Jacket", "CLO-002", "Listed"),
    ])
    add_tab("Video Games", [
        ("Halo 3 Xbox 360 Complete", "Single", "Listed"),
        ("Halo 3 Xbox 360 Complete", "Single", "Listed"),
    ])
    wb.save(path)


class Harness:
    def __init__(self, tmpdir):
        self.xlsx = os.path.join(tmpdir, "tracker.xlsx")
        self.state_path = os.path.join(tmpdir, "sync_state.json")
        build_workbook(self.xlsx)

    def updater(self):
        u = LocalExcelUpdater(self.xlsx, SyncState(self.state_path))
        assert u.load()
        return u

    def sync(self, sale, dry_run=False):
        u = self.updater()
        outcome = u.apply_sale(sale, dry_run=dry_run)
        if not dry_run:
            u.save()
            u.state.save()
        return outcome

    def cell(self, sheet, row, field):
        wb = openpyxl.load_workbook(self.xlsx)
        cols, _ = get_sheet_cols(sheet)
        return wb[sheet].cell(row=row, column=cols[field]).value


def test_new_sale_matches_by_name():
    with tempfile.TemporaryDirectory() as tmp:
        h = Harness(tmp)
        outcome = h.sync(make_sale("order-1", "Nike Vintage Windbreaker Jacket Mens L Blue"))
        assert outcome == "new"
        assert h.cell("Clothing", 5, "status") == "Sold"
        assert h.cell("Clothing", 5, "gross_sale") == 50.00


def test_rerun_is_idempotent():
    with tempfile.TemporaryDirectory() as tmp:
        h = Harness(tmp)
        sale = make_sale("order-1", "Nike Vintage Windbreaker Jacket Mens L Blue")
        assert h.sync(sale) == "new"
        assert h.sync(sale) == "unchanged"


def test_shipping_label_bought_later_refreshes_sold_row():
    """The label is usually purchased after the sale — a later run must update
    the row even though it is already marked Sold."""
    with tempfile.TemporaryDirectory() as tmp:
        h = Harness(tmp)
        assert h.sync(make_sale("order-1", "Nike Vintage Windbreaker Jacket", shipping=0.0)) == "new"
        assert h.sync(make_sale("order-1", "Nike Vintage Windbreaker Jacket", shipping=8.45)) == "refreshed"
        assert h.cell("Clothing", 5, "shipping_label") == 8.45


def test_sold_rows_are_not_rematched():
    """A row already marked Sold (recorded manually) must not swallow a new sale."""
    with tempfile.TemporaryDirectory() as tmp:
        h = Harness(tmp)
        outcome = h.sync(make_sale("order-2", "LEGO Minecraft 21163 The Redstone Battle"))
        assert outcome == "unmatched"
        assert h.cell("Main CM Center", 6, "gross_sale") is None


def test_duplicate_titles_are_ambiguous_not_guessed():
    with tempfile.TemporaryDirectory() as tmp:
        h = Harness(tmp)
        outcome = h.sync(make_sale("order-3", "Halo 3 Xbox 360 Complete"))
        assert outcome == "ambiguous"
        assert h.cell("Video Games", 5, "status") == "Listed"
        assert h.cell("Video Games", 6, "status") == "Listed"


def test_two_identical_items_sell_into_separate_rows_with_skus():
    """With unique SKUs (eBay custom labels), duplicates resolve cleanly and the
    second sale lands in the second row instead of being dropped."""
    with tempfile.TemporaryDirectory() as tmp:
        h = Harness(tmp)
        wb = openpyxl.load_workbook(h.xlsx)
        cols, _ = get_sheet_cols("Video Games")
        wb["Video Games"].cell(row=5, column=cols["sku"], value="VG-001")
        wb["Video Games"].cell(row=6, column=cols["sku"], value="VG-002")
        wb.save(h.xlsx)

        assert h.sync(make_sale("order-4", "Halo 3 Xbox 360 Complete", sku="VG-001")) == "new"
        assert h.sync(make_sale("order-5", "Halo 3 Xbox 360 Complete", sku="VG-002")) == "new"
        assert h.cell("Video Games", 5, "status") == "Sold"
        assert h.cell("Video Games", 6, "status") == "Sold"


def test_short_names_do_not_substring_match():
    with tempfile.TemporaryDirectory() as tmp:
        h = Harness(tmp)
        # "Halo" is a substring of the Video Games rows, but far too short to trust
        assert h.sync(make_sale("order-6", "Halo")) == "unmatched"


def test_dry_run_writes_nothing():
    with tempfile.TemporaryDirectory() as tmp:
        h = Harness(tmp)
        outcome = h.sync(make_sale("order-1", "Nike Vintage Windbreaker Jacket"), dry_run=True)
        assert outcome == "new"
        assert h.cell("Clothing", 5, "status") == "Listed"
        assert not os.path.exists(h.state_path) or SyncState(h.state_path).data == {}


if __name__ == "__main__":
    failures = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"PASS {name}")
            except AssertionError as e:
                failures += 1
                print(f"FAIL {name}: {e}")
    sys.exit(1 if failures else 0)
