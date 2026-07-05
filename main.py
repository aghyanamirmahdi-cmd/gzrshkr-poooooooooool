# -*- coding: utf-8 -*-
"""
Telegram Daily Study Report Bot (v4)

Changes in this version vs v3:
1. Quiz question bank management opened up to quiz admins (not just the main
   bot admin):
   - /addquiz (private chat with the bot) starts a wizard that accepts either
     a JSON file OR raw JSON text pasted directly in the chat. A copy-paste
     template is always shown first.
   - /quizlist shows the question bank: quiz admins only see/manage questions
     they personally added; the main admin sees everything (with the name of
     whoever added each one).
   - /delquiz lets you delete a question by id, but only if you added it
     yourself (main admin can delete anything).
   - Bulk add works the same way for both the file and the text path (just
     send a JSON array with multiple question objects).
   - Quiz admins can use these commands even if they are not on the general
     "allowed users" list, since this is scoped strictly to the quiz bank.
2. Minor cleanup: de-duplicated the quiz-question-insert logic into one
   helper (`add_quiz_items_from_data`) used by both the file-upload and the
   text-upload paths, fixed a bug where a correct-answer index of 0 could be
   silently ignored (truthy-check bug), and merged a couple of duplicate
   per-user DB lookups in the quiz-session start message.
"""

import random
import os
import json
import sqlite3
import threading
import time as time_module
from datetime import datetime, date, timedelta
from zoneinfo import ZoneInfo
from typing import Any, Dict, List, Optional, Tuple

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

ADMIN_IDS = {int(x.strip()) for x in os.getenv("ADMIN_IDS", "").split(",") if x.strip().isdigit()}

# وقت ایران (تهران) - همه محاسبات تاریخ/ساعت بر این اساسه
TZ = ZoneInfo("Asia/Tehran")

DB_PATH = os.getenv("DB_PATH", "study_reports.db")

DEFAULT_REQUIRED_CHANNEL = os.getenv("REQUIRED_CHANNEL", "").strip()
DEFAULT_REQUIRED_CHANNEL_LINK = os.getenv("REQUIRED_CHANNEL_LINK", "").strip()
DEFAULT_AUTO_BAN_DAYS = int(os.getenv("AUTO_BAN_DAYS", "7") or "7")

bot = telebot.TeleBot(BOT_TOKEN, parse_mode="HTML")
app = Flask(__name__)

db_lock = threading.Lock()
conn = sqlite3.connect(DB_PATH, check_same_thread=False)
conn.row_factory = sqlite3.Row
PUNISHMENT_CHANNEL = os.getenv("PUNISHMENT_CHANNEL", "").strip()
PUNISHMENT_CHANNEL_LINK = os.getenv("PUNISHMENT_CHANNEL_LINK", "").strip()

QUIZ_ADMIN_SET_PHRASE = "تنظیم دکتر ناسا"
QUIZ_PAGE_SIZE = 8
BANNED_PAGE_SIZE = 8

# =========================
# Scold Messages - سبک ناز و قهر (هوشمند)
# =========================

SCOLD_MESSAGES = [
    "😔 <a href='tg://user?id={user_id}'>{name}</a> جونم... امروزم گزارش ندادی؟ منو ول کردی دیگه؟",
    "💔 <a href='tg://user?id={user_id}'>{name}</a>، دلم گرفت... چرا امروز درس نخوندی؟",
    "🙁 <a href='tg://user?id={user_id}'>{name}</a>، من که منتظر گزارشت بودم... تو کجایی؟",
    "😤 <a href='tg://user?id={user_id}'>{name}</a>، قهر کردم ها! اگه امروز گزارش ندی دیگه باهات حرف نمی‌زنم!",
    "🥺 <a href='tg://user?id={user_id}'>{name}</a>، امروزم منو تنها گذاشتی... حداقل یه گزارش بده دلم خوش شه.",
    "🌙 <a href='tg://user?id={user_id}'>{name}</a>، شب شد و هنوز ازت خبری نیست. منو ناراحت کردی...",
    "😠💕 <a href='tg://user?id={user_id}'>{name}</a>، قهرم ولی دوست دارم! بیا گزارش بده آشتی کنیم.",
    "📉 <a href='tg://user?id={user_id}'>{name}</a>، استریکت داره می‌میره... منم دارم غمگین می‌شم، بجنب!",
    "😔 <a href='tg://user?id={user_id}'>{name}</a>، امروز انتظار داشتم ازت خبر بشنوم... چرا ساکتی؟",
    "🫂 <a href='tg://user?id={user_id}'>{name}</a>، اگه درس نخوندی بگو چرا، ولی گزارش بده که نگرانت نشم...",
    "😒 <a href='tg://user?id={user_id}'>{name}</a>، بازم تنبلی؟ من دیگه بهت اعتماد نمی‌کنم مگه اینکه امروز جبران کنی!",
    "💤 <a href='tg://user?id={user_id}'>{name}</a>، خوابیدی یا درس نخوندی؟ من تا صبح منتظر گزارشتم...",
    "🥹 <a href='tg://user?id={user_id}'>{name}</a>، دلم گرفت ازت... بیا گزارش بده تا آشتی کنیم.",
]

def get_random_scold(user_id: int, name: str, missed_days: int = 1) -> str:
    """پیام دعوای هوشمند با ناز و قهر"""
    msg = random.choice(SCOLD_MESSAGES)

    if missed_days >= 3:
        msg = "💢 " + msg + "\n\nاین چندمین روزته که گزارش ندادی! داره خیلی بد می‌شه..."
    elif missed_days == 2:
        msg += "\n\nدیروزم نیومدی، امروز دیگه واقعاً ناراحتم..."

    extra_naz = [
        "\n\nلطفاً دیگه اینکارو نکن...",
        "\n\nمن که خیلی دوست دارم پیشرفت کنی 🥺",
        "\n\nقهر کردم ولی بازم مراقبتم ❤️",
        "\n\nبرو درس بخون بعد بیا پیشم گزارش بده",
        "\n\nاگه امروز جبران کنی، فردا بیشتر نازت می‌کنم 😉",
    ]
    if random.random() < 0.75:
        msg += random.choice(extra_naz)

    return msg.format(user_id=user_id, name=name)


# =========================
# DB helpers
# =========================

def db_exec(sql: str, params: tuple = (), fetchone: bool = False, fetchall: bool = False):
    with db_lock:
        cur = conn.cursor()
        cur.execute(sql, params)
        if fetchone:
            return cur.fetchone()
        if fetchall:
            return cur.fetchall()
        conn.commit()
        return None


def table_columns(table_name: str) -> set:
    rows = db_exec(f"PRAGMA table_info({table_name})", fetchall=True) or []
    return {r["name"] for r in rows}


def ensure_column(table_name: str, col_def: str, col_name: str):
    if col_name not in table_columns(table_name):
        db_exec(f"ALTER TABLE {table_name} ADD COLUMN {col_def}")


def init_db():
    db_exec("""
    CREATE TABLE IF NOT EXISTS users (
        user_id INTEGER PRIMARY KEY,
        username TEXT DEFAULT '',
        first_name TEXT DEFAULT '',
        last_name TEXT DEFAULT '',
        role TEXT DEFAULT 'student',
        group_name TEXT DEFAULT '',
        created_at TEXT DEFAULT '',
        last_seen TEXT DEFAULT '',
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
        banned_by INTEGER DEFAULT NULL,
        banned_until TEXT DEFAULT '',
        auto_ban_hits INTEGER DEFAULT 0
    )
    """)
    db_exec("""
    CREATE TABLE IF NOT EXISTS reports (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        report_date TEXT NOT NULL,
        study_hours REAL DEFAULT 0,
        tests_count INTEGER DEFAULT 0,
        pages_count INTEGER DEFAULT 0,
        subjects TEXT DEFAULT '',
        notes TEXT DEFAULT '',
        created_at TEXT DEFAULT '',
        updated_at TEXT DEFAULT '',
        edited_by INTEGER DEFAULT NULL,
        edit_count INTEGER DEFAULT 0,
        UNIQUE(user_id, report_date),
        FOREIGN KEY(user_id) REFERENCES users(user_id)
    )
    """)
    db_exec("""
    CREATE TABLE IF NOT EXISTS test_records (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        subject TEXT DEFAULT '',
        count INTEGER DEFAULT 0,
        created_at TEXT DEFAULT '',
        FOREIGN KEY(user_id) REFERENCES users(user_id)
    )
    """)
    db_exec("""
    CREATE TABLE IF NOT EXISTS user_state (
        user_id INTEGER PRIMARY KEY,
        state TEXT DEFAULT '',
        data_json TEXT DEFAULT '{}',
        updated_at TEXT DEFAULT ''
    )
    """)
    db_exec("""
    CREATE TABLE IF NOT EXISTS allowed_users (
        user_id INTEGER PRIMARY KEY,
        added_by INTEGER DEFAULT NULL,
        added_at TEXT DEFAULT ''
    )
    """)
    db_exec("""
    CREATE TABLE IF NOT EXISTS settings (
        key TEXT PRIMARY KEY,
        value TEXT DEFAULT ''
    )
    """)
    db_exec("""
    CREATE TABLE IF NOT EXISTS audit_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        actor_user_id INTEGER DEFAULT NULL,
        action TEXT DEFAULT '',
        target_user_id INTEGER DEFAULT NULL,
        detail TEXT DEFAULT '',
        created_at TEXT DEFAULT ''
    )
    """)
    # گروه‌هایی که بات توشونه (فقط برای شناسایی گروه، دیگه قفل/باز نداره)
    db_exec("""
    CREATE TABLE IF NOT EXISTS managed_groups (
        chat_id INTEGER PRIMARY KEY,
        chat_title TEXT DEFAULT '',
        added_by INTEGER DEFAULT NULL,
        added_at TEXT DEFAULT ''
    )
    """)

    # ====================== QUIZ SYSTEM ======================
    db_exec("""
    CREATE TABLE IF NOT EXISTS quizzes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        question TEXT NOT NULL,
        options TEXT NOT NULL,
        correct_index INTEGER NOT NULL,
        explanation TEXT DEFAULT '',
        added_by INTEGER DEFAULT NULL,
        added_at TEXT DEFAULT ''
    )
    """)

    db_exec("""
    CREATE TABLE IF NOT EXISTS group_members (
        chat_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        first_name TEXT DEFAULT '',
        username TEXT DEFAULT '',
        last_seen TEXT DEFAULT '',
        PRIMARY KEY (chat_id, user_id)
    )
    """)

    # کسانی که اجازه اجرای دستورات کوییز رو دارن (غیر از ادمین اصلی)
    db_exec("""
    CREATE TABLE IF NOT EXISTS quiz_admins (
        chat_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        added_by INTEGER DEFAULT NULL,
        added_at TEXT DEFAULT '',
        PRIMARY KEY (chat_id, user_id)
    )
    """)

    db_exec("""
    CREATE TABLE IF NOT EXISTS quiz_sessions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        chat_id INTEGER NOT NULL,
        created_by INTEGER,
        total_rounds INTEGER NOT NULL,
        current_round INTEGER DEFAULT 0,
        status TEXT DEFAULT 'active',
        created_at TEXT DEFAULT ''
    )
    """)

    db_exec("""
    CREATE TABLE IF NOT EXISTS quiz_session_users (
        session_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        first_name TEXT DEFAULT '',
        username TEXT DEFAULT '',
        PRIMARY KEY (session_id, user_id)
    )
    """)

    db_exec("""
    CREATE TABLE IF NOT EXISTS quiz_round_assignments (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        session_id INTEGER NOT NULL,
        round_num INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        question_id INTEGER NOT NULL,
        chat_id INTEGER,
        message_id INTEGER,
        answered INTEGER DEFAULT 0,
        chosen_index INTEGER,
        correct INTEGER,
        answered_at TEXT DEFAULT ''
    )
    """)

    db_exec("""
    CREATE TABLE IF NOT EXISTS user_quiz_history (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        session_id INTEGER,
        chat_id INTEGER,
        correct_count INTEGER DEFAULT 0,
        wrong_count INTEGER DEFAULT 0,
        total INTEGER DEFAULT 0,
        created_at TEXT DEFAULT ''
    )
    """)

    # Backward-compatible columns
    ensure_column("users", "banned_until TEXT DEFAULT ''", "banned_until")
    ensure_column("users", "auto_ban_hits INTEGER DEFAULT 0", "auto_ban_hits")
    ensure_column("reports", "updated_at TEXT DEFAULT ''", "updated_at")
    ensure_column("reports", "edited_by INTEGER DEFAULT NULL", "edited_by")
    ensure_column("reports", "edit_count INTEGER DEFAULT 0", "edit_count")

    ensure_column("users", "grace_until TEXT DEFAULT ''", "grace_until")
    ensure_column("users", "extra_required_channel TEXT DEFAULT ''", "extra_required_channel")
    ensure_column("users", "unban_count INTEGER DEFAULT 0", "unban_count")

    # Defaults
    _set_setting_if_missing("required_channel_id", DEFAULT_REQUIRED_CHANNEL)
    _set_setting_if_missing("required_channel_link", DEFAULT_REQUIRED_CHANNEL_LINK)
    _set_setting_if_missing("auto_ban_days", str(DEFAULT_AUTO_BAN_DAYS))
    _set_setting_if_missing("daily_lb_sent_date", "")
    _set_setting_if_missing("last_backup_time", "")
    _set_setting_if_missing("last_scold_date", "")
    _set_setting_if_missing("punishment_channel_id", "")
    _set_setting_if_missing("punishment_channel_link", "")
    _set_setting_if_missing("autoban_enabled", "1")


def _set_setting_if_missing(key: str, value: str):
    row = db_exec("SELECT value FROM settings WHERE key=?", (key,), fetchone=True)
    if not row:
        db_exec("INSERT INTO settings (key, value) VALUES (?, ?)", (key, value))


def send_nightly_scold():
    """هر شب دعوای ناز و قهر برای کسانی که گزارش نداده‌اند"""
    today_date = today_str()

    groups = get_all_managed_groups()
    if not groups:
        return

    missed_users = db_exec("""
        SELECT u.user_id, u.first_name, u.username
        FROM users u
        LEFT JOIN reports r ON u.user_id = r.user_id AND r.report_date = ?
        WHERE r.user_id IS NULL
          AND u.is_banned = 0
          AND u.role = 'student'
    """, (today_date,), fetchall=True) or []

    if not missed_users:
        return

    for group in groups:
        chat_id = int(group["chat_id"])
        messages = []
        for user in missed_users:
            uid = int(user["user_id"])
            name = (user["first_name"] or user["username"] or f"User{uid}").strip()
            scold = get_random_scold(uid, name, 1)
            messages.append(scold)

        if messages:
            try:
                full_message = "🌙 <b>پیام شبانه ربات</b> (ناز و قهر)\n\n" + "\n\n".join(messages)
                bot.send_message(chat_id, full_message, parse_mode="HTML", disable_notification=True)
            except Exception as e:
                print(f"خطا در ارسال دعوا به گروه {chat_id}: {e}")


# =========================
# Time / formatting
# =========================

def now() -> datetime:
    return datetime.now(TZ)

def today() -> date:
    return now().date()

def today_str() -> str:
    return today().isoformat()

def dt_str(dt: Optional[datetime] = None) -> str:
    return (dt or now()).strftime("%Y-%m-%d %H:%M:%S")

def safe_int(v: Any, default: Optional[int] = 0) -> Optional[int]:
    try:
        if v is None:
            return default
        return int(float(str(v).strip().replace(",", ".")))
    except Exception:
        return default

def safe_float(v: Any, default: Optional[float] = 0.0) -> Optional[float]:
    try:
        if v is None:
            return default
        return float(str(v).strip().replace(",", "."))
    except Exception:
        return default

def normalize_text(text: str) -> str:
    return (text or "").strip()

def fmt_num(x: Any) -> str:
    try:
        f = float(x)
        if f.is_integer():
            return str(int(f))
        return f"{f:.1f}"
    except Exception:
        return str(x)

def is_valid_time(s: str) -> bool:
    try:
        datetime.strptime(s, "%H:%M")
        return True
    except Exception:
        return False

def is_valid_date(s: str) -> bool:
    try:
        date.fromisoformat(s)
        return True
    except Exception:
        return False

def progress_bar(percent: float, length: int = 10) -> str:
    percent = max(0.0, min(100.0, percent))
    filled = int(round(length * percent / 100))
    return "█" * filled + "░" * (length - filled)

def is_admin(user_id: int) -> bool:
    return user_id in ADMIN_IDS

def audit(actor_user_id: Optional[int], action: str, target_user_id: Optional[int] = None, detail: str = ""):
    db_exec(
        "INSERT INTO audit_log (actor_user_id, action, target_user_id, detail, created_at) VALUES (?, ?, ?, ?, ?)",
        (actor_user_id, action, target_user_id, detail, dt_str()),
    )

def get_setting(key: str, default: str = "") -> str:
    row = db_exec("SELECT value FROM settings WHERE key=?", (key,), fetchone=True)
    return row["value"] if row and row["value"] is not None else default

def set_setting(key: str, value: str):
    db_exec(
        """
        INSERT INTO settings (key, value) VALUES (?, ?)
        ON CONFLICT(key) DO UPDATE SET value=excluded.value
        """,
        (key, value),
    )

def get_auto_ban_days() -> int:
    try:
        return max(1, int(get_setting("auto_ban_days", str(DEFAULT_AUTO_BAN_DAYS))))
    except Exception:
        return DEFAULT_AUTO_BAN_DAYS

def autoban_is_enabled() -> bool:
    return get_setting("autoban_enabled", "1") == "1"

def get_punishment_channel() -> str:
    return get_setting("punishment_channel_id", PUNISHMENT_CHANNEL).strip()

def get_punishment_channel_link() -> str:
    return get_setting("punishment_channel_link", PUNISHMENT_CHANNEL_LINK).strip()

def is_in_grace_period(user_id: int) -> bool:
    row = get_user(user_id)
    if not row or not row["grace_until"]:
        return False
    try:
        return today_str() <= str(row["grace_until"])[:10]
    except Exception:
        return False

def set_grace_period(user_id: int, days: int = 3):
    until = (today() + timedelta(days=days)).isoformat()
    db_exec("UPDATE users SET grace_until=? WHERE user_id=?", (until, user_id))

def required_channel_id() -> str:
    return get_setting("required_channel_id", DEFAULT_REQUIRED_CHANNEL).strip()

def required_channel_link() -> str:
    return get_setting("required_channel_link", DEFAULT_REQUIRED_CHANNEL_LINK).strip()


# =========================
# User / access helpers
# =========================

def upsert_user(message_or_user):
    if hasattr(message_or_user, "from_user"):
        u = message_or_user.from_user
    else:
        u = message_or_user
    db_exec(
        """
        INSERT INTO users (user_id, username, first_name, last_name, created_at, last_seen)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(user_id) DO UPDATE SET
            username=excluded.username,
            first_name=excluded.first_name,
            last_name=excluded.last_name,
            last_seen=excluded.last_seen
        """,
        (
            u.id,
            getattr(u, "username", "") or "",
            getattr(u, "first_name", "") or "",
            getattr(u, "last_name", "") or "",
            dt_str(),
            dt_str(),
        ),
    )

def touch_user(user_id: int):
    db_exec("UPDATE users SET last_seen=? WHERE user_id=?", (dt_str(), user_id))

def get_user(user_id: int):
    return db_exec("SELECT * FROM users WHERE user_id=?", (user_id,), fetchone=True)

def user_display_name(row) -> str:
    if row is None:
        return "—"
    name = (row["first_name"] or "").strip()
    username = (row["username"] or "").strip()
    if username:
        return f"{name} (@{username})" if name else f"@{username}"
    return name or str(row["user_id"])

def user_link(user_id: int, name: str) -> str:
    safe_name = (name or str(user_id)).replace("<", "").replace(">", "")
    return f"<a href='tg://user?id={user_id}'>{safe_name}</a>"

def user_exists(user_id: int) -> bool:
    return get_user(user_id) is not None

def is_allowed(user_id: int) -> bool:
    if is_admin(user_id):
        return True
    row = db_exec("SELECT 1 FROM allowed_users WHERE user_id=?", (user_id,), fetchone=True)
    return row is not None

def add_allowed_users(ids: List[int], added_by: int):
    for uid in ids:
        db_exec(
            """
            INSERT INTO allowed_users (user_id, added_by, added_at)
            VALUES (?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET added_by=excluded.added_by, added_at=excluded.added_at
            """,
            (uid, added_by, dt_str()),
        )
        audit(added_by, "allow_add", uid, "added to allowlist")

def remove_allowed_users(ids: List[int], removed_by: int):
    for uid in ids:
        db_exec("DELETE FROM allowed_users WHERE user_id=?", (uid,))
        audit(removed_by, "allow_remove", uid, "removed from allowlist")

def get_allowed_users(limit: Optional[int] = None):
    sql = ("SELECT a.user_id, a.added_by, a.added_at, u.username, u.first_name, u.last_name "
           "FROM allowed_users a LEFT JOIN users u ON u.user_id=a.user_id ORDER BY a.added_at DESC")
    if limit:
        sql += " LIMIT ?"
        return db_exec(sql, (limit,), fetchall=True)
    return db_exec(sql, fetchall=True)

def set_user_ban(user_id: int, banned: bool, reason: str = "", banned_by: Optional[int] = None, banned_until: str = ""):
    if not banned:  # Unban
        db_exec("UPDATE users SET grace_until=? WHERE user_id=?",
                ((today() + timedelta(days=3)).isoformat(), user_id))
        db_exec("UPDATE users SET unban_count=COALESCE(unban_count,0)+1 WHERE user_id=?", (user_id,))

    db_exec(
        """
        UPDATE users
        SET is_banned=?, ban_reason=?, banned_at=?, banned_by=?, banned_until=?,
            auto_ban_hits=CASE WHEN ?=1 THEN auto_ban_hits ELSE 0 END,
            extra_required_channel=CASE WHEN ?=0 THEN '' ELSE extra_required_channel END
        WHERE user_id=?
        """,
        (
            1 if banned else 0,
            reason if banned else "",
            dt_str() if banned else "",
            banned_by if banned else None,
            banned_until if banned else "",
            1 if banned else 0,
            0 if banned else 0,
            user_id,
        ),
    )
    audit(banned_by, "ban" if banned else "unban", user_id, reason or banned_until or "")

def is_banned(user_id: int) -> bool:
    row = get_user(user_id)
    return bool(row and int(row["is_banned"] or 0) == 1)

def is_member_of_required_channel(user_id: int) -> Tuple[bool, str]:
    ch = required_channel_id()
    if not ch:
        return True, ""
    try:
        member = bot.get_chat_member(ch, user_id)
        if member.status in ("creator", "administrator", "member"):
            return True, ""
        return False, ""
    except Exception as e:
        return False, str(e)

def access_denied_text() -> str:
    return "⛔ دسترسی ندارید.\n\nاین ربات فقط برای کاربران مجاز فعال است."

def join_required_text() -> str:
    ch = required_channel_id()
    return (
        "برای استفاده از ربات باید ابتدا عضو کانال اجباری شوید.\n\n"
        f"کانال: <b>{ch or 'تنظیم نشده'}</b>"
    )

def access_gate(message, *, require_channel: bool = True) -> bool:
    uid = message.from_user.id
    if is_admin(uid):
        upsert_user(message)
        touch_user(uid)
        return True

    if not is_allowed(uid):
        bot.send_message(message.chat.id, access_denied_text())
        return False

    if is_banned(uid):
        u = get_user(uid)
        reason = (u["ban_reason"] or "").strip() if u else ""
        until = (u["banned_until"] or "").strip() if u else ""

        extra_ch = (u["extra_required_channel"] or "").strip() if u else ""
        if extra_ch:
            try:
                member = bot.get_chat_member(extra_ch, uid)
                if member.status not in ("creator", "administrator", "member", "restricted"):
                    lk = get_punishment_channel_link() or f"https://t.me/{extra_ch.strip('@')}"
                    kb = types.InlineKeyboardMarkup()
                    kb.add(types.InlineKeyboardButton("عضویت در کانال تنبیه", url=lk))
                    bot.send_message(
                        message.chat.id,
                        f"⛔ شما هنوز محروم هستید.\n\nبرای بخشش باید عضو این کانال شوید:\n<b>{extra_ch}</b>",
                        reply_markup=kb,
                    )
                    return False
            except Exception:
                pass

        text = "⛔ شما محروم هستید و فعلاً دسترسی ندارید."
        if reason:
            text += f"\n\nدلیل: <b>{reason}</b>"
        if until:
            text += f"\n⏳ پایان محرومیت: <b>{until}</b>"
        if extra_ch:
            text += f"\n\n📢 برای بخشش باید عضو کانال تنبیه شوید."

        bot.send_message(message.chat.id, text)
        return False

    if require_channel:
        ok, _ = is_member_of_required_channel(uid)
        if not ok:
            lk = required_channel_link()
            kb = types.InlineKeyboardMarkup()
            if lk:
                kb.add(types.InlineKeyboardButton("عضویت در کانال", url=lk))
            bot.send_message(message.chat.id, join_required_text(), reply_markup=kb)
            return False

    upsert_user(message)
    touch_user(uid)
    return True


# =========================
# Report helpers
# =========================

REPORT_FIELDS = ["study_hours", "tests_count", "pages_count", "subjects", "notes"]

def get_report(user_id: int, report_date: str):
    return db_exec("SELECT * FROM reports WHERE user_id=? AND report_date=?", (user_id, report_date), fetchone=True)

def get_last_report(user_id: int):
    return db_exec(
        "SELECT * FROM reports WHERE user_id=? ORDER BY report_date DESC, id DESC LIMIT 1",
        (user_id,), fetchone=True,
    )

def list_report_days(user_id: int) -> List[str]:
    rows = db_exec(
        "SELECT DISTINCT report_date FROM reports WHERE user_id=? ORDER BY report_date ASC",
        (user_id,), fetchall=True,
    ) or []
    return [r["report_date"] for r in rows]

def calc_streak(user_id: int) -> int:
    days = set(list_report_days(user_id))
    if not days:
        return 0
    streak = 0
    d = today()
    if d.isoformat() not in days:
        last = get_last_report(user_id)
        if last:
            d = date.fromisoformat(last["report_date"])
        else:
            return 0
    while d.isoformat() in days:
        streak += 1
        d -= timedelta(days=1)
    return streak

def best_streak(user_id: int) -> int:
    days = list_report_days(user_id)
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

def period_range(period: str) -> Tuple[str, str]:
    end = today()
    if period == "today":
        start = end
    elif period == "week":
        start = end - timedelta(days=6)
    elif period == "month":
        start = end.replace(day=1)
    else:
        start = end
    return start.isoformat(), end.isoformat()

def period_aggregate(user_id: int, start_date: str, end_date: str):
    return db_exec(
        """
        SELECT
            COALESCE(SUM(study_hours),0) AS study_hours,
            COALESCE(SUM(tests_count),0) AS tests_count,
            COALESCE(SUM(pages_count),0) AS pages_count,
            COUNT(*) AS reports_count
        FROM reports
        WHERE user_id=? AND report_date BETWEEN ? AND ?
        """,
        (user_id, start_date, end_date), fetchone=True,
    )

def monthly_aggregate(user_id: int, ym: Optional[str] = None):
    if ym is None:
        ym = now().strftime("%Y-%m")
    return db_exec(
        """
        SELECT
            COALESCE(SUM(study_hours),0) AS study_hours,
            COALESCE(SUM(tests_count),0) AS tests_count,
            COALESCE(SUM(pages_count),0) AS pages_count,
            COUNT(*) AS reports_count
        FROM reports
        WHERE user_id=? AND report_date LIKE ?
        """,
        (user_id, f"{ym}%"), fetchone=True,
    )

def save_report(user_id: int, report_date: str, study_hours: float, tests_count: int, pages_count: int,
                 subjects: str, notes: str, editor_id: Optional[int] = None):
    existing = get_report(user_id, report_date)
    if existing:
        db_exec(
            """
            UPDATE reports
            SET study_hours=?, tests_count=?, pages_count=?, subjects=?, notes=?,
                updated_at=?, edited_by=?, edit_count=COALESCE(edit_count,0)+1
            WHERE user_id=? AND report_date=?
            """,
            (study_hours, tests_count, pages_count, subjects, notes, dt_str(), editor_id, user_id, report_date),
        )
        action = "report_edit"
    else:
        db_exec(
            """
            INSERT INTO reports (user_id, report_date, study_hours, tests_count, pages_count,
                subjects, notes, created_at, updated_at, edited_by, edit_count)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (user_id, report_date, study_hours, tests_count, pages_count, subjects, notes,
             dt_str(), dt_str(), editor_id, 0),
        )
        action = "report_create"
    audit(editor_id, action, user_id, f"{report_date} | h={study_hours} t={tests_count} p={pages_count}")

def add_test_record(user_id: int, subject: str, count: int):
    db_exec(
        "INSERT INTO test_records (user_id, subject, count, created_at) VALUES (?, ?, ?, ?)",
        (user_id, subject, count, dt_str()),
    )
    audit(user_id, "test_record", user_id, f"{subject} | {count}")

def user_last_reports(user_id: int, limit: int = 10):
    return db_exec(
        """
        SELECT report_date, study_hours, tests_count, pages_count, subjects, notes,
               created_at, updated_at, edited_by, edit_count
        FROM reports
        WHERE user_id=?
        ORDER BY report_date DESC, id DESC
        LIMIT ?
        """,
        (user_id, limit), fetchall=True,
    ) or []

def report_exists_today(user_id: int) -> bool:
    return get_report(user_id, today_str()) is not None

def last_report_date(user_id: int) -> Optional[date]:
    row = get_last_report(user_id)
    if not row:
        return None
    try:
        return date.fromisoformat(row["report_date"])
    except Exception:
        return None

def missed_days_since_last_report(user_id: int) -> int:
    lr = last_report_date(user_id)
    if lr:
        return (today() - lr).days

    row = get_user(user_id)
    if not row or not row["created_at"]:
        return 0

    try:
        created_str = str(row["created_at"])[:10]
        created = date.fromisoformat(created_str)
        return (today() - created).days
    except Exception:
        return 0

def search_users(query: str, limit: int = 10):
    q = query.strip()
    like = f"%{q}%"
    if q.isdigit():
        rows = db_exec(
            """
            SELECT * FROM users
            WHERE user_id=? OR CAST(user_id AS TEXT) LIKE ? OR username LIKE ?
               OR first_name LIKE ? OR last_name LIKE ? OR group_name LIKE ?
            ORDER BY user_id ASC LIMIT ?
            """,
            (int(q), like, like, like, like, like, limit), fetchall=True,
        )
    else:
        rows = db_exec(
            """
            SELECT * FROM users
            WHERE username LIKE ? OR first_name LIKE ? OR last_name LIKE ?
               OR group_name LIKE ? OR CAST(user_id AS TEXT) LIKE ?
            ORDER BY user_id ASC LIMIT ?
            """,
            (like, like, like, like, like, limit), fetchall=True,
        )
    return rows or []


# =========================
# Group tracking (membership only, no moderation)
# =========================

@bot.message_handler(content_types=["new_chat_members"])
def welcome_new_member(message):
    for new_user in message.new_chat_members:
        if new_user.is_bot:
            continue
        track_group_member(message.chat.id, new_user)
        welcome_text = (
            f"🌟 <b>خوش آمدی</b> {user_link(new_user.id, new_user.first_name)}!\n\n"
            "به گروه مطالعه خوش اومدی 👋\n\n"
            "• هر روز گزارش مطالعه‌ات رو ثبت کن\n"
            "• استریک بساز و از جوایز بهره‌مند شو\n"
            "• با /help راهنما رو ببین\n\n"
            "موفق باشی قهرمان! 🔥"
        )
        try:
            bot.send_message(message.chat.id, welcome_text, parse_mode="HTML", disable_web_page_preview=True)
        except Exception:
            pass

@bot.message_handler(content_types=["left_chat_member"])
def goodbye_member(message):
    user = message.left_chat_member
    if user.is_bot:
        return
    goodbye_text = f"😔 کاربر {user_link(user.id, user.first_name)} از گروه خارج شد."
    try:
        bot.send_message(message.chat.id, goodbye_text, parse_mode="HTML")
    except Exception:
        pass

@bot.message_handler(commands=["tagall", "tag"])
def cmd_tag_all(message):
    if not is_admin(message.from_user.id):
        return
    chat_id = message.chat.id
    try:
        members = bot.get_chat_administrators(chat_id)
        tags = [user_link(m.user.id, m.user.first_name) for m in members if not m.user.is_bot]
        if not tags:
            bot.reply_to(message, "هیچ عضوی پیدا نشد.")
            return
        tag_text = "👥 تگ همه اعضا:\n\n" + " ".join(tags[:60])
        if message.reply_to_message:
            bot.reply_to(message.reply_to_message, tag_text, parse_mode="HTML")
        else:
            bot.send_message(chat_id, tag_text, parse_mode="HTML")
    except Exception as e:
        bot.reply_to(message, f"❌ خطا در تگ کردن اعضا:\n{str(e)}")

def register_group(chat_id: int, chat_title: str, added_by: int):
    db_exec(
        """
        INSERT INTO managed_groups (chat_id, chat_title, added_by, added_at)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(chat_id) DO UPDATE SET chat_title=excluded.chat_title
        """,
        (chat_id, chat_title, added_by, dt_str()),
    )

def track_group_member(chat_id: int, user):
    if user is None or getattr(user, "is_bot", False):
        return
    db_exec(
        """
        INSERT INTO group_members (chat_id, user_id, first_name, username, last_seen)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(chat_id, user_id) DO UPDATE SET
            first_name=excluded.first_name,
            username=excluded.username,
            last_seen=excluded.last_seen
        """,
        (chat_id, user.id, getattr(user, "first_name", "") or "", getattr(user, "username", "") or "", dt_str()),
    )

def get_group_member_ids(chat_id: int) -> List[int]:
    rows = db_exec("SELECT user_id FROM group_members WHERE chat_id=?", (chat_id,), fetchall=True) or []
    return [int(r["user_id"]) for r in rows]

def get_group_members_page(chat_id: int, page: int, page_size: int = QUIZ_PAGE_SIZE):
    total = db_exec("SELECT COUNT(*) AS c FROM group_members WHERE chat_id=?", (chat_id,), fetchone=True)["c"]
    rows = db_exec(
        "SELECT * FROM group_members WHERE chat_id=? ORDER BY first_name ASC LIMIT ? OFFSET ?",
        (chat_id, page_size, page * page_size), fetchall=True,
    ) or []
    return rows, total

def get_managed_group(chat_id: int):
    return db_exec("SELECT * FROM managed_groups WHERE chat_id=?", (chat_id,), fetchone=True)

def get_all_managed_groups():
    return db_exec("SELECT * FROM managed_groups", fetchall=True) or []


# =========================
# Quiz admins (per group)
# =========================

def is_quiz_admin(chat_id: int, user_id: int) -> bool:
    if is_admin(user_id):
        return True
    row = db_exec("SELECT 1 FROM quiz_admins WHERE chat_id=? AND user_id=?", (chat_id, user_id), fetchone=True)
    return row is not None

def is_quiz_admin_anywhere(user_id: int) -> bool:
    """True if the user is the main bot admin, or a quiz admin in at least
    one group. Used to gate the private-chat question-bank commands
    (/addquiz, /quizlist, /delquiz), which aren't tied to a single chat."""
    if is_admin(user_id):
        return True
    row = db_exec("SELECT 1 FROM quiz_admins WHERE user_id=? LIMIT 1", (user_id,), fetchone=True)
    return row is not None

def add_quiz_admin(chat_id: int, user_id: int, added_by: int):
    db_exec(
        """
        INSERT INTO quiz_admins (chat_id, user_id, added_by, added_at) VALUES (?, ?, ?, ?)
        ON CONFLICT(chat_id, user_id) DO UPDATE SET added_by=excluded.added_by, added_at=excluded.added_at
        """,
        (chat_id, user_id, added_by, dt_str()),
    )

def remove_quiz_admin(chat_id: int, user_id: int):
    db_exec("DELETE FROM quiz_admins WHERE chat_id=? AND user_id=?", (chat_id, user_id))

def can_use_quiz(chat_id: int, user_id: int) -> bool:
    return is_admin(user_id) or is_quiz_admin(chat_id, user_id)


@bot.message_handler(commands=["setquizadmin"], chat_types=["group", "supergroup"])
def cmd_set_quiz_admin(message):
    if not is_admin(message.from_user.id):
        bot.reply_to(message, "فقط ادمین اصلی ربات می‌تواند دستیار کوییز تعیین کند.")
        return
    if not message.reply_to_message:
        bot.reply_to(message, "روی پیام کاربر موردنظر ریپلای کن و دوباره /setquizadmin بزن.")
        return
    target = message.reply_to_message.from_user
    if target.is_bot:
        bot.reply_to(message, "نمی‌شود بات را دستیار کوییز کرد.")
        return
    track_group_member(message.chat.id, target)
    if is_quiz_admin(message.chat.id, target.id):
        remove_quiz_admin(message.chat.id, target.id)
        bot.reply_to(message, f"❌ {user_link(target.id, target.first_name)} از دستیاران کوییز حذف شد.", parse_mode="HTML")
    else:
        add_quiz_admin(message.chat.id, target.id, message.from_user.id)
        bot.reply_to(
            message,
            f"✅ {user_link(target.id, target.first_name)} حالا می‌تواند دستورات کوییز (/quiz) را در این گروه اجرا کند.",
            parse_mode="HTML",
        )


# =========================
# Quiz question bank: add / list / delete
# (available to the main admin AND to quiz admins, but a quiz admin only
#  ever sees/touches questions they personally added)
# =========================

QUIZ_JSON_TEMPLATE = (
    "[\n"
    '  {"q": "پایتخت ایران کجاست؟", "o": ["اصفهان", "تهران", "شیراز", "مشهد"], "a": 1, "e": "تهران پایتخت ایران است."},\n'
    '  {"q": "۲ + ۲ چند می‌شود؟", "o": ["۳", "۴"], "a": 1}\n'
    "]"
)

def quiz_upload_instructions() -> str:
    return (
        "📝 <b>افزودن سوال به بانک کوییز</b>\n\n"
        "به یکی از این دو روش می‌تونی سوال (یا چند سوال با هم) اضافه کنی:\n"
        "1️⃣ همین متن JSON زیر رو کپی کن، پر کن و همین‌جا بفرست\n"
        "2️⃣ یا یک فایل <code>.json</code> با همین ساختار آپلود کن\n\n"
        f"<code>{QUIZ_JSON_TEMPLATE}</code>\n\n"
        "توضیح فیلدها:\n"
        "• <b>q</b> = متن سوال\n"
        "• <b>o</b> = لیست گزینه‌ها\n"
        "• <b>a</b> = شماره گزینه‌ی درست (شمارش از صفر؛ یعنی اولین گزینه = 0)\n"
        "• <b>e</b> = توضیح جواب (اختیاری)\n\n"
        "برای افزودن چند سوال با هم، همه را داخل یک آرایه [ ] مثل نمونه بالا بفرست.\n\n"
        "برای لغو: /cancel"
    )

def _first_present(item: Dict[str, Any], keys: List[str]):
    for k in keys:
        if k in item and item[k] is not None:
            return item[k]
    return None

def add_quiz_items_from_data(data: Any, added_by: int) -> int:
    """Inserts quiz questions from parsed JSON (a single object or a list of
    objects) and returns how many were added. Shared by both the file-upload
    and the raw-text-upload paths."""
    if not isinstance(data, list):
        data = [data]

    added = 0
    for item in data:
        if not isinstance(item, dict):
            continue
        q = str(item.get("q") or item.get("question") or "").strip()
        options = item.get("o") or item.get("options") or []
        explanation = str(item.get("e") or item.get("explanation") or "").strip()
        correct_raw = _first_present(item, ["a", "answer", "correct_index", "correct"])

        if not q or not isinstance(options, list) or not options:
            continue

        try:
            correct = int(correct_raw) if correct_raw is not None else 0
        except (ValueError, TypeError):
            correct = 0

        db_exec(
            """
            INSERT INTO quizzes (question, options, correct_index, explanation, added_by, added_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (q, json.dumps(options, ensure_ascii=False), correct, explanation, added_by, dt_str()),
        )
        added += 1
    return added

def start_quiz_upload_flow(message):
    set_state(message.from_user.id, "upload_quiz", {})
    bot.send_message(message.chat.id, quiz_upload_instructions())

def start_delete_quiz_flow(message, uid: Optional[int] = None):
    uid = uid or message.from_user.id
    scoped = not is_admin(uid)
    if scoped:
        rows = db_exec(
            "SELECT id, question FROM quizzes WHERE added_by=? ORDER BY id DESC LIMIT 30",
            (uid,), fetchall=True,
        ) or []
    else:
        rows = db_exec("SELECT id, question FROM quizzes ORDER BY id DESC LIMIT 30", fetchall=True) or []

    if not rows:
        bot.send_message(message.chat.id, "هیچ سوالی برای حذف پیدا نشد.", reply_markup=admin_kb() if is_admin(uid) else None)
        return

    lines = ["🗑 لیست سوالات (۳۰ مورد آخر" + (" - فقط سوالات خودت" if scoped else "") + "):\n"]
    for r in rows:
        q_preview = (r["question"] or "")[:40]
        lines.append(f"#{r['id']} — {q_preview}")
    lines.append("\nآیدی عددی سوالی که می‌خواهی حذف کنی را بفرست.\n\nبرای لغو: /cancel")
    set_state(uid, "delete_quiz_pick", {})
    bot.send_message(message.chat.id, "\n".join(lines))

def show_quiz_list(message, uid: Optional[int] = None):
    uid = uid or message.from_user.id
    if is_admin(uid):
        rows = db_exec("SELECT id, question, added_by FROM quizzes ORDER BY id DESC LIMIT 50", fetchall=True) or []
        scope_note = "همه‌ی بانک سوالات (۵۰ مورد آخر)"
    else:
        rows = db_exec(
            "SELECT id, question, added_by FROM quizzes WHERE added_by=? ORDER BY id DESC LIMIT 50",
            (uid,), fetchall=True,
        ) or []
        scope_note = "سوالاتی که خودت اضافه کردی (۵۰ مورد آخر)"

    if not rows:
        bot.send_message(message.chat.id, "هیچ سوالی پیدا نشد.")
        return

    lines = [f"📚 {scope_note}:\n"]
    for r in rows:
        preview = (r["question"] or "")[:40]
        owner = f" | ثبت‌کننده: {r['added_by']}" if is_admin(uid) else ""
        lines.append(f"#{r['id']} — {preview}{owner}")
    lines.append("\nبرای حذف یک سوال: /delquiz")
    bot.send_message(message.chat.id, "\n".join(lines))


@bot.message_handler(commands=["addquiz"])
def cmd_add_quiz(message):
    uid = message.from_user.id
    if not is_quiz_admin_anywhere(uid):
        bot.reply_to(message, "دسترسی نداری.")
        return
    if message.chat.type in ("group", "supergroup"):
        bot.reply_to(message, "برای افزودن سوال، این دستور رو در چت خصوصی با ربات بزن.")
        return
    start_quiz_upload_flow(message)

@bot.message_handler(commands=["quizlist"])
def cmd_quiz_list(message):
    uid = message.from_user.id
    if not is_quiz_admin_anywhere(uid):
        bot.reply_to(message, "دسترسی نداری.")
        return
    if message.chat.type in ("group", "supergroup"):
        bot.reply_to(message, "این دستور رو در چت خصوصی با ربات بزن.")
        return
    show_quiz_list(message, uid)

@bot.message_handler(commands=["delquiz"])
def cmd_del_quiz(message):
    uid = message.from_user.id
    if not is_quiz_admin_anywhere(uid):
        bot.reply_to(message, "دسترسی نداری.")
        return
    if message.chat.type in ("group", "supergroup"):
        bot.reply_to(message, "این دستور رو در چت خصوصی با ربات بزن.")
        return
    start_delete_quiz_flow(message, uid)


# =========================
# Keyboards
# =========================

def main_menu_kb(user_id: int):
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True)
    kb.row("📚 ثبت گزارش امروز", "✏️ ویرایش گزارش امروز")
    kb.row("📊 آمار من", "🏆 رتبه‌بندی")
    kb.row("🎯 اهداف ماهانه", "🔥 استریک")
    kb.row("📝 ثبت رکورد تست", "📅 گزارش‌های قبلی")
    kb.row("⚙️ تنظیمات", "❓ راهنما")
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
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)
    kb.row("📣 ارسال پیام همگانی", "📤 خروجی اکسل")
    kb.row("🔄 بازیابی اطلاعات", "👥 لیست کاربران")
    kb.row("✅ افزودن کاربر مجاز", "❌ حذف کاربر مجاز")
    kb.row("📢 تنظیم کانال اجباری", "⛔ تنظیم مدت محرومیت")
    kb.row("👀 مشاهده محرومان", "🔓 آزاد کردن همه")
    kb.row("📢 تنظیم کانال تنبیه", "🔎 ادیت گزارش کاربر")
    kb.row("🔓 آزاد کردن کاربر", "📊 آمار کل")
    kb.row("📝 آپلود تست", "🗑 حذف تست")
    kb.row("🚦 وضعیت محرومیت خودکار")
    kb.row("↩️ بازگشت")
    return kb

def leaderboard_inline():
    kb = types.InlineKeyboardMarkup()
    kb.add(
        types.InlineKeyboardButton("ساعت مطالعه", callback_data="lb:hours"),
        types.InlineKeyboardButton("تست", callback_data="lb:tests"),
    )
    kb.add(
        types.InlineKeyboardButton("استریک", callback_data="lb:streak"),
        types.InlineKeyboardButton("صفحات", callback_data="lb:pages"),
    )
    kb.add(types.InlineKeyboardButton("📅 رتبه‌بندی امروز", callback_data="lb:daily"))
    return kb

def unban_user_inline(user_id: int):
    kb = types.InlineKeyboardMarkup()
    kb.add(types.InlineKeyboardButton("🔓 آزاد کردن", callback_data=f"unban:{user_id}"))
    return kb


# =========================
# State helpers
# =========================

def set_state(user_id: int, state: str = "", data: Optional[Dict[str, Any]] = None):
    db_exec(
        """
        INSERT INTO user_state (user_id, state, data_json, updated_at)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(user_id) DO UPDATE SET
            state=excluded.state, data_json=excluded.data_json, updated_at=excluded.updated_at
        """,
        (user_id, state, json.dumps(data or {}, ensure_ascii=False), dt_str()),
    )

def clear_state(user_id: int):
    set_state(user_id, "", {})

def get_state(user_id: int) -> Optional[Dict[str, Any]]:
    row = db_exec("SELECT state, data_json FROM user_state WHERE user_id=?", (user_id,), fetchone=True)
    if not row:
        return None
    try:
        data = json.loads(row["data_json"] or "{}")
        if not isinstance(data, dict):
            data = {}
    except Exception:
        data = {}
    return {"state": row["state"] or "", "data": data}

def cancel_flow(user_id: int, chat_id: int):
    clear_state(user_id)
    bot.send_message(chat_id, "فرایند لغو شد.", reply_markup=main_menu_kb(user_id))


# =========================
# Report flow
# =========================

REPORT_STEP_ORDER = [
    ("study_hours", "تعداد ساعت مطالعه امروز را بفرست. مثال: 4.5"),
    ("tests_count", "تعداد تست امروز را بفرست. اگر نداری 0 بفرست."),
    ("pages_count", "تعداد صفحات مطالعه را بفرست. اگر نداری 0 بفرست."),
    ("subjects", "درس‌هایی که امروز کار کردی را بنویس. مثال: زیست، فیزیولوژی\n\nاگر نداری فقط یک خط تیره بفرست."),
    ("notes", "توضیح اضافه اگر داری بفرست. اگر نداری یک خط تیره بفرست."),
]

def start_daily_report_flow(message, *, target_user_id: Optional[int] = None, report_date: Optional[str] = None):
    uid = target_user_id or message.from_user.id
    rdate = report_date or today_str()
    existing = get_report(uid, rdate)
    data = {
        "mode": "edit" if existing else "create",
        "target_user_id": uid,
        "report_date": rdate,
        "step_index": 0,
        "report_id": existing["id"] if existing else None,
        "study_hours": existing["study_hours"] if existing else 0,
        "tests_count": existing["tests_count"] if existing else 0,
        "pages_count": existing["pages_count"] if existing else 0,
        "subjects": existing["subjects"] if existing else "",
        "notes": existing["notes"] if existing else "",
    }
    set_state(message.from_user.id, "report_flow", data)
    title = "ویرایش" if existing else "ثبت"
    prefix = "برای امروز قبلاً گزارش ثبت شده و الان می‌توانی ویرایشش کنی.\n\n" if existing and uid == message.from_user.id else ""
    if message.from_user.id != uid:
        prefix = f"این فرایند برای کاربر <b>{uid}</b> و تاریخ <b>{rdate}</b> آغاز شد.\n\n"
    bot.send_message(
        message.chat.id,
        prefix + f"فرایند {title} گزارش برای <b>{rdate}</b> شروع شد.\n\n" + REPORT_STEP_ORDER[0][1] + "\n\nبرای لغو: /cancel",
        reply_markup=types.ReplyKeyboardRemove(),
    )

def handle_report_flow(message, st: Dict[str, Any]) -> bool:
    data = st["data"] or {}
    step_index = int(data.get("step_index", 0))
    if step_index >= len(REPORT_STEP_ORDER):
        return False

    key, prompt = REPORT_STEP_ORDER[step_index]
    text = normalize_text(message.text or "")
    current = data.get(key)

    text_value = current if (text == "-" and current is not None) else text

    if key == "study_hours":
        val = safe_float(text_value, None)
        if val is None or val < 0:
            bot.reply_to(message, "عدد معتبر بفرست. مثال: 3.5")
            return True
        data[key] = float(val)
    elif key in ("tests_count", "pages_count"):
        val = safe_int(text_value, None)
        if val is None or val < 0:
            bot.reply_to(message, "عدد معتبر بفرست. مثال: 120")
            return True
        data[key] = int(val)
    else:
        data[key] = "" if text_value == "-" else text_value

    step_index += 1
    data["step_index"] = step_index

    if step_index < len(REPORT_STEP_ORDER):
        set_state(message.from_user.id, "report_flow", data)
        next_key, next_prompt = REPORT_STEP_ORDER[step_index]
        current_val = data.get(next_key, "")
        hint = ""
        if st["data"].get("mode") == "edit":
            hint = f"\n\nمقدار فعلی: <b>{current_val if current_val != '' else '—'}</b>\nبرای نگه داشتن مقدار قبلی، همان مقدار قبلی را بفرست یا برای متن‌ها «-» بفرست."
        bot.reply_to(message, next_prompt + hint)
        return True

    target_user_id = int(data["target_user_id"])
    report_date = data["report_date"]
    save_report(
        target_user_id, report_date,
        float(data.get("study_hours", 0)), int(data.get("tests_count", 0)), int(data.get("pages_count", 0)),
        str(data.get("subjects", "")), str(data.get("notes", "")), editor_id=message.from_user.id,
    )
    clear_state(message.from_user.id)

    current_streak = calc_streak(target_user_id)
    month = monthly_aggregate(target_user_id)

    who = "گزارش" if target_user_id == message.from_user.id else f"گزارش کاربر <b>{target_user_id}</b>"
    bot.send_message(
        message.chat.id,
        (
            f"✅ {who} برای <b>{report_date}</b> ثبت/ویرایش شد.\n\n"
            f"📚 مطالعه: <b>{fmt_num(data.get('study_hours', 0))}</b> ساعت\n"
            f"📝 تست: <b>{fmt_num(data.get('tests_count', 0))}</b>\n"
            f"📖 صفحات: <b>{fmt_num(data.get('pages_count', 0))}</b>\n"
            f"📌 درس‌ها: <b>{data.get('subjects') or '—'}</b>\n"
            f"💬 توضیح: <b>{data.get('notes') or '—'}</b>\n\n"
            f"🔥 استریک فعلی: <b>{current_streak}</b> روز\n"
            f"📅 این ماه: <b>{fmt_num(month['study_hours'])}</b> ساعت / <b>{month['tests_count']}</b> تست"
        ),
        reply_markup=main_menu_kb(message.from_user.id),
    )
    return True


# =========================
# Admin flows (allowlist / channel / ban days / broadcast / search)
# =========================

def parse_id_list(text: str) -> List[int]:
    parts = [p.strip() for p in text.replace("\n", ",").replace(";", ",").replace("|", ",").split(",")]
    ids = []
    for p in parts:
        if p.isdigit():
            ids.append(int(p))
    return list(dict.fromkeys(ids))

def start_allow_add_flow(message):
    set_state(message.from_user.id, "allow_add", {})
    bot.send_message(message.chat.id, "آیدی عددی کاربران مجاز را بفرست. می‌توانی چند آیدی را با ویرگول یا خط جدید جدا کنی.\n\nبرای لغو: /cancel")

def start_allow_remove_flow(message):
    set_state(message.from_user.id, "allow_remove", {})
    bot.send_message(message.chat.id, "آیدی عددی کاربران را برای حذف از لیست مجاز بفرست.\n\nبرای لغو: /cancel")

def start_channel_flow(message):
    set_state(message.from_user.id, "channel_cfg", {})
    bot.send_message(
        message.chat.id,
        "شناسه کانال اجباری را بفرست. بهتر است به شکل @channelusername یا آیدی کانال باشد.\n"
        "اگر لینک دعوت هم داری، در همان پیام بعد از یک | بفرست.\n"
        "مثال:\n@mychannel | https://t.me/mychannel\n\nبرای لغو: /cancel"
    )

def start_ban_duration_flow(message):
    current = get_auto_ban_days()
    set_state(message.from_user.id, "ban_days", {})
    bot.send_message(
        message.chat.id,
        f"تعداد روز محرومیت خودکار را بفرست.\nمقدار فعلی: <b>{current}</b> روز\nمثال: 7\n\nبرای لغو: /cancel"
    )

def start_broadcast_flow(message):
    set_state(message.from_user.id, "broadcast", {})
    bot.send_message(message.chat.id, "متن پیام همگانی را بفرست.\n\nبرای لغو: /cancel")

def start_user_search_for_edit(message):
    set_state(message.from_user.id, "admin_find_user", {})
    bot.send_message(message.chat.id, "آیدی عددی، یوزرنیم، نام یا بخشی از مشخصات کاربر را بفرست.\n\nبرای لغو: /cancel")

def start_unban_flow(message):
    set_state(message.from_user.id, "admin_unban_search", {"staged": []})
    bot.send_message(
        message.chat.id,
        "آیدی عددی یا نام کاربری که می‌خواهی آزاد کنی را بفرست.\n"
        "می‌توانی چند بار جستجو کنی و چند نفر را به لیست اضافه کنی؛ آزادسازی فقط وقتی انجام می‌شود که "
        "دکمه «✅ ارسال و آزادسازی» را بزنی.\n\nبرای لغو: /cancel"
    )

def start_admin_date_flow(message, target_user_id: int):
    set_state(message.from_user.id, "admin_pick_date", {"target_user_id": target_user_id})
    bot.send_message(message.chat.id, "تاریخ گزارش را به شکل YYYY-MM-DD بفرست. اگر برای امروز است، بنویس today.\n\nبرای لغو: /cancel")


# =========================
# Views / commands
# =========================

def show_my_stats(message):
    uid = message.from_user.id
    u = get_user(uid)
    today_ag = period_aggregate(uid, *period_range("today"))
    week_ag = period_aggregate(uid, *period_range("week"))
    month_ag = monthly_aggregate(uid)

    gh = float(u["monthly_goal_hours"] or 0)
    gt = int(u["monthly_goal_tests"] or 0)
    gp = int(u["monthly_goal_pages"] or 0)
    gr = int(u["monthly_goal_reports"] or 0)

    month_hours = float(month_ag["study_hours"] or 0)
    month_tests = int(month_ag["tests_count"] or 0)
    month_pages = int(month_ag["pages_count"] or 0)
    month_reports = int(month_ag["reports_count"] or 0)

    lines = [
        "📊 آمار شما", "",
        "امروز:",
        f"📚 {fmt_num(today_ag['study_hours'])} ساعت | 📝 {today_ag['tests_count']} تست | 📖 {today_ag['pages_count']} صفحه | 🧾 {today_ag['reports_count']} گزارش",
        "",
        "این هفته:",
        f"📚 {fmt_num(week_ag['study_hours'])} ساعت | 📝 {week_ag['tests_count']} تست | 📖 {week_ag['pages_count']} صفحه | 🧾 {week_ag['reports_count']} گزارش",
        "",
        "این ماه:",
        f"📚 {fmt_num(month_hours)} ساعت | 📝 {month_tests} تست | 📖 {month_pages} صفحه | 🧾 {month_reports} گزارش",
        "",
        f"🔥 استریک فعلی: {calc_streak(uid)} روز",
        f"🏅 رکورد استریک: {best_streak(uid)} روز",
    ]

    goal_lines = []
    if gh > 0:
        p = min(100, (month_hours / gh) * 100)
        goal_lines.append(f"ساعت: {month_hours:.1f}/{gh:.1f} ({p:.0f}%) {progress_bar(p)}")
    if gt > 0:
        p = min(100, (month_tests / gt) * 100)
        goal_lines.append(f"تست: {month_tests}/{gt} ({p:.0f}%) {progress_bar(p)}")
    if gp > 0:
        p = min(100, (month_pages / gp) * 100)
        goal_lines.append(f"صفحات: {month_pages}/{gp} ({p:.0f}%) {progress_bar(p)}")
    if gr > 0:
        p = min(100, (month_reports / gr) * 100)
        goal_lines.append(f"گزارش: {month_reports}/{gr} ({p:.0f}%) {progress_bar(p)}")

    if goal_lines:
        lines += ["", "🎯 پیشرفت اهداف ماهانه:", *goal_lines]

    bot.send_message(message.chat.id, "\n".join(lines), reply_markup=main_menu_kb(uid))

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
    text = (
        "🔥 استریک\n\n"
        f"استریک فعلی: <b>{calc_streak(uid)}</b> روز\n"
        f"بهترین رکورد: <b>{best_streak(uid)}</b> روز\n"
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
            f"درس: {r['subjects'] or '—'}" + (f"\n   💬 {r['notes']}" if r["notes"] else "")
        )
    bot.send_message(message.chat.id, "\n\n".join(parts), reply_markup=main_menu_kb(message.from_user.id))

def toggle_reminders(message):
    uid = message.from_user.id
    u = get_user(uid)
    enabled = int(u["reminders_enabled"] or 0)
    new_val = 0 if enabled else 1
    db_exec("UPDATE users SET reminders_enabled=? WHERE user_id=?", (new_val, uid))
    bot.send_message(message.chat.id, f"✅ یادآوری‌ها {'روشن' if new_val else 'خاموش'} شد.", reply_markup=main_menu_kb(uid))

def show_users_list(message):
    rows = db_exec(
        """
        SELECT u.*, CASE WHEN a.user_id IS NULL THEN 0 ELSE 1 END AS allowed
        FROM users u
        LEFT JOIN allowed_users a ON a.user_id = u.user_id
        ORDER BY u.created_at DESC LIMIT 100
        """,
        fetchall=True,
    ) or []
    if not rows:
        bot.send_message(message.chat.id, "هیچ کاربری ثبت نشده.", reply_markup=admin_kb())
        return
    lines = ["👥 کاربران اخیر:\n"]
    for r in rows:
        lines.append(
            f"• <b>{r['user_id']}</b> — {user_display_name(r)}"
            f" | مجاز: {'بله' if int(r['allowed'] or 0) == 1 else 'خیر'}"
            f" | بن: {'بله' if int(r['is_banned'] or 0) == 1 else 'خیر'}"
            f" | گروه: {r['group_name'] or '—'}"
        )
    bot.send_message(message.chat.id, "\n".join(lines), reply_markup=admin_kb())

def show_global_stats(message):
    users_count = db_exec("SELECT COUNT(*) AS c FROM users", fetchone=True)["c"]
    reports_count = db_exec("SELECT COUNT(*) AS c FROM reports", fetchone=True)["c"]
    test_count = db_exec("SELECT COUNT(*) AS c FROM test_records", fetchone=True)["c"]
    allowed_count = db_exec("SELECT COUNT(*) AS c FROM allowed_users", fetchone=True)["c"]
    banned_count = db_exec("SELECT COUNT(*) AS c FROM users WHERE is_banned=1", fetchone=True)["c"]
    totals = db_exec(
        "SELECT COALESCE(SUM(study_hours),0) AS s, COALESCE(SUM(tests_count),0) AS t, COALESCE(SUM(pages_count),0) AS p FROM reports",
        fetchone=True,
    )
    auto_ban_days = get_auto_ban_days()
    text = (
        "📊 آمار کل ربات\n\n"
        f"👥 کاربران: {users_count}\n"
        f"✅ کاربران مجاز: {allowed_count}\n"
        f"⛔ محروم شده‌ها: {banned_count}\n"
        f"🧾 گزارش‌ها: {reports_count}\n"
        f"📝 رکوردهای تست: {test_count}\n\n"
        f"📚 مجموع ساعت: {fmt_num(totals['s'])}\n"
        f"📝 مجموع تست: {totals['t']}\n"
        f"📖 مجموع صفحات: {totals['p']}\n\n"
        f"⚙️ مدت محرومیت خودکار: <b>{auto_ban_days}</b> روز\n"
        f"⚠️ محرومیت خودکار پس از <b>۳</b> روز گزارش نگرفتن\n"
        f"🚦 وضعیت محرومیت خودکار: <b>{'فعال' if autoban_is_enabled() else 'غیرفعال'}</b>"
    )
    bot.send_message(message.chat.id, text, reply_markup=admin_kb())


# =========================
# Broadcast helpers
# =========================

def broadcast_to_all(text: str):
    rows = db_exec("SELECT user_id FROM users WHERE is_banned=0 OR is_banned IS NULL", fetchall=True) or []
    sent = failed = 0
    for r in rows:
        uid = int(r["user_id"])
        try:
            bot.send_message(uid, text)
            sent += 1
        except Exception:
            failed += 1
        time_module.sleep(0.03)
    return sent, failed

def broadcast_to_all_including_banned(text: str):
    rows = db_exec("SELECT user_id FROM users", fetchall=True) or []
    sent = failed = 0
    for r in rows:
        uid = int(r["user_id"])
        try:
            bot.send_message(uid, text)
            sent += 1
        except Exception:
            failed += 1
        time_module.sleep(0.03)
    return sent, failed


# =========================
# Leaderboard
# =========================

def leaderboard_by_sum(column: str, limit: int = 50, period: str = "month"):
    start_date, end_date = period_range(period)
    rows = db_exec(
        f"""
        SELECT u.user_id, u.first_name, u.username, u.group_name,
               COALESCE(SUM(r.{column}), 0) AS total
        FROM users u
        LEFT JOIN reports r
          ON u.user_id = r.user_id
         AND r.report_date BETWEEN ? AND ?
        WHERE u.user_id IN (SELECT user_id FROM allowed_users)
        GROUP BY u.user_id
        HAVING total > 0
        ORDER BY total DESC, u.user_id ASC
        LIMIT ?
        """,
        (start_date, end_date, limit), fetchall=True,
    ) or []
    return rows

def leaderboard_streak(limit: int = 50):
    users = db_exec("SELECT user_id, first_name, username, group_name FROM users", fetchall=True) or []
    rows = []
    for u in users:
        st = calc_streak(int(u["user_id"]))
        if st > 0:
            rows.append((u, st))
    rows.sort(key=lambda x: (-x[1], x[0]["user_id"]))
    return rows[:limit]

def leaderboard_text(kind: str, period: str = "month") -> str:
    if kind == "hours":
        rows = leaderboard_by_sum("study_hours", period=period)
        title = f"🏆 رتبه‌بندی {'امروز' if period == 'today' else 'ماهانه'} بر اساس ساعت مطالعه"
        formatter = lambda r: f"📚 {fmt_num(r['total'])} ساعت"
    elif kind == "tests":
        rows = leaderboard_by_sum("tests_count", period=period)
        title = f"🏆 رتبه‌بندی {'امروز' if period == 'today' else 'ماهانه'} بر اساس تست"
        formatter = lambda r: f"📝 {int(r['total'])} تست"
    elif kind == "pages":
        rows = leaderboard_by_sum("pages_count", period=period)
        title = f"🏆 رتبه‌بندی {'امروز' if period == 'today' else 'ماهانه'} بر اساس صفحات"
        formatter = lambda r: f"📖 {int(r['total'])} صفحه"
    elif kind == "daily":
        return daily_leaderboard_text()
    else:
        rows = leaderboard_streak()
        title = "🔥 رتبه‌بندی بر اساس استریک"
        formatter = lambda item: f"🔥 {item[1]} روز"

    lines = [title, ""]
    if not rows:
        lines.append("فعلاً داده‌ای وجود ندارد.")
        return "\n".join(lines)

    for idx, row in enumerate(rows, 1):
        if kind == "streak":
            urow, total = row
            lines.append(f"{idx}) {user_display_name(urow)} — {formatter((urow, total))}")
        else:
            lines.append(f"{idx}) {user_display_name(row)} — {formatter(row)}")
    return "\n".join(lines)

def daily_leaderboard_text(date_str: Optional[str] = None) -> str:
    ds = date_str or today_str()
    rows = db_exec(
        """
        SELECT u.user_id, u.first_name, u.username,
               COALESCE(r.study_hours,0) AS hours,
               COALESCE(r.tests_count,0) AS tests,
               COALESCE(r.pages_count,0) AS pages
        FROM users u
        INNER JOIN reports r ON r.user_id = u.user_id AND r.report_date = ?
        WHERE u.user_id IN (SELECT user_id FROM allowed_users)
        ORDER BY hours DESC, tests DESC, pages DESC
        """,
        (ds,), fetchall=True,
    ) or []

    lines = [f"📅 رتبه‌بندی روزانه — <b>{ds}</b>\n"]
    if not rows:
        lines.append("هنوز هیچ گزارشی برای امروز ثبت نشده.")
        return "\n".join(lines)

    medals = ["🥇", "🥈", "🥉"]
    for idx, r in enumerate(rows, 1):
        medal = medals[idx - 1] if idx <= 3 else f"{idx})"
        name = user_display_name(r)
        lines.append(f"{medal} {name}\n   📚 {fmt_num(r['hours'])}h  📝 {r['tests']}  📖 {r['pages']}")
    return "\n".join(lines)

def send_daily_leaderboard():
    text = daily_leaderboard_text()
    rows = db_exec("SELECT user_id FROM allowed_users", fetchall=True) or []
    for r in rows:
        try:
            bot.send_message(int(r["user_id"]), text)
        except Exception:
            pass
        time_module.sleep(0.03)
    for g in get_all_managed_groups():
        try:
            bot.send_message(int(g["chat_id"]), text)
        except Exception:
            pass


# =========================
# Excel export / restore
# =========================

def export_excel_bytes() -> bytes:
    if Workbook is None:
        raise RuntimeError("openpyxl نصب نیست")

    fname = f"/tmp/study_bot_export_{int(datetime.now().timestamp())}.xlsx"
    wb = Workbook()

    ws = wb.active
    ws.title = "users"
    user_headers = [
        "user_id", "username", "first_name", "last_name", "role", "group_name", "created_at", "last_seen",
        "reminder_time", "reminders_enabled", "monthly_goal_hours", "monthly_goal_tests", "monthly_goal_pages",
        "monthly_goal_reports", "last_reminder_date", "is_banned", "ban_reason", "banned_at", "banned_by",
        "banned_until", "auto_ban_hits", "grace_until", "extra_required_channel", "unban_count",
    ]
    ws.append(user_headers)

    rows = db_exec("SELECT * FROM users ORDER BY user_id ASC", fetchall=True) or []
    for r in rows:
        ws.append([r[h] if h in r.keys() else None for h in user_headers])

    ws2 = wb.create_sheet("reports")
    report_headers = ["id", "user_id", "report_date", "study_hours", "tests_count", "pages_count", "subjects",
                       "notes", "created_at", "updated_at", "edited_by", "edit_count"]
    ws2.append(report_headers)
    rows = db_exec("SELECT * FROM reports ORDER BY user_id ASC, report_date ASC", fetchall=True) or []
    for r in rows:
        ws2.append([r[h] if h in r.keys() else None for h in report_headers])

    sheets = {
        "test_records": ["id", "user_id", "subject", "count", "created_at"],
        "allowed_users": ["user_id", "added_by", "added_at"],
        "settings": ["key", "value"],
        "user_state": ["user_id", "state", "data_json", "updated_at"],
        "audit_log": ["id", "actor_user_id", "action", "target_user_id", "detail", "created_at"],
        "managed_groups": ["chat_id", "chat_title", "added_by", "added_at"],
    }

    for sheet_name, headers in sheets.items():
        ws = wb.create_sheet(sheet_name)
        ws.append(headers)
        rows = db_exec(f"SELECT * FROM {sheet_name}", fetchall=True) or []
        for r in rows:
            ws.append([r[h] if h in r.keys() else None for h in headers])

    wb.save(fname)
    with open(fname, "rb") as f:
        data = f.read()
    try:
        os.remove(fname)
    except Exception:
        pass
    return data

def export_excel(message):
    try:
        data = export_excel_bytes()
        fname = f"study_bot_export_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
        bot.send_document(message.chat.id, (fname, data), caption="📤 خروجی اکسل کامل")
    except Exception as e:
        bot.send_message(message.chat.id, f"❌ خطا: {e}")

def wipe_restore_from_workbook(path: str):
    if load_workbook is None:
        raise RuntimeError("openpyxl is not installed")
    wb = load_workbook(path)
    required = {"users", "reports", "test_records", "allowed_users", "settings", "user_state", "audit_log"}
    missing = required - set(wb.sheetnames)
    if missing:
        raise RuntimeError(f"Missing sheets: {', '.join(sorted(missing))}")

    for tbl in ["audit_log", "user_state", "allowed_users", "test_records", "reports", "users", "settings"]:
        db_exec(f"DELETE FROM {tbl}")

    def rows_from_sheet(ws):
        headers = [c.value for c in ws[1]]
        for row in ws.iter_rows(min_row=2, values_only=True):
            if not row or all(v is None for v in row):
                continue
            yield dict(zip(headers, row))

    for rec in rows_from_sheet(wb["settings"]):
        if rec.get("key") is None:
            continue
        set_setting(str(rec["key"]), "" if rec.get("value") is None else str(rec["value"]))

    for rec in rows_from_sheet(wb["users"]):
        db_exec(
            """
            INSERT INTO users (
                user_id, username, first_name, last_name, role, group_name, created_at, last_seen,
                reminder_time, reminders_enabled, monthly_goal_hours, monthly_goal_tests,
                monthly_goal_pages, monthly_goal_reports, last_reminder_date, is_banned,
                ban_reason, banned_at, banned_by, banned_until, auto_ban_hits,
                grace_until, extra_required_channel, unban_count
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                int(rec.get("user_id") or 0), rec.get("username") or "", rec.get("first_name") or "",
                rec.get("last_name") or "", rec.get("role") or "student", rec.get("group_name") or "",
                rec.get("created_at") or "", rec.get("last_seen") or "", rec.get("reminder_time") or "21:00",
                int(rec.get("reminders_enabled") or 0), float(rec.get("monthly_goal_hours") or 0),
                int(rec.get("monthly_goal_tests") or 0), int(rec.get("monthly_goal_pages") or 0),
                int(rec.get("monthly_goal_reports") or 0), rec.get("last_reminder_date") or "",
                int(rec.get("is_banned") or 0), rec.get("ban_reason") or "", rec.get("banned_at") or "",
                rec.get("banned_by") if rec.get("banned_by") not in ("", None) else None,
                rec.get("banned_until") or "", int(rec.get("auto_ban_hits") or 0),
                rec.get("grace_until") or "", rec.get("extra_required_channel") or "",
                int(rec.get("unban_count") or 0),
            ),
        )

    for rec in rows_from_sheet(wb["reports"]):
        db_exec(
            """
            INSERT INTO reports (
                id, user_id, report_date, study_hours, tests_count, pages_count, subjects, notes,
                created_at, updated_at, edited_by, edit_count
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                int(rec.get("id") or 0), int(rec.get("user_id") or 0), rec.get("report_date") or today_str(),
                float(rec.get("study_hours") or 0), int(rec.get("tests_count") or 0), int(rec.get("pages_count") or 0),
                rec.get("subjects") or "", rec.get("notes") or "", rec.get("created_at") or "",
                rec.get("updated_at") or "",
                rec.get("edited_by") if rec.get("edited_by") not in ("", None) else None,
                int(rec.get("edit_count") or 0),
            ),
        )

    for rec in rows_from_sheet(wb["test_records"]):
        db_exec(
            "INSERT INTO test_records (id, user_id, subject, count, created_at) VALUES (?, ?, ?, ?, ?)",
            (int(rec.get("id") or 0), int(rec.get("user_id") or 0), rec.get("subject") or "",
             int(rec.get("count") or 0), rec.get("created_at") or ""),
        )

    for rec in rows_from_sheet(wb["allowed_users"]):
        db_exec(
            "INSERT INTO allowed_users (user_id, added_by, added_at) VALUES (?, ?, ?)",
            (int(rec.get("user_id") or 0),
             rec.get("added_by") if rec.get("added_by") not in ("", None) else None,
             rec.get("added_at") or ""),
        )

    for rec in rows_from_sheet(wb["user_state"]):
        db_exec(
            "INSERT INTO user_state (user_id, state, data_json, updated_at) VALUES (?, ?, ?, ?)",
            (int(rec.get("user_id") or 0), rec.get("state") or "", rec.get("data_json") or "{}",
             rec.get("updated_at") or ""),
        )

    for rec in rows_from_sheet(wb["audit_log"]):
        db_exec(
            "INSERT INTO audit_log (id, actor_user_id, action, target_user_id, detail, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (
                int(rec.get("id") or 0),
                rec.get("actor_user_id") if rec.get("actor_user_id") not in ("", None) else None,
                rec.get("action") or "",
                rec.get("target_user_id") if rec.get("target_user_id") not in ("", None) else None,
                rec.get("detail") or "", rec.get("created_at") or "",
            ),
        )

    if "managed_groups" in wb.sheetnames:
        for rec in rows_from_sheet(wb["managed_groups"]):
            if not rec.get("chat_id"):
                continue
            db_exec(
                "INSERT OR IGNORE INTO managed_groups (chat_id, chat_title, added_by, added_at) VALUES (?, ?, ?, ?)",
                (
                    int(rec.get("chat_id") or 0), rec.get("chat_title") or "",
                    rec.get("added_by") if rec.get("added_by") not in ("", None) else None,
                    rec.get("added_at") or "",
                ),
            )

    print("✅ بازیابی کامل با ستون‌های جدید انجام شد.")

def start_restore_flow(message):
    set_state(message.from_user.id, "restore_excel", {})
    bot.send_message(
        message.chat.id,
        "فایل اکسل کامل را بفرست.\n"
        "این فایل باید شیت‌های users, reports, test_records, allowed_users, settings, user_state, audit_log را داشته باشد.\n\n"
        "برای لغو: /cancel"
    )


# =========================
# Background worker
# =========================

def auto_unban_expired():
    rows = db_exec("SELECT user_id, banned_until FROM users WHERE is_banned=1 AND banned_until<>''", fetchall=True) or []
    today_iso = today_str()
    for r in rows:
        until = (r["banned_until"] or "").strip()
        if until and until <= today_iso:
            set_user_ban(int(r["user_id"]), False)
            try:
                bot.send_message(int(r["user_id"]), "✅ محرومیت شما به صورت خودکار برداشته شد.")
            except Exception:
                pass

def auto_ban_missed_users():
    if not autoban_is_enabled():
        return
    ban_days = get_auto_ban_days()
    users = db_exec("SELECT * FROM users WHERE (is_banned=0 OR is_banned IS NULL)", fetchall=True) or []

    for u in users:
        uid = int(u["user_id"])
        if is_admin(uid):
            continue
        if not is_allowed(uid):
            continue
        if is_in_grace_period(uid):
            continue

        miss = missed_days_since_last_report(uid)

        if miss >= 3:
            until = (today() + timedelta(days=ban_days)).isoformat()
            hits = int(u["auto_ban_hits"] or 0) + 1
            db_exec("UPDATE users SET auto_ban_hits=? WHERE user_id=?", (hits, uid))
            set_user_ban(
                uid, True,
                reason=f"ثبت گزارش به مدت {miss} روز انجام نشده است.",
                banned_by=None, banned_until=until,
            )
            try:
                bot.send_message(
                    uid,
                    f"⛔ شما به دلیل ثبت نکردن گزارش به مدت <b>{miss}</b> روز محروم شدید.\n⏳ پایان محرومیت: <b>{until}</b>"
                )
            except Exception:
                pass

def send_auto_backup():
    if Workbook is None:
        return
    try:
        data = export_excel_bytes()
        fname = f"backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
        caption = f"🔄 بکآپ خودکار — {now().strftime('%Y-%m-%d %H:%M')}"
        for admin_id in ADMIN_IDS:
            try:
                bot.send_document(admin_id, (fname, data), caption=caption)
            except Exception:
                pass
        set_setting("last_backup_time", dt_str())
    except Exception:
        pass

def reminder_worker():
    last_daily_lb_date = ""
    last_backup_hour = -1

    while True:
        try:
            current = now()
            today_iso = current.date().isoformat()
            hhmm = current.strftime("%H:%M")
            hour = current.hour

            auto_unban_expired()
            auto_ban_missed_users()

            if hhmm >= "23:59" and last_daily_lb_date != today_iso:
                last_daily_lb_date = today_iso
                set_setting("daily_lb_sent_date", today_iso)
                threading.Thread(target=send_daily_leaderboard, daemon=True).start()

            if hour % 3 == 0 and hour != last_backup_hour:
                last_backup_hour = hour
                threading.Thread(target=send_auto_backup, daemon=True).start()

            if hhmm >= "00:30":
                last_scold = get_setting("last_scold_date")
                if last_scold != today_iso:
                    threading.Thread(target=send_nightly_scold, daemon=True).start()
                    set_setting("last_scold_date", today_iso)

            users = db_exec(
                "SELECT user_id, reminder_time, reminders_enabled, last_reminder_date FROM users WHERE (is_banned=0 OR is_banned IS NULL)",
                fetchall=True,
            ) or []

            for u in users:
                uid = int(u["user_id"])
                if is_admin(uid):
                    continue
                if not is_allowed(uid):
                    continue
                if not int(u["reminders_enabled"] or 0):
                    continue
                if u["last_reminder_date"] == today_iso:
                    continue
                if not u["reminder_time"]:
                    continue
                try:
                    if hhmm >= u["reminder_time"] and not report_exists_today(uid):
                        ok, _ = is_member_of_required_channel(uid)
                        if not ok:
                            continue
                        bot.send_message(
                            uid,
                            "⏰ یادآوری ثبت گزارش:\n\nامروز هنوز گزارشت ثبت نشده. ثبتش کن تا استریکت حفظ شود.",
                            reply_markup=main_menu_kb(uid),
                        )
                        db_exec("UPDATE users SET last_reminder_date=? WHERE user_id=?", (today_iso, uid))
                except Exception:
                    pass

            time_module.sleep(60)
        except Exception:
            time_module.sleep(60)


# =========================
# Group commands (membership tracking + quiz, NO moderation)
# =========================

@bot.message_handler(commands=["groupstats"], chat_types=["group", "supergroup"])
def cmd_group_stats(message):
    chat_id = message.chat.id
    register_group(chat_id, message.chat.title or "", message.from_user.id)
    text = daily_leaderboard_text()
    bot.send_message(chat_id, text)


# =========================
# QUIZ SESSION SYSTEM
# =========================

def pick_question_for_user(session_id: int, user_id: int) -> Optional[sqlite3.Row]:
    """یک سوال رندوم که هنوز به این کاربر در این سشن داده نشده انتخاب می‌کند."""
    row = db_exec(
        """
        SELECT * FROM quizzes
        WHERE id NOT IN (
            SELECT question_id FROM quiz_round_assignments
            WHERE session_id=? AND user_id=?
        )
        ORDER BY RANDOM() LIMIT 1
        """,
        (session_id, user_id), fetchone=True,
    )
    if not row:
        # اگه سوال تکراری نشده باقی نمونده بود، هر سوالی رو انتخاب کن
        row = db_exec("SELECT * FROM quizzes ORDER BY RANDOM() LIMIT 1", fetchone=True)
    return row

def start_quiz_round(session_id: int):
    session = db_exec("SELECT * FROM quiz_sessions WHERE id=?", (session_id,), fetchone=True)
    if not session or session["status"] != "active":
        return
    round_num = int(session["current_round"]) + 1
    total_rounds = int(session["total_rounds"])
    if round_num > total_rounds:
        finalize_quiz_session(session_id)
        return

    db_exec("UPDATE quiz_sessions SET current_round=? WHERE id=?", (round_num, session_id))
    chat_id = int(session["chat_id"])
    users = db_exec("SELECT * FROM quiz_session_users WHERE session_id=?", (session_id,), fetchall=True) or []

    if not users:
        finalize_quiz_session(session_id)
        return

    for u in users:
        uid = int(u["user_id"])
        name = u["first_name"] or u["username"] or str(uid)
        q = pick_question_for_user(session_id, uid)
        if not q:
            continue
        options = json.loads(q["options"])
        kb = types.InlineKeyboardMarkup(row_width=1)
        for i, opt in enumerate(options):
            kb.add(types.InlineKeyboardButton(opt, callback_data=f"qzans:{session_id}:{round_num}:{uid}:{i}"))

        text = (
            f"🎯 سوال دور <b>{round_num}/{total_rounds}</b> برای {user_link(uid, name)}:\n\n{q['question']}"
        )
        try:
            sent = bot.send_message(chat_id, text, reply_markup=kb, parse_mode="HTML")
            db_exec(
                """
                INSERT INTO quiz_round_assignments
                (session_id, round_num, user_id, question_id, chat_id, message_id, answered)
                VALUES (?, ?, ?, ?, ?, ?, 0)
                """,
                (session_id, round_num, uid, q["id"], chat_id, sent.message_id),
            )
        except Exception as e:
            print(f"خطا در ارسال سوال کوییز: {e}")

def finalize_quiz_session(session_id: int):
    session = db_exec("SELECT * FROM quiz_sessions WHERE id=?", (session_id,), fetchone=True)
    if not session:
        return
    db_exec("UPDATE quiz_sessions SET status='finished' WHERE id=?", (session_id,))
    chat_id = int(session["chat_id"])

    users = db_exec("SELECT * FROM quiz_session_users WHERE session_id=?", (session_id,), fetchall=True) or []
    lines = ["🏁 <b>کوییز تمام شد!</b>\n\nنتیجه هرکس:\n"]
    for u in users:
        uid = int(u["user_id"])
        name = u["first_name"] or u["username"] or str(uid)
        stats = db_exec(
            """
            SELECT
              SUM(CASE WHEN answered=1 AND correct=1 THEN 1 ELSE 0 END) AS c,
              SUM(CASE WHEN answered=1 AND correct=0 THEN 1 ELSE 0 END) AS w,
              SUM(CASE WHEN answered=0 THEN 1 ELSE 0 END) AS u,
              COUNT(*) AS total
            FROM quiz_round_assignments WHERE session_id=? AND user_id=?
            """,
            (session_id, uid), fetchone=True,
        )
        c = int(stats["c"] or 0)
        w = int(stats["w"] or 0)
        unanswered = int(stats["u"] or 0)
        total = int(stats["total"] or 0)
        lines.append(f"👤 {user_link(uid, name)}: ✅ {c} درست | ❌ {w} غلط" + (f" | ⏳ {unanswered} بی‌پاسخ" if unanswered else "") + f" (از {total})")

        db_exec(
            "INSERT INTO user_quiz_history (user_id, session_id, chat_id, correct_count, wrong_count, total, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (uid, session_id, chat_id, c, w, total, dt_str()),
        )

    try:
        bot.send_message(chat_id, "\n".join(lines), parse_mode="HTML")
    except Exception as e:
        print(f"خطا در ارسال نتیجه کوییز: {e}")

def maybe_advance_round(session_id: int, round_num: int):
    remaining = db_exec(
        "SELECT COUNT(*) AS c FROM quiz_round_assignments WHERE session_id=? AND round_num=? AND answered=0",
        (session_id, round_num), fetchone=True,
    )["c"]
    if remaining == 0:
        start_quiz_round(session_id)

@bot.callback_query_handler(func=lambda call: call.data.startswith("qzans:"))
def cb_quiz_answer(call):
    try:
        _, session_id_s, round_num_s, user_id_s, choice_s = call.data.split(":")
        session_id, round_num, target_user_id, choice = int(session_id_s), int(round_num_s), int(user_id_s), int(choice_s)
    except Exception:
        return

    if call.from_user.id != target_user_id:
        bot.answer_callback_query(call.id, "این سوال برای شما نیست ❌", show_alert=True)
        return

    assignment = db_exec(
        "SELECT * FROM quiz_round_assignments WHERE session_id=? AND round_num=? AND user_id=? AND answered=0",
        (session_id, round_num, target_user_id), fetchone=True,
    )
    if not assignment:
        bot.answer_callback_query(call.id, "این سوال قبلاً پاسخ داده شده.", show_alert=True)
        return

    q = db_exec("SELECT * FROM quizzes WHERE id=?", (assignment["question_id"],), fetchone=True)
    if not q:
        bot.answer_callback_query(call.id, "سوال پیدا نشد.", show_alert=True)
        return

    correct_index = int(q["correct_index"])
    is_correct = 1 if choice == correct_index else 0
    db_exec(
        "UPDATE quiz_round_assignments SET answered=1, chosen_index=?, correct=?, answered_at=? WHERE id=?",
        (choice, is_correct, dt_str(), assignment["id"]),
    )

    session_user = db_exec(
        "SELECT * FROM quiz_session_users WHERE session_id=? AND user_id=?",
        (session_id, target_user_id), fetchone=True,
    )
    name = (session_user["first_name"] if session_user else "") or call.from_user.first_name or str(target_user_id)

    options = json.loads(q["options"])
    explanation = q["explanation"] or "توضیحی ثبت نشده."
    result_text = "✅ درست گفتی!" if is_correct else f"❌ اشتباه! جواب درست: {options[correct_index]}"

    try:
        bot.edit_message_text(
            chat_id=call.message.chat.id,
            message_id=call.message.message_id,
            text=(
                f"{call.message.html_text if hasattr(call.message, 'html_text') else call.message.text}\n\n"
                f"{result_text}\n\n💡 {explanation}\n\n🙋 این سوال برای: {user_link(target_user_id, name)} بود."
            ),
            reply_markup=None,
            parse_mode="HTML",
        )
    except Exception:
        pass

    bot.answer_callback_query(call.id, "ثبت شد ✅")
    maybe_advance_round(session_id, round_num)


# ---- /quiz setup wizard ----

def quiz_mode_kb(count: int):
    kb = types.InlineKeyboardMarkup()
    kb.add(
        types.InlineKeyboardButton("🎲 رندوم", callback_data=f"qzmode:random:{count}"),
        types.InlineKeyboardButton("✋ انتخاب دستی", callback_data=f"qzmode:manual:{count}:0"),
    )
    return kb

def quiz_manual_select_kb(chat_id: int, count: int, page: int, selected: List[int]):
    rows, total = get_group_members_page(chat_id, page, QUIZ_PAGE_SIZE)
    kb = types.InlineKeyboardMarkup(row_width=1)
    for r in rows:
        uid = int(r["user_id"])
        label = r["first_name"] or r["username"] or str(uid)
        mark = "✅ " if uid in selected else "▫️ "
        kb.add(types.InlineKeyboardButton(mark + label, callback_data=f"qzsel:{count}:{page}:{uid}"))

    nav = []
    if page > 0:
        nav.append(types.InlineKeyboardButton("◀️ قبلی", callback_data=f"qzpage:{count}:{page-1}"))
    if (page + 1) * QUIZ_PAGE_SIZE < total:
        nav.append(types.InlineKeyboardButton("بعدی ▶️", callback_data=f"qzpage:{count}:{page+1}"))
    if nav:
        kb.row(*nav)

    if selected:
        kb.add(types.InlineKeyboardButton(f"✅ تایید نهایی ({len(selected)} نفر)", callback_data=f"qzconfirm:{count}"))
    return kb

@bot.message_handler(commands=["quiz"], chat_types=["group", "supergroup"])
def cmd_quiz_setup(message):
    if not can_use_quiz(message.chat.id, message.from_user.id):
        bot.reply_to(message, "فقط ادمین ربات یا دستیاران کوییز این گروه می‌توانند کوییز شروع کنند.")
        return
    register_group(message.chat.id, message.chat.title or "", message.from_user.id)
    total_q = db_exec("SELECT COUNT(*) AS c FROM quizzes", fetchone=True)["c"]
    if not total_q:
        bot.reply_to(message, "هنوز هیچ سوالی در بانک سوالات نیست. با /addquiz در چت خصوصی با ربات سوال اضافه کن.")
        return
    set_state(message.from_user.id, "quiz_setup_count", {"chat_id": message.chat.id})
    bot.reply_to(message, "چند سوال برای هر نفر بپرسم؟ یک عدد بفرست. مثال: 3")

def try_handle_quiz_group_text(message) -> bool:
    """در گروه فقط برای گام عددیِ ویزارد کوییز استفاده می‌شود."""
    uid = message.from_user.id
    st = get_state(uid)
    if not st or st["state"] != "quiz_setup_count":
        return False
    data = st["data"] or {}
    if int(data.get("chat_id", 0)) != message.chat.id:
        return False
    if not can_use_quiz(message.chat.id, uid):
        return False

    count = safe_int(normalize_text(message.text or ""), None)
    if count is None or count <= 0:
        bot.reply_to(message, "یک عدد معتبر بزرگ‌تر از صفر بفرست.")
        return True

    clear_state(uid)
    bot.reply_to(message, f"باشه، هر نفر <b>{count}</b> سوال جواب می‌دهد.\nحالا افراد را چطور انتخاب کنم؟", reply_markup=quiz_mode_kb(count))
    return True

@bot.callback_query_handler(func=lambda call: call.data.startswith("qzmode:"))
def cb_quiz_mode(call):
    if not can_use_quiz(call.message.chat.id, call.from_user.id):
        bot.answer_callback_query(call.id, "دسترسی نداری.", show_alert=True)
        return
    parts = call.data.split(":")
    mode = parts[1]
    count = int(parts[2])
    chat_id = call.message.chat.id

    if mode == "random":
        set_state(call.from_user.id, "quiz_random_n", {"chat_id": chat_id, "count": count})
        bot.edit_message_text(
            "چند نفر رندوم شرکت کنند؟ عدد بفرست.", chat_id=chat_id, message_id=call.message.message_id
        )
        bot.answer_callback_query(call.id)
        return

    if mode == "manual":
        page = int(parts[3]) if len(parts) > 3 else 0
        kb = quiz_manual_select_kb(chat_id, count, page, [])
        bot.edit_message_text(
            "افراد موردنظر را انتخاب کن (چند نفر می‌توانی بزنی):",
            chat_id=chat_id, message_id=call.message.message_id, reply_markup=kb,
        )
        bot.answer_callback_query(call.id)

@bot.callback_query_handler(func=lambda call: call.data.startswith("qzpage:"))
def cb_quiz_page(call):
    _, count_s, page_s = call.data.split(":")
    count, page = int(count_s), int(page_s)
    chat_id = call.message.chat.id
    if not can_use_quiz(chat_id, call.from_user.id):
        bot.answer_callback_query(call.id, "دسترسی نداری.", show_alert=True)
        return
    # انتخاب‌های فعلی رو از دکمه‌های موجود می‌خوانیم (چک‌شده‌ها)
    selected = []
    if call.message.reply_markup:
        for row in call.message.reply_markup.keyboard:
            for btn in row:
                if btn.text.startswith("✅ ") and btn.callback_data and btn.callback_data.startswith("qzsel:"):
                    selected.append(int(btn.callback_data.split(":")[3]))
    kb = quiz_manual_select_kb(chat_id, count, page, selected)
    try:
        bot.edit_message_reply_markup(chat_id, call.message.message_id, reply_markup=kb)
    except Exception:
        pass
    bot.answer_callback_query(call.id)

@bot.callback_query_handler(func=lambda call: call.data.startswith("qzsel:"))
def cb_quiz_select(call):
    _, count_s, page_s, uid_s = call.data.split(":")
    count, page, uid = int(count_s), int(page_s), int(uid_s)
    chat_id = call.message.chat.id
    if not can_use_quiz(chat_id, call.from_user.id):
        bot.answer_callback_query(call.id, "دسترسی نداری.", show_alert=True)
        return

    selected = set()
    if call.message.reply_markup:
        for row in call.message.reply_markup.keyboard:
            for btn in row:
                if btn.text.startswith("✅ ") and btn.callback_data and btn.callback_data.startswith("qzsel:"):
                    selected.add(int(btn.callback_data.split(":")[3]))

    if uid in selected:
        selected.discard(uid)
    else:
        selected.add(uid)

    kb = quiz_manual_select_kb(chat_id, count, page, list(selected))
    try:
        bot.edit_message_reply_markup(chat_id, call.message.message_id, reply_markup=kb)
    except Exception:
        pass
    bot.answer_callback_query(call.id)

@bot.callback_query_handler(func=lambda call: call.data.startswith("qzconfirm:"))
def cb_quiz_confirm(call):
    count = int(call.data.split(":")[1])
    chat_id = call.message.chat.id
    if not can_use_quiz(chat_id, call.from_user.id):
        bot.answer_callback_query(call.id, "دسترسی نداری.", show_alert=True)
        return

    selected = []
    if call.message.reply_markup:
        for row in call.message.reply_markup.keyboard:
            for btn in row:
                if btn.text.startswith("✅ ") and btn.callback_data and btn.callback_data.startswith("qzsel:"):
                    selected.append(int(btn.callback_data.split(":")[3]))

    if not selected:
        bot.answer_callback_query(call.id, "حداقل یک نفر را انتخاب کن.", show_alert=True)
        return

    try:
        bot.edit_message_text("✅ لیست نهایی شد، در حال شروع کوییز...", chat_id=chat_id, message_id=call.message.message_id)
    except Exception:
        pass
    bot.answer_callback_query(call.id)
    launch_quiz_session(chat_id, call.from_user.id, count, selected)

def launch_quiz_session(chat_id: int, created_by: int, count: int, user_ids: List[int]):
    db_exec(
        "INSERT INTO quiz_sessions (chat_id, created_by, total_rounds, current_round, status, created_at) VALUES (?, ?, ?, 0, 'active', ?)",
        (chat_id, created_by, count, dt_str()),
    )
    session_id = db_exec("SELECT last_insert_rowid() AS id", fetchone=True)["id"]

    names = []
    for uid in user_ids:
        member = db_exec("SELECT * FROM group_members WHERE chat_id=? AND user_id=?", (chat_id, uid), fetchone=True)
        name = (member["first_name"] if member else "") or ""
        username = member["username"] if member else ""
        db_exec(
            "INSERT OR IGNORE INTO quiz_session_users (session_id, user_id, first_name, username) VALUES (?, ?, ?, ?)",
            (session_id, uid, name, username),
        )
        names.append(user_link(uid, name or str(uid)))

    try:
        bot.send_message(
            chat_id,
            f"🎯 کوییز شروع شد!\nهر نفر <b>{count}</b> سوال جواب می‌دهد.\nشرکت‌کنندگان:\n" + "\n".join(names),
            parse_mode="HTML",
        )
    except Exception:
        pass

    start_quiz_round(session_id)

@bot.message_handler(commands=["quizrandom"], chat_types=["group", "supergroup"])
def cmd_quiz_random_shortcut(message):
    """میانبر: /quizrandom <تعداد_سوال> <تعداد_نفر>"""
    if not can_use_quiz(message.chat.id, message.from_user.id):
        bot.reply_to(message, "دسترسی نداری.")
        return
    args = message.text.split()
    if len(args) != 3 or not args[1].isdigit() or not args[2].isdigit():
        bot.reply_to(message, "استفاده: /quizrandom <تعداد سوال هرنفر> <تعداد افراد>")
        return
    count, n = int(args[1]), int(args[2])
    member_ids = get_group_member_ids(message.chat.id)
    if not member_ids:
        bot.reply_to(message, "هنوز عضوی از گروه شناسایی نشده (باید حداقل یک پیام در گروه بدهند).")
        return
    n = min(n, len(member_ids))
    chosen = random.sample(member_ids, n)
    launch_quiz_session(message.chat.id, message.from_user.id, count, chosen)


# =========================
# Document handler (JSON quiz upload / Excel restore)
# =========================

@bot.message_handler(content_types=["document"])
def on_document(message):
    uid = message.from_user.id
    st = get_state(uid)
    doc = message.document
    file_name = (doc.file_name or "").lower()

    if st and st["state"] == "upload_quiz":
        if not is_quiz_admin_anywhere(uid):
            return
        if not file_name.endswith(".json"):
            bot.reply_to(message, "❌ فقط فایل JSON مجاز است.\n\n" + quiz_upload_instructions())
            return
        try:
            file_info = bot.get_file(doc.file_id)
            downloaded = bot.download_file(file_info.file_path)
            data = json.loads(downloaded.decode("utf-8"))
            added = add_quiz_items_from_data(data, uid)
            clear_state(uid)
            if added:
                bot.send_message(
                    message.chat.id,
                    f"✅ {added} سوال با موفقیت اضافه شد.\n\nحالا می‌توانید در گروه با /quiz استفاده کنید.\nبرای دیدن/مدیریت سوالات خودت: /quizlist",
                    reply_markup=admin_kb() if is_admin(uid) else None,
                )
            else:
                bot.send_message(message.chat.id, "⚠️ هیچ سوال معتبری در فایل پیدا نشد.\n\n" + quiz_upload_instructions())
        except json.JSONDecodeError as e:
            bot.reply_to(message, f"❌ فایل JSON معتبر نیست.\nخطا: {str(e)}\n\n" + quiz_upload_instructions())
        except Exception as e:
            clear_state(uid)
            bot.reply_to(message, f"❌ خطا: {str(e)}")
        return

    if st and st["state"] == "restore_excel":
        if not is_admin(uid):
            return
        if not file_name.endswith((".xlsx", ".xlsm")):
            bot.reply_to(message, "❌ فقط فایل اکسل ارسال کنید.")
            return
        try:
            file_info = bot.get_file(doc.file_id)
            downloaded = bot.download_file(file_info.file_path)
            temp_name = f"/tmp/restore_{uid}_{int(datetime.now().timestamp())}.xlsx"
            with open(temp_name, "wb") as f:
                f.write(downloaded)

            wipe_restore_from_workbook(temp_name)
            clear_state(uid)

            def do_broadcast():
                time_module.sleep(2)
                broadcast_to_all_including_banned("🔄 اطلاعات ربات بازیابی شد.\n\nلطفاً /start بزنید.")

            threading.Thread(target=do_broadcast, daemon=True).start()

            bot.send_message(message.chat.id, "✅ بازیابی با موفقیت انجام شد.", reply_markup=admin_kb())
            try:
                os.remove(temp_name)
            except Exception:
                pass

            kb = types.InlineKeyboardMarkup()
            kb.add(
                types.InlineKeyboardButton("❌ نه، محرومیت خودکار اعمال نشود", callback_data="restoreautoban:no"),
                types.InlineKeyboardButton("✅ بله، طبق این اطلاعات محروم شوند", callback_data="restoreautoban:yes"),
            )
            bot.send_message(
                message.chat.id,
                "⚠️ این بک‌آپ ممکن است قدیمی باشد. آیا سیستم محرومیت خودکار بر اساس تاریخ آخرین گزارشِ همین "
                "اطلاعات، کاربران را محروم کند؟\n\nتوصیه می‌شود «نه» را بزنی.",
                reply_markup=kb,
            )
        except Exception as e:
            clear_state(uid)
            bot.send_message(message.chat.id, f"❌ خطا در بازیابی: {e}", reply_markup=admin_kb())
        return

    if is_admin(uid):
        bot.reply_to(message, "این فایل در این مرحله استفاده نمی‌شود.")

@bot.callback_query_handler(func=lambda call: call.data.startswith("restoreautoban:"))
def cb_restore_autoban(call):
    if not is_admin(call.from_user.id):
        bot.answer_callback_query(call.id, "دسترسی نداری.", show_alert=True)
        return
    choice = call.data.split(":", 1)[1]
    if choice == "no":
        set_setting("autoban_enabled", "0")
        text = "🚦 محرومیت خودکار غیرفعال شد. هر وقت خواستی از پنل ادمین («🚦 وضعیت محرومیت خودکار») دوباره فعالش کن."
    else:
        set_setting("autoban_enabled", "1")
        text = "🚦 محرومیت خودکار فعال ماند/شد."
    try:
        bot.edit_message_text(text, chat_id=call.message.chat.id, message_id=call.message.message_id)
    except Exception:
        bot.send_message(call.message.chat.id, text)
    bot.answer_callback_query(call.id)


# =========================
# Callback query handlers (leaderboard / unban)
# =========================

@bot.callback_query_handler(func=lambda call: call.data.startswith("lb:"))
def cb_leaderboard(call):
    if not is_allowed(call.from_user.id) and not is_admin(call.from_user.id):
        try:
            bot.answer_callback_query(call.id, "دسترسی ندارید.", show_alert=True)
        except Exception:
            pass
        return
    kind = call.data.split(":", 1)[1]
    txt = daily_leaderboard_text() if kind == "daily" else leaderboard_text(kind)
    try:
        bot.answer_callback_query(call.id)
    except Exception:
        pass
    bot.send_message(call.message.chat.id, txt, reply_markup=main_menu_kb(call.from_user.id))

@bot.callback_query_handler(func=lambda call: call.data.startswith("unban:"))
def cb_unban(call):
    if not is_admin(call.from_user.id):
        try:
            bot.answer_callback_query(call.id, "فقط ادمین می‌تواند این کار را کند.", show_alert=True)
        except Exception:
            pass
        return
    try:
        target_id = int(call.data.split(":", 1)[1])
    except Exception:
        bot.answer_callback_query(call.id, "خطا در پردازش.", show_alert=True)
        return

    set_user_ban(target_id, False, banned_by=call.from_user.id)
    try:
        bot.send_message(target_id, "✅ محرومیت شما توسط ادمین برداشته شد. می‌توانی دوباره از ربات استفاده کنی.")
    except Exception:
        pass
    try:
        bot.answer_callback_query(call.id, f"کاربر {target_id} آزاد شد.")
        bot.edit_message_reply_markup(call.message.chat.id, call.message.message_id, reply_markup=None)
        u = get_user(target_id)
        bot.send_message(
            call.message.chat.id,
            f"✅ کاربر <b>{user_display_name(u) if u else target_id}</b> از محرومیت آزاد شد.",
            reply_markup=admin_kb(),
        )
    except Exception:
        pass
    audit(call.from_user.id, "manual_unban", target_id, "via inline button")


# =========================
# Banned users management (paginated + staged batch unban)
# =========================

def banned_mgmt_kb():
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True)
    kb.row("🔓 بخشش همه", "🚪 اعمال کانال تنبیه همگانی")
    kb.row("👀 لیست دوباره", "↩️ بازگشت به پنل ادمین")
    return kb

def show_banned_users_page(chat_id: int, page: int = 0):
    total = db_exec("SELECT COUNT(*) AS c FROM users WHERE is_banned=1", fetchone=True)["c"]
    rows = db_exec(
        "SELECT * FROM users WHERE is_banned=1 ORDER BY banned_at DESC LIMIT ? OFFSET ?",
        (BANNED_PAGE_SIZE, page * BANNED_PAGE_SIZE), fetchall=True,
    ) or []

    if not rows and page == 0:
        bot.send_message(chat_id, "هیچ کاربر محرومی وجود ندارد.", reply_markup=admin_kb())
        return

    lines = [f"👀 کاربران محروم (صفحه {page+1} از {max(1, -(-total // BANNED_PAGE_SIZE))}):\n"]
    for r in rows:
        until = r["banned_until"] or "نامشخص"
        extra = r["extra_required_channel"] or "—"
        grace = r["grace_until"] or "—"
        lines.append(
            f"• <b>{r['user_id']}</b> — {user_display_name(r)}\n"
            f"   دلیل: {r['ban_reason'] or '—'}\n"
            f"   تا: {until} | کانال تنبیه: {extra}\n"
            f"   مهلت بخشش: {grace}"
        )

    kb = types.InlineKeyboardMarkup()
    nav = []
    if page > 0:
        nav.append(types.InlineKeyboardButton("◀️ قبلی", callback_data=f"bpage:{page-1}"))
    if (page + 1) * BANNED_PAGE_SIZE < total:
        nav.append(types.InlineKeyboardButton("بعدی ▶️", callback_data=f"bpage:{page+1}"))
    if nav:
        kb.row(*nav)

    bot.send_message(chat_id, "\n".join(lines), reply_markup=kb if nav else None)
    bot.send_message(chat_id, "برای مدیریت محرومان از منوی زیر استفاده کن:", reply_markup=banned_mgmt_kb())

@bot.callback_query_handler(func=lambda call: call.data.startswith("bpage:"))
def cb_banned_page(call):
    if not is_admin(call.from_user.id):
        bot.answer_callback_query(call.id, "دسترسی نداری.", show_alert=True)
        return
    page = int(call.data.split(":", 1)[1])
    bot.answer_callback_query(call.id)
    show_banned_users_page(call.message.chat.id, page)

def show_banned_users(message):
    show_banned_users_page(message.chat.id, 0)

def unban_all_users(actor_id: int) -> int:
    rows = db_exec("SELECT user_id FROM users WHERE is_banned=1", fetchall=True) or []
    for r in rows:
        set_user_ban(int(r["user_id"]), False, banned_by=actor_id)
        try:
            bot.send_message(int(r["user_id"]), "✅ محرومیت شما توسط ادمین برداشته شد.")
        except Exception:
            pass
    return len(rows)


# =========================
# Main text handler
# =========================

def handle_quiz_admin_only_state(message) -> bool:
    """گیت جداگانه برای دستیاران کوییزی که در لیست کاربران مجاز عمومی نیستند:
    فقط برای گام‌های 'upload_quiz' و 'delete_quiz_pick' اجازه می‌دهد بدون
    عبور از access_gate عمومی ادامه بدهند."""
    uid = message.from_user.id
    if is_allowed(uid):
        return False  # کاربران مجاز از مسیر عادی access_gate رد می‌شوند
    st = get_state(uid)
    if not st or st["state"] not in ("upload_quiz", "delete_quiz_pick"):
        return False
    if not is_quiz_admin_anywhere(uid):
        return False
    return handle_simple_state(message)


@bot.message_handler(content_types=["text"])
def main_text_handler(message):
    if message.chat.type in ("group", "supergroup"):
        track_group_member(message.chat.id, message.from_user)

        # فقط ادمین کلی می‌تواند دستیار کوییز اضافه کند (با ریپلای)
        if is_admin(message.from_user.id) and message.reply_to_message and normalize_text(message.text) == QUIZ_ADMIN_SET_PHRASE:
            target = message.reply_to_message.from_user
            if not target.is_bot:
                track_group_member(message.chat.id, target)
                if is_quiz_admin(message.chat.id, target.id):
                    remove_quiz_admin(message.chat.id, target.id)
                    bot.reply_to(message, f"❌ {user_link(target.id, target.first_name)} از دستیاران کوییز حذف شد.", parse_mode="HTML")
                else:
                    add_quiz_admin(message.chat.id, target.id, message.from_user.id)
                    bot.reply_to(message, f"✅ {user_link(target.id, target.first_name)} حالا دستیار کوییز است.", parse_mode="HTML")
            return

        if try_handle_quiz_group_text(message):
            return

        return

    # دستیاران کوییزی که مجاز عمومی نیستند، برای ادامه‌ی ویزارد آپلود/حذف سوال
    # نباید پشت access_gate عمومی گیر کنند.
    if handle_quiz_admin_only_state(message):
        return

    if not access_gate(message):
        return

    text = normalize_text(message.text)

    if text == "📝 آپلود تست":
        if is_admin(message.from_user.id):
            start_quiz_upload_flow(message)
            return
        bot.send_message(message.chat.id, "دسترسی ادمین نداری.")
        return

    if text == "👀 مشاهده محرومان":
        if not is_admin(message.from_user.id):
            bot.send_message(message.chat.id, "دسترسی ادمین نداری.")
            return
        set_state(message.from_user.id, "banned_management", {})
        show_banned_users(message)
        return

    if text == "🔓 آزاد کردن همه":
        if not is_admin(message.from_user.id):
            bot.send_message(message.chat.id, "دسترسی ادمین نداری.")
            return
        kb = types.InlineKeyboardMarkup()
        kb.add(
            types.InlineKeyboardButton("✅ بله، همه را آزاد کن", callback_data="unbanall:yes"),
            types.InlineKeyboardButton("❌ انصراف", callback_data="unbanall:no"),
        )
        bot.send_message(message.chat.id, "⚠️ مطمئنی می‌خواهی همه محروم‌شده‌ها را آزاد کنی؟", reply_markup=kb)
        return

    if text == "📢 تنظیم کانال تنبیه":
        if not is_admin(message.from_user.id):
            bot.send_message(message.chat.id, "دسترسی ادمین نداری.")
            return
        set_state(message.from_user.id, "set_punishment_channel_global", {})
        bot.send_message(message.chat.id, "آیدی کانال تنبیه همگانی را بفرست (مثل @channel یا -100xxxxxxxx):\n\nبرای لغو: /cancel")
        return

    if text == "🚦 وضعیت محرومیت خودکار":
        if not is_admin(message.from_user.id):
            bot.send_message(message.chat.id, "دسترسی ادمین نداری.")
            return
        new_val = "0" if autoban_is_enabled() else "1"
        set_setting("autoban_enabled", new_val)
        bot.send_message(
            message.chat.id,
            f"🚦 محرومیت خودکار الان: <b>{'فعال' if new_val=='1' else 'غیرفعال'}</b>",
            reply_markup=admin_kb(),
        )
        return

    if handle_simple_state(message):
        return

    # منوی اصلی کاربر
    if text == "📚 ثبت گزارش امروز":
        if report_exists_today(message.from_user.id):
            bot.send_message(message.chat.id, "گزارش امروز قبلاً ثبت شده؛ حالا می‌توانی ویرایشش کنی.")
        start_daily_report_flow(message)
        return

    if text == "✏️ ویرایش گزارش امروز":
        if not report_exists_today(message.from_user.id):
            bot.send_message(message.chat.id, "برای امروز هنوز گزارشی ثبت نشده. اول ثبتش کن.")
            return
        start_daily_report_flow(message)
        return

    if text == "📊 آمار من":
        show_my_stats(message)
        return
    if text == "🏆 رتبه‌بندی":
        bot.send_message(message.chat.id, "رتبه‌بندی را انتخاب کن:", reply_markup=leaderboard_inline())
        return
    if text == "🎯 اهداف ماهانه":
        show_goals(message)
        return
    if text == "🔥 استریک":
        show_streak(message)
        return
    if text == "📝 ثبت رکورد تست":
        set_state(message.from_user.id, "test_subject", {})
        bot.send_message(message.chat.id, "درس/موضوع تست را بفرست. مثلا: زیست\n\nبرای لغو: /cancel")
        return
    if text == "📅 گزارش‌های قبلی":
        show_last_reports(message)
        return
    if text == "⚙️ تنظیمات":
        bot.send_message(message.chat.id, "تنظیمات:", reply_markup=settings_kb())
        return
    if text == "❓ راهنما":
        cmd_help(message)
        return
    if text == "↩️ بازگشت":
        bot.send_message(message.chat.id, "بازگشت به منوی اصلی:", reply_markup=main_menu_kb(message.from_user.id))
        return
    if text == "⏰ تنظیم ساعت یادآوری":
        set_state(message.from_user.id, "reminder_time", {})
        bot.send_message(message.chat.id, "ساعت یادآوری را به فرم 24 ساعته بفرست. مثال: 21:30\n\nبرای لغو: /cancel")
        return
    if text == "🔔 روشن/خاموش یادآوری":
        toggle_reminders(message)
        return
    if text == "👥 تنظیم گروه":
        set_state(message.from_user.id, "group_name", {})
        bot.send_message(message.chat.id, "نام گروه/کلاس را بفرست. مثال: پزشکی 1404\n\nبرای لغو: /cancel")
        return
    if text == "🎯 تنظیم هدف ماهانه":
        set_state(message.from_user.id, "goal_hours", {})
        bot.send_message(message.chat.id, "هدف ماهانهٔ ساعت مطالعه را بفرست. مثال: 120\n\nبرای لغو: /cancel")
        return
    if text == "🛠 پنل ادمین":
        if is_admin(message.from_user.id):
            bot.send_message(message.chat.id, "پنل ادمین:", reply_markup=admin_kb())
        else:
            bot.send_message(message.chat.id, "دسترسی ادمین نداری.")
        return

    # منوی ادمین
    if is_admin(message.from_user.id):
        if text == "📣 ارسال پیام همگانی":
            start_broadcast_flow(message)
            return
        if text == "📤 خروجی اکسل":
            export_excel(message)
            return
        if text == "🔄 بازیابی اطلاعات":
            start_restore_flow(message)
            return
        if text == "👥 لیست کاربران":
            show_users_list(message)
            return
        if text == "✅ افزودن کاربر مجاز":
            start_allow_add_flow(message)
            return
        if text == "❌ حذف کاربر مجاز":
            start_allow_remove_flow(message)
            return
        if text == "📢 تنظیم کانال اجباری":
            start_channel_flow(message)
            return
        if text == "⛔ تنظیم مدت محرومیت":
            start_ban_duration_flow(message)
            return
        if text == "🔎 ادیت گزارش کاربر":
            start_user_search_for_edit(message)
            return
        if text == "📊 آمار کل":
            show_global_stats(message)
            return
        if text == "🔓 آزاد کردن کاربر":
            start_unban_flow(message)
            return
        if text == "🗑 حذف تست":
            start_delete_quiz_flow(message)
            return
        bot.send_message(message.chat.id, "دستور ناشناخته است.", reply_markup=admin_kb())
        return

    bot.send_message(message.chat.id, "دستور را از منو انتخاب کن یا /help را بزن.", reply_markup=main_menu_kb(message.from_user.id))


@bot.callback_query_handler(func=lambda call: call.data.startswith("unbanall:"))
def cb_unban_all(call):
    if not is_admin(call.from_user.id):
        bot.answer_callback_query(call.id, "دسترسی نداری.", show_alert=True)
        return
    choice = call.data.split(":", 1)[1]
    if choice == "no":
        try:
            bot.edit_message_text("لغو شد.", chat_id=call.message.chat.id, message_id=call.message.message_id)
        except Exception:
            pass
        bot.answer_callback_query(call.id)
        return
    n = unban_all_users(call.from_user.id)
    try:
        bot.edit_message_text(f"✅ {n} کاربر آزاد شدند.", chat_id=call.message.chat.id, message_id=call.message.message_id)
    except Exception:
        bot.send_message(call.message.chat.id, f"✅ {n} کاربر آزاد شدند.")
    bot.answer_callback_query(call.id)


# =========================
# State-driven flows (simple one-step)
# =========================

def handle_simple_state(message) -> bool:
    uid = message.from_user.id
    st = get_state(uid)
    if not st or not st["state"]:
        return False

    state = st["state"]
    text = normalize_text(message.text or "")

    if text == "/cancel":
        cancel_flow(uid, message.chat.id)
        return True

    # ── Quiz question-bank states: available to the main admin AND to any
    #    quiz admin, but strictly scoped to their own questions. Handled
    #    before the general admin-only gate below. ──
    if state == "upload_quiz":
        if not is_quiz_admin_anywhere(uid):
            return False
        if text.startswith("/"):
            return False
        cleaned = text.strip()
        if cleaned.startswith("```"):
            cleaned = cleaned.strip("`").strip()
            if cleaned.lower().startswith("json"):
                cleaned = cleaned[4:].strip()
        try:
            data = json.loads(cleaned)
        except json.JSONDecodeError:
            bot.reply_to(message, "❌ این متن JSON معتبر نیست.\n\n" + quiz_upload_instructions())
            return True
        added = add_quiz_items_from_data(data, uid)
        clear_state(uid)
        if added:
            msg = f"✅ {added} سوال با موفقیت اضافه شد.\n\nبرای دیدن/مدیریت سوالات خودت: /quizlist"
        else:
            msg = "⚠️ هیچ سوال معتبری در متن پیدا نشد.\n\n" + quiz_upload_instructions()
        bot.send_message(message.chat.id, msg, reply_markup=admin_kb() if is_admin(uid) else None)
        return True

    if state == "delete_quiz_pick":
        if not is_quiz_admin_anywhere(uid):
            return False
        qid = safe_int(text, None)
        if qid is None or qid <= 0:
            bot.reply_to(message, "آیدی عددی معتبر بفرست.")
            return True
        row = db_exec("SELECT id, added_by FROM quizzes WHERE id=?", (qid,), fetchone=True)
        if not row:
            bot.reply_to(message, "سوالی با این آیدی پیدا نشد.")
            clear_state(uid)
            return True
        if not is_admin(uid) and int(row["added_by"] or 0) != uid:
            bot.reply_to(message, "❌ این سوال مال تو نیست؛ فقط می‌توانی سوالاتی که خودت اضافه کردی را حذف کنی.")
            clear_state(uid)
            return True
        db_exec("DELETE FROM quizzes WHERE id=?", (qid,))
        clear_state(uid)
        bot.send_message(message.chat.id, f"✅ سوال #{qid} حذف شد.", reply_markup=admin_kb() if is_admin(uid) else None)
        return True

    if state == "banned_management":
        if text == "👀 لیست دوباره":
            show_banned_users(message)
            return True
        if text == "🔓 بخشش همه":
            n = unban_all_users(uid)
            bot.send_message(message.chat.id, f"✅ {n} کاربر بخشیده شدند.", reply_markup=admin_kb())
            clear_state(uid)
            return True
        if text == "🚪 اعمال کانال تنبیه همگانی":
            set_state(uid, "set_punishment_channel_global", {})
            bot.send_message(message.chat.id, "آیدی کانال تنبیه را بفرست (مثل @channel یا -100123456789)\n\nبرای لغو: /cancel")
            return True
        if text == "↩️ بازگشت به پنل ادمین":
            clear_state(uid)
            bot.send_message(message.chat.id, "پنل ادمین:", reply_markup=admin_kb())
            return True
        return False

    if state == "set_punishment_channel_global":
        ch = text.strip()
        set_setting("punishment_channel_id", ch)
        banned_rows = db_exec("SELECT user_id FROM users WHERE is_banned=1", fetchall=True) or []
        db_exec("UPDATE users SET extra_required_channel=? WHERE is_banned=1", (ch,))

        link = get_punishment_channel_link() or f"https://t.me/{ch.strip('@')}"
        sent = 0
        for r in banned_rows:
            target_id = int(r["user_id"])
            kb = types.InlineKeyboardMarkup()
            kb.add(types.InlineKeyboardButton("عضویت در کانال تنبیه", url=link))
            try:
                bot.send_message(
                    target_id,
                    f"⛔ برای بخشیده شدن از محرومیت، باید عضو این کانال شوید:\n<b>{ch}</b>",
                    reply_markup=kb,
                )
                sent += 1
            except Exception:
                pass

        clear_state(uid)
        bot.send_message(
            message.chat.id,
            f"✅ کانال تنبیه روی <b>{ch}</b> تنظیم شد و برای <b>{sent}</b> کاربر محروم پیام ارسال شد.",
            reply_markup=admin_kb(),
        )
        return True

    if state == "report_flow":
        return handle_report_flow(message, st)

    if state == "test_subject":
        if not text:
            bot.reply_to(message, "موضوع را بفرست.")
            return True
        set_state(uid, "test_count", {"subject": text})
        bot.reply_to(message, "تعداد تست را بفرست. مثلا: 250")
        return True

    if state == "test_count":
        count = safe_int(text, None)
        if count is None or count <= 0:
            bot.reply_to(message, "عدد معتبر و بزرگ‌تر از صفر بفرست.")
            return True
        subject = (st["data"] or {}).get("subject", "")
        add_test_record(uid, subject, count)
        existing = get_report(uid, today_str())
        if existing:
            save_report(
                uid, today_str(), float(existing["study_hours"] or 0),
                int(existing["tests_count"] or 0) + int(count), int(existing["pages_count"] or 0),
                (existing["subjects"] or subject or ""), (existing["notes"] or ""), editor_id=uid,
            )
        else:
            save_report(uid, today_str(), 0, count, 0, subject, "ثبت رکورد تست", editor_id=uid)
        clear_state(uid)
        bot.send_message(
            message.chat.id,
            f"✅ رکورد تست ثبت شد.\n\n📘 درس: <b>{subject}</b>\n📝 تعداد: <b>{count}</b>",
            reply_markup=main_menu_kb(uid),
        )
        return True

    if state == "reminder_time":
        if not is_valid_time(text):
            bot.reply_to(message, "فرمت درست نیست. نمونه درست: 21:30")
            return True
        db_exec("UPDATE users SET reminder_time=?, reminders_enabled=1 WHERE user_id=?", (text, uid))
        clear_state(uid)
        bot.send_message(message.chat.id, f"✅ ساعت یادآوری روی <b>{text}</b> تنظیم شد.", reply_markup=main_menu_kb(uid))
        return True

    if state == "group_name":
        db_exec("UPDATE users SET group_name=? WHERE user_id=?", (text, uid))
        clear_state(uid)
        bot.send_message(message.chat.id, f"✅ گروه/کلاس شما روی <b>{text}</b> ثبت شد.", reply_markup=main_menu_kb(uid))
        return True

    if state == "goal_hours":
        hours = safe_float(text, None)
        if hours is None or hours < 0:
            bot.reply_to(message, "عدد معتبر بفرست. مثال: 120")
            return True
        set_state(uid, "goal_tests", {"monthly_goal_hours": hours})
        bot.reply_to(message, "هدف ماهانهٔ تست را بفرست. مثال: 3000")
        return True

    if state == "goal_tests":
        tests = safe_int(text, None)
        if tests is None or tests < 0:
            bot.reply_to(message, "عدد معتبر بفرست. مثال: 3000")
            return True
        data = st["data"] or {}
        data["monthly_goal_tests"] = tests
        set_state(uid, "goal_pages", data)
        bot.reply_to(message, "هدف ماهانهٔ صفحات را بفرست. اگر لازم نداری 0 بفرست.")
        return True

    if state == "goal_pages":
        pages = safe_int(text, None)
        if pages is None or pages < 0:
            bot.reply_to(message, "عدد معتبر بفرست. مثال: 500")
            return True
        data = st["data"] or {}
        data["monthly_goal_pages"] = pages
        set_state(uid, "goal_reports", data)
        bot.reply_to(message, "هدف ماهانهٔ تعداد گزارش را بفرست. مثال: 25")
        return True

    if state == "goal_reports":
        reports_goal = safe_int(text, None)
        if reports_goal is None or reports_goal < 0:
            bot.reply_to(message, "عدد معتبر بفرست. مثال: 25")
            return True
        data = st["data"] or {}
        data["monthly_goal_reports"] = reports_goal
        db_exec(
            "UPDATE users SET monthly_goal_hours=?, monthly_goal_tests=?, monthly_goal_pages=?, monthly_goal_reports=? WHERE user_id=?",
            (float(data.get("monthly_goal_hours", 0)), int(data.get("monthly_goal_tests", 0)),
             int(data.get("monthly_goal_pages", 0)), int(data.get("monthly_goal_reports", 0)), uid),
        )
        clear_state(uid)
        bot.send_message(message.chat.id, "✅ اهداف ماهانه ثبت شد.", reply_markup=main_menu_kb(uid))
        return True

    # ── Admin-only states below ──
    if not is_admin(uid):
        return False

    if state == "allow_add":
        ids = parse_id_list(text)
        if not ids:
            bot.reply_to(message, "آیدی عددی معتبر پیدا نشد.")
            return True
        add_allowed_users(ids, uid)
        clear_state(uid)
        bot.send_message(message.chat.id, f"✅ {len(ids)} کاربر به لیست مجاز اضافه شد.", reply_markup=admin_kb())
        return True

    if state == "allow_remove":
        ids = parse_id_list(text)
        if not ids:
            bot.reply_to(message, "آیدی عددی معتبر پیدا نشد.")
            return True
        remove_allowed_users(ids, uid)
        clear_state(uid)
        bot.send_message(message.chat.id, f"✅ {len(ids)} کاربر از لیست مجاز حذف شد.", reply_markup=admin_kb())
        return True

    if state == "channel_cfg":
        raw = text
        channel_id = raw
        channel_link = ""
        if "|" in raw:
            left, right = [x.strip() for x in raw.split("|", 1)]
            channel_id = left
            channel_link = right
        set_setting("required_channel_id", channel_id)
        if channel_link:
            set_setting("required_channel_link", channel_link)
        clear_state(uid)
        bot.send_message(message.chat.id, "✅ کانال اجباری ثبت شد.", reply_markup=admin_kb())
        return True

    if state == "ban_days":
        days = safe_int(text, None)
        if days is None or days <= 0:
            bot.reply_to(message, "عدد معتبر بفرست.")
            return True
        set_setting("auto_ban_days", str(days))
        clear_state(uid)
        bot.send_message(
            message.chat.id,
            f"✅ مدت محرومیت خودکار روی <b>{days}</b> روز تنظیم شد.\n"
            f"⚠️ کاربران پس از <b>۳</b> روز گزارش ندادن برای <b>{days}</b> روز محروم می‌شوند.",
            reply_markup=admin_kb(),
        )
        return True

    if state == "broadcast":
        clear_state(uid)
        sent, failed = broadcast_to_all(text)
        bot.send_message(message.chat.id, f"✅ ارسال شد.\n\n👥 موفق: {sent}\n❌ ناموفق: {failed}", reply_markup=admin_kb())
        return True

    if state == "admin_find_user":
        rows = search_users(text, limit=10)
        if not rows:
            bot.reply_to(message, "کاربری پیدا نشد.")
            return True
        lines = ["🔎 نتایج جستجو:\n"]
        for r in rows:
            lines.append(
                f"• <b>{r['user_id']}</b> — {user_display_name(r)}"
                f" | مجاز: {'بله' if is_allowed(int(r['user_id'])) else 'خیر'}"
                f" | بن: {'بله' if int(r['is_banned'] or 0) == 1 else 'خیر'}"
            )
        lines.append("\nآیدی عددی دقیق کاربر موردنظر را بفرست.")
        set_state(uid, "admin_pick_user", {"matches": [int(r["user_id"]) for r in rows]})
        bot.send_message(message.chat.id, "\n".join(lines))
        return True

    if state == "admin_pick_user":
        target = safe_int(text, None)
        data = st["data"] or {}
        matches = data.get("matches", [])
        if target is None or target <= 0:
            bot.reply_to(message, "آیدی عددی معتبر بفرست.")
            return True
        if matches and target not in matches:
            bot.send_message(message.chat.id, "این آیدی در نتایج قبلی نبود، اما ادامه می‌دهم.")
        if not user_exists(target):
            bot.send_message(message.chat.id, "این کاربر در دیتابیس پیدا نشد.")
            clear_state(uid)
            return True
        set_state(uid, "admin_pick_date", {"target_user_id": target})
        bot.send_message(message.chat.id, "تاریخ گزارش را به شکل YYYY-MM-DD بفرست. اگر برای امروز است، بنویس today.\n\nبرای لغو: /cancel")
        return True

    if state == "admin_pick_date":
        target_user_id = int((st["data"] or {}).get("target_user_id", 0))
        if not target_user_id:
            clear_state(uid)
            bot.reply_to(message, "خطا در کاربر هدف.")
            return True
        rdate = today_str() if text.lower() == "today" else text
        if not is_valid_date(rdate):
            bot.reply_to(message, "تاریخ معتبر نیست. نمونه: 2026-06-09")
            return True
        start_daily_report_flow(message, target_user_id=target_user_id, report_date=rdate)
        return True

    if state == "admin_unban_search":
        data = st["data"] or {}
        staged = data.get("staged", [])
        rows = search_users(text, limit=10)
        banned_rows = [r for r in rows if int(r["is_banned"] or 0) == 1]
        if not banned_rows:
            if not rows:
                bot.reply_to(message, "کاربری پیدا نشد.")
                return True
            banned_rows = rows

        kb = types.InlineKeyboardMarkup(row_width=1)
        for r in banned_rows:
            rid = int(r["user_id"])
            mark = "✅ " if rid in staged else ""
            kb.add(types.InlineKeyboardButton(f"{mark}{user_display_name(r)} ({rid})", callback_data=f"ubstage:{rid}"))
        if staged:
            kb.add(types.InlineKeyboardButton(f"✅ ارسال و آزادسازی ({len(staged)} نفر)", callback_data="ubsend"))

        bot.send_message(
            message.chat.id,
            "🔎 نتایج جستجو — با تپ روی هرکدام به لیست آزادسازی اضافه/حذف می‌شود:",
            reply_markup=kb,
        )
        return True

    return False


@bot.callback_query_handler(func=lambda call: call.data.startswith("ubstage:"))
def cb_unban_stage(call):
    if not is_admin(call.from_user.id):
        bot.answer_callback_query(call.id, "دسترسی نداری.", show_alert=True)
        return
    target_id = int(call.data.split(":", 1)[1])
    st = get_state(call.from_user.id) or {"state": "admin_unban_search", "data": {}}
    data = st["data"] or {}
    staged = set(data.get("staged", []))
    if target_id in staged:
        staged.discard(target_id)
    else:
        staged.add(target_id)
    data["staged"] = list(staged)
    set_state(call.from_user.id, "admin_unban_search", data)

    # rebuild keyboard
    kb = types.InlineKeyboardMarkup(row_width=1)
    if call.message.reply_markup:
        for row in call.message.reply_markup.keyboard:
            for btn in row:
                if btn.callback_data and btn.callback_data.startswith("ubstage:"):
                    rid = int(btn.callback_data.split(":")[1])
                    label = btn.text.replace("✅ ", "")
                    mark = "✅ " if rid in staged else ""
                    kb.add(types.InlineKeyboardButton(f"{mark}{label}", callback_data=f"ubstage:{rid}"))
    if staged:
        kb.add(types.InlineKeyboardButton(f"✅ ارسال و آزادسازی ({len(staged)} نفر)", callback_data="ubsend"))

    try:
        bot.edit_message_reply_markup(call.message.chat.id, call.message.message_id, reply_markup=kb)
    except Exception:
        pass
    bot.answer_callback_query(call.id)

@bot.callback_query_handler(func=lambda call: call.data == "ubsend")
def cb_unban_send(call):
    if not is_admin(call.from_user.id):
        bot.answer_callback_query(call.id, "دسترسی نداری.", show_alert=True)
        return
    st = get_state(call.from_user.id)
    staged = (st["data"].get("staged") if st else None) or []
    if not staged:
        bot.answer_callback_query(call.id, "لیست خالی است.", show_alert=True)
        return
    for target_id in staged:
        set_user_ban(int(target_id), False, banned_by=call.from_user.id)
        try:
            bot.send_message(int(target_id), "✅ محرومیت شما توسط ادمین برداشته شد.")
        except Exception:
            pass
    clear_state(call.from_user.id)
    try:
        bot.edit_message_text(f"✅ {len(staged)} کاربر آزاد شدند.", chat_id=call.message.chat.id, message_id=call.message.message_id)
    except Exception:
        bot.send_message(call.message.chat.id, f"✅ {len(staged)} کاربر آزاد شدند.")
    bot.answer_callback_query(call.id)


# =========================
# Commands
# =========================

@app.route("/")
def home():
    return "Study Report Bot Running", 200

def send_start_menu(message):
    u = get_user(message.from_user.id)
    greeting = f"سلام {message.from_user.first_name or ''} 👋\n\nاین ربات برای ثبت گزارشکار روزانه و پیگیری مطالعه ساخته شده."
    if u and u["group_name"]:
        greeting += f"\n\n👥 گروه شما: <b>{u['group_name']}</b>"
    bot.send_message(message.chat.id, greeting, reply_markup=main_menu_kb(message.from_user.id))

@bot.message_handler(commands=["start"])
def cmd_start(message):
    if message.chat.type in ("group", "supergroup"):
        chat_id = message.chat.id
        register_group(chat_id, message.chat.title or "", message.from_user.id)
        bot.send_message(
            chat_id,
            "ربات مطالعه فعال شد ✅\n\n"
            "دستورات کوییز:\n"
            "/quiz — شروع کوییز (تعداد سوال هرنفر + انتخاب رندوم یا دستی)\n"
            "/quizrandom <تعداد سوال> <تعداد نفر> — میانبر کوییز رندوم\n"
            "/setquizadmin — (ریپلای روی پیام کسی) او را دستیار کوییز می‌کند\n"
            "/groupstats — رتبه‌بندی امروز",
        )
        return
    if is_quiz_admin_anywhere(message.from_user.id) and not is_allowed(message.from_user.id) and not is_admin(message.from_user.id):
        bot.send_message(
            message.chat.id,
            "سلام 👋 تو دستیار کوییز هستی و می‌تونی بانک سوالات رو مدیریت کنی:\n\n"
            "/addquiz — افزودن سوال (فایل JSON یا متن JSON)\n"
            "/quizlist — دیدن سوالاتی که خودت اضافه کردی\n"
            "/delquiz — حذف یکی از سوالات خودت",
        )
        return
    if not access_gate(message):
        return
    send_start_menu(message)

@bot.message_handler(commands=["help"])
def cmd_help(message):
    if is_quiz_admin_anywhere(message.from_user.id) and not is_allowed(message.from_user.id) and not is_admin(message.from_user.id):
        bot.send_message(
            message.chat.id,
            "📖 <b>راهنمای دستیار کوییز</b>\n\n"
            "/addquiz — افزودن سوال به بانک کوییز (فایل JSON یا متن JSON، تک یا چندتایی)\n"
            "/quizlist — دیدن سوالاتی که خودت اضافه کردی\n"
            "/delquiz — حذف یکی از سوالات خودت (فقط سوالات خودت)\n\n"
            "برای شروع کوییز در گروه: /quiz یا /quizrandom",
        )
        return
    if not access_gate(message):
        return
    text = (
        "📖 <b>راهنمای کامل ربات</b>\n\n"
        "🔹 <b>دستورات اصلی کاربران:</b>\n"
        "📚 ثبت گزارش امروز → ثبت یا ویرایش گزارش روزانه\n"
        "✏️ ویرایش گزارش امروز → ویرایش مستقیم گزارش امروز\n"
        "📊 آمار من → آمار امروز، هفته، ماه + اهداف\n"
        "🏆 رتبه‌بندی → رتبه‌بندی بر اساس ساعت، تست، استریک و صفحات\n"
        "🎯 اهداف ماهانه → تنظیم اهداف ماهانه\n"
        "🔥 استریک → نمایش استریک فعلی و بهترین رکورد\n"
        "📝 ثبت رکورد تست → ثبت تعداد تست در درس خاص\n"
        "📅 گزارش‌های قبلی → ۱۰ گزارش آخر\n"
        "⚙️ تنظیمات → تنظیم یادآوری، گروه، هدف\n\n"
        "🔹 <b>کوییز در گروه:</b>\n"
        "/quiz → شروع ویزارد کوییز (تعداد سوال هرنفر، بعد رندوم یا انتخاب دستی از لیست اعضا)\n"
        "/quizrandom &lt;تعداد سوال&gt; &lt;تعداد نفر&gt; → میانبر سریع\n"
        "/setquizadmin یا ریپلای + «تنظیم دکتر ناسا» → افزودن/حذف دستیار کوییز\n\n"
        "🔹 <b>بانک سوالات کوییز (خصوصی با ربات):</b>\n"
        "/addquiz → افزودن سوال (فایل JSON یا متن JSON)؛ دستیاران فقط سوالات خودشان را می‌بینند/حذف می‌کنند، ادمین اصلی همه را می‌بیند\n"
        "/quizlist → دیدن سوالات\n"
        "/delquiz → حذف یک سوال\n\n"
        "🔹 <b>دستورات ادمین اصلی:</b>\n"
        "📣 ارسال پیام همگانی، 👥 مدیریت کاربران، 🔄 بازیابی/بک‌آپ\n\n"
        "برای لغو هر فرایند در حال اجرا:\n→ /cancel"
    )
    bot.send_message(message.chat.id, text, reply_markup=main_menu_kb(message.from_user.id), parse_mode="HTML")

@bot.message_handler(commands=["cancel"])
def cmd_cancel(message):
    uid = message.from_user.id
    if not is_admin(uid) and not is_allowed(uid) and not is_quiz_admin_anywhere(uid):
        return
    clear_state(uid)
    if is_allowed(uid) or is_admin(uid):
        bot.send_message(message.chat.id, "لغو شد.", reply_markup=main_menu_kb(uid))
    else:
        bot.send_message(message.chat.id, "لغو شد.")

@bot.message_handler(commands=["admin"])
def cmd_admin(message):
    if not access_gate(message, require_channel=False):
        return
    if not is_admin(message.from_user.id):
        bot.send_message(message.chat.id, "دسترسی ادمین نداری.", reply_markup=main_menu_kb(message.from_user.id))
        return
    bot.send_message(message.chat.id, "پنل ادمین:", reply_markup=admin_kb())

@bot.message_handler(commands=["stats"])
def cmd_stats(message):
    if not access_gate(message):
        return
    show_my_stats(message)

@bot.message_handler(commands=["streak"])
def cmd_streak(message):
    if not access_gate(message):
        return
    show_streak(message)

@bot.message_handler(commands=["goals"])
def cmd_goals(message):
    if not access_gate(message):
        return
    show_goals(message)

@bot.message_handler(commands=["reports"])
def cmd_reports(message):
    if not access_gate(message):
        return
    show_last_reports(message)

@bot.message_handler(commands=["leaderboard"])
def cmd_leaderboard(message):
    if not access_gate(message):
        return
    bot.send_message(message.chat.id, "رتبه‌بندی را انتخاب کن:", reply_markup=leaderboard_inline())


@bot.message_handler(content_types=["photo", "audio", "video", "voice", "sticker"])
def non_text(message):
    if message.chat.type in ("group", "supergroup"):
        return
    if not access_gate(message, require_channel=False):
        return
    bot.reply_to(message, "لطفاً از متن استفاده کن.")


# =========================
# Start
# =========================

init_db()

def polling():
    bot.infinity_polling(timeout=60, long_polling_timeout=60, skip_pending=True)

if __name__ == "__main__":
    threading.Thread(target=reminder_worker, daemon=True).start()
    threading.Thread(target=polling, daemon=True).start()
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)
