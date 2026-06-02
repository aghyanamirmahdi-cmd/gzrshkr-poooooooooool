
# -*- coding: utf-8 -*-
"""
Telegram Daily Study Report Bot
- Python 3.10+
- pyTelegramBotAPI
- SQLite3
- Optional: openpyxl for Excel export/import

Install:
    pip install pyTelegramBotAPI openpyxl

Environment:
    BOT_TOKEN=123:ABC...
    ADMIN_IDS=12345678,98765432
    BOT_USERNAME=YourBotUsername   # optional, used in welcome text only

Run:
    python bot.py
"""

import os
import json
import sqlite3
import threading
import time as time_module
from datetime import datetime, date, timedelta
from zoneinfo import ZoneInfo
from flask import Flask

import telebot
from telebot import types

try:
    from openpyxl import Workbook, load_workbook
except Exception:
    Workbook = None
    load_workbook = None

# =========================
# Config
# =========================

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
if not BOT_TOKEN:
    raise RuntimeError("BOT_TOKEN is not set")

BOT_USERNAME = os.getenv("BOT_USERNAME", "").strip()
ADMIN_IDS = {
    int(x.strip())
    for x in os.getenv("ADMIN_IDS", "").split(",")
    if x.strip().isdigit()
}

TZ = ZoneInfo("Asia/Baku")
DB_PATH = os.getenv("DB_PATH", "study_reports.db")

bot = telebot.TeleBot(BOT_TOKEN, parse_mode="HTML")
app = Flask(__name__)

# =========================
# Database
# =========================

db_lock = threading.Lock()


def db_connect():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


conn = db_connect()


def table_columns(table_name: str):
    with db_lock:
        cur = conn.cursor()
        cur.execute(f"PRAGMA table_info({table_name})")
        return {row["name"] for row in cur.fetchall()}


def ensure_columns(table_name: str, columns_sql: list[tuple[str, str]]):
    existing = table_columns(table_name)
    with db_lock:
        cur = conn.cursor()
        for col_name, col_def in columns_sql:
            if col_name not in existing:
                cur.execute(f"ALTER TABLE {table_name} ADD COLUMN {col_def}")
        conn.commit()


def init_db():
    with db_lock:
        cur = conn.cursor()
        cur.execute("""
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            first_name TEXT,
            last_name TEXT,
            role TEXT DEFAULT 'student',
            group_name TEXT DEFAULT '',
            created_at TEXT,
            last_seen TEXT,
            reminder_time TEXT DEFAULT '21:00',
            reminders_enabled INTEGER DEFAULT 1,
            monthly_goal_hours REAL DEFAULT 0,
            monthly_goal_tests INTEGER DEFAULT 0,
            monthly_goal_pages INTEGER DEFAULT 0,
            monthly_goal_reports INTEGER DEFAULT 0,
            last_reminder_date TEXT DEFAULT '',
            is_banned INTEGER DEFAULT 0,
            ban_reason TEXT DEFAULT '',
            banned_at TEXT DEFAULT '',
            banned_by INTEGER DEFAULT NULL
        )
        """)
        cur.execute("""
        CREATE TABLE IF NOT EXISTS reports (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            report_date TEXT NOT NULL,
            study_hours REAL DEFAULT 0,
            tests_count INTEGER DEFAULT 0,
            pages_count INTEGER DEFAULT 0,
            subjects TEXT DEFAULT '',
            notes TEXT DEFAULT '',
            created_at TEXT,
            FOREIGN KEY(user_id) REFERENCES users(user_id)
        )
        """)
        cur.execute("""
        CREATE TABLE IF NOT EXISTS test_records (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            subject TEXT DEFAULT '',
            count INTEGER DEFAULT 0,
            created_at TEXT,
            FOREIGN KEY(user_id) REFERENCES users(user_id)
        )
        """)
        cur.execute("""
        CREATE TABLE IF NOT EXISTS user_state (
            user_id INTEGER PRIMARY KEY,
            state TEXT DEFAULT '',
            data_json TEXT DEFAULT '',
            updated_at TEXT
        )
        """)
        conn.commit()

    # For older DBs that predate ban fields
    ensure_columns("users", [
        ("is_banned", "is_banned INTEGER DEFAULT 0"),
        ("ban_reason", "ban_reason TEXT DEFAULT ''"),
        ("banned_at", "banned_at TEXT DEFAULT ''"),
        ("banned_by", "banned_by INTEGER DEFAULT NULL"),
    ])


init_db()

# =========================
# Helpers
# =========================

def now():
    return datetime.now(TZ)


def today_str():
    return now().date().isoformat()


def dt_str(dt=None):
    return (dt or now()).strftime("%Y-%m-%d %H:%M:%S")


def safe_int(v, default=0):
    try:
        return int(float(str(v).strip().replace(",", ".")))
    except Exception:
        return default


def safe_float(v, default=0.0):
    try:
        return float(str(v).strip().replace(",", "."))
    except Exception:
        return default


def normalize_text(text: str) -> str:
    return (text or "").strip()


def is_admin(user_id: int) -> bool:
    return user_id in ADMIN_IDS


def is_valid_time(s: str) -> bool:
    try:
        datetime.strptime(s, "%H:%M")
        return True
    except Exception:
        return False


def upsert_user(message_or_user):
    if hasattr(message_or_user, "from_user"):
        u = message_or_user.from_user
    else:
        u = message_or_user
    with db_lock:
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO users (user_id, username, first_name, last_name, created_at, last_seen)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                username=excluded.username,
                first_name=excluded.first_name,
                last_name=excluded.last_name,
                last_seen=excluded.last_seen
        """, (
            u.id,
            getattr(u, "username", "") or "",
            getattr(u, "first_name", "") or "",
            getattr(u, "last_name", "") or "",
            dt_str(),
            dt_str(),
        ))
        conn.commit()


def touch_user(user_id: int):
    with db_lock:
        cur = conn.cursor()
        cur.execute("UPDATE users SET last_seen=? WHERE user_id=?", (dt_str(), user_id))
        conn.commit()


def get_user(user_id: int):
    with db_lock:
        cur = conn.cursor()
        cur.execute("SELECT * FROM users WHERE user_id=?", (user_id,))
        return cur.fetchone()


def set_state(user_id: int, state: str = "", data_json: str = "{}"):
    with db_lock:
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO user_state (user_id, state, data_json, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                state=excluded.state,
                data_json=excluded.data_json,
                updated_at=excluded.updated_at
        """, (user_id, state, data_json, dt_str()))
        conn.commit()


def clear_state(user_id: int):
    set_state(user_id, "", "{}")


def get_state(user_id: int):
    with db_lock:
        cur = conn.cursor()
        cur.execute("SELECT state, data_json FROM user_state WHERE user_id=?", (user_id,))
        row = cur.fetchone()
    if not row:
        return None
    try:
        data = json.loads(row["data_json"]) if row["data_json"] else {}
        if not isinstance(data, dict):
            data = {}
    except Exception:
        data = {}
    return {"state": row["state"], "data": data}


def parse_days_range(period: str):
    end = now().date()
    if period == "today":
        start = end
    elif period == "week":
        start = end - timedelta(days=6)
    elif period == "month":
        start = end.replace(day=1)
    else:
        start = end
    return start.isoformat(), end.isoformat()


def add_report(user_id: int, report_date: str, study_hours: float, tests_count: int,
               pages_count: int, subjects: str, notes: str):
    with db_lock:
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO reports (user_id, report_date, study_hours, tests_count, pages_count, subjects, notes, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (user_id, report_date, study_hours, tests_count, pages_count, subjects, notes, dt_str()))
        conn.commit()


def add_test_record(user_id: int, subject: str, count: int):
    with db_lock:
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO test_records (user_id, subject, count, created_at)
            VALUES (?, ?, ?, ?)
        """, (user_id, subject, count, dt_str()))
        conn.commit()


def monthly_aggregate(user_id: int, year_month: str = None):
    if year_month is None:
        year_month = now().strftime("%Y-%m")
    like = f"{year_month}%"
    with db_lock:
        cur = conn.cursor()
        cur.execute("""
            SELECT
                COALESCE(SUM(study_hours),0) AS study_hours,
                COALESCE(SUM(tests_count),0) AS tests_count,
                COALESCE(SUM(pages_count),0) AS pages_count,
                COUNT(*) AS reports_count
            FROM reports
            WHERE user_id=? AND report_date LIKE ?
        """, (user_id, like))
        return cur.fetchone()


def period_aggregate(user_id: int, start_date: str, end_date: str):
    with db_lock:
        cur = conn.cursor()
        cur.execute("""
            SELECT
                COALESCE(SUM(study_hours),0) AS study_hours,
                COALESCE(SUM(tests_count),0) AS tests_count,
                COALESCE(SUM(pages_count),0) AS pages_count,
                COUNT(*) AS reports_count
            FROM reports
            WHERE user_id=? AND report_date BETWEEN ? AND ?
        """, (user_id, start_date, end_date))
        return cur.fetchone()


def all_report_days(user_id: int):
    with db_lock:
        cur = conn.cursor()
        cur.execute("""
            SELECT DISTINCT report_date
            FROM reports
            WHERE user_id=?
            ORDER BY report_date ASC
        """, (user_id,))
        return [row["report_date"] for row in cur.fetchall()]


def calc_streak(user_id: int) -> int:
    days = set(all_report_days(user_id))
    if not days:
        return 0
    streak = 0
    d = now().date()
    if d.isoformat() not in days:
        d = date.fromisoformat(max(days))
    while d.isoformat() in days:
        streak += 1
        d -= timedelta(days=1)
    return streak


def best_streak(user_id: int) -> int:
    days = sorted(set(all_report_days(user_id)))
    if not days:
        return 0
    best = cur = 1
    prev = date.fromisoformat(days[0])
    for ds in days[1:]:
        d = date.fromisoformat(ds)
        if (d - prev).days == 1:
            cur += 1
        else:
            best = max(best, cur)
            cur = 1
        prev = d
    return max(best, cur)


def leaderboard_by_sum(column: str, limit: int = 50, period: str = "month"):
    start_date, end_date = parse_days_range(period)
    with db_lock:
        cur = conn.cursor()
        cur.execute(f"""
            SELECT u.user_id, u.first_name, u.username, u.group_name,
                   COALESCE(SUM(r.{column}), 0) AS total
            FROM users u
            LEFT JOIN reports r
                ON u.user_id = r.user_id
               AND r.report_date BETWEEN ? AND ?
            GROUP BY u.user_id
            HAVING total > 0
            ORDER BY total DESC, u.user_id ASC
            LIMIT ?
        """, (start_date, end_date, limit))
        return cur.fetchall()


def leaderboard_streak(limit: int = 50):
    with db_lock:
        cur = conn.cursor()
        cur.execute("SELECT user_id, first_name, username, group_name FROM users")
        users = cur.fetchall()
    rows = []
    for u in users:
        st = calc_streak(u["user_id"])
        if st > 0:
            rows.append((u, st))
    rows.sort(key=lambda x: (-x[1], x[0]["user_id"]))
    return rows[:limit]


def user_last_reports(user_id: int, limit: int = 10):
    with db_lock:
        cur = conn.cursor()
        cur.execute("""
            SELECT report_date, study_hours, tests_count, pages_count, subjects, notes, created_at
            FROM reports
            WHERE user_id=?
            ORDER BY report_date DESC, id DESC
            LIMIT ?
        """, (user_id, limit))
        return cur.fetchall()


def user_display_name(row):
    name = (row["first_name"] or "").strip()
    if row["username"]:
        return f"{name} (@{row['username']})" if name else f"@{row['username']}"
    return name or str(row["user_id"])


def fmt_num(x):
    try:
        if float(x).is_integer():
            return str(int(float(x)))
    except Exception:
        pass
    return str(x)


def progress_bar(percent: float, length: int = 10) -> str:
    percent = max(0.0, min(100.0, percent))
    filled = int(round(length * percent / 100))
    return "█" * filled + "░" * (length - filled)


def set_user_ban(user_id: int, banned: int, reason: str = "", banned_by: int | None = None):
    with db_lock:
        cur = conn.cursor()
        cur.execute("""
            UPDATE users
            SET is_banned=?, ban_reason=?, banned_at=?, banned_by=?
            WHERE user_id=?
        """, (
            int(banned),
            reason if banned else "",
            dt_str() if banned else "",
            banned_by if banned else None,
            user_id,
        ))
        conn.commit()


def is_banned(user_id: int) -> bool:
    u = get_user(user_id)
    return bool(u and int(u["is_banned"] or 0) == 1)


def wipe_and_restore_from_excel(file_path: str):
    if load_workbook is None:
        raise RuntimeError("openpyxl is not installed")

    wb = load_workbook(file_path)
    if "users" not in wb.sheetnames or "reports" not in wb.sheetnames or "test_records" not in wb.sheetnames:
        raise RuntimeError("Excel must contain users, reports, test_records sheets")

    with db_lock:
        cur = conn.cursor()
        cur.execute("DELETE FROM user_state")
        cur.execute("DELETE FROM test_records")
        cur.execute("DELETE FROM reports")
        cur.execute("DELETE FROM users")
        conn.commit()

    ws = wb["users"]
    headers = [c.value for c in ws[1]]
    for row in ws.iter_rows(min_row=2, values_only=True):
        if not row or all(v is None for v in row):
            continue
        rec = dict(zip(headers, row))
        with db_lock:
            cur = conn.cursor()
            cur.execute("""
                INSERT INTO users (
                    user_id, username, first_name, last_name, role, group_name,
                    created_at, last_seen, reminder_time, reminders_enabled,
                    monthly_goal_hours, monthly_goal_tests, monthly_goal_pages,
                    monthly_goal_reports, last_reminder_date, is_banned, ban_reason, banned_at, banned_by
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                int(rec.get("user_id") or 0),
                rec.get("username") or "",
                rec.get("first_name") or "",
                rec.get("last_name") or "",
                rec.get("role") or "student",
                rec.get("group_name") or "",
                rec.get("created_at") or dt_str(),
                rec.get("last_seen") or "",
                rec.get("reminder_time") or "21:00",
                int(rec.get("reminders_enabled") or 0),
                float(rec.get("monthly_goal_hours") or 0),
                int(rec.get("monthly_goal_tests") or 0),
                int(rec.get("monthly_goal_pages") or 0),
                int(rec.get("monthly_goal_reports") or 0),
                rec.get("last_reminder_date") or "",
                int(rec.get("is_banned") or 0),
                rec.get("ban_reason") or "",
                rec.get("banned_at") or "",
                rec.get("banned_by") if rec.get("banned_by") not in ("", None) else None,
            ))
            conn.commit()

    ws = wb["reports"]
    headers = [c.value for c in ws[1]]
    for row in ws.iter_rows(min_row=2, values_only=True):
        if not row or all(v is None for v in row):
            continue
        rec = dict(zip(headers, row))
        with db_lock:
            cur = conn.cursor()
            cur.execute("""
                INSERT INTO reports (
                    id, user_id, report_date, study_hours, tests_count, pages_count, subjects, notes, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                int(rec.get("id") or 0),
                int(rec.get("user_id") or 0),
                rec.get("report_date") or today_str(),
                float(rec.get("study_hours") or 0),
                int(rec.get("tests_count") or 0),
                int(rec.get("pages_count") or 0),
                rec.get("subjects") or "",
                rec.get("notes") or "",
                rec.get("created_at") or dt_str(),
            ))
            conn.commit()

    ws = wb["test_records"]
    headers = [c.value for c in ws[1]]
    for row in ws.iter_rows(min_row=2, values_only=True):
        if not row or all(v is None for v in row):
            continue
        rec = dict(zip(headers, row))
        with db_lock:
            cur = conn.cursor()
            cur.execute("""
                INSERT INTO test_records (
                    id, user_id, subject, count, created_at
                ) VALUES (?, ?, ?, ?, ?)
            """, (
                int(rec.get("id") or 0),
                int(rec.get("user_id") or 0),
                rec.get("subject") or "",
                int(rec.get("count") or 0),
                rec.get("created_at") or dt_str(),
            ))
            conn.commit()


# =========================
# Keyboards
# =========================

def main_menu_kb(user_id: int):
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True)
    kb.row("📚 ثبت گزارش امروز", "📊 آمار من")
    kb.row("🏆 رتبه‌بندی", "🎯 اهداف ماهانه")
    kb.row("🔥 استریک", "📝 ثبت رکورد تست")
    kb.row("📅 گزارش‌های قبلی", "⚙️ تنظیمات")
    kb.row("❓ راهنما")
    if is_admin(user_id):
        kb.row("🛠 پنل ادمین")
    return kb


def settings_kb():
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True)
    kb.row("⏰ تنظیم ساعت یادآوری", "🔔 روشن/خاموش یادآوری")
    kb.row("👥 تنظیم گروه", "🎯 تنظیم هدف ماهانه")
    kb.row("↩️ بازگشت")
    return kb


def admin_kb():
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True)
    kb.row("📣 ارسال پیام همگانی", "📤 خروجی اکسل")
    kb.row("🔄 بازیابی اطلاعات", "👥 لیست کاربران")
    kb.row("🚫 بن کاربر", "✅ آنبن کاربر")
    kb.row("📊 آمار کل")
    kb.row("↩️ بازگشت")
    return kb


def leaderboard_inline():
    ikb = types.InlineKeyboardMarkup()
    ikb.add(
        types.InlineKeyboardButton("ساعت مطالعه", callback_data="lb:hours"),
        types.InlineKeyboardButton("تست", callback_data="lb:tests"),
    )
    ikb.add(
        types.InlineKeyboardButton("استریک", callback_data="lb:streak"),
        types.InlineKeyboardButton("صفحات", callback_data="lb:pages"),
    )
    return ikb


# =========================
# Message helpers
# =========================

def send_main_menu(chat_id: int, user_id: int, text: str = "منوی اصلی:"):
    bot.send_message(chat_id, text, reply_markup=main_menu_kb(user_id))


def send_settings_menu(chat_id: int, user_id: int, text: str = "تنظیمات:"):
    bot.send_message(chat_id, text, reply_markup=settings_kb())


def send_admin_menu(chat_id: int, text: str = "پنل ادمین:"):
    bot.send_message(chat_id, text, reply_markup=admin_kb())


def require_student_record(message):
    upsert_user(message)
    touch_user(message.from_user.id)


def require_not_banned(message) -> bool:
    if is_admin(message.from_user.id):
        return True
    if is_banned(message.from_user.id):
        u = get_user(message.from_user.id)
        reason = (u["ban_reason"] or "").strip() if u else ""
        txt = "⛔ شما توسط ادمین بن شده‌اید و دسترسی به ربات ندارید."
        if reason:
            txt += f"\n\nدلیل: <b>{reason}</b>"
        bot.send_message(message.chat.id, txt)
        return False
    return True


# =========================
# Flows
# =========================

def start_report_flow(message):
    set_state(message.from_user.id, "report_hours", "{}")
    bot.send_message(message.chat.id, "تعداد ساعت مطالعه امروز را بفرست. مثلا: 4.5\n\nبرای لغو: /cancel")


def start_test_flow(message):
    set_state(message.from_user.id, "test_subject", "{}")
    bot.send_message(message.chat.id, "درس/موضوع تست را بفرست. مثلا: زیست\n\nبرای لغو: /cancel")


def start_goal_flow(message):
    set_state(message.from_user.id, "goal_hours", "{}")
    bot.send_message(message.chat.id, "هدف ماهانهٔ ساعت مطالعه را بفرست. مثلا: 120\n\nبرای لغو: /cancel")


def start_reminder_time_flow(message):
    set_state(message.from_user.id, "reminder_time", "{}")
    bot.send_message(message.chat.id, "ساعت یادآوری را به فرم 24 ساعته بفرست. مثلا: 21:30\n\nبرای لغو: /cancel")


def start_group_flow(message):
    set_state(message.from_user.id, "group_name", "{}")
    bot.send_message(message.chat.id, "نام گروه/کلاس را بفرست. مثلا: پزشکی 1404\n\nبرای لغو: /cancel")


def start_broadcast_flow(message):
    set_state(message.from_user.id, "broadcast", "{}")
    bot.send_message(message.chat.id, "متن پیام همگانی را بفرست. برای لغو: /cancel")


def start_ban_flow(message):
    set_state(message.from_user.id, "ban_user_id", "{}")
    bot.send_message(message.chat.id, "آیدی عددی کاربر را بفرست. اگر می‌خواهی دلیل هم ثبت شود، بعد از آیدی دلیل را در پیام بعدی می‌پرسم.\n\nبرای لغو: /cancel")


def start_unban_flow(message):
    set_state(message.from_user.id, "unban_user_id", "{}")
    bot.send_message(message.chat.id, "آیدی عددی کاربر را برای آنبن بفرست.\n\nبرای لغو: /cancel")


def start_restore_flow(message):
    set_state(message.from_user.id, "restore_excel", "{}")
    bot.send_message(
        message.chat.id,
        "فایل اکسل خروجی همین ربات را بفرست.\n"
        "⚠️ این کار داده‌های فعلی را پاک می‌کند و اطلاعات اکسل را برمی‌گرداند.\n\n"
        "برای لغو: /cancel"
    )


def cancel_flow(user_id: int, chat_id: int):
    clear_state(user_id)
    bot.send_message(chat_id, "فرایند لغو شد.", reply_markup=main_menu_kb(user_id))


def handle_state_message(message):
    user_id = message.from_user.id
    st = get_state(user_id)
    if not st or not st["state"]:
        return False

    state = st["state"]
    text = normalize_text(message.text or "")
    if text == "/cancel":
        cancel_flow(user_id, message.chat.id)
        return True

    # ---------- report flow ----------
    if state == "report_hours":
        hours = safe_float(text, None)
        if hours is None or hours < 0:
            bot.reply_to(message, "عدد معتبر بفرست. مثلا: 3.5")
            return True
        data = {"study_hours": hours}
        set_state(user_id, "report_tests", json.dumps(data, ensure_ascii=False))
        bot.reply_to(message, "تعداد تست امروز را بفرست. اگر نداری 0 بفرست.")
        return True

    if state == "report_tests":
        tests = safe_int(text, None)
        if tests is None or tests < 0:
            bot.reply_to(message, "عدد معتبر بفرست. مثلا: 120")
            return True
        data = st["data"] or {}
        data["tests_count"] = tests
        set_state(user_id, "report_pages", json.dumps(data, ensure_ascii=False))
        bot.reply_to(message, "تعداد صفحات مطالعه را بفرست. اگر نداری 0 بفرست.")
        return True

    if state == "report_pages":
        pages = safe_int(text, None)
        if pages is None or pages < 0:
            bot.reply_to(message, "عدد معتبر بفرست. مثلا: 35")
            return True
        data = st["data"] or {}
        data["pages_count"] = pages
        set_state(user_id, "report_subjects", json.dumps(data, ensure_ascii=False))
        bot.reply_to(message, "درس‌هایی که امروز کار کردی را بنویس. مثلا: زیست، فیزیولوژی\n\nاگر نداری فقط یک خط تیره بفرست.")
        return True

    if state == "report_subjects":
        data = st["data"] or {}
        data["subjects"] = text if text != "-" else ""
        set_state(user_id, "report_notes", json.dumps(data, ensure_ascii=False))
        bot.reply_to(message, "توضیح اضافه اگر داری بفرست. اگر نداری یک خط تیره بفرست.")
        return True

    if state == "report_notes":
        data = st["data"] or {}
        data["notes"] = text if text != "-" else ""
        add_report(
            user_id=user_id,
            report_date=today_str(),
            study_hours=float(data.get("study_hours", 0)),
            tests_count=int(data.get("tests_count", 0)),
            pages_count=int(data.get("pages_count", 0)),
            subjects=data.get("subjects", ""),
            notes=data.get("notes", "")
        )
        clear_state(user_id)
        current_streak = calc_streak(user_id)
        monthly = monthly_aggregate(user_id)
        msg = (
            "✅ گزارش امروز ثبت شد.\n\n"
            f"📚 مطالعه: <b>{fmt_num(data.get('study_hours', 0))}</b> ساعت\n"
            f"📝 تست: <b>{fmt_num(data.get('tests_count', 0))}</b>\n"
            f"📖 صفحات: <b>{fmt_num(data.get('pages_count', 0))}</b>\n"
            f"📌 درس‌ها: <b>{data.get('subjects', '—') or '—'}</b>\n"
            f"💬 توضیح: <b>{data.get('notes', '—') or '—'}</b>\n\n"
            f"🔥 استریک فعلی: <b>{current_streak}</b> روز\n"
            f"📅 این ماه: <b>{fmt_num(monthly['study_hours'])}</b> ساعت / <b>{monthly['tests_count']}</b> تست"
        )
        bot.send_message(message.chat.id, msg, reply_markup=main_menu_kb(user_id))
        return True

    # ---------- test flow ----------
    if state == "test_subject":
        data = {"subject": text}
        set_state(user_id, "test_count", json.dumps(data, ensure_ascii=False))
        bot.reply_to(message, "تعداد تست را بفرست. مثلا: 250")
        return True

    if state == "test_count":
        count = safe_int(text, None)
        if count is None or count <= 0:
            bot.reply_to(message, "عدد معتبر و بزرگ‌تر از صفر بفرست.")
            return True
        data = st["data"] or {}
        subject = data.get("subject", "")
        add_test_record(user_id, subject, count)
        add_report(user_id, today_str(), 0, count, 0, subject, "ثبت رکورد تست")
        clear_state(user_id)
        bot.send_message(
            message.chat.id,
            f"✅ رکورد تست ثبت شد.\n\n📘 درس: <b>{subject}</b>\n📝 تعداد: <b>{count}</b>",
            reply_markup=main_menu_kb(user_id)
        )
        return True

    # ---------- goals flow ----------
    if state == "goal_hours":
        hours = safe_float(text, None)
        if hours is None or hours < 0:
            bot.reply_to(message, "عدد معتبر بفرست. مثلا: 120")
            return True
        data = {"monthly_goal_hours": hours}
        set_state(user_id, "goal_tests", json.dumps(data, ensure_ascii=False))
        bot.reply_to(message, "هدف ماهانهٔ تست را بفرست. مثلا: 3000")
        return True

    if state == "goal_tests":
        tests = safe_int(text, None)
        if tests is None or tests < 0:
            bot.reply_to(message, "عدد معتبر بفرست. مثلا: 3000")
            return True
        data = st["data"] or {}
        data["monthly_goal_tests"] = tests
        set_state(user_id, "goal_pages", json.dumps(data, ensure_ascii=False))
        bot.reply_to(message, "هدف ماهانهٔ صفحات را بفرست. اگر لازم نداری 0 بفرست.")
        return True

    if state == "goal_pages":
        pages = safe_int(text, None)
        if pages is None or pages < 0:
            bot.reply_to(message, "عدد معتبر بفرست. مثلا: 500")
            return True
        data = st["data"] or {}
        data["monthly_goal_pages"] = pages
        set_state(user_id, "goal_reports", json.dumps(data, ensure_ascii=False))
        bot.reply_to(message, "هدف ماهانهٔ تعداد گزارش را بفرست. مثلا: 25")
        return True

    if state == "goal_reports":
        reports = safe_int(text, None)
        if reports is None or reports < 0:
            bot.reply_to(message, "عدد معتبر بفرست. مثلا: 25")
            return True
        data = st["data"] or {}
        data["monthly_goal_reports"] = reports
        with db_lock:
            cur = conn.cursor()
            cur.execute("""
                UPDATE users
                SET monthly_goal_hours=?,
                    monthly_goal_tests=?,
                    monthly_goal_pages=?,
                    monthly_goal_reports=?
                WHERE user_id=?
            """, (
                float(data.get("monthly_goal_hours", 0)),
                int(data.get("monthly_goal_tests", 0)),
                int(data.get("monthly_goal_pages", 0)),
                int(data.get("monthly_goal_reports", 0)),
                user_id
            ))
            conn.commit()
        clear_state(user_id)
        bot.send_message(message.chat.id, "✅ اهداف ماهانه ثبت شد.", reply_markup=main_menu_kb(user_id))
        return True

    # ---------- reminder time ----------
    if state == "reminder_time":
        if not is_valid_time(text):
            bot.reply_to(message, "فرمت درست نیست. نمونه درست: 21:30")
            return True
        with db_lock:
            cur = conn.cursor()
            cur.execute("UPDATE users SET reminder_time=?, reminders_enabled=1 WHERE user_id=?", (text, user_id))
            conn.commit()
        clear_state(user_id)
        bot.send_message(message.chat.id, f"✅ ساعت یادآوری روی <b>{text}</b> تنظیم شد.", reply_markup=main_menu_kb(user_id))
        return True

    # ---------- group ----------
    if state == "group_name":
        with db_lock:
            cur = conn.cursor()
            cur.execute("UPDATE users SET group_name=? WHERE user_id=?", (text, user_id))
            conn.commit()
        clear_state(user_id)
        bot.send_message(message.chat.id, f"✅ گروه/کلاس شما روی <b>{text}</b> ثبت شد.", reply_markup=main_menu_kb(user_id))
        return True

    # ---------- broadcast ----------
    if state == "broadcast" and is_admin(user_id):
        clear_state(user_id)
        sent, failed = broadcast_to_all(text)
        bot.send_message(message.chat.id, f"✅ ارسال شد.\n\n👥 موفق: {sent}\n❌ ناموفق: {failed}", reply_markup=main_menu_kb(user_id))
        return True

    # ---------- ban flow ----------
    if state == "ban_user_id" and is_admin(user_id):
        target = safe_int(text, None)
        if target is None or target <= 0:
            bot.reply_to(message, "آیدی عددی معتبر بفرست.")
            return True
        set_state(user_id, "ban_reason", json.dumps({"target": target}, ensure_ascii=False))
        bot.reply_to(message, "حالا دلیل بن را بفرست. اگر نمی‌خواهی، یک خط تیره بفرست.")
        return True

    if state == "ban_reason" and is_admin(user_id):
        data = st["data"] or {}
        target = int(data.get("target", 0))
        if target <= 0:
            clear_state(user_id)
            bot.reply_to(message, "خطا در آیدی هدف.")
            return True
        reason = text if text != "-" else ""
        set_user_ban(target, 1, reason=reason, banned_by=user_id)
        clear_state(user_id)
        bot.send_message(message.chat.id, f"✅ کاربر <b>{target}</b> بن شد.", reply_markup=admin_kb())
        try:
            bot.send_message(target, "⛔ شما توسط ادمین بن شده‌اید و دسترسی به ربات ندارید.")
        except Exception:
            pass
        return True

    if state == "unban_user_id" and is_admin(user_id):
        target = safe_int(text, None)
        if target is None or target <= 0:
            bot.reply_to(message, "آیدی عددی معتبر بفرست.")
            return True
        set_user_ban(target, 0, reason="", banned_by=None)
        clear_state(user_id)
        bot.send_message(message.chat.id, f"✅ کاربر <b>{target}</b> آنبن شد.", reply_markup=admin_kb())
        try:
            bot.send_message(target, "✅ بن شما برداشته شد و دوباره می‌توانید از ربات استفاده کنید.")
        except Exception:
            pass
        return True

    # ---------- restore ----------
    if state == "restore_excel" and is_admin(user_id):
        bot.reply_to(message, "حالا فایل اکسل خروجی ربات را به صورت document بفرست.")
        return True

    # ---------- fallback ----------
    return False


# =========================
# Commands
# =========================

@bot.message_handler(commands=["start"])
def cmd_start(message):
    require_student_record(message)
    if not require_not_banned(message):
        return
    u = get_user(message.from_user.id)
    greeting = (
        f"سلام {message.from_user.first_name or ''} 👋\n\n"
        "این ربات برای ثبت گزارشکار روزانه، آمار، رتبه‌بندی و پیگیری مطالعه ساخته شده.\n"
        "از منوی زیر وارد شو."
    )
    if u and u["group_name"]:
        greeting += f"\n\n👥 گروه شما: <b>{u['group_name']}</b>"
    send_main_menu(message.chat.id, message.from_user.id, greeting)


@bot.message_handler(commands=["help"])
def cmd_help(message):
    require_student_record(message)
    if not require_not_banned(message):
        return
    text = (
        "راهنما:\n\n"
        "📚 ثبت گزارش امروز: گزارش مطالعه، تست، صفحات و توضیح.\n"
        "📊 آمار من: جمع امروز/هفته/ماه و اهداف.\n"
        "🏆 رتبه‌بندی: ساعت، تست، استریک، صفحات.\n"
        "🎯 اهداف ماهانه: تعیین هدف مطالعه و تست.\n"
        "🔥 استریک: تعداد روزهای متوالی ثبت گزارش.\n"
        "📝 ثبت رکورد تست: ثبت رکورد تست آموزشی.\n"
        "⚙️ تنظیمات: یادآوری، گروه، هدف.\n\n"
        "برای لغو هر فرایند: /cancel"
    )
    bot.send_message(message.chat.id, text, reply_markup=main_menu_kb(message.from_user.id))


@bot.message_handler(commands=["cancel"])
def cmd_cancel(message):
    clear_state(message.from_user.id)
    bot.send_message(message.chat.id, "لغو شد.", reply_markup=main_menu_kb(message.from_user.id))


@bot.message_handler(commands=["admin"])
def cmd_admin(message):
    require_student_record(message)
    if not is_admin(message.from_user.id):
        bot.send_message(message.chat.id, "دسترسی ادمین نداری.", reply_markup=main_menu_kb(message.from_user.id))
        return
    send_admin_menu(message.chat.id)


@bot.message_handler(commands=["stats"])
def cmd_stats(message):
    require_student_record(message)
    if not require_not_banned(message):
        return
    show_my_stats(message)


@bot.message_handler(commands=["streak"])
def cmd_streak(message):
    require_student_record(message)
    if not require_not_banned(message):
        return
    show_streak(message)


@bot.message_handler(commands=["goals"])
def cmd_goals(message):
    require_student_record(message)
    if not require_not_banned(message):
        return
    show_goals(message)


@bot.message_handler(commands=["reports"])
def cmd_reports(message):
    require_student_record(message)
    if not require_not_banned(message):
        return
    show_last_reports(message)


@bot.message_handler(commands=["leaderboard"])
def cmd_leaderboard(message):
    require_student_record(message)
    if not require_not_banned(message):
        return
    bot.send_message(message.chat.id, "رتبه‌بندی را انتخاب کن:", reply_markup=leaderboard_inline())


# =========================
# Handlers
# =========================

@bot.message_handler(content_types=["document"])
def on_document(message):
    require_student_record(message)
    if not is_admin(message.from_user.id):
        bot.reply_to(message, "این بخش فقط برای ادمین است.")
        return

    st = get_state(message.from_user.id)
    if not st or st["state"] != "restore_excel":
        bot.reply_to(message, "این فایل در این مرحله استفاده نمی‌شود.")
        return

    doc = message.document
    file_name = (doc.file_name or "").lower()
    if not file_name.endswith((".xlsx", ".xlsm")):
        bot.reply_to(message, "فقط فایل اکسل .xlsx یا .xlsm بفرست.")
        return

    if load_workbook is None:
        bot.reply_to(message, "openpyxl نصب نیست.")
        return

    try:
        file_info = bot.get_file(doc.file_id)
        downloaded = bot.download_file(file_info.file_path)
        temp_name = f"restore_{message.from_user.id}_{int(datetime.now().timestamp())}.xlsx"
        with open(temp_name, "wb") as f:
            f.write(downloaded)

        wipe_and_restore_from_excel(temp_name)
        clear_state(message.from_user.id)
        bot.send_message(message.chat.id, "✅ بازیابی اطلاعات با موفقیت انجام شد.", reply_markup=admin_kb())
        try:
            os.remove(temp_name)
        except Exception:
            pass
    except Exception as e:
        clear_state(message.from_user.id)
        bot.send_message(message.chat.id, f"❌ خطا در بازیابی: {e}", reply_markup=admin_kb())


@bot.message_handler(content_types=["text"])
def on_text(message):
    require_student_record(message)

    # allow admin to see menus even if banned
    if not is_admin(message.from_user.id) and not require_not_banned(message):
        return

    handled = handle_state_message(message)
    if handled:
        return

    text = normalize_text(message.text)

    if text == "📚 ثبت گزارش امروز":
        start_report_flow(message); return
    if text == "📊 آمار من":
        show_my_stats(message); return
    if text == "🏆 رتبه‌بندی":
        bot.send_message(message.chat.id, "رتبه‌بندی را انتخاب کن:", reply_markup=leaderboard_inline()); return
    if text == "🎯 اهداف ماهانه":
        show_goals(message); return
    if text == "🔥 استریک":
        show_streak(message); return
    if text == "📝 ثبت رکورد تست":
        start_test_flow(message); return
    if text == "📅 گزارش‌های قبلی":
        show_last_reports(message); return
    if text == "⚙️ تنظیمات":
        send_settings_menu(message.chat.id, message.from_user.id); return
    if text == "❓ راهنما":
        cmd_help(message); return
    if text == "↩️ بازگشت":
        send_main_menu(message.chat.id, message.from_user.id, "بازگشت به منوی اصلی:"); return
    if text == "⏰ تنظیم ساعت یادآوری":
        start_reminder_time_flow(message); return
    if text == "🔔 روشن/خاموش یادآوری":
        toggle_reminders(message); return
    if text == "👥 تنظیم گروه":
        start_group_flow(message); return
    if text == "🎯 تنظیم هدف ماهانه":
        start_goal_flow(message); return
    if text == "🛠 پنل ادمین":
        if is_admin(message.from_user.id):
            send_admin_menu(message.chat.id)
        else:
            bot.send_message(message.chat.id, "دسترسی ادمین نداری.")
        return

    if not is_admin(message.from_user.id):
        bot.send_message(message.chat.id, "دستور را از منو انتخاب کن یا /help را بزن.", reply_markup=main_menu_kb(message.from_user.id))
        return

    # admin actions
    if text == "📣 ارسال پیام همگانی":
        start_broadcast_flow(message); return
    if text == "📤 خروجی اکسل":
        export_excel(message); return
    if text == "🔄 بازیابی اطلاعات":
        start_restore_flow(message); return
    if text == "👥 لیست کاربران":
        show_users_list(message); return
    if text == "📊 آمار کل":
        show_global_stats(message); return
    if text == "🚫 بن کاربر":
        start_ban_flow(message); return
    if text == "✅ آنبن کاربر":
        start_unban_flow(message); return

    bot.send_message(message.chat.id, "دستور ناشناخته است.", reply_markup=admin_kb())


@bot.message_handler(content_types=["photo", "audio", "video", "voice", "sticker"])
def non_text(message):
    bot.reply_to(message, "لطفاً از متن استفاده کن.")


@bot.callback_query_handler(func=lambda call: call.data.startswith("lb:"))
def cb_leaderboard(call):
    kind = call.data.split(":")[1]
    txt = leaderboard_text(kind)
    bot.answer_callback_query(call.id)
    bot.send_message(call.message.chat.id, txt, reply_markup=main_menu_kb(call.from_user.id))


# =========================
# Views
# =========================

def show_my_stats(message):
    uid = message.from_user.id
    u = get_user(uid)
    today_ag = period_aggregate(uid, *parse_days_range("today"))
    week_ag = period_aggregate(uid, *parse_days_range("week"))
    month_ag = monthly_aggregate(uid)

    gh = float(u["monthly_goal_hours"] or 0)
    gt = int(u["monthly_goal_tests"] or 0)
    gp = int(u["monthly_goal_pages"] or 0)
    gr = int(u["monthly_goal_reports"] or 0)

    month_hours = float(month_ag["study_hours"] or 0)
    month_tests = int(month_ag["tests_count"] or 0)
    month_pages = int(month_ag["pages_count"] or 0)
    month_reports = int(month_ag["reports_count"] or 0)

    goal_lines = []
    if gh > 0:
        goal_lines.append(f"ساعت: {month_hours:.1f}/{gh:.1f} ({min(100, month_hours/gh*100):.0f}%) {progress_bar(month_hours/gh*100)}")
    if gt > 0:
        goal_lines.append(f"تست: {month_tests}/{gt} ({min(100, month_tests/gt*100):.0f}%) {progress_bar(month_tests/gt*100)}")
    if gp > 0:
        goal_lines.append(f"صفحات: {month_pages}/{gp} ({min(100, month_pages/gp*100):.0f}%) {progress_bar(month_pages/gp*100)}")
    if gr > 0:
        goal_lines.append(f"گزارش: {month_reports}/{gr} ({min(100, month_reports/gr*100):.0f}%) {progress_bar(month_reports/gr*100)}")

    text = (
        "📊 آمار شما\n\n"
        f"امروز:\n"
        f"📚 {fmt_num(today_ag['study_hours'])} ساعت | 📝 {today_ag['tests_count']} تست | 📖 {today_ag['pages_count']} صفحه | 🧾 {today_ag['reports_count']} گزارش\n\n"
        f"این هفته:\n"
        f"📚 {fmt_num(week_ag['study_hours'])} ساعت | 📝 {week_ag['tests_count']} تست | 📖 {week_ag['pages_count']} صفحه | 🧾 {week_ag['reports_count']} گزارش\n\n"
        f"این ماه:\n"
        f"📚 {fmt_num(month_hours)} ساعت | 📝 {month_tests} تست | 📖 {month_pages} صفحه | 🧾 {month_reports} گزارش\n\n"
        f"🔥 استریک فعلی: {calc_streak(uid)} روز\n"
        f"🏅 رکورد استریک: {best_streak(uid)} روز\n"
    )
    if goal_lines:
        text += "\n🎯 پیشرفت اهداف ماهانه:\n" + "\n".join(goal_lines)
    bot.send_message(message.chat.id, text, reply_markup=main_menu_kb(uid))


def show_goals(message):
    u = get_user(message.from_user.id)
    text = (
        "🎯 اهداف ماهانه شما\n\n"
        f"📚 ساعت: <b>{fmt_num(u['monthly_goal_hours'] or 0)}</b>\n"
        f"📝 تست: <b>{u['monthly_goal_tests'] or 0}</b>\n"
        f"📖 صفحات: <b>{u['monthly_goal_pages'] or 0}</b>\n"
        f"🧾 گزارش: <b>{u['monthly_goal_reports'] or 0}</b>\n\n"
        "برای تغییر از تنظیمات استفاده کن."
    )
    bot.send_message(message.chat.id, text, reply_markup=main_menu_kb(message.from_user.id))


def show_streak(message):
    uid = message.from_user.id
    cur_streak = calc_streak(uid)
    best = best_streak(uid)
    text = (
        "🔥 استریک\n\n"
        f"استریک فعلی: <b>{cur_streak}</b> روز\n"
        f"بهترین رکورد: <b>{best}</b> روز\n\n"
        "هر روز گزارش ثبت کنی، استریکت ادامه پیدا می‌کند."
    )
    bot.send_message(message.chat.id, text, reply_markup=main_menu_kb(uid))


def show_last_reports(message):
    rows = user_last_reports(message.from_user.id, 10)
    if not rows:
        bot.send_message(message.chat.id, "هنوز گزارشی ثبت نشده.", reply_markup=main_menu_kb(message.from_user.id))
        return
    parts = ["📅 10 گزارش آخر شما:\n"]
    for i, r in enumerate(rows, 1):
        parts.append(
            f"{i}) {r['report_date']} | 📚 {fmt_num(r['study_hours'])}h | 📝 {r['tests_count']} | 📖 {r['pages_count']} | "
            f"درس: {r['subjects'] or '—'}"
            + (f"\n   💬 {r['notes']}" if r["notes"] else "")
        )
    bot.send_message(message.chat.id, "\n\n".join(parts), reply_markup=main_menu_kb(message.from_user.id))


def toggle_reminders(message):
    uid = message.from_user.id
    u = get_user(uid)
    enabled = int(u["reminders_enabled"] or 0)
    new_val = 0 if enabled else 1
    with db_lock:
        cur = conn.cursor()
        cur.execute("UPDATE users SET reminders_enabled=? WHERE user_id=?", (new_val, uid))
        conn.commit()
    status = "روشن" if new_val else "خاموش"
    bot.send_message(message.chat.id, f"✅ یادآوری‌ها {status} شد.", reply_markup=main_menu_kb(uid))


def leaderboard_text(kind: str):
    if kind == "hours":
        rows = leaderboard_by_sum("study_hours", 50, "month")
        title = "🏆 رتبه‌بندی ماهانه بر اساس ساعت مطالعه"
        formatter = lambda r: f"📚 {fmt_num(r['total'])} ساعت"
    elif kind == "tests":
        rows = leaderboard_by_sum("tests_count", 50, "month")
        title = "🏆 رتبه‌بندی ماهانه بر اساس تست"
        formatter = lambda r: f"📝 {int(r['total'])} تست"
    elif kind == "pages":
        rows = leaderboard_by_sum("pages_count", 50, "month")
        title = "🏆 رتبه‌بندی ماهانه بر اساس صفحات"
        formatter = lambda r: f"📖 {int(r['total'])} صفحه"
    else:
        rows = leaderboard_streak(50)
        title = "🔥 رتبه‌بندی بر اساس استریک"
        formatter = lambda item: f"🔥 {item[1]} روز"

    text_lines = [title, ""]
    if not rows:
        text_lines.append("فعلاً داده‌ای وجود ندارد.")
        return "\n".join(text_lines)

    for idx, row in enumerate(rows, 1):
        if kind == "streak":
            user_row, total = row
            text_lines.append(f"{idx}) {user_display_name(user_row)} — {formatter((user_row, total))}")
        else:
            text_lines.append(f"{idx}) {user_display_name(row)} — {formatter(row)}")
    return "\n".join(text_lines)


# =========================
# Admin tools
# =========================

def show_users_list(message):
    with db_lock:
        cur = conn.cursor()
        cur.execute("""
            SELECT user_id, first_name, username, group_name, created_at, last_seen, reminders_enabled, is_banned
            FROM users
            ORDER BY created_at DESC
            LIMIT 50
        """)
        rows = cur.fetchall()
    if not rows:
        bot.send_message(message.chat.id, "هیچ کاربری ثبت نشده.")
        return
    lines = ["👥 کاربران اخیر:\n"]
    for r in rows:
        lines.append(
            f"• {user_display_name(r)} | گروه: {r['group_name'] or '—'} | "
            f"یادآوری: {'روشن' if r['reminders_enabled'] else 'خاموش'} | "
            f"وضعیت: {'بن' if r['is_banned'] else 'عادی'}"
        )
    bot.send_message(message.chat.id, "\n".join(lines))


def show_global_stats(message):
    with db_lock:
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) AS c FROM users")
        users_count = cur.fetchone()["c"]
        cur.execute("SELECT COUNT(*) AS c FROM reports")
        reports_count = cur.fetchone()["c"]
        cur.execute("SELECT COUNT(*) AS c FROM test_records")
        test_count = cur.fetchone()["c"]
        cur.execute("SELECT COALESCE(SUM(study_hours),0) AS s, COALESCE(SUM(tests_count),0) AS t, COALESCE(SUM(pages_count),0) AS p FROM reports")
        totals = cur.fetchone()

    text = (
        "📊 آمار کل ربات\n\n"
        f"👥 کاربران: {users_count}\n"
        f"🧾 گزارش‌ها: {reports_count}\n"
        f"📝 رکوردهای تست: {test_count}\n\n"
        f"📚 مجموع ساعت: {fmt_num(totals['s'])}\n"
        f"📝 مجموع تست: {totals['t']}\n"
        f"📖 مجموع صفحات: {totals['p']}"
    )
    bot.send_message(message.chat.id, text)


def export_excel(message):
    if Workbook is None:
        bot.send_message(message.chat.id, "openpyxl نصب نیست. برای خروجی اکسل: pip install openpyxl")
        return

    file_name = f"study_bot_export_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
    wb = Workbook()

    ws = wb.active
    ws.title = "users"
    ws.append(["user_id", "username", "first_name", "last_name", "role", "group_name", "created_at", "last_seen",
               "reminder_time", "reminders_enabled", "monthly_goal_hours", "monthly_goal_tests",
               "monthly_goal_pages", "monthly_goal_reports", "last_reminder_date",
               "is_banned", "ban_reason", "banned_at", "banned_by"])
    with db_lock:
        cur = conn.cursor()
        cur.execute("SELECT * FROM users ORDER BY created_at DESC")
        for r in cur.fetchall():
            ws.append([
                r["user_id"], r["username"], r["first_name"], r["last_name"], r["role"], r["group_name"],
                r["created_at"], r["last_seen"], r["reminder_time"], r["reminders_enabled"],
                r["monthly_goal_hours"], r["monthly_goal_tests"], r["monthly_goal_pages"], r["monthly_goal_reports"],
                r["last_reminder_date"], r["is_banned"], r["ban_reason"], r["banned_at"], r["banned_by"]
            ])

    ws2 = wb.create_sheet("reports")
    ws2.append(["id", "user_id", "report_date", "study_hours", "tests_count", "pages_count", "subjects", "notes", "created_at"])
    with db_lock:
        cur = conn.cursor()
        cur.execute("SELECT * FROM reports ORDER BY id DESC")
        for r in cur.fetchall():
            ws2.append([r[k] for k in ["id", "user_id", "report_date", "study_hours", "tests_count", "pages_count", "subjects", "notes", "created_at"]])

    ws3 = wb.create_sheet("test_records")
    ws3.append(["id", "user_id", "subject", "count", "created_at"])
    with db_lock:
        cur = conn.cursor()
        cur.execute("SELECT * FROM test_records ORDER BY id DESC")
        for r in cur.fetchall():
            ws3.append([r[k] for k in ["id", "user_id", "subject", "count", "created_at"]])

    wb.save(file_name)
    with open(file_name, "rb") as f:
        bot.send_document(message.chat.id, f, caption="📤 خروجی اکسل")
    try:
        os.remove(file_name)
    except Exception:
        pass


def broadcast_to_all(text: str):
    with db_lock:
        cur = conn.cursor()
        cur.execute("SELECT user_id FROM users WHERE is_banned=0 OR is_banned IS NULL")
        user_ids = [r["user_id"] for r in cur.fetchall()]
    sent = failed = 0
    for uid in user_ids:
        try:
            bot.send_message(uid, text)
            sent += 1
        except Exception:
            failed += 1
        time_module.sleep(0.03)
    return sent, failed


# =========================
# Leaderboard helpers
# =========================

@bot.callback_query_handler(func=lambda call: call.data.startswith("lb:"))
def cb_leaderboard(call):
    kind = call.data.split(":")[1]
    txt = leaderboard_text(kind)
    bot.answer_callback_query(call.id)
    bot.send_message(call.message.chat.id, txt, reply_markup=main_menu_kb(call.from_user.id))


# =========================
# Reminder worker
# =========================

def reminder_worker():
    while True:
        try:
            current = now()
            today = current.date().isoformat()
            hhmm = current.strftime("%H:%M")

            with db_lock:
                cur = conn.cursor()
                cur.execute("""
                    SELECT user_id, reminder_time, reminders_enabled, last_reminder_date
                    FROM users
                    WHERE reminders_enabled=1 AND (is_banned=0 OR is_banned IS NULL)
                """)
                users = cur.fetchall()

            for u in users:
                if not u["reminder_time"]:
                    continue
                if u["last_reminder_date"] == today:
                    continue
                if hhmm >= u["reminder_time"]:
                    try:
                        bot.send_message(
                            u["user_id"],
                            "⏰ یادآوری ثبت گزارش:\n\nامروز گزارشت را ثبت کن تا استریکت حفظ شود.",
                            reply_markup=main_menu_kb(u["user_id"])
                        )
                        with db_lock:
                            cur = conn.cursor()
                            cur.execute("UPDATE users SET last_reminder_date=? WHERE user_id=?", (today, u["user_id"]))
                            conn.commit()
                    except Exception:
                        pass
            time_module.sleep(60)
        except Exception:
            time_module.sleep(60)


# =========================
# Start
# =========================

@app.route("/")
def home():
    return "Study Report Bot Running", 200


def polling():
    bot.infinity_polling(timeout=60, long_polling_timeout=60, skip_pending=True)


if __name__ == "__main__":
    threading.Thread(target=reminder_worker, daemon=True).start()
    threading.Thread(target=polling, daemon=True).start()
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)
