import praw
import sqlite3
import pandas as pd
import concurrent.futures
import time
import random
from datetime import datetime, timedelta
import prawcore

# Initialize Reddit instance
reddit = praw.Reddit(client_id="Z9bFXEjTUVvb7YZuKIZVtA",
                     client_secret="bAwpUhCAft8q-VEmRneLgNPfyLYA_Q",
                     user_agent="Wall Street Bets")

subreddit = reddit.subreddit('wallstreetbets')

# Connect to SQLite database
conn = sqlite3.connect('reddit_scraper.db', check_same_thread=False)
cursor = conn.cursor()

# Create table if not exists
cursor.execute('''
    CREATE TABLE IF NOT EXISTS reddit_data (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        Type TEXT,
        Post_id TEXT,
        Title TEXT,
        Author TEXT,
        Timestamp TEXT,
        Text TEXT,
        Score INTEGER,
        Total_comments INTEGER,
        Post_URL TEXT
    )
''')
conn.commit()

# Get timestamp for 1 month ago
ONE_MONTH_AGO = datetime.utcnow() - timedelta(days=30)

# Function to clean data before inserting into SQLite
def clean_data(data):
    """Ensures all values are in a SQLite-compatible format."""
    cleaned_data = []
    for row in data:
        cleaned_data.append((
            row[0],  # Type
            row[1],  # Post_id
            row[2],  # Title
            row[3] if row[3] is not None else "Unknown",  # Author (No None)
            str(row[4]),  # Convert Timestamp to string
            row[5] if row[5] is not None else "Unknown",  # Text (No None)
            row[6],  # Score
            row[7],  # Total_comments
            row[8] if row[8] is not None else "Unknown"  # Post_URL (No None)
        ))
    return cleaned_data

# Function to insert data into SQLite in smaller batches
def insert_data_in_batches(data, batch_size=5000):
    """Inserts data into SQLite in small batches to prevent overload."""
    total_records = len(data)
    print(f"📥 Attempting to insert {total_records} records in batches...")

    conn = sqlite3.connect('reddit_scraper.db')
    cursor = conn.cursor()

    # Process data into SQLite-compatible format
    data = clean_data(data)

    for i in range(0, total_records, batch_size):
        batch = data[i : i + batch_size]
        try:
            cursor.executemany('''
                INSERT INTO reddit_data (Type, Post_id, Title, Author, Timestamp, Text, Score, Total_comments, Post_URL)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''', batch)
            conn.commit()
            print(f"✅ Inserted {len(batch)} records (Total: {i + len(batch)}/{total_records})")
        except sqlite3.Error as e:
            print(f"❌ SQLite Error: {e}. Skipping batch {i}-{i+batch_size}")

    conn.close()
    print("🎉 All data successfully inserted into SQLite!")

# Function to handle Reddit API rate limit
def handle_rate_limit():
    """Detects rate limits and waits if needed."""
    remaining = reddit.auth.limits.get("remaining", 60)
    reset_time = reddit.auth.limits.get("reset_timestamp", time.time())
    sleep_time = max(5, reset_time - time.time())  # Ensure at least a small delay

    if remaining < 5:
        print(f"⏳ Rate limit hit! Waiting {sleep_time:.2f} seconds...")
        time.sleep(sleep_time)

# Function to scrape comments with retries
def scrape_comments(post):
    comments_data = []
    try:
        post.comments.replace_more(limit=None)  # Get all comments
        comments = post.comments.list()

        print(f"  ↳ Fetching up to 5,000 comments for post ID: {post.id}")

        for comment in comments[:5000]:  # Limit to 5,000 comments per post
            comments_data.append((
                'Comment',
                post.id,
                post.title,
                comment.author.name if comment.author else "Unknown",
                pd.to_datetime(comment.created_utc, unit='s'),
                comment.body,
                comment.score,
                0,  # Comments don't have total_comments
                None  # Comments don't have a URL
            ))

            handle_rate_limit()  # Check rate limit for each comment request

    except prawcore.exceptions.TooManyRequests as e:
        print(f"🚨 API Rate Limit Exceeded: {e}. Waiting 60 seconds before retrying...")
        time.sleep(60)  # Mandatory cooldown from Reddit
        return scrape_comments(post)  # Retry comment fetch

    except Exception as e:
        print(f"  ⚠️ Error fetching comments for post {post.id}: {e}")

    return comments_data

# Function to scrape a single post and its comments
def scrape_post(post):
    post_timestamp = datetime.utcfromtimestamp(post.created_utc)

    # Skip posts older than 1 month
    if post_timestamp < ONE_MONTH_AGO:
        print(f"⏩ Skipping old post ID: {post.id} (Created: {post_timestamp})")
        return None, None

    print(f"🔍 Processing post ID: {post.id} - {post.title[:50]}...")

    post_data = (
        'Post',
        post.id,
        post.title,
        post.author.name if post.author else "Unknown",
        pd.to_datetime(post.created_utc, unit='s'),
        post.selftext,
        post.score,
        post.num_comments,
        post.url
    )

    # Scrape comments if they exist
    comments_data = scrape_comments(post) if post.num_comments > 0 else []

    return post_data, comments_data

# Scrape posts with threading and improved rate limiting
def scrape_reddit():
    start_time = time.time()
    all_data = []
    post_count = 0

    print("\n🚀 Starting Reddit Scraper...\n")

    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as executor:  # Reduce concurrent threads to avoid rate limits
        futures = []
        try:
            for post in subreddit.new(limit=2000):  # Fetch more posts but filter later
                futures.append(executor.submit(scrape_post, post))
                handle_rate_limit()  # Check rate limit before making a request
                time.sleep(random.uniform(3, 6))  # Increased delay between requests

            for future in concurrent.futures.as_completed(futures):
                try:
                    post_data, comments_data = future.result()

                    # If the post was skipped due to being too old, continue
                    if post_data is None:
                        continue

                    all_data.append(post_data)
                    all_data.extend(comments_data)  # Add comments to dataset
                    post_count += 1

                    # Insert data every 50 posts for efficiency
                    if post_count % 50 == 0:
                        print(f"📥 Inserting batch of 50 posts into the database (Total: {post_count})...")
                        insert_data_in_batches(all_data, batch_size=5000)
                        all_data = []  # Reset buffer

                except Exception as e:
                    print(f"❌ Error scraping post: {e}")

        except prawcore.exceptions.TooManyRequests:
            print("🚨 Too many requests! Waiting 60 seconds before retrying...")
            time.sleep(60)
            scrape_reddit()  # Restart process after cooldown

    # Final batch insert
    if all_data:
        print(f"📥 Final batch insert of remaining {len(all_data)} records...")
        insert_data_in_batches(all_data, batch_size=5000)

    print(f"\n✅ Scraping completed! Collected {post_count} posts and comments in {time.time() - start_time:.2f} seconds.")

# Run the scraper
scrape_reddit()
