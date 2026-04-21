# Web Scrapers

A collection of Python scrapers targeting APIs and websites across sports, finance, food, transportation, and real estate. Each spider collects data into SQLite or MySQL for downstream analysis and dashboards.

---

## Scrapers

### GolfNow — Tee Time Availability (`golfnow_avail_spider.py`)
Crawls the entire continental US in a 1° lat/lon grid, hitting GolfNow's tee time API at each point. Collects available tee times, prices, hot deals, and course metadata for today and 3/7 days out. Saves courses and tee times to MySQL.
- **Auth:** Scrapes a CSRF verification token from the GolfNow search page per session
- **Coverage:** ~1,400 grid points across CONUS, 50 facilities per point
- **Storage:** MySQL — `courses`, `golfnow_availability` tables

---

### GolfNow — Daily Availability Summary (`round_available_spider.py`)
For every course already in the database, fetches a 7-day availability summary — tee times available, min/max price, hot deal flags. Runs daily as a lighter-weight complement to the full crawl.
- **Storage:** MySQL — `daily_availability_summary` table

---

### GolfNow — Rounds Booked Today (`rounds_booked_today_spider.py`)
Hits GolfNow's course metrics API in batches of 50 course IDs. Captures rounds booked, average price, and average round duration per course per day.
- **Storage:** MySQL — `rounds_booked_today` table

---

### GolfPass — Course Reviews (`golfpass_review_spider.py` + `golf_pass_spider.ipynb`)
Geocodes ZIP codes to lat/lng, fetches all golf courses within a radius from the GolfPass API, then scrapes full review history for every course using BeautifulSoup. Paginates until all reviews are exhausted. Runs 20 threads concurrently.
- **Data collected:** Username, date, rating, title, body, recommend flag, tags, secondary ratings (value/difficulty/conditions), round details
- **Storage:** SQLite — `golfpass_reviews.db`

---

### Hatchery Inventory (`hatchery_spider.py`)
Hits a major US poultry hatchery's Ecwid storefront API daily. Tracks which chick breeds are in stock, current prices, wholesale tier pricing, warning stock levels, and favorites count.
- **Storage:** MySQL — `ecwid_products` table (composite primary key on date + product ID)

---

### Polymarket — Sports Markets (`polymarket_spider.py`)
Scrapes Polymarket's sports pages for 15 leagues (NBA, NFL, NHL, MLB, EPL, UCL, F1, UFC, tennis, esports, boxing, chess, and more). Extracts market prices, volumes, best bid/ask, and last trade price by parsing embedded JSON from page HTML.
- **Storage:** SQLite — `polymarket.db`, `sports_volume` table

---

### Kalshi — Prediction Market Volume (`kalshi_spider.py`)
Hits Kalshi's search API and paginates through all open/upcoming markets ordered by trending. Dynamically creates MySQL columns based on whatever fields Kalshi returns — schema-agnostic insertion.
- **Storage:** MySQL — `kalshi_betting_volume` table

---

### Betsson — Live Casino Tables (`bettson_spider.py`)
Fetches live casino table data from Betsson for three providers: Playtech, Evolution, and Pragmatic. Captures table metadata, availability, and provider details.
- **Storage:** SQLite — `bettson.db`, `casino_tables` table

---

### Citi Bike — Station & E-Bike Availability (`citi_bike_spider.py`)
Hits the Citi Bike GraphQL API for Brooklyn station supply data. Captures bikes available, e-bikes available, dock capacity, and per-e-bike battery percentage and range remaining.
- **Storage:** SQLite — `citibike_data.db`, `citi_bike_stations` + `citi_bike_bikes` tables

---

### EVgo — EV Charger Availability (`evgo_spider.py`)
Authenticates with EVgo's Firebase identity API to get a bearer token, then queries EVgo's GraphQL API for all charging station availability within a 5,500-mile radius. Tracks available, busy, reserved, and maintenance charger counts per site.
- **Storage:** SQLite — `evgo_availability.db`, `evgo_sites` + `evgo_daily` tables

---

### Reddit — NYC Food (`reddit_nyc_food_scrape.py`)
Scrapes posts and comments from r/Foodnyc using the PRAW library. Fetches the 1,000 newest posts and up to 5,000 comments per post concurrently. Deduplicates by SHA-256 hash of content fields before inserting.
- **Storage:** MySQL — `reddit_foodnyc` table

---

### Reddit — WallStreetBets (`reddit_wsb_collection.py`)
Scrapes posts and comments from r/wallstreetbets, filtering to the past 30 days. Handles Reddit rate limits with exponential backoff. Inserts in batches of 5,000 rows to avoid SQLite overload.
- **Storage:** SQLite — `reddit_scraper.db`, `reddit_data` table

---

### Yelp — Restaurant Reviews (`yelp_restaurant_reviews_spider.py`)
Hits Yelp's internal GraphQL API (`/gql/batch`) with business encrypted IDs to scrape reviews. Fetches up to 1,000 reviews per business, paginating via cursor. Runs 10 businesses concurrently. Deduplicates by `review_id` before inserting.
- **Input:** CSV file with `EXTERNAL_ID` and `NAME` columns
- **Storage:** SQLite — `yelp_restaurant_reviews.db`, `reviews` table

---

## Common Patterns

All scrapers share a set of consistent design choices:

- **Rate limiting** — sleep delays between requests to avoid blocks
- **Retry logic** — exponential backoff on 429s, 5xx errors, and timeouts
- **Deduplication** — `INSERT IGNORE`, `ON DUPLICATE KEY UPDATE`, or hash-based dedup
- **Concurrent fetching** — `ThreadPoolExecutor` where safe to parallelize
- **Incremental updates** — append-only or upsert patterns so scrapers can run on a schedule without re-collecting everything

---
