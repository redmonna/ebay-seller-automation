import os
import json
import time
import base64
import requests
from urllib.parse import urlencode, quote

CONFIG_FILE = os.path.join(os.path.dirname(__file__), "config.json")
TOKENS_FILE = os.path.join(os.path.dirname(__file__), "tokens.json")

def load_config():
    if not os.path.exists(CONFIG_FILE):
        print(f"Error: {CONFIG_FILE} not found. Please copy config.json.template to config.json and fill in your credentials.")
        return None
    with open(CONFIG_FILE, "r") as f:
        return json.load(f)

def get_ebay_urls(sandbox=False):
    if sandbox:
        return {
            "auth": "https://auth.sandbox.ebay.com/oauth2/authorize",
            "token": "https://api.sandbox.ebay.com/identity/v1/oauth2/token"
        }
    else:
        return {
            "auth": "https://auth.ebay.com/oauth2/authorize",
            "token": "https://api.ebay.com/identity/v1/oauth2/token"
        }

def generate_auth_url(config):
    ebay_cfg = config["ebay"]
    sandbox = ebay_cfg.get("sandbox", False)
    urls = get_ebay_urls(sandbox)
    
    scopes = [
        "https://api.ebay.com/oauth/api_scope/sell.fulfillment.readonly",
        "https://api.ebay.com/oauth/api_scope/sell.finances.readonly"
    ]
    scope_str = " ".join(scopes)
    
    params = {
        "client_id": ebay_cfg["client_id"],
        "redirect_uri": ebay_cfg["ru_name"],
        "response_type": "code",
        "scope": scope_str,
        "prompt": "login"
    }
    
    return f"{urls['auth']}?{urlencode(params)}"

def exchange_code_for_tokens(config, auth_code):
    ebay_cfg = config["ebay"]
    sandbox = ebay_cfg.get("sandbox", False)
    urls = get_ebay_urls(sandbox)
    
    # Base64 encode client_id:client_secret
    auth_str = f"{ebay_cfg['client_id']}:{ebay_cfg['client_secret']}"
    auth_b64 = base64.b64encode(auth_str.encode("utf-8")).decode("utf-8")
    
    headers = {
        "Content-Type": "application/x-www-form-urlencoded",
        "Authorization": f"Basic {auth_b64}"
    }
    
    data = {
        "grant_type": "authorization_code",
        "code": auth_code,
        "redirect_uri": ebay_cfg["ru_name"]
    }
    
    response = requests.post(urls["token"], headers=headers, data=data)
    if response.status_code != 200:
        print(f"Error exchanging code: {response.status_code} - {response.text}")
        return None
        
    res_data = response.json()
    tokens = {
        "access_token": res_data["access_token"],
        "refresh_token": res_data["refresh_token"],
        "expires_at": time.time() + int(res_data["expires_in"]) - 60 # 1 minute buffer
    }
    
    with open(TOKENS_FILE, "w") as f:
        json.dump(tokens, f, indent=2)
    print("Tokens saved successfully to tokens.json.")
    return tokens

def refresh_access_token(config, refresh_token):
    ebay_cfg = config["ebay"]
    sandbox = ebay_cfg.get("sandbox", False)
    urls = get_ebay_urls(sandbox)
    
    auth_str = f"{ebay_cfg['client_id']}:{ebay_cfg['client_secret']}"
    auth_b64 = base64.b64encode(auth_str.encode("utf-8")).decode("utf-8")
    
    headers = {
        "Content-Type": "application/x-www-form-urlencoded",
        "Authorization": f"Basic {auth_b64}"
    }
    
    scopes = [
        "https://api.ebay.com/oauth/api_scope/sell.fulfillment.readonly",
        "https://api.ebay.com/oauth/api_scope/sell.finances.readonly"
    ]
    scope_str = " ".join(scopes)
    
    data = {
        "grant_type": "refresh_token",
        "refresh_token": refresh_token,
        "scope": scope_str
    }
    
    response = requests.post(urls["token"], headers=headers, data=data)
    if response.status_code != 200:
        print(f"Error refreshing token: {response.status_code} - {response.text}")
        return None
        
    res_data = response.json()
    
    # Read existing tokens to preserve refresh token if a new one is not returned
    tokens = {}
    if os.path.exists(TOKENS_FILE):
        with open(TOKENS_FILE, "r") as f:
            tokens = json.load(f)
            
    tokens["access_token"] = res_data["access_token"]
    if "refresh_token" in res_data:
        tokens["refresh_token"] = res_data["refresh_token"]
    tokens["expires_at"] = time.time() + int(res_data["expires_in"]) - 60
    
    with open(TOKENS_FILE, "w") as f:
        json.dump(tokens, f, indent=2)
    return tokens

def get_access_token():
    config = load_config()
    if not config:
        return None
        
    if not os.path.exists(TOKENS_FILE):
        print("Error: No token file found. Please run: python3 ebay_auth.py --login")
        return None
        
    with open(TOKENS_FILE, "r") as f:
        tokens = json.load(f)
        
    if time.time() >= tokens.get("expires_at", 0):
        print("Access token expired. Refreshing...")
        tokens = refresh_access_token(config, tokens["refresh_token"])
        if not tokens:
            print("Error: Failed to refresh token. Please re-run login.")
            return None
            
    return tokens["access_token"]

if __name__ == "__main__":
    import sys
    config = load_config()
    if not config:
        sys.exit(1)
        
    if len(sys.argv) > 1 and sys.argv[1] == "--login":
        auth_url = generate_auth_url(config)
        print("\n=== eBay OAuth Authorization Step ===")
        print("1. Open the following URL in your web browser:")
        print(f"\n{auth_url}\n")
        print("2. Sign in to Owen's eBay Seller Account and click 'Agree'.")
        print("3. You will be redirected to a blank page (or your redirect URL).")
        print("4. Copy the FULL URL of that redirect page or copy the code from the query string (e.g. ?code=...)")
        
        redirected_url = input("\nPaste the full redirect URL (or authorization code) here: ").strip()
        
        code = redirected_url
        if "code=" in redirected_url:
            # Extract code from URL
            from urllib.parse import urlparse, parse_qs
            parsed = urlparse(redirected_url)
            code = parse_qs(parsed.query).get("code", [None])[0]
            if not code:
                # Some versions of redirect strings might have code differently formatted
                import re
                match = re.search(r"code=([^&]+)", redirected_url)
                if match:
                    code = match.group(1)
                    
        if not code:
            print("Error: Could not extract authorization code from input.")
            sys.exit(1)
            
        print(f"Exchanging authorization code for access token...")
        tokens = exchange_code_for_tokens(config, code)
        if tokens:
            print("Login successful! You can now run the sync script.")
    else:
        print("eBay Auth Helper. To perform initial login, run: python3 ebay_auth.py --login")
        # Test getting access token
        token = get_access_token()
        if token:
            print("Current access token is valid and loaded.")
