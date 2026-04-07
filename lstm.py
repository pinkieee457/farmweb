import os

import numpy as np
import pandas as pd
import torch
import torch.nn as nn
from sklearn.preprocessing import MinMaxScaler


FEATURE_COLUMNS = ["soil_signal", "temp", "rain", "humidity", "radiation", "wind"]
TRAIN_EPOCHS = max(1, int(os.getenv("LSTM_TRAIN_EPOCHS", "3")))


class SoilLSTM(nn.Module):
    def __init__(self, input_size: int):
        super().__init__()
        self.lstm = nn.LSTM(input_size, 64, batch_first=True)
        self.fc = nn.Linear(64, 1)

    def forward(self, x):
        out, _ = self.lstm(x)
        return self.fc(out[:, -1, :])


def soil_to_percent(series: pd.Series) -> pd.Series:
    scaled = series.astype(float) * 100.0
    return scaled.clip(lower=0, upper=100)


def build_soil_proxy(df: pd.DataFrame) -> pd.Series:
    proxy = (
        46
        + 1.8 * df["rain"].fillna(0)
        + 0.06 * df["humidity"].fillna(0)
        - 0.22 * df["temp"].fillna(0)
        - 0.015 * df["radiation"].fillna(0)
        - 0.35 * df["wind"].fillna(0)
    )
    return proxy.clip(lower=0, upper=100)


def prepare_dataset(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    result = df.copy()
    if "source" not in result.columns:
        result["source"] = "history"
    result["soil_actual"] = np.nan

    if "soil_moisture" in result.columns:
        result["soil_actual"] = soil_to_percent(result["soil_moisture"])

    for column in ["humidity", "radiation", "wind"]:
        if column not in result.columns:
            result[column] = 0.0

    result["soil_proxy"] = build_soil_proxy(result)
    result["soil_signal"] = result["soil_actual"].fillna(result["soil_proxy"])
    result["time"] = pd.to_datetime(result["time"])

    history_df = result[result["source"] == "history"].copy()
    forecast_df = result[result["source"] == "forecast"].copy()

    history_df = history_df.dropna(subset=["temp", "rain", "humidity", "radiation", "wind", "soil_signal"])
    forecast_df = forecast_df.dropna(subset=["temp", "rain", "humidity", "radiation", "wind"])

    return history_df, forecast_df


def build_irrigation_hint(predictions: np.ndarray) -> str:
    min_soil = float(predictions.min())
    mean_soil = float(predictions.mean())

    if min_soil < 30:
        return "Urgent irrigation +20%"
    if mean_soil < 40:
        return "Increase +10%"
    if mean_soil < 55:
        return "Maintain"
    return "Reduce -15%"


def soil_to_tension(soil_value: float) -> float:
    return max(10.0, min(80.0, 80.0 - soil_value))


def _build_fallback(history_df: pd.DataFrame, forecast_df: pd.DataFrame, forecast_hours: int) -> dict:
    base_history = history_df["soil_signal"].tail(24)
    latest_soil = float(base_history.iloc[-1])

    if len(forecast_df) >= forecast_hours:
        forecast_soil = build_soil_proxy(forecast_df.head(forecast_hours))
        future_array = forecast_soil.to_numpy(dtype=float)
    else:
        future_array = np.repeat(latest_soil, forecast_hours)

    return {
        "soil_prediction": float(future_array[0]),
        "tension_prediction": soil_to_tension(float(future_array[0])),
        "forecast_hours": forecast_hours,
        "soil_forecast": future_array.round(2).tolist(),
        "soil_history": base_history.round(2).tolist(),
        "history_time": history_df["time"].tail(len(base_history)).dt.strftime("%Y-%m-%d %H:%M").tolist(),
        "irrigation_hint": build_irrigation_hint(future_array),
    }


def run_lstm_prediction(csv_path: str, forecast_hours: int = 24) -> dict:
    df = pd.read_csv(csv_path)
    history_df, forecast_df = prepare_dataset(df)

    if len(history_df) < 12:
        raise ValueError("Not enough historical rows for prediction")

    seq_len = min(48, max(12, len(history_df) // 4))
    if len(history_df) <= seq_len:
        return _build_fallback(history_df, forecast_df, forecast_hours)

    feature_data = history_df[FEATURE_COLUMNS].to_numpy(dtype=float)
    scaler = MinMaxScaler()
    scaled_history = scaler.fit_transform(feature_data)

    sequences = []
    labels = []
    for idx in range(len(scaled_history) - seq_len):
        sequences.append(scaled_history[idx:idx + seq_len])
        labels.append(scaled_history[idx + seq_len][0])

    x = torch.tensor(np.array(sequences), dtype=torch.float32)
    y = torch.tensor(np.array(labels), dtype=torch.float32).unsqueeze(1)

    model = SoilLSTM(input_size=len(FEATURE_COLUMNS))
    optimizer = torch.optim.Adam(model.parameters(), lr=0.004)
    loss_fn = nn.MSELoss()

    model.train()
    for _ in range(TRAIN_EPOCHS):
        prediction = model(x)
        loss = loss_fn(prediction, y)
        optimizer.zero_grad()
        loss.backward()
        optimizer.step()

    model.eval()
    last_window = x[-1:].clone()
    future_rows = forecast_df.head(forecast_hours).copy()

    if future_rows.empty:
        return _build_fallback(history_df, forecast_df, forecast_hours)

    # Seed future exogenous inputs with forecast weather and evolving soil predictions.
    forecast_features = future_rows[["temp", "rain", "humidity", "radiation", "wind"]].to_numpy(dtype=float)
    future_soil = []

    with torch.no_grad():
        for step in range(min(forecast_hours, len(forecast_features))):
            scaled_soil = float(model(last_window).item())

            candidate_row = np.array([[scaled_soil, *forecast_features[step]]], dtype=float)
            restored = scaler.inverse_transform(candidate_row)[0]
            soil_value = float(np.clip(restored[0], 0, 100))
            future_soil.append(soil_value)

            next_row = np.array([[soil_value, *forecast_features[step]]], dtype=float)
            next_scaled = scaler.transform(next_row)
            next_tensor = torch.tensor(next_scaled.reshape(1, 1, -1), dtype=torch.float32)
            last_window = torch.cat([last_window[:, 1:, :], next_tensor], dim=1)

    if len(future_soil) < forecast_hours:
        future_soil.extend([future_soil[-1]] * (forecast_hours - len(future_soil)))

    future_array = np.array(future_soil[:forecast_hours], dtype=float)
    latest_soil = float(future_array[0])

    return {
        "soil_prediction": latest_soil,
        "tension_prediction": soil_to_tension(latest_soil),
        "forecast_hours": forecast_hours,
        "soil_forecast": future_array.round(2).tolist(),
        "soil_history": history_df["soil_signal"].tail(24).round(2).tolist(),
        "history_time": history_df["time"].tail(24).dt.strftime("%Y-%m-%d %H:%M").tolist(),
        "irrigation_hint": build_irrigation_hint(future_array),
    }


if __name__ == "__main__":
    result = run_lstm_prediction("lstm.csv")
    print("Predicted soil next 24h:")
    print(result["soil_forecast"])
    print(result["irrigation_hint"])
