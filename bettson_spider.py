import requests
import pandas as pd
import sqlite3
import time

# SQLite DB setup
conn = sqlite3.connect('bettson.db')
cursor = conn.cursor()

table_name = 'casino_tables'
providers = ['playtech', 'evolution', 'pragmatic']

for provider in providers:
    print(f"Fetching data for: {provider}")

    url = f'https://www.betsson.com/api/v2/casinotables?provider={provider}'

    headers = {
        "authority": "www.betsson.com",
        "accept": "application/json, text/plain, */*",
        "accept-encoding": "gzip, deflate, br, zstd",
        "accept-language": "en-US,en;q=0.9",
        "brandid": "e123be9a-fe1e-49d0-9200-6afcf20649af",
        "content-type": "application/json",
        "correlationid": "bbf2eed0-bc4a-4035-bf01-5c3feb5fe399",
        "marketcode": "en",
        "priority": "u=1, i",
        "referer": "https://www.betsson.com/en/live-casino/live-blackjack",
        "sec-ch-ua": '"Google Chrome";v="135", "Not-A.Brand";v="8", "Chromium";v="135"',
        "sec-ch-ua-mobile": "?0",
        "sec-ch-ua-platform": '"macOS"',
        "sec-fetch-dest": "empty",
        "sec-fetch-mode": "cors",
        "sec-fetch-site": "same-origin",
        "user-agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/135.0.0.0 Safari/537.36"
        ),
        "x-obg-channel": "Web",
        "x-obg-country-code": "US",
        "x-obg-device": "Desktop",
        "x-obg-experiments": "ssrClientConfiguration"
    }

    try:
        response = requests.get(url, headers=headers)
        response.raise_for_status()
        data = response.json()

        df = pd.json_normalize(data)
        df['provider'] = provider
        df['timestamp'] = pd.Timestamp.utcnow()

        # Clean data: convert unrecognized types to string
        for col in df.columns:
            df[col] = df[col].apply(lambda x: str(x) if isinstance(x, (dict, list)) else x)

        # Save to SQLite (use replace if you want a fresh table)
        df.to_sql(table_name, conn, if_exists='append', index=False)
        print(f"Inserted {len(df)} rows for {provider}")

    except Exception as e:
        print(f"Error fetching data for {provider}: {e}")

    time.sleep(1)

conn.close()
print("Done and saved to bettson.db")
