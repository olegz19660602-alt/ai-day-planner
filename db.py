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
    (
        user_id,
        plan_date,
        tasks,
        events,
        wake_time,
        stress,
        peak_time,
        breaks,
        energy,
        critical,
        available_time,
        plan_text,
        created_at
    )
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


def save_plan_snapshot(
    user_id: int,
    plan_text: str,
    critical: Optional[str] = None
):
    data = {
        "tasks": "Снимок обновлённого плана",
        "events": "",
        "wake_time": "",
        "stress": "",
        "peak_time": "",
        "breaks": "",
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
    """, (
        user_id,
        str(date.today()),
    ))

    row = cur.fetchone()
    conn.close()

    return row[0] if row else ""


def save_checkin(
    user_id: int,
    status: str,
    comment: Optional[str] = None,
    energy: Optional[Any] = None
):
    conn = get_conn()
    cur = conn.cursor()

    parsed_energy = parse_energy(energy) if energy is not None else None

    cur.execute("""
    INSERT INTO checkins
    (
        user_id,
        plan_date,
        status,
        comment,
        energy,
        created_at
    )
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
    (
        user_id,
        plan_date,
        reflection_text,
        created_at
    )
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
    """, (
        user_id,
        limit,
    ))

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
    """, (
        user_id,
        str(date.today()),
    ))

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
    """, (
        user_id,
        limit,
    ))

    rows = cur.fetchall()
    conn.close()

    return rows
