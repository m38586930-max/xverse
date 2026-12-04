import os
import json
import time
import hmac
import hashlib
import sqlite3

from urllib.parse import parse_qsl

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

load_dotenv()

TOKEN = os.getenv("BOT_TOKEN")

if not TOKEN:
    raise RuntimeError("Не найден BOT_TOKEN в файле .env")

app = FastAPI(title="XVerse Server")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "https://m38586930-max.github.io"
    ],
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)

DB_NAME = "xverse.db"

REWARD = 25
MAX_TAPS = 20
ENERGY_WAIT = 300  # 5 минут
MIN_TAP_INTERVAL = 0.18  # минимальный интервал между тапами


def connect_db():
    return sqlite3.connect(DB_NAME)


def init_db():
    with connect_db() as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS players (
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                coins INTEGER DEFAULT 0,
                taps_used INTEGER DEFAULT 0,
                cooldown_until REAL DEFAULT 0,
                last_tap REAL DEFAULT 0,
                rapid_count INTEGER DEFAULT 0,
                blocked_until REAL DEFAULT 0
            )
        """)


init_db()


class PlayerRequest(BaseModel):
    init_data: str


def verify_telegram(init_data):
    if not init_data:
        raise HTTPException(401, "Нет данных Telegram")

    try:
        data = dict(parse_qsl(init_data, keep_blank_values=True))
        received_hash = data.pop("hash")

        auth_date = int(data["auth_date"])
        current_time = int(time.time())

        if current_time - auth_date > 86400 or auth_date > current_time + 60:
            raise HTTPException(401, "Данные Telegram устарели")

        check_string = "\n".join(
            f"{key}={value}"
            for key, value in sorted(data.items())
        )

        secret_key = hmac.new(
            b"WebAppData",
            TOKEN.encode(),
            hashlib.sha256
        ).digest()

        calculated_hash = hmac.new(
            secret_key,
            check_string.encode(),
            hashlib.sha256
        ).hexdigest()

        if not hmac.compare_digest(calculated_hash, received_hash):
            raise HTTPException(401, "Проверка Telegram не пройдена")

        user = json.loads(data["user"])

        return user

    except HTTPException:
        raise
    except Exception:
        raise HTTPException(401, "Некорректные данные Telegram")


def get_player(init_data):
    user = verify_telegram(init_data)

    user_id = int(user["id"])
    username = user.get("username", "")

    with connect_db() as db:
        db.execute("""
            INSERT OR IGNORE INTO players (user_id, username)
            VALUES (?, ?)
        """, (user_id, username))

        db.execute("""
            UPDATE players SET username = ?
            WHERE user_id = ?
        """, (username, user_id))

        player = db.execute("""
            SELECT coins, taps_used, cooldown_until,
                   last_tap, rapid_count, blocked_until
            FROM players WHERE user_id = ?
        """, (user_id,)).fetchone()

    return user_id, player


@app.get("/")
def home():
    return {"message": "XVerse server is running!"}


@app.post("/api/me")
def get_profile(request: PlayerRequest):
    user_id, player = get_player(request.init_data)

    coins, taps, cooldown, last_tap, rapid, blocked = player
    now = time.time()

    if cooldown and now >= cooldown:
        with connect_db() as db:
            db.execute("""
                UPDATE players
                SET taps_used = 0, cooldown_until = 0,
                    last_tap = 0, rapid_count = 0
                WHERE user_id = ?
            """, (user_id,))
        taps = 0
        cooldown = 0

    return {
        "coins": coins,
        "taps_used": taps,
        "taps_left": max(0, MAX_TAPS - taps),
        "cooldown_seconds": max(0, int(cooldown - now)),
        "blocked_seconds": max(0, int(blocked - now))
    }


@app.post("/api/tap")
def tap(request: PlayerRequest):
    user_id, player = get_player(request.init_data)

    coins, taps, cooldown, last_tap, rapid, blocked = player
    now = time.time()

    if blocked > now:
        return {
            "success": False,
            "message": "Заработок временно заблокирован",
            "blocked_seconds": int(blocked - now)
        }

    if cooldown > now:
        return {
            "success": False,
            "message": "Энергия восстанавливается",
            "cooldown_seconds": int(cooldown - now)
        }

    if cooldown and now >= cooldown:
        taps = 0
        cooldown = 0
        last_tap = 0
        rapid = 0

    if last_tap and now - last_tap < MIN_TAP_INTERVAL:
        rapid += 1

        if rapid >= 3:
            with connect_db() as db:
                db.execute("""
                    UPDATE players
                    SET rapid_count = ?, blocked_until = ?,
                        last_tap = ?
                    WHERE user_id = ?
                """, (rapid, now + 300, now, user_id))

            return {
                "success": False,
                "message": "Подозрительная активность. Заработок остановлен на 5 минут.",
                "blocked_seconds": 300
            }

        with connect_db() as db:
            db.execute("""
                UPDATE players
                SET rapid_count = ?, last_tap = ?
                WHERE user_id = ?
            """, (rapid, now, user_id))

        return {
            "success": False,
            "warning": True,
            "message": "Слишком быстрые нажатия. Пожалуйста, нажимай вручную."
        }

    rapid = 0

    if taps >= MAX_TAPS:
        with connect_db() as db:
            db.execute("""
                UPDATE players SET cooldown_until = ?
                WHERE user_id = ?
            """, (now + ENERGY_WAIT, user_id))

        return {
            "success": False,
            "message": "Энергия закончилась. Подожди 5 минут.",
            "cooldown_seconds": ENERGY_WAIT
        }

    coins += REWARD
    taps += 1

    with connect_db() as db:
        if taps >= MAX_TAPS:
            cooldown = now + ENERGY_WAIT

        db.execute("""
            UPDATE players
            SET coins = ?, taps_used = ?, cooldown_until = ?,
                last_tap = ?, rapid_count = 0
            WHERE user_id = ?
        """, (coins, taps, cooldown, now, user_id))

    return {
        "success": True,
        "earned": REWARD,
        "coins": coins,
        "taps_used": taps,
        "taps_left": MAX_TAPS - taps,
        "cooldown_seconds": max(0, int(cooldown - now))
    }
