import requests
import pandas as pd
import sqlite3
from datetime import datetime

url = 'https://citibikenyc.com/bikesharefe-gql'

payload = {
    "operationName": "GetSupply",
    "variables": {"input": {"regionCode": "BKN", "rideablePageLimit": 1000}},
    "query": """
        fragment NoticeFields on Notice {
            localizedTitle
            localizedDescription
            url
            __typename
        }
        query GetSupply($input: SupplyInput) {
            supply(input: $input) {
                stations {
                    stationId
                    stationName
                    location {
                        lat
                        lng
                        __typename
                    }
                    bikesAvailable
                    bikeDocksAvailable
                    ebikesAvailable
                    scootersAvailable
                    totalBikesAvailable
                    totalRideablesAvailable
                    isValet
                    isOffline
                    isLightweight
                    notices {
                        ...NoticeFields
                        __typename
                    }
                    siteId
                    ebikes {
                        rideableName
                        batteryStatus {
                            distanceRemaining {
                                value
                                unit
                                __typename
                            }
                            percent
                            __typename
                        }
                        __typename
                    }
                    lastUpdatedMs
                    __typename
                }
            }
        }
    """
}

# Fetch data from API
response = requests.post(url, json=payload)

if response.status_code != 200:
    raise Exception(f"API request failed with status code {response.status_code}: {response.text}")

results = response.json()
stations = results.get("data", {}).get("supply", {}).get("stations", [])

# Parsing functions
def parse_station_and_ebike_data(station_data):
    """Parse station and e-bike data into separate dictionaries."""
    last_updated = datetime.utcfromtimestamp(station_data.get("lastUpdatedMs", 0) / 1000).strftime('%Y-%m-%d %H:%M:%S')
    station_info = {
        "station_id": station_data.get("stationId"),
        "station_name": station_data.get("stationName"),
        "latitude": station_data.get("location", {}).get("lat"),
        "longitude": station_data.get("location", {}).get("lng"),
        "bike_docks_available": station_data.get("bikeDocksAvailable"),
        "bikes_available": station_data.get("bikesAvailable"),
        "ebikes_available": station_data.get("ebikesAvailable"),
        "total_bikes_available": station_data.get("totalBikesAvailable"),
        "total_rideables_available": station_data.get("totalRideablesAvailable"),
        "is_valet": station_data.get("isValet"),
        "is_offline": station_data.get("isOffline"),
        "last_updated": last_updated
    }

    ebike_data = []
    for ebike in station_data.get("ebikes", []):
        unique_id = f"{station_data.get('stationId')}_{ebike.get('rideableName')}_{last_updated}"
        ebike_data.append({
            "station_id": station_data.get("stationId"),
            "rideable_name": ebike.get("rideableName"),
            "battery_percent": ebike.get("batteryStatus", {}).get("percent"),
            "battery_distance_remaining": ebike.get("batteryStatus", {}).get("distanceRemaining", {}).get("value"),
            "battery_distance_unit": ebike.get("batteryStatus", {}).get("distanceRemaining", {}).get("unit"),
            "unique_id": unique_id,
            "last_updated": last_updated
        })

    return station_info, ebike_data

def process_all_stations(data):
    """Process all station data and return DataFrames for stations and e-bikes."""
    stations = []
    ebikes = []

    for station_data in data:
        station_info, ebike_data = parse_station_and_ebike_data(station_data)
        stations.append(station_info)
        ebikes.extend(ebike_data)

    # Convert to DataFrames
    station_df = pd.DataFrame(stations)
    ebike_df = pd.DataFrame(ebikes)

    return station_df, ebike_df

def save_to_sqlite(station_df, ebike_df, db_name="citibike_data.db"):
    """Save station and e-bike data to SQLite."""
    conn = sqlite3.connect(db_name)
    cursor = conn.cursor()

    # Create tables if they don't exist
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS citi_bike_stations (
            station_id TEXT PRIMARY KEY,
            station_name TEXT,
            latitude REAL,
            longitude REAL,
            bike_docks_available INTEGER,
            bikes_available INTEGER,
            ebikes_available INTEGER,
            total_bikes_available INTEGER,
            total_rideables_available INTEGER,
            is_valet BOOLEAN,
            is_offline BOOLEAN,
            last_updated TEXT
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS citi_bike_bikes (
            unique_id TEXT PRIMARY KEY,
            station_id TEXT,
            rideable_name TEXT,
            battery_percent INTEGER,
            battery_distance_remaining REAL,
            battery_distance_unit TEXT,
            last_updated TEXT
        )
    """)

    # Insert or update station data
    for _, row in station_df.iterrows():
        cursor.execute("""
            INSERT OR REPLACE INTO citi_bike_stations (
                station_id, station_name, latitude, longitude, bike_docks_available,
                bikes_available, ebikes_available, total_bikes_available,
                total_rideables_available, is_valet, is_offline, last_updated
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            row["station_id"], row["station_name"], row["latitude"], row["longitude"],
            row["bike_docks_available"], row["bikes_available"], row["ebikes_available"],
            row["total_bikes_available"], row["total_rideables_available"], row["is_valet"],
            row["is_offline"], row["last_updated"]
        ))

    # Insert e-bike data with `INSERT OR IGNORE` to avoid duplicates
    for _, row in ebike_df.iterrows():
        cursor.execute("""
            INSERT OR IGNORE INTO citi_bike_bikes (
                unique_id, station_id, rideable_name, battery_percent,
                battery_distance_remaining, battery_distance_unit, last_updated
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            row["unique_id"], row["station_id"], row["rideable_name"],
            row["battery_percent"], row["battery_distance_remaining"],
            row["battery_distance_unit"], row["last_updated"]
        ))

    conn.commit()
    conn.close()



# Process the data
station_df, ebike_df = process_all_stations(stations)

# Save to SQLite
save_to_sqlite(station_df, ebike_df)

print("Data saved to SQLite database.")





