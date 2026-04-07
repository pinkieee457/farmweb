import json
import os
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Optional
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from jose import JWTError, jwt
from passlib.context import CryptContext
from pydantic import BaseModel, Field

app = FastAPI()


def _parse_csv_env(name: str) -> list[str]:
    raw = os.getenv(name, "")
    return [item.strip() for item in raw.split(",") if item.strip()]


CORS_ORIGINS = _parse_csv_env("CORS_ORIGINS") or ["*"]

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
USERS_FILE = os.path.join(BASE_DIR, "users.json")
DEVICE_STORE_FILE = os.path.join(BASE_DIR, "device_store.json")
DEVICE_OFFLINE_AFTER_SECONDS = int(os.getenv("DEVICE_OFFLINE_AFTER_SECONDS", "90"))
MAX_TELEMETRY_POINTS_PER_DEVICE = int(os.getenv("MAX_TELEMETRY_POINTS_PER_DEVICE", "120"))
MAX_DEVICE_COMMAND_HISTORY = int(os.getenv("MAX_DEVICE_COMMAND_HISTORY", "300"))

SECRET_KEY = os.getenv("SMARTFARM_SECRET_KEY", "SMARTFARM_SECRET")
ALGORITHM = "HS256"
TOKEN_EXPIRE_MIN = int(os.getenv("TOKEN_EXPIRE_MIN", "60"))

pwd_context = CryptContext(schemes=["pbkdf2_sha256"])
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="login")
oauth2_optional = OAuth2PasswordBearer(tokenUrl="login", auto_error=False)

SUPPORTED_DEVICE_COMMANDS: dict[str, str] = {
    "IRRIGATE": "Start irrigation with target amount (L/m2) or duration (min).",
    "SET_VALVE": "Open/close a valve, or set an opening percentage.",
    "SET_PUMP": "Turn a pump on/off and optionally set a speed.",
    "SCHEDULE": "Run a command in a future execution window.",
    "STOP": "Emergency stop that closes valves and stops pumps.",
    "CALIBRATE": "Calibration or maintenance workflow for a device.",
    "QUERY_STATUS": "Ask a device to report current state and active faults.",
}

DEVICE_COMMAND_STATUS = {
    "queued",
    "dispatched",
    "received",
    "running",
    "completed",
    "failed",
    "cancelled",
}

ROLE_CONFIG: dict[str, dict[str, Any]] = {
    "super_admin": {
        "label": "Super Admin",
        "landing_view": "portfolio",
        "permissions": [
            "view:portfolio",
            "view:farm",
            "manage:users",
            "manage:farms",
            "manage:tasks",
            "view:predictive_insights",
            "view:devices",
        ],
        "nav": [
            "Overview",
            "Farms",
            "Live Monitoring",
            "Predictive Insights",
            "Tasks",
            "Devices",
            "Performance Analytics",
            "Users & Permissions",
            "Settings",
        ],
    },
    "executive": {
        "label": "Farm Owner / Executive",
        "landing_view": "portfolio",
        "permissions": [
            "view:portfolio",
            "view:farm",
            "view:analytics",
            "view:predictive_insights",
            "view:alerts",
        ],
        "nav": [
            "Overview",
            "Farms",
            "Predictive Insights",
            "Performance Analytics",
            "Alerts",
        ],
    },
    "farm_manager": {
        "label": "Farm Manager",
        "landing_view": "farm_dashboard",
        "permissions": [
            "view:farm",
            "manage:tasks",
            "view:devices",
            "view:predictive_insights",
            "view:alerts",
        ],
        "nav": [
            "Overview",
            "Live Monitoring",
            "Predictive Insights",
            "Tasks",
            "Devices",
            "Alerts",
            "Settings",
        ],
    },
    "technician": {
        "label": "Field Technician",
        "landing_view": "farm_dashboard",
        "permissions": [
            "view:farm",
            "view:assigned_plots",
            "update:tasks",
            "view:devices",
            "view:alerts",
        ],
        "nav": [
            "Overview",
            "My Tasks",
            "Assigned Fields",
            "Devices",
            "Alerts",
        ],
    },
    "visitor": {
        "label": "Visitor / Public User",
        "landing_view": "public_overview",
        "permissions": [
            "view:public",
        ],
        "nav": [
            "Public Overview",
            "Farm Story",
            "Sustainability Metrics",
            "Crop Gallery",
        ],
    },
}

NAV_ROUTE_MAP = {
    "Overview": "overview",
    "Public Overview": "overview",
    "Farms": "farms",
    "Live Monitoring": "monitoring",
    "Predictive Insights": "insights",
    "Tasks": "tasks",
    "My Tasks": "tasks",
    "Devices": "devices",
    "Alerts": "alerts",
    "Settings": "settings",
    "Performance Analytics": "performance",
    "Users & Permissions": "users",
    "Assigned Fields": "fields",
    "Farm Story": "story",
    "Sustainability Metrics": "sustainability",
    "Crop Gallery": "gallery",
}

DEFAULT_USER_PREFERENCES = {
    "theme_palette": "meadow",
    "background_style": "mist",
    "avatar_style": "initials",
    "dashboard_density": "comfortable",
    "default_time_range": "24h",
    "landing_page": "overview",
}

PREFERENCE_OPTIONS = {
    "theme_palette": {"meadow", "coast", "harvest"},
    "background_style": {"mist", "grid", "orchard"},
    "avatar_style": {"initials", "leaf", "sun", "water", "barn"},
    "dashboard_density": {"comfortable", "compact"},
    "default_time_range": {"24h", "7d", "30d"},
}

FARM_TYPE_DEFAULTS = {
    "Open Field": {
        "supported_metrics": ["temperature", "humidity", "soil_moisture", "rainfall"],
        "modules": ["realtime", "forecast", "tasks", "devices", "yield"],
    },
    "Greenhouse": {
        "supported_metrics": ["temperature", "humidity", "soil_moisture", "co2", "irrigation_control"],
        "modules": ["realtime", "forecast", "tasks", "devices", "automation", "yield"],
    },
    "Orchard": {
        "supported_metrics": ["temperature", "humidity", "soil_moisture", "rainfall", "camera_feed"],
        "modules": ["realtime", "forecast", "tasks", "devices", "vision"],
    },
}

FARM_CATALOG: dict[str, dict[str, Any]] = {
    "green_valley": {
        "id": "green_valley",
        "name": "Green Valley",
        "type": "Open Field",
        "organization": "SmartFarm Group",
        "latitude": 31.2304,
        "longitude": 121.4737,
        "weather_station": "GV-WS-01",
        "supported_metrics": ["temperature", "humidity", "soil_moisture", "ph", "rainfall"],
        "modules": ["realtime", "forecast", "tasks", "devices", "cost", "yield"],
        "kpis": {
            "yield_tons": 142.5,
            "water_today_m3": 86.0,
            "active_alerts": 3,
            "cost_today_usd": 1180.0,
            "risk_score": 41,
        },
        "plots": [
            {"id": "gv_north", "name": "North Plot", "latitude": 31.2352, "longitude": 121.4692},
            {"id": "gv_south", "name": "South Plot", "latitude": 31.2263, "longitude": 121.4761},
            {"id": "gv_east", "name": "East Plot", "latitude": 31.2288, "longitude": 121.4821},
        ],
        "devices": [
            {"name": "Soil Sensor #1", "type": "Sensor", "status": "Online", "plot_id": "gv_north", "last_seen": "2 min ago"},
            {"name": "Weather Node", "type": "Sensor", "status": "Online", "plot_id": "gv_south", "last_seen": "5 min ago"},
            {"name": "Valve #2", "type": "Actuator", "status": "Offline", "plot_id": "gv_east", "last_seen": "3 hours ago"},
        ],
        "tasks": [
            {"title": "Inspect drip line", "assignee": "Technician A", "status": "In Progress", "plot_id": "gv_north", "priority": "High"},
            {"title": "Adjust fertilizer ratio", "assignee": "Manager", "status": "Open", "plot_id": "gv_south", "priority": "Medium"},
            {"title": "Calibrate pH probe", "assignee": "Technician B", "status": "Open", "plot_id": "gv_east", "priority": "Low"},
        ],
        "alerts": [
            {"title": "Soil moisture dropping", "detail": "Below 32% for 1 hour", "severity": "danger", "plot_id": "gv_north", "time": "10m"},
            {"title": "Temperature high", "detail": "29.8C, consider ventilation", "severity": "warn", "plot_id": "gv_south", "time": "22m"},
            {"title": "Rain forecast", "detail": "1-3 mm expected next 12h", "severity": "info", "plot_id": "gv_east", "time": "2h"},
        ],
    },
    "river_bend": {
        "id": "river_bend",
        "name": "River Bend",
        "type": "Dryland Field",
        "organization": "SmartFarm Group",
        "latitude": 30.5728,
        "longitude": 104.0668,
        "weather_station": "RB-WS-09",
        "supported_metrics": ["temperature", "humidity", "rainfall"],
        "modules": ["realtime", "forecast", "tasks", "devices", "yield"],
        "kpis": {
            "yield_tons": 98.4,
            "water_today_m3": 52.0,
            "active_alerts": 1,
            "cost_today_usd": 760.0,
            "risk_score": 29,
        },
        "plots": [
            {"id": "rb_a", "name": "Plot A", "latitude": 30.5781, "longitude": 104.0601},
            {"id": "rb_b", "name": "Plot B", "latitude": 30.5682, "longitude": 104.0723},
        ],
        "devices": [
            {"name": "Weather Node #2", "type": "Sensor", "status": "Online", "plot_id": "rb_a", "last_seen": "1 min ago"},
            {"name": "Main Pump", "type": "Actuator", "status": "Online", "plot_id": "rb_b", "last_seen": "4 min ago"},
        ],
        "tasks": [
            {"title": "Check pump vibration", "assignee": "Technician C", "status": "Open", "plot_id": "rb_b", "priority": "High"},
            {"title": "Review irrigation window", "assignee": "Manager", "status": "Done", "plot_id": "rb_a", "priority": "Low"},
        ],
        "alerts": [
            {"title": "Wind speed rising", "detail": "Above 12m/s in Plot A", "severity": "warn", "plot_id": "rb_a", "time": "35m"},
        ],
    },
    "sunrise_glasshouse": {
        "id": "sunrise_glasshouse",
        "name": "Sunrise Glasshouse",
        "type": "Greenhouse",
        "organization": "FreshLeaf Co-op",
        "latitude": 23.1291,
        "longitude": 113.2644,
        "weather_station": "SG-CTRL-03",
        "supported_metrics": ["temperature", "humidity", "soil_moisture", "co2", "camera_feed", "irrigation_control"],
        "modules": ["realtime", "forecast", "tasks", "devices", "yield", "vision", "automation"],
        "kpis": {
            "yield_tons": 76.2,
            "water_today_m3": 37.0,
            "active_alerts": 2,
            "cost_today_usd": 940.0,
            "risk_score": 33,
        },
        "plots": [
            {"id": "sg_row_1", "name": "Row 1", "latitude": 23.1294, "longitude": 113.2640},
            {"id": "sg_row_2", "name": "Row 2", "latitude": 23.1288, "longitude": 113.2649},
        ],
        "devices": [
            {"name": "CO2 Controller", "type": "Controller", "status": "Online", "plot_id": "sg_row_1", "last_seen": "now"},
            {"name": "Camera #4", "type": "Camera", "status": "Online", "plot_id": "sg_row_2", "last_seen": "20 sec ago"},
            {"name": "Irrigation Valve #8", "type": "Actuator", "status": "Online", "plot_id": "sg_row_2", "last_seen": "2 min ago"},
        ],
        "tasks": [
            {"title": "Check leaf disease model output", "assignee": "Tech Lead", "status": "In Progress", "plot_id": "sg_row_2", "priority": "High"},
            {"title": "Clean camera lens", "assignee": "Technician D", "status": "Open", "plot_id": "sg_row_2", "priority": "Medium"},
        ],
        "alerts": [
            {"title": "Humidity spike", "detail": "RH above 88% in Row 2", "severity": "warn", "plot_id": "sg_row_2", "time": "8m"},
            {"title": "Camera occlusion risk", "detail": "Lens blur confidence 0.72", "severity": "info", "plot_id": "sg_row_2", "time": "1h"},
        ],
    },
    "public_demo": {
        "id": "public_demo",
        "name": "Public Demo Farm",
        "type": "Showcase",
        "organization": "SmartFarm Public",
        "latitude": 34.3416,
        "longitude": 108.9398,
        "weather_station": "PUBLIC-WS",
        "supported_metrics": ["temperature", "humidity", "rainfall"],
        "modules": ["realtime", "public_story", "sustainability"],
        "kpis": {
            "yield_tons": 42.0,
            "water_today_m3": 18.0,
            "active_alerts": 0,
            "cost_today_usd": 310.0,
            "risk_score": 12,
        },
        "plots": [
            {"id": "public_zone", "name": "Public Zone", "latitude": 34.3416, "longitude": 108.9398},
        ],
        "devices": [
            {"name": "Weather Node Public", "type": "Sensor", "status": "Online", "plot_id": "public_zone", "last_seen": "3 min ago"},
        ],
        "tasks": [],
        "alerts": [],
    },
}


def _all_farm_ids() -> list[str]:
    return list(FARM_CATALOG.keys())


def _slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", value.lower()).strip("_")
    return slug or "farm"


def _normalize_preferences(raw: Any) -> dict[str, Any]:
    source = raw if isinstance(raw, dict) else {}
    result = DEFAULT_USER_PREFERENCES.copy()

    for key, allowed in PREFERENCE_OPTIONS.items():
        candidate = source.get(key)
        if isinstance(candidate, str) and candidate in allowed:
            result[key] = candidate

    landing_page = source.get("landing_page")
    if isinstance(landing_page, str) and landing_page in set(NAV_ROUTE_MAP.values()):
        result["landing_page"] = landing_page

    return result


def _normalize_custom_farm(username: str, raw: Any, index: int) -> Optional[dict[str, Any]]:
    if not isinstance(raw, dict):
        return None

    name = str(raw.get("name", "")).strip()
    if not name:
        return None

    farm_type = str(raw.get("type", "Open Field")).strip() or "Open Field"
    defaults = FARM_TYPE_DEFAULTS.get(farm_type, FARM_TYPE_DEFAULTS["Open Field"])

    try:
        latitude = float(raw.get("latitude"))
        longitude = float(raw.get("longitude"))
    except (TypeError, ValueError):
        return None

    farm_id = str(raw.get("id", "")).strip() or f"custom_{_slugify(username)}_{_slugify(name)}"
    if not farm_id:
        farm_id = f"custom_{_slugify(username)}_{index + 1}"

    plot_id = f"{farm_id}_main"
    provided_plots = raw.get("plots") if isinstance(raw.get("plots"), list) else []
    plots: list[dict[str, Any]] = []
    for plot in provided_plots:
        if not isinstance(plot, dict):
            continue
        plot_name = str(plot.get("name", "")).strip()
        if not plot_name:
            continue
        try:
            plot_lat = float(plot.get("latitude", latitude))
            plot_lon = float(plot.get("longitude", longitude))
        except (TypeError, ValueError):
            plot_lat = latitude
            plot_lon = longitude
        plot_key = str(plot.get("id", "")).strip() or f"{farm_id}_{_slugify(plot_name)}"
        plots.append({
            "id": plot_key,
            "name": plot_name,
            "latitude": plot_lat,
            "longitude": plot_lon,
        })

    if not plots:
        plots = [{
            "id": plot_id,
            "name": "Main Plot",
            "latitude": latitude,
            "longitude": longitude,
        }]

    metrics = raw.get("supported_metrics")
    modules = raw.get("modules")
    kpis = raw.get("kpis") if isinstance(raw.get("kpis"), dict) else {}

    return {
        "id": farm_id,
        "name": name,
        "type": farm_type,
        "organization": str(raw.get("organization", f"{username} Farm")).strip() or f"{username} Farm",
        "latitude": latitude,
        "longitude": longitude,
        "weather_station": str(raw.get("weather_station", f"CUSTOM-{farm_id[:8].upper()}")).strip() or f"CUSTOM-{farm_id[:8].upper()}",
        "supported_metrics": [str(item) for item in metrics] if isinstance(metrics, list) and metrics else defaults["supported_metrics"],
        "modules": [str(item) for item in modules] if isinstance(modules, list) and modules else defaults["modules"],
        "kpis": {
            "yield_tons": float(kpis.get("yield_tons", 0.0)),
            "water_today_m3": float(kpis.get("water_today_m3", 0.0)),
            "active_alerts": int(kpis.get("active_alerts", 0)),
            "cost_today_usd": float(kpis.get("cost_today_usd", 0.0)),
            "risk_score": int(kpis.get("risk_score", 0)),
        },
        "plots": plots,
        "devices": raw.get("devices") if isinstance(raw.get("devices"), list) else [],
        "tasks": raw.get("tasks") if isinstance(raw.get("tasks"), list) else [],
        "alerts": raw.get("alerts") if isinstance(raw.get("alerts"), list) else [],
        "is_custom": True,
        "owner": username,
    }


def _normalize_custom_farms(username: str, raw: Any) -> list[dict[str, Any]]:
    source = raw if isinstance(raw, list) else []
    normalized: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for index, farm in enumerate(source):
        normalized_farm = _normalize_custom_farm(username, farm, index)
        if not normalized_farm:
            continue
        original_id = normalized_farm["id"]
        farm_id = original_id
        suffix = 1
        while farm_id in FARM_CATALOG or farm_id in seen_ids:
            suffix += 1
            farm_id = f"{original_id}_{suffix}"
        normalized_farm["id"] = farm_id
        for plot_index, plot in enumerate(normalized_farm["plots"]):
            plot["id"] = f"{farm_id}_plot_{plot_index + 1}"
        seen_ids.add(farm_id)
        normalized.append(normalized_farm)

    return normalized


def _build_farm_catalog(custom_farms: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    catalog = {farm_id: dict(farm) for farm_id, farm in FARM_CATALOG.items()}
    for farm in custom_farms:
        catalog[farm["id"]] = farm
    return catalog


def _farm_catalog_for_user(user: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return _build_farm_catalog(user.get("custom_farms", []))


def _all_plot_ids_for_farm(farm_catalog: dict[str, dict[str, Any]], farm_id: str) -> list[str]:
    farm = farm_catalog.get(farm_id, {})
    return [plot["id"] for plot in farm.get("plots", [])]


def _normalize_plot_scope(
    plot_scope: Any,
    farm_ids: list[str],
    farm_catalog: dict[str, dict[str, Any]],
) -> dict[str, list[str]]:
    normalized: dict[str, list[str]] = {}
    incoming = plot_scope if isinstance(plot_scope, dict) else {}

    for farm_id in farm_ids:
        allowed = _all_plot_ids_for_farm(farm_catalog, farm_id)
        selected = incoming.get(farm_id, [])
        if not isinstance(selected, list):
            selected = []
        selected_clean = [plot_id for plot_id in selected if plot_id in allowed]
        normalized[farm_id] = selected_clean or allowed
    return normalized


def _default_farm_ids_for_role(role: str) -> list[str]:
    if role == "super_admin":
        return _all_farm_ids()
    if role == "visitor":
        return ["public_demo"]
    return []


def _normalize_user_record(username: str, raw: Any) -> dict[str, Any]:
    if isinstance(raw, str):
        raw = {"password_hash": raw}
    elif not isinstance(raw, dict):
        raw = {}

    role = str(raw.get("role", "farm_manager")).strip()
    if role not in ROLE_CONFIG:
        role = "farm_manager"

    custom_farms = _normalize_custom_farms(username, raw.get("custom_farms"))
    farm_catalog = _build_farm_catalog(custom_farms)
    preferences = _normalize_preferences(raw.get("preferences"))

    farm_ids_raw = raw.get("farm_ids")
    if role == "super_admin":
        farm_ids = list(farm_catalog.keys())
    else:
        if isinstance(farm_ids_raw, list):
            farm_ids = [farm_id for farm_id in farm_ids_raw if farm_id in farm_catalog]
        else:
            farm_ids = []
        if not farm_ids:
            farm_ids = _default_farm_ids_for_role(role)
        custom_ids = [farm["id"] for farm in custom_farms]
        for farm_id in custom_ids:
            if farm_id not in farm_ids:
                farm_ids.append(farm_id)

    farm_ids = list(dict.fromkeys(farm_ids))
    plot_scope = _normalize_plot_scope(raw.get("plot_scope"), farm_ids, farm_catalog)

    default_farm_id = raw.get("default_farm_id")
    if default_farm_id not in farm_ids:
        default_farm_id = farm_ids[0] if farm_ids else None

    default_plot_id = raw.get("default_plot_id", "all")
    allowed_default_plot = set(plot_scope.get(default_farm_id, []))
    if default_plot_id != "all" and default_plot_id not in allowed_default_plot:
        default_plot_id = "all"

    return {
        "password_hash": str(raw.get("password_hash", "")).strip(),
        "display_name": str(raw.get("display_name", username)).strip() or username,
        "role": role,
        "preferences": preferences,
        "custom_farms": custom_farms,
        "farm_ids": farm_ids,
        "plot_scope": plot_scope,
        "default_farm_id": default_farm_id,
        "default_plot_id": default_plot_id,
    }


def load_users() -> dict[str, dict[str, Any]]:
    if not os.path.exists(USERS_FILE):
        return {}

    try:
        with open(USERS_FILE, "r", encoding="utf-8") as f:
            raw_data = json.load(f)
    except Exception as e:
        print(f"[WARN] Failed to load users.json: {e}")
        return {}

    if not isinstance(raw_data, dict):
        return {}

    normalized: dict[str, dict[str, Any]] = {}
    for username, user_data in raw_data.items():
        normalized[username] = _normalize_user_record(username, user_data)
    return normalized


def save_users() -> None:
    try:
        with open(USERS_FILE, "w", encoding="utf-8") as f:
            json.dump(users_db, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"[ERROR] Failed to save users.json: {e}")


def _default_device_store() -> dict[str, Any]:
    return {
        "devices": {},
        "telemetry": {},
        "commands": [],
    }


def _normalize_device_record(device_id: str, raw: Any) -> dict[str, Any]:
    source = raw if isinstance(raw, dict) else {}
    latest_reading = source.get("latest_reading") if isinstance(source.get("latest_reading"), dict) else {}
    metrics = source.get("metrics") if isinstance(source.get("metrics"), list) else []
    device_key = str(source.get("device_key", "")).strip()
    raw_mode = str(source.get("device_mode", "")).strip().lower()
    if raw_mode not in {"physical", "simulated"}:
        raw_mode = "simulated" if "demo" in device_key.lower() else "physical"
    telemetry_count = int(source.get("telemetry_count", 0) or 0)
    first_telemetry_at = str(source.get("first_telemetry_at", "")).strip()
    last_telemetry_at = str(source.get("last_telemetry_at", "")).strip()

    return {
        "device_id": device_id,
        "name": str(source.get("name", device_id)).strip() or device_id,
        "device_type": str(source.get("device_type", "Sensor")).strip() or "Sensor",
        "protocol": str(source.get("protocol", "wifi")).strip().lower() or "wifi",
        "farm_id": str(source.get("farm_id", "")).strip(),
        "plot_id": str(source.get("plot_id", "")).strip(),
        "metrics": [str(metric).strip() for metric in metrics if str(metric).strip()],
        "firmware": str(source.get("firmware", "")).strip(),
        "device_key": device_key,
        "device_mode": raw_mode,
        "registered_at": str(source.get("registered_at", "")).strip(),
        "last_seen_at": str(source.get("last_seen_at", "")).strip(),
        "first_telemetry_at": first_telemetry_at,
        "last_telemetry_at": last_telemetry_at,
        "telemetry_count": max(0, telemetry_count),
        "connection_state": str(source.get("connection_state", "registered")).strip() or "registered",
        "status": str(source.get("status", "online")).strip() or "online",
        "latest_reading": {
            key: value
            for key, value in latest_reading.items()
            if key in {"timestamp", "temperature", "humidity", "battery", "rssi", "snr"}
        },
    }


def _sanitize_jsonish(value: Any, depth: int = 0) -> Any:
    if depth > 4:
        return None
    if isinstance(value, dict):
        result: dict[str, Any] = {}
        for key, item in value.items():
            clean_key = str(key).strip()
            if not clean_key:
                continue
            result[clean_key] = _sanitize_jsonish(item, depth + 1)
        return result
    if isinstance(value, list):
        return [_sanitize_jsonish(item, depth + 1) for item in value[:20]]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def _normalize_device_command(raw: Any) -> Optional[dict[str, Any]]:
    source = raw if isinstance(raw, dict) else {}
    device_id = str(source.get("device_id", "")).strip()
    cmd = str(source.get("cmd", "")).strip().upper()
    if not device_id or not cmd:
        return None

    status = str(source.get("status", "queued")).strip().lower() or "queued"
    if status not in DEVICE_COMMAND_STATUS:
        status = "queued"

    target = source.get("target") if isinstance(source.get("target"), dict) else {}
    params = source.get("params") if isinstance(source.get("params"), dict) else {}
    window = source.get("window") if isinstance(source.get("window"), dict) else {}
    safety = source.get("safety") if isinstance(source.get("safety"), dict) else {}
    result = source.get("result") if isinstance(source.get("result"), dict) else {}

    created_at = str(source.get("created_at", "")).strip() or _utc_iso(datetime.utcnow())
    updated_at = str(source.get("updated_at", "")).strip() or created_at
    dispatched_at = str(source.get("dispatched_at", "")).strip()
    completed_at = str(source.get("completed_at", "")).strip()

    return {
        "job_id": str(source.get("job_id", "")).strip() or f"job_{uuid4().hex[:10]}",
        "device_id": device_id,
        "farm_id": str(source.get("farm_id", "")).strip(),
        "plot_id": str(source.get("plot_id", "")).strip(),
        "cmd": cmd,
        "status": status,
        "reason": str(source.get("reason", "")).strip(),
        "source": str(source.get("source", "manual")).strip() or "manual",
        "requested_by": str(source.get("requested_by", "")).strip(),
        "created_at": created_at,
        "updated_at": updated_at,
        "dispatched_at": dispatched_at,
        "completed_at": completed_at,
        "target": _sanitize_jsonish(target),
        "params": _sanitize_jsonish(params),
        "window": _sanitize_jsonish(window),
        "safety": _sanitize_jsonish(safety),
        "result": _sanitize_jsonish(result),
        "error": str(source.get("error", "")).strip(),
    }


def _normalize_device_store(raw: Any) -> dict[str, Any]:
    source = raw if isinstance(raw, dict) else {}
    raw_devices = source.get("devices") if isinstance(source.get("devices"), dict) else {}
    raw_telemetry = source.get("telemetry") if isinstance(source.get("telemetry"), dict) else {}
    raw_commands = source.get("commands") if isinstance(source.get("commands"), list) else []

    devices: dict[str, dict[str, Any]] = {}
    telemetry: dict[str, list[dict[str, Any]]] = {}
    commands: list[dict[str, Any]] = []

    for device_id, record in raw_devices.items():
        device_key = str(device_id).strip()
        if not device_key:
            continue
        devices[device_key] = _normalize_device_record(device_key, record)

    for device_id, entries in raw_telemetry.items():
        device_key = str(device_id).strip()
        if not device_key or not isinstance(entries, list):
            continue
        telemetry[device_key] = [
            {
                key: value
                for key, value in entry.items()
                if key in {"timestamp", "temperature", "humidity", "battery", "rssi", "snr"}
            }
            for entry in entries[-MAX_TELEMETRY_POINTS_PER_DEVICE:]
            if isinstance(entry, dict)
        ]

    for raw_command in raw_commands[-MAX_DEVICE_COMMAND_HISTORY:]:
        normalized = _normalize_device_command(raw_command)
        if normalized:
            commands.append(normalized)

    for device_id, record in devices.items():
        history = telemetry.get(device_id, [])
        if history and int(record.get("telemetry_count", 0) or 0) <= 0:
            record["telemetry_count"] = len(history)
            record["first_telemetry_at"] = str(history[0].get("timestamp", "")).strip()
            record["last_telemetry_at"] = str(history[-1].get("timestamp", "")).strip()
            if not record.get("last_seen_at"):
                record["last_seen_at"] = record["last_telemetry_at"]

    return {
        "devices": devices,
        "telemetry": telemetry,
        "commands": commands,
    }


def load_device_store() -> dict[str, Any]:
    if not os.path.exists(DEVICE_STORE_FILE):
        return _default_device_store()

    try:
        with open(DEVICE_STORE_FILE, "r", encoding="utf-8") as f:
            raw_data = json.load(f)
    except Exception as e:
        print(f"[WARN] Failed to load device_store.json: {e}")
        return _default_device_store()

    return _normalize_device_store(raw_data)


def save_device_store() -> None:
    try:
        with open(DEVICE_STORE_FILE, "w", encoding="utf-8") as f:
            json.dump(device_store, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"[ERROR] Failed to save device_store.json: {e}")


def _coerce_device_timestamp(value: Any) -> datetime:
    if isinstance(value, str) and value.strip():
        candidate = value.strip().replace("Z", "+00:00")
        try:
            parsed = datetime.fromisoformat(candidate)
            if parsed.tzinfo is not None:
                parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
            return parsed
        except ValueError:
            pass
    return datetime.utcnow()


def _utc_iso(dt: datetime) -> str:
    return dt.replace(microsecond=0).isoformat() + "Z"


def _humanize_last_seen(value: Any) -> str:
    if not value:
        return "Never"
    seen_at = _coerce_device_timestamp(value)
    delta = datetime.utcnow() - seen_at
    seconds = max(0, int(delta.total_seconds()))
    if seconds < 10:
        return "Just now"
    if seconds < 60:
        return f"{seconds}s ago"
    if seconds < 3600:
        return f"{seconds // 60} min ago"
    if seconds < 86400:
        return f"{seconds // 3600} hours ago"
    return f"{seconds // 86400} days ago"


def _is_device_online(record: dict[str, Any]) -> bool:
    last_seen = record.get("last_seen_at")
    if not last_seen:
        return False
    delta = datetime.utcnow() - _coerce_device_timestamp(last_seen)
    return delta.total_seconds() <= DEVICE_OFFLINE_AFTER_SECONDS


def _is_physical_device(record: dict[str, Any]) -> bool:
    return str(record.get("device_mode", "physical")).strip().lower() == "physical"


def _has_real_device_detection(record: dict[str, Any]) -> bool:
    return _is_physical_device(record) and int(record.get("telemetry_count", 0) or 0) > 0


def _is_device_control_ready(record: dict[str, Any]) -> bool:
    return _has_real_device_detection(record) and _is_device_online(record)


def _device_control_profile(device: dict[str, Any]) -> dict[str, Any]:
    name = str(device.get("name", "")).strip()
    device_type = str(device.get("type") or device.get("device_type") or "Device").strip()
    protocol = str(device.get("protocol", "")).strip().upper()
    descriptor = f"{name} {device_type}".lower()

    if "valve" in descriptor:
        return {
            "role_label": "Valve actuator",
            "selection_priority": 0,
            "direct_control": True,
        }
    if "pump" in descriptor:
        return {
            "role_label": "Pump controller",
            "selection_priority": 0,
            "direct_control": True,
        }
    if any(token in descriptor for token in ("actuator", "controller")):
        return {
            "role_label": f"{device_type} control endpoint",
            "selection_priority": 0,
            "direct_control": True,
        }
    if protocol in {"WIFI", "LORA"}:
        return {
            "role_label": f"{protocol} field node",
            "selection_priority": 1,
            "direct_control": False,
        }
    return {
        "role_label": "Generic IoT endpoint",
        "selection_priority": 2,
        "direct_control": False,
    }


def _device_status_label(device: dict[str, Any]) -> str:
    status = str(device.get("status", "")).strip()
    if status:
        return status
    return "Online" if device.get("is_online") else "Offline"


def _device_control_priority(record: dict[str, Any]) -> tuple[int, str]:
    profile = _device_control_profile(record)
    ready_priority = 0 if _is_device_control_ready(record) else 1
    online_priority = 0 if _is_device_online(record) else 1
    return ready_priority, online_priority, int(profile["selection_priority"]), str(record.get("name", "")).lower()


def _command_sort_key(command: dict[str, Any]) -> datetime:
    return _coerce_device_timestamp(command.get("created_at"))


def _command_summary_text(command: dict[str, Any]) -> str:
    target = command.get("target") if isinstance(command.get("target"), dict) else {}
    params = command.get("params") if isinstance(command.get("params"), dict) else {}
    parts: list[str] = []
    liters = target.get("litersPerM2")
    duration = target.get("durationMin")
    open_percent = target.get("openPercent")
    state = params.get("state")
    speed = params.get("speed")

    if isinstance(liters, (int, float)):
        parts.append(f"{float(liters):.1f} L/m2")
    if isinstance(duration, (int, float)):
        parts.append(f"{int(round(float(duration)))} min")
    if isinstance(open_percent, (int, float)):
        parts.append(f"{int(round(float(open_percent)))}% open")
    if isinstance(state, str) and state.strip():
        parts.append(state.strip().upper())
    if isinstance(speed, (int, float)):
        parts.append(f"speed {int(round(float(speed)))}%")

    return ", ".join(parts) if parts else str(command.get("reason", "")).strip() or "No parameters"


def _build_device_command_view(command: dict[str, Any]) -> dict[str, Any]:
    view = {
        "job_id": command["job_id"],
        "device_id": command["device_id"],
        "farm_id": command.get("farm_id", ""),
        "plot_id": command.get("plot_id", ""),
        "cmd": command["cmd"],
        "status": command.get("status", "queued"),
        "reason": command.get("reason", ""),
        "source": command.get("source", "manual"),
        "requested_by": command.get("requested_by", ""),
        "created_at": command.get("created_at", ""),
        "updated_at": command.get("updated_at", ""),
        "dispatched_at": command.get("dispatched_at", ""),
        "completed_at": command.get("completed_at", ""),
        "target": command.get("target", {}),
        "params": command.get("params", {}),
        "window": command.get("window", {}),
        "safety": command.get("safety", {}),
        "result": command.get("result", {}),
        "error": command.get("error", ""),
        "summary": _command_summary_text(command),
    }
    return view


def _latest_command_for_device(device_id: str) -> Optional[dict[str, Any]]:
    matching = [
        command
        for command in device_store.get("commands", [])
        if command.get("device_id") == device_id
    ]
    if not matching:
        return None
    latest = max(matching, key=_command_sort_key)
    return _build_device_command_view(latest)


def _controllable_devices_for_scope(farm_id: str, selected_plot_ids: set[str]) -> list[dict[str, Any]]:
    devices: list[dict[str, Any]] = []
    for record in device_store["devices"].values():
        if record.get("farm_id") != farm_id:
            continue
        if record.get("plot_id") not in selected_plot_ids:
            continue
        if not _is_device_control_ready(record):
            continue
        devices.append(record)
    devices.sort(key=_device_control_priority)
    return [_build_live_device_view(record) for record in devices]


def _device_commands_for_scope(farm_id: str, selected_plot_ids: set[str], limit: int = 20) -> list[dict[str, Any]]:
    commands = [
        _build_device_command_view(command)
        for command in device_store.get("commands", [])
        if command.get("farm_id") == farm_id and command.get("plot_id") in selected_plot_ids
    ]
    commands.sort(key=lambda item: _coerce_device_timestamp(item.get("created_at")), reverse=True)
    return commands[: max(1, limit)]


def _estimate_irrigation_target(
    prediction: dict[str, Any],
    rain_forecast: list[float],
) -> dict[str, Any]:
    soil_forecast = [
        float(value)
        for value in prediction.get("soil_forecast", [])
        if isinstance(value, (int, float))
    ]
    if not soil_forecast:
        seed = prediction.get("soil_prediction")
        soil_forecast = [float(seed)] if isinstance(seed, (int, float)) else [50.0]

    min_soil = min(soil_forecast)
    mean_soil = sum(soil_forecast) / len(soil_forecast)
    rain_sum = sum(float(value) for value in rain_forecast[:24] if isinstance(value, (int, float)))
    irrigation_hint = str(prediction.get("irrigation_hint", "")).lower()

    base_amount = max(0.0, (62.0 - min_soil) * 0.45) + max(0.0, (50.0 - mean_soil) * 0.12)
    rain_offset = min(base_amount * 0.7, rain_sum * 0.35)
    liters_per_m2 = max(0.0, base_amount - rain_offset)

    if "urgent" in irrigation_hint:
        liters_per_m2 = max(liters_per_m2, 14.0)
    elif "increase" in irrigation_hint:
        liters_per_m2 = max(liters_per_m2, 9.0)
    elif "reduce" in irrigation_hint:
        liters_per_m2 = min(liters_per_m2, 3.0)

    liters_per_m2 = round(min(25.0, liters_per_m2), 1)
    should_irrigate = liters_per_m2 >= 3.0 and "reduce" not in irrigation_hint
    duration_min = int(round(max(8.0, liters_per_m2 * 2.2))) if should_irrigate else 0

    if liters_per_m2 >= 12:
        open_percent = 100
    elif liters_per_m2 >= 8:
        open_percent = 75
    elif liters_per_m2 >= 3:
        open_percent = 60
    else:
        open_percent = 0

    return {
        "should_irrigate": should_irrigate,
        "liters_per_m2": liters_per_m2,
        "duration_min": duration_min,
        "open_percent": open_percent,
        "min_soil": round(min_soil, 1),
        "mean_soil": round(mean_soil, 1),
        "rain_sum_mm": round(rain_sum, 1),
    }


def _describe_selected_device(device: Optional[dict[str, Any]], candidate_count: int) -> tuple[str, str]:
    if not device:
        return (
            "No real online device has been detected in this scope.",
            "Automatic control stays disabled until a physical device reports telemetry to the backend and is currently online.",
        )

    control_role = str(device.get("control_role", "IoT endpoint")).strip()
    status = _device_status_label(device)
    if device.get("direct_control"):
        title = f"{device.get('name', 'Device')} was selected as the primary control target."
        detail = (
            f"It is classified as a {control_role.lower()} and ranks highest for irrigation control "
            f"in this plot. Current status: {status}."
        )
        return title, detail

    title = f"{device.get('name', 'Device')} was selected as the fallback control endpoint."
    detail = (
        f"It is the best available registered IoT node in this scope ({control_role.lower()}). "
        f"This usually means commands are routed through a generic field node rather than a named valve "
        f"or pump controller. Current status: {status}. Candidates in scope: {candidate_count}."
    )
    return title, detail


def _build_automation_plan(
    prediction: dict[str, Any],
    loc: "LocationIn",
    rain_forecast: list[float],
    maybe_user: Optional[tuple[str, dict[str, Any]]],
) -> dict[str, Any]:
    supported_commands = [{"cmd": command, "meaning": meaning} for command, meaning in SUPPORTED_DEVICE_COMMANDS.items()]
    if not loc.farm_id:
        return {
            "supported_commands": supported_commands,
            "recommended_action": "QUERY_STATUS",
            "should_irrigate": False,
            "status": "advisory",
            "headline": "No device control recommendation is available without farm context.",
            "recommendation_summary": "Select a farm or plot first so the backend can choose a device target and build a command.",
            "reason": "No farm context was provided, so a device command cannot be targeted.",
            "rationale": ["Farm context is required before a command can be attached to a device."],
            "candidate_devices": [],
            "device_id": "",
            "plot_id": "",
            "target": {},
            "params": {},
            "window": {},
            "safety": {},
            "command_preview": {},
            "selected_device": {
                "device_id": "",
                "name": "",
                "status": "Unavailable",
                "control_role": "",
                "plot_id": "",
                "selection_title": "No target device is available.",
                "selection_detail": "Select a farm or plot and refresh the forecast to populate device targeting.",
            },
        }

    farm_catalog = FARM_CATALOG
    if maybe_user:
        _, user = maybe_user
        farm_catalog = _farm_catalog_for_user(user)
    farm = farm_catalog.get(loc.farm_id)
    if not farm:
        return {
            "supported_commands": supported_commands,
            "recommended_action": "QUERY_STATUS",
            "should_irrigate": False,
            "status": "advisory",
            "headline": "Automatic control is unavailable because the farm context could not be resolved.",
            "recommendation_summary": "Refresh the farm context before trying to build a device command.",
            "reason": "Farm context is unavailable for automatic control.",
            "rationale": ["The backend could not resolve the active farm, so no device target can be chosen."],
            "candidate_devices": [],
            "device_id": "",
            "plot_id": "",
            "target": {},
            "params": {},
            "window": {},
            "safety": {},
            "command_preview": {},
            "selected_device": {
                "device_id": "",
                "name": "",
                "status": "Unavailable",
                "control_role": "",
                "plot_id": "",
                "selection_title": "No target device is available.",
                "selection_detail": "Refresh the farm context and forecast to rebuild this panel.",
            },
        }

    selected_plot_ids = {plot["id"] for plot in farm.get("plots", [])}
    if loc.plot_id and loc.plot_id != "all":
        selected_plot_ids = {loc.plot_id}

    candidate_devices = _controllable_devices_for_scope(loc.farm_id, selected_plot_ids)
    selected_device = candidate_devices[0] if candidate_devices else None
    command_plot_id = (
        str(loc.plot_id).strip()
        if loc.plot_id and loc.plot_id != "all"
        else str(selected_device.get("plot_id", "") if selected_device else "")
    )

    irrigation_target = _estimate_irrigation_target(prediction, rain_forecast)
    should_irrigate = irrigation_target["should_irrigate"] and selected_device is not None
    recommended_action = "IRRIGATE" if should_irrigate else "QUERY_STATUS"

    now = datetime.utcnow()
    irrigation_start = (now + timedelta(days=1)).replace(hour=6, minute=0, second=0, microsecond=0)
    irrigation_end = irrigation_start + timedelta(minutes=irrigation_target["duration_min"])
    selected_device_title, selected_device_detail = _describe_selected_device(selected_device, len(candidate_devices))

    reason = (
        f"{prediction.get('irrigation_hint', 'No hint')}; "
        f"min forecast soil {irrigation_target['min_soil']:.1f}%, "
        f"24h rain {irrigation_target['rain_sum_mm']:.1f} mm."
    )
    if not selected_device:
        reason = f"{reason} No live device is registered in this scope."

    target = {
        "litersPerM2": irrigation_target["liters_per_m2"],
        "durationMin": irrigation_target["duration_min"],
        "openPercent": irrigation_target["open_percent"],
        "minForecastSoil": irrigation_target["min_soil"],
        "meanForecastSoil": irrigation_target["mean_soil"],
    }
    params = {"state": "OPEN" if should_irrigate else "CHECK"}
    window = {
        "start": _utc_iso(irrigation_start),
        "end": _utc_iso(irrigation_end),
        "timezone": "UTC",
    } if should_irrigate else {}
    safety = {
        "maxDurationMin": max(20, irrigation_target["duration_min"] + 10) if should_irrigate else 15,
        "stopIfRainMm": max(3.0, irrigation_target["rain_sum_mm"]),
        "requiresOnlineDevice": True,
    }
    command_preview = {
        "deviceId": selected_device.get("device_id", "") if selected_device else "",
        "cmd": recommended_action,
        "target": target,
        "window": window,
        "safety": safety,
    }

    return {
        "supported_commands": supported_commands,
        "recommended_action": recommended_action,
        "should_irrigate": should_irrigate,
        "reason": reason,
        "device_id": selected_device.get("device_id", "") if selected_device else "",
        "plot_id": command_plot_id,
        "candidate_devices": [
            {
                "device_id": device["device_id"],
                "name": device["name"],
                "plot_id": device.get("plot_id", ""),
                "status": device.get("status", "Offline"),
                "is_online": bool(device.get("is_online")),
                "protocol": device.get("protocol", "SIMULATED"),
                "type": device.get("type", "Device"),
                "control_role": device.get("control_role", "IoT endpoint"),
                "direct_control": bool(device.get("direct_control")),
            }
            for device in candidate_devices[:8]
        ],
        "target": target,
        "params": params,
        "window": window,
        "safety": safety,
        "command_preview": command_preview,
        "status": (
            "ready"
            if should_irrigate and selected_device and bool(selected_device.get("is_online"))
            else "waiting_for_device"
            if selected_device and not bool(selected_device.get("is_online"))
            else "advisory"
        ),
        "headline": (
            f"Irrigate tomorrow at 06:00 with {irrigation_target['liters_per_m2']:.1f} L/m2 "
            f"for about {irrigation_target['duration_min']} minutes."
            if should_irrigate
            else "Do not start automatic irrigation yet; check field conditions first."
        ),
        "recommendation_summary": (
            f"The model expects soil moisture to drop to {irrigation_target['min_soil']:.1f}% "
            f"with only {irrigation_target['rain_sum_mm']:.1f} mm of rain in the next 24 hours."
            if should_irrigate
            else f"The current forecast does not justify an automatic irrigation run. "
                 f"Predicted minimum soil is {irrigation_target['min_soil']:.1f}% "
                 f"and expected rain is {irrigation_target['rain_sum_mm']:.1f} mm."
        ),
        "rationale": [
            f"Forecast minimum soil moisture: {irrigation_target['min_soil']:.1f}%.",
            f"Forecast mean soil moisture: {irrigation_target['mean_soil']:.1f}%.",
            f"Expected rain in next 24h: {irrigation_target['rain_sum_mm']:.1f} mm.",
            (
                f"Estimated irrigation target: {irrigation_target['liters_per_m2']:.1f} L/m2 "
                f"for about {irrigation_target['duration_min']} minutes."
                if should_irrigate
                else "Backend fallback action is QUERY_STATUS until a stronger irrigation need appears."
            ),
        ],
        "selected_device": {
            "device_id": selected_device.get("device_id", "") if selected_device else "",
            "name": selected_device.get("name", "") if selected_device else "",
            "status": selected_device.get("status", "Offline") if selected_device else "Unavailable",
            "control_role": selected_device.get("control_role", "") if selected_device else "",
            "plot_id": selected_device.get("plot_id", "") if selected_device else "",
            "selection_title": selected_device_title,
            "selection_detail": selected_device_detail,
        },
    }


users_db = load_users()
if users_db:
    save_users()

device_store = load_device_store()
if device_store["devices"] or device_store["telemetry"] or device_store.get("commands"):
    save_device_store()


def hash_pwd(password: str) -> str:
    return pwd_context.hash(password)


def verify_pwd(password: str, password_hash: str) -> bool:
    return pwd_context.verify(password, password_hash)


def create_token(data: dict[str, Any]) -> str:
    payload = data.copy()
    payload["exp"] = datetime.utcnow() + timedelta(minutes=TOKEN_EXPIRE_MIN)
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


def _get_user_record_by_token(token: str) -> tuple[str, dict[str, Any]]:
    try:
        payload = jwt.decode(token, SECRET_KEY, [ALGORITHM])
        username = payload.get("sub")
    except JWTError:
        raise HTTPException(status_code=401, detail="Invalid token")

    if not username or username not in users_db:
        raise HTTPException(status_code=401, detail="Invalid user")

    return username, users_db[username]


def get_current_user(token: str = Depends(oauth2_scheme)) -> tuple[str, dict[str, Any]]:
    return _get_user_record_by_token(token)


def get_optional_user(token: Optional[str] = Depends(oauth2_optional)) -> Optional[tuple[str, dict[str, Any]]]:
    if not token:
        return None
    try:
        return _get_user_record_by_token(token)
    except HTTPException:
        return None


def _build_farm_scope(
    farm_id: str,
    plot_ids: list[str],
    farm_catalog: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    farm = farm_catalog[farm_id]
    plots = [plot for plot in farm["plots"] if plot["id"] in set(plot_ids)]
    return {
        "id": farm["id"],
        "name": farm["name"],
        "type": farm["type"],
        "organization": farm["organization"],
        "latitude": farm["latitude"],
        "longitude": farm["longitude"],
        "modules": farm["modules"],
        "supported_metrics": farm["supported_metrics"],
        "kpis": farm["kpis"],
        "plots": plots,
        "is_custom": bool(farm.get("is_custom", False)),
    }


def _build_user_profile(username: str, user: dict[str, Any]) -> dict[str, Any]:
    role = user["role"]
    role_config = ROLE_CONFIG[role]
    farm_ids = user["farm_ids"]
    plot_scope = user["plot_scope"]
    farm_catalog = _farm_catalog_for_user(user)
    farm_scopes = [_build_farm_scope(farm_id, plot_scope.get(farm_id, []), farm_catalog) for farm_id in farm_ids]

    return {
        "username": username,
        "display_name": user["display_name"],
        "role": role,
        "role_label": role_config["label"],
        "preferences": user["preferences"],
        "permissions": role_config["permissions"],
        "navigation": role_config["nav"],
        "landing_view": role_config["landing_view"],
        "default_farm_id": user["default_farm_id"],
        "default_plot_id": user["default_plot_id"],
        "is_multi_farm": len(farm_ids) > 1,
        "farm_scope": farm_scopes,
    }


def _static_device_view(device: dict[str, Any]) -> dict[str, Any]:
    return {
        "device_id": f"static_{_slugify(device.get('name', 'device'))}",
        "name": device.get("name", "Device"),
        "type": device.get("type", "Sensor"),
        "protocol": "SIMULATED",
        "status": device.get("status", "Offline"),
        "last_seen": device.get("last_seen", "Never"),
        "plot_id": device.get("plot_id", ""),
        "connection_state": "demo",
        "metrics": [],
        "temperature": None,
        "humidity": None,
        "battery": None,
        "rssi": None,
        "snr": None,
        "source": "catalog",
        "supports_commands": False,
        "last_command": None,
    }


def _build_live_device_view(record: dict[str, Any]) -> dict[str, Any]:
    latest = record.get("latest_reading", {})
    latest_command = _latest_command_for_device(record["device_id"])
    profile = _device_control_profile(record)
    is_online = _is_device_online(record)
    is_detected = _has_real_device_detection(record)
    control_ready = _is_device_control_ready(record)
    return {
        "device_id": record["device_id"],
        "name": record["name"],
        "type": record["device_type"],
        "protocol": str(record.get("protocol", "wifi")).upper(),
        "status": "Online" if is_online else "Offline",
        "is_online": is_online,
        "is_detected": is_detected,
        "control_ready": control_ready,
        "last_seen": _humanize_last_seen(record.get("last_seen_at")),
        "plot_id": record.get("plot_id"),
        "connection_state": record.get("connection_state", "connected"),
        "device_mode": record.get("device_mode", "physical"),
        "telemetry_count": int(record.get("telemetry_count", 0) or 0),
        "metrics": record.get("metrics", []),
        "temperature": latest.get("temperature"),
        "humidity": latest.get("humidity"),
        "battery": latest.get("battery"),
        "rssi": latest.get("rssi"),
        "snr": latest.get("snr"),
        "source": "live",
        "supports_commands": control_ready,
        "last_command": latest_command,
        "control_role": profile["role_label"],
        "direct_control": bool(profile["direct_control"]),
    }


def _dynamic_devices_for_scope(farm_id: str, selected_plot_ids: set[str]) -> list[dict[str, Any]]:
    devices: list[dict[str, Any]] = []
    for record in device_store["devices"].values():
        if record.get("farm_id") != farm_id:
            continue
        if record.get("plot_id") not in selected_plot_ids:
            continue
        devices.append(_build_live_device_view(record))
    return sorted(devices, key=lambda item: item["name"].lower())


def _validate_iot_scope(farm_id: str, plot_id: str) -> None:
    farm = FARM_CATALOG.get(farm_id)
    if not farm:
        raise HTTPException(status_code=404, detail="Farm not found for device registration")

    plot_ids = {plot["id"] for plot in farm.get("plots", [])}
    if plot_id not in plot_ids:
        raise HTTPException(status_code=404, detail="Plot not found for device registration")


def _filter_farm_resources(
    username: str,
    user: dict[str, Any],
    farm_id: str,
    plot_id: str = "all",
) -> dict[str, Any]:
    farm_catalog = _farm_catalog_for_user(user)
    if farm_id not in farm_catalog:
        raise HTTPException(status_code=404, detail="Farm not found")

    if user["role"] != "super_admin" and farm_id not in user["farm_ids"]:
        raise HTTPException(status_code=403, detail="No access to this farm")

    allowed_plots = set(user["plot_scope"].get(farm_id, []))
    farm = farm_catalog[farm_id]
    all_plot_ids = {plot["id"] for plot in farm["plots"]}

    selected_plot_ids: set[str]
    if plot_id == "all":
        selected_plot_ids = allowed_plots if allowed_plots else all_plot_ids
    else:
        if plot_id not in all_plot_ids:
            raise HTTPException(status_code=404, detail="Plot not found")
        if allowed_plots and plot_id not in allowed_plots:
            raise HTTPException(status_code=403, detail="No access to this plot")
        selected_plot_ids = {plot_id}

    plots = [plot for plot in farm["plots"] if plot["id"] in selected_plot_ids]
    devices = _dynamic_devices_for_scope(farm_id, selected_plot_ids)
    devices.extend(
        _static_device_view(device)
        for device in farm["devices"]
        if device["plot_id"] in selected_plot_ids
    )
    tasks = [task for task in farm["tasks"] if task["plot_id"] in selected_plot_ids]
    alerts = [alert for alert in farm["alerts"] if alert["plot_id"] in selected_plot_ids]
    commands = _device_commands_for_scope(farm_id, selected_plot_ids, limit=25)

    return {
        "context": {
            "username": username,
            "role": user["role"],
            "farm_id": farm_id,
            "plot_id": plot_id,
            "farm_name": farm["name"],
        },
        "farm": {
            "id": farm["id"],
            "name": farm["name"],
            "type": farm["type"],
            "organization": farm["organization"],
            "modules": farm["modules"],
            "supported_metrics": farm["supported_metrics"],
            "kpis": farm["kpis"],
            "plots": plots,
            "weather_station": farm["weather_station"],
            "is_custom": bool(farm.get("is_custom", False)),
        },
        "devices": devices,
        "commands": commands,
        "tasks": tasks,
        "alerts": alerts,
    }


def _build_portfolio_summary(user: dict[str, Any]) -> dict[str, Any]:
    farm_catalog = _farm_catalog_for_user(user)
    farm_ids = list(farm_catalog.keys()) if user["role"] == "super_admin" else user["farm_ids"]
    farms = [farm_catalog[farm_id] for farm_id in farm_ids if farm_id in farm_catalog]
    if not farms:
        return {
            "kpis": {
                "total_yield_tons": 0.0,
                "total_cost_usd": 0.0,
                "total_water_m3": 0.0,
                "active_alerts": 0,
            },
            "farm_risk_ranking": [],
            "farm_comparison": [],
        }

    total_yield = sum(float(farm["kpis"]["yield_tons"]) for farm in farms)
    total_cost = sum(float(farm["kpis"]["cost_today_usd"]) for farm in farms)
    total_water = sum(float(farm["kpis"]["water_today_m3"]) for farm in farms)
    total_alerts = sum(int(farm["kpis"]["active_alerts"]) for farm in farms)

    ranking = sorted(
        [
            {
                "farm_id": farm["id"],
                "farm_name": farm["name"],
                "risk_score": int(farm["kpis"]["risk_score"]),
                "active_alerts": int(farm["kpis"]["active_alerts"]),
            }
            for farm in farms
        ],
        key=lambda item: item["risk_score"],
        reverse=True,
    )

    comparison = [
        {
            "farm_id": farm["id"],
            "farm_name": farm["name"],
            "yield_tons": float(farm["kpis"]["yield_tons"]),
            "cost_today_usd": float(farm["kpis"]["cost_today_usd"]),
            "water_today_m3": float(farm["kpis"]["water_today_m3"]),
        }
        for farm in farms
    ]

    return {
        "kpis": {
            "total_yield_tons": round(total_yield, 2),
            "total_cost_usd": round(total_cost, 2),
            "total_water_m3": round(total_water, 2),
            "active_alerts": total_alerts,
        },
        "farm_risk_ranking": ranking,
        "farm_comparison": comparison,
    }


def _resolve_coords_for_weather(
    loc: "LocationIn",
    maybe_user: Optional[tuple[str, dict[str, Any]]],
) -> tuple[float, float]:
    latitude = loc.latitude
    longitude = loc.longitude

    if loc.farm_id:
        farm_catalog = FARM_CATALOG
        if maybe_user:
            _, candidate_user = maybe_user
            farm_catalog = _farm_catalog_for_user(candidate_user)

        farm = farm_catalog.get(loc.farm_id)
        if not farm:
            raise HTTPException(status_code=404, detail="Farm not found")

        if maybe_user:
            _, user = maybe_user
            if user["role"] != "super_admin" and loc.farm_id not in user["farm_ids"]:
                raise HTTPException(status_code=403, detail="No access to this farm")

            if loc.plot_id and loc.plot_id != "all":
                allowed_plots = set(user["plot_scope"].get(loc.farm_id, []))
                if allowed_plots and loc.plot_id not in allowed_plots:
                    raise HTTPException(status_code=403, detail="No access to this plot")

        if latitude is None or longitude is None:
            if loc.plot_id and loc.plot_id != "all":
                target_plot = next((plot for plot in farm["plots"] if plot["id"] == loc.plot_id), None)
                if not target_plot:
                    raise HTTPException(status_code=404, detail="Plot not found")
                latitude = float(target_plot["latitude"])
                longitude = float(target_plot["longitude"])
            else:
                latitude = float(farm["latitude"])
                longitude = float(farm["longitude"])

    if latitude is None or longitude is None:
        raise HTTPException(status_code=400, detail="latitude/longitude required when farm context is missing")

    return float(latitude), float(longitude)


class UserIn(BaseModel):
    username: str
    password: str


class RegisterIn(UserIn):
    role: Optional[str] = None
    display_name: Optional[str] = None
    farm_ids: Optional[list[str]] = None
    plot_scope: Optional[dict[str, list[str]]] = None
    default_farm_id: Optional[str] = None
    default_plot_id: Optional[str] = "all"


class FarmCreateIn(BaseModel):
    name: str
    farm_type: str = "Open Field"
    organization: Optional[str] = None
    latitude: float
    longitude: float
    set_as_default: bool = True


class PreferencesIn(BaseModel):
    theme_palette: Optional[str] = None
    background_style: Optional[str] = None
    avatar_style: Optional[str] = None
    dashboard_density: Optional[str] = None
    default_time_range: Optional[str] = None
    landing_page: Optional[str] = None


class LocationIn(BaseModel):
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    days: int = 30
    forecast_hours: int = 24
    farm_id: Optional[str] = None
    plot_id: Optional[str] = "all"


class DeviceRegisterIn(BaseModel):
    device_id: str
    name: str
    protocol: str
    farm_id: str
    plot_id: str
    device_type: str = "Sensor"
    device_mode: str = "physical"
    metrics: list[str] = Field(default_factory=lambda: ["temperature", "humidity"])
    firmware: Optional[str] = None
    device_key: Optional[str] = None


class DeviceTelemetryIn(BaseModel):
    device_id: str
    device_key: Optional[str] = None
    timestamp: Optional[str] = None
    farm_id: Optional[str] = None
    plot_id: Optional[str] = None
    protocol: Optional[str] = None
    connection_state: Optional[str] = "connected"
    status: Optional[str] = "online"
    temperature: Optional[float] = None
    humidity: Optional[float] = None
    battery: Optional[float] = None
    rssi: Optional[float] = None
    snr: Optional[float] = None


class DeviceCommandIssueIn(BaseModel):
    device_id: str
    farm_id: str
    plot_id: str
    cmd: str = "IRRIGATE"
    reason: Optional[str] = None
    source: str = "prediction_ui"
    target: dict[str, Any] = Field(default_factory=dict)
    params: dict[str, Any] = Field(default_factory=dict)
    window: dict[str, Any] = Field(default_factory=dict)
    safety: dict[str, Any] = Field(default_factory=dict)


class DeviceCommandAckIn(BaseModel):
    device_id: str
    device_key: Optional[str] = None
    status: str
    timestamp: Optional[str] = None
    result: dict[str, Any] = Field(default_factory=dict)
    error: Optional[str] = None


@app.get("/healthz")
def healthz():
    return {
        "status": "ok",
        "generated_at": datetime.utcnow().isoformat(),
    }


def _build_weather_response(
    df,
    prediction: dict[str, Any],
    loc: "LocationIn",
    latitude: float,
    longitude: float,
    data_source: str,
    maybe_user: Optional[tuple[str, dict[str, Any]]],
    warning: Optional[str] = None,
) -> dict[str, Any]:
    if df.dropna(subset=["temp", "rain"]).empty:
        raise HTTPException(status_code=500, detail="No valid weather data")

    latest_history = df[df["source"] == "history"].dropna(subset=["temp", "rain"])
    if latest_history.empty:
        raise HTTPException(status_code=500, detail="No valid historical weather data")

    latest = latest_history.iloc[-1]
    history_window = latest_history.tail(24)
    forecast_window = df[df["source"] == "forecast"].dropna(subset=["temp", "rain"]).head(int(prediction["forecast_hours"]))
    rain_forecast = [float(v) for v in forecast_window["rain"]]
    automation_plan = _build_automation_plan(
        prediction=prediction,
        loc=loc,
        rain_forecast=rain_forecast,
        maybe_user=maybe_user,
    )

    response = {
        "farm_id": loc.farm_id,
        "plot_id": loc.plot_id,
        "latitude": latitude,
        "longitude": longitude,
        "temp": float(latest["temp"]),
        "rain": float(latest["rain"]),
        "soil": float(prediction["soil_prediction"]),
        "tension": float(prediction["tension_prediction"]),
        "irrigation_hint": prediction["irrigation_hint"],
        "forecast_hours": int(prediction["forecast_hours"]),
        "soil_forecast": prediction["soil_forecast"],
        "soil_history": prediction["soil_history"],
        "time_history": prediction["history_time"],
        "time_forecast": [str(v) for v in forecast_window["time"]],
        "temp_history": [float(v) for v in history_window["temp"]],
        "rain_history": [float(v) for v in history_window["rain"]],
        "temp_forecast": [float(v) for v in forecast_window["temp"]],
        "rain_forecast": rain_forecast,
        "data_source": data_source,
        "automation_plan": automation_plan,
    }
    if warning:
        response["warning"] = warning
    return response


@app.post("/iot/devices/register")
def register_iot_device(payload: DeviceRegisterIn):
    device_id = payload.device_id.strip()
    if not device_id:
        raise HTTPException(status_code=400, detail="device_id required")

    _validate_iot_scope(payload.farm_id, payload.plot_id)

    existing = device_store["devices"].get(device_id, _normalize_device_record(device_id, {}))
    now = _utc_iso(datetime.utcnow())

    existing.update({
        "device_id": device_id,
        "name": payload.name.strip() or device_id,
        "device_type": payload.device_type.strip() or "Sensor",
        "protocol": payload.protocol.strip().lower() or "wifi",
        "device_mode": payload.device_mode.strip().lower() if payload.device_mode.strip().lower() in {"physical", "simulated"} else existing.get("device_mode", "physical"),
        "farm_id": payload.farm_id,
        "plot_id": payload.plot_id,
        "metrics": [metric.strip() for metric in payload.metrics if metric.strip()],
        "firmware": (payload.firmware or "").strip(),
        "device_key": (payload.device_key or existing.get("device_key", "")).strip(),
        "registered_at": existing.get("registered_at") or now,
        "last_seen_at": now,
        "connection_state": "registered",
        "status": "online",
    })

    device_store["devices"][device_id] = existing
    device_store["telemetry"].setdefault(device_id, [])
    save_device_store()

    return {
        "msg": "device_registered",
        "device": _build_live_device_view(existing),
    }


@app.post("/iot/telemetry")
def ingest_iot_telemetry(payload: DeviceTelemetryIn):
    device_id = payload.device_id.strip()
    if not device_id:
        raise HTTPException(status_code=400, detail="device_id required")

    record = device_store["devices"].get(device_id)
    if not record:
        if not payload.farm_id or not payload.plot_id or not payload.protocol:
            raise HTTPException(status_code=404, detail="Unknown device. Register the device first or include farm_id, plot_id, and protocol for auto-registration.")
        _validate_iot_scope(payload.farm_id, payload.plot_id)
        record = _normalize_device_record(device_id, {
            "device_id": device_id,
            "name": device_id.replace("_", " ").title(),
            "device_type": "Sensor",
            "protocol": payload.protocol,
            "device_mode": "physical",
            "farm_id": payload.farm_id,
            "plot_id": payload.plot_id,
            "metrics": [],
            "registered_at": _utc_iso(datetime.utcnow()),
        })

    provided_key = (payload.device_key or "").strip()
    expected_key = str(record.get("device_key", "")).strip()
    if expected_key and expected_key != provided_key:
        raise HTTPException(status_code=401, detail="Invalid device key")

    if payload.farm_id and payload.plot_id:
        _validate_iot_scope(payload.farm_id, payload.plot_id)
        record["farm_id"] = payload.farm_id
        record["plot_id"] = payload.plot_id

    timestamp = _utc_iso(_coerce_device_timestamp(payload.timestamp))
    latest_reading = {
        "timestamp": timestamp,
    }

    for field_name in ["temperature", "humidity", "battery", "rssi", "snr"]:
        value = getattr(payload, field_name)
        if value is not None:
            latest_reading[field_name] = float(value)

    metrics = set(record.get("metrics", []))
    for metric_name in ["temperature", "humidity", "battery", "rssi", "snr"]:
        if metric_name in latest_reading:
            metrics.add(metric_name)

    record["protocol"] = (payload.protocol or record.get("protocol") or "wifi").strip().lower()
    record["metrics"] = sorted(metrics)
    record["last_seen_at"] = timestamp
    record["first_telemetry_at"] = record.get("first_telemetry_at") or timestamp
    record["last_telemetry_at"] = timestamp
    record["telemetry_count"] = int(record.get("telemetry_count", 0) or 0) + 1
    record["status"] = (payload.status or "online").strip() or "online"
    record["connection_state"] = (payload.connection_state or "connected").strip() or "connected"
    record["latest_reading"] = latest_reading

    history = device_store["telemetry"].setdefault(device_id, [])
    history.append(latest_reading)
    if len(history) > MAX_TELEMETRY_POINTS_PER_DEVICE:
        del history[:-MAX_TELEMETRY_POINTS_PER_DEVICE]

    device_store["devices"][device_id] = record
    save_device_store()

    return {
        "msg": "telemetry_received",
        "device": _build_live_device_view(record),
        "reading": latest_reading,
    }


@app.get("/iot/devices/{device_id}/telemetry")
def get_device_telemetry(device_id: str, limit: int = 20):
    record = device_store["devices"].get(device_id)
    if not record:
        raise HTTPException(status_code=404, detail="Device not found")

    limit = max(1, min(limit, MAX_TELEMETRY_POINTS_PER_DEVICE))
    history = device_store["telemetry"].get(device_id, [])[-limit:]
    return {
        "device": _build_live_device_view(record),
        "history": history,
    }


@app.get("/iot/commands/catalog")
def get_iot_command_catalog():
    return {
        "commands": [
            {"cmd": command, "meaning": meaning}
            for command, meaning in SUPPORTED_DEVICE_COMMANDS.items()
        ],
        "generated_at": _utc_iso(datetime.utcnow()),
    }


@app.post("/iot/commands")
def issue_iot_command(
    payload: DeviceCommandIssueIn,
    user_ctx: tuple[str, dict[str, Any]] = Depends(get_current_user),
):
    username, user = user_ctx
    device_id = payload.device_id.strip()
    farm_id = payload.farm_id.strip()
    plot_id = payload.plot_id.strip()
    cmd = payload.cmd.strip().upper()

    if not device_id:
        raise HTTPException(status_code=400, detail="device_id required")
    if not farm_id or not plot_id or plot_id == "all":
        raise HTTPException(status_code=400, detail="farm_id and a specific plot_id are required")
    if cmd not in SUPPORTED_DEVICE_COMMANDS:
        raise HTTPException(status_code=400, detail=f"Unsupported command: {cmd}")

    _filter_farm_resources(username, user, farm_id, plot_id)

    record = device_store["devices"].get(device_id)
    if not record:
        raise HTTPException(status_code=404, detail="Device not found")
    if record.get("farm_id") and record.get("farm_id") != farm_id:
        raise HTTPException(status_code=409, detail="Device does not belong to the selected farm")
    if record.get("plot_id") and record.get("plot_id") != plot_id:
        raise HTTPException(status_code=409, detail="Device does not belong to the selected plot")
    if not _is_physical_device(record):
        raise HTTPException(status_code=409, detail="Simulated devices cannot receive real control commands")
    if not _has_real_device_detection(record):
        raise HTTPException(status_code=409, detail="Device has not reported real telemetry yet")
    if not _is_device_online(record):
        raise HTTPException(status_code=409, detail="Device is not currently online")

    now = _utc_iso(datetime.utcnow())
    command = _normalize_device_command({
        "job_id": f"job_{uuid4().hex[:10]}",
        "device_id": device_id,
        "farm_id": farm_id,
        "plot_id": plot_id,
        "cmd": cmd,
        "status": "queued",
        "reason": (payload.reason or "").strip(),
        "source": (payload.source or "manual").strip() or "manual",
        "requested_by": username,
        "created_at": now,
        "updated_at": now,
        "target": payload.target,
        "params": payload.params,
        "window": payload.window,
        "safety": payload.safety,
    })
    if not command:
        raise HTTPException(status_code=400, detail="Invalid command payload")

    history = device_store.setdefault("commands", [])
    history.append(command)
    if len(history) > MAX_DEVICE_COMMAND_HISTORY:
        del history[:-MAX_DEVICE_COMMAND_HISTORY]
    save_device_store()

    return {
        "msg": "command_queued",
        "command": _build_device_command_view(command),
        "device": _build_live_device_view(record),
    }


@app.get("/iot/devices/{device_id}/commands/next")
def get_next_device_command(device_id: str, device_key: Optional[str] = None):
    record = device_store["devices"].get(device_id)
    if not record:
        raise HTTPException(status_code=404, detail="Device not found")

    provided_key = (device_key or "").strip()
    expected_key = str(record.get("device_key", "")).strip()
    if expected_key and expected_key != provided_key:
        raise HTTPException(status_code=401, detail="Invalid device key")

    queued_commands = sorted(
        [
            command
            for command in device_store.get("commands", [])
            if command.get("device_id") == device_id and command.get("status") == "queued"
        ],
        key=_command_sort_key,
    )
    if not queued_commands:
        return {
            "device_id": device_id,
            "command": None,
        }

    next_command = queued_commands[0]
    now = _utc_iso(datetime.utcnow())
    next_command["status"] = "dispatched"
    next_command["dispatched_at"] = next_command.get("dispatched_at") or now
    next_command["updated_at"] = now
    save_device_store()

    return {
        "device_id": device_id,
        "command": _build_device_command_view(next_command),
    }


@app.post("/iot/commands/{job_id}/status")
def update_device_command_status(job_id: str, payload: DeviceCommandAckIn):
    device_id = payload.device_id.strip()
    if not device_id:
        raise HTTPException(status_code=400, detail="device_id required")

    record = device_store["devices"].get(device_id)
    if not record:
        raise HTTPException(status_code=404, detail="Device not found")

    provided_key = (payload.device_key or "").strip()
    expected_key = str(record.get("device_key", "")).strip()
    if expected_key and expected_key != provided_key:
        raise HTTPException(status_code=401, detail="Invalid device key")

    command = next(
        (
            candidate
            for candidate in device_store.get("commands", [])
            if candidate.get("job_id") == job_id and candidate.get("device_id") == device_id
        ),
        None,
    )
    if not command:
        raise HTTPException(status_code=404, detail="Command not found")

    status = payload.status.strip().lower()
    if status not in DEVICE_COMMAND_STATUS:
        raise HTTPException(status_code=400, detail=f"Unsupported status: {status}")

    timestamp = _utc_iso(_coerce_device_timestamp(payload.timestamp))
    command["status"] = status
    command["updated_at"] = timestamp
    if status in {"received", "running"} and not command.get("dispatched_at"):
        command["dispatched_at"] = timestamp
    if payload.result:
        command["result"] = _sanitize_jsonish(payload.result)
    if payload.error is not None:
        command["error"] = payload.error.strip()
    if status in {"completed", "failed", "cancelled"}:
        command["completed_at"] = timestamp

    save_device_store()
    return {
        "msg": "command_status_updated",
        "command": _build_device_command_view(command),
    }


@app.post("/register")
def register(user: RegisterIn):
    username = user.username.strip()
    if not username:
        raise HTTPException(status_code=400, detail="Username required")

    if username in users_db:
        raise HTTPException(status_code=400, detail="User exists")

    role = (user.role or "farm_manager").strip()
    if role not in ROLE_CONFIG:
        raise HTTPException(status_code=400, detail=f"Unknown role: {role}")

    draft = {
        "password_hash": hash_pwd(user.password),
        "display_name": user.display_name or username,
        "role": role,
        "preferences": DEFAULT_USER_PREFERENCES.copy(),
        "custom_farms": [],
        "farm_ids": user.farm_ids if user.farm_ids is not None else _default_farm_ids_for_role(role),
        "plot_scope": user.plot_scope if user.plot_scope is not None else {},
        "default_farm_id": user.default_farm_id,
        "default_plot_id": user.default_plot_id or "all",
    }
    users_db[username] = _normalize_user_record(username, draft)
    save_users()
    return {"msg": "registered"}


@app.post("/login")
def login(form: OAuth2PasswordRequestForm = Depends()):
    user = users_db.get(form.username)
    if not user:
        raise HTTPException(status_code=401, detail="Bad credentials")

    if not verify_pwd(form.password, user["password_hash"]):
        raise HTTPException(status_code=401, detail="Bad credentials")

    token = create_token({"sub": form.username})
    return {"access_token": token, "token_type": "bearer"}


@app.get("/me")
def me(user_ctx: tuple[str, dict[str, Any]] = Depends(get_current_user)):
    username, user = user_ctx
    return _build_user_profile(username, user)


@app.post("/farms")
def create_farm(
    payload: FarmCreateIn,
    user_ctx: tuple[str, dict[str, Any]] = Depends(get_current_user),
):
    username, user = user_ctx
    if user["role"] == "visitor":
        raise HTTPException(status_code=403, detail="Visitors cannot create farms")

    custom_farm = _normalize_custom_farm(username, {
        "name": payload.name,
        "type": payload.farm_type,
        "organization": payload.organization,
        "latitude": payload.latitude,
        "longitude": payload.longitude,
    }, len(user.get("custom_farms", [])))
    if not custom_farm:
        raise HTTPException(status_code=400, detail="Invalid farm payload")

    existing_ids = set(_farm_catalog_for_user(user).keys())
    farm_id = custom_farm["id"]
    suffix = 1
    while farm_id in existing_ids:
        suffix += 1
        farm_id = f"{custom_farm['id']}_{suffix}"
    custom_farm["id"] = farm_id
    custom_farm["plots"] = [{
        "id": f"{farm_id}_main",
        "name": "Main Plot",
        "latitude": float(payload.latitude),
        "longitude": float(payload.longitude),
    }]
    custom_farm["weather_station"] = f"CUSTOM-{farm_id[:8].upper()}"

    updated_user = dict(user)
    updated_custom_farms = list(user.get("custom_farms", []))
    updated_custom_farms.append(custom_farm)
    updated_user["custom_farms"] = updated_custom_farms

    updated_farm_ids = list(user.get("farm_ids", []))
    if farm_id not in updated_farm_ids:
        updated_farm_ids.append(farm_id)
    updated_user["farm_ids"] = updated_farm_ids

    updated_plot_scope = dict(user.get("plot_scope", {}))
    updated_plot_scope[farm_id] = [plot["id"] for plot in custom_farm["plots"]]
    updated_user["plot_scope"] = updated_plot_scope

    if payload.set_as_default or not user.get("default_farm_id"):
        updated_user["default_farm_id"] = farm_id
        updated_user["default_plot_id"] = "all"

    users_db[username] = _normalize_user_record(username, updated_user)
    save_users()

    refreshed_user = users_db[username]
    refreshed_catalog = _farm_catalog_for_user(refreshed_user)
    return {
        "farm": _build_farm_scope(farm_id, refreshed_user["plot_scope"][farm_id], refreshed_catalog),
        "user": _build_user_profile(username, refreshed_user),
    }


@app.patch("/preferences")
def update_preferences(
    payload: PreferencesIn,
    user_ctx: tuple[str, dict[str, Any]] = Depends(get_current_user),
):
    username, user = user_ctx
    updates = payload.dict(exclude_none=True)
    merged = _normalize_preferences({**user.get("preferences", {}), **updates})

    allowed_pages = {NAV_ROUTE_MAP.get(item) for item in ROLE_CONFIG[user["role"]]["nav"]}
    allowed_pages.discard(None)
    if merged["landing_page"] not in allowed_pages:
        merged["landing_page"] = next(iter(allowed_pages), "overview")

    updated_user = dict(user)
    updated_user["preferences"] = merged
    users_db[username] = _normalize_user_record(username, updated_user)
    save_users()
    return _build_user_profile(username, users_db[username])


@app.get("/dashboard/bootstrap")
def dashboard_bootstrap(user_ctx: tuple[str, dict[str, Any]] = Depends(get_current_user)):
    username, user = user_ctx
    profile = _build_user_profile(username, user)
    portfolio = _build_portfolio_summary(user)
    return {
        "user": profile,
        "portfolio": portfolio,
        "generated_at": datetime.utcnow().isoformat(),
    }


@app.get("/dashboard/farm/{farm_id}")
def dashboard_farm(
    farm_id: str,
    plot_id: str = "all",
    user_ctx: tuple[str, dict[str, Any]] = Depends(get_current_user),
):
    username, user = user_ctx
    return _filter_farm_resources(username, user, farm_id, plot_id)


@app.post("/fetch_weather")
def fetch_weather(
    loc: LocationIn,
    user_ctx: Optional[tuple[str, dict[str, Any]]] = Depends(get_optional_user),
):
    latitude, longitude = _resolve_coords_for_weather(loc, user_ctx)
    out_csv = os.path.join(BASE_DIR, "lstm.csv")
    warning = None

    try:
        # Import lazily so the idle server doesn't hold model dependencies in memory
        # until weather prediction is actually requested.
        from fetch_data import fetch_weather_csv
        from lstm import run_lstm_prediction

        df = fetch_weather_csv(
            latitude=latitude,
            longitude=longitude,
            days=loc.days,
            forecast_hours=loc.forecast_hours,
            out_csv=out_csv,
        )
        prediction = run_lstm_prediction(out_csv, forecast_hours=loc.forecast_hours)
        data_source = "live"
    except Exception as e:
        if not os.path.exists(out_csv):
            raise HTTPException(status_code=500, detail=f"Failed to fetch weather data: {e}")

        try:
            import pandas as pd
            from lstm import run_lstm_prediction

            df = pd.read_csv(out_csv)
            prediction = run_lstm_prediction(out_csv, forecast_hours=loc.forecast_hours)
            data_source = "cache"
            warning = f"Weather API unavailable, using cached dataset instead: {e}"
        except Exception as cache_error:
            raise HTTPException(status_code=500, detail=f"Failed to fetch weather data: {e}; cache fallback also failed: {cache_error}")

    return _build_weather_response(
        df=df,
        prediction=prediction,
        loc=loc,
        latitude=latitude,
        longitude=longitude,
        data_source=data_source,
        maybe_user=user_ctx,
        warning=warning,
    )


if __name__ == "__main__":
    import uvicorn

    host = os.getenv("HOST", "127.0.0.1")
    port = int(os.getenv("PORT", "8000"))
    reload_enabled = os.getenv("UVICORN_RELOAD", "").strip().lower() in {"1", "true", "yes", "on"}

    uvicorn.run("backend:app", host=host, port=port, reload=reload_enabled)
