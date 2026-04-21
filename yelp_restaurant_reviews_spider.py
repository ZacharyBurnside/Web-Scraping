import sqlite3
import time
import pandas as pd
import requests
from concurrent.futures import ThreadPoolExecutor, as_completed

# SQLite database setup
DB_PATH = "/home/zburnside/yelp_restaurant_reviews.db"

def create_reviews_table():
    """Create an SQLite table if it does not exist."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS reviews (
            review_id TEXT PRIMARY KEY,
            rating INTEGER,
            review_text TEXT,
            created_at TEXT,
            business_id TEXT,
            business_name TEXT,
            author_id TEXT
        )
    ''')
    conn.commit()
    conn.close()

def save_reviews_to_db(df):
    """Save DataFrame to SQLite database without inserting duplicates."""
    conn = sqlite3.connect(DB_PATH)

    # get already stored review_ids
    existing_ids = pd.read_sql("SELECT review_id FROM reviews", conn)

    # keep only new ones
    df_new = df[~df["review_id"].isin(existing_ids["review_id"])]

    if not df_new.empty:
        df_new.to_sql("reviews", conn, if_exists="append", index=False)
        print(f"Inserted {len(df_new)} new reviews.")
    else:
        print("No new reviews to insert.")

    conn.close()


def fetch_reviews(encBizId, after_cursor=None):
    """Fetch reviews from Yelp API."""
    payload = [{
        "operationName": "GetBusinessReviewFeed",
        "variables": {
            "encBizId": encBizId,
            "reviewsPerPage": 25,
            "selectedReviewEncId": "",
            "hasSelectedReview": False,
            "sortBy": "RELEVANCE_DESC",
            "languageCode": "en",
            "ratings": [1, 2, 3],
            "queryText": "",
            "isSearching": False,
            "after": after_cursor,
            "isTranslating": False,
            "translateLanguageCode": "en",
            "reactionsSourceFlow": "businessPageReviewSection",
            "guv": "DED5288FF03B1A04",
            "minConfidenceLevel": "HIGH_CONFIDENCE",
            "highlightType": "",
            "highlightIdentifier": "",
            "isHighlighting": False
        },
        "extensions": {
            "operationType": "query",
            "documentId": "691087a117482fc6d72e9549a7a23834bc35f578b0c161319eb1f9b20c0d92c0"
        }
    }]

    url = 'https://www.yelp.com/gql/batch'

    try:
        response = requests.post(url, json=payload)
        response.raise_for_status()
        results = response.json()

        if not results or not isinstance(results, list):
            print(f"Unexpected response for encBizId {encBizId}: {results}")
            return [], {"hasNextPage": False}

        data = results[0].get('data', {})
        business = data.get('business', {})
        reviews = business.get('reviews', {}).get('edges', [])
        page_info = business.get('reviews', {}).get('pageInfo', {})

        if not reviews or not page_info:
            print(f"No reviews or page info found for encBizId {encBizId}")
            return [], {"hasNextPage": False}

        return reviews, page_info

    except Exception as e:
        print(f"Error fetching reviews for encBizId {encBizId}: {e}")
        return [], {"hasNextPage": False}

def parse_reviews(review_edges, business_name):
    """Extract relevant review fields."""
    parsed_reviews = []
    for edge in review_edges:
        node = edge['node']
        parsed_reviews.append({
            'review_id': node.get('encid', None),
            'rating': node.get('rating', None),
            'review_text': node['text']['full'] if node.get('text') and 'full' in node['text'] else None,
            'created_at': node['createdAt']['localDateTimeForBusiness'] if node.get('createdAt') else None,
            'business_id': node['business']['encid'] if node.get('business') else None,
            'business_name': business_name,
            'author_id': node['author']['encid'] if node.get('author') else None
        })

    return parsed_reviews

def fetch_reviews_for_business(encBizId, business_name):
    """Fetch up to 1000 reviews per business."""
    all_reviews = []
    after_cursor = None

    while len(all_reviews) < 1000:
        reviews, page_info = fetch_reviews(encBizId, after_cursor)
        if not reviews:  # Skip to the next business if no reviews are fetched
            break

        parsed_reviews = parse_reviews(reviews, business_name)
        all_reviews.extend(parsed_reviews)

        if not page_info.get('hasNextPage', False):
            break
        after_cursor = page_info.get('endCursor')
        time.sleep(2)  # Maintain rate limit

    return all_reviews[:1000]

def fetch_all_reviews_threaded(encBizId_dict, max_threads=10):
    """Fetch reviews for multiple businesses using threading."""
    all_reviews = []

    with ThreadPoolExecutor(max_threads) as executor:
        future_to_business = {
            executor.submit(fetch_reviews_for_business, encBizId, business_name): business_name
            for encBizId, business_name in encBizId_dict.items()
        }

        for future in as_completed(future_to_business):
            business_name = future_to_business[future]
            try:
                reviews = future.result()
                all_reviews.extend(reviews)
            except Exception as e:
                print(f"Error fetching reviews for {business_name}: {e}")

    return pd.DataFrame(all_reviews)

# Initialize SQLite table
create_reviews_table()

# Load encBizId mapping
encid = pd.read_csv('/home/zburnside/encid.csv')
encBizId_dict = dict(zip(encid['EXTERNAL_ID'], encid['NAME']))

# Fetch reviews with threading
df_all_reviews = fetch_all_reviews_threaded(encBizId_dict, max_threads=10)

# Save to SQLite
if not df_all_reviews.empty:
    save_reviews_to_db(df_all_reviews)
    print("Reviews saved to SQLite database successfully.")
else:
    print("No reviews fetched.")