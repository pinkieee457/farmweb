import random
import time
from datetime import datetime, timezone

import requests


BASE_URL = "http://127.0.0.1:8000"

DEVICES = [
    {
        "device_id": "arduino_wifi_north_01",
        "name": "Arduino WiFi North 01",
        "protocol": "wifi",
        "farm_id": "green_valley",
        "plot_id": "gv_north",
        "device_type": "Sensor",
        "device_mode": "simulated",
        "metrics": ["temperature", "humidity"],
        "device_key": "wifi-demo-key",
    },
    {
        "device_id": "lora_field_node_01",
        "name": "LoRa Field Node 01",
        "protocol": "lora",
        "farm_id": "green_valley",
        "plot_id": "gv_south",
        "device_type": "Sensor",
        "device_mode": "simulated",
        "metrics": ["temperature", "humidity"],
        "device_key": "lora-demo-key",
    },
]


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def register_devices() -> None:
    for device in DEVICES:
        response = requests.post(f"{BASE_URL}/iot/devices/register", json=device, timeout=10)
        response.raise_for_status()
        print("registered", device["device_id"], response.json()["device"]["status"])


def poll_and_execute_commands(device: dict) -> None:
    response = requests.get(
        f"{BASE_URL}/iot/devices/{device['device_id']}/commands/next",
        params={"device_key": device["device_key"]},
        timeout=10,
    )
    response.raise_for_status()
    command = response.json().get("command")
    if not command:
        return

    print(
        "command",
        device["device_id"],
        command["job_id"],
        command["cmd"],
        command.get("summary", ""),
    )

    requests.post(
        f"{BASE_URL}/iot/commands/{command['job_id']}/status",
        json={
            "device_id": device["device_id"],
            "device_key": device["device_key"],
            "status": "received",
            "timestamp": utc_now_iso(),
            "result": {"scheduled": bool(command.get("window"))},
        },
        timeout=10,
    ).raise_for_status()

    requests.post(
        f"{BASE_URL}/iot/commands/{command['job_id']}/status",
        json={
            "device_id": device["device_id"],
            "device_key": device["device_key"],
            "status": "completed",
            "timestamp": utc_now_iso(),
            "result": {
                "simulated": True,
                "applied_target": command.get("target", {}),
                "window": command.get("window", {}),
            },
        },
        timeout=10,
    ).raise_for_status()


def send_loop() -> None:
    phase = 0.0
    while True:
        timestamp = utc_now_iso()
        for device in DEVICES:
            base_temp = 22.5 if device["protocol"] == "wifi" else 24.0
            base_humidity = 61.0 if device["protocol"] == "wifi" else 57.0
            payload = {
                "device_id": device["device_id"],
                "device_key": device["device_key"],
                "protocol": device["protocol"],
                "farm_id": device["farm_id"],
                "plot_id": device["plot_id"],
                "timestamp": timestamp,
                "connection_state": "connected",
                "status": "online",
                "temperature": round(base_temp + random.uniform(-1.8, 1.8) + phase, 2),
                "humidity": round(base_humidity + random.uniform(-4.5, 4.5), 2),
                "battery": round(random.uniform(72, 98), 1),
                "rssi": round(random.uniform(-95, -50), 1),
                "snr": round(random.uniform(5, 12), 1),
            }
            response = requests.post(f"{BASE_URL}/iot/telemetry", json=payload, timeout=10)
            response.raise_for_status()
            device_view = response.json()["device"]
            print(
                "uplink",
                device["device_id"],
                device_view["status"],
                payload["temperature"],
                payload["humidity"],
            )
            poll_and_execute_commands(device)

        phase = (phase + 0.2) % 1.0
        time.sleep(5)


if __name__ == "__main__":
    print("Registering demo devices...")
    register_devices()
    print("Sending telemetry every 5 seconds. Press Ctrl+C to stop.")
    send_loop()
