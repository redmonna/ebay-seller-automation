import os
import json
import argparse
import sys
from ebay_auth import load_config
from ebay_client import get_parsed_sales
from sheet_updater import LocalExcelUpdater, GoogleSheetsUpdater

def check_config():
    config_template_path = os.path.join(os.path.dirname(__file__), "config.json.template")
    config_path = os.path.join(os.path.dirname(__file__), "config.json")
    
    if not os.path.exists(config_path):
        print(f"Config file 'config.json' not found.")
        if os.path.exists(config_template_path):
            print(f"Creating a template config.json. Please edit it and fill in your API credentials.")
            import shutil
            shutil.copy(config_template_path, config_path)
        else:
            print("Please create config.json with your credentials.")
        return False
    return True

def run_sync(args):
    config = load_config()
    if not config:
        print("Failed to load config.")
        return
        
    # 1. Initialize Sheet Updater based on config
    updater = None
    use_google = config.get("google_sheets", {}).get("use_google_sheets", True)
    
    if use_google:
        sheet_id = config["google_sheets"]["spreadsheet_id"]
        service_file = config["google_sheets"]["service_account_file"]
        # Absolute path relative to script directory if not absolute
        if not os.path.isabs(service_file):
            service_file = os.path.join(os.path.dirname(__file__), service_file)
            
        print(f"Using Live Google Sheet Sync (Spreadsheet ID: {sheet_id})")
        updater = GoogleSheetsUpdater(sheet_id, service_file)
    else:
        excel_path = config["excel"]["file_path"]
        print(f"Using Local Excel Sheet Sync (File: {excel_path})")
        updater = LocalExcelUpdater(excel_path)
        
    if not updater.load():
        print("Error: Could not load the spreadsheet. Exiting.")
        return
        
    # 2. Fetch sales from eBay
    lookback_days = args.days if args.days else config.get("sync_settings", {}).get("days_to_look_back", 14)
    print(f"Fetching sales from eBay Sell API for the last {lookback_days} days...")
    
    sales = get_parsed_sales(lookback_days)
    
    if not sales:
        print("No recent sales retrieved from eBay.")
        return
        
    # 3. Apply updates to spreadsheet
    match_by_sku = not args.name_only and config.get("sync_settings", {}).get("match_by_sku", True)
    
    success_count = 0
    fail_count = 0
    
    print("\n--- Processing eBay Sales ---")
    for sale in sales:
        title = sale["item_name"]
        sku = sale["sku"]
        price = sale["gross_sale"]
        
        print(f"\nProcessing: '{title}' | SKU: '{sku}' | Price: ${price}")
        
        try:
            matched = updater.update_sale(sale, match_by_sku=match_by_sku, dry_run=args.dry_run)
            if matched:
                success_count += 1
            else:
                print(f"  [WARNING] No match found in spreadsheet for eBay listing.")
                fail_count += 1
        except Exception as e:
            print(f"  [ERROR] Failed to update spreadsheet for item: {e}")
            fail_count += 1
            
    # 4. Save Excel if local
    if not use_google and not args.dry_run:
        updater.save()
        
    print("\n--- Sync Summary ---")
    print(f"Total Sales Processed: {len(sales)}")
    print(f"Matched & Updated:    {success_count}")
    print(f"Unmatched (Warnings):  {fail_count}")
    if args.dry_run:
        print("[DRY RUN COMPLETE] No actual changes were written to the sheet.")

def main():
    parser = argparse.ArgumentParser(description="eBay to Google Sheets/Excel Sales Tracker Sync Automation")
    parser.add_argument("--login", action="store_true", help="Authorize the app with Owen's eBay seller account")
    parser.add_argument("--dry-run", action="store_true", help="Fetch data and test sheet matching without writing changes")
    parser.add_argument("--days", type=int, help="Number of days to look back for sales (overrides config)")
    parser.add_argument("--name-only", action="store_true", help="Bypass SKU matching and match items strictly by name substrings")
    
    args = parser.parse_args()
    
    if args.login:
        if not check_config():
            sys.exit(1)
        # Import login function directly
        from ebay_auth import generate_auth_url, exchange_code_for_tokens
        config = load_config()
        auth_url = generate_auth_url(config)
        print("\n=== eBay OAuth Authorization Step ===")
        print("1. Open the following URL in your web browser:")
        print(f"\n{auth_url}\n")
        print("2. Sign in to Owen's eBay Seller Account and click 'Agree'.")
        print("3. You will be redirected to your configured redirect URL (ruName).")
        print("4. Copy the FULL URL of that redirect page or copy the code from the query string (e.g. ?code=...)")
        
        redirected_url = input("\nPaste the full redirect URL (or authorization code) here: ").strip()
        
        code = redirected_url
        if "code=" in redirected_url:
            from urllib.parse import urlparse, parse_qs
            parsed = urlparse(redirected_url)
            code = parse_qs(parsed.query).get("code", [None])[0]
            if not code:
                import re
                match = re.search(r"code=([^&]+)", redirected_url)
                if match:
                    code = match.group(1)
                    
        if not code:
            print("Error: Could not extract authorization code.")
            sys.exit(1)
            
        print("Exchanging authorization code for OAuth tokens...")
        tokens = exchange_code_for_tokens(config, code)
        if tokens:
            print("Authorization successful! You can now run standard syncs.")
            
    else:
        if not check_config():
            sys.exit(1)
        run_sync(args)

if __name__ == "__main__":
    main()
