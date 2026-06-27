# eBay Sales Tracker Sync Automation

This Python automation links your eBay seller account to your Google Sheets or Excel spreadsheet. It automatically pulls your sales, gross price, eBay final value fees, ad fees, and shipping costs from the eBay Sell API and updates the correct row in your sales tracker.

---

## Prerequisites & Installation

Make sure you have Python 3.x installed, then install the required libraries:

```bash
pip install requests openpyxl gspread google-auth
```

---

## 1. Setup Configuration

1.  In this folder, copy `config.json.template` and name it `config.json`.
2.  Open `config.json` and configure your credentials (see setup details below).

---

## 2. Obtain eBay API Keys

To connect to the eBay API, you need to register a free developer account:

1.  Go to the [eBay Developer Portal](https://developer.ebay.com) and create an account.
2.  Under **Application Keys**, click **Create a set of keys** for the **Production** environment.
3.  Copy the **App ID (Client ID)** and **Cert ID (Client Secret)** and paste them into `config.json` under `ebay.client_id` and `ebay.client_secret`.
4.  Set up your User Consent Redirect URI (**ruName**):
    *   Click on **User Consent** in the keys section.
    *   Find the **ruName (eBay Redirect URL)** generated for you. It will look like `https://signin.ebay.com/oauth2/consent` or a unique name like `Owen_Redmond-OwenRedmo-OwenBu-...`.
    *   Paste this `ruName` value into `config.json` under `ebay.ru_name`.

---

## 3. Obtain Google Sheets API Keys (Live Cloud Sync)

If you want the script to automatically update your live online Google Sheet:

1.  Go to the [Google Cloud Console](https://console.cloud.google.com).
2.  Create a new project (e.g. "Owen eBay Automation").
3.  Go to **APIs & Services > Library**, search for and enable the **Google Sheets API** and **Google Drive API**.
4.  Go to **APIs & Services > Credentials** and click **Create Credentials > Service Account**.
5.  Create the service account, then click on it and go to the **Keys** tab.
6.  Click **Add Key > Create New Key** and choose **JSON**. This downloads a file.
7.  Rename the downloaded file to `service_account.json` and place it in this folder.
8.  Open your browser and open your sales tracking Google Sheet.
9.  Click **Share** (top-right) and share it with the service account email (found inside `service_account.json`, e.g., `owen-ebay-automation@project-id.iam.gserviceaccount.com`) as an **Editor**.
10. Copy your Spreadsheet ID from the URL (the long string between `/d/` and `/edit`) and paste it into `config.json` under `google_sheets.spreadsheet_id`. Set `google_sheets.use_google_sheets` to `true`.

*(If you only want to update a local Excel file, set `google_sheets.use_google_sheets` to `false` and set `excel.use_local_excel` to `true` and check the file path.)*

---

## 4. Run the Automation

### Step 1: Initial Login (OAuth Authorization)
Run the script with the `--login` flag to authorize the script to read Owen's sales details:

```bash
python3 main.py --login
```

*   It will display a URL. Copy and open it in your web browser.
*   Log in to the eBay seller account and click **Agree** to authorize the app.
*   You will be redirected to your Redirect URI (it might look like a blank page). Copy the **full redirect URL** from your browser address bar.
*   Paste that full URL back into the terminal and press Enter. This will exchange the authorization code for security tokens and save them securely in `tokens.json`.

### Step 2: Run a Dry Run
Test if the script can pull sales from eBay and match them to items in the spreadsheet without writing any changes:

```bash
python3 main.py --dry-run
```

### Step 3: Run the Live Sync
Run the sync to download sales and write them directly into the spreadsheet:

```bash
python3 main.py
```

---

## Scheduling the Script

To make the automation run fully in the background (e.g., every day at midnight), you can schedule it on your Mac using `cron`:

1.  Open your Terminal and type `crontab -e`.
2.  Add a line to run the script daily at midnight:
    ```text
    0 0 * * * cd "/Users/Nathan/.gemini/antigravity/scratch/ebay-seller-automation" && /usr/bin/python3 main.py >> sync.log 2>&1
    ```
