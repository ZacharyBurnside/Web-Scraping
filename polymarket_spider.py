import requests
from bs4 import BeautifulSoup
import json
import pandas as pd
import sqlite3
from datetime import datetime

sports = {
    "NBA": "nba",
    "EPL": "epl",
    "NHL": "nhl",
    "UCL": "ucl",
    "UEL": "uel",
    "CBB": "cbb",
    "MLB": "mlb",
    "La Liga": "la-liga",
    "NFL": "nfl",
    "UFC": "ufc",
    "TENNIS": "tennis",
    "ESPORTS": "esports",
    "F1": "f1",
    "CHESS": "chess",
    "BOXING": "boxing"
}

def extract_json_from_html(html_content):
    soup = BeautifulSoup(html_content, 'html.parser')
    script = soup.find('script', type='application/json')
    if script:
        try:
            return json.loads(script.string)
        except json.JSONDecodeError:
            pass

    scripts = soup.find_all('script')
    for s in scripts:
        if s.string and 'window.' in s.string:
            try:
                json_text = s.string.split('=', 1)[1].strip().rstrip(';')
                return json.loads(json_text)
            except (json.JSONDecodeError, IndexError):
                continue

    raise ValueError("Valid JSON not found in HTML.")

def parse_json_to_df(data, sport_name):
    games_list = []

    for game_key, game_info in data.items():
        game_dict = {
            'sport': sport_name,
            'id': game_info.get('id'),
            'ticker': game_info.get('ticker'),
            'slug': game_info.get('slug'),
            'title': game_info.get('title'),
            'description': game_info.get('description'),
            'startDate': game_info.get('startDate'),
            'endDate': game_info.get('endDate'),
            'active': game_info.get('active'),
            'closed': game_info.get('closed'),
            'volume': game_info.get('volume'),
            'liquidity': game_info.get('liquidity'),
            'competitive': game_info.get('competitive'),
            'score': game_info.get('score'),
            'eventDate': game_info.get('eventDate'),
            'startTime': game_info.get('startTime'),
            'seriesSlug': game_info.get('seriesSlug'),
            'negRisk': game_info.get('negRisk'),
            'live': game_info.get('live')
        }

        markets = game_info.get('markets', [])
        if markets:
            primary_market = markets[0]
            game_dict.update({
                'market_id': primary_market.get('id'),
                'market_question': primary_market.get('question'),
                'market_endDate': primary_market.get('endDate'),
                'outcomes': ", ".join(primary_market.get('outcomes', [])),
                'outcomePrices': ", ".join(primary_market.get('outcomePrices', [])),
                'market_volume': primary_market.get('volume'),
                'bestBid': primary_market.get('bestBid'),
                'bestAsk': primary_market.get('bestAsk'),
                'lastTradePrice': primary_market.get('lastTradePrice'),
            })

        games_list.append(game_dict)

    df = pd.DataFrame(games_list)
    return df

# Main loop
df_list = []
collection_date = datetime.utcnow().date().isoformat()

try:
    for sport_name, sport_slug in sports.items():
        url = f"https://polymarket.com/sports/{sport_slug}/games"
        response = requests.get(url)
        response.raise_for_status()

        json_data = extract_json_from_html(response.text)
        json_games_data = json_data['props']['pageProps']['initialState']['events']

        sport_df = parse_json_to_df(json_games_data, sport_name)
        sport_df['collection_date'] = collection_date
        df_list.append(sport_df)
except:
    print(f'{sport_name} has no events')

# Combine all sports DataFrames into one large DataFrame
all_sports_df = pd.concat(df_list, ignore_index=True)

# Save to SQLite
conn = sqlite3.connect("polymarket.db")
all_sports_df.to_sql("sports_volume", conn, if_exists="append", index=False)
conn.close()

print("Done. Total rows saved to SQLite:", len(all_sports_df))
