import requests
from datetime import datetime, timedelta, timezone

from ebay_auth import get_access_token, load_config


def _money(field):
    """Extract a float from an eBay {"value": "...", "currency": "..."} amount."""
    if not field:
        return 0.0
    try:
        return float(field.get("value", 0.0))
    except (TypeError, ValueError):
        return 0.0


class EbayClient:
    def __init__(self):
        self.token = get_access_token()
        config = load_config() or {}
        sandbox = config.get("ebay", {}).get("sandbox", False)
        self.base_url = "https://api.sandbox.ebay.com" if sandbox else "https://api.ebay.com"

    def _get(self, path, params=None):
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/json",
        }
        url = path if path.startswith("http") else f"{self.base_url}{path}"
        response = requests.get(url, headers=headers, params=params)
        if response.status_code != 200:
            print(f"eBay API error {response.status_code} on {url}: {response.text}")
            return None
        return response.json()

    def get_recent_orders(self, days_back=14):
        start = (datetime.now(timezone.utc) - timedelta(days=days_back)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        end = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")

        orders = []
        params = {
            "filter": f"creationdate:[{start}..{end}]",
            "limit": 100,
        }
        url = "/sell/fulfillment/v1/order"
        while url:
            data = self._get(url, params)
            if data is None:
                break
            orders.extend(data.get("orders", []))
            url = data.get("next")  # full URL for the next page, if any
            params = None
        return orders

    def get_order_fees(self, order_id):
        """Fees for one order from the Finances API.

        Only fees are taken from here — the SALE transaction amount can include
        buyer sales tax that eBay collects and remits, which would overstate the
        seller's gross. Gross comes from the order's pricingSummary instead.
        """
        fees = {"platform_fees": 0.0, "ad_fees": 0.0, "shipping_label": 0.0}
        data = self._get(
            "/sell/finances/v1/transaction",
            {"filter": f"orderId:{{{order_id}}}", "limit": 100},
        )
        if data is None:
            return fees

        for tx in data.get("transactions", []):
            tx_type = tx.get("transactionType")
            if tx_type == "SALE":
                for fee in tx.get("transactionFees", []):
                    amount = abs(_money(fee.get("amount")))
                    fee_type = fee.get("feeType", "")
                    if "PROMOTED" in fee_type or "AD_FEE" in fee_type or "ADVERTISING" in fee_type:
                        fees["ad_fees"] += amount
                    else:
                        fees["platform_fees"] += amount
            elif tx_type == "SHIPPING_LABEL":
                fees["shipping_label"] += abs(_money(tx.get("amount")))
            elif tx_type == "NON_SALE_CHARGE":
                fee_type = tx.get("feeType", "")
                if "AD_FEE" in fee_type or "PROMOTED" in fee_type:
                    fees["ad_fees"] += abs(_money(tx.get("amount")))
        return fees

    def get_parsed_sales(self, days_back=14):
        """Return one sale record per order line item, with the order's gross and
        fees allocated across line items in proportion to each item's price."""
        orders = self.get_recent_orders(days_back)
        print(f"Found {len(orders)} recent orders on eBay in the last {days_back} days.")

        sales = []
        for order in orders:
            if order.get("cancelStatus", {}).get("cancelState") == "CANCELED":
                continue

            order_id = order.get("orderId")
            line_items = order.get("lineItems", [])
            if not line_items:
                continue

            dt_raw = order.get("creationDate", "")
            fmt = "%Y-%m-%dT%H:%M:%S.%f%z" if "." in dt_raw else "%Y-%m-%dT%H:%M:%S%z"
            date_sold = datetime.strptime(dt_raw, fmt).strftime("%Y-%m-%d")

            # Gross = what the buyer paid the seller (items + shipping), excluding
            # sales tax that eBay collects and remits on the seller's behalf.
            pricing = order.get("pricingSummary", {})
            gross_order = _money(pricing.get("priceSubtotal")) + _money(pricing.get("deliveryCost"))

            fees = self.get_order_fees(order_id)

            line_totals = [_money(li.get("total")) for li in line_items]
            sum_totals = sum(line_totals)
            if gross_order == 0.0:
                gross_order = sum_totals

            for li, li_total in zip(line_items, line_totals):
                weight = (li_total / sum_totals) if sum_totals else (1.0 / len(line_items))
                sale = {
                    "order_id": order_id,
                    "line_item_id": li.get("lineItemId", ""),
                    "date_sold": date_sold,
                    "item_name": li.get("title", ""),
                    "sku": li.get("sku", ""),
                    "quantity": int(li.get("quantity", 1)),
                    "gross_sale": round(gross_order * weight, 2),
                    "platform_fees": round(fees["platform_fees"] * weight, 2),
                    "ad_fees": round(fees["ad_fees"] * weight, 2),
                    "shipping_label": round(fees["shipping_label"] * weight, 2),
                    "status": "Sold",
                }
                sales.append(sale)
        return sales


def get_parsed_sales(days_back=14):
    return EbayClient().get_parsed_sales(days_back)


if __name__ == "__main__":
    print("Testing eBay client... fetching sales for the last 30 days.")
    for sale in get_parsed_sales(30):
        print(f"  {sale['date_sold']}  {sale['item_name']} (SKU: {sale['sku'] or '-'}) | "
              f"gross ${sale['gross_sale']} | fees ${sale['platform_fees']} | "
              f"ads ${sale['ad_fees']} | label ${sale['shipping_label']}")
