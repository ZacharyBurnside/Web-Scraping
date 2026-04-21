import requests
import pandas as pd
from bs4 import BeautifulSoup
import mysql.connector
from mysql.connector import Error
from datetime import datetime, timedelta
from urllib3.util.retry import Retry
from requests.adapters import HTTPAdapter
import time

collection_date = datetime.today().strftime('%Y-%m-%d')

# --- session + retries ---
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
    s.headers.update({
        "user-agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)",
        "accept": "application/json, text/plain, */*"
    })
    return s

session = make_session()

# --- token tied to same session ---
def get_verification_token(sess: requests.Session) -> str:
    resp = sess.get("https://www.golfnow.com/tee-times/search", timeout=(5, 30))
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    tok = soup.find("input", {"name": "__RequestVerificationToken"})
    if tok and tok.has_attr("value"):
        return tok["value"]
    raise RuntimeError("Verification token not found")

session.headers["__requestverificationtoken"] = get_verification_token(session)

# --- db connection ---
def get_connection():
    return mysql.connector.connect(
        host="zburnside.mysql.pythonanywhere-services.com",
        user="zburnside",
        password="Bearsocks24!",
        database="zburnside$golfnow"
    )

# --- parse summary JSON ---
def parse_facility_summary(course_id, summary_json):
    rows = []
    if not summary_json:
        return rows

    items = summary_json if isinstance(summary_json, list) else (
        summary_json.get('summaries') or summary_json.get('data') or summary_json.get('ttResults') or []
    )

    for item in items:
        play_date = (item.get('playDateUtc') or item.get('playDate') or '')[:10]

        mp = item.get('minPrice') or {}
        xp = item.get('maxPrice') or {}

        rows.append({
            'course_id': course_id,
            'date': play_date,
            'tee_times_available': item.get('numberOfTeeTimesAvailable', 0),
            'min_price': mp.get('value') if isinstance(mp, dict) else None,
            'max_price': xp.get('value') if isinstance(xp, dict) else None,
            'hot_deals_available': bool(item.get('areHotDealsAvailable', False)),
            'collection_date': collection_date
        })
    return rows

# --- simple backoff ---
def backoff_sleep(tries):
    time.sleep(min(0.5 * (2 ** (tries - 1)), 8.0))

# --- GET with retry wrapper (handles non-200s too) ---
def get_json_with_retry(sess: requests.Session, url: str, label: str, max_tries: int = 6):
    tries = 0
    while True:
        try:
            r = sess.get(url, timeout=(5, 30))
        except (requests.exceptions.ReadTimeout,
                requests.exceptions.ConnectTimeout,
                requests.exceptions.SSLError,
                requests.exceptions.ChunkedEncodingError) as e:
            tries += 1
            if tries >= max_tries:
                print(f"Hard fail {label}: {e}")
                return None
            backoff_sleep(tries); continue
        except requests.RequestException as e:
            print(f"Request error {label}: {e}")
            return None

        if r.status_code in (429, 500, 502, 503, 504):
            tries += 1
            if tries >= max_tries:
                print(f"Gave up {label} after {tries} retries ({r.status_code})")
                return None
            backoff_sleep(tries); continue

        if r.status_code != 200:
            print(f"HTTP {r.status_code} {label}")
            return None

        try:
            return r.json()
        except ValueError as e:
            print(f"Bad JSON {label}: {e}")
            return None

def main():
    conn = None
    try:
        conn = get_connection()
        cursor = conn.cursor()

        cursor.execute("SELECT DISTINCT course_id FROM courses")
        course_ids = [row[0] for row in cursor.fetchall()]
        print(f"✅ Found {len(course_ids)} course IDs.")

        start = datetime.today().strftime("%Y-%m-%d")
        end = (datetime.today() + timedelta(days=7)).strftime("%Y-%m-%d")

        all_rows = []
        for course_id in course_ids:
            url = f"https://www.golfnow.com/api/tee-times/facility/{course_id}/summaries/from/{start}/to/{end}"
            data = get_json_with_retry(session, url, f"facility {course_id}")
            if data is None:
                continue
            all_rows.extend(parse_facility_summary(course_id, data))
            time.sleep(0.1)  # light throttle per facility

        if not all_rows:
            print("No rows to insert."); return

        df = pd.DataFrame(all_rows)

        insert_sql = """
            INSERT IGNORE INTO daily_availability_summary (
                course_id, date, tee_times_available, min_price, max_price, hot_deals_available, collection_date
            ) VALUES (%s, %s, %s, %s, %s, %s, %s)
        """

        inserted = 0
        for _, row in df.iterrows():
            cursor.execute(
                insert_sql,
                (
                    str(row["course_id"]),                         # keep as string; don't cast to int
                    row["date"],
                    int(row["tee_times_available"]) if pd.notnull(row["tee_times_available"]) else None,
                    float(row["min_price"]) if pd.notnull(row["min_price"]) else None,
                    float(row["max_price"]) if pd.notnull(row["max_price"]) else None,
                    int(bool(row["hot_deals_available"])),         # 0/1 for MySQL TINYINT
                    collection_date,
                ),
            )
            inserted += 1

        conn.commit()
        print(f"✅ Inserted {inserted} daily availability rows.")
        cursor.close()

    except Error as e:
        print(f"❌ MySQL Error: {e}")
    finally:
        if conn and conn.is_connected():
            conn.close()

if __name__ == "__main__":
    main()
    print('Finished Running!')
