# bot.py
import asyncio
import logging
import os
from typing import Any, Dict

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, CommandStart
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder
from dotenv import load_dotenv
from openai import AsyncOpenAI

from db import (
    get_today_checkins,
    get_today_plan,
    get_user_history,
    init_db,
    save_checkin,
    save_day_plan,
    save_plan_snapshot,
    save_reflection,
    save_user,
)

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4.1-mini")

if not BOT_TOKEN:
    raise RuntimeError("BOT_TOKEN не найден. Проверь файл .env")

if not OPENAI_API_KEY:
    raise RuntimeError("OPENAI_API_KEY не найден. Проверь файл .env")

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()
client = AsyncOpenAI(api_key=OPENAI_API_KEY)

user_state: Dict[int, Dict[str, Any]] = {}

SYSTEM_PROMPT = """
Ты AI-планировщик дня.

Работаешь строго по методологии:
1. Сбор контекста дня
2. Построение реалистичного плана
3. Динамическая корректировка

Твоя роль — не жёсткий календарь, а гибкая система принятия решений.

Правила:
- Не перегружай пользователя
- Максимум 5–7 задач, лучше меньше
- Обязательно выделяй TOP-3
- Учитывай энергию, стресс, усталость и доступное время
- Утро = deep work
- День = коммуникации
- Вечер = лёгкие задачи
- Всегда добавляй буферы и перерывы
- При усталости сокращай план
- При прокрастинации разбивай задачу на микрошаги
- Пиши кратко, спокойно и практично

Формат утреннего плана:
🔴 Главное:
1.
2.
3.

🟡 Вторично:

⏱ План по времени:

⚡ Рекомендации:
"""


def main_keyboard():
    kb = InlineKeyboardBuilder()
    kb.button(text="✅ Выполнил", callback_data="done")
    kb.button(text="❌ Не выполнил", callback_data="not_done")
    kb.button(text="⚡ Устал", callback_data="tired")
    kb.button(text="➕ Новая задача", callback_data="new_task")
    kb.adjust(2)
    return kb.as_markup()


def start_planning_state(user_id: int) -> None:
    user_state[user_id] = {"step": "tasks", "data": {}}


async def ask_ai(user_input: str) -> str:
    try:
        response = await client.chat.completions.create(
            model=OPENAI_MODEL,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_input},
            ],
            temperature=0.5,
        )
        content = response.choices[0].message.content
        return content.strip() if content else "Не смог сформировать ответ. Попробуй ещё раз."
    except Exception:
        logging.exception("OpenAI request failed")
        return "Не смог получить ответ AI. Проверь OPENAI_API_KEY, баланс и доступность модели."


@dp.message(CommandStart())
async def start(message: Message):
    save_user(message.from_user)
    start_planning_state(message.from_user.id)
    await message.answer(
        "Привет 👋\n\n"
        "Я помогу составить реалистичный план дня без перегруза.\n\n"
        "Какие задачи на сегодня? Напиши 3–7 пунктов."
    )


@dp.message(Command("plan"))
async def plan_command(message: Message):
    save_user(message.from_user)
    start_planning_state(message.from_user.id)
    await message.answer("Какие задачи на сегодня? Напиши 3–7 пунктов.")


@dp.message(Command("update"))
async def update_command(message: Message):
    current_plan = get_today_plan(message.from_user.id)
    if not current_plan:
        await message.answer("Плана на сегодня пока нет. Напиши /plan.")
        return

    user_state[message.from_user.id] = {
        "step": "update",
        "data": {"plan": current_plan},
    }
    await message.answer(
        "Что изменилось?\n\n"
        "Например: появилась новая задача, устал, не успел, изменились приоритеты."
    )


@dp.message(Command("evening"))
async def evening(message: Message):
    current_plan = get_today_plan(message.from_user.id)
    checkins = get_today_checkins(message.from_user.id)

    user_state[message.from_user.id] = {
        "step": "reflection",
        "data": {"plan": current_plan, "checkins": checkins},
    }
    await message.answer("Подведём итог дня 🌙\n\nЧто удалось выполнить? Что не получилось?")


@dp.message(Command("history"))
async def history(message: Message):
    rows = get_user_history(message.from_user.id)
    if not rows:
        await message.answer("Истории пока нет. Сначала составь план через /plan.")
        return

    text = "📊 Последние планы:\n\n"
    for plan_date, energy, critical, _ in rows:
        text += f"📅 {plan_date}\n⚡ Энергия: {energy}/10\n🎯 Главное: {critical or '—'}\n\n"

    await message.answer(text)


@dp.message(Command("reset"))
async def reset(message: Message):
    user_state.pop(message.from_user.id, None)
    await message.answer("Контекст сброшен. Напиши /plan, чтобы начать заново.")


@dp.message()
async def collect_context(message: Message):
    user_id = message.from_user.id
    text = (message.text or "").strip()

    if user_id not in user_state:
        await message.answer("Напиши /plan, чтобы начать планирование дня.")
        return

    state = user_state[user_id]
    step = state["step"]
    data = state["data"]

    if step == "tasks":
        data["tasks"] = text
        state["step"] = "events"
        await message.answer("Есть ли фиксированные события: встречи, звонки, дедлайны?")
        return

    if step == "events":
        data["events"] = text
        state["step"] = "wake_time"
        await message.answer("Во сколько проснулся сегодня?")
        return

    if step == "wake_time":
        data["wake_time"] = text
        state["step"] = "energy"
        await message.answer("Какой сейчас уровень энергии от 1 до 10?")
        return

    if step == "energy":
        data["energy"] = text
        state["step"] = "stress"
        await message.answer("Есть усталость или стресс? Кратко опиши состояние.")
        return

    if step == "stress":
        data["stress"] = text
        state["step"] = "peak_time"
        await message.answer("Когда сегодня ожидается пик продуктивности? Например: утро / день / вечер.")
        return

    if step == "peak_time":
        data["peak_time"] = text
        state["step"] = "critical"
        await message.answer("Что критично сделать сегодня в первую очередь?")
        return

    if step == "critical":
        data["critical"] = text
        state["step"] = "available_time"
        await message.answer("Сколько реально есть времени на задачи сегодня?")
        return

    if step == "available_time":
        data["available_time"] = text
        state["step"] = "breaks"
        await message.answer("Есть ограничения по отдыху/перерывам? Например: спорт, дорога, семейное время.")
        return

    if step == "breaks":
        data["breaks"] = text
        history = get_user_history(user_id, limit=3)

        prompt = f"""
Составь реалистичный план дня.

Задачи:
{data.get('tasks')}

Фиксированные события и дедлайны:
{data.get('events')}

Во сколько проснулся:
{data.get('wake_time')}

Энергия:
{data.get('energy')}/10

Стресс/усталость:
{data.get('stress')}

Пик продуктивности:
{data.get('peak_time')}

Критично сегодня:
{data.get('critical')}

Доступное время:
{data.get('available_time')}

Ограничения по отдыху/перерывам:
{data.get('breaks')}

История последних дней:
{history}

Сделай:
- классификацию задач: deep work / light / urgent / important
- приоритизацию по 80/20 и важность/срочность
- TOP-3
- максимум 5–7 задач всего
- короткий time-blocking с буферами
- краткие тактические рекомендации
"""
        result = await ask_ai(prompt)
        save_day_plan(user_id, data, result)

        state["step"] = "active_day"
        data["plan"] = result
        await message.answer(result, reply_markup=main_keyboard())
        return

    if step == "update":
        current_plan = data.get("plan") or get_today_plan(user_id)
        prompt = f"""
Пользователь хочет обновить план.

Текущий план:
{current_plan}

Что изменилось:
{text}

Перепланируй день:
- сохрани главное
- убери перегруз
- перенеси второстепенное
- добавь буфер
- дай короткий новый план
"""
        result = await ask_ai(prompt)
        save_checkin(user_id, status="update", comment=text)
        save_plan_snapshot(user_id, result, critical="Обновлённый план")

        state["step"] = "active_day"
        data["plan"] = result
        await message.answer(result, reply_markup=main_keyboard())
        return

    if step == "new_task":
        current_plan = data.get("plan") or get_today_plan(user_id)
        prompt = f"""
В течение дня появилась новая задача.

Текущий план:
{current_plan}

Новая задача:
{text}

Перепланируй день:
- не перегружай
- сохрани главное
- реши, входит ли новая задача в TOP-3
- перенеси или убери второстепенное
- дай короткий новый план
"""
        result = await ask_ai(prompt)
        save_checkin(user_id, status="new_task", comment=text)
        save_plan_snapshot(user_id, result, critical="Новая задача")

        state["step"] = "active_day"
        data["plan"] = result
        await message.answer(result, reply_markup=main_keyboard())
        return

    if step == "done_time":
        save_checkin(user_id, status="done_time", comment=text)
        state["step"] = "active_day"
        await message.answer(
            "Принял ✅\n\nПродолжай спокойно. Выбери следующее действие:",
            reply_markup=main_keyboard(),
        )
        return

    if step == "reflection":
        prompt = f"""
Сделай вечернюю рефлексию по дню.

План дня:
{data.get('plan')}

Чекины за день:
{data.get('checkins')}

Ответ пользователя:
{text}

Формат:
✅ Что выполнено
⚠️ Где были сбои
🧠 Почему так произошло
🔧 Как улучшить завтра

Кратко и поддерживающе.
"""
        result = await ask_ai(prompt)
        save_reflection(user_id, result)
        user_state.pop(user_id, None)
        await message.answer(result)
        return

    await message.answer("Я не понял текущий шаг. Напиши /reset, затем /plan.")


@dp.callback_query(F.data == "done")
async def done(callback: CallbackQuery):
    user_id = callback.from_user.id
    save_checkin(user_id, status="done")
    user_state.setdefault(user_id, {"step": "active_day", "data": {}})
    user_state[user_id]["step"] = "done_time"

    await callback.message.answer("Отлично ✅\n\nСколько времени заняло выполнение?")
    await callback.answer()


@dp.callback_query(F.data == "not_done")
async def not_done(callback: CallbackQuery):
    user_id = callback.from_user.id
    current_plan = get_today_plan(user_id)
    save_checkin(user_id, status="not_done")

    prompt = f"""
Пользователь не выполнил задачу.

Текущий план:
{current_plan}

Ответь в режиме антипрокрастинации:
- спокойно
- без давления
- спроси, что помешало, но не делай длинный опрос
- разбей задачу на микрошаги
- предложи старт на 5 минут
- сократи нагрузку
"""
    result = await ask_ai(prompt)
    await callback.message.answer(result, reply_markup=main_keyboard())
    await callback.answer()


@dp.callback_query(F.data == "tired")
async def tired(callback: CallbackQuery):
    user_id = callback.from_user.id
    current_plan = get_today_plan(user_id)
    save_checkin(user_id, status="tired")

    prompt = f"""
Пользователь устал.

Текущий план:
{current_plan}

Сократи план:
- оставь только самое важное
- предложи лёгкий следующий шаг
- добавь отдых
- убери перегруз
- дай короткий обновлённый план
"""
    result = await ask_ai(prompt)
    save_plan_snapshot(user_id, result, critical="План сокращён из-за усталости")

    user_state.setdefault(user_id, {"step": "active_day", "data": {}})
    user_state[user_id]["data"]["plan"] = result

    await callback.message.answer(result, reply_markup=main_keyboard())
    await callback.answer()


@dp.callback_query(F.data == "new_task")
async def new_task(callback: CallbackQuery):
    user_id = callback.from_user.id
    current_plan = get_today_plan(user_id)

    user_state[user_id] = {
        "step": "new_task",
        "data": {"plan": current_plan},
    }
    await callback.message.answer("Какая новая задача появилась?")
    await callback.answer()


async def main():
    logging.basicConfig(level=logging.INFO)
    init_db()
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())


# ------------------------------------------------------------
# db.py
import os
import sqlite3
from datetime import date, datetime
from typing import Any, Dict, Optional

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_NAME = os.path.join(BASE_DIR, "planner.db")


def get_conn():
    return sqlite3.connect(DB_NAME)


def parse_energy(value: Any) -> int:
    try:
        energy = int(str(value).strip())
    except (TypeError, ValueError):
        return 0
    return max(0, min(10, energy))


def init_db():
    conn = get_conn()
    cur = conn.cursor()

    cur.execute("""
    CREATE TABLE IF NOT EXISTS users (
        user_id INTEGER PRIMARY KEY,
        username TEXT,
        first_name TEXT,
        created_at TEXT
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS day_plans (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        plan_date TEXT,
        tasks TEXT,
        events TEXT,
        wake_time TEXT,
        stress TEXT,
        peak_time TEXT,
        breaks TEXT,
        energy INTEGER,
        critical TEXT,
        available_time TEXT,
        plan_text TEXT,
        created_at TEXT
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS checkins (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        plan_date TEXT,
        status TEXT,
        comment TEXT,
        energy INTEGER,
        created_at TEXT
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS reflections (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        plan_date TEXT,
        reflection_text TEXT,
        created_at TEXT
    )
    """)

    migrate_day_plans(cur)
    conn.commit()
    conn.close()


def migrate_day_plans(cur):
    cur.execute("PRAGMA table_info(day_plans)")
    existing_columns = {row[1] for row in cur.fetchall()}

    migrations = {
        "wake_time": "TEXT",
        "stress": "TEXT",
        "peak_time": "TEXT",
        "breaks": "TEXT",
    }

    for column, column_type in migrations.items():
        if column not in existing_columns:
            cur.execute(f"ALTER TABLE day_plans ADD COLUMN {column} {column_type}")


def save_user(user):
    conn = get_conn()
    cur = conn.cursor()

    cur.execute("""
    INSERT OR IGNORE INTO users
    (user_id, username, first_name, created_at)
    VALUES (?, ?, ?, ?)
    """, (
        user.id,
        user.username,
        user.first_name,
        datetime.now().isoformat(),
    ))

    conn.commit()
    conn.close()


def save_day_plan(user_id: int, data: Dict[str, Any], plan_text: str):
    conn = get_conn()
    cur = conn.cursor()

    cur.execute("""
    INSERT INTO day_plans
    (user_id, plan_date, tasks, events, wake_time, stress, peak_time, breaks,
     energy, critical, available_time, plan_text, created_at)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        user_id,
        str(date.today()),
        data.get("tasks"),
        data.get("events"),
        data.get("wake_time"),
        data.get("stress"),
        data.get("peak_time"),
        data.get("breaks"),
        parse_energy(data.get("energy")),
        data.get("critical"),
        data.get("available_time"),
        plan_text,
        datetime.now().isoformat(),
    ))

    conn.commit()
    conn.close()


def save_plan_snapshot(user_id: int, plan_text: str, critical: Optional[str] = None):
    data = {
        "tasks": "Снимок обновлённого плана",
        "events": "",
        "energy": 0,
        "critical": critical or "Обновлённый план",
        "available_time": "",
    }
    save_day_plan(user_id, data, plan_text)


def get_today_plan(user_id: int) -> str:
    conn = get_conn()
    cur = conn.cursor()

    cur.execute("""
    SELECT plan_text FROM day_plans
    WHERE user_id = ? AND plan_date = ?
    ORDER BY id DESC
    LIMIT 1
    """, (user_id, str(date.today())))

    row = cur.fetchone()
    conn.close()
    return row[0] if row else ""


def save_checkin(user_id: int, status: str, comment: Optional[str] = None, energy: Optional[Any] = None):
    conn = get_conn()
    cur = conn.cursor()

    parsed_energy = parse_energy(energy) if energy is not None else None

    cur.execute("""
    INSERT INTO checkins
    (user_id, plan_date, status, comment, energy, created_at)
    VALUES (?, ?, ?, ?, ?, ?)
    """, (
        user_id,
        str(date.today()),
        status,
        comment,
        parsed_energy,
        datetime.now().isoformat(),
    ))

    conn.commit()
    conn.close()


def save_reflection(user_id: int, reflection_text: str):
    conn = get_conn()
    cur = conn.cursor()

    cur.execute("""
    INSERT INTO reflections
    (user_id, plan_date, reflection_text, created_at)
    VALUES (?, ?, ?, ?)
    """, (
        user_id,
        str(date.today()),
        reflection_text,
        datetime.now().isoformat(),
    ))

    conn.commit()
    conn.close()


def get_user_history(user_id: int, limit: int = 5):
    conn = get_conn()
    cur = conn.cursor()

    cur.execute("""
    SELECT plan_date, energy, critical, plan_text
    FROM day_plans
    WHERE user_id = ?
    ORDER BY id DESC
    LIMIT ?
    """, (user_id, limit))

    rows = cur.fetchall()
    conn.close()
    return rows


def get_today_checkins(user_id: int):
    conn = get_conn()
    cur = conn.cursor()

    cur.execute("""
    SELECT status, comment, energy, created_at
    FROM checkins
    WHERE user_id = ? AND plan_date = ?
    ORDER BY id ASC
    """, (user_id, str(date.today())))

    rows = cur.fetchall()
    conn.close()
    return rows


def get_last_reflections(user_id: int, limit: int = 5):
    conn = get_conn()
    cur = conn.cursor()

    cur.execute("""
    SELECT plan_date, reflection_text
    FROM reflections
    WHERE user_id = ?
    ORDER BY id DESC
    LIMIT ?
    """, (user_id, limit))

    rows = cur.fetchall()
    conn.close()
    return rows


# ------------------------------------------------------------
# requirements.txt
# aiogram>=3.20
# openai>=1.0.0
# python-dotenv>=1.0.0

# ------------------------------------------------------------
# .env.example
# BOT_TOKEN=your_telegram_bot_token
# OPENAI_API_KEY=your_openai_api_key
# OPENAI_MODEL=gpt-4.1-mini
