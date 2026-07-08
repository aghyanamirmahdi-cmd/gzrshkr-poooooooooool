```python
# -*- coding: utf-8 -*-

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
# تنظیمات و نمونه‌های مشترک
# =========================
from config import (
    BOT_TOKEN, ADMIN_IDS, TZ, DB_PATH,
    DEFAULT_REQUIRED_CHANNEL, DEFAULT_REQUIRED_CHANNEL_LINK,
    DEFAULT_AUTO_BAN_DAYS, BANNED_PAGE_SIZE
)

bot = telebot.TeleBot(BOT_TOKEN, parse_mode="HTML")
app = Flask(__name__)

db_lock = threading.Lock()
conn = sqlite3.connect(DB_PATH, check_same_thread=False)
conn.row_factory = sqlite3.Row

# =========================
# دیکشنری دکمه‌های منو
# =========================

MENU_BUTTONS = {
    "report_today": "📚 ثبت/ویرایش گزارش",
    "my_stats": "📊 آمار من",
    "leaderboard": "🏆 رتبه‌بندی",
    "goals": "🎯 اهداف ماهانه",
    "streak": "🔥 استریک",
    "add_test": "📝 ثبت رکورد تست",
    "prev_reports": "📅 گزارش‌های قبلی",
    "settings": "⚙️ تنظیمات",
    "help": "❓ راهنما",
    "back": "↩️ بازگشت",
    "admin_panel": "🛠 پنل ادمین",
}

ADMIN_BUTTONS = {
    "broadcast": "📣 ارسال پیام همگانی",
    "export_excel": "📤 خروجی اکسل",
    "backup_tests": "📤 بک‌آپ تست‌ها",
    "upload_quiz": "📤 آپلود سوالات",
    "restore": "🔄 بازیابی اطلاعات",
    "restore_merge": "🔁 بازیابی ادغامی",
    "reset": "🗑 ریست ربات",
    "users_list": "👥 لیست کاربران",
    "add_allowed": "✅ افزودن کاربر مجاز",
    "remove_allowed": "❌ حذف کاربر مجاز",
    "set_channel": "📢 تنظیم کانال اجباری",
    "remove_channel": "🗑 حذف کانال اجباری",
    "set_ban_days": "⛔ تنظیم مدت محرومیت",
    "view_banned": "👀 مشاهده محرومان",
    "unban_all": "🔓 آزاد کردن همه",
    "edit_user_report": "🔎 ادیت گزارش کاربر",
    "unban_user": "🔓 آزاد کردن کاربر",
    "global_stats": "📊 آمار کل",
    "manage_admins": "👤 مدیریت دستیاران",
    "toggle_autoban": "🚦 وضعیت محرومیت خودکار",
    "back": "↩️ بازگشت",
}

SETTINGS_BUTTONS = {
    "set_reminder": "⏰ تنظیم ساعت یادآوری",
    "toggle_reminder": "🔔 روشن/خاموش یادآوری",
    "set_group": "👥 تنظیم گروه",
    "set_goal": "🎯 تنظیم هدف ماهانه",
    "back": "↩️ بازگشت",
}

QUIZ_BUTTONS = {
    "upload": "📝 آپلود سوال",
    "delete": "🗑 حذف سوال",
    "list": "📚 لیست سوالات",
    "add_subject": "➕ درس جدید",
    "list_subjects": "📊 لیست درس‌ها",
    "back": "↩️ بازگشت",
}

# =========================
# توابع دیتابیس و یوتیلیتی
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
        auto_ban_hits INTEGER DEFAULT 0,
        hide_from_leaderboard INTEGER DEFAULT 0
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
        hide_tests INTEGER DEFAULT 0,
        hide_pages INTEGER DEFAULT 0,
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
    db_exec("""
    CREATE TABLE IF NOT EXISTS managed_groups (
        chat_id INTEGER PRIMARY KEY,
        chat_title TEXT DEFAULT '',
        added_by INTEGER DEFAULT NULL,
        added_at TEXT DEFAULT ''
    )
    """)

    # ایجاد جداول کوییز (محلی)
    init_quiz_tables(db_exec)

    ensure_column("users", "banned_until TEXT DEFAULT ''", "banned_until")
    ensure_column("users", "auto_ban_hits INTEGER DEFAULT 0", "auto_ban_hits")
    ensure_column("users", "hide_from_leaderboard INTEGER DEFAULT 0", "hide_from_leaderboard")
    ensure_column("reports", "updated_at TEXT DEFAULT ''", "updated_at")
    ensure_column("reports", "edited_by INTEGER DEFAULT NULL", "edited_by")
    ensure_column("reports", "edit_count INTEGER DEFAULT 0", "edit_count")
    ensure_column("reports", "hide_tests INTEGER DEFAULT 0", "hide_tests")
    ensure_column("reports", "hide_pages INTEGER DEFAULT 0", "hide_pages")
    ensure_column("users", "grace_until TEXT DEFAULT ''", "grace_until")
    ensure_column("users", "unban_count INTEGER DEFAULT 0", "unban_count")

    _set_setting_if_missing("required_channel_id", DEFAULT_REQUIRED_CHANNEL)
    _set_setting_if_missing("required_channel_link", DEFAULT_REQUIRED_CHANNEL_LINK)
    _set_setting_if_missing("auto_ban_days", str(DEFAULT_AUTO_BAN_DAYS))
    _set_setting_if_missing("daily_lb_sent_date", "")
    _set_setting_if_missing("last_backup_time", "")
    _set_setting_if_missing("last_scold_date", "")
    _set_setting_if_missing("autoban_enabled", "1")

def _set_setting_if_missing(key: str, value: str):
    row = db_exec("SELECT value FROM settings WHERE key=?", (key,), fetchone=True)
    if not row:
        db_exec("INSERT INTO settings (key, value) VALUES (?, ?)", (key, value))

def init_quiz_tables(db_exec):
    """ایجاد جداول مورد نیاز سیستم کوییز (محلی)"""
    db_exec("""
    CREATE TABLE IF NOT EXISTS quizzes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        subject TEXT DEFAULT 'عمومی',
        question TEXT NOT NULL,
        options TEXT NOT NULL,
        correct_index INTEGER NOT NULL,
        explanation TEXT DEFAULT '',
        added_by INTEGER DEFAULT NULL,
        added_at TEXT DEFAULT ''
    )
    """)
    db_exec("""
    CREATE TABLE IF NOT EXISTS subjects (
        name TEXT PRIMARY KEY,
        created_at TEXT DEFAULT ''
    )
    """)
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
        subject TEXT DEFAULT NULL,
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
# تبدیل تاریخ میلادی به شمسی
# =========================

def gregorian_to_jalali(gy: int, gm: int, gd: int) -> str:
    try:
        import jdatetime
        jd = jdatetime.date.fromgregorian(day=gd, month=gm, year=gy)
        return f"{jd.year}-{jd.month:02d}-{jd.day:02d}"
    except ImportError:
        return f"{gy}-{gm:02d}-{gd:02d}"

def to_jalali(date_obj: date) -> str:
    return gregorian_to_jalali(date_obj.year, date_obj.month, date_obj.day)

def to_jalali_str(date_str: str) -> str:
    try:
        d = date.fromisoformat(date_str)
        return to_jalali(d)
    except Exception:
        return date_str

# =========================
# مدیریت کاربران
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
    if not banned:
        db_exec("UPDATE users SET grace_until=? WHERE user_id=?",
                ((today() + timedelta(days=3)).isoformat(), user_id))
        db_exec("UPDATE users SET unban_count=COALESCE(unban_count,0)+1 WHERE user_id=?", (user_id,))

    db_exec(
        """
        UPDATE users
        SET is_banned=?, ban_reason=?, banned_at=?, banned_by=?, banned_until=?,
            auto_ban_hits=CASE WHEN ?=1 THEN auto_ban_hits ELSE 0 END
        WHERE user_id=?
        """,
        (
            1 if banned else 0,
            reason if banned else "",
            dt_str() if banned else "",
            banned_by if banned else None,
            banned_until if banned else "",
            1 if banned else 0,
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
        until_display = to_jalali_str(until) if until else "نامشخص"

        text = "⛔ شما محروم هستید و فعلاً دسترسی ندارید."
        if reason:
            text += f"\n\nدلیل: <b>{reason}</b>"
        if until:
            text += f"\n⏳ پایان محرومیت: <b>{until_display}</b>"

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
# کیبوردها
# =========================

def main_menu_kb(user_id: int):
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True)
    kb.row(MENU_BUTTONS["report_today"])
    kb.row(MENU_BUTTONS["my_stats"], MENU_BUTTONS["leaderboard"])
    kb.row(MENU_BUTTONS["goals"], MENU_BUTTONS["streak"])
    kb.row(MENU_BUTTONS["add_test"], MENU_BUTTONS["prev_reports"])
    kb.row(MENU_BUTTONS["settings"], MENU_BUTTONS["help"])
    if is_admin(user_id):
        kb.row(MENU_BUTTONS["admin_panel"])
    return kb

def report_date_kb():
    """کیبورد انتخاب تاریخ گزارش"""
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True)
    today_d = today()
    yesterday = today_d - timedelta(days=1)
    tomorrow = today_d + timedelta(days=1)
    
    kb.row(
        f"📅 روز قبل ({to_jalali(yesterday)})",
        f"📅 امروز ({to_jalali(today_d)})",
        f"📅 روز بعد ({to_jalali(tomorrow)})"
    )
    kb.row("↩️ انصراف")
    return kb

def settings_kb():
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True)
    kb.row(SETTINGS_BUTTONS["set_reminder"], SETTINGS_BUTTONS["toggle_reminder"])
    kb.row(SETTINGS_BUTTONS["set_group"], SETTINGS_BUTTONS["set_goal"])
    kb.row(SETTINGS_BUTTONS["back"])
    return kb

def admin_kb():
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)
    kb.row(ADMIN_BUTTONS["broadcast"], ADMIN_BUTTONS["export_excel"])
    kb.row(ADMIN_BUTTONS["backup_tests"], ADMIN_BUTTONS["upload_quiz"])
    kb.row(ADMIN_BUTTONS["restore"], ADMIN_BUTTONS["restore_merge"])
    kb.row(ADMIN_BUTTONS["reset"], ADMIN_BUTTONS["users_list"])
    kb.row(ADMIN_BUTTONS["add_allowed"], ADMIN_BUTTONS["remove_allowed"])
    kb.row(ADMIN_BUTTONS["set_channel"], ADMIN_BUTTONS["remove_channel"])
    kb.row(ADMIN_BUTTONS["set_ban_days"], ADMIN_BUTTONS["view_banned"])
    kb.row(ADMIN_BUTTONS["unban_all"], ADMIN_BUTTONS["edit_user_report"])
    kb.row(ADMIN_BUTTONS["unban_user"], ADMIN_BUTTONS["global_stats"])
    kb.row(ADMIN_BUTTONS["manage_admins"], ADMIN_BUTTONS["toggle_autoban"])
    kb.row(ADMIN_BUTTONS["back"])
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
# وضعیت‌ها (state)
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
    bot.send_message(chat_id, "✅ فرایند لغو شد.", reply_markup=main_menu_kb(user_id))

# =========================
# مدیریت گزارش‌ها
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
                 subjects: str, notes: str, editor_id: Optional[int] = None,
                 hide_tests: int = 0, hide_pages: int = 0):
    existing = get_report(user_id, report_date)
    if existing:
        db_exec(
            """
            UPDATE reports
            SET study_hours=?, tests_count=?, pages_count=?, subjects=?, notes=?,
                updated_at=?, edited_by=?, edit_count=COALESCE(edit_count,0)+1,
                hide_tests=?, hide_pages=?
            WHERE user_id=? AND report_date=?
            """,
            (study_hours, tests_count, pages_count, subjects, notes, dt_str(), editor_id,
             hide_tests, hide_pages, user_id, report_date),
        )
        action = "report_edit"
    else:
        db_exec(
            """
            INSERT INTO reports (user_id, report_date, study_hours, tests_count, pages_count,
                subjects, notes, created_at, updated_at, edited_by, edit_count,
                hide_tests, hide_pages)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (user_id, report_date, study_hours, tests_count, pages_count, subjects, notes,
             dt_str(), dt_str(), editor_id, 0, hide_tests, hide_pages),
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
               created_at, updated_at, edited_by, edit_count, hide_tests, hide_pages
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
# مدیریت گروه‌ها
# =========================

def register_group(chat_id: int, chat_title: str, added_by: int):
    db_exec(
        """
        INSERT INTO managed_groups (chat_id, chat_title, added_by, added_at)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(chat_id) DO UPDATE SET chat_title=excluded.chat_title
        """,
        (chat_id, chat_title, added_by, dt_str()),
    )

def get_all_managed_groups():
    return db_exec("SELECT * FROM managed_groups", fetchall=True) or []

# =========================
# جریان گزارش (با انتخاب تاریخ)
# =========================

REPORT_STEP_ORDER = [
    ("study_hours", "⏰ تعداد ساعت مطالعه را بفرست. مثال: 4.5"),
    ("tests_count", "📝 تعداد تست را بفرست.\nاگر نمی‌خواهی در رنکینگ تست نمایش داده شوی، گزینه «🙈 دوست ندارم» را بزن."),
    ("pages_count", "📖 تعداد صفحات مطالعه را بفرست.\nاگر نمی‌خواهی در رنکینگ صفحات نمایش داده شوی، گزینه «🙈 دوست ندارم» را بزن."),
    ("subjects", "📚 درس‌هایی که کار کردی را بنویس. مثال: زیست، فیزیولوژی\n\nاگر نداری فقط یک خط تیره بفرست."),
    ("notes", "💬 توضیح اضافه اگر داری بفرست. اگر نداری یک خط تیره بفرست."),
]

def start_daily_report_flow(message, *, target_user_id: Optional[int] = None, report_date: Optional[str] = None):
    """شروع جریان گزارش با تاریخ مشخص"""
    uid = target_user_id or message.from_user.id
    
    # جلوگیری قطعی از ثبت گزارش در گروه
    if message.chat.type in ("group", "supergroup"):
        bot.send_message(
            message.chat.id,
            "⛔ ثبت و ویرایش گزارش مطالعه **فقط در چت خصوصی** با ربات امکان‌پذیره.\n\n"
            "لطفاً در پیام خصوصی (PM) با ربات شروع کن.",
            reply_markup=main_menu_kb(uid) if is_allowed(uid) else None
        )
        return

    rdate = report_date or today_str()
    rdate_jalali = to_jalali_str(rdate)

    existing = get_report(uid, rdate)
    data = {
        "mode": "edit" if existing else "create",
        "target_user_id": uid,
        "report_date": rdate,
        "step_index": 0,
        "study_hours": float(existing["study_hours"] or 0) if existing else 0,
        "tests_count": int(existing["tests_count"] or 0) if existing else 0,
        "pages_count": int(existing["pages_count"] or 0) if existing else 0,
        "subjects": existing["subjects"] if existing else "",
        "notes": existing["notes"] if existing else "",
        "hide_tests": int(existing["hide_tests"] or 0) if existing else 0,
        "hide_pages": int(existing["hide_pages"] or 0) if existing else 0,
    }
    
    set_state(message.from_user.id, "report_flow", data)
    
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True)
    kb.row("🙈 دوست ندارم")
    kb.row("لغو")
    
    title = "ویرایش" if existing else "ثبت"
    prefix = f"📝 فرایند {title} گزارش برای <b>{rdate_jalali}</b> شروع شد.\n\n"
    if existing:
        prefix = f"📝 ویرایش گزارش <b>{rdate_jalali}</b>\n\n"
    
    bot.send_message(
        message.chat.id,
        prefix + REPORT_STEP_ORDER[0][1] + "\n\nبرای لغو: /cancel",
        reply_markup=kb,
    )

def handle_report_flow(message, st: Dict[str, Any]) -> bool:
    # بررسی مجدد گروه: اگر کاربر در گروه باشد، فرایند متوقف شود
    if message.chat.type in ("group", "supergroup"):
        cancel_flow(message.from_user.id, message.chat.id)
        bot.reply_to(
            message,
            "⛔ ثبت گزارش **فقط در چت خصوصی** با ربات کار می‌کند.\n\n"
            "جریان ثبت گزارش لغو شد. لطفاً در چت خصوصی دوباره تلاش کنید."
        )
        return True
    
    data = st["data"] or {}
    step_index = int(data.get("step_index", 0))
    
    # اگر همه مراحل پر شده، گزارش رو ذخیره کن
    if step_index >= len(REPORT_STEP_ORDER):
        target_user_id = int(data["target_user_id"])
        report_date = data["report_date"]
        
        save_report(
            target_user_id,
            report_date,
            float(data.get("study_hours", 0)),
            int(data.get("tests_count", 0)),
            int(data.get("pages_count", 0)),
            str(data.get("subjects", "")),
            str(data.get("notes", "")),
            editor_id=message.from_user.id,
            hide_tests=int(data.get("hide_tests", 0)),
            hide_pages=int(data.get("hide_pages", 0)),
        )
        
        clear_state(message.from_user.id)
        
        current_streak = calc_streak(target_user_id)
        month = monthly_aggregate(target_user_id)
        rdate_jalali = to_jalali_str(report_date)
        
        # آمار روزانه کامل (حتی اگر hide شده باشد، مجموع واقعی گرفته می‌شود)
        today_ag = period_aggregate(target_user_id, report_date, report_date)
        
        bot.send_message(
            message.chat.id,
            (
                f"✅ گزارش برای <b>{rdate_jalali}</b> ثبت شد.\n\n"
                f"📚 مطالعه: <b>{fmt_num(data.get('study_hours', 0))}</b> ساعت\n"
                f"📝 تست: <b>{fmt_num(data.get('tests_count', 0))}</b>\n"
                f"📖 صفحات: <b>{fmt_num(data.get('pages_count', 0))}</b>\n"
                f"📌 درس‌ها: <b>{data.get('subjects') or '—'}</b>\n"
                f"💬 توضیح: <b>{data.get('notes') or '—'}</b>\n\n"
                f"📊 <b>آمار روزانه {rdate_jalali}:</b>\n"
                f"📚 مجموع مطالعه: <b>{fmt_num(today_ag['study_hours'])}</b> ساعت\n"
                f"📝 مجموع تست: <b>{today_ag['tests_count']}</b>\n"
                f"📖 مجموع صفحات: <b>{today_ag['pages_count']}</b>\n\n"
                f"🔥 استریک فعلی: <b>{current_streak}</b> روز\n"
                f"📅 این ماه: <b>{fmt_num(month['study_hours'])}</b> ساعت / <b>{month['tests_count']}</b> تست"
            ),
            reply_markup=main_menu_kb(message.from_user.id),
        )
        return True

    key, prompt = REPORT_STEP_ORDER[step_index]
    text = normalize_text(message.text or "")

    # پردازش دکمه "دوست ندارم" فقط برای تست و صفحات
    if text == "🙈 دوست ندارم":
        if key == "tests_count":
            data["hide_tests"] = 1
            data["tests_count"] = 0
            bot.reply_to(message, "✅ تست‌های شما در رنکینگ نمایش داده نمی‌شود.")
        elif key == "pages_count":
            data["hide_pages"] = 1
            data["pages_count"] = 0
            bot.reply_to(message, "✅ صفحات شما در رنکینگ نمایش داده نمی‌شود.")
        else:
            bot.reply_to(message, "❌ این گزینه فقط برای تست و صفحات معتبر است.")
            return True
        
        step_index += 1
        data["step_index"] = step_index
        set_state(message.from_user.id, "report_flow", data)
        
        if step_index < len(REPORT_STEP_ORDER):
            next_key, next_prompt = REPORT_STEP_ORDER[step_index]
            kb = types.ReplyKeyboardMarkup(resize_keyboard=True)
            if next_key in ("tests_count", "pages_count"):
                kb.row("🙈 دوست ندارم")
            kb.row("لغو")
            bot.reply_to(message, next_prompt, reply_markup=kb)
        else:
            # اگر همه مراحل پر شده، ذخیره کن
            return handle_report_flow(message, {"data": data})
        return True

    # پردازش ورودی معمولی
    if key == "study_hours":
        val = safe_float(text, None)
        if val is None or val < 0:
            bot.reply_to(message, "❌ عدد معتبر بفرست. مثال: 3.5")
            return True
        data[key] = float(val)
    elif key in ("tests_count", "pages_count"):
        val = safe_int(text, None)
        if val is None or val < 0:
            bot.reply_to(message, "❌ عدد معتبر بفرست. مثال: 120")
            return True
        data[key] = int(val)
    else:
        data[key] = "" if text == "-" else text

    step_index += 1
    data["step_index"] = step_index
    set_state(message.from_user.id, "report_flow", data)

    if step_index < len(REPORT_STEP_ORDER):
        next_key, next_prompt = REPORT_STEP_ORDER[step_index]
        current_val = data.get(next_key, "")
        hint = ""
        if st["data"].get("mode") == "edit":
            hint = f"\n\nمقدار فعلی: <b>{current_val if current_val != '' else '—'}</b>\nبرای نگه داشتن مقدار قبلی، همان مقدار قبلی را بفرست یا برای متن‌ها «-» بفرست."
        kb = types.ReplyKeyboardMarkup(resize_keyboard=True)
        if next_key in ("tests_count", "pages_count"):
            kb.row("🙈 دوست ندارم")
        kb.row("لغو")
        bot.reply_to(message, next_prompt + hint, reply_markup=kb)
    else:
        # اگر همه مراحل پر شده، ذخیره کن
        return handle_report_flow(message, {"data": data})

    return True

# =========================
# جریان‌های مدیریتی ادمین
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

def remove_channel_flow(message):
    set_setting("required_channel_id", "")
    set_setting("required_channel_link", "")
    bot.send_message(message.chat.id, "✅ کانال اجباری با موفقیت حذف شد.", reply_markup=admin_kb())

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
# مدیریت دستیاران
# =========================

def start_quiz_admin_management(message):
    chat_id = message.chat.id
    rows = db_exec("SELECT * FROM quiz_admins WHERE chat_id=?", (chat_id,), fetchall=True) or []
    if not rows:
        bot.send_message(message.chat.id, "هیچ دستیاری برای این گروه ثبت نشده است.", reply_markup=admin_kb())
        return

    lines = ["👤 <b>لیست دستیاران کوییز:</b>\n"]
    for r in rows:
        uid = int(r["user_id"])
        user = get_user(uid)
        name = user_display_name(user) if user else str(uid)
        lines.append(f"• {user_link(uid, name)}")

    lines.append("\nبرای حذف یک دستیار، روی دکمه زیر کلیک کن:")

    kb = types.InlineKeyboardMarkup()
    for r in rows:
        uid = int(r["user_id"])
        user = get_user(uid)
        name = user_display_name(user) if user else str(uid)
        kb.add(types.InlineKeyboardButton(f"❌ حذف {name}", callback_data=f"remove_qa:{uid}"))
    kb.add(types.InlineKeyboardButton("🔙 بازگشت", callback_data="back_to_admin"))

    bot.send_message(message.chat.id, "\n".join(lines), parse_mode="HTML", reply_markup=kb)

def remove_quiz_admin(chat_id: int, user_id: int):
    db_exec("DELETE FROM quiz_admins WHERE chat_id=? AND user_id=?", (chat_id, user_id))
    audit(None, "remove_quiz_admin", user_id, f"removed from chat {chat_id}")

# =========================
# بک‌آپ تست‌ها
# =========================

def export_test_backup() -> bytes:
    rows = db_exec("SELECT * FROM test_records ORDER BY id DESC", fetchall=True) or []
    data = []
    for r in rows:
        data.append({
            "id": r["id"],
            "user_id": r["user_id"],
            "subject": r["subject"],
            "count": r["count"],
            "created_at": r["created_at"],
        })
    return json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")

def restore_test_backup(data: List[Dict]) -> int:
    restored = 0
    for item in data:
        try:
            db_exec(
                "INSERT INTO test_records (id, user_id, subject, count, created_at) VALUES (?, ?, ?, ?, ?)",
                (item.get("id"), item.get("user_id"), item.get("subject"), item.get("count"), item.get("created_at")),
            )
            restored += 1
        except Exception:
            pass
    return restored

# =========================
# ریست ربات
# =========================

def reset_bot():
    tables = [
        "users", "reports", "test_records", "user_state",
        "allowed_users", "settings", "audit_log", "managed_groups",
        "quizzes", "quiz_admins", "quiz_sessions", "quiz_session_users",
        "quiz_round_assignments", "user_quiz_history", "subjects"
    ]
    for tbl in tables:
        db_exec(f"DELETE FROM {tbl}")
    set_setting("required_channel_id", "")
    set_setting("required_channel_link", "")
    set_setting("auto_ban_days", str(DEFAULT_AUTO_BAN_DAYS))
    set_setting("autoban_enabled", "1")

# =========================
# ویوها
# =========================

def show_my_stats(message):
    uid = message.from_user.id
    u = get_user(uid)
    if not u:
        bot.send_message(message.chat.id, "❌ کاربر پیدا نشد.", reply_markup=main_menu_kb(uid))
        return

    today_ag = period_aggregate(uid, *period_range("today"))
    week_ag = period_aggregate(uid, *period_range("week"))
    month_ag = monthly_aggregate(uid)

    lines = [
        "📊 **آمار شخصی شما**",
        f"👤 {user_display_name(u)}",
        "═" * 25,
        "",
        "📅 **امروز:**",
        f"📚 {fmt_num(today_ag['study_hours'])} ساعت",
        f"📝 {today_ag['tests_count']} تست",
        f"📖 {today_ag['pages_count']} صفحه",
        f"🧾 {today_ag['reports_count']} گزارش",
        "",
        "📆 **این هفته:**",
        f"📚 {fmt_num(week_ag['study_hours'])} ساعت | 📝 {week_ag['tests_count']} تست | 📖 {week_ag['pages_count']} صفحه",
        "",
        "🌙 **این ماه:**",
        f"📚 {fmt_num(month_ag['study_hours'])} ساعت",
        f"📝 {month_ag['tests_count']} تست",
        f"📖 {month_ag['pages_count']} صفحه",
        f"🧾 {month_ag['reports_count']} گزارش",
        "",
        f"🔥 استریک فعلی: **{calc_streak(uid)}** روز",
        f"🏅 بهترین استریک: **{best_streak(uid)}** روز",
    ]

    # نمایش پیشرفت اهداف ماهانه
    goal_lines = []
    if float(u.get("monthly_goal_hours", 0)) > 0:
        gh = float(u["monthly_goal_hours"])
        p = min(100, (float(month_ag['study_hours']) / gh) * 100)
        goal_lines.append(f"ساعت: {fmt_num(month_ag['study_hours'])}/{gh} ({p:.0f}%) {progress_bar(p)}")

    if goal_lines:
        lines.append("")
        lines.append("🎯 **پیشرفت اهداف ماهانه:**")
        lines.extend(goal_lines)

    bot.send_message(
        message.chat.id, 
        "\n".join(lines), 
        reply_markup=main_menu_kb(uid),
        parse_mode="HTML"
    )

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
        rdate_jalali = to_jalali_str(r["report_date"])
        hide_tests = "🙈" if r.get("hide_tests", 0) else ""
        hide_pages = "🙈" if r.get("hide_pages", 0) else ""
        parts.append(
            f"{i}) {rdate_jalali} | 📚 {fmt_num(r['study_hours'])}h | 📝 {r['tests_count']}{hide_tests} | 📖 {r['pages_count']}{hide_pages} | "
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
            f"• <code>{r['user_id']}</code> — {user_display_name(r)}"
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
# ارسال همگانی و رتبه‌بندی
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
          AND u.hide_from_leaderboard = 0
        GROUP BY u.user_id
        HAVING total > 0
        ORDER BY total DESC, u.user_id ASC
        LIMIT ?
        """,
        (start_date, end_date, limit), fetchall=True,
    ) or []
    return rows

def leaderboard_streak(limit: int = 50):
    users = db_exec(
        "SELECT user_id, first_name, username, group_name FROM users WHERE hide_from_leaderboard=0",
        fetchall=True,
    ) or []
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
    """رتبه‌بندی روزانه مطالعه"""
    ds = date_str or today_str()
    
    rows = db_exec(
        """
        SELECT 
            u.user_id, 
            u.first_name, 
            u.username,
            COALESCE(r.study_hours, 0) AS hours,
            CASE WHEN COALESCE(r.hide_tests, 0) = 1 THEN 0 ELSE COALESCE(r.tests_count, 0) END AS tests,
            CASE WHEN COALESCE(r.hide_pages, 0) = 1 THEN 0 ELSE COALESCE(r.pages_count, 0) END AS pages,
            COALESCE(r.hide_tests, 0) AS hide_tests,
            COALESCE(r.hide_pages, 0) AS hide_pages
        FROM users u
        LEFT JOIN reports r 
            ON r.user_id = u.user_id 
            AND r.report_date = ?
        WHERE u.hide_from_leaderboard = 0
          AND (u.is_banned = 0 OR COALESCE(u.grace_until, '') >= ?)
          AND (
                EXISTS(SELECT 1 FROM allowed_users WHERE user_id = u.user_id)
                OR u.user_id IN (SELECT user_id FROM quiz_admins)
              )
        ORDER BY hours DESC, tests DESC, pages DESC
        LIMIT 20
        """,
        (ds, today_str()), 
        fetchall=True
    ) or []

    lines = [f"📅 رتبه‌بندی روزانه — <b>{to_jalali_str(ds)}</b>\n\n"]

    # اگر هیچ گزارشی وجود نداشت
    if not rows or all(float(r.get("hours", 0)) == 0 for r in rows):
        lines.append("⚠️ هنوز هیچ گزارشی برای امروز ثبت نشده است.")
        lines.append("اولین نفری باش که امروز گزارش می‌دی! 📚🔥")
        return "\n".join(lines)

    medals = ["🥇", "🥈", "🥉"]
    for idx, r in enumerate(rows, 1):
        medal = medals[idx-1] if idx <= 3 else f"{idx}."
        name = user_display_name(r)
        hours = fmt_num(r["hours"])
        
        tests_display = "🙈" if int(r.get("hide_tests", 0)) == 1 else fmt_num(r["tests"])
        pages_display = "🙈" if int(r.get("hide_pages", 0)) == 1 else fmt_num(r["pages"])
        
        lines.append(
            f"{medal} {name}\n"
            f"   📚 {hours}h   📝 {tests_display}   📖 {pages_display}"
        )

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
# اکسل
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
        "banned_until", "auto_ban_hits", "grace_until", "unban_count", "hide_from_leaderboard"
    ]
    ws.append(user_headers)

    rows = db_exec("SELECT * FROM users ORDER BY user_id ASC", fetchall=True) or []
    for r in rows:
        ws.append([r[h] if h in r.keys() else None for h in user_headers])

    ws2 = wb.create_sheet("reports")
    report_headers = ["id", "user_id", "report_date", "study_hours", "tests_count", "pages_count", "subjects",
                       "notes", "created_at", "updated_at", "edited_by", "edit_count", "hide_tests", "hide_pages"]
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
        "quizzes": ["id", "subject", "question", "options", "correct_index", "explanation", "added_by", "added_at"],
        "subjects": ["name", "created_at"],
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

def wipe_restore_from_workbook(path: str, merge: bool = False):
    if load_workbook is None:
        raise RuntimeError("openpyxl is not installed")
    wb = load_workbook(path)
    required = {"users", "reports", "test_records", "allowed_users", "settings", "user_state", "audit_log"}
    missing = required - set(wb.sheetnames)
    if missing:
        raise RuntimeError(f"Missing sheets: {', '.join(sorted(missing))}")

    # در حالت غیر ادغامی، تمام جداول را پاک می‌کنیم
    if not merge:
        for tbl in ["audit_log", "user_state", "allowed_users", "test_records", "reports", "users", "settings"]:
            db_exec(f"DELETE FROM {tbl}")

    def rows_from_sheet(ws):
        headers = [c.value for c in ws[1]]
        for row in ws.iter_rows(min_row=2, values_only=True):
            if not row or all(v is None for v in row):
                continue
            yield dict(zip(headers, row))

    # ===== settings =====
    for rec in rows_from_sheet(wb["settings"]):
        if rec.get("key") is None:
            continue
        if merge:
            existing = db_exec("SELECT value FROM settings WHERE key=?", (rec["key"],), fetchone=True)
            if existing:
                continue
        set_setting(str(rec["key"]), "" if rec.get("value") is None else str(rec["value"]))

    # ===== users =====
    for rec in rows_from_sheet(wb["users"]):
        if merge:
            existing = get_user(int(rec.get("user_id") or 0))
            if existing:
                continue
        db_exec(
            """
            INSERT INTO users (
                user_id, username, first_name, last_name, role, group_name, created_at, last_seen,
                reminder_time, reminders_enabled, monthly_goal_hours, monthly_goal_tests,
                monthly_goal_pages, monthly_goal_reports, last_reminder_date, is_banned,
                ban_reason, banned_at, banned_by, banned_until, auto_ban_hits,
                grace_until, unban_count, hide_from_leaderboard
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
                rec.get("grace_until") or "", int(rec.get("unban_count") or 0),
                int(rec.get("hide_from_leaderboard") or 0),
            ),
        )

    # ===== reports (بدون ستون id) =====
    for rec in rows_from_sheet(wb["reports"]):
        if merge:
            existing = get_report(int(rec.get("user_id") or 0), rec.get("report_date") or "")
            if existing:
                continue
        db_exec(
            """
            INSERT INTO reports (
                user_id, report_date, study_hours, tests_count, pages_count, subjects, notes,
                created_at, updated_at, edited_by, edit_count, hide_tests, hide_pages
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                int(rec.get("user_id") or 0), rec.get("report_date") or today_str(),
                float(rec.get("study_hours") or 0), int(rec.get("tests_count") or 0),
                int(rec.get("pages_count") or 0), rec.get("subjects") or "",
                rec.get("notes") or "", rec.get("created_at") or "",
                rec.get("updated_at") or "",
                rec.get("edited_by") if rec.get("edited_by") not in ("", None) else None,
                int(rec.get("edit_count") or 0),
                int(rec.get("hide_tests") or 0),
                int(rec.get("hide_pages") or 0),
            ),
        )

    # ===== test_records (بدون ستون id) =====
    for rec in rows_from_sheet(wb["test_records"]):
        if merge:
            existing = db_exec(
                "SELECT id FROM test_records WHERE id=?",
                (int(rec.get("id") or 0),), fetchone=True,
            )
            if existing:
                continue
        db_exec(
            "INSERT INTO test_records (user_id, subject, count, created_at) VALUES (?, ?, ?, ?)",
            (int(rec.get("user_id") or 0), rec.get("subject") or "",
             int(rec.get("count") or 0), rec.get("created_at") or ""),
        )

    # ===== allowed_users =====
    for rec in rows_from_sheet(wb["allowed_users"]):
        if merge:
            existing = db_exec(
                "SELECT user_id FROM allowed_users WHERE user_id=?",
                (int(rec.get("user_id") or 0),), fetchone=True,
            )
            if existing:
                continue
        db_exec(
            "INSERT INTO allowed_users (user_id, added_by, added_at) VALUES (?, ?, ?)",
            (int(rec.get("user_id") or 0),
             rec.get("added_by") if rec.get("added_by") not in ("", None) else None,
             rec.get("added_at") or ""),
        )

    # ===== quizzes (حفظ id با بررسی تکراری) =====
    if "quizzes" in wb.sheetnames:
        for rec in rows_from_sheet(wb["quizzes"]):
            if merge:
                existing = db_exec(
                    "SELECT id FROM quizzes WHERE id=?",
                    (int(rec.get("id") or 0),), fetchone=True,
                )
                if existing:
                    continue
            db_exec(
                """
                INSERT INTO quizzes (id, subject, question, options, correct_index, explanation, added_by, added_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    int(rec.get("id") or 0), rec.get("subject") or "عمومی", rec.get("question") or "",
                    rec.get("options") or "[]", int(rec.get("correct_index") or 0),
                    rec.get("explanation") or "", rec.get("added_by") if rec.get("added_by") not in ("", None) else None,
                    rec.get("added_at") or "",
                ),
            )

    # ===== subjects =====
    if "subjects" in wb.sheetnames:
        for rec in rows_from_sheet(wb["subjects"]):
            if merge:
                existing = db_exec(
                    "SELECT name FROM subjects WHERE name=?",
                    (rec.get("name"),), fetchone=True,
                )
                if existing:
                    continue
            db_exec(
                "INSERT INTO subjects (name, created_at) VALUES (?, ?)",
                (rec.get("name"), rec.get("created_at") or dt_str()),
            )

    # سایر جداول (user_state, audit_log, managed_groups) مشابه قبل
    for rec in rows_from_sheet(wb["user_state"]):
        if merge:
            existing = db_exec("SELECT user_id FROM user_state WHERE user_id=?", (int(rec.get("user_id") or 0),), fetchone=True)
            if existing:
                continue
        db_exec(
            "INSERT INTO user_state (user_id, state, data_json, updated_at) VALUES (?, ?, ?, ?)",
            (int(rec.get("user_id") or 0), rec.get("state") or "", rec.get("data_json") or "{}",
             rec.get("updated_at") or ""),
        )

    for rec in rows_from_sheet(wb["audit_log"]):
        if merge:
            existing = db_exec("SELECT id FROM audit_log WHERE id=?", (int(rec.get("id") or 0),), fetchone=True)
            if existing:
                continue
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
            if merge:
                existing = db_exec("SELECT chat_id FROM managed_groups WHERE chat_id=?", (int(rec.get("chat_id") or 0),), fetchone=True)
                if existing:
                    continue
            db_exec(
                "INSERT OR IGNORE INTO managed_groups (chat_id, chat_title, added_by, added_at) VALUES (?, ?, ?, ?)",
                (
                    int(rec.get("chat_id") or 0), rec.get("chat_title") or "",
                    rec.get("added_by") if rec.get("added_by") not in ("", None) else None,
                    rec.get("added_at") or "",
                ),
            )

    print(f"✅ بازیابی {'ادغامی' if merge else 'کامل'} انجام شد.")

def start_restore_flow(message, merge: bool = False):
    set_state(message.from_user.id, "restore_excel", {"merge": merge})
    mode = "ادغامی" if merge else "کامل"
    bot.send_message(
        message.chat.id,
        f"فایل اکسل را برای بازیابی {mode} بفرست.\n"
        "این فایل باید شیت‌های users, reports, test_records, allowed_users, settings, user_state, audit_log را داشته باشد.\n\n"
        "برای لغو: /cancel"
    )

# =========================
# وظایف پس‌زمینه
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
            until_display = to_jalali_str(until)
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
                    f"⛔ شما به دلیل ثبت نکردن گزارش به مدت <b>{miss}</b> روز محروم شدید.\n⏳ پایان محرومیت: <b>{until_display}</b>"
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

def send_nightly_scold():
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

def get_random_scold(user_id, name, streak):
    scolds = [
        f"🥺 {name} جان، امروز چرا گزارش نزدی؟ دلم گرفته…",
        f"😤 {name} عزیز، استریکت رو نشکن!",
        f"💔 {name} دلم میخواد امروز رو ثبت کنی تا خوشحال بشم…",
        f"🔥 {name} بیا گزارش بده که قهر نکنم!"
    ]
    return random.choice(scolds)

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
# مدیریت محرومان
# =========================

def banned_mgmt_kb():
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True)
    kb.row("🔓 بخشش همه", "👀 لیست دوباره")
    kb.row("↩️ بازگشت به پنل ادمین")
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
        until_display = to_jalali_str(until) if until != "نامشخص" else until
        grace = r["grace_until"] or "—"
        lines.append(
            f"• <code>{r['user_id']}</code> — {user_display_name(r)}\n"
            f"   دلیل: {r['ban_reason'] or '—'}\n"
            f"   تا: {until_display}\n"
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
# تابع کمکی برای پردازش stateهای ساده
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

    if state == "report_flow":
        return handle_report_flow(message, st)

    if state == "test_subject":
        if not text:
            bot.reply_to(message, "❌ موضوع را بفرست.")
            return True
        set_state(uid, "test_count", {"subject": text})
        bot.reply_to(message, "📝 تعداد تست را بفرست. مثلا: 250")
        return True

    if state == "test_count":
        count = safe_int(text, None)
        if count is None or count <= 0:
            bot.reply_to(message, "❌ عدد معتبر و بزرگ‌تر از صفر بفرست.")
            return True
        subject = (st["data"] or {}).get("subject", "")
        add_test_record(uid, subject, count)
        existing = get_report(uid, today_str())
        if existing:
            save_report(
                uid, today_str(), float(existing["study_hours"] or 0),
                int(existing["tests_count"] or 0) + int(count), int(existing["pages_count"] or 0),
                (existing["subjects"] or subject or ""), (existing["notes"] or ""), editor_id=uid,
                hide_tests=existing.get("hide_tests", 0), hide_pages=existing.get("hide_pages", 0),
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
            bot.reply_to(message, "❌ فرمت درست نیست. نمونه درست: 21:30")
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
            bot.reply_to(message, "❌ عدد معتبر بفرست. مثال: 120")
            return True
        set_state(uid, "goal_tests", {"monthly_goal_hours": hours})
        bot.reply_to(message, "🎯 هدف ماهانهٔ تست را بفرست. مثال: 3000")
        return True

    if state == "goal_tests":
        tests = safe_int(text, None)
        if tests is None or tests < 0:
            bot.reply_to(message, "❌ عدد معتبر بفرست. مثال: 3000")
            return True
        data = st["data"] or {}
        data["monthly_goal_tests"] = tests
        set_state(uid, "goal_pages", data)
        bot.reply_to(message, "📖 هدف ماهانهٔ صفحات را بفرست. اگر لازم نداری 0 بفرست.")
        return True

    if state == "goal_pages":
        pages = safe_int(text, None)
        if pages is None or pages < 0:
            bot.reply_to(message, "❌ عدد معتبر بفرست. مثال: 500")
            return True
        data = st["data"] or {}
        data["monthly_goal_pages"] = pages
        set_state(uid, "goal_reports", data)
        bot.reply_to(message, "📊 هدف ماهانهٔ تعداد گزارش را بفرست. مثال: 25")
        return True

    if state == "goal_reports":
        reports_goal = safe_int(text, None)
        if reports_goal is None or reports_goal < 0:
            bot.reply_to(message, "❌ عدد معتبر بفرست. مثال: 25")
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

    if state == "banned_management":
        if text == "👀 لیست دوباره":
            show_banned_users(message)
            return True
        if text == "🔓 بخشش همه":
            n = unban_all_users(uid)
            bot.send_message(message.chat.id, f"✅ {n} کاربر بخشیده شدند.", reply_markup=admin_kb())
            clear_state(uid)
            return True
        if text == "↩️ بازگشت به پنل ادمین":
            clear_state(uid)
            bot.send_message(message.chat.id, "پنل ادمین:", reply_markup=admin_kb())
            return True
        return False

    if not is_admin(uid):
        return False

    if state == "allow_add":
        ids = parse_id_list(text)
        if not ids:
            bot.reply_to(message, "❌ آیدی عددی معتبر پیدا نشد.")
            return True
        add_allowed_users(ids, uid)
        clear_state(uid)
        bot.send_message(message.chat.id, f"✅ {len(ids)} کاربر به لیست مجاز اضافه شد.", reply_markup=admin_kb())
        return True

    if state == "allow_remove":
        ids = parse_id_list(text)
        if not ids:
            bot.reply_to(message, "❌ آیدی عددی معتبر پیدا نشد.")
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
            bot.reply_to(message, "❌ عدد معتبر بفرست.")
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
            bot.reply_to(message, "❌ کاربری پیدا نشد.")
            return True
        lines = ["🔎 نتایج جستجو:\n"]
        for r in rows:
            lines.append(
                f"• <code>{r['user_id']}</code> — {user_display_name(r)}"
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
            bot.reply_to(message, "❌ آیدی عددی معتبر بفرست.")
            return True
        if matches and target not in matches:
            bot.send_message(message.chat.id, "این آیدی در نتایج قبلی نبود، اما ادامه می‌دهم.")
        if not user_exists(target):
            bot.send_message(message.chat.id, "❌ این کاربر در دیتابیس پیدا نشد.")
            clear_state(uid)
            return True
        set_state(uid, "admin_pick_date", {"target_user_id": target})
        bot.send_message(message.chat.id, "تاریخ گزارش را به شکل YYYY-MM-DD بفرست. اگر برای امروز است، بنویس today.\n\nبرای لغو: /cancel")
        return True

    if state == "admin_pick_date":
        target_user_id = int((st["data"] or {}).get("target_user_id", 0))
        if not target_user_id:
            clear_state(uid)
            bot.reply_to(message, "❌ خطا در کاربر هدف.")
            return True
        rdate = today_str() if text.lower() == "today" else text
        if not is_valid_date(rdate):
            bot.reply_to(message, "❌ تاریخ معتبر نیست. نمونه: 2026-06-09")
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
                bot.reply_to(message, "❌ کاربری پیدا نشد.")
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

# =========================
# ثبت تمام هندلرهای غیر از کوییز
# =========================

def register_core_handlers(bot_instance, quiz_mgr):
    """ثبت تمام هندلرهای اصلی (غیر از کوییز)"""

    @bot_instance.message_handler(content_types=["new_chat_members"])
    def welcome_new_member(message):
        try:
            for new_user in message.new_chat_members:
                if new_user.is_bot:
                    continue
                quiz_mgr.track_group_member(message.chat.id, new_user)
                welcome_text = (
                    f"🌟 <b>خوش آمدی</b> {user_link(new_user.id, new_user.first_name)}!\n\n"
                    "به گروه مطالعه خوش اومدی 👋\n\n"
                    "• هر روز گزارش مطالعه‌ات رو ثبت کن\n"
                    "• استریک بساز و از جوایز بهره‌مند شو\n"
                    "• با /help راهنما رو ببین\n\n"
                    "موفق باشی قهرمان! 🔥"
                )
                try:
                    bot_instance.send_message(message.chat.id, welcome_text, parse_mode="HTML", disable_web_page_preview=True)
                except Exception:
                    pass
        except Exception as e:
            bot_instance.send_message(message.chat.id, f"❌ خطایی رخ داد:\n<code>{e}</code>")

    @bot_instance.message_handler(content_types=["left_chat_member"])
    def goodbye_member(message):
        try:
            user = message.left_chat_member
            if user.is_bot:
                return
            goodbye_text = f"😔 کاربر {user_link(user.id, user.first_name)} از گروه خارج شد."
            try:
                bot_instance.send_message(message.chat.id, goodbye_text, parse_mode="HTML")
            except Exception:
                pass
        except Exception as e:
            bot_instance.send_message(message.chat.id, f"❌ خطایی رخ داد:\n<code>{e}</code>")

    @bot_instance.message_handler(commands=["tagall", "tag"])
    def cmd_tag_all(message):
        try:
            if not is_admin(message.from_user.id):
                return
            chat_id = message.chat.id
            try:
                members = bot_instance.get_chat_administrators(chat_id)
                tags = [user_link(m.user.id, m.user.first_name) for m in members if not m.user.is_bot]
                if not tags:
                    bot_instance.reply_to(message, "هیچ عضوی پیدا نشد.")
                    return
                tag_text = "👥 تگ همه اعضا:\n\n" + " ".join(tags[:60])
                if message.reply_to_message:
                    bot_instance.reply_to(message.reply_to_message, tag_text, parse_mode="HTML")
                else:
                    bot_instance.send_message(chat_id, tag_text, parse_mode="HTML")
            except Exception as e:
                bot_instance.reply_to(message, f"❌ خطا در تگ کردن اعضا:\n{str(e)}")
        except Exception as e:
            bot_instance.send_message(message.chat.id, f"❌ خطایی رخ داد:\n<code>{e}</code>")

    @bot_instance.message_handler(commands=["start"])
    def cmd_start(message):
        try:
            if is_admin(message.from_user.id):
                upsert_user(message)
                touch_user(message.from_user.id)
                bot_instance.send_message(
                    message.chat.id,
                    "🌟 **به پنل مدیریت خوش آمدید!**\n\n"
                    "رباط مطالعه با موفقیت فعال شد.\n"
                    "از طریق دکمه‌های زیر می‌توانید تمام بخش‌ها را مدیریت کنید.\n\n"
                    "📌 **راهنمای سریع:**\n"
                    "• برای مدیریت کاربران از بخش «👥 لیست کاربران» استفاده کنید.\n"
                    "• برای تنظیم کانال اجباری از «📢 تنظیم کانال اجباری» استفاده کنید.\n"
                    "• برای مدیریت سوالات کوییز از «📤 آپلود سوالات» استفاده کنید.",
                    reply_markup=admin_kb(),
                    parse_mode="Markdown",
                )
                return

            if message.chat.type in ("group", "supergroup"):
                chat_id = message.chat.id
                register_group(chat_id, message.chat.title or "", message.from_user.id)
                bot_instance.send_message(
                    chat_id,
                    "🌟 **ربات مطالعه فعال شد!**\n\n"
                    "📚 هر روز گزارش مطالعه‌ات رو ثبت کن و استریکت رو حفظ کن.\n"
                    "🏆 با ثبت گزارش در رتبه‌بندی گروه شرکت کن.\n"
                    "🎯 برای شروع کوییز از دستور /quiz استفاده کن.\n\n"
                    "موفق باشی قهرمان! 💪",
                    parse_mode="Markdown",
                )
                return

            if quiz_mgr.is_quiz_admin_anywhere(message.from_user.id) and not is_allowed(message.from_user.id):
                bot_instance.send_message(
                    message.chat.id,
                    "🧠 **دستیار کوییز عزیز خوش آمدی!**\n\n"
                    "تو می‌تونی بانک سوالات رو مدیریت کنی:\n"
                    "• با `/addquiz` سوال جدید اضافه کن.\n"
                    "• با `/quizlist` سوالات رو ببین.\n"
                    "• با `/delquiz` سوالات رو حذف کن.\n"
                    "• با `/addsubject` درس جدید بساز.\n\n"
                    "برای شروع از منوی زیر استفاده کن 👇",
                    reply_markup=quiz_mgr._quiz_admin_menu(message.from_user.id),
                    parse_mode="Markdown",
                )
                return

            if not access_gate(message):
                return

            u = get_user(message.from_user.id)
            greeting = (
                "🌟 **سلام {} عزیز!**\n\n"
                "به ربات مطالعه خوش آمدی 👋\n\n"
                "📚 اینجا می‌تونی:\n"
                "• گزارش مطالعه روزانه‌ات رو ثبت کنی\n"
                "• استریکت رو حفظ کنی و رکورد بزنی\n"
                "• در رتبه‌بندی گروه شرکت کنی\n"
                "• در کوییزهای گروهی شرکت کنی\n\n"
                "🚀 **برای شروع یکی از گزینه‌های زیر رو انتخاب کن:**"
            ).format(message.from_user.first_name or "کاربر")

            if u and u["group_name"]:
                greeting += f"\n\n👥 **گروه شما:** {u['group_name']}"

            bot_instance.send_message(
                message.chat.id,
                greeting,
                reply_markup=main_menu_kb(message.from_user.id),
                parse_mode="Markdown",
            )
        except Exception as e:
            bot_instance.send_message(message.chat.id, f"❌ خطایی رخ داد:\n<code>{e}</code>")

    @bot_instance.message_handler(commands=["help"])
    def cmd_help(message):
        try:
            if quiz_mgr.is_quiz_admin_anywhere(message.from_user.id) and not is_allowed(message.from_user.id) and not is_admin(message.from_user.id):
                bot_instance.send_message(
                    message.chat.id,
                    "📖 <b>راهنمای دستیار کوییز</b>\n\n"
                    "/addquiz — افزودن سوال به بانک کوییز (فایل JSON)\n"
                    "/quizlist — دیدن سوالاتی که خودت اضافه کردی\n"
                    "/delquiz — حذف یکی از سوالات خودت (فقط سوالات خودت)\n"
                    "/addsubject — افزودن درس جدید\n\n"
                    "برای شروع کوییز در گروه: /quiz",
                )
                return
            if not access_gate(message):
                return
            text = (
                "📖 <b>راهنمای کامل ربات</b>\n\n"
                "🔹 <b>دستورات اصلی کاربران:</b>\n"
                "📚 ثبت/ویرایش گزارش → انتخاب تاریخ (روز قبل، امروز، روز بعد) و ثبت/ویرایش\n"
                "📊 آمار من → آمار امروز، هفته، ماه + اهداف\n"
                "🏆 رتبه‌بندی → رتبه‌بندی بر اساس ساعت، تست، استریک و صفحات\n"
                "🎯 اهداف ماهانه → تنظیم اهداف ماهانه\n"
                "🔥 استریک → نمایش استریک فعلی و بهترین رکورد\n"
                "📝 ثبت رکورد تست → ثبت تعداد تست در درس خاص\n"
                "📅 گزارش‌های قبلی → ۱۰ گزارش آخر\n"
                "⚙️ تنظیمات → تنظیم یادآوری، گروه، هدف\n\n"
                "🔹 <b>کوییز در گروه:</b>\n"
                "/quiz → شروع ویزارد کوییز (تعداد سوال هرنفر، انتخاب دستی از لیست اعضا)\n"
                "/setquizadmin → (ریپلای روی پیام کسی) افزودن/حذف دستیار کوییز\n\n"
                "🔹 <b>بانک سوالات کوییز (خصوصی با ربات):</b>\n"
                "/addquiz → افزودن سوال (فایل JSON)\n"
                "/quizlist → دیدن سوالات\n"
                "/delquiz → حذف یک سوال\n"
                "/addsubject → افزودن درس جدید\n"
                "/delsubject → حذف درس (فقط ادمین)\n\n"
                "🔹 <b>دستورات ادمین اصلی:</b>\n"
                "📣 ارسال پیام همگانی، 👥 مدیریت کاربران، 🔄 بازیابی/بک‌آپ\n\n"
                "برای لغو هر فرایند در حال اجرا:\n→ /cancel"
            )
            bot_instance.send_message(message.chat.id, text, reply_markup=main_menu_kb(message.from_user.id), parse_mode="HTML")
        except Exception as e:
            bot_instance.send_message(message.chat.id, f"❌ خطایی رخ داد:\n<code>{e}</code>")

    @bot_instance.message_handler(commands=["cancel"])
    def cmd_cancel(message):
        try:
            uid = message.from_user.id
            if not is_admin(uid) and not is_allowed(uid) and not quiz_mgr.is_quiz_admin_anywhere(uid):
                return
            clear_state(uid)
            if is_allowed(uid) or is_admin(uid):
                bot_instance.send_message(message.chat.id, "✅ لغو شد.", reply_markup=main_menu_kb(uid))
            else:
                bot_instance.send_message(message.chat.id, "✅ لغو شد.")
        except Exception as e:
            bot_instance.send_message(message.chat.id, f"❌ خطایی رخ داد:\n<code>{e}</code>")

    @bot_instance.message_handler(commands=["admin"])
    def cmd_admin(message):
        try:
            if not is_admin(message.from_user.id):
                bot_instance.send_message(message.chat.id, "⛔ دسترسی ادمین نداری.", reply_markup=main_menu_kb(message.from_user.id))
                return
            bot_instance.send_message(message.chat.id, "🛠 پنل ادمین:", reply_markup=admin_kb())
        except Exception as e:
            bot_instance.send_message(message.chat.id, f"❌ خطایی رخ داد:\n<code>{e}</code>")

    @bot_instance.message_handler(commands=["stats"])
    def cmd_stats(message):
        try:
            if not access_gate(message):
                return
            show_my_stats(message)
        except Exception as e:
            bot_instance.send_message(message.chat.id, f"❌ خطایی رخ داد:\n<code>{e}</code>")

    @bot_instance.message_handler(commands=["streak"])
    def cmd_streak(message):
        try:
            if not access_gate(message):
                return
            show_streak(message)
        except Exception as e:
            bot_instance.send_message(message.chat.id, f"❌ خطایی رخ داد:\n<code>{e}</code>")

    @bot_instance.message_handler(commands=["goals"])
    def cmd_goals(message):
        try:
            if not access_gate(message):
                return
            show_goals(message)
        except Exception as e:
            bot_instance.send_message(message.chat.id, f"❌ خطایی رخ داد:\n<code>{e}</code>")

    @bot_instance.message_handler(commands=["reports"])
    def cmd_reports(message):
        try:
            if not access_gate(message):
                return
            show_last_reports(message)
        except Exception as e:
            bot_instance.send_message(message.chat.id, f"❌ خطایی رخ داد:\n<code>{e}</code>")

    @bot_instance.message_handler(commands=["leaderboard"])
    def cmd_leaderboard(message):
        try:
            if not access_gate(message):
                return
            bot_instance.send_message(message.chat.id, "🏆 رتبه‌بندی را انتخاب کن:", reply_markup=leaderboard_inline())
        except Exception as e:
            bot_instance.send_message(message.chat.id, f"❌ خطایی رخ داد:\n<code>{e}</code>")

    @bot_instance.message_handler(commands=["groupstats"], chat_types=["group", "supergroup"])
    def cmd_group_stats(message):
        try:
            chat_id = message.chat.id
            register_group(chat_id, message.chat.title or "", message.from_user.id)
            text = daily_leaderboard_text()
            bot_instance.send_message(chat_id, text)
        except Exception as e:
            bot_instance.send_message(message.chat.id, f"❌ خطایی رخ داد:\n<code>{e}</code>")

    @bot_instance.message_handler(content_types=["text"])
    def main_text_handler(message):
        try:
            uid = message.from_user.id
            chat_id = message.chat.id
            text = normalize_text(message.text or "")

            # ========== مرحله ۱: پردازش stateها (اولویت اول) ==========
            if quiz_mgr.handle_quiz_admin_only_state(message):
                return

            if handle_simple_state(message):
                return

            # ========== مرحله ۲: پردازش گروه (فقط کوییز) ==========
            if message.chat.type in ("group", "supergroup"):
                if quiz_mgr.try_handle_quiz_group_text(message):
                    return
                if is_admin(uid) and message.reply_to_message and text == "تنظیم دکتر ناسا":
                    target = message.reply_to_message.from_user
                    if not target.is_bot:
                        quiz_mgr.track_group_member(chat_id, target)
                        if quiz_mgr.is_quiz_admin(chat_id, target.id):
                            quiz_mgr.remove_quiz_admin(chat_id, target.id)
                            bot_instance.reply_to(message, f"❌ {user_link(target.id, target.first_name)} از دستیاران کوییز حذف شد.", parse_mode="HTML")
                        else:
                            quiz_mgr.add_quiz_admin(chat_id, target.id, uid)
                            bot_instance.reply_to(message, f"✅ {user_link(target.id, target.first_name)} حالا دستیار کوییز است.", parse_mode="HTML")
                    return

                # بلاک کردن دستورات غیرکوییز در گروه
                if text in MENU_BUTTONS.values() or text.startswith("📅 روز") or text == MENU_BUTTONS["admin_panel"]:
                    bot_instance.reply_to(
                        message,
                        "⛔ ثبت گزارش، آمار، پنل ادمین و منوی اصلی **فقط در چت خصوصی** با ربات کار می‌کند.\n\n"
                        "در گروه فقط دستورات کوییز (/quiz) فعال است."
                    )
                    return
                return

            # ========== مرحله ۳: دکمه‌های منوی دستیار کوییز ==========
            if quiz_mgr.is_quiz_admin_anywhere(uid) and not is_admin(uid):
                if text == QUIZ_BUTTONS["upload"] or text == "📝 آپلود سوال":
                    quiz_mgr.start_quiz_upload_flow(message)
                    return
                if text == QUIZ_BUTTONS["delete"] or text == "🗑 حذف سوال":
                    quiz_mgr.start_delete_quiz_flow(message)
                    return
                if text == QUIZ_BUTTONS["list"] or text == "📚 لیست سوالات":
                    subjects = quiz_mgr.get_all_subjects()
                    if not subjects:
                        quiz_mgr.show_quiz_list(message, uid)
                        return
                    kb = types.InlineKeyboardMarkup(row_width=2)
                    kb.add(types.InlineKeyboardButton("📚 همه سوالات", callback_data=f"quizlist:all:"))
                    for subj in subjects:
                        kb.add(types.InlineKeyboardButton(subj, callback_data=f"quizlist:{subj}:"))
                    kb.add(types.InlineKeyboardButton("🔙 بازگشت", callback_data="quiz_back"))
                    bot_instance.send_message(chat_id, "📚 لیست سوالات را بر اساس درس انتخاب کن:", reply_markup=kb)
                    return
                if text == QUIZ_BUTTONS["add_subject"] or text == "➕ درس جدید":
                    set_state(uid, "add_subject", {})
                    bot_instance.send_message(chat_id, "📝 نام درس جدید را بفرست.\n\nبرای لغو: /cancel")
                    return
                if text == QUIZ_BUTTONS["list_subjects"] or text == "📊 لیست درس‌ها":
                    subjects = quiz_mgr.get_all_subjects()
                    if not subjects:
                        bot_instance.send_message(chat_id, "هیچ درسی ثبت نشده.")
                        return
                    lines = ["📊 لیست درس‌ها:\n"]
                    for subj in subjects:
                        lines.append(f"• {subj}")
                    bot_instance.send_message(chat_id, "\n".join(lines))
                    return
                if text == QUIZ_BUTTONS["back"] or text == "↩️ بازگشت":
                    bot_instance.send_message(chat_id, "🧠 منوی دستیار:", reply_markup=quiz_mgr._quiz_admin_menu(uid))
                    return

            # ========== مرحله ۴: چک کردن دسترسی ==========
            if not access_gate(message):
                return

            # ========== مرحله ۵: دکمه‌های منوی اصلی ==========
            if text == MENU_BUTTONS["report_today"]:
                bot_instance.send_message(
                    chat_id,
                    "📅 لطفاً تاریخی که می‌خواهید گزارش ثبت/ویرایش کنید را انتخاب کنید:",
                    reply_markup=report_date_kb()
                )
                return

            if text.startswith("📅 روز قبل") or text.startswith("📅 امروز") or text.startswith("📅 روز بعد"):
                today_d = today()
                if "روز قبل" in text:
                    target_date = today_d - timedelta(days=1)
                elif "امروز" in text:
                    target_date = today_d
                else:
                    target_date = today_d + timedelta(days=1)
                
                target_date_str = target_date.isoformat()
                target_jalali = to_jalali(target_date)
                
                existing = get_report(uid, target_date_str)
                if existing:
                    bot_instance.send_message(chat_id, f"📝 گزارشی برای تاریخ {target_jalali} وجود دارد. در حال ویرایش...")
                else:
                    bot_instance.send_message(chat_id, f"📝 شروع ثبت گزارش برای تاریخ {target_jalali}...")
                
                start_daily_report_flow(message, report_date=target_date_str)
                return

            if text == "↩️ انصراف":
                bot_instance.send_message(chat_id, "✅ انصراف از ثبت گزارش.", reply_markup=main_menu_kb(uid))
                return

            if text == MENU_BUTTONS["my_stats"]:
                show_my_stats(message)
                return

            if text == MENU_BUTTONS["leaderboard"]:
                bot_instance.send_message(chat_id, "🏆 رتبه‌بندی را انتخاب کن:", reply_markup=leaderboard_inline())
                return

            if text == MENU_BUTTONS["goals"]:
                show_goals(message)
                return

            if text == MENU_BUTTONS["streak"]:
                show_streak(message)
                return

            if text == MENU_BUTTONS["add_test"]:
                subjects = quiz_mgr.get_all_subjects()
                if not subjects:
                    set_state(uid, "test_subject", {})
                    bot_instance.send_message(chat_id, "📝 نام درس را بفرست.\n\nبرای لغو: /cancel")
                    return

                kb = types.InlineKeyboardMarkup(row_width=2)
                for subj in subjects:
                    kb.add(types.InlineKeyboardButton(subj, callback_data=f"test_subject:{subj}"))
                kb.add(types.InlineKeyboardButton("➕ درس جدید", callback_data="test_new_subject"))
                bot_instance.send_message(chat_id, "📝 درس مورد نظر را انتخاب کن:", reply_markup=kb)
                return

            if text == MENU_BUTTONS["prev_reports"]:
                show_last_reports(message)
                return

            if text == MENU_BUTTONS["settings"]:
                bot_instance.send_message(chat_id, "⚙️ تنظیمات:", reply_markup=settings_kb())
                return

            if text == MENU_BUTTONS["help"]:
                cmd_help(message)
                return

            if text == MENU_BUTTONS["back"]:
                bot_instance.send_message(chat_id, "↩️ بازگشت به منوی اصلی:", reply_markup=main_menu_kb(uid))
                return

            # ========== مرحله ۶: دکمه‌های تنظیمات ==========
            if text == SETTINGS_BUTTONS["set_reminder"]:
                set_state(uid, "reminder_time", {})
                bot_instance.send_message(chat_id, "⏰ ساعت یادآوری را به فرم 24 ساعته بفرست. مثال: 21:30\n\nبرای لغو: /cancel")
                return

            if text == SETTINGS_BUTTONS["toggle_reminder"]:
                toggle_reminders(message)
                return

            if text == SETTINGS_BUTTONS["set_group"]:
                set_state(uid, "group_name", {})
                bot_instance.send_message(chat_id, "👥 نام گروه/کلاس را بفرست. مثال: پزشکی 1404\n\nبرای لغو: /cancel")
                return

            if text == SETTINGS_BUTTONS["set_goal"]:
                set_state(uid, "goal_hours", {})
                bot_instance.send_message(chat_id, "🎯 هدف ماهانهٔ ساعت مطالعه را بفرست. مثال: 120\n\nبرای لغو: /cancel")
                return

            # ========== مرحله ۷: دکمه‌های ادمین ==========
            if is_admin(uid):
                if text == MENU_BUTTONS["admin_panel"]:
                    bot_instance.send_message(chat_id, "🛠 پنل ادمین:", reply_markup=admin_kb())
                    return

                if text == ADMIN_BUTTONS["broadcast"]:
                    start_broadcast_flow(message)
                    return

                if text == ADMIN_BUTTONS["export_excel"]:
                    export_excel(message)
                    return

                if text == ADMIN_BUTTONS["backup_tests"]:
                    data = export_test_backup()
                    bot_instance.send_document(chat_id, ("test_backup.json", data), caption="📤 بک‌آپ تمام رکوردهای تست")
                    return

                if text == ADMIN_BUTTONS["upload_quiz"]:
                    quiz_mgr.start_quiz_upload_flow(message)
                    return

                if text == ADMIN_BUTTONS["restore"]:
                    start_restore_flow(message, merge=False)
                    return

                if text == ADMIN_BUTTONS["restore_merge"]:
                    start_restore_flow(message, merge=True)
                    return

                if text == ADMIN_BUTTONS["reset"]:
                    kb = types.InlineKeyboardMarkup()
                    kb.add(
                        types.InlineKeyboardButton("✅ بله، همه چیز را پاک کن", callback_data="reset_bot:yes"),
                        types.InlineKeyboardButton("❌ انصراف", callback_data="reset_bot:no"),
                    )
                    bot_instance.send_message(chat_id, "⚠️ آیا مطمئنی می‌خواهی تمام اطلاعات ربات را پاک کنی؟ این عمل غیرقابل بازگشت است!", reply_markup=kb)
                    return

                if text == ADMIN_BUTTONS["users_list"]:
                    show_users_list(message)
                    return

                if text == ADMIN_BUTTONS["add_allowed"]:
                    start_allow_add_flow(message)
                    return

                if text == ADMIN_BUTTONS["remove_allowed"]:
                    start_allow_remove_flow(message)
                    return

                if text == ADMIN_BUTTONS["set_channel"]:
                    start_channel_flow(message)
                    return

                if text == ADMIN_BUTTONS["remove_channel"]:
                    remove_channel_flow(message)
                    return

                if text == ADMIN_BUTTONS["set_ban_days"]:
                    start_ban_duration_flow(message)
                    return

                if text == ADMIN_BUTTONS["view_banned"]:
                    set_state(uid, "banned_management", {})
                    show_banned_users(message)
                    return

                if text == ADMIN_BUTTONS["unban_all"]:
                    kb = types.InlineKeyboardMarkup()
                    kb.add(
                        types.InlineKeyboardButton("✅ بله، همه را آزاد کن", callback_data="unbanall:yes"),
                        types.InlineKeyboardButton("❌ انصراف", callback_data="unbanall:no"),
                    )
                    bot_instance.send_message(chat_id, "⚠️ مطمئنی می‌خواهی همه محروم‌شده‌ها را آزاد کنی؟", reply_markup=kb)
                    return

                if text == ADMIN_BUTTONS["edit_user_report"]:
                    start_user_search_for_edit(message)
                    return

                if text == ADMIN_BUTTONS["unban_user"]:
                    start_unban_flow(message)
                    return

                if text == ADMIN_BUTTONS["global_stats"]:
                    show_global_stats(message)
                    return

                if text == ADMIN_BUTTONS["manage_admins"]:
                    start_quiz_admin_management(message)
                    return

                if text == ADMIN_BUTTONS["toggle_autoban"]:
                    new_val = "0" if autoban_is_enabled() else "1"
                    set_setting("autoban_enabled", new_val)
                    bot_instance.send_message(chat_id, f"🚦 محرومیت خودکار الان: <b>{'فعال' if new_val=='1' else 'غیرفعال'}</b>", reply_markup=admin_kb())
                    return

                if text == ADMIN_BUTTONS["back"]:
                    bot_instance.send_message(chat_id, "↩️ بازگشت به منوی اصلی:", reply_markup=main_menu_kb(uid))
                    return

                bot_instance.send_message(chat_id, "❌ دستور ناشناخته است.", reply_markup=admin_kb())
                return

            # ========== مرحله ۸: هیچکدام از موارد بالا ==========
            bot_instance.send_message(chat_id, "❌ دستور را از منو انتخاب کن یا /help را بزن.", reply_markup=main_menu_kb(uid))
        except Exception as e:
            bot_instance.send_message(message.chat.id, f"❌ خطایی رخ داد:\n<code>{e}</code>")

    @bot_instance.message_handler(content_types=["document"])
    def on_document(message):
        try:
            if quiz_mgr.handle_quiz_document(message):
                return

            uid = message.from_user.id
            st = get_state(uid)
            if st and st["state"] == "restore_excel":
                if not is_admin(uid):
                    return
                doc = message.document
                file_name = (doc.file_name or "").lower()
                if not file_name.endswith((".xlsx", ".xlsm")):
                    bot_instance.reply_to(message, "❌ فقط فایل اکسل ارسال کنید.")
                    return
                try:
                    file_info = bot_instance.get_file(doc.file_id)
                    downloaded = bot_instance.download_file(file_info.file_path)
                    temp_name = f"/tmp/restore_{uid}_{int(datetime.now().timestamp())}.xlsx"
                    with open(temp_name, "wb") as f:
                        f.write(downloaded)

                    merge = st["data"].get("merge", False)
                    wipe_restore_from_workbook(temp_name, merge=merge)
                    clear_state(uid)

                    def do_broadcast():
                        time_module.sleep(2)
                        broadcast_to_all_including_banned("🔄 اطلاعات ربات بازیابی شد.\n\nلطفاً /start بزنید.")

                    threading.Thread(target=do_broadcast, daemon=True).start()

                    bot_instance.send_message(message.chat.id, f"✅ بازیابی {'ادغامی' if merge else 'کامل'} با موفقیت انجام شد.", reply_markup=admin_kb())
                    try:
                        os.remove(temp_name)
                    except Exception:
                        pass

                    kb = types.InlineKeyboardMarkup()
                    kb.add(
                        types.InlineKeyboardButton("❌ نه، محرومیت خودکار اعمال نشود", callback_data="restoreautoban:no"),
                        types.InlineKeyboardButton("✅ بله، طبق این اطلاعات محروم شوند", callback_data="restoreautoban:yes"),
                    )
                    bot_instance.send_message(
                        message.chat.id,
                        "⚠️ این بک‌آپ ممکن است قدیمی باشد. آیا سیستم محرومیت خودکار بر اساس تاریخ آخرین گزارشِ همین "
                        "اطلاعات، کاربران را محروم کند؟\n\nتوصیه می‌شود «نه» را بزنی.",
                        reply_markup=kb,
                    )
                except Exception as e:
                    clear_state(uid)
                    bot_instance.send_message(message.chat.id, f"❌ خطا در بازیابی: {e}", reply_markup=admin_kb())
                return

            if is_admin(uid):
                bot_instance.reply_to(message, "این فایل در این مرحله استفاده نمی‌شود.")
        except Exception as e:
            bot_instance.send_message(message.chat.id, f"❌ خطایی رخ داد:\n<code>{e}</code>")

    @bot_instance.message_handler(content_types=["photo", "audio", "video", "voice", "sticker"])
    def non_text(message):
        try:
            if message.chat.type in ("group", "supergroup"):
                return
            if not access_gate(message, require_channel=False):
                return
            bot_instance.reply_to(message, "لطفاً از متن استفاده کن.")
        except Exception as e:
            bot_instance.send_message(message.chat.id, f"❌ خطایی رخ داد:\n<code>{e}</code>")

    # =========================
    # کالبک‌های غیر از کوییز
    # =========================

    @bot_instance.callback_query_handler(func=lambda call: call.data.startswith("lb:"))
    def cb_leaderboard(call):
        try:
            if not is_allowed(call.from_user.id) and not is_admin(call.from_user.id):
                try:
                    bot_instance.answer_callback_query(call.id, "⛔ دسترسی ندارید.", show_alert=True)
                except Exception:
                    pass
                return
            kind = call.data.split(":", 1)[1]
            txt = daily_leaderboard_text() if kind == "daily" else leaderboard_text(kind)
            try:
                bot_instance.answer_callback_query(call.id)
            except Exception:
                pass
            bot_instance.send_message(call.message.chat.id, txt, reply_markup=main_menu_kb(call.from_user.id))
        except Exception as e:
            bot_instance.answer_callback_query(call.id, f"❌ خطا: {e}", show_alert=True)

    @bot_instance.callback_query_handler(func=lambda call: call.data.startswith("unban:"))
    def cb_unban(call):
        try:
            if not is_admin(call.from_user.id):
                try:
                    bot_instance.answer_callback_query(call.id, "⛔ فقط ادمین می‌تواند این کار را کند.", show_alert=True)
                except Exception:
                    pass
                return
            try:
                target_id = int(call.data.split(":", 1)[1])
            except Exception:
                bot_instance.answer_callback_query(call.id, "❌ خطا در پردازش.", show_alert=True)
                return

            set_user_ban(target_id, False, banned_by=call.from_user.id)
            try:
                bot_instance.send_message(target_id, "✅ محرومیت شما توسط ادمین برداشته شد. می‌توانی دوباره از ربات استفاده کنی.")
            except Exception:
                pass
            try:
                bot_instance.answer_callback_query(call.id, f"✅ کاربر {target_id} آزاد شد.")
                bot_instance.edit_message_reply_markup(call.message.chat.id, call.message.message_id, reply_markup=None)
                u = get_user(target_id)
                bot_instance.send_message(
                    call.message.chat.id,
                    f"✅ کاربر <b>{user_display_name(u) if u else target_id}</b> از محرومیت آزاد شد.",
                    reply_markup=admin_kb(),
                )
            except Exception:
                pass
            audit(call.from_user.id, "manual_unban", target_id, "via inline button")
        except Exception as e:
            bot_instance.answer_callback_query(call.id, f"❌ خطا: {e}", show_alert=True)

    @bot_instance.callback_query_handler(func=lambda call: call.data.startswith("unbanall:"))
    def cb_unban_all(call):
        try:
            if not is_admin(call.from_user.id):
                bot_instance.answer_callback_query(call.id, "⛔ دسترسی نداری.", show_alert=True)
                return
            choice = call.data.split(":", 1)[1]
            if choice == "no":
                try:
                    bot_instance.edit_message_text("✅ لغو شد.", chat_id=call.message.chat.id, message_id=call.message.message_id)
                except Exception:
                    pass
                bot_instance.answer_callback_query(call.id)
                return
            n = unban_all_users(call.from_user.id)
            try:
                bot_instance.edit_message_text(f"✅ {n} کاربر آزاد شدند.", chat_id=call.message.chat.id, message_id=call.message.message_id)
            except Exception:
                bot_instance.send_message(call.message.chat.id, f"✅ {n} کاربر آزاد شدند.")
            bot_instance.answer_callback_query(call.id)
        except Exception as e:
            bot_instance.answer_callback_query(call.id, f"❌ خطا: {e}", show_alert=True)

    @bot_instance.callback_query_handler(func=lambda call: call.data.startswith("bpage:"))
    def cb_banned_page(call):
        try:
            if not is_admin(call.from_user.id):
                bot_instance.answer_callback_query(call.id, "⛔ دسترسی نداری.", show_alert=True)
                return
            page = int(call.data.split(":", 1)[1])
            bot_instance.answer_callback_query(call.id)
            show_banned_users_page(call.message.chat.id, page)
        except Exception as e:
            bot_instance.answer_callback_query(call.id, f"❌ خطا: {e}", show_alert=True)

    @bot_instance.callback_query_handler(func=lambda call: call.data.startswith("ubstage:"))
    def cb_unban_stage(call):
        try:
            if not is_admin(call.from_user.id):
                bot_instance.answer_callback_query(call.id, "⛔ دسترسی نداری.", show_alert=True)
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
                bot_instance.edit_message_reply_markup(call.message.chat.id, call.message.message_id, reply_markup=kb)
            except Exception:
                pass
            bot_instance.answer_callback_query(call.id)
        except Exception as e:
            bot_instance.answer_callback_query(call.id, f"❌ خطا: {e}", show_alert=True)

    @bot_instance.callback_query_handler(func=lambda call: call.data == "ubsend")
    def cb_unban_send(call):
        try:
            if not is_admin(call.from_user.id):
                bot_instance.answer_callback_query(call.id, "⛔ دسترسی نداری.", show_alert=True)
                return
            st = get_state(call.from_user.id)
            staged = (st["data"].get("staged") if st else None) or []
            if not staged:
                bot_instance.answer_callback_query(call.id, "❌ لیست خالی است.", show_alert=True)
                return
            for target_id in staged:
                set_user_ban(int(target_id), False, banned_by=call.from_user.id)
                try:
                    bot_instance.send_message(int(target_id), "✅ محرومیت شما توسط ادمین برداشته شد.")
                except Exception:
                    pass
            clear_state(call.from_user.id)
            try:
                bot_instance.edit_message_text(f"✅ {len(staged)} کاربر آزاد شدند.", chat_id=call.message.chat.id, message_id=call.message.message_id)
            except Exception:
                bot_instance.send_message(call.message.chat.id, f"✅ {len(staged)} کاربر آزاد شدند.")
            bot_instance.answer_callback_query(call.id)
        except Exception as e:
            bot_instance.answer_callback_query(call.id, f"❌ خطا: {e}", show_alert=True)

    @bot_instance.callback_query_handler(func=lambda call: call.data.startswith("restoreautoban:"))
    def cb_restore_autoban(call):
        try:
            if not is_admin(call.from_user.id):
                bot_instance.answer_callback_query(call.id, "⛔ دسترسی نداری.", show_alert=True)
                return
            choice = call.data.split(":", 1)[1]
            if choice == "no":
                set_setting("autoban_enabled", "0")
                text = "🚦 محرومیت خودکار غیرفعال شد. هر وقت خواستی از پنل ادمین («🚦 وضعیت محرومیت خودکار») دوباره فعالش کن."
            else:
                set_setting("autoban_enabled", "1")
                text = "🚦 محرومیت خودکار فعال ماند/شد."
            try:
                bot_instance.edit_message_text(text, chat_id=call.message.chat.id, message_id=call.message.message_id)
            except Exception:
                bot_instance.send_message(call.message.chat.id, text)
            bot_instance.answer_callback_query(call.id)
        except Exception as e:
            bot_instance.answer_callback_query(call.id, f"❌ خطا: {e}", show_alert=True)

    @bot_instance.callback_query_handler(func=lambda call: call.data.startswith("remove_qa:"))
    def cb_remove_quiz_admin(call):
        try:
            if not is_admin(call.from_user.id):
                bot_instance.answer_callback_query(call.id, "⛔ دسترسی نداری.", show_alert=True)
                return
            target_id = int(call.data.split(":", 1)[1])
            remove_quiz_admin(call.message.chat.id, target_id)
            bot_instance.answer_callback_query(call.id, f"✅ دستیار {target_id} حذف شد.")
            bot_instance.edit_message_reply_markup(call.message.chat.id, call.message.message_id, reply_markup=None)
            bot_instance.send_message(call.message.chat.id, f"✅ دستیار {target_id} با موفقیت حذف شد.", reply_markup=admin_kb())
        except Exception as e:
            bot_instance.answer_callback_query(call.id, f"❌ خطا: {e}", show_alert=True)

    @bot_instance.callback_query_handler(func=lambda call: call.data.startswith("reset_bot:"))
    def cb_reset_bot(call):
        try:
            if not is_admin(call.from_user.id):
                bot_instance.answer_callback_query(call.id, "⛔ دسترسی نداری.", show_alert=True)
                return
            choice = call.data.split(":", 1)[1]
            if choice == "no":
                try:
                    bot_instance.edit_message_text("✅ لغو شد.", chat_id=call.message.chat.id, message_id=call.message.message_id)
                except Exception:
                    pass
                bot_instance.answer_callback_query(call.id)
                return
            reset_bot()
            try:
                bot_instance.edit_message_text("🗑 تمام اطلاعات ربات پاک شد.", chat_id=call.message.chat.id, message_id=call.message.message_id)
            except Exception:
                bot_instance.send_message(call.message.chat.id, "🗑 تمام اطلاعات ربات پاک شد.")
            bot_instance.answer_callback_query(call.id)
            broadcast_to_all_including_banned("🔄 ربات ریست شد. تمام اطلاعات پاک شد.\n\nلطفاً دوباره /start بزنید.")
        except Exception as e:
            bot_instance.answer_callback_query(call.id, f"❌ خطا: {e}", show_alert=True)

    @bot_instance.callback_query_handler(func=lambda call: call.data == "back_to_admin")
    def cb_back_to_admin(call):
        try:
            if not is_admin(call.from_user.id):
                bot_instance.answer_callback_query(call.id, "⛔ دسترسی نداری.", show_alert=True)
                return
            try:
                bot_instance.edit_message_reply_markup(call.message.chat.id, call.message.message_id, reply_markup=None)
            except Exception:
                pass
            bot_instance.send_message(call.message.chat.id, "🛠 پنل ادمین:", reply_markup=admin_kb())
            bot_instance.answer_callback_query(call.id)
        except Exception as e:
            bot_instance.answer_callback_query(call.id, f"❌ خطا: {e}", show_alert=True)

    @bot_instance.callback_query_handler(func=lambda call: call.data.startswith("test_subject:"))
    def cb_test_subject(call):
        try:
            subject = call.data.split(":", 1)[1]
            set_state(call.from_user.id, "test_count", {"subject": subject})
            bot_instance.send_message(call.message.chat.id, f"📝 تعداد تست درس {subject} را بفرست. مثال: 250\n\nبرای لغو: /cancel")
            bot_instance.answer_callback_query(call.id)
        except Exception as e:
            bot_instance.answer_callback_query(call.id, f"❌ خطا: {e}", show_alert=True)

    @bot_instance.callback_query_handler(func=lambda call: call.data == "test_new_subject")
    def cb_test_new_subject(call):
        try:
            set_state(call.from_user.id, "test_subject", {})
            bot_instance.send_message(call.message.chat.id, "📝 نام درس جدید را بفرست.\n\nبرای لغو: /cancel")
            bot_instance.answer_callback_query(call.id)
        except Exception as e:
            bot_instance.answer_callback_query(call.id, f"❌ خطا: {e}", show_alert=True)

    @bot_instance.callback_query_handler(func=lambda call: call.data == "noop")
    def cb_noop(call):
        bot_instance.answer_callback_query(call.id)

# راه‌اندازی اولیه و اجرا
init_db()
# quiz_mgr و اتصال آن باید در فایل اصلی مدیریت شود.
# این قطعه صرفاً کد اصلی ربات است.
```
