
import os
import logging
import asyncio
import json
import urllib.request
import urllib.error
import psycopg

from dotenv import load_dotenv
from telegram import (
    Update,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    WebAppInfo,
)
from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    ContextTypes,
)

load_dotenv()

TOKEN = os.getenv("BOT_TOKEN") or os.getenv("TELEGRAM_BOT_TOKEN") or os.getenv("TELEGRAM_TOKEN")
WEBAPP_URL = os.getenv("WEBAPP_URL")
DATABASE_URL = os.getenv("DATABASE_URL")
TGRASS_API_KEY = os.getenv("TGRASS_API_KEY")
TGRASS_OFFERS_URL = "https://tgrass.space/offers"

logging.basicConfig(level=logging.INFO)


def main_menu():
    if WEBAPP_URL:
        play_button = InlineKeyboardButton(
            "🎮 Играть",
            web_app=WebAppInfo(url=WEBAPP_URL)
        )
    else:
        play_button = InlineKeyboardButton(
            "🎮 Играть",
            callback_data="games"
        )

    keyboard = [
        [
            play_button,
            InlineKeyboardButton("👤 Профиль", callback_data="profile"),
        ],
        [
            InlineKeyboardButton("💰 Баланс", callback_data="balance"),
            InlineKeyboardButton("⭐ Пополнить", callback_data="deposit"),
        ],
        [
            InlineKeyboardButton("👑 VIP-магазин", callback_data="vip"),
            InlineKeyboardButton("🎁 Бонус", callback_data="bonus"),
        ],
        [
            InlineKeyboardButton("👥 Рефералы", callback_data="referrals"),
            InlineKeyboardButton("🏆 Рейтинг", callback_data="rating"),
        ],
    ]

    return InlineKeyboardMarkup(keyboard)


def get_mandatory_sponsors():
    if not DATABASE_URL:
        logging.error("DATABASE_URL is not set; mandatory sponsor tasks cannot be loaded")
        return []
    with psycopg.connect(DATABASE_URL) as db:
        return db.execute("""
            SELECT id,title,channel_id,channel_url
            FROM sponsor_tasks
            WHERE mandatory=TRUE AND active=TRUE
            ORDER BY id
        """).fetchall()


def record_mandatory_completions(user_id, sponsors):
    """Record verified mandatory subscriptions without paying a reward.

    The unique key (user_id, task_id) prevents duplicate counting when a player
    presses the check button more than once or starts the bot again.
    """
    if not sponsors:
        return
    if not DATABASE_URL:
        logging.error("DATABASE_URL is not set; mandatory completions cannot be recorded")
        return

    with psycopg.connect(DATABASE_URL) as db:
        for sponsor in sponsors:
            task_id = sponsor[0]
            inserted = db.execute("""
                INSERT INTO sponsor_task_completions
                    (user_id, task_id, reward_type, reward_amount)
                VALUES (%s, %s, 'NONE', 0)
                ON CONFLICT (user_id, task_id) DO NOTHING
                RETURNING task_id
            """, (user_id, task_id)).fetchone()

            if inserted:
                db.execute("""
                    UPDATE sponsor_tasks
                    SET completions_count = completions_count + 1,
                        active = CASE
                            WHEN completions_count + 1 >= completion_limit THEN FALSE
                            ELSE active
                        END
                    WHERE id = %s
                """, (task_id,))


async def check_member(context, channel_id, user_id):
    try:
        member = await context.bot.get_chat_member(chat_id=channel_id, user_id=user_id)
        return member.status in ("creator", "administrator", "member") or (
            member.status == "restricted" and member.is_member
        )
    except Exception:
        logging.exception("Could not verify Telegram channel membership")
        return False


async def show_start_menu(update, context, edit=False):
    user = update.effective_user
    text = (
        f"💙 Добро пожаловать в XVerse, {user.first_name}!\n\n"
        "Твоя игровая вселенная начинается здесь!\n\n"
        "🎮 Играй, приглашай друзей и открывай новых персонажей!\n\n"
        "Выбери нужный раздел:"
    )
    if edit and update.callback_query:
        await update.callback_query.edit_message_text(text, reply_markup=main_menu())
    else:
        await update.effective_message.reply_text(text, reply_markup=main_menu())



def _tgrass_request(user):
    """Synchronous HTTP call; executed in a worker thread."""
    if not TGRASS_API_KEY:
        raise RuntimeError("Не задан TGRASS_API_KEY в переменных окружения.")
    payload = {
        "tg_user_id": int(user.id),
        "tg_login": user.username,
        "lang": user.language_code or "ru",
        "is_premium": bool(getattr(user, "is_premium", False)),
    }
    request = urllib.request.Request(
        TGRASS_OFFERS_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Accept": "application/json",
            "Content-Type": "application/json",
            "Auth": TGRASS_API_KEY,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:300]
        raise RuntimeError(f"Tgrass вернул HTTP {exc.code}: {detail}") from exc
    except Exception as exc:
        raise RuntimeError(f"Не удалось связаться с Tgrass: {exc}") from exc


async def get_tgrass_offers(user):
    return await asyncio.to_thread(_tgrass_request, user)


def build_gate_keyboard(local_missing, tgrass_offers):
    keyboard = []
    for row in local_missing:
        keyboard.append([
            InlineKeyboardButton(f"Подписаться: {row[1]}", url=row[3])
        ])
    for offer in tgrass_offers:
        link = offer.get("link")
        if not link:
            continue
        name = (offer.get("name") or "Спонсор")[:45]
        label = "Подписаться" if offer.get("type") == "channel" else "Перейти"
        keyboard.append([
            InlineKeyboardButton(f"{label}: {name}", url=link)
        ])
    keyboard.append([
        InlineKeyboardButton("✅ Проверить подписку", callback_data="check_subscriptions")
    ])
    return InlineKeyboardMarkup(keyboard)


async def show_subscription_gate(
    update, context, local_missing, tgrass_offers, edit=False, extra_text=None
):
    text = (
        "🔒 Для входа в XVerse выполни все обязательные спонсорские условия.\n\n"
        "Подпишись на все указанные каналы или перейди по ссылкам, "
        "затем нажми «Проверить подписку»."
    )
    if extra_text:
        text += "\n\n" + extra_text
    markup = build_gate_keyboard(local_missing, tgrass_offers)
    if edit and update.callback_query:
        await update.callback_query.edit_message_text(text, reply_markup=markup)
    else:
        await update.effective_message.reply_text(text, reply_markup=markup)


async def evaluate_entry(user):
    """Returns local missing sponsors, Tgrass response, and confirmed local sponsors."""
    local_sponsors = get_mandatory_sponsors()
    local_missing = []
    local_completed = []
    # Membership checks are performed in start/buttons where bot context is available.
    return local_sponsors, local_missing, local_completed


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    local_missing = []
    local_completed = []
    for sponsor in get_mandatory_sponsors():
        if await check_member(context, sponsor[2], user.id):
            local_completed.append(sponsor)
        else:
            local_missing.append(sponsor)

    record_mandatory_completions(user.id, local_completed)

    try:
        tgrass_data = await get_tgrass_offers(user)
    except Exception:
        logging.exception("Tgrass offers request failed")
        await show_subscription_gate(
            update, context, local_missing, [],
            extra_text="⚠️ Не удалось загрузить спонсоров. Нажми «Проверить подписку» ещё раз."
        )
        return

    status = tgrass_data.get("status")
    offers = tgrass_data.get("offers") or []
    if status == "not_ok":
        await show_subscription_gate(update, context, local_missing, offers)
        return
    if status not in ("ok", "no_offers"):
        await show_subscription_gate(
            update, context, local_missing, offers,
            extra_text="⚠️ Tgrass вернул неизвестный ответ. Попробуй проверить ещё раз."
        )
        return

    if local_missing:
        await show_subscription_gate(update, context, local_missing, [])
        return

    await show_start_menu(update, context)


async def buttons(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    sections = {
        "games": "🎮 Игра XVerse\n\nМини-приложение скоро будет подключено!",
        "profile": "👤 Твой профиль\n\nСкоро здесь появятся твой уровень и статистика.",
        "balance": "💰 Твой баланс\n\nXCoins: 0\nStars: 0",
        "deposit": "⭐ Пополнение баланса\n\nСкоро здесь появится оплата через Telegram Stars.",
        "vip": "👑 VIP-магазин\n\nСкоро здесь появятся VIP Bronze, Silver и Gold.",
        "bonus": "🎁 Ежедневный бонус\n\nСкоро здесь появится система наград.",
        "referrals": "👥 Реферальная система\n\nПриглашай друзей и открывай новых персонажей!",
        "rating": "🏆 Рейтинг игроков\n\nСкоро здесь появится таблица лидеров.",
    }

    if query.data == "check_subscriptions":
        local_missing = []
        local_completed = []
        for sponsor in get_mandatory_sponsors():
            if await check_member(context, sponsor[2], query.from_user.id):
                local_completed.append(sponsor)
            else:
                local_missing.append(sponsor)

        record_mandatory_completions(query.from_user.id, local_completed)

        try:
            tgrass_data = await get_tgrass_offers(query.from_user)
        except Exception:
            logging.exception("Tgrass subscription check failed")
            await show_subscription_gate(
                update, context, local_missing, [],
                edit=True,
                extra_text="⚠️ Не удалось проверить Tgrass. Попробуй ещё раз через несколько секунд."
            )
            return

        status = tgrass_data.get("status")
        offers = tgrass_data.get("offers") or []
        if status == "not_ok":
            await show_subscription_gate(update, context, local_missing, offers, edit=True)
            return
        if status not in ("ok", "no_offers"):
            await show_subscription_gate(
                update, context, local_missing, offers,
                edit=True,
                extra_text="⚠️ Не удалось подтвердить подписки. Попробуй ещё раз."
            )
            return
        if local_missing:
            await show_subscription_gate(update, context, local_missing, [], edit=True)
            return

        await show_start_menu(update, context, edit=True)
        return

    if query.data == "home":
        await query.edit_message_text(
            "💙 XVerse — главное меню\n\nВыбери раздел:",
            reply_markup=main_menu()
        )
        return

    text = sections.get(query.data, "Раздел не найден.")

    await query.edit_message_text(
        text,
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("🏠 Главное меню", callback_data="home")]
        ])
    )


def main():
    if not TOKEN:
        raise RuntimeError("Не найден BOT_TOKEN или TELEGRAM_BOT_TOKEN. Проверь переменные окружения.")

    app = Application.builder().token(TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CallbackQueryHandler(buttons))

    print("XVerse запущен!")
    app.run_polling()


if __name__ == "__main__":
    main()
