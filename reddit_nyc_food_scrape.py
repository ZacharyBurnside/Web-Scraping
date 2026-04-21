import praw
import pandas as pd
import concurrent.futures
import time
import hashlib
from datetime import datetime
import mysql.connector
from mysql.connector import Error

# ==== DB CONFIG ====
DB_CONFIG = {
    "host":     "zburnside.mysql.pythonanywhere-services.com",
    "user":     "zburnside",
    "password": "Bearsocks24!",
    "database": "zburnside$reddit_food_nyc",
}

TABLE_NAME = "reddit_foodnyc"

# ==== SCRAPE (base) ====
reddit = praw.Reddit(
    client_id="Z9bFXEjTUVvb7YZuKIZVtA",
    client_secret="bAwpUhCAft8q-VEmRneLgNPfyLYA_Q",
    user_agent="NYC Food"
)

subreddit = reddit.subreddit('Foodnyc')

data = []

def scrape_comments(post):
    comments_data = []
    post.comments.replace_more(limit=None)
    comments = post.comments.list()

    for comment in comments[:5000]:
        comments_data.append({
            "Type": "Comment",
            "Post_id": post.id,
            "Title": post.title,
            "Author": comment.author.name if comment.author else "Unknown",
            "Timestamp": pd.to_datetime(comment.created_utc, unit="s"),
            "Text": comment.body,
            "Score": comment.score,
            "Total_comments": 0,
            "Post_URL": None
        })
    return comments_data

def scrape_post(post):
    post_data = {
        "Type": "Post",
        "Post_id": post.id,
        "Title": post.title,
        "Author": post.author.name if post.author else "Unknown",
        "Timestamp": post.created_utc,  # epoch seconds
        "Text": post.selftext,
        "Score": post.score,
        "Total_comments": post.num_comments,
        "Post_URL": post.url
    }
    comments_data = scrape_comments(post) if post.num_comments > 0 else []
    return post_data, comments_data

start_time = time.time()
posts = list(subreddit.new(limit=1000))

with concurrent.futures.ThreadPoolExecutor(max_workers=10) as executor:
    futures = [executor.submit(scrape_post, post) for post in posts]
    for future in concurrent.futures.as_completed(futures):
        try:
            post_data, comments_data = future.result()
            data.append(post_data)
            data.extend(comments_data)
        except Exception as e:
            print(f"Error scraping post: {e}")

nyc_food_data = pd.DataFrame(data)

# ==== CLEAN + DEDUPE (after scraping) ====
if nyc_food_data.empty:
    print("No data scraped.")
    raise SystemExit

def _norm_ts(v):
    if pd.isna(v):
        return pd.NaT
    if isinstance(v, (int, float)) or (isinstance(v, str) and v.isdigit()):
        return pd.to_datetime(int(float(v)), unit="s", utc=True)
    return pd.to_datetime(v, errors="coerce", utc=True)

nyc_food_data["Timestamp"] = nyc_food_data["Timestamp"].apply(_norm_ts)
nyc_food_data["timestamp_utc"] = nyc_food_data["Timestamp"].dt.tz_convert("UTC").dt.tz_localize(None)
nyc_food_data["scrape_date"] = datetime.utcnow().date()

dedupe_cols = ["Type","Post_id","Title","Author","timestamp_utc","Text","Score","Total_comments","Post_URL"]
df = nyc_food_data.drop_duplicates(subset=dedupe_cols, keep="first").copy()

def _row_hash(row):
    parts = [
        str(row.get("Type") or ""),
        str(row.get("Post_id") or ""),
        str(row.get("Title") or ""),
        str(row.get("Author") or ""),
        row.get("timestamp_utc").isoformat(sep=" ") if pd.notna(row.get("timestamp_utc")) else "",
        str(row.get("Text") or ""),
        str(int(row.get("Score")) if pd.notna(row.get("Score")) else ""),
        str(int(row.get("Total_comments")) if pd.notna(row.get("Total_comments")) else ""),
        str(row.get("Post_URL") or ""),
    ]
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()

df["uniq"] = df.apply(_row_hash, axis=1)

rows = []
for _, r in df.iterrows():
    rows.append((
        (r["Type"] or None),
        (r["Post_id"] or None),
        (r["Title"] or None),
        (r["Author"] or None),
        (r["timestamp_utc"].to_pydatetime() if pd.notna(r["timestamp_utc"]) else None),
        (r["Text"] or None),
        int(r["Score"]) if pd.notna(r["Score"]) else None,
        int(r["Total_comments"]) if pd.notna(r["Total_comments"]) else None,
        (r["Post_URL"] or None),
        r["scrape_date"],
        r["uniq"],
    ))

if not rows:
    print("No rows to insert after dedupe.")
    raise SystemExit

# ==== DB I/O (safe against HY000 2014) ====
CREATE_SQL = f"""
CREATE TABLE IF NOT EXISTS `{TABLE_NAME}` (
  `type`            VARCHAR(16),
  `post_id`         VARCHAR(32),
  `title`           TEXT,
  `author`          VARCHAR(255),
  `timestamp_utc`   DATETIME,
  `content_text`    MEDIUMTEXT,
  `score`           INT,
  `total_comments`  INT,
  `post_url`        TEXT,
  `scrape_date`     DATE,
  `uniq`            CHAR(64) NOT NULL,
  PRIMARY KEY (`uniq`),
  INDEX (`post_id`),
  INDEX (`timestamp_utc`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
"""

INSERT_SQL = f"""
INSERT INTO `{TABLE_NAME}`
(`type`,`post_id`,`title`,`author`,`timestamp_utc`,`content_text`,
 `score`,`total_comments`,`post_url`,`scrape_date`,`uniq`)
VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
ON DUPLICATE KEY UPDATE uniq=uniq;
"""

def chunked(seq, n=500):
    for i in range(0, len(seq), n):
        yield seq[i:i+n]

def open_conn():
    return mysql.connector.connect(
        **DB_CONFIG,
        charset="utf8mb4",
        use_unicode=True,
        autocommit=True,  # critical: no rollback/transactions
    )

# 1) ensure table exists (short-lived connection)
_conn = open_conn()
_cur = _conn.cursor()
_cur.execute(CREATE_SQL)
_cur.close()
_conn.close()

# 2) insert in chunks with fresh connection per chunk; retry once on 2014
total = 0
for chunk in chunked(rows, 500):
    attempt = 0
    while True:
        attempt += 1
        conn = None
        cur = None
        try:
            conn = open_conn()
            cur = conn.cursor()
            cur.executemany(INSERT_SQL, chunk)
            total += len(chunk)  # rowcount unreliable with ON DUP
            break
        except Error as e:
            try:
                if cur: cur.close()
            except: pass
            try:
                if conn: conn.close()
            except: pass
            if getattr(e, "errno", None) == 2014 and attempt == 1:
                # Commands out of sync: reopen and retry once
                continue
            raise
        finally:
            try:
                if cur: cur.close()
            except: pass
            try:
                if conn: conn.close()
            except: pass

print(f"Inserted {total} rows (duplicates skipped). Took {time.time()-start_time:.1f}s")
