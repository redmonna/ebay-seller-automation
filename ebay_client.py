import os
import json
import requests
from datetime import datetime, timedelta, timezone
from ebay_auth import get_access_token, load_config

def get_api_headers(token):
    return {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "Accept": "application/json"
    }

def get_recent_orders(days_back=14):
    token = get_access_token()
    if not token:
        return []
        
    config = load_config()
    sandbox = config["ebay"].get("sandbox", False)
    base_url = "https://api.sandbox.ebay.com" if sandbox else "https://api.ebay.com"
    
    headers = get_api_headers(token)
    
    # Calculate date filter (eBay API expects ISO-8601 UTC)
    start_date = (datetime.now(timezone.utc) - timedelta(days=days_back)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    end_date = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    
    # Filter by creation date range
    filter_param = f"creationdate:[{start_date}..{end_date}]"
    
    orders = []
    url = f"{base_url}/sell/fulfillment/v1/order"
    params = {
        "filter": filter_param,
        "limit": 50
    }
    
    try:
        response = requests.get(url, headers=headers, params=params)
        if response.status_code == 200:
            res_data = response.json()
            orders = res_data.get("orders", [])
        else:
            print(f"Error fetching orders from eBay: {response.status_code} - {response.text}")
    except Exception as e:
        print(f"Exception fetching orders: {e}")
        
    return orders

def get_order_finances(order_id):
    token = get_access_token()
    if not token:
        return {}
        
    config = load_config()
    sandbox = config["ebay"].get("sandbox", False)
    base_url = "https://api.sandbox.ebay.com" if sandbox else "https://api.ebay.com"
    
    headers = get_api_headers(token)
    url = f"{base_url}/sell/finances/v1/transaction"
    params = {
        "filter": f"orderId:{{{order_id}}}"
    }
    
    finances = {
        "platform_fees": 0.0,
        "ad_fees": 0.0,
        "shipping_label_cost": 0.0,
        "gross_sale": 0.0
    }
    
    try:
        response = requests.get(url, headers=headers, params=params)
        if response.status_code == 200:
            res_data = response.json()
            transactions = res_data.get("transactions", [])
            
            for tx in transactions:
                tx_type = tx.get("transactionType")
                amount_val = float(tx.get("amount", {}).get("value", 0.0))
                
                if tx_type == "SALE":
                    # Gross sale amount (positive value)
                    finances["gross_sale"] = amount_val
                    # Fees associated with the sale (FValue fee, processing fee, etc.)
                    # Note: transactionFees are usually negative in Finances API
                    for fee in tx.get("transactionFees", []):
                        fee_amount = float(fee.get("amount", {}).get("value", 0.0))
                        fee_type = fee.get("feeType", "")
                        if "PROMOTED" in fee_type or "ADVERTISING" in fee_type:
                            finances["ad_fees"] += abs(fee_amount)
                        else:
                            finances["platform_fees"] += abs(fee_amount)
                            
                elif tx_type == "SHIPPING_LABEL":
                    # Shipping label cost (usually negative in Finances API)
                    finances["shipping_label_cost"] += abs(amount_val)
                    
        else:
            # If the transaction endpoint fails or returns no transactions, we can fallback
            # to estimating fees (approx 13.25% + $0.30 for standard eBay category)
            # but let's log the error
            print(f"Error fetching transaction finances for order {order_id}: {response.status_code} - {response.text}")
    except Exception as e:
        print(f"Exception fetching order finances: {e}")
        
    return finances

def get_parsed_sales(days_back=14):
    orders = get_recent_orders(days_back)
    sales = []
    
    print(f"Found {len(orders)} recent orders on eBay in the last {days_back} days.")
    for idx, order in enumerate(orders):
        order_id = order.get("orderId")
        legacy_id = order.get("legacyOrderId")
        creation_date = order.get("creationDate")
        
        # Format the sale date to YYYY-MM-DD
        dt = datetime.strptime(creation_date, "%Y-%m-%dT%H:%M:%S.%f%z" if "." in creation_date else "%Y-%m-%dT%H:%M:%S%z")
        sale_date_str = dt.strftime("%Y-%m-%d")
        
        # Fetch exact financial details (fees, shipping labels)
        fin = get_order_finances(order_id)
        
        # Parse line items
        for item in order.get("lineItems", []):
            title = item.get("title")
            sku = item.get("sku", "")
            qty = int(item.get("quantity", 1))
            
            # If gross sale from transaction API is 0, fall back to line item total
            gross_sale = fin.get("gross_sale", 0.0)
            if gross_sale == 0.0:
                gross_sale = float(item.get("lineItemPaymentDetails", {}).get("total", {}).get("value", 0.0))
                
            # If multiple items in order, divide fees and shipping proportionally
            # (Simple distribution helper)
            num_items = sum(int(li.get("quantity", 1)) for li in order.get("lineItems", []))
            item_ratio = qty / num_items if num_items > 0 else 1.0
            
            sale_record = {
                "order_id": order_id,
                "legacy_id": legacy_id,
                "date_sold": sale_date_str,
                "item_name": title,
                "sku": sku,
                "quantity": qty,
                "gross_sale": round(gross_sale * item_ratio, 2),
                "platform_fees": round(fin.get("platform_fees", 0.0) * item_ratio, 2),
                "ad_fees": round(fin.get("ad_fees", 0.0) * item_ratio, 2),
                "shipping_label": round(fin.get("shipping_label_cost", 0.0) * item_ratio, 2),
                "status": "Sold"
            }
            sales.append(sale_record)
            print(f"  Parsed Sale {idx+1}: {title} (SKU: {sku}) | Price: {sale_record['gross_sale']} | Fees: {sale_record['platform_fees']} | Shipping: {sale_record['shipping_label']}")
            
    return sales

if __name__ == "__main__":
    # Test fetch
    print("Testing eBay client... fetching sales for last 30 days.")
    sales = get_parsed_sales(30)
    print(f"Total sales parsed: {len(sales)}")
