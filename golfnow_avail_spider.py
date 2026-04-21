import requests
import pandas as pd
import time
from datetime import datetime, timedelta
from bs4 import BeautifulSoup
from urllib3.util.retry import Retry
from requests.adapters import HTTPAdapter
import mysql.connector
import json

# ---------- CONFIG ----------
RADIUS_MILES = 100
# CONUS bounds; adjust if needed (add AK/HI separately if you want)
LAT_MIN, LAT_MAX = 24.5, 49.5
LON_MIN, LON_MAX = -124.8, -66.9
# Step < radius (~69 mi per 1° lat) to ensure overlap/coverage
LAT_STEP_DEG = 1.0
LON_STEP_DEG = 1.0

dates = [
    datetime.now().strftime('%b %d %Y'),
    (datetime.now() + timedelta(days=3)).strftime('%b %d %Y'),
    (datetime.now() + timedelta(days=7)).strftime('%b %d %Y')
]

collection_date_str = datetime.today().strftime('%Y-%m-%d')

def get_connection():
    return mysql.connector.connect(
        host="zburnside.mysql.pythonanywhere-services.com",
        user="zburnside",
        password="Bearsocks24!",   # ideally load from env var
        database="zburnside$golfnow"
    )


# --- session ---
def make_session():
    s = requests.Session()
    retries = Retry(
        total=5, connect=5, read=5,
        backoff_factor=0.7,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET", "POST"],
    )
    adapter = HTTPAdapter(max_retries=retries, pool_maxsize=50)
    s.mount("https://", adapter)
    s.mount("http://", adapter)
    s.headers.update({"user-agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"})
    return s

session = make_session()

# --- token ---
def get_verification_token(sess: requests.Session) -> str:
    print("Fetching verification token...")
    resp = sess.get("https://www.golfnow.com/tee-times/search", timeout=(5, 30))
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    tok = soup.find("input", {"name": "__RequestVerificationToken"})
    if tok and tok.has_attr("value"):
        return tok["value"]
    raise RuntimeError("Verification token not found")

session.headers["__requestverificationtoken"] = get_verification_token(session)
url = 'https://www.golfnow.com/api/tee-times/tee-time-results'
# --- headers dict (if you still pass headers=...) ---
headers = {
    "user-agent": session.headers["user-agent"],
    "__requestverificationtoken": session.headers["__requestverificationtoken"],
}

# ---------- GRID ----------
def us_grid(lat_min, lat_max, lon_min, lon_max, lat_step, lon_step):
    pts = []
    lat = lat_min
    while lat <= lat_max + 1e-9:
        lon = lon_min
        while lon <= lon_max + 1e-9:
            pts.append((round(lat, 4), round(lon, 4)))
            lon += lon_step
        lat += lat_step
    return pts

grid_points = us_grid(LAT_MIN, LAT_MAX, LON_MIN, LON_MAX, LAT_STEP_DEG, LON_STEP_DEG)

# ---------- FETCH ----------
def backoff_sleep(tries):
    time.sleep(min(0.5 * (2 ** (tries - 1)), 8.0))  # 0.5,1,2,4,8s cap

# ---------- HELPERS ----------
def _get_review_product_id(tt: dict):
    for k in ("reviewProductID", "reviewProductId", "productReviewId"):
        if isinstance(tt, dict) and k in tt and tt[k]:
            return tt[k]
    return None

def expand_tee_times(df: pd.DataFrame):
    expanded_rows = []
    if 'teeTimes' not in df.columns:
        return pd.DataFrame()

    for _, row in df.iterrows():
        facility_id = row.get('facilityId')
        facility_name = row.get('name')
        lat = row.get('latitude')
        lon = row.get('longitude')
        search_lat = row.get('SearchLat')
        search_lon = row.get('SearchLon')
        search_date = row.get('SearchDate')
        collected = row.get('collection_date')

        tee_list = row.get('teeTimes') or []
        if isinstance(tee_list, str):
            try:
                tee_list = json.loads(tee_list)
            except Exception:
                tee_list = []

        if isinstance(tee_list, list):
            for tt in tee_list:
                if not isinstance(tt, dict):
                    continue
                expanded_rows.append({
                    "facilityId": facility_id,
                    "facilityName": facility_name,
                    "facilityLatitude": lat,
                    "facilityLongitude": lon,
                    "SearchLat": search_lat,
                    "SearchLon": search_lon,
                    "SearchDate": search_date,
                    "collection_date": collected,
                    "teeTimeId": tt.get("id"),
                    "startDateTime": tt.get("startDateTime") or tt.get("startDateLocal"),
                    "greenFee": tt.get("greenFee"),
                    "cartFee": tt.get("cartFee"),
                    "price": tt.get("price") or tt.get("totalPrice"),
                    "holes": tt.get("holes"),
                    "playersMin": tt.get("playersMin"),
                    "playersMax": tt.get("playersMax"),
                    "isHotDeal": tt.get("isHotDeal"),
                    "rateType": tt.get("rateType"),
                    "currency": tt.get("currencyCode") or tt.get("currency"),
                    "reviewProductID": _get_review_product_id(tt),
                })
    return pd.DataFrame(expanded_rows)


def save_facilities(df: pd.DataFrame):
    if df.empty:
        return
    conn = get_connection()
    cursor = conn.cursor()
    insert_sql = """
        INSERT INTO courses (
            course_id, name, latitude, longitude,
            address_line1, city, state, postal_code,
            country, collection_date
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
    """
    rows = [
        (
            row.get("facilityId"),
            row.get("name"),
            row.get("latitude"),
            row.get("longitude"),
            row.get("addressLine1"),
            row.get("city"),
            row.get("state"),
            row.get("postalCode"),
            row.get("countryCode"),
            row.get("collection_date"),
        )
        for _, row in df.iterrows()
    ]
    cursor.executemany(insert_sql, rows)
    conn.commit()
    cursor.close()
    conn.close()
    print(f"  → Saved {len(rows)} facilities.")


def save_tee_times(df: pd.DataFrame):
    if df.empty:
        return
    conn = get_connection()
    cursor = conn.cursor()
    insert_sql = """
        INSERT INTO golfnow_availability (
            tee_time_id, course_id, date_collected, tee_date, tee_time,
            price, fee, players_available, lookahead_days, tee_time_count,
            is_hot_deal, review_product_id
        )
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
    """
    rows = [
        (
            row.get("teeTimeId"),
            row.get("facilityId"),
            row.get("collection_date"),
            str(row.get("startDateTime")).split("T")[0] if row.get("startDateTime") else None,
            str(row.get("startDateTime")).split("T")[1] if row.get("startDateTime") else None,
            row.get("price"),
            row.get("cartFee"),
            row.get("playersMax"),
            row.get("SearchDate"),
            1,
            row.get("isHotDeal"),
            row.get("reviewProductID"),
        )
        for _, row in df.iterrows()
    ]
    cursor.executemany(insert_sql, rows)
    conn.commit()
    cursor.close()
    conn.close()

    print(f"  → Saved {len(rows)} tee times.")

# ---------- MAIN ----------
def main():
    print(f"Starting crawl at {datetime.now()} — total grid points: {len(grid_points)}")
    for i, (lat, lon) in enumerate(grid_points, 1):
        for date in dates:
            print(f"[{i}/{len(grid_points)}] Fetching lat={lat}, lon={lon}, date={date}...")
            payload = {
                "Latitude": lat,
                "Longitude": lon,
                "Radius": RADIUS_MILES,
                "Date": date,
                "PageSize": 50,
                "PageNumber": 0,
                "SortBy": "Facilities.Distance",
                "SortDirection": "0",
                "Players": "0",
                "Holes": "0",
                "RateType": "all",
                "TimeMin": "0",
                "TimeMax": "24",
            }

            tries = 0
            while tries < 5:
                try:
                    r = session.post(url, json=payload, headers=headers, timeout=(5, 30))
                    r.raise_for_status()
                    data = r.json()
                    df = pd.json_normalize(data["facilityResults"])
                    if not df.empty:
                        df["SearchLat"] = lat
                        df["SearchLon"] = lon
                        df["SearchDate"] = date
                        df["collection_date"] = collection_date_str
                        print(f"  Found {len(df)} facilities.")
                        save_facilities(df)
                        tee_df = expand_tee_times(df)
                        print(f"  Expanded to {len(tee_df)} tee times.")
                        save_tee_times(tee_df)
                    else:
                        print("  No facilities found.")
                    break
                except Exception as e:
                    tries += 1
                    print(f"  Error (try {tries}/5): {e}")
                    time.sleep(min(0.5 * (2 ** (tries - 1)), 8.0))
                    if tries == 5:
                        print(f"  !!! Failed permanently at {lat},{lon} on {date}")

    print(f"Finished crawl at {datetime.now()}")

if __name__ == "__main__":
    main()
