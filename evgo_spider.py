import requests
import pandas as pd
from datetime import datetime
import sqlite3
import os

def get_token():
    url = "https://identitytoolkit.googleapis.com/v1/accounts:signUp?key=AIzaSyBCbvHGwk1eFFDrf0T8WvLXL6mKL9C6Dx0"
    payload = {"returnSecureToken": True}
    r = requests.post(url, json=payload)
    r.raise_for_status()
    return r.json()["idToken"]

print("[1] Starting EVgo data scrape...")

bearer_token = get_token()

url = "https://api.prod.evgo.com/"
headers = {
    "Content-Type": "application/json",
    "authorization": f"Bearer {bearer_token}",
    "user-agent": "EVgoCharger/31 CFNetwork/3826.500.131 Darwin/24.5.0"
}

payload = {
    "operationName": "ListEvgoSitesForMobile",
    "query": """query ListEvgoSitesForMobile($input: EvgoSitesForMobileInput!) {
        getEvgoSitesForMobile(input: $input) {
            edges {
                altId
                displayName
                latitude
                longitude
                address1
                siteSummary {
                    available busy reserved in_maintenance unavailable unknown
                }
                maxPower {
                    power status
                }
            }
        }
    }""",
    "variables": {
        "input": {
            "distance": 5500,
            "latitude": 40.775434,
            "longitude": -73.95666,
            "outputKwMax": 350,
            "outputKwMin": 0,
            "plugAndCharge": False,
            "search": "California",
            "vehicleConnectorIds": [1, 2, 3, 5]
        }
    }
}

response = requests.post(url, headers=headers, json=payload)
if response.status_code != 200:
    print(f"[2] API request failed with status {response.status_code}")
    exit()

print("[2] API request successful.")
r = response.json()

print("[3] Parsing and formatting data...")

if 'data' not in r or 'getEvgoSitesForMobile' not in r['data'] or 'edges' not in r['data']['getEvgoSitesForMobile']:
    print("[ERROR] Unexpected response structure:")
    print(r)
    exit()

records = []
now = datetime.utcnow().isoformat()
for site in r['data']['getEvgoSitesForMobile']['edges']:
    summary = site.get("siteSummary", {})
    power = site.get("maxPower", [{}])[0]
    records.append({
        "site_id": site["altId"],
        "site_name": site["displayName"],
        "latitude": site["latitude"],
        "longitude": site["longitude"],
        "address": site.get("address1"),
        "available": summary.get("available", 0),
        "busy": summary.get("busy", 0),
        "reserved": summary.get("reserved", 0),
        "in_maintenance": summary.get("in_maintenance", 0),
        "unavailable": summary.get("unavailable", 0),
        "unknown": summary.get("unknown", 0),
        "power_kw": power.get("power", None),
        "power_status": power.get("status", None),
        "collection_time": now
    })

df = pd.DataFrame(records)
df['in_use'] = df['busy'] + df['reserved']
df['not_in_use'] = df[['available', 'in_maintenance', 'unavailable', 'unknown']].sum(axis=1)
df['total'] = df['in_use'] + df['not_in_use']

print(f"[4] Parsed {len(df)} sites. Sample:")
print(df[['site_name', 'available', 'busy', 'reserved', 'in_use', 'not_in_use', 'total']].head())

print("[5] Connecting to SQLite database...")

db_path = "/home/zburnside/EVGO/evgo_availability.db"
os.makedirs(os.path.dirname(db_path), exist_ok=True)
conn = sqlite3.connect(db_path, timeout=10)
cur = conn.cursor()
cur.execute("PRAGMA journal_mode=WAL;")

cur.execute("""
CREATE TABLE IF NOT EXISTS evgo_sites (
    site_id TEXT PRIMARY KEY,
    site_name TEXT,
    latitude REAL,
    longitude REAL,
    address TEXT,
    power_kw REAL,
    power_status TEXT
)
""")

cur.execute("""
CREATE TABLE IF NOT EXISTS evgo_daily (
    site_id TEXT,
    collection_time TEXT,
    available INTEGER,
    busy INTEGER,
    reserved INTEGER,
    in_maintenance INTEGER,
    unavailable INTEGER,
    unknown INTEGER,
    in_use INTEGER,
    not_in_use INTEGER,
    total INTEGER,
    PRIMARY KEY (site_id, collection_time),
    FOREIGN KEY (site_id) REFERENCES evgo_sites(site_id)
)
""")
print("[6] Tables verified.")

print("[7] Updating site metadata...")
site_inserted = 0
for _, row in df.iterrows():
    cur.execute("""
        INSERT OR IGNORE INTO evgo_sites (
            site_id, site_name, latitude, longitude, address, power_kw, power_status
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
    """, (
        row['site_id'], row['site_name'], row['latitude'], row['longitude'],
        row['address'], row['power_kw'], row['power_status']
    ))
    site_inserted += cur.rowcount

print("[8] Inserting availability data...")
avail_inserted = 0
for _, row in df.iterrows():
    cur.execute("""
        INSERT OR IGNORE INTO evgo_daily (
            site_id, collection_time, available, busy, reserved,
            in_maintenance, unavailable, unknown, in_use, not_in_use, total
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        row['site_id'], row['collection_time'], row['available'], row['busy'],
        row['reserved'], row['in_maintenance'], row['unavailable'], row['unknown'],
        row['in_use'], row['not_in_use'], row['total']
    ))
    avail_inserted += cur.rowcount

conn.commit()
conn.close()

print(f"[9] {site_inserted} new site records inserted.")
print(f"[10] {avail_inserted} availability records inserted.")
print("[11] Done.")
