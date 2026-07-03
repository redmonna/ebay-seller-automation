import os
import sys
import shutil
import argparse

from ebay_auth import load_config, run_login
from ebay_client import get_parsed_sales
from sheet_updater import LocalExcelUpdater, GoogleSheetsUpdater, SyncState

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
STATE_FILE = os.path.join(SCRIPT_DIR, "sync_state.json")


def check_config():
    config_path = os.path.join(SCRIPT_DIR, "config.json")
    if os.path.exists(config_path):
        return True
    template_path = os.path.join(SCRIPT_DIR, "config.json.template")
    print("Config file 'config.json' not found.")
    if os.path.exists(template_path):
        shutil.copy(template_path, config_path)
        print("Created config.json from the template. Edit it and fill in your API credentials.")
    return False


def build_updater(config, state):
    if config.get("google_sheets", {}).get("use_google_sheets", True):
        sheet_id = config["google_sheets"]["spreadsheet_id"]
        service_file = config["google_sheets"]["service_account_file"]
        if not os.path.isabs(service_file):
            service_file = os.path.join(SCRIPT_DIR, service_file)
        print(f"Using live Google Sheet sync (spreadsheet ID: {sheet_id})")
        return GoogleSheetsUpdater(sheet_id, service_file, state)

    excel_path = config["excel"]["file_path"]
    print(f"Using local Excel sync (file: {excel_path})")
    return LocalExcelUpdater(excel_path, state)


def run_sync(args):
    config = load_config()
    if not config:
        return 1

    state = SyncState(STATE_FILE)
    updater = build_updater(config, state)
    if not updater.load():
        print("Error: could not load the spreadsheet. Exiting.")
        return 1

    lookback_days = args.days or config.get("sync_settings", {}).get("days_to_look_back", 14)
    print(f"Fetching sales from the eBay Sell API for the last {lookback_days} days...")
    sales = get_parsed_sales(lookback_days)
    if not sales:
        print("No recent sales retrieved from eBay.")
        return 0

    counts = {"new": 0, "refreshed": 0, "unchanged": 0, "unmatched": 0, "ambiguous": 0}
    print("\n--- Processing eBay Sales ---")
    for sale in sales:
        print(f"\n'{sale['item_name']}' | SKU: '{sale['sku'] or '-'}' | "
              f"${sale['gross_sale']} on {sale['date_sold']}")
        try:
            outcome = updater.apply_sale(sale, dry_run=args.dry_run)
        except Exception as e:
            print(f"  [ERROR] Failed to update spreadsheet: {e}")
            outcome = "unmatched"
        counts[outcome] += 1

    if not args.dry_run:
        if isinstance(updater, LocalExcelUpdater) and (counts["new"] or counts["refreshed"]):
            updater.save()
        state.save()

    print("\n--- Sync Summary ---")
    print(f"Sales processed:      {len(sales)}")
    print(f"Newly matched:        {counts['new']}")
    print(f"Refreshed (fees/etc): {counts['refreshed']}")
    print(f"Already up to date:   {counts['unchanged']}")
    print(f"Unmatched:            {counts['unmatched']}")
    print(f"Ambiguous (skipped):  {counts['ambiguous']}")
    if args.dry_run:
        print("[DRY RUN COMPLETE] No changes were written.")
    return 0


def main():
    parser = argparse.ArgumentParser(
        description="Sync eBay sales, fees, and shipping label costs into a sales tracker spreadsheet")
    parser.add_argument("--login", action="store_true",
                        help="Authorize the app with the eBay seller account")
    parser.add_argument("--dry-run", action="store_true",
                        help="Show what would be updated without writing changes")
    parser.add_argument("--days", type=int,
                        help="Days of sales history to fetch (overrides config)")
    args = parser.parse_args()

    if not check_config():
        sys.exit(1)

    if args.login:
        config = load_config()
        sys.exit(0 if run_login(config) else 1)

    sys.exit(run_sync(args))


if __name__ == "__main__":
    main()
