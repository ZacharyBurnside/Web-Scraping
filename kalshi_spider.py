import math
from datetime import datetime
import time
import requests
import pandas as pd
import numpy as np
import pymysql


DB_HOST = "zburnside.mysql.pythonanywhere-services.com"
DB_USER = "zburnside"
DB_PASS = "Bearsocks24!"
DB_NAME = "zburnside$betting"
TABLE_NAME = "kalshi_betting_volume"
PAGE_SIZE = 50


BASE_URL = "https://api.elections.kalshi.com/v1/search/series"
PARAMS_BASE = {
    "status": "open,unopened",
    "order_by": "trending",
    "page_size": PAGE_SIZE,
    "with_milestones": "true",
}


# ---------- FETCH ----------
session = requests.Session()
session.headers.update({"User-Agent": "Mozilla/5.0"})

def fetch_page(page: int, retries: int = 3, backoff: float = 1.7) -> dict:
    params = dict(PARAMS_BASE)
    params["page"] = page

    last_exc = None
    for attempt in range(1, retries + 1):
        try:
            resp = session.get(BASE_URL, params=params, timeout=20)
            if resp.status_code != 200:
                raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:200]}")
            return resp.json()
        except Exception as e:
            last_exc = e
            if attempt < retries:
                time.sleep(backoff ** attempt)
            else:
                raise last_exc

results = fetch_page(1)
total_results = results["total_results_count"]
total_pages = math.ceil(total_results / PAGE_SIZE)
print(f"Total results: {total_results}, Total pages: {total_pages}")

all_data = []
collection_date = datetime.utcnow().date().isoformat()

for page in range(1, total_pages + 1):
    print(f"Fetching page {page}...")
    results = fetch_page(page)

    current = results.get("current_page", [])
    if not current:
        break

    df = pd.json_normalize(current)

    for col in df.columns:
        df[col] = df[col].apply(lambda x: str(x) if isinstance(x, (dict, list)) else x)

    df["collection_date"] = collection_date
    all_data.append(df)

if not all_data:
    raise SystemExit("No data fetched.")

final_df = pd.concat(all_data, ignore_index=True)
final_df.columns = [c.replace(".", "_") for c in final_df.columns]
print(f"Fetched {len(final_df)} rows and {len(final_df.columns)} columns.")

def mysql_connect():
    return pymysql.connect(
        host=DB_HOST,
        user=DB_USER,
        password=DB_PASS,
        database=DB_NAME,
        charset="utf8mb4",
        autocommit=False,
    )

def infer_mysql_type(s: pd.Series) -> str:
    if s.dropna().empty:
        return "LONGTEXT"
    if pd.api.types.is_bool_dtype(s):
        return "TINYINT(1)"
    if pd.api.types.is_integer_dtype(s):
        return "BIGINT"
    if pd.api.types.is_float_dtype(s):
        return "DOUBLE"
    if pd.api.types.is_datetime64_any_dtype(s):
        return "DATETIME"
    return "LONGTEXT"

def ensure_table_and_columns(conn, df: pd.DataFrame):
    with conn.cursor() as cur:
        cur.execute(f"""
            CREATE TABLE IF NOT EXISTS `{TABLE_NAME}` (
              `id` BIGINT NOT NULL AUTO_INCREMENT,
              PRIMARY KEY (`id`)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
        """)

        cur.execute(f"SHOW COLUMNS FROM `{TABLE_NAME}`;")
        existing = {row[0] for row in cur.fetchall()}

        for col in df.columns:
            if col in existing:
                continue
            col_type = infer_mysql_type(df[col])
            cur.execute(f"ALTER TABLE `{TABLE_NAME}` ADD COLUMN `{col}` {col_type} NULL;")

def clean_df_for_mysql(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    out.columns = [c.replace(".", "_") for c in out.columns]
    out = out.replace({np.nan: None})
    return out

def insert_dataframe(conn, df: pd.DataFrame, chunk_size=500):
    cols = list(df.columns)
    sql = f"""
        INSERT INTO `{TABLE_NAME}` ({",".join(f"`{c}`" for c in cols)})
        VALUES ({",".join(["%s"] * len(cols))})
    """
    rows = [tuple(x) for x in df.itertuples(index=False, name=None)]

    with conn.cursor() as cur:
        for i in range(0, len(rows), chunk_size):
            cur.executemany(sql, rows[i:i+chunk_size])

# ----- SAVE -----
final_df = clean_df_for_mysql(final_df)

conn = mysql_connect()
try:
    ensure_table_and_columns(conn, final_df)
    insert_dataframe(conn, final_df)
    conn.commit()
    print(f"Inserted {len(final_df)} rows into {DB_NAME}.{TABLE_NAME}")
except Exception:
    conn.rollback()
    raise
finally:
    conn.close()
