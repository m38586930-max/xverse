
import os
import logging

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

TOKEN = os.getenv("BOT_TOKEN")
WEBAPP_URL = os.getenv("WEBAPP_URL")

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


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user

    text = (
        f"💙 Добро пожаловать в XVerse, {user.first_name}!\n\n"
        "Твоя игровая вселенная начинается здесь!\n\n"
        "🎮 Играй, приглашай друзей и открывай новых персонажей!\n\n"
        "Выбери нужный раздел:"
    )

    await update.message.reply_text(
        text,
        reply_markup=main_menu()
    )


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
        raise RuntimeError("Не найден BOT_TOKEN. Проверь файл .env")

    app = Application.builder().token(TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CallbackQueryHandler(buttons))

    print("XVerse запущен!")
    app.run_polling()


if __name__ == "__main__":
    main()
