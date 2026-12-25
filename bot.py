
import asyncio
import json
import logging
import os
import random

from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from datetime import datetime
from dotenv import load_dotenv

from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart, Command
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    Message,
    CallbackQuery,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    WebAppInfo
)    
from aiogram.enums import ChatMemberStatus
WEBAPP_URL = "https://trading-test-uz.vercel.app"

# =========================
# 1. SOZLAMALAR
# =========================

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN")
CHANNEL_ID = os.getenv("CHANNEL_ID")

SUPABASE_URL = os.getenv("SUPABASE_URL", "").rstrip("/")
SUPABASE_SERVICE_ROLE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY")

if not BOT_TOKEN or not CHANNEL_ID:
    raise ValueError("BOT_TOKEN yoki CHANNEL_ID topilmadi!")

if not SUPABASE_URL or not SUPABASE_SERVICE_ROLE_KEY:
    raise ValueError("Supabase sozlamalari topilmadi!")

SUPABASE_TABLE_URL = f"{SUPABASE_URL}/rest/v1/test_results"

SUPABASE_HEADERS = {
    "apikey": SUPABASE_SERVICE_ROLE_KEY,
    "Authorization": f"Bearer {SUPABASE_SERVICE_ROLE_KEY}",
    "Content-Type": "application/json",
    "Prefer": "return=minimal"
}

CHANNEL_URL = "https://t.me/umidkarimov_trader"

QUESTIONS_FILE = "questions.json"


logging.basicConfig(level=logging.INFO)
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()


# =========================
# 2. TEST HOLATI
# =========================

class QuizState(StatesGroup):
    answering = State()
    waiting_next = State()


# =========================
# 3. SAVOLLARNI YUKLASH
# =========================

with open(QUESTIONS_FILE, "r", encoding="utf-8") as file:
    questions_data = json.load(file)

QUESTIONS = questions_data["questions"]

if len(QUESTIONS) < 10:
    raise ValueError("Kamida 10 ta savol bo'lishi kerak!")

MARKETS = {
    "forex": "💱 Forex",
    "crypto": "₿ Crypto",
    "stocks": "📈 Stocks",
}

def get_market_questions(market):
    """Tanlangan bozor va barcha bozorlar uchun umumiy savollarni qaytaradi."""
    return [
        question for question in QUESTIONS
        if market in question.get("markets", [])
    ]

for market in MARKETS:
    available = len(get_market_questions(market))
    if available < 10:
        raise ValueError(
            f"{MARKETS[market]} uchun savollar yetarli emas: {available} ta"
        )


# =========================
# 4. SQLITE BAZASI
# =========================

# =========================
# 4. SUPABASE BAZASI
# =========================

def supabase_request(path, method="GET", payload=None):
    url = f"{SUPABASE_URL}/rest/v1/{path}"

    headers = {
        "apikey": SUPABASE_SERVICE_ROLE_KEY,
        "Authorization": f"Bearer {SUPABASE_SERVICE_ROLE_KEY}",
        "Content-Type": "application/json",
        "Prefer": "return=representation"
    }

    data = json.dumps(payload).encode("utf-8") if payload is not None else None

    req = Request(url, data=data, headers=headers, method=method)

    with urlopen(req, timeout=15) as response:
        result = response.read().decode("utf-8")
        return json.loads(result) if result else []


def save_result(user_id, username, score, correct, total):
    row = {
        "telegram_user_id": user_id,
        "username": username,
        "score": score,
        "correct": correct,
        "total": total,
        "market": "FOREX",
        "level": "Mixed"
    }

    supabase_request("test_results", "POST", row)


def get_user_results(user_id):
    path = (
        "test_results?select=score,correct,total,created_at"
        f"&telegram_user_id=eq.{user_id}"
        "&order=created_at.desc&limit=10"
    )
    return supabase_request(path)


def get_rating():
    rows = supabase_request(
        "test_results?select=telegram_user_id,username,score"
        "&order=score.desc&limit=100"
    )

    ranking = {}

    for row in rows:
        uid = row["telegram_user_id"]

        if uid not in ranking:
            ranking[uid] = (
                uid,
                row.get("username"),
                row["score"],
                1
            )
        else:
            old = ranking[uid]
            ranking[uid] = (old[0], old[1], max(old[2], row["score"]), old[3] + 1)

    return sorted(ranking.values(), key=lambda x: x[2], reverse=True)[:10]


# =========================
# 5. OBUNANI TEKSHIRISH
# =========================

async def check_subscription(user_id: int) -> bool:
    try:
        member = await bot.get_chat_member(
            chat_id=CHANNEL_ID,
            user_id=user_id
        )

        return (
            member.status in (
                ChatMemberStatus.CREATOR,
                ChatMemberStatus.ADMINISTRATOR,
                ChatMemberStatus.MEMBER
            )
            or (
                member.status == ChatMemberStatus.RESTRICTED
                and member.is_member
            )
        )

    except Exception:
        logging.exception("Obunani tekshirish xatosi")
        return False


def subscription_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text="📢 KANALGA OBUNA BO'LISH",
            url=CHANNEL_URL
        )],
        [InlineKeyboardButton(
            text="✅ OBUNANI TEKSHIRISH",
            callback_data="check_sub"
        )]
    ])


# =========================
# 6. ASOSIY MENYU
# =========================

def main_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text="🎯 TESTNI BOSHLASH",
            web_app=WebAppInfo(url=WEBAPP_URL)
        )],
        [InlineKeyboardButton(
            text="📊 NATIJALARIM",
            callback_data="my_results"
        )],
        [InlineKeyboardButton(
            text="🏆 REYTING",
            callback_data="rating"
        )],
        [InlineKeyboardButton(
            text="ℹ️ LOYIHA HAQIDA",
            callback_data="about"
        )]
    ])


def market_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💱 FOREX", callback_data="market:forex")],
        [InlineKeyboardButton(text="₿ CRYPTO", callback_data="market:crypto")],
        [InlineKeyboardButton(text="📈 STOCKS", callback_data="market:stocks")],
        [InlineKeyboardButton(text="⬅️ ASOSIY MENYU", callback_data="back_menu")]
    ])


def question_keyboard(question):
    buttons = []

    for i, option in enumerate(question["options"]):
        buttons.append([
            InlineKeyboardButton(
                text=option,
                callback_data=f"answer:{i}"
            )
        ])

    return InlineKeyboardMarkup(inline_keyboard=buttons)


def next_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text="➡️ KEYINGI SAVOL",
            callback_data="next_question"
        )]
    ])


# =========================
# 7. TEST SAVOLINI CHIQARISH
# =========================

async def show_question(message, state):
    data = await state.get_data()

    index = data["index"]
    quiz = data["quiz"]

    question = quiz[index]

    market = data.get("market", "")
    market_title = MARKETS.get(market, "Trading")

    text = (
        f"🎯 {market_title} TESTI | SAVOL {index + 1}/10\n\n"
        f"📚 {question['category']}\n"
        f"🎓 {question['level']}\n\n"
        f"{question['question']}"
    )

    await state.set_state(QuizState.answering)

    await message.edit_text(
        text,
        reply_markup=question_keyboard(question)
    )


# =========================
# 8. TESTNI BOSHLASH
# =========================

@dp.message(CommandStart())
async def start_handler(message: Message, state: FSMContext):

    await state.clear()

    if not await check_subscription(message.from_user.id):
        await message.answer(
            "Assalomu alaykum!\n\n"
            "🖤 TRADING TEST UZ platformasiga xush kelibsiz!\n\n"
            "Botdan foydalanish uchun kanalimizga obuna bo'ling.",
            reply_markup=subscription_keyboard()
        )
        return

    await message.answer(
        "🖤 TRADING TEST UZ\n\n"
        "Trading bilimlaringizni sinashga tayyormisiz?\n\n"
        f"📚 {len(QUESTIONS)} ta test savoli\n"
        "🎓 3 ta bilim darajasi\n"
        "📈 3 ta bozor yo'nalishi\n\n"
        "Quyidagi menyudan foydalaning:",
        reply_markup=main_keyboard()
    )


@dp.callback_query(F.data == "check_sub")
async def verify_subscription(callback: CallbackQuery):

    if await check_subscription(callback.from_user.id):
        await callback.message.edit_text(
            "🎉 Obunangiz tasdiqlandi!\n\n"
            "TRADING TEST UZ platformasiga xush kelibsiz!",
            reply_markup=main_keyboard()
        )
        await callback.answer("Obuna tasdiqlandi!")
    else:
        await callback.answer(
            "Avval kanalga obuna bo'ling!",
            show_alert=True
        )


@dp.callback_query(F.data == "start_test")
async def start_test(callback: CallbackQuery, state: FSMContext):

    if not await check_subscription(callback.from_user.id):
        await state.clear()
        await callback.message.edit_text(
            "Botdan foydalanish uchun kanalga obuna bo'ling.",
            reply_markup=subscription_keyboard()
        )
        await callback.answer()
        return

    await state.clear()
    await callback.message.edit_text(
        "🎯 TEST YO'NALISHINI TANLANG\n\n"
        "Qaysi bozor bo'yicha bilimingizni sinamoqchisiz?\n\n"
        "Tanlangan bozor savollari bilan birga barcha bozorlar uchun umumiy savollar ham beriladi.",
        reply_markup=market_keyboard()
    )
    await callback.answer()


@dp.callback_query(F.data.startswith("market:"))
async def choose_market(callback: CallbackQuery, state: FSMContext):

    if not await check_subscription(callback.from_user.id):
        await state.clear()
        await callback.message.edit_text(
            "Davom etish uchun kanalga obuna bo'ling.",
            reply_markup=subscription_keyboard()
        )
        await callback.answer()
        return

    market = callback.data.split(":", 1)[1]
    if market not in MARKETS:
        await callback.answer("Noto'g'ri yo'nalish tanlandi.", show_alert=True)
        return

    available_questions = get_market_questions(market)
    if len(available_questions) < 10:
        await callback.answer("Bu yo'nalishda savollar yetarli emas.", show_alert=True)
        return

    selected_questions = random.sample(available_questions, 10)
    await state.clear()
    await state.update_data(
        quiz=selected_questions,
        index=0,
        correct=0,
        market=market
    )

    await callback.answer(f"{MARKETS[market]} testi boshlandi!")
    await show_question(callback.message, state)


@dp.callback_query(F.data == "back_menu")
async def back_to_menu(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await callback.message.edit_text(
        "Asosiy menyu:",
        reply_markup=main_keyboard()
    )
    await callback.answer()

# =========================
# 9. JAVOBNI TEKSHIRISH
# =========================

@dp.callback_query(
    QuizState.answering,
    F.data.startswith("answer:")
)
async def check_answer(callback: CallbackQuery, state: FSMContext):

    if not await check_subscription(callback.from_user.id):
        await state.clear()
        await callback.message.edit_text(
            "Davom etish uchun kanalga obuna bo'ling.",
            reply_markup=subscription_keyboard()
        )
        await callback.answer()
        return

    data = await state.get_data()

    index = data["index"]
    question = data["quiz"][index]

    selected = int(callback.data.split(":")[1])
    correct_answer = question["answer"]

    if selected == correct_answer:
        await state.update_data(
            correct=data["correct"] + 1
        )

        result = "✅ TO'G'RI JAVOB!"
    else:
        result = "❌ NOTO'G'RI JAVOB!"

    correct_text = question["options"][correct_answer]

    explanation = (
        f"{result}\n\n"
        f"📌 To'g'ri javob:\n"
        f"{correct_text}\n\n"
        f"💡 Tushuntirish:\n"
        f"{question['explanation']}"
    )

    await state.set_state(QuizState.waiting_next)

    await callback.message.edit_text(
        explanation,
        reply_markup=next_keyboard()
    )

    await callback.answer()


# =========================
# 10. KEYINGI SAVOL
# =========================

@dp.callback_query(
    QuizState.waiting_next,
    F.data == "next_question"
)
async def next_question(callback: CallbackQuery, state: FSMContext):

    data = await state.get_data()

    next_index = data["index"] + 1

    if next_index >= 10:
        correct = data["correct"]
        score = correct * 10

        save_result(
            callback.from_user.id,
            callback.from_user.username,
            score,
            correct,
            10
        )

        if score >= 90:
            level = "🏆 Kuchli bilim"
        elif score >= 70:
            level = "👏 Yaxshi natija"
        elif score >= 50:
            level = "📚 Boshlang'ich bilim"
        else:
            level = "💡 Bilimlarni mustahkamlash kerak"

        await state.clear()

        await callback.message.edit_text(
            "🎉 TEST YAKUNLANDI!\n\n"
            f"📊 Natijangiz: {score}/100\n"
            f"✅ To'g'ri javoblar: {correct}/10\n"
            f"❌ Noto'g'ri javoblar: {10-correct}/10\n\n"
            f"{level}\n\n"
            "Yana bir bor bilimingizni sinab ko'ring!",
            reply_markup=main_keyboard()
        )

        await callback.answer("Test yakunlandi!")
        return

    await state.update_data(index=next_index)

    await callback.answer()

    await show_question(callback.message, state)


# =========================
# 11. SHAXSIY NATIJALAR
# =========================

@dp.callback_query(F.data == "my_results")
async def my_results(callback: CallbackQuery):

    if not await check_subscription(callback.from_user.id):
        await callback.message.edit_text(
            "Kanalga obuna bo'ling.",
            reply_markup=subscription_keyboard()
        )
        await callback.answer()
        return

    results = get_user_results(callback.from_user.id)

    if not results:
        text = (
            "📊 NATIJALARIM\n\n"
            "Siz hali test topshirmagansiz."
        )
    else:
        text = "📊 SIZNING OXIRGI NATIJALARINGIZ\n\n"

        for i, row in enumerate(results, 1):
            score = row["score"]
correct = row["correct"]
total = row["total"]
date = row["created_at"]
            text += (
                f"{i}. {score}/100 ball\n"
                f"   To'g'ri javob: {correct}/{total}\n"
                f"   Sana: {date[:10]}\n\n"
            )

    await callback.message.answer(
        text,
        reply_markup=main_keyboard()
    )

    await callback.answer()


# =========================
# 12. UMUMIY REYTING
# =========================

@dp.callback_query(F.data == "rating")
async def rating(callback: CallbackQuery):

    if not await check_subscription(callback.from_user.id):
        await callback.message.edit_text(
            "Kanalga obuna bo'ling.",
            reply_markup=subscription_keyboard()
        )
        await callback.answer()
        return

    ratings = get_rating()

    if not ratings:
        text = "🏆 REYTING\n\nHozircha natijalar mavjud emas."
    else:
        text = "🏆 TRADING TEST UZ REYTINGI\n\n"

        for i, row in enumerate(ratings, 1):
            user_id = row["telegram_user_id"]
username = row["username"]
score = row["score"]
attempts = row["attempts"]

            name = f"@{username}" if username else f"User {user_id}"

            text += (
                f"{i}. {name}\n"
                f"   Eng yaxshi natija: {score}/100\n\n"
            )

    await callback.message.answer(
        text,
        reply_markup=main_keyboard()
    )

    await callback.answer()


# =========================
# 13. LOYIHA HAQIDA
# =========================

@dp.callback_query(F.data == "about")
async def about(callback: CallbackQuery):

    await callback.message.answer(
        "🖤 TRADING TEST UZ\n\n"
        "Trading bilimlarini sinash va rivojlantirish platformasi.\n\n"
        f"📚 {len(QUESTIONS)} ta test savoli\n"
        "🎓 3 ta bilim darajasi\n"
        "📈 Forex, Crypto va Stocks\n\n"
        "Muallif: Umid Karimov\n"
        "@umidkarimov_trader",
        reply_markup=main_keyboard()
    )

    await callback.answer()


# =========================
# 14. MENYUGA QAYTISH
# =========================

@dp.message(Command("menu"))
async def menu_handler(message: Message, state: FSMContext):

    await state.clear()

    if await check_subscription(message.from_user.id):
        await message.answer(
            "Asosiy menyu:",
            reply_markup=main_keyboard()
        )
    else:
        await message.answer(
            "Avval kanalga obuna bo'ling.",
            reply_markup=subscription_keyboard()
        )


# =========================
# 15. BOTNI ISHGA TUSHIRISH
# =========================

async def main():

 

    print("TRADING TEST UZ BOT ISHGA TUSHDI!")
    print(f"Jami savollar: {len(QUESTIONS)}")

    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
