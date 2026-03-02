from fastapi import FastAPI, HTTPException, Depends
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from jose import jwt, JWTError
from passlib.context import CryptContext
from datetime import datetime, timedelta
from pydantic import BaseModel
import requests
import pandas as pd
import json
import os

app = FastAPI()

# ===== Location Model =====
class LocationIn(BaseModel):
    latitude: float
    longitude: float
    days: int = 14

@app.post("/fetch_weather")
def fetch_weather(loc: LocationIn):

    end = datetime.utcnow().date()
    start = end - timedelta(days=loc.days)

    print(f"Fetching from {start} to {end}",
          loc.latitude, loc.longitude)

    url = "https://archive-api.open-meteo.com/v1/archive"

    params = {
        "latitude": loc.latitude,
        "longitude": loc.longitude,
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "hourly": [
            "temperature_2m",
            "precipitation",
            "soil_moisture_0_to_1cm"
        ]
    }

    r = requests.get(url, params=params).json()

    df = pd.DataFrame({
        "time": r["hourly"]["time"],
        "temp": r["hourly"]["temperature_2m"],
        "rain": r["hourly"]["precipitation"],
        "soil": r["hourly"]["soil_moisture_0_to_1cm"]
    })

    df = df.dropna()

    if df.empty:
        raise HTTPException(500, "No valid weather data")
    df.to_csv("lstm.csv", index=False)

    latest = df.iloc[-1]

    return {
        "temp": float(latest["temp"]),
        "rain": float(latest["rain"]),
        "soil": float(latest["soil"])
    }

# ===== User Model =====
class UserIn(BaseModel):
    username: str
    password: str

from fastapi.middleware.cors import CORSMiddleware

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

SECRET_KEY = "SMARTFARM_SECRET"
ALGORITHM = "HS256"
TOKEN_EXPIRE_MIN = 60

pwd_context = CryptContext(schemes=["pbkdf2_sha256"])
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="login")

#保存用户数据，使后端重启数据也不会消失
USERS_FILE = "users.json"

def load_users():
    if not os.path.exists(USERS_FILE):
        return {}
    try:
        with open(USERS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            # 确保是 dict
            return data if isinstance(data, dict) else {}
    except Exception as e:
        print(f"[WARN] Failed to load users.json: {e}")
        return {}

def save_users():
    try:
        with open(USERS_FILE, "w", encoding="utf-8") as f:
            json.dump(users_db, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"[ERROR] Failed to save users.json: {e}")

users_db = load_users()

def hash_pwd(p): return pwd_context.hash(p)
def verify_pwd(p,h): return pwd_context.verify(p,h)

def create_token(data:dict):
    data = data.copy()
    data["exp"] = datetime.utcnow()+timedelta(minutes=TOKEN_EXPIRE_MIN)
    return jwt.encode(data,SECRET_KEY,algorithm=ALGORITHM)

def get_user(token:str=Depends(oauth2_scheme)):
    try:
        payload = jwt.decode(token,SECRET_KEY,[ALGORITHM])
        username = payload.get("sub")
        if username not in users_db:
            raise HTTPException(401,"Invalid user")
        return username
    except JWTError:
        raise HTTPException(401,"Invalid token")

@app.post("/register")
def register(user: UserIn):
    if user.username in users_db:
        raise HTTPException(400,"User exists")
    users_db[user.username] = hash_pwd(user.password)
    return {"msg":"registered"}

@app.post("/login")
def login(form:OAuth2PasswordRequestForm=Depends()):
    user = users_db.get(form.username)
    if not user or not verify_pwd(form.password,user):
        raise HTTPException(401,"Bad credentials")
    token=create_token({"sub":form.username})
    return {"access_token":token,"token_type":"bearer"}

@app.get("/me")
def me(user:str=Depends(get_user)):
    return {"username":user}
