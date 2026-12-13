from bs4 import BeautifulSoup
import pandas as pd
import requests
from playwright.sync_api import sync_playwright
import time
from datetime import datetime
import re
from pathlib import Path
import os

print("SCRIPT:", os.path.abspath(__file__), flush=True)
print("VERSION: DOMCONTENTLOADED", flush=True)
# ----------------------------
# PATH CONFIG
# ----------------------------
HOME = Path.home()
DATA_DIR = HOME / "data" / "scrapers" / "cz_clubs_web_events" / "fleda"
OUTPUT_DIR=DATA_DIR
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

OUTPUT_FILE = OUTPUT_DIR / "fleda_events.csv"

# =========================
# CONFIGURATION
# =========================
timestamp = datetime.now().strftime("%Y-%m-%d")
base_url = "https://www.fleda.cz"
program_url = base_url + "/program"

def expand_short_url(short_url):
    try:
        # Send a HEAD request and follow all redirects to the final destination
        response = requests.head(short_url, allow_redirects=True, timeout=5)
        return response.url
    except requests.exceptions.RequestException as e:
        return f"Error resolving URL: {e}"

# =========================
# 1. GET EVENT URLS
# =========================
print("Fetching event list...")

response = requests.get(program_url, timeout=30)
response.encoding = "utf-8"
response.raise_for_status()

soup = BeautifulSoup(response.text, "lxml")
program = soup.find_all("div", class_="grid-12 items-center gap-y-3 border-b border-foreground/15 py-5 desktop:py-6")
event_urls = []
for product in program:
    link = product.find("a", class_="hover:text-accent")
    if link:
        event_urls.append(base_url + link.get("href", ""))
# Remove duplicate URLs while preserving order
event_urls = list(dict.fromkeys(event_urls))
counts = len(event_urls)
print(f"Found {counts} event URLs.")

# =========================
# 2. SCRAPE EVENT DETAILS
# =========================
results = []

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page()

    for idx, url in enumerate(event_urls, start=1):
        print(f"Checking ({idx}/{counts}): {url}")

        fb_link = None
        event_title = None
        event_date = None
        event_time = None
        event_price = None

        try:
            page.goto(
                url,
                wait_until="domcontentloaded",
                timeout=60000
            )

            # Wait for the event title to appear
            page.wait_for_selector("h1", timeout=60000)
            print("RUNNING FLEDA SCRAPER VERSION 2 - DOMCONTENTLOADED")
            html = page.content()
            soup = BeautifulSoup(html, "html.parser")

            # 1. Facebook link
            fb_div = soup.find("a",class_="mt-4 inline-flex items-center gap-2 rounded-full border-2 border-foreground px-4 py-2 font-display text-xs uppercase transition-colors hover:bg-foreground hover:text-background desktop:text-sm",)
            if fb_div and fb_div.get("href"):
                raw_fb_link = fb_div["href"].strip()           
                # 1. Expand short URLs FIRST so the regex can see the full https://facebook.com path
                expanded_link = expand_short_url(raw_fb_link)            
                # 2. Strip query parameters and normalize trailing slash
                clean_link = expanded_link.split("?")[0].rstrip("/") + "/"    
                # 3. Clean up messy event slugs (e.g., /events/event-name/12345/ -> /events/12345/)
                fb_link = re.sub(r'(facebook\.com/events/)(?:.+/)?(\d+)/?.*', r'\1\2/', clean_link)
            else:
                fb_link = 'N/A'
                
            # 2. Title, Date, Time, Price
            title_div = soup.find("div", class_="glow mx-4 flex flex-col items-center px-5 py-3 text-center text-white [--glow-blur:14px] tablet:mx-0 tablet:px-10 tablet:py-5 tablet:[--glow-blur:20px] desktop:px-14 desktop:py-7 desktop:[--glow-blur:28px] wide:px-16 wide:py-8")
            if title_div:
                h1 = title_div.find("h1")
                if h1:
                    event_title = h1.get_text(strip=True)

            # 1. Find the <dl> element (matching a unique combination of classes instead of the whole Tailwind string)
            dl = soup.find("dl", class_="grid-cols-[auto_1fr]")
            event_info = {}
            if dl:
                # 2. Pair every <dt> (key) with its corresponding <dd> (value)
                for dt, dd in zip(dl.find_all("dt"), dl.find_all("dd")):
                    key = dt.get_text(strip=True)
                    val = dd.get_text(strip=True)
                    event_info[key] = val

            # 3. Access your extracted fields safely with .get()
            event_date = datetime.strptime(event_info.get("Datum"), "%d/%m/%Y").strftime("%Y-%m-%d") 
            event_time = event_info.get("Začátek")
            event_price = event_info.get("Předprodej") # '390 Kč'
        except Exception as e:
            print(f"ERROR processing {url}: {e}")

        results.append({
            "title": event_title,
            "event_name": event_title,
            "date": event_date,
            "event_date": event_date,
            "event_time": event_time,
            "entrance_fee": event_price,
            "event_url": fb_link,
            "web_link": url,
            "snapshot_date": timestamp,
            "venue_id": 7,
            "location": "Štefánikova 24 60200 Brno, Czech Republic",
            "status":"ok",
            "duration": None
        })

        time.sleep(5)  # Sleep for 5 seconds between requests to avoid overwhelming the server

    browser.close()

df = pd.DataFrame(results)
# ===== COLUMN ORDER CONFIG =====
column_order = [
    "venue_id",
    "event_url",
    "date",
    "event_name",
    "title",
    "location",
    "status",
    "event_date",
    "event_time",
    "entrance_fee",
    "web_link",
    "duration",
    "snapshot_date"
]

# Reorder the DataFrame columns
df = df[column_order]
df_filter = df[df['event_url'] != 'N/A']
# =========================
# 3. SAVE TO CSV
# =========================
df_filter.to_csv(OUTPUT_FILE, index=False, encoding="utf-8-sig")
print(f"\nSaved {len(df_filter)} events to {OUTPUT_FILE}")
