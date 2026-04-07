import os
from datetime import datetime, timedelta

import pandas as pd
import requests


ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
OPEN_METEO_TIMEOUT_SECONDS = float(os.getenv("OPEN_METEO_TIMEOUT_SECONDS", "8"))
HOURLY_FEATURES = [
    "temperature_2m",
    "precipitation",
    "relative_humidity_2m",
    "shortwave_radiation",
    "wind_speed_10m",
    "soil_moisture_0_to_1cm",
]


def _request_json(url: str, params: dict) -> dict:
    response = requests.get(url, params=params, timeout=OPEN_METEO_TIMEOUT_SECONDS)
    response.raise_for_status()
    return response.json()


def _to_frame(hourly: dict, source: str) -> pd.DataFrame:
    if not hourly or "time" not in hourly:
        raise RuntimeError(f"Open-Meteo returned no hourly data: {hourly}")

    df = pd.DataFrame({
        "time": hourly["time"],
        "temp": hourly.get("temperature_2m"),
        "rain": hourly.get("precipitation"),
        "humidity": hourly.get("relative_humidity_2m"),
        "radiation": hourly.get("shortwave_radiation"),
        "wind": hourly.get("wind_speed_10m"),
        "soil_moisture": hourly.get("soil_moisture_0_to_1cm"),
    })
    df["source"] = source
    return df


def fetch_weather_csv(
    latitude: float,
    longitude: float,
    days: int = 30,
    forecast_hours: int = 24,
    out_csv: str = "lstm.csv",
):
    end_date = datetime.today()
    start_date = end_date - timedelta(days=days)

    archive_params = {
        "latitude": latitude,
        "longitude": longitude,
        "start_date": start_date.strftime("%Y-%m-%d"),
        "end_date": end_date.strftime("%Y-%m-%d"),
        "hourly": ",".join(HOURLY_FEATURES),
        "timezone": "auto",
    }

    forecast_days = max(2, min(16, (forecast_hours + 23) // 24))
    forecast_params = {
        "latitude": latitude,
        "longitude": longitude,
        "hourly": ",".join(HOURLY_FEATURES),
        "forecast_days": forecast_days,
        "timezone": "auto",
    }

    print(
        "Fetching archive and forecast",
        archive_params["start_date"],
        archive_params["end_date"],
        "lat/lon:",
        latitude,
        longitude,
    )

    archive_data = _request_json(ARCHIVE_URL, archive_params)
    forecast_data = _request_json(FORECAST_URL, forecast_params)

    history_df = _to_frame(archive_data.get("hourly", {}), "history")
    forecast_df = _to_frame(forecast_data.get("hourly", {}), "forecast").head(forecast_hours)

    full_df = pd.concat([history_df, forecast_df], ignore_index=True)
    full_df["time"] = pd.to_datetime(full_df["time"])
    full_df = full_df.sort_values("time").drop_duplicates(subset=["time", "source"], keep="last")

    out_path = os.path.abspath(out_csv)
    full_df.to_csv(out_path, index=False)
    print(f"Saved {out_path}, rows={len(full_df)}")
    return full_df
