"""Daily weather pipeline: collect -> store -> clean -> test -> deliver."""
import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen

import duckdb

# Change these to your own cities: name -> (latitude, longitude)
CITIES = {
    "Toronto": (43.65, -79.38),
    "Vancouver": (49.28, -123.12),
    "Montreal": (45.50, -73.57),
}

RAW = Path("data/raw")    # bronze: exactly as it arrived
GOLD = Path("data/gold")  # gold: ready for the dashboard
RAW.mkdir(parents=True, exist_ok=True)
GOLD.mkdir(parents=True, exist_ok=True)


# 1. COLLECT + STORE: save the raw answer, one file per city per day
def extract():
    run_date = datetime.now(timezone.utc).date().isoformat()
    for city, (lat, lon) in CITIES.items():
        params = urlencode({
            "latitude": lat,
            "longitude": lon,
            "daily": "temperature_2m_max,temperature_2m_min,precipitation_sum",
            "timezone": "auto",
            "past_days": 7,
            "forecast_days": 1,
        })
        url = f"https://api.open-meteo.com/v1/forecast?{params}"
        with urlopen(url, timeout=30) as response:
            answer = json.load(response)
        answer["city"] = city
        answer["run_date"] = run_date
        # Same day = same file name, so a second run replaces it
        (RAW / f"{run_date}_{city}.json").write_text(json.dumps(answer))


# 2. CLEAN: one row per city per day, keeping the newest version
SILVER = """
CREATE TABLE silver AS
WITH every_row AS (
    SELECT
        city,
        run_date::DATE                    AS run_date,
        unnest(daily.time)::DATE          AS date,
        unnest(daily.temperature_2m_max)  AS max_temp_c,
        unnest(daily.temperature_2m_min)  AS min_temp_c,
        unnest(daily.precipitation_sum)   AS rain_mm
    FROM read_json_auto('data/raw/*.json', union_by_name = true)
)
SELECT * FROM every_row
WHERE date < run_date                     -- only finished days
QUALIFY row_number() OVER (PARTITION BY city, date ORDER BY run_date DESC) = 1
"""

# 3. STAR SCHEMA: one fact table, two dimension tables
STAR = {
    "dim_city": """
        SELECT row_number() OVER (ORDER BY city) AS city_id, city
        FROM (SELECT DISTINCT city FROM silver)""",
    "dim_date": """
        SELECT DISTINCT date, year(date) AS year,
               monthname(date) AS month, dayname(date) AS weekday
        FROM silver""",
    "fact_weather": """
        SELECT c.city_id, s.date, s.max_temp_c, s.min_temp_c, s.rain_mm
        FROM silver s JOIN dim_city c USING (city)""",
}

# 4. TESTS: each query counts bad rows, so the right answer is always 0
TESTS = {
    "no empty temperatures": """
        SELECT count(*) FROM fact_weather
        WHERE max_temp_c IS NULL OR min_temp_c IS NULL""",
    "no duplicate city and date": """
        SELECT count(*) FROM (
            SELECT city_id, date FROM fact_weather
            GROUP BY ALL HAVING count(*) > 1)""",
    "temperatures make sense": """
        SELECT count(*) FROM fact_weather
        WHERE max_temp_c < min_temp_c
           OR max_temp_c > -100 OR min_temp_c < -90""",
}


def main():
    extract()
    db = duckdb.connect()
    db.execute(SILVER)
    for table, sql in STAR.items():
        db.execute(f"CREATE TABLE {table} AS {sql}")

    for name, sql in TESTS.items():
        bad_rows = db.execute(sql).fetchone()[0]
        print(f"{'PASS' if bad_rows == 0 else 'FAIL'}: {name}")
        if bad_rows:
            raise SystemExit("Stopped. Bad data did not reach the dashboard.")

    # 5. DELIVER: only runs if every test passed
    for table in STAR:
        db.execute(f"COPY (SELECT * FROM {table} ORDER BY ALL) "
                   f"TO '{GOLD}/{table}.csv' (HEADER)")
    rows = db.execute("SELECT count(*) FROM fact_weather").fetchone()[0]
    print(f"Done. fact_weather has {rows} rows.")


if __name__ == "__main__":
    main()
