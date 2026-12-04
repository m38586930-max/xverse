import os
import json
import time
import hmac
import hashlib
import sqlite3
import math
from urllib.parse import parse_qsl

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

load_dotenv()
TOKEN = os.getenv("BOT_TOKEN")
if not TOKEN:
    raise RuntimeError("Не найден BOT_TOKEN в переменных окружения или файле .env")

app = FastAPI(title="XVerse Server")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["https://m38586930-max.github.io"],
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)

DB_NAME = "xverse.db"
BASE_REWARD = 25
MAX_TAPS = 20
ENERGY_WAIT = 300
MIN_TAP_INTERVAL = 0.18

# Цена первой и последней прокачки каждого уровня.
# Промежуточные цены рассчитываются плавно по геометрической шкале.
TIER_CONFIG = {
    1: {"name": "Нищий", "bonus": 3.0, "max_upgrades": 10, "first_price": 100, "last_price": 5000},
    2: {"name": "Бедный", "bonus": 3.2, "max_upgrades": 12, "first_price": 5500, "last_price": 18000},
    3: {"name": "Средний класс", "bonus": 3.3, "max_upgrades": 14, "first_price": 20000, "last_price": 60000},
    4: {"name": "Богатый", "bonus": 3.5, "max_upgrades": 16, "first_price": 70000, "last_price": 200000},
    5: {"name": "Миллионер", "bonus": 5.0, "max_upgrades": 30, "first_price": 250000, "last_price": 1500000},
    6: {"name": "Миллиардер / Бог XVerse", "bonus": 5.0, "max_upgrades": 30, "first_price": 2000000, "last_price": 10000000},
}

SHOP_ITEMS = [
    {"id": "clothes", "tier": 1, "name": "Новая одежда", "icon": "👕", "description": "Улучшай стиль своего персонажа."},
    {"id": "shoes", "tier": 1, "name": "Кроссовки", "icon": "👟", "description": "Прокачивай обувь и скорость."},
    {"id": "power", "tier": 1, "name": "Улучшение персонажа", "icon": "⚡", "description": "Увеличивай силу и возможности героя."},

    {"id": "watch", "tier": 2, "name": "Часы", "icon": "⌚", "description": "Стильные часы для нового статуса."},
    {"id": "phone", "tier": 2, "name": "Телефон", "icon": "📱", "description": "Современный смартфон."},
    {"id": "wallet", "tier": 2, "name": "Кошелёк", "icon": "👛", "description": "Кошелёк для растущего капитала."},
    {"id": "chain", "tier": 2, "name": "Золотая цепочка", "icon": "📿", "description": "Добавь блеска своему образу."},

    {"id": "car", "tier": 3, "name": "Автомобиль", "icon": "🚗", "description": "Прокачивай свой автомобиль."},
    {"id": "house", "tier": 3, "name": "Дом", "icon": "🏠", "description": "Улучшай свой собственный дом."},
    {"id": "garage", "tier": 3, "name": "Гараж", "icon": "🏎️", "description": "Место для коллекции автомобилей."},
    {"id": "furniture", "tier": 3, "name": "Дорогая мебель", "icon": "🛋️", "description": "Обставь дом с комфортом."},

    {"id": "yacht", "tier": 4, "name": "Яхта", "icon": "🛥️", "description": "Стань хозяином роскошной яхты."},
    {"id": "business", "tier": 4, "name": "Бизнес", "icon": "🏢", "description": "Развивай собственную компанию."},
    {"id": "jet", "tier": 4, "name": "Частный самолёт", "icon": "✈️", "description": "Путешествуй с комфортом."},
    {"id": "penthouse", "tier": 4, "name": "Пентхаус", "icon": "🌆", "description": "Роскошная квартира с видом на город."},

    {"id": "burj5", "tier": 5, "name": "Бурдж-Халифа", "icon": "🏙️", "description": "Твоя первая легендарная башня."},
    {"id": "island", "tier": 5, "name": "Частный остров", "icon": "🏝️", "description": "Собственный остров для отдыха."},
    {"id": "empire", "tier": 5, "name": "Инвестиционная империя", "icon": "💎", "description": "Создай огромную империю активов."},

    {"id": "burj6", "tier": 6, "name": "Бурдж-Халифа: XVerse Edition", "icon": "🌃", "description": "Легендарная улучшенная версия башни."},
    {"id": "satellite", "tier": 6, "name": "Спутник", "icon": "🛰️", "description": "Твой собственный спутник."},
    {"id": "station", "tier": 6, "name": "Космическая станция", "icon": "🚀", "description": "Выйди за пределы Земли."},
]


def connect_db():
    db = sqlite3.connect(DB_NAME, timeout=15)
    db.row_factory = sqlite3.Row
    return db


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
        db.execute("""
            CREATE TABLE IF NOT EXISTS player_items (
                user_id INTEGER NOT NULL,
                item_id TEXT NOT NULL,
                level INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (user_id, item_id)
            )
        """)


init_db()


class PlayerRequest(BaseModel):
    init_data: str


class BuyRequest(PlayerRequest):
    item_id: str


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

        check_string = "\n".join(f"{key}={value}" for key, value in sorted(data.items()))
        secret_key = hmac.new(b"WebAppData", TOKEN.encode(), hashlib.sha256).digest()
        calculated_hash = hmac.new(secret_key, check_string.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(calculated_hash, received_hash):
            raise HTTPException(401, "Проверка Telegram не пройдена")
        return json.loads(data["user"])
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(401, "Некорректные данные Telegram")


def get_player(init_data):
    user = verify_telegram(init_data)
    user_id = int(user["id"])
    username = user.get("username", "")
    with connect_db() as db:
        db.execute(
            "INSERT OR IGNORE INTO players (user_id, username) VALUES (?, ?)",
            (user_id, username),
        )
        db.execute("UPDATE players SET username = ? WHERE user_id = ?", (username, user_id))
        player = db.execute(
            """SELECT coins, taps_used, cooldown_until, last_tap, rapid_count, blocked_until
               FROM players WHERE user_id = ?""",
            (user_id,),
        ).fetchone()
    return user_id, player


def price_schedule(tier):
    cfg = TIER_CONFIG[tier]
    count = cfg["max_upgrades"]
    first = cfg["first_price"]
    last = cfg["last_price"]
    if count <= 1:
        return [first]
    ratio = (last / first) ** (1 / (count - 1))
    step = 10 if tier <= 2 else (100 if tier <= 4 else 1000)
    values = []
    for i in range(count):
        raw = first * (ratio ** i)
        rounded = int(math.floor(raw / step + 0.5) * step)
        values.append(max(first, min(last, rounded)))
    values[0] = first
    values[-1] = last
    # Ensure prices never decrease due to rounding.
    for i in range(1, len(values)):
        values[i] = max(values[i], values[i - 1])
    return values


def get_shop_state(user_id):
    with connect_db() as db:
        rows = db.execute(
            "SELECT item_id, level FROM player_items WHERE user_id = ?",
            (user_id,),
        ).fetchall()
    levels = {row["item_id"]: row["level"] for row in rows}

    # Следующий уровень открывается после максимальной прокачки всех предметов предыдущего.
    unlocked_tier = 1
    for tier in range(1, 6):
        tier_items = [item for item in SHOP_ITEMS if item["tier"] == tier]
        if all(levels.get(item["id"], 0) >= TIER_CONFIG[tier]["max_upgrades"] for item in tier_items):
            unlocked_tier = tier + 1
        else:
            break

    total_bonus = 0.0
    response_items = []
    for item in SHOP_ITEMS:
        cfg = TIER_CONFIG[item["tier"]]
        level = levels.get(item["id"], 0)
        total_bonus += level * cfg["bonus"]
        prices = price_schedule(item["tier"])
        is_locked = item["tier"] > unlocked_tier
        is_maxed = level >= cfg["max_upgrades"]
        next_price = None if is_maxed else prices[level]
        response_items.append({
            **item,
            "level": level,
            "max_level": cfg["max_upgrades"],
            "bonus_per_upgrade": cfg["bonus"],
            "item_bonus": round(level * cfg["bonus"], 2),
            "price": next_price,
            "locked": is_locked,
            "maxed": is_maxed,
        })

    # Текущий доступный уровень. Он не понижается при прокачке предметов уже открытых уровней.
    current_tier = unlocked_tier
    reward = int(math.floor(BASE_REWARD * (1 + total_bonus / 100) + 0.5))
    return {
        "items": response_items,
        "level": current_tier,
        "level_name": TIER_CONFIG[current_tier]["name"],
        "bonus_percent": round(total_bonus, 2),
        "reward_per_tap": reward,
    }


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
            db.execute(
                """UPDATE players SET taps_used = 0, cooldown_until = 0,
                   last_tap = 0, rapid_count = 0 WHERE user_id = ?""",
                (user_id,),
            )
        taps = 0
        cooldown = 0

    shop = get_shop_state(user_id)
    return {
        "coins": coins,
        "taps_used": taps,
        "taps_left": max(0, MAX_TAPS - taps),
        "cooldown_seconds": max(0, int(cooldown - now)),
        "blocked_seconds": max(0, int(blocked - now)),
        "level": shop["level"],
        "level_name": shop["level_name"],
        "bonus_percent": shop["bonus_percent"],
        "reward_per_tap": shop["reward_per_tap"],
    }


@app.post("/api/shop")
def get_shop(request: PlayerRequest):
    user_id, player = get_player(request.init_data)
    shop = get_shop_state(user_id)
    return {"coins": player["coins"], **shop}


@app.post("/api/buy")
def buy_item(request: BuyRequest):
    user_id, _ = get_player(request.init_data)
    item = next((entry for entry in SHOP_ITEMS if entry["id"] == request.item_id), None)
    if item is None:
        raise HTTPException(404, "Такого предмета нет в магазине")

    tier = item["tier"]
    cfg = TIER_CONFIG[tier]
    with connect_db() as db:
        db.execute("BEGIN IMMEDIATE")
        player = db.execute("SELECT coins FROM players WHERE user_id = ?", (user_id,)).fetchone()
        current_level_row = db.execute(
            "SELECT level FROM player_items WHERE user_id = ? AND item_id = ?",
            (user_id, item["id"]),
        ).fetchone()
        current_level = current_level_row["level"] if current_level_row else 0

        # Проверяем открытый уровень по состоянию предметов предыдущих уровней.
        all_levels_rows = db.execute(
            "SELECT item_id, level FROM player_items WHERE user_id = ?",
            (user_id,),
        ).fetchall()
        owned_levels = {row["item_id"]: row["level"] for row in all_levels_rows}
        unlocked_tier = 1
        for previous_tier in range(1, 6):
            previous_items = [x for x in SHOP_ITEMS if x["tier"] == previous_tier]
            if all(owned_levels.get(x["id"], 0) >= TIER_CONFIG[previous_tier]["max_upgrades"] for x in previous_items):
                unlocked_tier = previous_tier + 1
            else:
                break

        if tier > unlocked_tier:
            raise HTTPException(403, "Сначала полностью прокачай все предметы предыдущего уровня")
        if current_level >= cfg["max_upgrades"]:
            raise HTTPException(400, "Этот предмет уже прокачан до максимума")

        price = price_schedule(tier)[current_level]
        if player["coins"] < price:
            raise HTTPException(400, "Недостаточно XCoins для покупки")

        new_coins = player["coins"] - price
        new_level = current_level + 1
        db.execute("UPDATE players SET coins = ? WHERE user_id = ?", (new_coins, user_id))
        db.execute(
            """INSERT INTO player_items (user_id, item_id, level) VALUES (?, ?, ?)
               ON CONFLICT(user_id, item_id) DO UPDATE SET level = excluded.level""",
            (user_id, item["id"], new_level),
        )

    shop = get_shop_state(user_id)
    return {
        "success": True,
        "message": f"Улучшение «{item['name']}» куплено!",
        "coins": new_coins,
        "purchased_item": item["id"],
        "new_item_level": new_level,
        **shop,
    }


@app.post("/api/tap")
def tap(request: PlayerRequest):
    user_id, player = get_player(request.init_data)
    coins, taps, cooldown, last_tap, rapid, blocked = player
    now = time.time()

    if blocked > now:
        return {"success": False, "message": "Заработок временно заблокирован", "blocked_seconds": int(blocked - now)}

    if cooldown > now:
        return {"success": False, "message": "Энергия восстанавливается", "cooldown_seconds": int(cooldown - now)}

    if cooldown and now >= cooldown:
        taps, cooldown, last_tap, rapid = 0, 0, 0, 0

    if last_tap and now - last_tap < MIN_TAP_INTERVAL:
        rapid += 1
        if rapid >= 3:
            with connect_db() as db:
                db.execute(
                    "UPDATE players SET rapid_count = ?, blocked_until = ?, last_tap = ? WHERE user_id = ?",
                    (rapid, now + 300, now, user_id),
                )
            return {"success": False, "message": "Подозрительная активность. Заработок остановлен на 5 минут.", "blocked_seconds": 300}
        with connect_db() as db:
            db.execute("UPDATE players SET rapid_count = ?, last_tap = ? WHERE user_id = ?", (rapid, now, user_id))
        return {"success": False, "warning": True, "message": "Слишком быстрые нажатия. Пожалуйста, нажимай вручную."}

    rapid = 0
    if taps >= MAX_TAPS:
        with connect_db() as db:
            db.execute("UPDATE players SET cooldown_until = ? WHERE user_id = ?", (now + ENERGY_WAIT, user_id))
        return {"success": False, "message": "Энергия закончилась. Подожди 5 минут.", "cooldown_seconds": ENERGY_WAIT}

    shop = get_shop_state(user_id)
    reward = shop["reward_per_tap"]
    coins += reward
    taps += 1
    if taps >= MAX_TAPS:
        cooldown = now + ENERGY_WAIT

    with connect_db() as db:
        db.execute(
            """UPDATE players SET coins = ?, taps_used = ?, cooldown_until = ?,
               last_tap = ?, rapid_count = 0 WHERE user_id = ?""",
            (coins, taps, cooldown, now, user_id),
        )

    return {
        "success": True,
        "earned": reward,
        "coins": coins,
        "taps_used": taps,
        "taps_left": MAX_TAPS - taps,
        "cooldown_seconds": max(0, int(cooldown - now)),
        "bonus_percent": shop["bonus_percent"],
        "reward_per_tap": reward,
    }
