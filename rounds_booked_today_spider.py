import requests
import pandas as pd
import time
from bs4 import BeautifulSoup
from datetime import datetime
import mysql.connector

collection_date = datetime.today().strftime('%Y-%m-%d')

# === Get verification token ===
def get_verification_token():
    session = requests.Session()
    url = "https://www.golfnow.com/tee-times/search"
    response = session.get(url, headers={'user-agent': 'Mozilla/5.0'})
    if response.status_code != 200:
        raise Exception("Failed to load search page")
    soup = BeautifulSoup(response.text, 'html.parser')
    token_input = soup.find("input", {"name": "__RequestVerificationToken"})
    if token_input and token_input.has_attr("value"):
        return token_input["value"]
    raise Exception("Verification token not found")

# === Headers for POST ===
headers = {
    'user-agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)',
    '__requestverificationtoken': get_verification_token()
}

# === Chunked request function ===
def fetch_course_metrics(course_ids, headers, batch_size=50, delay=0.5):
    results = []

    for i in range(0, len(course_ids), batch_size):
        batch = course_ids[i:i + batch_size]
        payload = {"courseIds": batch}
        url = 'https://www.golfnow.com/api/course/metrics'

        try:
            resp = requests.post(url, json=payload, headers=headers)
            if resp.status_code == 200:
                res_json = resp.json()
                if isinstance(res_json, list):
                    results.extend(res_json)
                else:
                    print(f"⚠️ Unexpected response at batch {i}")
            else:
                print(f"❌ Failed batch {i}, status {resp.status_code}")
        except Exception as e:
            print(f"❌ Exception in batch {i}: {e}")
        time.sleep(delay)

    return pd.DataFrame(results)

# === Main routine ===
def main():
    try:
        conn = mysql.connector.connect(
            host="zburnside.mysql.pythonanywhere-services.com",
            user="zburnside",
            password="Bearsocks24!",
            database="zburnside$golfnow"
        )
        cursor = conn.cursor()

        # Fetch course IDs
        cursor.execute("SELECT DISTINCT course_id FROM courses")
        course_ids = [row[0] for row in cursor.fetchall()]
        print(f"✅ Retrieved {len(course_ids)} course IDs from database.")

        # Setup session and fetch metrics
        metrics_df = fetch_course_metrics(course_ids, headers)

        if metrics_df.empty:
            print("⚠️ No course metrics returned.")
            return

        # Insert into rounds_booked_today
        insert_sql = """
            INSERT IGNORE INTO rounds_booked_today (
            course_id, date, rounds_booked, avg_price, avg_round_time, collection_date
        ) VALUES (%s, %s, %s, %s, %s, %s)
        """

        inserted = 0
        for _, row in metrics_df.iterrows():
            values = (
                int(row.get("courseId")) if pd.notnull(row.get("courseId")) else None,
                pd.to_datetime(row.get("lastRoundsBookedDate")).date() if pd.notnull(row.get("lastRoundsBookedDate")) else None,
                int(row.get("roundsBooked")) if pd.notnull(row.get("roundsBooked")) else None,
                float(row.get("averageRoundPrice")) if pd.notnull(row.get("averageRoundPrice")) else None,
                int(row.get("averageRoundDuration")) if pd.notnull(row.get("averageRoundDuration")) else None,
                collection_date
            )
            cursor.execute(insert_sql, values)
            inserted += 1

        conn.commit()
        print(f"✅ Inserted {inserted} rows into rounds_booked_today.")

    except Error as e:
        print(f"❌ MySQL Error: {e}")

    finally:
        if conn.is_connected():
            cursor.close()
            conn.close()

# === Run the spider ===
if __name__ == "__main__":
    main()
