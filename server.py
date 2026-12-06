import os
import json
import time
import hmac
import hashlib
import psycopg
from psycopg.rows import dict_row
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

DATABASE_URL = os.getenv("DATABASE_URL")
DB_NAME = "xverse.db"  # локальный резервный режим, если DATABASE_URL не задан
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



DAILY_TASKS = [
    {"id":"login","title":"Зайти в XVerse","description":"Открой игру сегодня","goal":1,"reward":100,"kind":"login"},
    {"id":"tap20","title":"Сделать 20 нажатий","description":"Заработай монеты нажатием кнопки","goal":20,"reward":150,"kind":"taps"},
    {"id":"earn500","title":"Заработать 500 XCoins","description":"Получи 500 XCoins за сегодня","goal":500,"reward":200,"kind":"earned"},
    {"id":"buy1","title":"Купить предмет","description":"Соверши одну покупку в магазине","goal":1,"reward":250,"kind":"purchases"},
    {"id":"upgrade1","title":"Улучшить предмет","description":"Прокачай любой предмет","goal":1,"reward":250,"kind":"upgrades"},
]

def connect_db():
    if DATABASE_URL:
        return psycopg.connect(DATABASE_URL, row_factory=dict_row, connect_timeout=15)
    import sqlite3
    db = sqlite3.connect(DB_NAME, timeout=15)
    db.row_factory = sqlite3.Row
    return db


def sql(query):
    return query.replace("?", "%s") if DATABASE_URL else query


def init_db():
    with connect_db() as db:
        if DATABASE_URL:
            db.execute("""
                CREATE TABLE IF NOT EXISTS players (
                    user_id BIGINT PRIMARY KEY,
                    username TEXT,
                    display_name TEXT NOT NULL DEFAULT 'Игрок',
                    coins BIGINT NOT NULL DEFAULT 0,
                    taps_used INTEGER NOT NULL DEFAULT 0,
                    cooldown_until DOUBLE PRECISION NOT NULL DEFAULT 0,
                    last_tap DOUBLE PRECISION NOT NULL DEFAULT 0,
                    rapid_count INTEGER NOT NULL DEFAULT 0,
                    blocked_until DOUBLE PRECISION NOT NULL DEFAULT 0
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS player_items (
                    user_id BIGINT NOT NULL,
                    item_id TEXT NOT NULL,
                    level INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (user_id, item_id)
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS daily_task_progress (
                    user_id BIGINT NOT NULL, task_date TEXT NOT NULL,
                    task_id TEXT NOT NULL, progress INTEGER NOT NULL DEFAULT 0,
                    claimed BOOLEAN NOT NULL DEFAULT FALSE,
                    PRIMARY KEY (user_id, task_date, task_id))
            """)
        else:
            db.execute("""
                CREATE TABLE IF NOT EXISTS players (
                    user_id INTEGER PRIMARY KEY,
                    username TEXT,
                    display_name TEXT NOT NULL DEFAULT 'Игрок',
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
            db.execute("""
                CREATE TABLE IF NOT EXISTS daily_task_progress (
                    user_id INTEGER NOT NULL, task_date TEXT NOT NULL,
                    task_id TEXT NOT NULL, progress INTEGER NOT NULL DEFAULT 0,
                    claimed INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (user_id, task_date, task_id))
            """)


        # XVerse sponsor tasks and internal XStars currency (additive migration only).
        if DATABASE_URL:
            db.execute("ALTER TABLE players ADD COLUMN IF NOT EXISTS xstars NUMERIC(18,2) NOT NULL DEFAULT 0")
            db.execute("""
                CREATE TABLE IF NOT EXISTS sponsor_tasks (
                    id BIGSERIAL PRIMARY KEY,
                    title TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    channel_id TEXT NOT NULL,
                    channel_url TEXT NOT NULL,
                    reward_type TEXT NOT NULL CHECK (reward_type IN ('XCOINS','XSTARS')),
                    reward_amount NUMERIC(18,2) NOT NULL CHECK (reward_amount > 0),
                    completion_limit INTEGER NOT NULL CHECK (completion_limit > 0),
                    completions_count INTEGER NOT NULL DEFAULT 0,
                    active BOOLEAN NOT NULL DEFAULT TRUE,
                    mandatory BOOLEAN NOT NULL DEFAULT FALSE,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS sponsor_task_completions (
                    user_id BIGINT NOT NULL,
                    task_id BIGINT NOT NULL REFERENCES sponsor_tasks(id),
                    reward_type TEXT NOT NULL,
                    reward_amount NUMERIC(18,2) NOT NULL,
                    completed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    PRIMARY KEY (user_id, task_id)
                )
            """)
        else:
            db.execute("ALTER TABLE players ADD COLUMN xstars NUMERIC(18,2) NOT NULL DEFAULT 0")
            db.execute("""
                CREATE TABLE IF NOT EXISTS sponsor_tasks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
                    channel_id TEXT NOT NULL, channel_url TEXT NOT NULL,
                    reward_type TEXT NOT NULL, reward_amount NUMERIC NOT NULL,
                    completion_limit INTEGER NOT NULL, completions_count INTEGER NOT NULL DEFAULT 0,
                    active INTEGER NOT NULL DEFAULT 1, mandatory INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS sponsor_task_completions (
                    user_id INTEGER NOT NULL, task_id INTEGER NOT NULL,
                    reward_type TEXT NOT NULL, reward_amount NUMERIC NOT NULL,
                    completed_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (user_id, task_id)
                )
            """)

        # Миграция для уже существующей базы: добавляем отображаемое имя без потери прогресса.
        if DATABASE_URL:
            db.execute("ALTER TABLE players ADD COLUMN IF NOT EXISTS display_name TEXT NOT NULL DEFAULT 'Игрок'")
        else:
            columns = [row[1] for row in db.execute("PRAGMA table_info(players)").fetchall()]
            if "display_name" not in columns:
                db.execute("ALTER TABLE players ADD COLUMN display_name TEXT NOT NULL DEFAULT 'Игрок'")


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
    display_name = " ".join(part for part in [user.get("first_name", "").strip(), user.get("last_name", "").strip()] if part).strip()
    if not display_name:
        display_name = username or "Игрок"
    with connect_db() as db:
        db.execute(
            sql("INSERT INTO players (user_id, username, display_name) VALUES (?, ?, ?) ON CONFLICT (user_id) DO NOTHING" if DATABASE_URL else "INSERT OR IGNORE INTO players (user_id, username, display_name) VALUES (?, ?, ?)"),
            (user_id, username, display_name),
        )
        update_profile_sql = (
            """UPDATE players SET username = ?, display_name = ?
               WHERE user_id = ? AND
               (username IS DISTINCT FROM ? OR display_name IS DISTINCT FROM ?)"""
            if DATABASE_URL else
            """UPDATE players SET username = ?, display_name = ?
               WHERE user_id = ? AND
               (username IS NOT ? OR display_name IS NOT ?)"""
        )
        db.execute(sql(update_profile_sql),
                   (username, display_name, user_id, username, display_name))
        player = db.execute(
            sql("""SELECT coins, xstars, taps_used, cooldown_until, last_tap, rapid_count, blocked_until
               FROM players WHERE user_id = ?"""),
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
            sql("SELECT item_id, level FROM player_items WHERE user_id = ?"),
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
    coins, taps, cooldown, last_tap, rapid, blocked = (player["coins"], player["taps_used"], player["cooldown_until"], player["last_tap"], player["rapid_count"], player["blocked_until"])
    now = time.time()

    if cooldown and now >= cooldown:
        with connect_db() as db:
            db.execute(
                sql("""UPDATE players SET taps_used = 0, cooldown_until = 0,
                   last_tap = 0, rapid_count = 0 WHERE user_id = ?"""),
                (user_id,),
            )
        taps = 0
        cooldown = 0

    shop = get_shop_state(user_id)
    return {
        "coins": coins,
        "xstars": float(player["xstars"] or 0),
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
        db.execute("BEGIN")
        player = db.execute(sql("SELECT coins FROM players WHERE user_id = ?" + (" FOR UPDATE" if DATABASE_URL else "")), (user_id,)).fetchone()
        current_level_row = db.execute(
            sql("SELECT level FROM player_items WHERE user_id = ? AND item_id = ?"),
            (user_id, item["id"]),
        ).fetchone()
        current_level = current_level_row["level"] if current_level_row else 0

        # Проверяем открытый уровень по состоянию предметов предыдущих уровней.
        all_levels_rows = db.execute(
            sql("SELECT item_id, level FROM player_items WHERE user_id = ?"),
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
        db.execute(sql("UPDATE players SET coins = ? WHERE user_id = ?"), (new_coins, user_id))
        db.execute(
            sql("""INSERT INTO player_items (user_id, item_id, level) VALUES (?, ?, ?)
               ON CONFLICT(user_id, item_id) DO UPDATE SET level = excluded.level"""),
            (user_id, item["id"], new_level),
        )

    change_daily_progress(user_id, "purchases", 1)
    change_daily_progress(user_id, "upgrades", 1)
    shop = get_shop_state(user_id)
    return {
        "success": True,
        "message": f"Улучшение «{item['name']}» куплено!",
        "coins": new_coins,
        "purchased_item": item["id"],
        "new_item_level": new_level,
        **shop,
    }



def today_utc():
    return time.strftime("%Y-%m-%d", time.gmtime())


def ensure_daily_tasks(user_id):
    with connect_db() as db:
        for task in DAILY_TASKS:
            db.execute(
                sql("""INSERT INTO daily_task_progress
                (user_id, task_date, task_id, progress, claimed)
                VALUES (?, ?, ?, ?, ?) ON CONFLICT(user_id, task_date, task_id) DO NOTHING"""),
                (user_id, today_utc(), task["id"], 1 if task["kind"]=="login" else 0, False if DATABASE_URL else 0),
            )


def change_daily_progress(user_id, kind, amount=1):
    ensure_daily_tasks(user_id)
    for task in DAILY_TASKS:
        if task["kind"] == kind:
            query = ("""UPDATE daily_task_progress SET progress=LEAST(progress + %s, %s)
                WHERE user_id=%s AND task_date=%s AND task_id=%s""") if DATABASE_URL else ("""UPDATE daily_task_progress SET progress=MIN(progress + ?, ?)
                WHERE user_id=? AND task_date=? AND task_id=?""")
            with connect_db() as db:
                db.execute(sql(query),(amount,task["goal"],user_id,today_utc(),task["id"]))


@app.post("/api/leaderboard")
def get_leaderboard(request: PlayerRequest):
    user_id, _ = get_player(request.init_data)
    with connect_db() as db:
        rows = db.execute(sql("""SELECT user_id, display_name, coins
            FROM players
            ORDER BY coins DESC, display_name ASC, user_id ASC
            LIMIT 100""")).fetchall()

        # Место считается по тем же правилам сортировки, что и топ-100.
        rank_row = db.execute(sql("""SELECT COUNT(*) + 1 AS rank
            FROM players p
            WHERE p.coins > (SELECT coins FROM players WHERE user_id = ?)
               OR (
                    p.coins = (SELECT coins FROM players WHERE user_id = ?)
                    AND (
                        p.display_name < (SELECT display_name FROM players WHERE user_id = ?)
                        OR (
                            p.display_name = (SELECT display_name FROM players WHERE user_id = ?)
                            AND p.user_id < ?
                        )
                    )
               )"""), (user_id, user_id, user_id, user_id, user_id)).fetchone()

        me_row = db.execute(sql("""SELECT coins, display_name
            FROM players WHERE user_id = ?"""), (user_id,)).fetchone()

    return {
        "players": [
            {
                "rank": i + 1,
                "name": row["display_name"] or "Игрок",
                "coins": row["coins"],
                "is_me": row["user_id"] == user_id,
            }
            for i, row in enumerate(rows)
        ],
        "my_rank": rank_row["rank"] if rank_row else None,
        "my_coins": me_row["coins"] if me_row else 0,
        "my_name": me_row["display_name"] if me_row else "Игрок",
    }


@app.post("/api/tasks")
def get_tasks(request: PlayerRequest):
    user_id, _ = get_player(request.init_data)
    ensure_daily_tasks(user_id)
    with connect_db() as db:
        rows=db.execute(sql("SELECT task_id,progress,claimed FROM daily_task_progress WHERE user_id=? AND task_date=?"),(user_id,today_utc())).fetchall()
    states={r["task_id"]:r for r in rows}
    items=[]
    for task in DAILY_TASKS:
        row=states.get(task["id"])
        progress=int(row["progress"]) if row else 0
        claimed=bool(row["claimed"]) if row else False
        items.append({**task,"progress":min(progress,task["goal"]),"completed":progress>=task["goal"],"claimed":claimed})
    return {"date":today_utc(),"tasks":items,"completed":sum(x["completed"] for x in items),"total":len(items)}


@app.post("/api/tasks/claim")
def claim_task(request: BuyRequest):
    user_id,_=get_player(request.init_data)
    task=next((x for x in DAILY_TASKS if x["id"]==request.item_id),None)
    if task is None:
        raise HTTPException(404,"Такого задания нет")
    ensure_daily_tasks(user_id)
    with connect_db() as db:
        lock_query = ("SELECT progress,claimed FROM daily_task_progress WHERE user_id=%s AND task_date=%s AND task_id=%s FOR UPDATE") if DATABASE_URL else ("SELECT progress,claimed FROM daily_task_progress WHERE user_id=? AND task_date=? AND task_id=?")
        row=db.execute(sql(lock_query),(user_id,today_utc(),task["id"])).fetchone()
        if not row or int(row["progress"])<task["goal"]:
            raise HTTPException(400,"Задание ещё не выполнено")
        if bool(row["claimed"]):
            raise HTTPException(400,"Награда за это задание уже получена")
        db.execute(sql("UPDATE daily_task_progress SET claimed=? WHERE user_id=? AND task_date=? AND task_id=?"),(True if DATABASE_URL else 1,user_id,today_utc(),task["id"]))
        db.execute(sql("UPDATE players SET coins=coins+? WHERE user_id=?"),(task["reward"],user_id))
        player=db.execute(sql("SELECT coins FROM players WHERE user_id=?"),(user_id,)).fetchone()
    return {"success":True,"message":f"Получено {task['reward']} XCoins!","coins":player["coins"]}



def telegram_member_status(channel_id, user_id):
    # The bot must be an administrator in the channel for Telegram to verify members reliably.
    import urllib.request
    import urllib.parse
    payload = urllib.parse.urlencode({"chat_id": channel_id, "user_id": user_id}).encode()
    url = f"https://api.telegram.org/bot{TOKEN}/getChatMember"
    try:
        req = urllib.request.Request(url, data=payload, method="POST")
        with urllib.request.urlopen(req, timeout=12) as response:
            result = json.loads(response.read().decode("utf-8"))
        if not result.get("ok"):
            raise HTTPException(502, "Telegram не смог проверить подписку. Проверь права бота в канале.")
        member = result["result"]
        return member["status"] in ("creator", "administrator", "member") or (
            member["status"] == "restricted" and member.get("is_member", False)
        )
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(502, "Не удалось связаться с Telegram для проверки подписки")


@app.post("/api/sponsor-tasks")
def get_sponsor_tasks(request: PlayerRequest):
    user_id, _ = get_player(request.init_data)
    with connect_db() as db:
        rows = db.execute(sql("""
            SELECT t.id,t.title,t.description,t.channel_url,t.reward_type,t.reward_amount,
                   t.completion_limit,t.completions_count,
                   CASE WHEN c.user_id IS NULL THEN FALSE ELSE TRUE END AS claimed
            FROM sponsor_tasks t
            LEFT JOIN sponsor_task_completions c ON c.task_id=t.id AND c.user_id=?
            WHERE t.active=TRUE AND t.mandatory=FALSE
            ORDER BY t.id DESC
        """), (user_id,)).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        item["reward_amount"] = float(item["reward_amount"])
        item["completed_count"] = int(item.pop("completions_count"))
        item["limit_reached"] = item["completed_count"] >= int(item["completion_limit"])
        result.append(item)
    return {"tasks": result}


@app.post("/api/sponsor-tasks/claim")
def claim_sponsor_task(request: BuyRequest):
    user_id, _ = get_player(request.init_data)
    try:
        task_id = int(request.item_id)
    except Exception:
        raise HTTPException(400, "Некорректное задание")

    with connect_db() as db:
        lock = " FOR UPDATE" if DATABASE_URL else ""
        task = db.execute(sql(
            "SELECT * FROM sponsor_tasks WHERE id=? AND active=TRUE AND mandatory=FALSE" + lock
        ), (task_id,)).fetchone()
        if not task:
            raise HTTPException(404, "Задание недоступно")
        if int(task["completions_count"]) >= int(task["completion_limit"]):
            raise HTTPException(409, "Лимит выполнений этого задания уже достигнут")
        exists = db.execute(sql(
            "SELECT 1 FROM sponsor_task_completions WHERE user_id=? AND task_id=?"
        ), (user_id, task_id)).fetchone()
        if exists:
            raise HTTPException(409, "Ты уже получил награду за это задание")
        if not telegram_member_status(task["channel_id"], user_id):
            raise HTTPException(403, "Подписка не найдена. Подпишись на канал и нажми проверку ещё раз.")

        db.execute(sql("""
            INSERT INTO sponsor_task_completions(user_id,task_id,reward_type,reward_amount)
            VALUES(?,?,?,?)
        """), (user_id, task_id, task["reward_type"], task["reward_amount"]))
        db.execute(sql("""
            UPDATE sponsor_tasks SET completions_count=completions_count+1,
            active=CASE WHEN completions_count+1>=completion_limit THEN FALSE ELSE active END
            WHERE id=?
        """), (task_id,))
        if task["reward_type"] == "XCOINS":
            db.execute(sql("UPDATE players SET coins=coins+? WHERE user_id=?"),
                       (int(task["reward_amount"]), user_id))
        else:
            db.execute(sql("UPDATE players SET xstars=xstars+? WHERE user_id=?"),
                       (task["reward_amount"], user_id))
        player = db.execute(sql("SELECT coins,xstars FROM players WHERE user_id=?"),
                             (user_id,)).fetchone()

    return {
        "success": True,
        "message": f"Награда {task['reward_amount']} {task['reward_type']} получена!",
        "coins": player["coins"],
        "xstars": float(player["xstars"] or 0)
    }



from fastapi import Header
from fastapi.responses import HTMLResponse
from pathlib import Path

ADMIN_PASSWORD = os.getenv("XVERSE_ADMIN_PASSWORD", "")

def require_admin(password):
    if not ADMIN_PASSWORD or not hmac.compare_digest(str(password or ""), ADMIN_PASSWORD):
        raise HTTPException(401, "Неверный пароль администратора или не задан XVERSE_ADMIN_PASSWORD")


@app.get("/admin", response_class=HTMLResponse)
def admin_page():
    page = Path(__file__).with_name("admin.html")
    if not page.exists():
        raise HTTPException(404, "Файл admin.html не найден рядом с server.py")
    return page.read_text(encoding="utf-8")


@app.post("/admin/api/tasks/list")
def admin_list_tasks(x_admin_password: str = Header(default="", alias="X-Admin-Password")):
    require_admin(x_admin_password)
    with connect_db() as db:
        rows = db.execute("SELECT * FROM sponsor_tasks ORDER BY id DESC").fetchall()
    tasks = []
    for row in rows:
        item = dict(row)
        item["reward_amount"] = float(item["reward_amount"])
        tasks.append(item)
    return {"tasks": tasks}


@app.post("/admin/api/tasks/create")
def admin_create_task(payload: dict, x_admin_password: str = Header(default="", alias="X-Admin-Password")):
    require_admin(x_admin_password)
    title = str(payload.get("title", "")).strip()
    channel_id = str(payload.get("channel_id", "")).strip()
    channel_url = str(payload.get("channel_url", "")).strip()
    reward_type = str(payload.get("reward_type", "")).upper()
    try:
        reward_amount = float(payload.get("reward_amount", 0))
        limit = int(payload.get("completion_limit", 0))
    except (TypeError, ValueError):
        raise HTTPException(400, "Проверь размер награды и лимит")
    if not title or not channel_id or not channel_url.startswith("https://t.me/"):
        raise HTTPException(400, "Укажи название, ID канала и ссылку https://t.me/...")
    if reward_type not in ("XCOINS", "XSTARS") or reward_amount <= 0 or limit < 1:
        raise HTTPException(400, "Проверь валюту, награду и лимит")
    mandatory = bool(payload.get("mandatory", False))
    with connect_db() as db:
        if DATABASE_URL:
            row = db.execute("""
                INSERT INTO sponsor_tasks(title,description,channel_id,channel_url,reward_type,reward_amount,completion_limit,mandatory)
                VALUES(%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id
            """, (title, str(payload.get("description", "")), channel_id, channel_url,
                  reward_type, reward_amount, limit, mandatory)).fetchone()
            new_id = row["id"]
        else:
            cur = db.execute("""
                INSERT INTO sponsor_tasks(title,description,channel_id,channel_url,reward_type,reward_amount,completion_limit,mandatory)
                VALUES(?,?,?,?,?,?,?,?)
            """, (title, str(payload.get("description", "")), channel_id, channel_url,
                  reward_type, reward_amount, limit, int(mandatory)))
            new_id = cur.lastrowid
    return {"id": new_id}


@app.post("/admin/api/tasks/toggle")
def admin_toggle_task(payload: dict, x_admin_password: str = Header(default="", alias="X-Admin-Password")):
    require_admin(x_admin_password)
    with connect_db() as db:
        db.execute(sql("UPDATE sponsor_tasks SET active=? WHERE id=?"),
                   (bool(payload.get("active")), int(payload.get("id", 0))))
    return {"success": True}


@app.post("/admin/api/tasks/delete")
def admin_delete_task(payload: dict, x_admin_password: str = Header(default="", alias="X-Admin-Password")):
    require_admin(x_admin_password)
    # Soft-delete: hide task but keep completion history and player balances.
    with connect_db() as db:
        db.execute(sql("UPDATE sponsor_tasks SET active=FALSE WHERE id=?"),
                   (int(payload.get("id", 0)),))
    return {"success": True}


@app.post("/api/tap")
def tap(request: PlayerRequest):
    # Telegram signature is checked before touching the database.
    user = verify_telegram(request.init_data)
    user_id = int(user["id"])
    now = time.time()
    task_date = today_utc()

    with connect_db() as db:
        # Lock this player's row so two concurrent taps cannot spend the same energy
        # or overwrite each other's coin balance.
        lock_sql = (
            "SELECT coins, taps_used, cooldown_until, last_tap, rapid_count, blocked_until "
            "FROM players WHERE user_id = %s FOR UPDATE"
        ) if DATABASE_URL else (
            "SELECT coins, taps_used, cooldown_until, last_tap, rapid_count, blocked_until "
            "FROM players WHERE user_id = ?"
        )
        player = db.execute(sql(lock_sql), (user_id,)).fetchone()
        if player is None:
            raise HTTPException(401, "Игрок не найден. Перезапусти XVerse.")

        coins = int(player["coins"])
        taps = int(player["taps_used"])
        cooldown = float(player["cooldown_until"] or 0)
        last_tap = float(player["last_tap"] or 0)
        rapid = int(player["rapid_count"] or 0)
        blocked = float(player["blocked_until"] or 0)

        if blocked > now:
            return {"success": False, "message": "Заработок временно заблокирован",
                    "blocked_seconds": int(blocked - now)}

        if cooldown > now:
            return {"success": False, "message": "Энергия восстанавливается",
                    "cooldown_seconds": int(cooldown - now)}

        if cooldown and now >= cooldown:
            taps, cooldown, last_tap, rapid = 0, 0, 0, 0

        if last_tap and now - last_tap < MIN_TAP_INTERVAL:
            rapid += 1
            if rapid >= 3:
                db.execute(sql("""UPDATE players SET rapid_count=?, blocked_until=?,
                                  last_tap=? WHERE user_id=?"""),
                           (rapid, now + 300, now, user_id))
                return {"success": False,
                        "message": "Подозрительная активность. Заработок остановлен на 5 минут.",
                        "blocked_seconds": 300}
            db.execute(sql("UPDATE players SET rapid_count=?, last_tap=? WHERE user_id=?"),
                       (rapid, now, user_id))
            return {"success": False, "warning": True,
                    "message": "Слишком быстрые нажатия. Пожалуйста, нажимай вручную."}

        if taps >= MAX_TAPS:
            cooldown = now + ENERGY_WAIT
            db.execute(sql("UPDATE players SET cooldown_until=? WHERE user_id=?"),
                       (cooldown, user_id))
            return {"success": False, "message": "Энергия закончилась. Подожди 5 минут.",
                    "cooldown_seconds": ENERGY_WAIT}

        # Read all owned upgrades in this same DB connection; no extra shop request.
        item_rows = db.execute(sql(
            "SELECT item_id, level FROM player_items WHERE user_id=?"
        ), (user_id,)).fetchall()
        total_bonus = 0.0
        for row in item_rows:
            item = next((x for x in SHOP_ITEMS if x["id"] == row["item_id"]), None)
            if item:
                total_bonus += int(row["level"]) * TIER_CONFIG[item["tier"]]["bonus"]

        reward = int(math.floor(BASE_REWARD * (1 + total_bonus / 100) + 0.5))
        coins += reward
        taps += 1
        cooldown = now + ENERGY_WAIT if taps >= MAX_TAPS else 0.0

        db.execute(sql("""UPDATE players SET coins=?, taps_used=?, cooldown_until=?,
                          last_tap=?, rapid_count=0 WHERE user_id=?"""),
                   (coins, taps, cooldown, now, user_id))

        # Update both daily counters in this same transaction. This replaces
        # several separate DB connections and repeated INSERTs on every tap.
        if DATABASE_URL:
            db.execute("""INSERT INTO daily_task_progress
                (user_id, task_date, task_id, progress, claimed)
                VALUES (%s, %s, 'tap20', 1, FALSE)
                ON CONFLICT(user_id, task_date, task_id)
                DO UPDATE SET progress=LEAST(daily_task_progress.progress + 1, 20)""",
                (user_id, task_date))
            db.execute("""INSERT INTO daily_task_progress
                (user_id, task_date, task_id, progress, claimed)
                VALUES (%s, %s, 'earn500', %s, FALSE)
                ON CONFLICT(user_id, task_date, task_id)
                DO UPDATE SET progress=LEAST(daily_task_progress.progress + EXCLUDED.progress, 500)""",
                (user_id, task_date, reward))
        else:
            db.execute("""INSERT INTO daily_task_progress
                (user_id, task_date, task_id, progress, claimed)
                VALUES (?, ?, 'tap20', 1, 0)
                ON CONFLICT(user_id, task_date, task_id)
                DO UPDATE SET progress=MIN(daily_task_progress.progress + 1, 20)""",
                (user_id, task_date))
            db.execute("""INSERT INTO daily_task_progress
                (user_id, task_date, task_id, progress, claimed)
                VALUES (?, ?, 'earn500', ?, 0)
                ON CONFLICT(user_id, task_date, task_id)
                DO UPDATE SET progress=MIN(daily_task_progress.progress + excluded.progress, 500)""",
                (user_id, task_date, reward))

    return {
        "success": True,
        "earned": reward,
        "coins": coins,
        "taps_used": taps,
        "taps_left": MAX_TAPS - taps,
        "cooldown_seconds": max(0, int(cooldown - now)),
        "bonus_percent": round(total_bonus, 2),
        "reward_per_tap": reward,
    }
