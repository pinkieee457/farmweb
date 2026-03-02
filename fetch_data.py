import requests
import pandas as pd
from datetime import datetime, timedelta

def fetch_weather_csv(latitude: float, longitude: float, days: int = 14, out_csv: str = "lstm.csv"):
    # ===== 自动生成日期 =====
    end_date = datetime.today()
    start_date = end_date - timedelta(days=days)

    start_str = start_date.strftime("%Y-%m-%d")
    end_str = end_date.strftime("%Y-%m-%d")

    print("Fetching from", start_str, "to", end_str, "lat/lon:", latitude, longitude)

    # ===== API =====
    url = "https://archive-api.open-meteo.com/v1/archive"
    params = {
        "latitude": latitude,
        "longitude": longitude,
        "start_date": start_str,
        "end_date": end_str,
        "hourly": "temperature_2m,precipitation"
    }

    r = requests.get(url, params=params, timeout=30)
    r.raise_for_status()
    data = r.json()

    hourly = data.get("hourly", {})
    if not hourly or "time" not in hourly:
        raise RuntimeError(f"Open-Meteo returned no hourly data: {data}")

    df = pd.DataFrame({
        "time": hourly["time"],
        "temp": hourly["temperature_2m"],
        "rain": hourly["precipitation"]
    })

    df.to_csv(out_csv, index=False)
    print(f"Saved {out_csv}, rows={len(df)}")
    return df


