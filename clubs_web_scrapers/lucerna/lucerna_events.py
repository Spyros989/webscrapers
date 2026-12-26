from datetime import datetime
import re
from urllib.parse import urljoin
from bs4 import BeautifulSoup
import pandas as pd
import requests
from pathlib import Path

# ----------------------------
# PATH CONFIG
# ----------------------------
HOME = Path.home()
DATA_DIR = HOME / "data" / "scrapers" / "cz_clubs_web_events" / "lucerna"
OUTPUT_DIR=DATA_DIR
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

OUTPUT_FILE = OUTPUT_DIR / "lucerna_events.csv"

# =========================
# CONFIGURATION
# =========================
timestamp = datetime.now().strftime("%Y-%m-%d")

base_url = "https://musicbar.cz/"
target_url = base_url+"cs/program/"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
    )
}

# =========================
# 1. COLLECT EVENT URLS
# =========================
session = requests.Session()
session.headers.update(HEADERS)

response_pages = session.get(target_url, timeout=30)
response_pages.encoding = "utf-8"
response_pages.raise_for_status()
urls = []
soup_pages = BeautifulSoup(response_pages.text, "html.parser")
program_items = soup_pages.find_all("a", class_="program-item")
for item in program_items:
    if item:
        full_url = item.get("href")
        # print(full_url)
        urls.append(full_url)
urls = list(dict.fromkeys(urls))
print(f"Found {len(urls)} URLs")
results=[]
for url in urls:
    response = session.get(url, timeout=30)
    response.encoding = "utf-8"
    response.raise_for_status()

    soup = BeautifulSoup(response.text, "lxml")
    card = soup.select_one("div.date-title-wrapper")

    if card:
        title_el = card.select_one("h1.section-header")
        date_el = card.select_one("div.date-public") or card.select_one("div.date")
        doors_el = card.select_one("div.doors")
        event_name = title_el.get_text(" ", strip=True) if title_el else None
        event_date = date_el.get_text(" ", strip=True) if date_el else None
        event_date = datetime.strptime(event_date, "%d/%m/%Y").strftime("%Y-%m-%d") if event_date else None
        event_time_raw = date_el.get("data-date") if date_el else None
        event_time = event_time_raw[11:] if event_time_raw else None
    else:
        event_name = None
        event_date = None
        event_time = None
#    print(event_name)
#    print(event_date)
#    print(event_time)

    fb_link = None
    fb_link_raw = soup.select_one("a.button.full-width.ico-facebook").get("href") if soup.select_one("a.button.full-width.ico-facebook") else None
    fb_link = re.sub(r"(facebook\.com/events/)(?:.+/)?(\d+)/?.*",r"\1\2/",fb_link_raw,) if fb_link_raw else None
#    print(fb_link)

    results.append({
        "event_name": event_name,
        "title": event_name,
        "event_date": event_date,
        "date": event_date,
        "event_time": event_time,
        "entrance_fee": None,
        "event_url": fb_link,
        "web_link": url,
        "snapshot_date": timestamp,
    })

# =========================
# 3. SAVE TO CSV
# =========================
df = pd.DataFrame(results)
# print(df.to_string(index=False))
df['venue_id']=99
df['status']='ok'
df['duration']=''
df['location']='Vodičkova 36, Prague, Czech Republic, 110 00'
# ===== COLUMN ORDER CONFIG =====
column_order = [
    "venue_id",
    "event_url",
    "event_name",
    "date",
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
df = df.dropna(subset=['event_url'])
df.to_csv(OUTPUT_FILE, index=False, encoding="utf-8-sig")
print(f"\nSaved {len(df)} events to {OUTPUT_FILE}")
