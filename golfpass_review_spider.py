import os
import sqlite3
import requests
import pandas as pd
import time
from bs4 import BeautifulSoup
from concurrent.futures import ThreadPoolExecutor, as_completed

# Your zipcodes
zipcodes = ['10023', '06824', '07450']

# Basic ZIP ➔ lat/lng lookup (free API, no auth)
def geocode_zip(zipcode):
    try:
        url = f'http://api.zippopotam.us/us/{zipcode}'
        resp = requests.get(url)
        if resp.status_code == 200:
            data = resp.json()
            lat = float(data['places'][0]['latitude'])
            lng = float(data['places'][0]['longitude'])
            return lat, lng
        else:
            print(f"Failed to geocode {zipcode}")
            return None, None
    except Exception as e:
        print(f"Error geocoding {zipcode}: {e}")
        return None, None

all_courses = []
radius = 100

# Geocode each ZIP code, then fetch courses
for zipcode in zipcodes:
    lat, lng = geocode_zip(zipcode)
    if lat is None or lng is None:
        continue

    try:
        url = f'https://www.golfpass.com/ajax/api/courses/near?lat={lat}&lng={lng}&radius={radius}'
        resp = requests.get(url)
        data = resp.json()
        courses = pd.json_normalize(data['data'])
        courses['zipcode'] = zipcode
        all_courses.append(courses)
        print(f"Fetched {len(courses)} courses for ZIP {zipcode} ({lat}, {lng})")
        time.sleep(1)
    except Exception as e:
        print(f"Error fetching for ZIP {zipcode}: {e}")

# Combine and dedupe
full_df = pd.concat(all_courses, ignore_index=True).drop_duplicates(subset='id')

def get_all_reviews(course_id, slug):
    all_reviews = []
    page = 1
    while True:
        try:
            url = f"https://www.golfpass.com/travel-advisor/courses/{course_id}-{slug}?page={page}"
            response = requests.get(url)
            soup = BeautifulSoup(response.text, 'html.parser')
            reviews = soup.find_all('div', class_='ReviewList-items-item')
            if not reviews:
                break

            for review in reviews:
                try:
                    user = review.select_one('.ReviewItem-username a').text.strip()
                    date = review.select_one('.ReviewItem-played span[itemprop="datePublished"]').text.strip()
                    title = review.select_one('h4.ReviewItem-title').text.strip()
                    body = review.select_one('.ReviewItem-description').text.strip()
                    rating = float(review.select_one('span[itemprop="reviewRating"] meta[itemprop="ratingValue"]')['content'])
                    recommend = 'Yes' if 'I Recommend This Course' in review.text else 'No'

                    tags = [tag.text.strip() for tag in review.select('.ReviewItem-tags-item .ReviewValue-value')]

                    secondary = {
                        rating.find('span', class_='ReviewValue-label').text.strip(): rating.find('span', class_='ReviewValue-value').text.strip()
                        for rating in review.select('.ReviewItem-secondaryRatings-item')
                    }

                    details = {
                        detail.find('span', class_='ReviewValue-label').text.strip(): detail.find('span', class_='ReviewValue-value').text.strip()
                        for detail in review.select('.ReviewItem-details-item')
                    }

                    review_data = {
                        'CourseID': course_id,
                        'Slug': slug,
                        'Username': user,
                        'Date': date,
                        'Title': title,
                        'Body': body,
                        'Rating': rating,
                        'Recommend': recommend,
                        'Tags': ', '.join(tags),
                        **secondary,
                        **details
                    }

                    all_reviews.append(review_data)
                except Exception as e:
                    print(f"Error parsing a review for course {course_id}: {e}")

            page += 1
            time.sleep(0.25)
        except Exception as e:
            print(f"Error fetching reviews from page {page} for course {course_id}: {e}")
            break

    return pd.DataFrame(all_reviews)

def collect_reviews_threaded(df, max_threads=20):
    all_reviews_combined = []
    with ThreadPoolExecutor(max_workers=max_threads) as executor:
        future_to_course = {
            executor.submit(get_all_reviews, row['id'], row['url'].split('/')[-1]): (row['id'], row['url'])
            for _, row in df.iterrows()
        }

        for future in as_completed(future_to_course):
            course_id, url = future_to_course[future]
            try:
                result = future.result()
                if not result.empty:
                    all_reviews_combined.append(result)
                    print(f"Fetched reviews for course {course_id}")
                else:
                    print(f"No reviews for course {course_id}")
            except Exception as exc:
                print(f"Course {course_id} generated an exception: {exc}")

    return pd.concat(all_reviews_combined, ignore_index=True) if all_reviews_combined else pd.DataFrame()

# Run collection
all_reviews_df = collect_reviews_threaded(full_df, max_threads=20)

# ---- Save to SQLite ---- #
save_path = '/home/zburnside/golf_reviews/golfpass_reviews.db'

# Ensure directory exists
os.makedirs(os.path.dirname(save_path), exist_ok=True)

# Save DataFrame to SQLite
conn = sqlite3.connect(save_path)
all_reviews_df.to_sql('reviews', conn, if_exists='replace', index=False)
conn.close()

print(f"Saved {len(all_reviews_df)} reviews to {save_path} in table 'reviews'")
