import os
import json
import openpyxl
import gspread
from google.oauth2.service_account import Credentials

# Define column indices (1-indexed for both openpyxl and gspread)
# Excel column letters to 1-based index mapping:
# A=1, B=2, C=3, D=4, E=5, F=6, G=7, H=8, I=9, J=10, K=11, L=12, M=13, N=14, O=15, P=16, Q=17, R=18, S=19, T=20, U=21, V=22, W=23, X=24, Y=25, Z=26, AB=28, AC=29

# Main CM Center (has Category in J)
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

# Clothing (has Brand in B, Size in C)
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

# Standard Category Sheets (Electronics, Video Games, Decor, Cards, Books)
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

def get_sheet_type_and_cols(sheet_name):
    if sheet_name == "Main CM Center":
        return "main", COLS_MAIN
    elif sheet_name == "Clothing":
        return "clothing", COLS_CLOTHING
    elif sheet_name in ["Electronics", "Video Games", "Decor", "Cards", "Books"]:
        return "standard", COLS_STANDARD
    return None, None

def match_item(sheet_item_name, sheet_sku, ebay_item_name, ebay_sku, match_by_sku=True):
    # Try SKU match first (case-insensitive, stripped)
    if match_by_sku and ebay_sku and sheet_sku:
        ebay_sku_clean = str(ebay_sku).strip().lower()
        sheet_sku_clean = str(sheet_sku).strip().lower()
        if ebay_sku_clean == sheet_sku_clean and ebay_sku_clean not in ["single", "bulk", ""]:
            return True
            
    # Fallback to Item Name substring matching (case-insensitive)
    if sheet_item_name and ebay_item_name:
        sheet_name_clean = str(sheet_item_name).strip().lower()
        ebay_name_clean = str(ebay_item_name).strip().lower()
        
        # Check if one is a substring of the other (helps with long eBay titles)
        if sheet_name_clean in ebay_name_clean or ebay_name_clean in sheet_name_clean:
            return True
            
    return False

class LocalExcelUpdater:
    def __init__(self, file_path):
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
        
    def update_sale(self, sale, match_by_sku=True, dry_run=False):
        updated = False
        ebay_name = sale["item_name"]
        ebay_sku = sale["sku"]
        
        # Loop through inventory worksheets
        for sheet_name in self.wb.sheetnames:
            sheet_type, cols = get_sheet_type_and_cols(sheet_name)
            if not sheet_type:
                continue
                
            ws = self.wb[sheet_name]
            
            # Start scanning from row 5 or 6 depending on header
            start_row = 6 if sheet_type == "main" else 5
            
            for r in range(start_row, ws.max_row + 1):
                sheet_item_name = ws.cell(row=r, column=cols["item_name"]).value
                sheet_sku = ws.cell(row=r, column=cols["sku"]).value
                current_status = ws.cell(row=r, column=cols["status"]).value
                
                # Check if item matches and is not already marked Sold (or is Listed/Unlisted)
                if sheet_item_name and match_item(sheet_item_name, sheet_sku, ebay_name, ebay_sku, match_by_sku):
                    # We found a match!
                    print(f"Found match in Excel tab '{sheet_name}' Row {r}: '{sheet_item_name}' (Current Status: {current_status})")
                    
                    if current_status == "Sold":
                        print(f"  Row already marked 'Sold'. Skipping to prevent overwriting.")
                        return True # Already synced
                        
                    if not dry_run:
                        ws.cell(row=r, column=cols["status"], value="Sold")
                        ws.cell(row=r, column=cols["date_sold"], value=sale["date_sold"])
                        ws.cell(row=r, column=cols["gross_sale"], value=sale["gross_sale"])
                        ws.cell(row=r, column=cols["platform_fees"], value=sale["platform_fees"])
                        ws.cell(row=r, column=cols["ad_fees"], value=sale["ad_fees"])
                        ws.cell(row=r, column=cols["shipping_label"], value=sale["shipping_label"])
                        
                    updated = True
                    break
            if updated:
                break
        return updated

class GoogleSheetsUpdater:
    def __init__(self, spreadsheet_id, credentials_file):
        self.spreadsheet_id = spreadsheet_id
        self.credentials_file = credentials_file
        self.client = None
        self.spreadsheet = None
        
    def load(self):
        if not os.path.exists(self.credentials_file):
            print(f"Error: Google Service Account file {self.credentials_file} not found.")
            return False
            
        try:
            scopes = [
                'https://www.googleapis.com/auth/spreadsheets',
                'https://www.googleapis.com/auth/drive'
            ]
            creds = Credentials.from_service_account_file(self.credentials_file, scopes=scopes)
            self.client = gspread.authorize(creds)
            self.spreadsheet = self.client.open_by_key(self.spreadsheet_id)
            return True
        except Exception as e:
            print(f"Error connecting to Google Sheets API: {e}")
            return False
            
    def update_sale(self, sale, match_by_sku=True, dry_run=False):
        updated = False
        ebay_name = sale["item_name"]
        ebay_sku = sale["sku"]
        
        # Get all worksheets
        worksheets = self.spreadsheet.worksheets()
        
        for ws in worksheets:
            sheet_name = ws.title
            sheet_type, cols = get_sheet_type_and_cols(sheet_name)
            if not sheet_type:
                continue
                
            # Fetch all values to avoid API call rate limits
            rows = ws.get_all_values()
            
            # Start scanning from row 5 or 6 depending on header
            start_row_idx = 5 if sheet_type == "main" else 4 # 0-indexed in list
            
            for r_idx in range(start_row_idx, len(rows)):
                row = rows[r_idx]
                if len(row) < max(cols.values()):
                    continue
                    
                sheet_item_name = row[cols["item_name"] - 1]
                sheet_sku = row[cols["sku"] - 1]
                current_status = row[cols["status"] - 1]
                
                if sheet_item_name and match_item(sheet_item_name, sheet_sku, ebay_name, ebay_sku, match_by_sku):
                    row_num = r_idx + 1
                    print(f"Found match in Google Sheet '{sheet_name}' Row {row_num}: '{sheet_item_name}' (Current Status: {current_status})")
                    
                    if current_status == "Sold":
                        print(f"  Row already marked 'Sold'. Skipping.")
                        return True
                        
                    if not dry_run:
                        # Write cells individually or as batch
                        # 1-indexed for columns in gspread
                        updates = [
                            {"range": gspread.utils.rowcol_to_a1(row_num, cols["status"]), "values": [["Sold"]]},
                            {"range": gspread.utils.rowcol_to_a1(row_num, cols["date_sold"]), "values": [[sale["date_sold"]]]},
                            {"range": gspread.utils.rowcol_to_a1(row_num, cols["gross_sale"]), "values": [[sale["gross_sale"]]]},
                            {"range": gspread.utils.rowcol_to_a1(row_num, cols["platform_fees"]), "values": [[sale["platform_fees"]]]},
                            {"range": gspread.utils.rowcol_to_a1(row_num, cols["ad_fees"]), "values": [[sale["ad_fees"]]]},
                            {"range": gspread.utils.rowcol_to_a1(row_num, cols["shipping_label"]), "values": [[sale["shipping_label"]]]}
                        ]
                        ws.batch_update(updates)
                        
                    updated = True
                    break
            if updated:
                break
        return updated
