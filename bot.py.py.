
import os
import logging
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


async def show_subscription_gate(update, context, missing, edit=False):
    keyboard = [
        [InlineKeyboardButton(f"Подписаться: {row[1]}", url=row[3])]
        for row in missing
    ]
    keyboard.append([InlineKeyboardButton("✅ Проверить подписку", callback_data="check_subscriptions")])
    text = "🔒 Для входа в XVerse подпишись на обязательные каналы, затем нажми «Проверить подписку»."
    markup = InlineKeyboardMarkup(keyboard)
    if edit and update.callback_query:
        await update.callback_query.edit_message_text(text, reply_markup=markup)
    else:
        await update.effective_message.reply_text(text, reply_markup=markup)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    sponsors = get_mandatory_sponsors()
    missing = []
    completed = []
    for sponsor in sponsors:
        if await check_member(context, sponsor[2], user.id):
            completed.append(sponsor)
        else:
            missing.append(sponsor)

    # Count only confirmed subscriptions. Mandatory tasks pay no XCoins/XStars.
    record_mandatory_completions(user.id, completed)

    if missing:
        await show_subscription_gate(update, context, missing)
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
        sponsors = get_mandatory_sponsors()
        missing = []
        completed = []
        for sponsor in sponsors:
            if await check_member(context, sponsor[2], query.from_user.id):
                completed.append(sponsor)
            else:
                missing.append(sponsor)

        # Insert once per player/task; this updates the admin completion counter.
        record_mandatory_completions(query.from_user.id, completed)

        if missing:
            await show_subscription_gate(update, context, missing, edit=True)
        else:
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
