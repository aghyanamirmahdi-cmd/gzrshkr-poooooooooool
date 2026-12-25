# -*- coding: utf-8 -*-

import education
import random
import re
import html
import os
import json
import sqlite3
import threading
import tempfile
import token_crypto as tc
import promo
from redact import redact
import report_input
import smart_chat
import kb as knowledge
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

try:
    import profile_report   # خلاصه‌ی عملکرد و PDF کامل در «آمار من»
except Exception:
    profile_report = None

# =========================
# تنظیمات و نمونه‌های مشترک
# =========================
from config import (
    BOT_TOKEN, ADMIN_IDS, TZ, DB_PATH,
    DEFAULT_REQUIRED_CHANNEL, DEFAULT_REQUIRED_CHANNEL_LINK,
    DEFAULT_AUTO_BAN_DAYS, BANNED_PAGE_SIZE,
    DEFAULT_AUTOBAN_AFTER_DAYS, DEFAULT_REPORT_BACK_DAYS, DEFAULT_REPORT_AHEAD_DAYS
)
from config import BACKUP_CHAT_ID, ACCESS_CHAT_ID, SUPPORT_USERNAME

# ربات‌های ساخته‌شده از طریق «ساخت ربات من» با این متغیر اجرا می‌شوند و بخش فروش ربات را ندارند
IS_CHILD_BOT = os.getenv("IS_CHILD_BOT", "") == "1"

import group_guard
group_guard.install()   # هیچ کیبورد پایین‌صفحه‌ای در گروه فرستاده نمی‌شود
# مهلتِ «ارسال» فایل را requests از مهلت اتصال می‌گیرد؛ پیش‌فرض ۱۵ ثانیه برای آپلود بک‌آپ کم است
# (خطای «The write operation timed out»)
telebot.apihelper.CONNECT_TIMEOUT = 90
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
    "make_bot": "🤖 ساخت ربات من",
    "wallet": "💰 کیف پول",
    "medals": "🏅 مدال‌ها",
    "exam_center": "🧪 مرکز آزمون",
    "league": "🏟 لیگ مسابقه",
}

ADMIN_BUTTONS = {
    "scold_tone": "🎭 لحن سرزنش",
    "exam_qbank": "📝 بانک سوال",
    "broadcast": "📣 ارسال پیام همگانی",
    "export_excel": "📤 خروجی اکسل",
    "backup_tests": "📤 بک‌آپ تست‌ها",
    "restore": "🔄 بازیابی اطلاعات",
    "restore_merge": "🔁 بازیابی ادغامی",
    "reset": "🗑 ریست ربات",
    "users_list": "👥 لیست کاربران",
    "add_allowed": "✅ افزودن کاربر مجاز",
    "remove_allowed": "❌ حذف کاربر مجاز",
    "set_channel": "📢 تنظیم کانال اجباری",
    "remove_channel": "🗑 حذف کانال اجباری",
    "set_ban_days": "⛔ تنظیم مدت محرومیت",
    "set_ban_after": "⏳ تنظیم روزهای بدون گزارش",
    "set_report_window": "📅 تنظیم بازه‌ی ثبت گزارش",
    "view_banned": "👀 مشاهده محرومان",
    "unban_all": "🔓 آزاد کردن همه",
    "edit_user_report": "🔎 ادیت گزارش کاربر",
    "unban_user": "🔓 آزاد کردن کاربر",
    "global_stats": "📊 آمار کل",
    "toggle_autoban": "🚦 وضعیت محرومیت خودکار",
    "set_backup_interval": "⏱ تنظیم زمان بک‌آپ",
    "membership": "💎 مدیریت عضویت",
    "guide": "📖 راهنمای ادمین",
    "commands": "📋 دستورهای ادمین",
    "promo": "📢 پیام تبلیغاتی",
    "menu_users": "👥 کاربران",
    "menu_bans": "⛔ محرومیت‌ها",
    "menu_settings": "⚙️ تنظیمات ربات",
    "menu_backup": "💾 بک‌آپ و ابزار",
    "home": "🔙 پنل ادمین",
    "search_user": "🔎 جستجوی کاربر",
    "delete_user": "🗑 حذف کاربر",
    "badge_user": "🏷 برچسب‌گذاری",
    "bot_manage": "🤖 ربات‌های ساخته‌شده",
    "bot_settings": "💳 تنظیمات فروش ربات",
    "wallet_admin": "💰 کیف پول‌ها",
    "medals_admin": "🏅 مدیریت مدال‌ها",
    "gifts_admin": "🎁 هدیه‌ها",
    "sms_admin": "📱 یادآور پیامکی",
    "sellers": "🛡 فروشنده‌ها",
    "staff": "👮 ادمین‌های ربات",
    "button_visibility": "👁 نمایش/مخفی دکمه‌ها",
    "new_members": "👋 اعضای جدید",
    "smart_chat": "💬 پاسخ‌گوی هوشمند",
    "menu_button": "📱 دکمه‌ی کنار کادر پیام",
    "back": "↩️ بازگشت",
}

SETTINGS_BUTTONS = {
    "my_tone": "🎭 لحن ربات با من",
    "set_reminder": "⏰ تنظیم ساعت یادآوری",
    "toggle_reminder": "🔔 روشن/خاموش یادآوری",
    "set_group": "👥 گروه من",
    "set_goal": "🎯 تنظیم هدف ماهانه",
    "profile": "👤 پروفایل من",
    "toggle_id": "🆔 نمایش/پنهان‌کردن آیدی در رتبه‌بندی",
    "nickname": "🎭 اسم مستعار در رتبه‌بندی",
    "homework": "📝 یادآور تکلیف",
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
        hide_from_leaderboard INTEGER DEFAULT 0,
        show_id_in_ranking INTEGER DEFAULT 0,
        display_nickname TEXT DEFAULT ''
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
    CREATE TABLE IF NOT EXISTS memberships (
        user_id INTEGER PRIMARY KEY,
        status TEXT DEFAULT 'trial',
        started_at TEXT DEFAULT '',
        trial_ends TEXT DEFAULT '',
        vip_until TEXT DEFAULT '',
        decided_by INTEGER DEFAULT NULL,
        decided_at TEXT DEFAULT '',
        expiry_notified INTEGER DEFAULT 0
    )
    """)
    db_exec("""
    CREATE TABLE IF NOT EXISTS settings (
        key TEXT PRIMARY KEY,
        value TEXT DEFAULT ''
    )
    """)
    db_exec("""
    CREATE TABLE IF NOT EXISTS kb_entries (
        key TEXT PRIMARY KEY,
        titles TEXT NOT NULL,
        answer TEXT NOT NULL
    )
    """)
    db_exec("""
    CREATE TABLE IF NOT EXISTS parse_misses (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        text TEXT NOT NULL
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

    # گروه‌های مطالعاتی (هر گروه آمار، گزارش‌کار و سرزنش اختصاصی خودش را دارد)
    db_exec("""
    CREATE TABLE IF NOT EXISTS study_groups (
        chat_id INTEGER PRIMARY KEY,
        chat_title TEXT DEFAULT '',
        added_by INTEGER DEFAULT NULL,
        added_at TEXT DEFAULT ''
    )
    """)
    db_exec("""
    CREATE TABLE IF NOT EXISTS study_group_members (
        chat_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        verified_at TEXT DEFAULT '',
        PRIMARY KEY (chat_id, user_id)
    )
    """)

    # جداول کوییزِ قدیمی (حذف‌شده) برای حفظ داده و بک‌آپ
    init_quiz_tables(db_exec)

    import sms_reminder
    sms_reminder.init_tables(db_exec)
    import parent_support
    parent_support.init_tables(db_exec)

    # پروفایل کاربر (پیش‌فرض همه‌ی فیلدها پنهان است؛ public_fields = فیلدهای قابل‌نمایش برای دیگران)
    db_exec("""
    CREATE TABLE IF NOT EXISTS user_profiles (
        user_id INTEGER PRIMARY KEY,
        major TEXT DEFAULT '',
        university TEXT DEFAULT '',
        term INTEGER DEFAULT NULL,
        gpa REAL DEFAULT NULL,
        bio TEXT DEFAULT '',
        public_fields TEXT DEFAULT '',
        updated_at TEXT DEFAULT ''
    )
    """)

    ensure_column("user_profiles", "edu_level TEXT DEFAULT ''", "edu_level")
    ensure_column("user_profiles", "major_key TEXT DEFAULT ''", "major_key")
    ensure_column("users", "banned_until TEXT DEFAULT ''", "banned_until")
    ensure_column("users", "auto_ban_hits INTEGER DEFAULT 0", "auto_ban_hits")
    ensure_column("users", "hide_from_leaderboard INTEGER DEFAULT 0", "hide_from_leaderboard")
    ensure_column("users", "badge TEXT DEFAULT ''", "badge")
    ensure_column("users", "show_id_in_ranking INTEGER DEFAULT 0", "show_id_in_ranking")
    ensure_column("users", "display_nickname TEXT DEFAULT ''", "display_nickname")
    ensure_column("reports", "updated_at TEXT DEFAULT ''", "updated_at")
    ensure_column("reports", "edited_by INTEGER DEFAULT NULL", "edited_by")
    ensure_column("reports", "edit_count INTEGER DEFAULT 0", "edit_count")
    ensure_column("reports", "hide_tests INTEGER DEFAULT 0", "hide_tests")
    ensure_column("reports", "hide_pages INTEGER DEFAULT 0", "hide_pages")
    ensure_column("users", "grace_until TEXT DEFAULT ''", "grace_until")
    ensure_column("users", "unban_count INTEGER DEFAULT 0", "unban_count")
    ensure_column("study_groups", "scold_tone TEXT DEFAULT 'polite'", "scold_tone")
    ensure_column("study_group_members", "is_main INTEGER DEFAULT 0", "is_main")   # گروه اصلی کاربر (سرزنش و گزارش‌کار فقط آنجا)

    _set_setting_if_missing("required_channel_id", DEFAULT_REQUIRED_CHANNEL)
    _set_setting_if_missing("required_channel_link", DEFAULT_REQUIRED_CHANNEL_LINK)
    _set_setting_if_missing("auto_ban_days", str(DEFAULT_AUTO_BAN_DAYS))
    _set_setting_if_missing("daily_lb_sent_date", "")
    _set_setting_if_missing("last_backup_time", "")
    _set_setting_if_missing("backup_interval_minutes", "180")
    _set_setting_if_missing("last_backup_ts", "0")
    _set_setting_if_missing("trial_days", "3")
    _set_setting_if_missing("vip_default_days", "30")
    _set_setting_if_missing("new_member_mode", "free")
    _set_setting_if_missing("new_member_vip_days", "30")
    _set_setting_if_missing("menu_button_mode", "app")
    _set_setting_if_missing("last_scold_date", "")
    _set_setting_if_missing("autoban_enabled", "1")
    _set_setting_if_missing("autoban_after_days", str(DEFAULT_AUTOBAN_AFTER_DAYS))
    _set_setting_if_missing("report_back_days", str(DEFAULT_REPORT_BACK_DAYS))
    _set_setting_if_missing("report_ahead_days", str(DEFAULT_REPORT_AHEAD_DAYS))

    # مهاجرت: گروه گزارش‌کار قدیمی (تک‌گروهی) به‌عنوان گروه مطالعاتی ثبت شود
    try:
        rc = get_setting("report_chat_id", "").strip()
        if rc.lstrip("-").isdigit() and not db_exec("SELECT 1 FROM study_groups WHERE chat_id=?", (int(rc),), fetchone=True):
            db_exec("INSERT INTO study_groups (chat_id, chat_title, added_by, added_at) VALUES (?, ?, ?, ?)",
                    (int(rc), "", None, dt_str()))
    except Exception:
        pass

def _set_setting_if_missing(key: str, value: str):
    row = db_exec("SELECT value FROM settings WHERE key=?", (key,), fetchone=True)
    if not row:
        db_exec("INSERT INTO settings (key, value) VALUES (?, ?)", (key, value))

def init_quiz_tables(db_exec):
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
        s = _digits_en(str(v)).strip()
        if re.fullmatch(r"\d{1,3}([,٬]\d{3})+", s):   # جداکننده‌ی هزارگان: 1,500 → 1500
            s = re.sub(r"[,٬]", "", s)
        n = int(float(s.replace(",", ".")))
        return n if -2 ** 63 <= n < 2 ** 63 else default
    except Exception:
        return default

def safe_float(v: Any, default: Optional[float] = 0.0) -> Optional[float]:
    try:
        if v is None:
            return default
        s = _digits_en(str(v)).strip()
        if re.fullmatch(r"\d{1,3}([,٬]\d{3})+", s):   # 12,000 → 12000
            s = re.sub(r"[,٬]", "", s)
        return float(re.sub(r"[٫/,]", ".", s))           # ممیز فارسی: 17٫25 و 17/25
    except Exception:
        return default

def user_error(e: BaseException, what: str = "مشکلی پیش آمد.") -> str:
    """جزئیات خطا را فقط در لاگ ثبت می‌کند و پیام کوتاه و بی‌خطر برای کاربر برمی‌گرداند."""
    try:
        import traceback
        print("[error] " + "".join(traceback.format_exception(type(e), e, e.__traceback__)).strip())
    except Exception:
        print(f"[error] {e!r}")
    return f"❌ {what} لطفاً دوباره تلاش کن."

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

def norm_time(s: str) -> str:
    """9:30 یا ۲۱:۳۰ → 09:30 / 21:30 (رشته‌ی خالی = نامعتبر)"""
    try:
        return datetime.strptime(_digits_en(s or "").strip(), "%H:%M").strftime("%H:%M")
    except Exception:
        return ""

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
    """مالک همیشه؛ ادمین کمکی فقط داخل بخشی که به او داده شده (staff.py)."""
    if user_id in ADMIN_IDS:
        return True
    import staff
    return staff.allowed_now(user_id)

def is_staff(user_id: int) -> bool:
    import staff
    return staff.is_staff(user_id)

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

def get_autoban_after_days() -> int:
    """تعداد روزهای پیاپیِ بدون گزارش که باعث محرومیت خودکار می‌شود."""
    try:
        return max(1, int(get_setting("autoban_after_days", str(DEFAULT_AUTOBAN_AFTER_DAYS))))
    except Exception:
        return DEFAULT_AUTOBAN_AFTER_DAYS

def get_report_window() -> Tuple[int, int]:
    """(چند روز گذشته، چند روز آینده) که کاربر می‌تواند برایش گزارش ثبت کند."""
    def _get(key, default):
        try:
            return min(60, max(0, int(get_setting(key, str(default)))))
        except Exception:
            return default
    return _get("report_back_days", DEFAULT_REPORT_BACK_DAYS), _get("report_ahead_days", DEFAULT_REPORT_AHEAD_DAYS)

# ---------- زمان‌بندی بک‌آپ (قابل تنظیم توسط ادمین) ----------
DEFAULT_BACKUP_INTERVAL_MIN = 180      # پیش‌فرض: هر ۳ ساعت
MIN_BACKUP_INTERVAL_MIN = 5            # کمترین فاصله مجاز
MAX_BACKUP_INTERVAL_MIN = 60 * 24 * 30 # بیشترین فاصله مجاز: ۳۰ روز

def get_backup_interval_minutes() -> int:
    """فاصله‌ی بک‌آپ خودکار به دقیقه؛ 0 یعنی بک‌آپ خودکار خاموش است."""
    try:
        v = int(get_setting("backup_interval_minutes", str(DEFAULT_BACKUP_INTERVAL_MIN)))
    except Exception:
        return DEFAULT_BACKUP_INTERVAL_MIN
    if v <= 0:
        return 0
    return min(max(v, MIN_BACKUP_INTERVAL_MIN), MAX_BACKUP_INTERVAL_MIN)

def format_backup_interval(minutes: int) -> str:
    if minutes <= 0:
        return "خاموش"
    d, rem = divmod(minutes, 1440)
    h, m = divmod(rem, 60)
    parts = []
    if d: parts.append(f"{d} روز")
    if h: parts.append(f"{h} ساعت")
    if m: parts.append(f"{m} دقیقه")
    return "هر " + " و ".join(parts)

def parse_backup_interval(text: str) -> Optional[int]:
    """متن ادمین را به دقیقه تبدیل می‌کند. مثال‌ها: 30m ، 6h ، 1d ، 90 دقیقه ، 2 ساعت ، 1.5h
    عدد بدون واحد = ساعت. 0 / off / خاموش = غیرفعال. نامعتبر → None."""
    t = (text or "").strip().lower()
    t = t.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")).replace("٫", ".").replace(",", ".")
    if t in ("off", "خاموش", "غیرفعال", "غیر فعال", "0"):
        return 0
    m = re.match(r"^(\d+(?:\.\d+)?)\s*([a-zا-ی]*)$", t)
    if not m:
        return None
    num = float(m.group(1))
    unit = m.group(2)
    if unit in ("", "h", "hr", "hour", "hours", "ساعت", "س"):
        mult = 60
    elif unit in ("m", "min", "mins", "minute", "minutes", "دقیقه", "د"):
        mult = 1
    elif unit in ("d", "day", "days", "روز", "ر"):
        mult = 1440
    else:
        return None
    minutes = int(round(num * mult))
    if minutes <= 0:
        return 0
    if minutes < MIN_BACKUP_INTERVAL_MIN or minutes > MAX_BACKUP_INTERVAL_MIN:
        return None
    return minutes

def backup_is_due() -> bool:
    interval = get_backup_interval_minutes()
    if interval <= 0:
        return False
    try:
        last = float(get_setting("last_backup_ts", "0") or 0)
    except Exception:
        last = 0.0
    return (time_module.time() - last) >= interval * 60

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

_CHANNEL_ID_RE = re.compile(r"@[A-Za-z][A-Za-z0-9_]{3,31}|-100\d{5,}")

def required_channel_id() -> str:
    ch = get_setting("required_channel_id", DEFAULT_REQUIRED_CHANNEL).strip()
    # مقدار خرابی که قبلاً ذخیره شده (مثلاً متن یک دکمه، با فاصله یا بدون آن) کاربران را قفل نکند
    return ch if _CHANNEL_ID_RE.fullmatch(ch) else ""

def check_required_channel(raw: str) -> Tuple[str, str, str]:
    """(آیدی، لینک، خطا). فقط کانالی پذیرفته می‌شود که ربات در آن ادمین است."""
    left, _, link = (raw or "").partition("|")
    cid, link = _digits_en(left.strip()), link.strip()
    if not _CHANNEL_ID_RE.fullmatch(cid):
        return "", "", "شناسه باید به شکل @channelusername یا -100… باشد."
    if link and not re.fullmatch(r"https://t\.me/\S+", link):
        return "", "", "لینک باید با https://t.me/ شروع شود."
    try:
        bot.get_chat(cid)
        me = bot.get_chat_member(cid, bot.get_me().id)
        if me.status not in ("administrator", "creator"):
            return "", "", "ربات در این کانال ادمین نیست. اول ادمینش کن."
    except Exception:
        return "", "", "به این کانال دسترسی ندارم. آیدی را بررسی کن و ربات را ادمین کانال کن."
    if not link and cid.startswith("@"):
        link = "https://t.me/" + cid[1:]
    return cid, link, ""

def required_channel_link() -> str:
    return get_setting("required_channel_link", DEFAULT_REQUIRED_CHANNEL_LINK).strip()

# =========================
# تبدیل تاریخ میلادی به شمسی (در jalali.py)
# =========================
from jalali import gregorian_to_jalali, to_jalali, to_jalali_str, jalali_datetime_str, parse_jalali

# =========================
# اشتراک ربات (برای ربات‌های ساخته‌شده؛ در ربات اصلی غیرفعال است)
# =========================
_SUB_FMT = "%Y-%m-%d %H:%M:%S"
_SUB_FA = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")

def parse_sub_dt(s: str) -> Optional[datetime]:
    try:
        return datetime.strptime((s or "").strip(), _SUB_FMT).replace(tzinfo=TZ)
    except Exception:
        return None

def sub_remaining_text(end_dt: datetime) -> str:
    secs = (end_dt - now()).total_seconds()
    if secs <= 0:
        return "تمام شده"
    d, rem = divmod(int(secs), 86400)
    if d >= 30 and rem:
        d, rem = d + 1, 0   # روزهای زیاد را رو به بالا گرد می‌کنیم (۳۶۵ روز در لحظه‌ی ساخت)
    h = rem // 3600
    txt = f"{d} روز" if d else ""
    if d < 30:
        txt += (" و " if d else "") + f"{h} ساعت"
    return txt.translate(_SUB_FA)

def sub_summary(start_dt: datetime, end_dt: datetime) -> str:
    """متن نمایشی اشتراک: مدت کل، تاریخ شروع و پایان (شمسی)، باقی‌مانده و نوار پیشرفت."""
    total = max(1, (end_dt - start_dt).days)
    label = "۱ سال" if 360 <= total <= 370 else f"{total} روز".translate(_SUB_FA)
    span = (end_dt - start_dt).total_seconds() or 1
    used = min(100.0, max(0.0, (1 - (end_dt - now()).total_seconds() / span) * 100))
    return (
        f"📅 اشتراک ربات: {label}\n"
        f"▫️ شروع: {to_jalali(start_dt.date()).translate(_SUB_FA)}\n"
        f"▫️ پایان: {to_jalali(end_dt.date()).translate(_SUB_FA)}\n"
        f"⏳ باقی‌مانده: {sub_remaining_text(end_dt)}\n"
        f"{progress_bar(used)} {int(used)}٪ گذشته".translate(_SUB_FA)
    )

def subscription_dates():
    """(شروع، پایان) اشتراک این ربات یا None اگر ربات اصلی است."""
    end = parse_sub_dt(os.getenv("SUBSCRIPTION_END", ""))
    if not end:
        return None
    start = parse_sub_dt(os.getenv("SUBSCRIPTION_START", "")) or (end - timedelta(days=365))
    return start, end

def subscription_text() -> str:
    d = subscription_dates()
    return sub_summary(*d) if d else ""

def subscription_expired() -> bool:
    d = subscription_dates()
    return bool(d and now() >= d[1])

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

def user_display_html(row) -> str:
    return html.escape(user_display_name(row), quote=False)

def wants_id_in_ranking(user_id) -> bool:
    """آیا خودِ کاربر در تنظیمات اجازه داده آیدی (@یوزرنیم) او در رتبه‌بندی‌ها دیده شود؟ پیش‌فرض: خیر."""
    try:
        r = db_exec("SELECT show_id_in_ranking FROM users WHERE user_id=?", (int(user_id),), fetchone=True)
        return bool(r and int(r["show_id_in_ranking"] or 0))
    except Exception:
        return False

NICKNAME_MAX_LEN = 25

def get_nickname(user_id) -> str:
    """اسم مستعارِ انتخابیِ کاربر برای رتبه‌بندی‌ها؛ اگر نگذاشته باشد رشته‌ی خالی."""
    try:
        r = db_exec("SELECT display_nickname FROM users WHERE user_id=?", (int(user_id),), fetchone=True)
        return ((r["display_nickname"] if r else "") or "").strip()
    except Exception:
        return ""

def clean_nickname(text: str) -> Optional[str]:
    """اسم مستعار را اعتبارسنجی می‌کند؛ None یعنی نامعتبر. («@»، لینک و متن خیلی بلند مجاز نیست تا کسی جای یوزرنیم دیگران ننشیند.)"""
    t = re.sub(r"\s+", " ", (text or "").strip())
    if not t or len(t) > NICKNAME_MAX_LEN:
        return None
    low = t.lower()
    if "@" in t or "://" in low or "t.me" in low or "www." in low:
        return None
    return t

def ranking_display_name(row) -> str:
    """نام برای جدول‌های رتبه‌بندی: فقط اسم؛ @یوزرنیم فقط اگر خود فرد اجازه داده باشد. هرگز آیدی عددی نشان داده نمی‌شود."""
    if row is None:
        return "—"
    name = (get_nickname(row["user_id"]) or (row["first_name"] or "")).strip()
    username = (row["username"] or "").strip()
    allowed = wants_id_in_ranking(row["user_id"])
    if allowed and username:
        return f"{name} (@{username})" if name else f"@{username}"
    return name or "کاربر"

def ranking_name_html(row) -> str:
    return html.escape(ranking_display_name(row), quote=False)

def user_admin_link(row) -> str:
    """نام کاربر به‌صورت لینک آبیِ قابل‌کلیک (باز شدن پروفایل). فقط برای فهرست‌های ادمین.
    بدون لینک، تلگرام فقط @یوزرنیم‌ها را آبی می‌کند و بقیه‌ی اسم‌ها متن ساده‌اند."""
    try:
        return user_link(int(row["user_id"]), user_display_name(row))
    except Exception:
        return user_display_html(row)

BADGE_MAX_LEN = 20
BADGE_PRESETS = ["👑 برتر", "🌟 پرتلاش", "🎓 دستیار", "💎 VIP", "🔥 مستمر", "🧠 نابغه"]

def get_badge(user_id) -> str:
    try:
        r = db_exec("SELECT badge FROM users WHERE user_id=?", (int(user_id),), fetchone=True)
        return ((r["badge"] if r else "") or "").strip()
    except Exception:
        return ""

def medals_inline(user_id) -> str:
    """ایموجی مدال‌های ویترین (حداکثر ۳) برای کنار اسم؛ در ربات فرزند یا اگر مدالی نباشد خالی."""
    if IS_CHILD_BOT:
        return ""
    try:
        import medals
        return medals.inline_medals(int(user_id))
    except Exception:
        return ""

def badge_html(user_id) -> str:
    """مدال‌های ویترین + برچسبِ ادمین برای کنار اسم در رتبه‌بندی‌ها؛ اگر هیچ‌کدام نباشد رشته‌ی خالی."""
    med = medals_inline(user_id)
    out = f" {med}" if med else ""
    b = get_badge(user_id)
    if b:
        out += f" <b>«{html.escape(b, quote=False)}»</b>"
    return out

def ranked_name_html(row) -> str:
    """اسم کاربر + برچسب ادمین (برای رتبه‌بندی‌ها)."""
    try:
        return ranking_name_html(row) + badge_html(row["user_id"])
    except Exception:
        return ranking_name_html(row)

def set_badge(user_id: int, text: str, actor_id: int):
    text = (text or "").strip()
    db_exec("UPDATE users SET badge=? WHERE user_id=?", (text, user_id))
    audit(actor_id, "badge_set" if text else "badge_clear", user_id, text)

def user_link(user_id: int, name: str) -> str:
    safe_name = html.escape((name or str(user_id)), quote=False)
    return f"<a href='tg://user?id={user_id}'>{safe_name}</a>"

def user_exists(user_id: int) -> bool:
    return get_user(user_id) is not None

def is_allowed(user_id: int) -> bool:
    """دسترسی فعال: ادمین، لیست قدیمی مجاز، VIP فعال، یا دوره رایگان/هدیه‌ی هنوز معتبر."""
    if is_staff(user_id):
        return True
    if is_legacy_allowed(user_id):
        return True
    return bool(membership_active(get_membership(user_id)))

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

# =========================
# عضویت: دوره رایگان / VIP / هدیه
# =========================
# منطق کلی:
#  - هر کاربری که ربات را استارت کند، به‌صورت خودکار «دوره رایگان» (پیش‌فرض ۳ روز) می‌گیرد.
#  - اطلاعات کامل او به گروه اعلان (یا پیوی ادمین‌ها) می‌رود و ادمین «VIP» یا «رایگان» را انتخاب می‌کند.
#  - VIP تا زمان تعیین‌شده (یا نامحدود) به همه‌چیز دسترسی دارد.
#  - کاربر رایگان بعد از پایان دوره پیام اتمام می‌گیرد و دسترسی‌اش بسته می‌شود.
#  - ادمین می‌تواند به هر تعداد کاربر «هدیه‌ی استفاده رایگان» با مدت دلخواه بدهد.
#  - کاربرانِ لیست قدیمیِ «کاربران مجاز» (allowed_users) دسترسی دائمی دارند.

_membership_lock = threading.Lock()
MEMBERSHIP_PAGE_SIZE = 8
_NOTICE_MARK = "📌 <b>وضعیت:</b>"
_DT_FMT = "%Y-%m-%d %H:%M:%S"
_DIGIT_MAP = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")

def _digits_en(s: str) -> str:
    return (s or "").translate(_DIGIT_MAP)

def jdt(s: str) -> str:
    """تاریخ و ساعت جلالی از رشته‌ی 'YYYY-MM-DD HH:MM:SS'."""
    try:
        d = datetime.strptime(s, _DT_FMT)
        return f"{to_jalali(d.date())} {d.strftime('%H:%M')}"
    except Exception:
        return "—"

def _plus_days(base_str: str, days: int) -> str:
    base = datetime.strptime(base_str, _DT_FMT)
    return (base + timedelta(days=int(days))).strftime(_DT_FMT)

def _remaining_text(end_str: str) -> str:
    try:
        secs = (datetime.strptime(end_str, _DT_FMT) - datetime.strptime(dt_str(), _DT_FMT)).total_seconds()
    except Exception:
        return ""
    if secs <= 0:
        return "تمام شده"
    days = int(secs // 86400)
    hours = int((secs % 86400) // 3600)
    if days >= 1:
        return f"{days} روز و {hours} ساعت مانده"
    mins = int((secs % 3600) // 60)
    return f"{hours} ساعت و {mins} دقیقه مانده"

def get_trial_days() -> int:
    try:
        return max(0, min(365, int(get_setting("trial_days", "3"))))
    except Exception:
        return 3

def get_vip_default_days() -> int:
    """0 یعنی نامحدود."""
    try:
        return max(0, min(3650, int(get_setting("vip_default_days", "30"))))
    except Exception:
        return 30

def fmt_days(d: int) -> str:
    return "نامحدود ♾" if int(d) == 0 else f"{int(d)} روز"

def get_new_member_mode() -> str:
    """وضعیت خودکار عضو تازه‌وارد: free (دوره رایگان) یا vip."""
    return "vip" if get_setting("new_member_mode", "free") == "vip" else "free"

def get_new_member_vip_days() -> int:
    """0 یعنی نامحدود."""
    try:
        return max(0, min(3650, int(get_setting("new_member_vip_days", "30"))))
    except Exception:
        return 30

def is_auto_vip(row) -> bool:
    """VIPای که خودِ ربات هنگام ورود داده (decided_by=0) و ادمین هنوز درباره‌اش تصمیم نگرفته."""
    return bool(row and (row["status"] or "") == "vip" and row["decided_by"] == 0)

def get_access_chat_id() -> Optional[int]:
    raw = (ACCESS_CHAT_ID or get_setting("access_chat_id", "")).strip()
    try:
        return int(raw) if raw else None
    except ValueError:
        return None

def get_membership(user_id: int):
    return db_exec("SELECT * FROM memberships WHERE user_id=?", (user_id,), fetchone=True)

def is_legacy_allowed(user_id: int) -> bool:
    return db_exec("SELECT 1 FROM allowed_users WHERE user_id=?", (user_id,), fetchone=True) is not None

def _vip_active(row) -> bool:
    return bool(row and (row["status"] or "") == "vip" and (not (row["vip_until"] or "") or (row["vip_until"] or "") > dt_str()))

def _trial_active(row) -> bool:
    return bool(row and (row["trial_ends"] or "") and (row["trial_ends"] or "") > dt_str())

def membership_active(row) -> str:
    if _vip_active(row): return "vip"
    if _trial_active(row): return "trial"
    return ""

def access_kind(user_id: int) -> str:
    """admin | legacy | vip | trial | expired | none"""
    if is_staff(user_id): return "admin"
    if is_legacy_allowed(user_id): return "legacy"
    row = get_membership(user_id)
    if not row: return "none"
    return membership_active(row) or "expired"

def access_badge(user_id: int) -> str:
    return {"admin": "👑", "legacy": "💎", "vip": "💎", "trial": "🆓", "expired": "⌛", "none": "▫️"}.get(access_kind(user_id), "▫️")

def access_label(user_id: int) -> str:
    return {"admin": "ادمین", "legacy": "مجاز (دائمی)", "vip": "VIP", "trial": "رایگان (فعال)",
            "expired": "منقضی", "none": "ندارد"}.get(access_kind(user_id), "—")

def access_ids_sql() -> str:
    """زیرکوئری آیدی همه‌ی کاربرانی که الان دسترسی فعال دارند (لیست قدیمی + VIP + رایگان/هدیه)."""
    n = dt_str()
    return (
        "(SELECT user_id FROM allowed_users UNION SELECT user_id FROM memberships "
        f"WHERE (status='vip' AND (COALESCE(vip_until,'')='' OR vip_until>'{n}')) "
        f"OR COALESCE(trial_ends,'')>'{n}')"
    )

def expiry_text(user_id: int) -> str:
    row = get_membership(user_id)
    was_vip = bool(row and (row["status"] or "") == "vip")
    if was_vip:
        return ("⏰ <b>مدت عضویت ویژه‌ی شما به اتمام رسید.</b>\n\n"
                f"برای تمدید عضویت ویژه به آیدی {SUPPORT_USERNAME} پیام بدهید.")
    return ("⏰ <b>مدت استفاده رایگان شما به اتمام رسیده است</b> و دیگر نمی‌توانید از ربات استفاده کنید.\n\n"
            f"💎 برای عضو ویژه (VIP) شدن به آیدی {SUPPORT_USERNAME} پیام بدهید.")

def membership_status_line(user_id: int) -> str:
    k = access_kind(user_id)
    row = get_membership(user_id)
    if k == "trial" and row:
        return f"\n\n🎁 دوره رایگان شما فعال است و تا {jdt(row['trial_ends'])} اعتبار دارد ({_remaining_text(row['trial_ends'])})."
    if k == "vip" and row:
        if not (row["vip_until"] or ""):
            return "\n\n💎 شما عضو ویژه هستید و به‌صورت نامحدود به همه‌ی امکانات دسترسی دارید."
        return f"\n\n💎 شما عضو ویژه هستید؛ اعتبار تا {jdt(row['vip_until'])} ({_remaining_text(row['vip_until'])})."
    return ""

# ---------- ایجاد دوره رایگان و اعلان به ادمین ----------

def ensure_membership(user):
    """اولین تعامل کاربر در چت خصوصی: دوره رایگان ساخته و اطلاعات برای ادمین ارسال می‌شود."""
    uid = user.id
    if is_staff(uid) or is_legacy_allowed(uid):
        return get_membership(uid)
    row = get_membership(uid)
    if row:
        return row
    created = False
    with _membership_lock:
        if not get_membership(uid):
            n = dt_str()
            if get_new_member_mode() == "vip":
                days = get_new_member_vip_days()
                db_exec(
                    "INSERT INTO memberships (user_id, status, started_at, trial_ends, vip_until, decided_by, decided_at) "
                    "VALUES (?, 'vip', ?, '', ?, 0, ?)",
                    (uid, n, _plus_days(n, days) if days else "", n),
                )
            else:
                db_exec(
                    "INSERT INTO memberships (user_id, status, started_at, trial_ends) VALUES (?, 'trial', ?, ?)",
                    (uid, n, _plus_days(n, get_trial_days())),
                )
            created = True
    if created:
        try:
            upsert_user(user)
        except Exception:
            pass
        threading.Thread(target=send_access_notice, args=(user,), daemon=True).start()
    return get_membership(uid)

def access_choice_kb(uid: int):
    kb = types.InlineKeyboardMarkup()
    kb.row(types.InlineKeyboardButton("💎 عضو VIP", callback_data=f"acc:v:{uid}"),
           types.InlineKeyboardButton("🆓 رایگان", callback_data=f"acc:f:{uid}"))
    return kb

def access_vip_kb(uid: int):
    kb = types.InlineKeyboardMarkup()
    kb.row(types.InlineKeyboardButton(f"⭐ پیش‌فرض ({fmt_days(get_vip_default_days())})", callback_data=f"acc:vd:{uid}:def"))
    kb.row(types.InlineKeyboardButton("۳۰ روز", callback_data=f"acc:vd:{uid}:30"),
           types.InlineKeyboardButton("۹۰ روز", callback_data=f"acc:vd:{uid}:90"))
    kb.row(types.InlineKeyboardButton("۱۸۰ روز", callback_data=f"acc:vd:{uid}:180"),
           types.InlineKeyboardButton("۳۶۵ روز", callback_data=f"acc:vd:{uid}:365"))
    kb.row(types.InlineKeyboardButton("♾ نامحدود", callback_data=f"acc:vd:{uid}:0"),
           types.InlineKeyboardButton("✏️ مدت دلخواه", callback_data=f"acc:vc:{uid}"))
    kb.row(types.InlineKeyboardButton("🔙 بازگشت", callback_data=f"acc:b:{uid}"))
    return kb

def access_decided_kb(uid: int):
    kb = types.InlineKeyboardMarkup()
    kb.row(types.InlineKeyboardButton("🔄 تغییر وضعیت", callback_data=f"acc:r:{uid}"))
    return kb

def _build_notice_details(user, row) -> str:
    uid = user.id
    full = " ".join(x for x in [(user.first_name or ""), (getattr(user, "last_name", "") or "")] if x).strip() or "—"
    uname = getattr(user, "username", "") or ""
    bio = ""
    try:
        bio = (bot.get_chat(uid).bio or "").strip()
    except Exception:
        pass
    total = db_exec("SELECT COUNT(*) AS c FROM users", fetchone=True)["c"]
    lines = [
        "🆕 <b>کاربر جدید ربات را استارت کرد</b>",
        "━━━━━━━━━━━━━━",
        f"👤 <b>نام:</b> {html.escape(full, quote=False)}",
        f"🔗 <b>یوزرنیم:</b> {('@' + html.escape(uname, quote=False)) if uname else 'ندارد'}",
        f"🆔 <b>آیدی عددی:</b> <code>{uid}</code>",
        f"📎 <b>پروفایل:</b> <a href='tg://user?id={uid}'>باز کردن پروفایل</a>",
        f"🌐 <b>زبان تلگرام:</b> {html.escape(getattr(user, 'language_code', '') or '—', quote=False)}",
        f"✨ <b>تلگرام پریمیوم:</b> {'بله' if getattr(user, 'is_premium', False) else 'خیر'}",
    ]
    if bio:
        lines.append(f"📝 <b>بایو:</b> {html.escape(bio[:200], quote=False)}")
    lines += [
        f"🕒 <b>زمان استارت:</b> {jdt(row['started_at'])}",
        (f"💎 <b>VIP خودکار تا:</b> {jdt(row['vip_until']) if row['vip_until'] else 'نامحدود ♾'}" if is_auto_vip(row)
         else f"🎁 <b>دوره رایگان تا:</b> {jdt(row['trial_ends'])} ({fmt_days(get_trial_days())})"),
        f"👥 <b>تعداد کل کاربران ربات:</b> {total}",
        "━━━━━━━━━━━━━━",
    ]
    return "\n".join(lines)

def send_access_notice(user):
    try:
        row = get_membership(user.id)
        if not row:
            return
        state = "💎 خودکار VIP شد (در صورت نیاز تغییر بده)" if is_auto_vip(row) else "⏳ در انتظار تصمیم ادمین"
        text = _build_notice_details(user, row) + f"\n{_NOTICE_MARK} {state}"
        kb = access_choice_kb(user.id)
        chat_id = get_access_chat_id()
        if chat_id:
            try:
                bot.send_message(chat_id, text, reply_markup=kb, disable_web_page_preview=True)
                return
            except Exception as e:
                _notify_admins(f"⚠️ ارسال اعلان کاربر جدید به گروه اعلان ناموفق بود:\n{html.escape(str(e))}\nاعلان‌ها به پیوی ادمین‌ها می‌آید.")
        import staff
        for admin_id in staff.recipients("membership"):
            try:
                bot.send_message(admin_id, text, reply_markup=kb, disable_web_page_preview=True)
            except Exception:
                pass
    except Exception as e:
        print(f"send_access_notice error: {e}")

# ---------- اعمال تصمیم‌ها ----------

def _ensure_row(uid: int):
    """برای کاربری که هنوز ردیف عضویت ندارد (مثلاً آیدی ناشناس) ردیف خالی می‌سازد."""
    with _membership_lock:
        if not get_membership(uid):
            db_exec("INSERT INTO memberships (user_id, status, started_at, trial_ends) VALUES (?, 'free', '', '')", (uid,))
    return get_membership(uid)

def apply_vip(uid: int, days: int, by: int, replace_auto: bool = False) -> str:
    """days=0 یعنی نامحدود. خروجی: تاریخ پایان ('' = نامحدود)."""
    row = _ensure_row(uid)
    n = dt_str()
    if int(days) == 0:
        until = ""
    else:
        keep = _vip_active(row) and (row["vip_until"] or "") and not (replace_auto and is_auto_vip(row))
        base = row["vip_until"] if keep else n
        until = _plus_days(base, int(days))
    db_exec("UPDATE memberships SET status='vip', vip_until=?, decided_by=?, decided_at=?, expiry_notified=0 WHERE user_id=?",
            (until, by, n, uid))
    audit(by, "vip_grant", uid, f"days={days}")
    return until

def apply_free(uid: int, by: int):
    row = _ensure_row(uid)
    n = dt_str()
    # کسی که خودکار VIP شده هنوز دوره‌ی رایگان ندارد: از لحظه‌ی ورودش برایش حساب می‌شود
    if is_auto_vip(row) and not (row["trial_ends"] or ""):
        db_exec("UPDATE memberships SET trial_ends=?, expiry_notified=0 WHERE user_id=?",
                (_plus_days(row["started_at"] or n, get_trial_days()), uid))
    db_exec("UPDATE memberships SET status='free', vip_until=?, decided_by=?, decided_at=? WHERE user_id=?",
            (n if _vip_active(row) else (row["vip_until"] or ""), by, n, uid))
    audit(by, "free_decision", uid, "")

def apply_gift(uid: int, days: int, by: int) -> str:
    """days روز استفاده‌ی رایگان به‌ازای هدیه اضافه می‌شود (از الان، یا از پایان دوره‌ی فعلی اگر هنوز فعال باشد)."""
    row = _ensure_row(uid)
    n = dt_str()
    base = row["trial_ends"] if _trial_active(row) else n
    ends = _plus_days(base, int(days))
    db_exec("UPDATE memberships SET trial_ends=?, expiry_notified=0 WHERE user_id=?", (ends, uid))
    audit(by, "gift_days", uid, f"days={days}")
    return ends

def notify_user_vip(uid: int, until: str) -> bool:
    if until:
        dur = f"⏳ اعتبار تا: <b>{jdt(until)}</b> ({_remaining_text(until)})"
    else:
        dur = "⏳ مدت: <b>نامحدود ♾</b>"
    try:
        bot.send_message(uid,
            "🌟 <b>تبریک!</b>\n\n"
            "شما توسط ادمین به <b>عضو ویژه (VIP)</b> تبدیل شدید 💎\n\n"
            "✅ دسترسی کامل و نامحدود به همه‌ی امکانات ربات\n"
            f"{dur}\n\n"
            "موفق باشی! 🚀", reply_markup=main_menu_kb(uid))
        return True
    except Exception:
        return False

def notify_user_gift(uid: int, days: int, ends: str) -> bool:
    try:
        bot.send_message(uid,
            "🎁 <b>یک هدیه برای شما!</b>\n\n"
            f"ادمین <b>{days} روز</b> استفاده‌ی رایگان از ربات به شما هدیه داد.\n"
            f"⏳ دسترسی شما تا <b>{jdt(ends)}</b> فعال است ({_remaining_text(ends)}).\n\n"
            "از آن نهایت استفاده را ببر 📚", reply_markup=main_menu_kb(uid))
        return True
    except Exception:
        return False

def check_membership_expiry():
    """کاربرانی که دسترسی‌شان تمام شده یک‌بار پیام اتمام می‌گیرند."""
    rows = db_exec("SELECT * FROM memberships WHERE COALESCE(expiry_notified,0)=0", fetchall=True) or []
    for r in rows:
        uid = int(r["user_id"])
        if is_staff(uid) or is_legacy_allowed(uid) or membership_active(r):
            continue
        if not ((r["trial_ends"] or "") or (r["vip_until"] or "")):
            continue
        try:
            bot.send_message(uid, expiry_text(uid))
        except Exception:
            pass
        db_exec("UPDATE memberships SET expiry_notified=1 WHERE user_id=?", (uid,))
        time_module.sleep(0.05)

def membership_stats() -> dict:
    n = dt_str()
    vip_cond = "(status='vip' AND (COALESCE(vip_until,'')='' OR vip_until>?))"
    def c(sql, params=()):
        r = db_exec(sql, params, fetchone=True)
        return int(r["c"] or 0) if r else 0
    return {
        "vip": c(f"SELECT COUNT(*) AS c FROM memberships WHERE {vip_cond}", (n,)),
        "trial": c(f"SELECT COUNT(*) AS c FROM memberships WHERE COALESCE(trial_ends,'')>? AND NOT {vip_cond}", (n, n)),
        "expired": c(f"SELECT COUNT(*) AS c FROM memberships WHERE COALESCE(trial_ends,'')<=? AND NOT {vip_cond}", (n, n)),
        "pending": c("SELECT COUNT(*) AS c FROM memberships WHERE status='trial'"),
        "legacy": c("SELECT COUNT(*) AS c FROM allowed_users"),
    }

# ---------- پنل ادمین: مدیریت عضویت ----------

def _admin_name_link(user) -> str:
    return user_link(user.id, user.first_name or str(user.id))

def new_member_summary() -> str:
    if get_new_member_mode() == "vip":
        return f"💎 VIP — {fmt_days(get_new_member_vip_days())}"
    d = get_trial_days()
    return f"🆓 رایگان — {d} روز" if d else "بدون دسترسی (منتظر تأیید ادمین)"

def new_members_text() -> str:
    return ("👋 <b>اعضای جدید</b>\n\n"
            f"الان: <b>{new_member_summary()}</b>\n\n"
            f"🆓 مدت رایگان: <b>{get_trial_days()} روز</b>\n"
            f"💎 مدت VIP: <b>{fmt_days(get_new_member_vip_days())}</b>\n\n"
            "انتخاب کن کسی که از این به بعد وارد می‌شود چه باشد. روی کاربران فعلی اثری ندارد.")

def new_members_kb():
    vip = get_new_member_mode() == "vip"
    b = types.InlineKeyboardButton
    kb = types.InlineKeyboardMarkup()
    kb.row(b(("" if vip else "✅ ") + "🆓 رایگان", callback_data="mb:nmode:free"),
           b(("✅ " if vip else "") + "💎 VIP", callback_data="mb:nmode:vip"))
    kb.row(b("⏳ مدت رایگان", callback_data="mb:strial"),
           b("💎 مدت VIP", callback_data="mb:ndays"))
    return kb

def membership_panel_text() -> str:
    st = membership_stats()
    chat_id = get_access_chat_id()
    grp = f"✅ تنظیم شده (<code>{chat_id}</code>)" if chat_id else "❌ تنظیم نشده (اعلان‌ها به پیوی ادمین‌ها می‌رود)"
    return (
        "💎 <b>مدیریت عضویت</b>\n"
        "━━━━━━━━━━━━━━\n"
        f"👋 عضو جدید: <b>{new_member_summary()}</b>\n"
        f"⏳ مدت رایگان کاربر جدید: <b>{fmt_days(get_trial_days())}</b>\n"
        f"💎 مدت پیش‌فرض VIP: <b>{fmt_days(get_vip_default_days())}</b>\n"
        f"📍 گروه اعلان: {grp}\n"
        "━━━━━━━━━━━━━━\n"
        f"💎 VIP فعال: <b>{st['vip']}</b>\n"
        f"🆓 رایگان/هدیه فعال: <b>{st['trial']}</b>\n"
        f"⌛ منقضی‌شده: <b>{st['expired']}</b>\n"
        f"⏳ در انتظار تصمیم ادمین: <b>{st['pending']}</b>\n"
        f"📋 لیست قدیمی (دائمی): <b>{st['legacy']}</b>\n\n"
        "برای تنظیم گروه اعلان، ربات را در گروه ادمین کن و در همان گروه بفرست: <code>/setaccessgroup</code>"
    )

def membership_panel_kb():
    kb = types.InlineKeyboardMarkup()
    # دکمه‌ی قدیمیِ «🎁 هدیه استفاده رایگان» حذف شد؛ هدیه‌ها حالا فقط از «🎁 هدیه‌ها» (gifts.py) داده می‌شوند.
    kb.row(types.InlineKeyboardButton("💎 ارتقا به VIP", callback_data="mb:vip"))
    kb.row(types.InlineKeyboardButton("👋 اعضای جدید: رایگان یا VIP", callback_data="mb:new"))
    kb.row(types.InlineKeyboardButton("⏳ تنظیم مدت رایگان", callback_data="mb:strial"),
           types.InlineKeyboardButton("⭐ تنظیم مدت VIP", callback_data="mb:svip"))
    kb.row(types.InlineKeyboardButton("🔄 به‌روزرسانی", callback_data="mb:home"))
    return kb

def show_membership_panel(chat_id: int):
    bot.send_message(chat_id, membership_panel_text(), reply_markup=membership_panel_kb())

def _safe_edit(chat_id, msg_id, text, kb=None):
    try:
        bot.edit_message_text(text, chat_id=chat_id, message_id=msg_id, reply_markup=kb, disable_web_page_preview=True)
        return True
    except Exception as e:
        if "not modified" in str(e).lower():
            return True
        return False

def _mb_title(mode: str) -> str:
    return "🎁 <b>هدیه استفاده رایگان</b>" if mode == "gift" else "💎 <b>ارتقا به VIP</b>"

def _mb_query(q: str, page: int):
    where = ["1=1"]
    params: list = []
    if ADMIN_IDS:
        where.append("u.user_id NOT IN (" + ",".join(str(int(a)) for a in ADMIN_IDS) + ")")
    if q:
        like = f"%{q}%"
        where.append("(u.username LIKE ? OR u.first_name LIKE ? OR u.last_name LIKE ? OR CAST(u.user_id AS TEXT) LIKE ?)")
        params += [like, like, like, like]
    w = " AND ".join(where)
    total = int(db_exec(f"SELECT COUNT(*) AS c FROM users u WHERE {w}", tuple(params), fetchone=True)["c"] or 0)
    rows = db_exec(
        f"SELECT u.user_id, u.first_name, u.last_name, u.username FROM users u WHERE {w} "
        "ORDER BY u.created_at DESC, u.user_id DESC LIMIT ? OFFSET ?",
        tuple(params) + (MEMBERSHIP_PAGE_SIZE, page * MEMBERSHIP_PAGE_SIZE), fetchall=True,
    ) or []
    return total, rows

def mb_render_picker(admin_id: int, data: dict):
    q = (data.get("q") or "").strip()
    total, rows = _mb_query(q, int(data.get("page", 0)))
    pages = max(1, (total + MEMBERSHIP_PAGE_SIZE - 1) // MEMBERSHIP_PAGE_SIZE)
    page = min(max(0, int(data.get("page", 0))), pages - 1)
    if page != int(data.get("page", 0)):
        data["page"] = page
        total, rows = _mb_query(q, page)
    sel = set(int(x) for x in data.get("sel", []))
    kb = types.InlineKeyboardMarkup()
    for r in rows:
        rid = int(r["user_id"])
        nm = " ".join(x for x in [(r["first_name"] or ""), (r["last_name"] or "")] if x).strip() or str(rid)
        if r["username"]:
            nm += f" @{r['username']}"
        label = f"{'☑️' if rid in sel else '⬜'} {nm[:34]} {access_badge(rid)}"
        kb.add(types.InlineKeyboardButton(label, callback_data=f"mb:t:{rid}"))
    nav = []
    if page > 0:
        nav.append(types.InlineKeyboardButton("◀️ قبلی", callback_data=f"mb:pg:{page - 1}"))
    nav.append(types.InlineKeyboardButton(f"{page + 1}/{pages}", callback_data="noop"))
    if page < pages - 1:
        nav.append(types.InlineKeyboardButton("بعدی ▶️", callback_data=f"mb:pg:{page + 1}"))
    kb.row(*nav)
    kb.row(types.InlineKeyboardButton("☑️ انتخاب همه‌ی صفحه", callback_data="mb:all"),
           types.InlineKeyboardButton("🧹 پاک‌سازی انتخاب", callback_data="mb:clr"))
    kb.row(types.InlineKeyboardButton("🔎 جستجو", callback_data="mb:srch"),
           types.InlineKeyboardButton("🆔 ورود آیدی‌ها", callback_data="mb:ids"))
    if q:
        kb.row(types.InlineKeyboardButton("❌ حذف فیلتر جستجو", callback_data="mb:nq"))
    kb.row(types.InlineKeyboardButton(f"✅ ادامه ({len(sel)} نفر)", callback_data="mb:next"),
           types.InlineKeyboardButton("🏠 پنل", callback_data="mb:home"))
    text = (
        f"{_mb_title(data.get('mode', 'gift'))}\n"
        "━━━━━━━━━━━━━━\n"
        "کاربران را با لمس انتخاب کن (چندتایی)؛ بعد «ادامه» را بزن.\n"
        "💎 VIP | 🆓 رایگان فعال | ⌛ منقضی | ▫️ بدون دسترسی\n\n"
        + (f"🔎 فیلتر: <code>{html.escape(q, quote=False)}</code>\n" if q else "")
        + f"👥 نتیجه: <b>{total}</b> | ✅ انتخاب‌شده: <b>{len(sel)}</b>"
    )
    _safe_edit(data["chat_id"], data["msg_id"], text, kb)

def mb_duration_kb(mode: str):
    kb = types.InlineKeyboardMarkup()
    if mode == "gift":
        kb.row(*[types.InlineKeyboardButton(f"{d} روز", callback_data=f"mb:do:{d}") for d in (1, 3, 7)])
        kb.row(*[types.InlineKeyboardButton(f"{d} روز", callback_data=f"mb:do:{d}") for d in (14, 30)])
    else:
        kb.row(types.InlineKeyboardButton(f"⭐ پیش‌فرض ({fmt_days(get_vip_default_days())})", callback_data="mb:do:def"))
        kb.row(*[types.InlineKeyboardButton(f"{d} روز", callback_data=f"mb:do:{d}") for d in (30, 90)])
        kb.row(*[types.InlineKeyboardButton(f"{d} روز", callback_data=f"mb:do:{d}") for d in (180, 365)])
        kb.row(types.InlineKeyboardButton("♾ نامحدود", callback_data="mb:do:0"))
    kb.row(types.InlineKeyboardButton("✏️ مدت دلخواه", callback_data="mb:cust"))
    kb.row(types.InlineKeyboardButton("🔙 بازگشت به انتخاب", callback_data="mb:back"))
    return kb

def mb_apply(admin_id: int, data: dict, days: int):
    mode = data.get("mode", "gift")
    sel = [int(x) for x in data.get("sel", [])]
    ok_dm = fail_dm = 0
    for uid in sel:
        try:
            if mode == "gift":
                ends = apply_gift(uid, days, admin_id)
                sent = notify_user_gift(uid, days, ends)
            else:
                until = apply_vip(uid, days, admin_id)
                sent = notify_user_vip(uid, until)
            ok_dm += 1 if sent else 0
            fail_dm += 0 if sent else 1
        except Exception:
            fail_dm += 1
        time_module.sleep(0.05)
    clear_state(admin_id)
    what = f"🎁 {days} روز استفاده رایگان" if mode == "gift" else f"💎 VIP ({fmt_days(days)})"
    text = (
        "✅ <b>انجام شد</b>\n━━━━━━━━━━━━━━\n"
        f"{what} برای <b>{len(sel)}</b> کاربر ثبت شد.\n"
        f"📨 پیام به کاربر رسید: <b>{ok_dm}</b>\n"
        f"⚠️ پیام نرسید (ربات را استارت نکرده/بلاک کرده): <b>{fail_dm}</b>\n"
        "(دسترسی در هر صورت ثبت شده است.)"
    )
    kb = types.InlineKeyboardMarkup()
    kb.row(types.InlineKeyboardButton("🏠 بازگشت به پنل", callback_data="mb:home"))
    _safe_edit(data["chat_id"], data["msg_id"], text, kb)

def _parse_int(text: str) -> Optional[int]:
    t = _digits_en((text or "").strip())
    return int(t) if t.isdigit() else None

def handle_membership_state(message, st) -> bool:
    state = st.get("state", "")
    if state not in ("mb_search", "mb_ids", "mb_custom", "mb_set_trial", "mb_set_vipdays", "mb_set_newdays", "acc_custom_vip"):
        return False
    uid = message.from_user.id
    if not is_staff(uid):
        clear_state(uid)
        return False
    data = st.get("data") or {}
    text = (message.text or "").strip()

    if state == "mb_search":
        data["q"] = text.lstrip("@").strip()
        data["page"] = 0
        set_state(uid, "mb_pick", data)
        try: bot.delete_message(message.chat.id, message.message_id)
        except Exception: pass
        mb_render_picker(uid, data)
        return True

    if state == "mb_ids":
        ids = [int(x) for x in re.findall(r"\d{5,}", _digits_en(text)) if int(x) < 2 ** 63]
        if not ids:
            bot.reply_to(message, "❌ آیدی عددی معتبر پیدا نشد. دوباره بفرست (چندتا را با فاصله/ویرگول/خط جدید جدا کن) یا /cancel")
            return True
        sel = set(int(x) for x in data.get("sel", []))
        known = [i for i in ids if user_exists(i)]
        sel.update(ids)
        data["sel"] = sorted(sel)
        set_state(uid, "mb_pick", data)
        note = f"✅ {len(ids)} آیدی اضافه شد."
        if len(known) < len(ids):
            note += f"\nℹ️ {len(ids) - len(known)} آیدی هنوز ربات را استارت نکرده؛ دسترسی ثبت می‌شود ولی پیام به آن‌ها نمی‌رسد."
        bot.send_message(message.chat.id, note)
        mb_render_picker(uid, data)
        return True

    if state == "mb_custom":
        n = _parse_int(text)
        mode = data.get("mode", "gift")
        if n is None or n > 3650 or (mode == "gift" and n < 1):
            bot.reply_to(message, "❌ عدد معتبر بفرست" + (" (۱ تا ۳۶۵۰)." if mode == "gift" else " (۰ = نامحدود، حداکثر ۳۶۵۰)."))
            return True
        mb_apply(uid, data, n)
        return True

    if state == "mb_set_trial":
        n = _parse_int(text)
        if n is None or n > 365:
            bot.reply_to(message, "❌ عدد بین ۰ تا ۳۶۵ بفرست (۰ = بدون دوره رایگان).")
            return True
        set_setting("trial_days", str(n))
        clear_state(uid)
        bot.send_message(message.chat.id, f"✅ مدت رایگان کاربران جدید روی <b>{fmt_days(n) if n else 'بدون دوره رایگان'}</b> تنظیم شد.\n(روی کاربران فعلی اثری ندارد.)", reply_markup=admin_kb())
        show_membership_panel(message.chat.id)
        return True

    if state == "mb_set_newdays":
        n = _parse_int(text)
        if n is None or n > 3650:
            bot.reply_to(message, "❌ عدد بین ۰ تا ۳۶۵۰ بفرست (۰ = نامحدود).")
            return True
        set_setting("new_member_vip_days", str(n))
        clear_state(uid)
        bot.send_message(message.chat.id, f"✅ مدت VIP اعضای جدید: <b>{fmt_days(n)}</b>", reply_markup=admin_kb())
        bot.send_message(message.chat.id, new_members_text(), reply_markup=new_members_kb())
        return True

    if state == "mb_set_vipdays":
        n = _parse_int(text)
        if n is None or n > 3650:
            bot.reply_to(message, "❌ عدد بین ۰ تا ۳۶۵۰ بفرست (۰ = نامحدود).")
            return True
        set_setting("vip_default_days", str(n))
        clear_state(uid)
        bot.send_message(message.chat.id, f"✅ مدت پیش‌فرض VIP روی <b>{fmt_days(n)}</b> تنظیم شد.", reply_markup=admin_kb())
        show_membership_panel(message.chat.id)
        return True

    if state == "acc_custom_vip":
        n = _parse_int(text)
        if n is None or n > 3650:
            bot.reply_to(message, "❌ عدد بین ۰ تا ۳۶۵۰ بفرست (۰ = نامحدود).")
            return True
        target = int(data["uid"])
        until = apply_vip(target, n, uid, replace_auto=True)
        sent = notify_user_vip(target, until)
        clear_state(uid)
        _finish_notice(data.get("chat_id"), data.get("msg_id"), data.get("base", ""), target, "vip", until, message.from_user)
        bot.send_message(message.chat.id, "✅ کاربر VIP شد." + ("" if sent else "\n⚠️ پیام به کاربر نرسید."), reply_markup=admin_kb())
        return True

    return False

def _finish_notice(chat_id, msg_id, base_details: str, target: int, kind: str, until: str, admin_user):
    """متن اعلان گروه را با تصمیم ادمین به‌روز می‌کند."""
    if not chat_id or not msg_id:
        return
    who = f"👮 توسط: {_admin_name_link(admin_user)}\n🕒 {jdt(dt_str())}"
    if kind == "vip":
        dur = "نامحدود ♾" if not until else f"تا {jdt(until)}"
        status = f"{_NOTICE_MARK} 💎 <b>VIP</b> — {dur}\n{who}"
    else:
        row = get_membership(target)
        status = (f"{_NOTICE_MARK} 🆓 <b>رایگان</b> — دسترسی تا {jdt(row['trial_ends']) if row else '—'}\n{who}")
    _safe_edit(chat_id, msg_id, base_details.rstrip() + "\n" + status, access_decided_kb(target))

def register_membership_handlers(bot_instance):
    @bot_instance.callback_query_handler(func=lambda c: (c.data or "").startswith("acc:"))
    def cb_access(call):
        try:
            if not is_admin(call.from_user.id):
                bot_instance.answer_callback_query(call.id, "⛔ فقط ادمین‌های ربات می‌توانند تصمیم بگیرند.", show_alert=True)
                return
            parts = call.data.split(":")
            act, target = parts[1], int(parts[2])
            msg = call.message
            admin_id = call.from_user.id
            full = (getattr(msg, "html_text", None) or msg.text or "")
            base = full.split(_NOTICE_MARK)[0] if _NOTICE_MARK in full else full

            if act == "v":
                bot_instance.edit_message_reply_markup(msg.chat.id, msg.message_id, reply_markup=access_vip_kb(target))
                bot_instance.answer_callback_query(call.id, "مدت VIP را انتخاب کن")
            elif act in ("b", "r"):
                bot_instance.edit_message_reply_markup(msg.chat.id, msg.message_id, reply_markup=access_choice_kb(target))
                bot_instance.answer_callback_query(call.id)
            elif act == "vd":
                d = parts[3]
                days = get_vip_default_days() if d == "def" else int(d)
                until = apply_vip(target, days, admin_id, replace_auto=True)
                sent = notify_user_vip(target, until)
                _finish_notice(msg.chat.id, msg.message_id, base, target, "vip", until, call.from_user)
                bot_instance.answer_callback_query(call.id, "✅ کاربر VIP شد" + ("" if sent else " (پیام به کاربر نرسید)"))
            elif act == "f":
                apply_free(target, admin_id)
                _finish_notice(msg.chat.id, msg.message_id, base, target, "free", "", call.from_user)
                bot_instance.answer_callback_query(call.id, "🆓 به‌عنوان کاربر رایگان ثبت شد")
            elif act == "vc":
                set_state(admin_id, "acc_custom_vip", {"uid": target, "chat_id": msg.chat.id, "msg_id": msg.message_id, "base": base})
                try:
                    bot_instance.send_message(admin_id, f"✏️ تعداد روز VIP برای کاربر <code>{target}</code> را بفرست.\n۰ = نامحدود\n\nبرای لغو: /cancel")
                    bot_instance.answer_callback_query(call.id, "مدت را در پیوی ربات بفرست 📩")
                except Exception:
                    clear_state(admin_id)
                    bot_instance.answer_callback_query(call.id, "ابتدا ربات را در پیوی استارت کن، بعد دوباره امتحان کن.", show_alert=True)
            else:
                bot_instance.answer_callback_query(call.id)
        except Exception as e:
            try: bot_instance.answer_callback_query(call.id, user_error(e), show_alert=True)
            except Exception: pass

    @bot_instance.callback_query_handler(func=lambda c: (c.data or "").startswith("mb:"))
    def cb_membership(call):
        try:
            admin_id = call.from_user.id
            if not is_admin(admin_id):
                bot_instance.answer_callback_query(call.id, "⛔ فقط ادمین.", show_alert=True)
                return
            parts = call.data.split(":")
            act = parts[1]
            msg = call.message
            st = get_state(admin_id) or {"state": "", "data": {}}
            data = st["data"] if st["state"] in ("mb_pick", "mb_search", "mb_ids", "mb_custom") else {}

            def ctx(d):
                d["chat_id"], d["msg_id"] = msg.chat.id, msg.message_id
                return d

            if act == "home":
                clear_state(admin_id)
                _safe_edit(msg.chat.id, msg.message_id, membership_panel_text(), membership_panel_kb())
                bot_instance.answer_callback_query(call.id)
            elif act in ("gift", "vip"):
                d = ctx({"mode": act, "sel": [], "page": 0, "q": ""})
                set_state(admin_id, "mb_pick", d)
                mb_render_picker(admin_id, d)
                bot_instance.answer_callback_query(call.id)
            elif act == "new":
                bot_instance.send_message(msg.chat.id, new_members_text(), reply_markup=new_members_kb())
                bot_instance.answer_callback_query(call.id)
            elif act == "nmode":
                set_setting("new_member_mode", "vip" if parts[2] == "vip" else "free")
                audit(admin_id, "new_member_mode", 0, parts[2])
                _safe_edit(msg.chat.id, msg.message_id, new_members_text(), new_members_kb())
                bot_instance.answer_callback_query(call.id, "✅ ذخیره شد")
            elif act == "ndays":
                set_state(admin_id, "mb_set_newdays", {})
                bot_instance.send_message(msg.chat.id, f"💎 مدت VIP اعضای جدید را (به روز) بفرست.\nمقدار فعلی: <b>{fmt_days(get_new_member_vip_days())}</b>\n۰ = نامحدود\n\nبرای لغو: /cancel")
                bot_instance.answer_callback_query(call.id)
            elif act == "strial":
                set_state(admin_id, "mb_set_trial", {})
                bot_instance.send_message(msg.chat.id, f"⏳ مدت رایگان کاربران جدید را (به روز) بفرست.\nمقدار فعلی: <b>{fmt_days(get_trial_days())}</b>\n۰ = بدون دوره رایگان\n\nبرای لغو: /cancel")
                bot_instance.answer_callback_query(call.id)
            elif act == "svip":
                set_state(admin_id, "mb_set_vipdays", {})
                bot_instance.send_message(msg.chat.id, f"⭐ مدت پیش‌فرض VIP را (به روز) بفرست.\nمقدار فعلی: <b>{fmt_days(get_vip_default_days())}</b>\n۰ = نامحدود\n\nبرای لغو: /cancel")
                bot_instance.answer_callback_query(call.id)
            elif act == "x":
                clear_state(admin_id)
                bot_instance.answer_callback_query(call.id)
            elif not data:
                bot_instance.answer_callback_query(call.id, "⌛ این منو منقضی شده؛ از پنل دوباره باز کن.", show_alert=True)
            else:
                data = ctx(data)
                if act == "t":
                    rid = int(parts[2]); sel = set(int(x) for x in data.get("sel", []))
                    sel.symmetric_difference_update({rid}); data["sel"] = sorted(sel)
                elif act == "pg":
                    data["page"] = int(parts[2])
                elif act == "all":
                    _, rows = _mb_query((data.get("q") or "").strip(), int(data.get("page", 0)))
                    sel = set(int(x) for x in data.get("sel", [])); sel.update(int(r["user_id"]) for r in rows); data["sel"] = sorted(sel)
                elif act == "clr":
                    data["sel"] = []
                elif act == "nq":
                    data["q"] = ""; data["page"] = 0
                elif act == "srch":
                    set_state(admin_id, "mb_search", data)
                    bot_instance.send_message(msg.chat.id, "🔎 نام، یوزرنیم یا بخشی از آیدی عددی را بفرست.\n\nبرای لغو: /cancel")
                    bot_instance.answer_callback_query(call.id); return
                elif act == "ids":
                    set_state(admin_id, "mb_ids", data)
                    bot_instance.send_message(msg.chat.id, "🆔 آیدی‌های عددی را بفرست (چندتا را با فاصله، ویرگول یا خط جدید جدا کن).\n\nبرای لغو: /cancel")
                    bot_instance.answer_callback_query(call.id); return
                elif act == "next":
                    if not data.get("sel"):
                        bot_instance.answer_callback_query(call.id, "اول حداقل یک کاربر انتخاب کن.", show_alert=True); return
                    set_state(admin_id, "mb_pick", data)
                    mode = data.get("mode", "gift")
                    what = "چند روز استفاده رایگان هدیه بدهم؟" if mode == "gift" else "مدت VIP چقدر باشد؟"
                    _safe_edit(msg.chat.id, msg.message_id,
                               f"{_mb_title(mode)}\n━━━━━━━━━━━━━━\n👥 انتخاب‌شده: <b>{len(data['sel'])}</b> نفر\n\n{what}", mb_duration_kb(mode))
                    bot_instance.answer_callback_query(call.id); return
                elif act == "back":
                    pass
                elif act == "cust":
                    set_state(admin_id, "mb_custom", data)
                    mode = data.get("mode", "gift")
                    bot_instance.send_message(msg.chat.id, "✏️ تعداد روز را بفرست." + ("" if mode == "gift" else " (۰ = نامحدود)") + "\n\nبرای لغو: /cancel")
                    bot_instance.answer_callback_query(call.id); return
                elif act == "do":
                    v = parts[2]
                    days = get_vip_default_days() if v == "def" else int(v)
                    bot_instance.answer_callback_query(call.id, "⏳ در حال انجام...")
                    mb_apply(admin_id, data, days)
                    return
                set_state(admin_id, "mb_pick", data)
                mb_render_picker(admin_id, data)
                bot_instance.answer_callback_query(call.id)
        except Exception as e:
            try: bot_instance.answer_callback_query(call.id, user_error(e), show_alert=True)
            except Exception: pass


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
        if member.status == "restricted" and getattr(member, "is_member", True):
            return True, ""   # کاربر محدودشده که هنوز عضو کانال است
        return False, ""
    except Exception as e:
        return False, str(e)

def access_denied_text(user_id: Optional[int] = None) -> str:
    if user_id is not None and get_membership(user_id):
        return expiry_text(user_id)
    extra = "" if IS_CHILD_BOT else "\n\n🤖 برای ساخت ربات اختصاصی خودت /mybot را بزن."
    return "⛔ دسترسی ندارید.\n\nاین ربات فقط برای کاربران مجاز فعال است." + extra

def join_required_text() -> str:
    ch = required_channel_id()
    return (
        "برای استفاده از ربات باید ابتدا عضو کانال اجباری شوید.\n\n"
        f"کانال: <b>{ch or 'تنظیم نشده'}</b>"
    )

def access_gate(message, *, require_channel: bool = True) -> bool:
    uid = message.from_user.id
    if is_staff(uid):
        upsert_user(message)
        touch_user(uid)
        if message.chat.type == "private":
            refresh_menu(bot, uid)
        return True

    if message.chat.type == "private":
        try:
            ensure_membership(message.from_user)
        except Exception as e:
            print(f"ensure_membership error: {e}")
        refresh_menu(bot, uid)

    if not is_allowed(uid):
        bot.send_message(message.chat.id, access_denied_text(uid))
        return False

    if is_banned(uid):
        u = get_user(uid)
        reason = (u["ban_reason"] or "").strip() if u else ""
        until = (u["banned_until"] or "").strip() if u else ""
        until_display = to_jalali_str(until) if until else "نامشخص"

        text = "⛔ <b>دسترسی شما موقتاً متوقف شده است.</b>"
        if reason:
            text += f"\n\nدلیل: {reason}"
        if until:
            text += f"\nپایان محرومیت: <b>{until_display}</b>"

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
    """منوی اصلی؛ هر ردیف یک موضوع: گزارش ← آمار ← آزمون و مدال ← پول و ربات ← تنظیمات و راهنما."""
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True)
    kb.row(MENU_BUTTONS["report_today"])
    kb.row(MENU_BUTTONS["my_stats"], MENU_BUTTONS["prev_reports"])
    kb.row(MENU_BUTTONS["streak"], MENU_BUTTONS["leaderboard"])
    if not IS_CHILD_BOT:
        kb.row(MENU_BUTTONS["exam_center"], MENU_BUTTONS["medals"])
        kb.row(MENU_BUTTONS["league"])
        kb.row(MENU_BUTTONS["wallet"], MENU_BUTTONS["make_bot"])
    kb.row(MENU_BUTTONS["settings"], MENU_BUTTONS["help"])
    if is_staff(user_id):
        kb.row(MENU_BUTTONS["admin_panel"])
    import button_visibility
    return button_visibility.filter_kb(kb, user_id)

def user_help_text(user_id: int) -> str:
    """راهنمای کاربر؛ متناسب با نقش همین ربات (مادر یا فرزند) و تنظیمات فعلی."""
    try:
        back, ahead = get_report_window()
    except Exception:
        back, ahead = 7, 7
    t = (
        "📖 <b>راهنمای ربات مطالعه</b>\n\n"
        "📚 <b>ثبت گزارش روزانه</b>\n"
        "«ثبت/ویرایش گزارش» را بزن و تاریخ را انتخاب کن. ربات به‌ترتیب می‌پرسد: ساعت مطالعه (مثلاً 4.5)، "
        "تعداد تست، تعداد صفحه، درس‌ها و توضیح اضافه. اگر موردی نداری فقط یک خط تیره (-) بفرست.\n"
        f"می‌توانی تا <b>{_fa_num(back)}</b> روز قبل و <b>{_fa_num(ahead)}</b> روز بعد را ثبت یا ویرایش کنی. "
        "برای لغو هر مرحله: /cancel\n\n"
        "📊 <b>آمار و پیشرفت</b>\n"
        "• «آمار من»: خلاصه‌ی امروز، هفته و ماه + دکمه‌ی دریافت گزارش کامل (PDF) با نمودار\n"
        "• «استریک»: تعداد روزهای پیاپی گزارش و بهترین رکوردت\n"
        "• هدف ساعت، تست و صفحه‌ی ماه را از «تنظیمات» تعیین کن؛ پیشرفتش داخل «آمار من» نشان داده می‌شود\n"
        "• «ثبت رکورد تست» (داخل «ثبت/ویرایش گزارش»): تعداد تست یک درس مشخص را جدا ثبت کن\n"
        "• «گزارش‌های قبلی»: ۱۰ گزارش آخرت\n\n"
        "🏆 <b>رتبه‌بندی</b>\n"
        "جدول امروز و ماه بر اساس ساعت، تست، استریک و صفحات. اگر نمی‌خواهی در جدول تست یا صفحات دیده شوی، "
        "هنگام ثبت گزینه‌ی «🙈 دوست ندارم» را بزن.\n\n"
        "⚙️ <b>تنظیمات</b>\n"
        "ساعت یادآوری روزانه (و خاموش/روشن‌کردنش)، انتخاب گروه، هدف ماهانه و پروفایل.\n"
        "🆔 آیدی (@یوزرنیم) تو به‌صورت پیش‌فرض در رتبه‌بندی‌ها نمایش داده <b>نمی‌شود</b>؛ اگر خواستی از «نمایش/پنهان‌کردن آیدی در رتبه‌بندی» روشنش کن. با «اسم مستعار در رتبه‌بندی» هم می‌توانی به‌جای اسم اکانتت یک اسم دلخواه نمایش بدهی.\n"
    )
    t += ("\n☰ <b>دستورها و لحن</b>\n"
          "با تایپ «/» فهرست دستورها می‌آید. لحن پیام‌های ربات با خودت را از «تنظیمات» ← «🎭 لحن ربات با من» "
          "یا /mytone عوض کن.\n")
    if mini_app_url():
        t += ("\n🧪 <b>مرکز آزمون</b> (/exam)\n"
              "از دکمه‌ی «مرکز آزمون» کنار کادر پیام یا دستور /exam وارد مینی‌اپ شو. "
              "سکه‌هایت را با /coins ببین.\n")
    try:
        if autoban_is_enabled():
            t += (f"\n⚠️ اگر <b>{_fa_num(get_autoban_after_days())}</b> روز پیاپی گزارش ثبت نکنی، "
                  "ممکن است ربات برای مدتی دسترسی‌ات را ببندد؛ پس هر روز یک گزارش کوتاه هم کافی است.\n")
    except Exception:
        pass
    if not IS_CHILD_BOT:
        t += (
            "\n🏟 <b>لیگ مسابقه</b> (/league)\n"
            "اعضای VIP می‌توانند در کانال یا گروه خودشان مسابقه بگذارند. برای شرکت، دکمه‌ی «شرکت می‌کنم» زیر پیام مسابقه "
            "را بزن؛ پاسخ درستِ سریع‌تر امتیاز بیشتری دارد (❤️ امتیاز گرفتی، 🤍 بی‌امتیاز).\n"
            "\n🏅 <b>مدال‌ها</b>\n"
            "با مطالعه، تست، استریک، اهداف و رتبه‌بندی خودکار مدال می‌گیری و می‌توانی چند مدال را کنار اسمت "
            "در ویترین بگذاری.\n"
            "__MEDAL_SELL__\n"
            "💰 <b>کیف پول</b>\n"
            "«افزایش موجودی» را بزن، کارت‌به‌کارت کن و عکس فیش را بفرست؛ بعد از تایید ادمین موجودی اضافه می‌شود. "
            "از موجودی برای ساخت یا تمدید ربات استفاده می‌شود و تراکنش‌هایت را همان‌جا می‌بینی.\n\n"
            "🤖 <b>ساخت ربات من</b> (/mybot)\n"
            "یک ربات اختصاصی روی توکن خودت می‌سازی (ربات مطالعه یا کتابخانه‌ی اپلودی) و ادمین کامل آن هستی. "
            "اشتراک هر ربات یک‌ساله است و تمدید می‌شود.\n\n"
            "🎁 <b>هدیه</b>\n"
            "گاهی ادمین یک «متن مخصوص» اعلام می‌کند. همان متن را <b>دقیقاً</b> در چت خصوصی ربات بنویس تا جایزه بگیری "
            "(هر نفر یک بار و تا پر نشدن ظرفیت).\n"
        )
        try:
            import medals as _md
            sell = (" می‌توانی مدال‌های قابل‌فروش را هم به اعتبار کیف پول تبدیل کنی (این اعتبار فقط برای خرید یا تمدید ربات است)."
                    if _md.sell_enabled() else "")
        except Exception:
            sell = ""
        t = t.replace("__MEDAL_SELL__\n", (sell.strip() + "\n" if sell else "") + "\n")
        try:
            t += membership_status_line(user_id)
        except Exception:
            pass
        t = t.rstrip() + f"\n\n💎 برای عضویت ویژه یا مشکل در استفاده به {SUPPORT_USERNAME} پیام بده."
    else:
        sup = os.getenv("SUPPORT_USERNAME", "").strip()
        try:
            t += membership_status_line(user_id)
        except Exception:
            pass
        t = t.rstrip()
        if sup:
            t += f"\n\n💬 برای سؤال یا مشکل در استفاده به {sup} پیام بده."
    if is_staff(user_id):
        t += "\n\n🛠 <b>ادمین:</b> از دکمه‌ی «پنل ادمین» وارد پنل شو و «📖 راهنمای ادمین» را بخوان."
    t += "\n\n📄 اگر ترجیح می‌دهی با آرامش بخوانی، دکمه‌ی زیر راهنمای کامل را به‌صورت فایل برایت می‌فرستد."
    return t

_WEEKDAYS_FA = ["دوشنبه", "سه‌شنبه", "چهارشنبه", "پنجشنبه", "جمعه", "شنبه", "یکشنبه"]  # بر اساس date.weekday()
_JALALI_RE = re.compile(r"\d{4}-\d{2}-\d{2}")

def _report_day_label(d: date, base: date, has_report: bool) -> str:
    diff = (d - base).days
    if diff == 0: rel = "امروز"
    elif diff == -1: rel = "دیروز"
    elif diff == 1: rel = "فردا"
    elif diff < 0: rel = f"{-diff} روز پیش"
    else: rel = f"{diff} روز بعد"
    mark = "✅" if has_report else "📅"
    return f"{mark} {rel} · {_WEEKDAYS_FA[d.weekday()]} {to_jalali(d)}".translate(_SUB_FA)

def report_window_dates() -> List[date]:
    back, ahead = get_report_window()
    base = today()
    return [base + timedelta(days=i) for i in range(-back, ahead + 1)]

def report_date_from_text(text: str) -> Optional[date]:
    """متن دکمه‌ی انتخاب روز را به تاریخ برمی‌گرداند؛ فقط روزهای داخل بازه‌ی مجاز پذیرفته می‌شود."""
    t = _digits_en(text or "")
    if not t.startswith(("📅", "✅")):
        return None
    m = _JALALI_RE.search(t)
    if not m:
        return None
    for d in report_window_dates():
        if to_jalali(d) == m.group(0):
            return d
    return None

def report_date_kb(user_id: Optional[int] = None):
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True)
    base = today()
    have = set()
    if user_id:
        rows = db_exec("SELECT report_date FROM reports WHERE user_id=?", (user_id,), fetchall=True) or []
        have = {str(r["report_date"])[:10] for r in rows}
    back, ahead = get_report_window()
    mk = lambda d: _report_day_label(d, base, d.isoformat() in have)
    kb.row(mk(base))
    past = [base - timedelta(days=i) for i in range(1, back + 1)]
    future = [base + timedelta(days=i) for i in range(1, ahead + 1)]
    for group in (past, future):
        for i in range(0, len(group), 2):
            kb.row(*[mk(d) for d in group[i:i + 2]])
    kb.row(MENU_BUTTONS["add_test"])      # رکورد تست یک درس؛ از منوی اصلی به اینجا منتقل شد
    kb.row("↩️ انصراف")
    import button_visibility
    return button_visibility.filter_kb(kb, user_id)

def report_date_prompt_text() -> str:
    back, ahead = get_report_window()
    parts = []
    if back: parts.append(f"{back} روز گذشته")
    if ahead: parts.append(f"{ahead} روز آینده")
    rng = " و ".join(parts) if parts else "فقط امروز"
    return (
        "📅 <b>گزارش کدام روز را ثبت می‌کنی؟</b>\n\n"
        f"می‌توانی برای امروز، {rng} گزارش ثبت کنی. روز مورد نظر را از دکمه‌های پایین انتخاب کن.\n\n"
        "✅ یعنی برای آن روز قبلاً گزارش ثبت شده؛ با انتخابش گزارش ویرایش می‌شود.\n\n"
        "📝 اگر فقط می‌خواهی تعداد تست یک درس را جدا ثبت کنی، «ثبت رکورد تست» را بزن."
    )

def settings_kb(user_id: Optional[int] = None):
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True)
    kb.row(SETTINGS_BUTTONS["set_reminder"], SETTINGS_BUTTONS["toggle_reminder"])
    kb.row(SETTINGS_BUTTONS["set_group"], SETTINGS_BUTTONS["set_goal"])
    kb.row(SETTINGS_BUTTONS["profile"], SETTINGS_BUTTONS["toggle_id"])
    kb.row(SETTINGS_BUTTONS["nickname"], SETTINGS_BUTTONS["homework"])
    kb.row(SETTINGS_BUTTONS["my_tone"])
    kb.row(SETTINGS_BUTTONS["back"])
    import button_visibility
    return button_visibility.filter_kb(kb, user_id)

# دستورهایی که در چت خصوصی کار می‌کنند (در منوی ☰ ادمین)
ADMIN_PRIVATE_COMMANDS = [
    ("admin", "پنل ادمین"), ("commands", "فهرست همه‌ی دستورها"), ("misses", "پیام‌های گزارشِ فهمیده‌نشده"), ("learn", "یاد دادن واژه به ربات"), ("forget", "پاک‌کردن واژه‌ی آموخته"), ("words", "فهرست واژه‌های آموخته"),
    ("promo", "ساخت پیام تبلیغاتی"),
    ("backupnow", "بک‌آپ فوری"), ("reportnow", "ارسال گزارش‌کار امروز به گروه‌ها"),
    ("groups", "گروه‌های مطالعاتی"), ("refreshgroups", "به‌روزرسانی اعضای گروه‌ها"), ("tone", "لحن سرزنش"),
    ("addsubject", "افزودن درس تست"), ("delsubject", "حذف درس تست"),
    ("report", "ثبت گزارش مطالعه"), ("stats", "آمار من"), ("leaderboard", "رتبه‌بندی"),
    ("streak", "استریک"), ("reports", "گزارش‌های قبلی"), ("goals", "اهداف"),
    ("start", "منوی اصلی"), ("help", "راهنما"), ("cancel", "لغو عملیات"),
    ("mytone", "لحن ربات با من"),
]
MOTHER_ONLY_COMMANDS = [("exam", "🧪 مرکز آزمون"), ("league", "🏟 لیگ مسابقه"), ("wallet", "💰 کیف پول"),
                        ("medals", "🏅 مدال‌ها"), ("mybot", "🤖 ساخت ربات من"),
                        ("coins", "🪙 سکه‌ها"), ("verify", "🛡 احراز هویت فروشنده")]
# فقط ربات مادر و تیم مدیریت
MOTHER_ADMIN_COMMANDS = [
    ("examadmin", "مدیریت مرکز آزمون"), ("qedit", "ویرایش سؤال‌ها"), ("examsite", "لینک سایت آزمون"),
    ("sellers", "مدیریت فروشنده‌ها"), ("sitetest", "تست اتصال سایت"),
    ("examexport", "انتقال بانک سؤال به سایت (مالک)"), ("examhistory", "انتقال سوابق به سایت (مالک)"),
    ("examlog", "خطاهای انتقال (مالک)"), ("mem", "مصرف حافظه (مالک)"),
]
# دستورهایی که باید داخل خود گروه زده شوند
ADMIN_GROUP_COMMANDS = [
    ("addgroup", "ثبت گروه مطالعاتی"), ("removegroup", "حذف گروه مطالعاتی"),
    ("setbackup", "تعیین گروه بک‌آپ"), ("unsetbackup", "حذف گروه بک‌آپ"),
    ("setaccessgroup", "تعیین گروه دسترسی"), ("unsetaccessgroup", "حذف گروه دسترسی"),
    ("groupstats", "آمار گروه"), ("tone", "لحن سرزنش گروه"), ("tagall", "تگ ادمین‌های گروه"),
]

def admin_private_commands():
    mother = [] if IS_CHILD_BOT else MOTHER_ADMIN_COMMANDS + MOTHER_ONLY_COMMANDS
    return ADMIN_PRIVATE_COMMANDS + [("admins", "ادمین‌های کمکی (مالک)")] + mother

def admin_commands_text() -> str:
    def lines(items):
        return "\n".join(f"/{c} — {d}" for c, d in items)
    return ("📋 <b>دستورهای ادمین</b>\n\n<b>در پیوی ربات:</b>\n" + lines(admin_private_commands())
            + "\n\n<b>داخل گروه:</b>\n" + lines(ADMIN_GROUP_COMMANDS))

USER_COMMANDS = [
    ("report", "📝 ثبت گزارش مطالعه"), ("stats", "📊 آمار من"), ("leaderboard", "🏆 رتبه‌بندی"),
    ("streak", "🔥 استریک"), ("reports", "🗂 گزارش‌های قبلی"), ("goals", "🎯 اهداف"),
    ("mytone", "🎭 لحن ربات با من"),
]
BASE_COMMANDS = [("start", "منوی اصلی"), ("help", "❓ راهنما"), ("cancel", "لغو عملیات")]

def menu_commands_for(user_id: int) -> list:
    """دستورهای منوی ☰ متناسب با دسترسیِ همین کاربر."""
    if is_staff(user_id):
        return admin_private_commands()
    if is_staff(user_id):
        return [("admin", "🛠 پنل ادمین")] + BASE_COMMANDS
    mother = [] if IS_CHILD_BOT else MOTHER_ONLY_COMMANDS
    if is_allowed(user_id) and not is_banned(user_id):
        cmds = USER_COMMANDS + mother + BASE_COMMANDS
    else:
        # بدون دسترسی/محروم: فقط چیزهایی که بدون عضویت کار می‌کنند
        cmds = [c for c in mother if c[0] in ("wallet", "mybot")] + BASE_COMMANDS
    import button_visibility
    off = button_visibility.hidden_commands()
    return [c for c in cmds if c[0] not in off]

_menu_cache: Dict[int, tuple] = {}

def mini_app_url() -> str:
    """آدرس مینی‌اپ مرکز آزمون؛ خالی اگر این ربات مینی‌اپ ندارد (فرزند، حالت سایت، بدون HTTPS)."""
    if IS_CHILD_BOT:
        return ""
    from exam_center import botside, site_access
    url = botside.webapp_url()
    return "" if site_access.site_mode() or not url.startswith("https://") else url

def chat_menu_button(with_app: bool = True):
    url = mini_app_url() if with_app and get_setting("menu_button_mode", "app") == "app" else ""
    if url:
        return types.MenuButtonWebApp(type="web_app", text="\u200eمرکز آزمون", web_app=types.WebAppInfo(url=url))
    return types.MenuButtonCommands(type="commands")

def toggle_menu_button(bot_instance, admin_id: int) -> str:
    if not mini_app_url():
        return ("⚠️ مینی‌اپ فعال نیست (EXAM_WEBAPP_URL تنظیم نشده یا مرکز آزمون روی حالت سایت است)؛ "
                "دکمه همان «☰ دستورها» می‌ماند.")
    new = "commands" if get_setting("menu_button_mode", "app") == "app" else "app"
    set_setting("menu_button_mode", new)
    _menu_cache.clear()
    setup_default_menu(bot_instance)
    refresh_menu(bot_instance, admin_id, force=True)
    now_text = "🧪 مینی‌اپ مرکز آزمون" if new == "app" else "☰ فهرست دستورها"
    return (f"✅ دکمه‌ی کنار کادر پیام: <b>{now_text}</b>\n"
            "برای بقیه با اولین پیامشان عوض می‌شود. برای برگشت، همین دکمه را دوباره بزن.")


def refresh_menu(bot_instance, user_id: int, force: bool = False):
    """فقط وقتی دسترسی کاربر عوض شده باشد (یا بعد از ری‌استارت) به تلگرام درخواست می‌زند."""
    try:
        cmds = tuple(menu_commands_for(user_id))
    except Exception as e:
        print(f"[menu] {user_id}: {e!r}")
        return
    # دکمه‌ی مینی‌اپ فقط برای کسی که دسترسی دارد و دکمه‌ی آزمون برایش مخفی نشده
    with_app = any(c[0] == "exam" for c in cmds)
    if not force and _menu_cache.get(user_id) == cmds:
        return
    _menu_cache[user_id] = cmds

    def _send():
        try:
            bot_instance.set_my_commands([types.BotCommand(c, d) for c, d in cmds],
                                         scope=types.BotCommandScopeChat(user_id))
            bot_instance.set_chat_menu_button(chat_id=user_id, menu_button=chat_menu_button(with_app))
        except Exception as e:                   # مثلاً کاربر ربات را بلاک کرده
            _menu_cache.pop(user_id, None)
            print(f"[menu] {user_id}: {e!r}")
    threading.Thread(target=_send, daemon=True).start()

def setup_admin_menu(bot_instance, admin_id: int):
    refresh_menu(bot_instance, admin_id, force=True)

def setup_default_menu(bot_instance):
    """منوی پیش‌فرض برای کسی که هنوز تعاملی نداشته."""
    try:
        bot_instance.set_my_commands([types.BotCommand(c, d) for c, d in BASE_COMMANDS],
                                     scope=types.BotCommandScopeAllPrivateChats())
        bot_instance.set_chat_menu_button(menu_button=chat_menu_button())
    except Exception as e:
        print(f"[menu] default: {e!r}")

def _only_permitted(kb):
    """برای ادمین کمکی، دکمه‌ی بخش‌های غیرمجاز از کیبورد حذف می‌شود."""
    import staff
    perms = staff.current_perms()
    if perms is None:
        return kb
    keys = {label: key for key, label in ADMIN_BUTTONS.items()}
    def ok(button):
        section = staff._find(staff._BUTTONS, keys.get(button["text"], ""))
        return section == staff.ANY or section in perms
    kb.keyboard = [r for r in ([b for b in row if ok(b)] for row in kb.keyboard) if r]
    return kb

def admin_kb():
    """پنل اصلی ادمین: چند بخش مرتب؛ جزئیات هر بخش در زیرمنوی خودش است."""
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)
    kb.row(ADMIN_BUTTONS["menu_users"], ADMIN_BUTTONS["menu_bans"])
    kb.row(ADMIN_BUTTONS["global_stats"], ADMIN_BUTTONS["broadcast"])
    kb.row(ADMIN_BUTTONS["menu_settings"], ADMIN_BUTTONS["menu_backup"])
    kb.row(ADMIN_BUTTONS["membership"], ADMIN_BUTTONS["guide"])
    kb.row(ADMIN_BUTTONS["commands"], ADMIN_BUTTONS["promo"])
    kb.row(ADMIN_BUTTONS["scold_tone"])
    if not IS_CHILD_BOT:
        kb.row(ADMIN_BUTTONS["bot_manage"], ADMIN_BUTTONS["bot_settings"])
        kb.row(ADMIN_BUTTONS["wallet_admin"], ADMIN_BUTTONS["medals_admin"])
        kb.row(ADMIN_BUTTONS["gifts_admin"], ADMIN_BUTTONS["exam_qbank"])
        kb.row(ADMIN_BUTTONS["sellers"])
    import staff
    if staff.current_perms() is None:          # فقط مالک
        kb.row(ADMIN_BUTTONS["staff"])
    kb.row(ADMIN_BUTTONS["back"])
    return _only_permitted(kb)

def admin_users_kb():
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)
    kb.row(ADMIN_BUTTONS["search_user"], ADMIN_BUTTONS["users_list"])
    kb.row(ADMIN_BUTTONS["add_allowed"], ADMIN_BUTTONS["remove_allowed"])
    kb.row(ADMIN_BUTTONS["delete_user"], ADMIN_BUTTONS["edit_user_report"])
    kb.row(ADMIN_BUTTONS["badge_user"])
    kb.row(ADMIN_BUTTONS["home"])
    return _only_permitted(kb)

def admin_bans_kb():
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)
    kb.row(ADMIN_BUTTONS["view_banned"], ADMIN_BUTTONS["unban_user"])
    kb.row(ADMIN_BUTTONS["unban_all"], ADMIN_BUTTONS["toggle_autoban"])
    kb.row(ADMIN_BUTTONS["set_ban_days"], ADMIN_BUTTONS["set_ban_after"])
    kb.row(ADMIN_BUTTONS["home"])
    return _only_permitted(kb)

def admin_settings_kb():
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)
    kb.row(ADMIN_BUTTONS["set_channel"], ADMIN_BUTTONS["remove_channel"])
    kb.row(ADMIN_BUTTONS["set_report_window"], ADMIN_BUTTONS["set_backup_interval"])
    kb.row(ADMIN_BUTTONS["sms_admin"], ADMIN_BUTTONS["button_visibility"])
    if IS_CHILD_BOT:
        kb.row(ADMIN_BUTTONS["new_members"])
    else:
        kb.row(ADMIN_BUTTONS["new_members"], ADMIN_BUTTONS["menu_button"])
    kb.row(ADMIN_BUTTONS["smart_chat"])
    kb.row(ADMIN_BUTTONS["home"])
    return _only_permitted(kb)

def admin_backup_kb():
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)
    kb.row(ADMIN_BUTTONS["export_excel"], ADMIN_BUTTONS["backup_tests"])
    kb.row(ADMIN_BUTTONS["restore"], ADMIN_BUTTONS["restore_merge"])
    kb.row(ADMIN_BUTTONS["reset"])
    kb.row(ADMIN_BUTTONS["home"])
    return _only_permitted(kb)

def default_lb_scope(user_id: int) -> str:
    """پیش‌فرض: اگر کاربر عضو گروهی است «هر دو» (گروه‌هایش + کل ربات = "b")؛ وگرنه کل ربات ("a")."""
    return "b" if user_member_groups(user_id) else "a"

def leaderboard_intro_text(scope: str) -> str:
    if scope == "b":
        return "🏆 رتبه‌بندی را انتخاب کن:\n🔀 محدوده: گروه‌های تو + کل ربات (هر دو نمایش داده می‌شود)"
    chat_id = None if scope == "a" else int(scope)
    return "🏆 رتبه‌بندی را انتخاب کن:\n" + scope_label_line(chat_id)

def leaderboard_inline(user_id: Optional[int] = None, scope: Optional[str] = None):
    kb = types.InlineKeyboardMarkup()
    groups = user_study_groups(user_id) if user_id is not None else []
    if scope is None:
        scope = default_lb_scope(user_id) if user_id is not None else "a"
    if groups:
        mark = lambda sc: "✅ " if scope == sc else ""
        if user_member_groups(user_id):
            kb.add(types.InlineKeyboardButton(f"{mark('b')}🔀 هر دو (گروه + کل ربات)", callback_data="lbs:b"))
        for g in groups:
            sc = str(int(g["chat_id"]))
            title = (g["chat_title"] or f"گروه {sc}").strip()
            kb.add(types.InlineKeyboardButton(f"{mark(sc)}👥 {title[:24]}", callback_data=f"lbs:{sc}"))
        kb.add(types.InlineKeyboardButton(f"{mark('a')}🌍 کل ربات", callback_data="lbs:a"))
    kb.add(
        types.InlineKeyboardButton("ساعت مطالعه", callback_data=f"lb:{scope}:hours"),
        types.InlineKeyboardButton("تست", callback_data=f"lb:{scope}:tests"),
    )
    kb.add(
        types.InlineKeyboardButton("استریک", callback_data=f"lb:{scope}:streak"),
        types.InlineKeyboardButton("صفحات", callback_data=f"lb:{scope}:pages"),
    )
    kb.add(types.InlineKeyboardButton("📅 رتبه‌بندی امروز", callback_data=f"lb:{scope}:daily"))
    return kb

def unban_user_inline(user_id: int):
    kb = types.InlineKeyboardMarkup()
    kb.add(types.InlineKeyboardButton("🔓 آزاد کردن", callback_data=f"unban:{user_id}"))
    return kb

# =========================
# وضعیت‌ها (state)
# =========================

def set_state(user_id: int, state: str = "", data: Optional[Dict[str, Any]] = None):
    if data and data.get("token"):          # توکن ربات مشتری نباید متن‌ساده در دیتابیس/بک‌آپ بماند
        data = dict(data)
        data["token"] = tc.enc(data["token"])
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
    if data.get("token"):
        try:
            data["token"] = tc.dec(data["token"])
        except tc.TokenCryptoError:
            data["token"] = ""
    return {"state": row["state"] or "", "data": data}

def cancel_flow(user_id: int, chat_id: int):
    clear_state(user_id)
    if chat_id < 0:
        return          # گروه/سوپرگروه: هیچ پیام و هیچ کیبوردی نباید در گروه ظاهر شود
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
        d -= timedelta(days=1)   # امروز هنوز فرصت دارد؛ ولی دیروز باید گزارش داشته باشد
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

def jalali_month_bounds(d: Optional[date] = None) -> Tuple[date, date, str]:
    """(اولین روز، آخرین روز، کلید YYYY-MM) ماه شمسیِ تاریخ d؛ report_date میلادی می‌ماند."""
    d = d or today()
    start = d - timedelta(days=int(to_jalali(d)[-2:]) - 1)
    nxt = start + timedelta(days=32)
    end = nxt - timedelta(days=int(to_jalali(nxt)[-2:]))
    return start, end, to_jalali(start)[:7]

def period_range(period: str) -> Tuple[str, str]:
    end = today()
    if period == "today":
        start = end
    elif period == "week":
        start = end - timedelta(days=6)
    elif period == "month":
        start = jalali_month_bounds(end)[0]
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

def monthly_aggregate(user_id: int, d: Optional[date] = None):
    """مجموع ماه شمسیِ تاریخ d (پیش‌فرض: امروز)."""
    start, end, _ = jalali_month_bounds(d)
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
        (user_id, start.isoformat(), end.isoformat()), fetchone=True,
    )

def _medals_hook(user_id: int):
    """بعد از هر فعالیتی که ممکن است مدال بدهد (غیرمسدودکننده؛ در ربات فرزند هیچ‌کاری نمی‌کند)."""
    if IS_CHILD_BOT:
        return
    try:
        import medals
        medals.on_activity(int(user_id))
    except Exception as _e:
        print(f"medals hook error: {_e!r}")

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
    _medals_hook(user_id)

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
    """تاریخ آخرین گزارش تا امروز (گزارش‌های روزهای آینده برای محاسبه‌ی غیبت حساب نمی‌شوند)."""
    row = db_exec(
        "SELECT report_date FROM reports WHERE user_id=? AND report_date<=? ORDER BY report_date DESC LIMIT 1",
        (user_id, today_str()), fetchone=True,
    )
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
    if q.isdecimal() and int(q) < 2 ** 63:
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
# گروه‌های مطالعاتی (چندگروهی)
# =========================

def get_study_groups():
    return db_exec("SELECT * FROM study_groups ORDER BY added_at ASC, chat_id ASC", fetchall=True) or []

def get_study_group(chat_id: int):
    return db_exec("SELECT * FROM study_groups WHERE chat_id=?", (chat_id,), fetchone=True)

def is_study_group(chat_id: int) -> bool:
    return get_study_group(chat_id) is not None

def study_group_title(chat_id: int) -> str:
    row = get_study_group(chat_id)
    title = (row["chat_title"] if row else "") or ""
    return title.strip() or f"گروه {chat_id}"

def add_study_group(chat_id: int, title: str, added_by: int):
    db_exec(
        """
        INSERT INTO study_groups (chat_id, chat_title, added_by, added_at)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(chat_id) DO UPDATE SET chat_title=excluded.chat_title
        """,
        (chat_id, title or "", added_by, dt_str()),
    )

def remove_study_group(chat_id: int):
    db_exec("DELETE FROM study_group_members WHERE chat_id=?", (chat_id,))
    db_exec("DELETE FROM study_groups WHERE chat_id=?", (chat_id,))

def study_group_member_ids(chat_id: int) -> set:
    rows = db_exec("SELECT user_id FROM study_group_members WHERE chat_id=?", (chat_id,), fetchall=True) or []
    return {int(r["user_id"]) for r in rows}

def add_study_member(chat_id: int, user_id: int) -> bool:
    """True اگر عضو جدید اضافه شد."""
    exists = db_exec("SELECT 1 FROM study_group_members WHERE chat_id=? AND user_id=?", (chat_id, user_id), fetchone=True)
    if exists:
        return False
    db_exec("INSERT OR IGNORE INTO study_group_members (chat_id, user_id, verified_at) VALUES (?, ?, ?)",
            (chat_id, user_id, dt_str()))
    return True

def remove_study_member(chat_id: int, user_id: int) -> bool:
    exists = db_exec("SELECT 1 FROM study_group_members WHERE chat_id=? AND user_id=?", (chat_id, user_id), fetchone=True)
    if not exists:
        return False
    db_exec("DELETE FROM study_group_members WHERE chat_id=? AND user_id=?", (chat_id, user_id))
    return True

def track_study_member(chat_id: int, user):
    """وقتی کاربری در یک گروه مطالعاتی پیام می‌دهد یا عضو می‌شود، عضو آن گروه ثبت می‌شود."""
    try:
        if user is None or getattr(user, "is_bot", False):
            return
        if not is_study_group(chat_id):
            return
        if not is_allowed(user.id):
            return
        add_study_member(chat_id, user.id)
    except Exception:
        pass

def _memberships_by_user() -> dict:
    """{user_id: [(chat_id, is_main), ...]} به ترتیب قدیمی‌ترین گروه اول."""
    rows = db_exec(
        """SELECT m.user_id, m.chat_id, COALESCE(m.is_main,0) AS is_main
           FROM study_group_members m JOIN study_groups g ON g.chat_id = m.chat_id
           ORDER BY g.added_at ASC, g.chat_id ASC""", fetchall=True) or []
    out: dict = {}
    for r in rows:
        out.setdefault(int(r["user_id"]), []).append((int(r["chat_id"]), int(r["is_main"])))
    return out

def _pick_main(ms: list) -> Optional[int]:
    if not ms:
        return None
    for cid, is_main in ms:
        if is_main:
            return cid
    return ms[0][0]      # انتخاب نکرده: قدیمی‌ترین گروهش

def user_main_group_id(user_id: int) -> Optional[int]:
    """گروهی که سرزنش و گزارش‌کار شبانه‌ی این کاربر در آن ارسال می‌شود."""
    return _pick_main(_memberships_by_user().get(int(user_id), []))

def user_member_groups(user_id: int) -> list:
    """گروه‌هایی که کاربر واقعاً عضوشان است (برخلاف user_study_groups که برای ادمین همه را برمی‌گرداند)."""
    return db_exec(
        """SELECT g.* FROM study_groups g JOIN study_group_members m ON m.chat_id = g.chat_id
           WHERE m.user_id = ? ORDER BY g.added_at ASC, g.chat_id ASC""", (int(user_id),), fetchall=True) or []

def set_user_main_group(user_id: int, chat_id: int) -> bool:
    if not db_exec("SELECT 1 FROM study_group_members WHERE chat_id=? AND user_id=?", (chat_id, user_id), fetchone=True):
        return False
    db_exec("UPDATE study_group_members SET is_main=0 WHERE user_id=?", (user_id,))
    db_exec("UPDATE study_group_members SET is_main=1 WHERE user_id=? AND chat_id=?", (user_id, chat_id))
    return True

def study_group_primary_member_ids(chat_id: int) -> set:
    """اعضایی که گروه اصلی‌شان همین گروه است."""
    return {uid for uid, ms in _memberships_by_user().items() if _pick_main(ms) == int(chat_id)}

def _primary_ids_sql(chat_id: int) -> str:
    ids = sorted(int(x) for x in study_group_primary_member_ids(chat_id))
    return "(" + (",".join(str(i) for i in ids) if ids else "NULL") + ")"

def my_group_text(uid: int) -> str:
    groups = user_member_groups(uid)
    if not groups:
        return ("👥 <b>گروه من</b>\n\nهنوز عضو هیچ گروه مطالعاتی‌ای نیستی.\n"
                "وقتی در گروهی که ادمین ثبت کرده عضو شوی یا پیام بدهی، اینجا نمایش داده می‌شود.")
    main = user_main_group_id(uid)
    lines = ["👥 <b>گروه من</b>\n"]
    for g in groups:
        cid = int(g["chat_id"])
        lines.append(f"{'⭐' if cid == main else '▫️'} {html.escape(study_group_title(cid), quote=False)}")
    if len(groups) > 1:
        lines.append("\nتو عضو چند گروه هستی. سرزنش شبانه و گزارش‌کار فقط در <b>گروه اصلی (⭐)</b> برایت ارسال می‌شود. "
                     "گروه اصلی را از دکمه‌های زیر انتخاب کن.")
    return "\n".join(lines)

def my_group_kb(uid: int):
    groups = user_member_groups(uid)
    if len(groups) < 2:
        return None
    main = user_main_group_id(uid)
    kb = types.InlineKeyboardMarkup()
    for g in groups:
        cid = int(g["chat_id"])
        kb.add(types.InlineKeyboardButton(f"{'⭐ ' if cid == main else ''}{study_group_title(cid)[:30]}", callback_data=f"mg:{cid}"))
    return kb

def user_groups_line(uid: int) -> str:
    """یک خط برای پروفایل/کارت ادمین: گروه(ها) با ⭐ روی اصلی."""
    groups = user_member_groups(uid)
    if not groups:
        return "—"
    main = user_main_group_id(uid)
    if len(groups) == 1:
        return html.escape(study_group_title(int(groups[0]["chat_id"])), quote=False)
    return "، ".join(("⭐" if int(g["chat_id"]) == main else "") + html.escape(study_group_title(int(g["chat_id"])), quote=False) for g in groups)

def user_study_groups(user_id: int) -> list:
    """گروه‌هایی که کاربر عضوشان است (ادمین‌ها همه‌ی گروه‌ها را می‌بینند)."""
    if is_admin(user_id):
        return get_study_groups()
    return db_exec(
        """
        SELECT g.* FROM study_groups g
        JOIN study_group_members m ON m.chat_id = g.chat_id
        WHERE m.user_id = ?
        ORDER BY g.added_at ASC, g.chat_id ASC
        """, (user_id,), fetchall=True,
    ) or []

def can_view_group_scope(user_id: int, chat_id: int) -> bool:
    if is_admin(user_id):
        return is_study_group(chat_id)
    return db_exec("SELECT 1 FROM study_group_members WHERE chat_id=? AND user_id=?", (chat_id, user_id), fetchone=True) is not None

def refresh_study_group_members(chat_id: int) -> dict:
    """عضویت واقعی کاربران مجاز را از تلگرام می‌پرسد (ربات باید در گروه ادمین باشد)."""
    result = {"checked": 0, "added": 0, "removed": 0, "errors": 0, "no_access": False}
    try:
        chat = bot.get_chat(chat_id)
        if getattr(chat, "title", None):
            db_exec("UPDATE study_groups SET chat_title=? WHERE chat_id=?", (chat.title, chat_id))
    except Exception:
        pass
    rows = db_exec(f"SELECT user_id FROM {access_ids_sql()}", fetchall=True) or []
    uids = [int(r["user_id"]) for r in rows]
    for uid in uids:
        try:
            m = bot.get_chat_member(chat_id, uid)
            st = getattr(m, "status", "")
            in_chat = st in ("creator", "administrator", "member") or (st == "restricted" and getattr(m, "is_member", True))
            result["checked"] += 1
            if in_chat:
                if add_study_member(chat_id, uid): result["added"] += 1
            elif st in ("left", "kicked"):
                if remove_study_member(chat_id, uid): result["removed"] += 1
        except Exception:
            result["errors"] += 1
        time_module.sleep(0.05)
    if uids and result["errors"] == len(uids):
        result["no_access"] = True
    return result

def refresh_all_study_group_members():
    for g in get_study_groups():
        try:
            refresh_study_group_members(int(g["chat_id"]))
        except Exception:
            pass

# =========================
# جریان گزارش (با انتخاب تاریخ)
# =========================

REPORT_STEP_ORDER = [
    ("study_hours", "⏰ <b>چند ساعت مطالعه کردی؟</b>\nیکی از دکمه‌ها را بزن یا بنویس (مثال: 4.5 یا 4:30 یا ۹۰ دقیقه)"),
    ("tests_count", "📝 <b>چند تست زدی؟</b>\nدکمه بزن یا عدد بنویس.\nاگر نمی‌خواهی در رنکینگ تست نمایش داده شوی «🙈 دوست ندارم» را بزن."),
    ("pages_count", "📖 <b>چند صفحه خواندی؟</b>\nدکمه بزن یا عدد بنویس.\nاگر نمی‌خواهی در رنکینگ صفحات نمایش داده شوی «🙈 دوست ندارم» را بزن."),
    ("subjects", "📚 <b>چه درس‌هایی کار کردی؟</b>\nاز درس‌های همیشگی‌ات انتخاب کن (می‌توانی چند تا بزنی و در آخر «✅ تمام») یا خودت بنویس. مثال: زیست، فیزیولوژی"),
    ("notes", "💬 <b>توضیح اضافه داری؟</b> بنویس، یا «⏭ ندارم» را بزن."),
]

_B_STEPS = "📝 قدم‌به‌قدم"
_B_REPEAT = "🔁 مثل آخرین گزارش"
_B_CONFIRM = "✅ ثبت گزارش"
_B_EDIT = "✏️ اصلاح مرحله‌ای"
_B_BACK = "↩️ مرحله قبل"
_B_KEEP = "✅ همان قبلی"
_B_HIDE = "🙈 دوست ندارم"
_B_NOSUBJ = "⏭ بدون درس"
_B_DONE = "✅ تمام"
_B_NONOTE = "⏭ ندارم"

_HOURS_PRESETS = [["۱", "۲", "۳", "۴"], ["۵", "۶", "۷", "۸"], ["۰٫۵", "۱٫۵", "۲٫۵", "۳٫۵"]]
_TESTS_PRESETS = [["۰", "۱۰", "۲۰", "۳۰"], ["۵۰", "۷۵", "۱۰۰", "۱۵۰"]]
_PAGES_PRESETS = [["۰", "۵", "۱۰", "۲۰"], ["۳۰", "۵۰", "۷۵", "۱۰۰"]]

def recent_subjects(uid: int, limit: int = 6) -> List[str]:
    """درس‌هایی که کاربر بیشتر در گزارش‌های اخیرش نوشته (برای دکمه‌های انتخاب سریع)."""
    rows = db_exec("SELECT subjects FROM reports WHERE user_id=? AND subjects<>'' ORDER BY report_date DESC LIMIT 40",
                   (uid,), fetchall=True) or []
    cnt: Dict[str, int] = {}
    for r in rows:
        for part in re.split(r"[،,;\n/]|\s+و\s+", str(r["subjects"] or "")):
            part = part.strip()
            if 1 < len(part) <= 24:
                cnt[part] = cnt.get(part, 0) + 1
    return [k for k, _ in sorted(cnt.items(), key=lambda kv: -kv[1])][:limit]

def _fmt_report_summary(data: dict) -> str:
    h = float(data.get("study_hours") or 0)
    t = "🙈 مخفی" if int(data.get("hide_tests", 0)) else fmt_num(data.get("tests_count", 0))
    p = "🙈 مخفی" if int(data.get("hide_pages", 0)) else fmt_num(data.get("pages_count", 0))
    return (f"📚 مطالعه: <b>{fmt_num(h)}</b> ساعت\n"
            f"📝 تست: <b>{t}</b>\n"
            f"📖 صفحات: <b>{p}</b>\n"
            f"📌 درس‌ها: <b>{html.escape(str(data.get('subjects') or '—')[:300])}</b>\n"
            f"💬 توضیح: <b>{html.escape(str(data.get('notes') or '—')[:300])}</b>")

def _report_start_kb(data: dict):
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True)
    kb.row(_B_STEPS)
    if data.get("last_available"):
        kb.row(_B_REPEAT)
    kb.row("لغو")
    return kb

def _report_start_text(data: dict) -> str:
    rj = to_jalali_str(data["report_date"])
    edit = data.get("mode") == "edit"
    head = f"📝 {'ویرایش' if edit else 'ثبت'} گزارش <b>{rj}</b>\n\n"
    if edit:
        head += "گزارش فعلی:\n" + _fmt_report_summary(data) + "\n\n"
    return (head +
        "هر طوری راحتی وارد کن:\n"
        "⚡️ <b>یکجا بنویس</b> (هوشمند)، مثلاً:\n"
        "<code>4.5 ساعت، 60 تست، 30 صفحه، زیست و فیزیولوژی</code>\n"
        "یا کوتاه: <code>4.5 60 30 زیست</code> (ساعت، تست، صفحه، درس)\n"
        "محاوره‌ای هم می‌فهمم: <code>از ۸ تا ۱۲ خوندم و پنجاه تا تست زدم</code>\n"
        "با «توضیح: ...» هم می‌توانی توضیح اضافه کنی.\n\n"
        "👇 یا دکمه‌ی «قدم‌به‌قدم» را بزن؛ آنجا همه‌چیز با دکمه‌ی آماده انتخاب می‌شود."
        + ("\n🔁 «مثل آخرین گزارش» مقادیر آخرین گزارشت را پر می‌کند." if data.get("last_available") else ""))

def _report_step_kb(key: str, data: dict, uid: int):
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True)
    if key == "study_hours":
        for row in _HOURS_PRESETS: kb.row(*row)
    elif key == "tests_count":
        for row in _TESTS_PRESETS: kb.row(*row)
        kb.row(_B_HIDE)
    elif key == "pages_count":
        for row in _PAGES_PRESETS: kb.row(*row)
        kb.row(_B_HIDE)
    elif key == "subjects":
        subs = recent_subjects(int(data.get('target_user_id') or uid))
        for i in range(0, len(subs), 2): kb.row(*subs[i:i + 2])
        kb.row(_B_DONE, _B_NOSUBJ)
    elif key == "notes":
        kb.row(_B_NONOTE)
    if data.get("prefill"):
        kb.row(_B_KEEP)
    kb.row(_B_BACK, "لغو")
    return kb

def _report_ask_step(chat_id: int, uid: int, data: dict, reply_to=None):
    key, prompt = REPORT_STEP_ORDER[int(data.get("step_index", 0))]
    hint = ""
    if data.get("prefill"):
        cur = data.get(key, "")
        if key in ("tests_count",) and int(data.get("hide_tests", 0)): cur = "🙈 مخفی"
        if key in ("pages_count",) and int(data.get("hide_pages", 0)): cur = "🙈 مخفی"
        hint = f"\n\nمقدار فعلی: <b>{html.escape(fmt_num(cur) if key in ('study_hours','tests_count','pages_count') and cur != '🙈 مخفی' else str(cur or '—')[:300])}</b>"
    if key == "subjects" and data.get("subj_pick"):
        hint += f"\n\n✔️ انتخاب‌شده: <b>{html.escape('، '.join(data['subj_pick']))}</b>"
    txt = prompt + hint
    kb = _report_step_kb(key, data, uid)
    if reply_to is not None:
        bot.reply_to(reply_to, txt, reply_markup=kb)
    else:
        bot.send_message(chat_id, txt, reply_markup=kb)

def start_daily_report_flow(message, *, target_user_id: Optional[int] = None, report_date: Optional[str] = None):
    """شروع جریان گزارش با تاریخ مشخص"""
    # ⛔ جلوگیری کامل از ثبت گزارش در گروه
    if message.chat.type in ("group", "supergroup"):
        bot.send_message(
            message.chat.id,
            "⛔ ثبت و ویرایش گزارش مطالعه <b>فقط در چت خصوصی</b> با ربات امکان‌پذیره.\n\n"
            "لطفاً در پیام خصوصی (PM) با ربات شروع کن.",
            reply_markup=main_menu_kb(message.from_user.id) if is_allowed(message.from_user.id) else None
        )
        clear_state(message.from_user.id)
        return

    uid = target_user_id or message.from_user.id
    rdate = report_date or today_str()

    existing = get_report(uid, rdate)
    last = None if existing else get_last_report(uid)
    data = {
        "mode": "edit" if existing else "create",
        "phase": "start",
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
        "prefill": bool(existing),
        "last_available": bool(last),
    }
    if last:
        data["last"] = {"study_hours": float(last["study_hours"] or 0), "tests_count": int(last["tests_count"] or 0),
                        "pages_count": int(last["pages_count"] or 0), "subjects": last["subjects"] or ""}
    set_state(message.from_user.id, "report_flow", data)
    bot.send_message(message.chat.id, _report_start_text(data), reply_markup=_report_start_kb(data))

def _report_go_confirm(message, data: dict, extra: str = ""):
    data["phase"] = "confirm"
    set_state(message.from_user.id, "report_flow", data)
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True)
    kb.row(_B_CONFIRM)
    kb.row(_B_EDIT, "لغو")
    bot.send_message(message.chat.id,
                     f"{extra}🧾 گزارش <b>{to_jalali_str(data['report_date'])}</b> این‌طور ثبت می‌شود:\n\n"
                     + _fmt_report_summary(data) + "\n\nدرست است؟", reply_markup=kb)

def _report_go_steps(message, data: dict, index: int):
    data["phase"] = "steps"
    data["step_index"] = index
    set_state(message.from_user.id, "report_flow", data)
    _report_ask_step(message.chat.id, message.from_user.id, data)

def _report_save_and_finish(message, data: dict) -> bool:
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
    today_ag = period_aggregate(target_user_id, report_date, report_date)

    bot.send_message(
        message.chat.id,
        (
            f"✅ گزارش برای <b>{rdate_jalali}</b> ثبت شد.\n\n"
            f"📚 مطالعه: <b>{fmt_num(data.get('study_hours', 0))}</b> ساعت\n"
            f"📝 تست: <b>{fmt_num(data.get('tests_count', 0))}</b>\n"
            f"📖 صفحات: <b>{fmt_num(data.get('pages_count', 0))}</b>\n"
            f"📌 درس‌ها: <b>{html.escape(str(data.get('subjects') or '—')[:600])}</b>\n"
            f"💬 توضیح: <b>{html.escape(str(data.get('notes') or '—')[:1500])}</b>\n\n"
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

def send_promo_picker(bot_instance, chat_id: int):
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.add(*[types.InlineKeyboardButton(v[0], callback_data=f"promo:{k}")
             for k, v in promo.available(IS_CHILD_BOT).items()])
    bot_instance.send_message(chat_id, "📢 کدام بخش را تبلیغ کنیم؟", reply_markup=kb)

_promo_pending: Dict[int, str] = {}    # کاربری که پشت عضویت کانال مانده؛ استارت بعدی همان بخش را باز می‌کند

def open_promo_section(bot_instance, message) -> bool:
    """اگر استارت از لینک تبلیغاتی باشد همان بخش را باز می‌کند (True = رسیدگی شد)."""
    uid = message.from_user.id
    key = promo.parse_payload(message.text, IS_CHILD_BOT) or _promo_pending.get(uid)
    if not key:
        return False
    if key in promo.NO_ACCESS_NEEDED:
        upsert_user(message)
    elif not access_gate(message):
        _promo_pending[uid] = key
        return True
    _promo_pending.pop(uid, None)
    clear_state(uid)
    bot_instance.send_message(message.chat.id, "👋 خوش آمدی!",
                              reply_markup=admin_kb() if uid in ADMIN_IDS else main_menu_kb(uid))
    if key.startswith("bot_"):         # صفحه‌ی خرید همان ربات
        import bot_factory
        bot_factory.send_product_card(message.chat.id, key[4:])
        return True
    command = promo.SECTIONS[key][1]
    if key in promo.BUTTONS:           # قابلیتی که فقط دکمه‌ی منو دارد
        table, name = promo.BUTTONS[key]
        message.text = {"MENU_BUTTONS": MENU_BUTTONS, "SETTINGS_BUTTONS": SETTINGS_BUTTONS}[table][name]
        message.entities = None
        bot_instance.process_new_messages([message])
    elif command:                        # همان مسیرِ دستور اصلی، با همه‌ی کنترل‌های دسترسی‌اش
        message.text = "/" + command
        message.entities = None
        bot_instance.process_new_messages([message])
    return True

def log_parse_miss(text: str):
    """متن‌هایی که کامل فهمیده نشدند (بدون نام و آیدی) برای بهتر کردن تحلیل‌گر؛ فقط ۲۰۰ تای آخر."""
    if not text or text.startswith("/") or text == "لغو":
        return
    db_exec("INSERT INTO parse_misses (text) VALUES (?)", (text[:300],))
    db_exec("DELETE FROM parse_misses WHERE id <= (SELECT MAX(id) FROM parse_misses) - 200")

def kb_rows():
    rows = db_exec("SELECT titles, answer FROM kb_entries", fetchall=True) or []
    return [(r["titles"].split("|"), r["answer"]) for r in rows]

def kb_save(titles, answer):
    db_exec("INSERT INTO kb_entries (key, titles, answer) VALUES (?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET titles=excluded.titles, answer=excluded.answer",
            (knowledge.fold(titles[0]).replace(" ", ""), "|".join(titles), answer))

knowledge.set_source(kb_rows)

def handle_report_flow(message, st: Dict[str, Any]) -> bool:
    # گزارش فقط در چت خصوصی است. پیام گروه هرگز نباید این جریان را لغو کند یا چیزی در گروه بفرستد
    if message.chat.type in ("group", "supergroup"):
        return False

    uid = message.from_user.id
    data = st["data"] or {}
    text = normalize_text(message.text or "")
    phase = data.get("phase") or "steps"          # حالت‌های قدیمیِ ذخیره‌شده = مرحله‌ای

    # سوتی‌ها («اشتباه شد»، «چی بنویسم؟»، «سلام») به‌جای ثبت شدن به‌عنوان درس یا توضیح، راهنمایی می‌گیرند
    step = int(data.get("step_index", 0))
    where = phase if phase != "steps" else (REPORT_STEP_ORDER[step][0] if step < len(REPORT_STEP_ORDER) else "")
    crisis = smart_chat.crisis_reply(text)
    if crisis:
        bot.reply_to(message, crisis)
        if where != "notes":
            return True
    elif smart_pv_for(uid):
        tip = smart_chat.report_slip(text, where)
        if tip:
            bot.reply_to(message, tip)
            return True

    # ---------- فاز شروع: یکجا / قدم‌به‌قدم / مثل آخرین ----------
    if phase == "start":
        if text == _B_STEPS:
            _report_go_steps(message, data, 0); return True
        if text == _B_REPEAT and data.get("last"):
            data.update(data["last"]); data["notes"] = ""; data["hide_tests"] = 0; data["hide_pages"] = 0
            data["prefill"] = True
            _report_go_confirm(message, data, "🔁 مقادیر آخرین گزارشت پر شد.\n\n"); return True
        parsed = report_input.parse_report_text(text)
        if not parsed or parsed.get("_errors"):
            log_parse_miss(text)
        if not parsed:
            bot.reply_to(message, "🤔 نفهمیدم. مثلاً بنویس:\n<code>4.5 ساعت، 60 تست، 30 صفحه، زیست</code>\n"
                                  "یا فقط ساعت را بفرست (مثل 4.5) تا قدم‌به‌قدم ادامه بدهیم، یا «📝 قدم‌به‌قدم» را بزن.",
                         reply_markup=_report_start_kb(data))
            return True
        if parsed.get("_errors") and not any(k in parsed for k in ("study_hours", "tests_count", "pages_count")):
            bot.reply_to(message, "❌ " + "\n".join(parsed["_errors"]), reply_markup=_report_start_kb(data)); return True
        only_number = bool(re.fullmatch(r"[\d۰-۹٠-٩.٫,:]+", text))
        if only_number and set(parsed) <= {"study_hours"}:        # فقط یک عدد = ساعت؛ ادامه‌ی مرحله‌ای (مثل قبل)
            data["study_hours"] = float(parsed["study_hours"]); data["prefill"] = data.get("prefill", False)
            _report_go_steps(message, data, 1); return True
        added = data.get("mode") == "edit" and report_input.wants_add(text)
        if added:                                                  # «۲ ساعت دیگه خوندم» → جمع با گزارش فعلی
            parsed = report_input.add_to(data, parsed)
            if parsed.get("study_hours", 0) > 24:
                bot.reply_to(message, "❌ جمع ساعت مطالعه بیشتر از ۲۴ می‌شود.", reply_markup=_report_start_kb(data))
                return True
        for k in ("study_hours", "tests_count", "pages_count", "subjects", "notes"):
            if k in parsed:
                data[k] = parsed[k]
        if "tests_count" in parsed: data["hide_tests"] = 0
        if "pages_count" in parsed: data["hide_pages"] = 0
        warn = ("⚠️ " + " ".join(parsed.get("_errors", [])) + "\n\n") if parsed.get("_errors") else ""
        if "study_hours" not in parsed:                           # ساعت فهمیده نشد: فقط ساعت را می‌پرسیم
            data["prefill"] = True
            bot.send_message(message.chat.id, warn + "✅ بقیه را فهمیدم؛ فقط ساعت مطالعه مانده.")
            _report_go_steps(message, data, 0); return True
        if parsed.get("_info"):                                   # شفافیت: چه چیزهایی جمع زده شد
            warn += "➕ " + "\n➕ ".join(parsed["_info"]) + "\n\n"
        if added:
            warn += "➕ به گزارش قبلیِ این روز اضافه شد (جمع کل را ببین).\n\n"
        if report_input.mentions_yesterday(text) and data["report_date"] == today_str():
            warn += "📅 از دیروز/دیشب نوشتی ولی تاریخ این گزارش امروز است. اگر مال دیروز است، «لغو» بزن و تاریخ را عوض کن.\n\n"
        _report_go_confirm(message, data, warn); return True

    # ---------- فاز تأیید ----------
    if phase == "confirm":
        if text == _B_CONFIRM:
            return _report_save_and_finish(message, data)
        if text == _B_EDIT:
            data["prefill"] = True
            _report_go_steps(message, data, 0); return True
        bot.reply_to(message, "یکی از دکمه‌های پایین را بزن: «✅ ثبت گزارش» یا «✏️ اصلاح مرحله‌ای».")
        return True

    # ---------- فاز مرحله‌ای ----------
    step_index = int(data.get("step_index", 0))
    if step_index >= len(REPORT_STEP_ORDER):
        return _report_save_and_finish(message, data)
    key, prompt = REPORT_STEP_ORDER[step_index]

    if text == _B_BACK:
        if step_index == 0:
            data["phase"] = "start"
            set_state(uid, "report_flow", data)
            bot.send_message(message.chat.id, _report_start_text(data), reply_markup=_report_start_kb(data))
        else:
            data.pop("subj_pick", None)
            _report_go_steps(message, data, step_index - 1)
        return True

    advance = True
    if text == _B_KEEP and data.get("prefill"):
        pass                                                      # مقدار قبلی می‌ماند
    elif text == _B_HIDE:
        if key == "tests_count":
            data["hide_tests"] = 1; data["tests_count"] = 0
            bot.reply_to(message, "✅ تست‌های شما در رنکینگ نمایش داده نمی‌شود.")
        elif key == "pages_count":
            data["hide_pages"] = 1; data["pages_count"] = 0
            bot.reply_to(message, "✅ صفحات شما در رنکینگ نمایش داده نمی‌شود.")
        else:
            bot.reply_to(message, "❌ این گزینه فقط برای تست و صفحات معتبر است.")
            return True
    elif key == "study_hours":
        val = report_input.parse_hours(text)
        if val is None or not (0 <= val <= 24):
            bot.reply_to(message, smart_chat.number_hint(key, val))
            return True
        data[key] = round(float(val), 2)
    elif key in ("tests_count", "pages_count"):
        val = safe_int(text, None)
        if val is None:
            val = report_input.parse_count(text)                  # «۵۰ تا»، «پنجاه»، «نزدم»
        if val is None or val < 0 or val > 100000:
            bot.reply_to(message, smart_chat.number_hint(key, val))
            return True
        data[key] = int(val)
        data["hide_tests" if key == "tests_count" else "hide_pages"] = 0
    elif key == "subjects":
        recents = recent_subjects(int(data.get('target_user_id') or uid))
        if text in recents:                                       # انتخاب سریع؛ چندتایی
            pick = data.get("subj_pick") or []
            if text not in pick: pick.append(text)
            data["subj_pick"] = pick
            set_state(uid, "report_flow", data)
            bot.reply_to(message, f"➕ {html.escape(text)} اضافه شد.\nانتخاب‌شده: <b>{html.escape('، '.join(pick))}</b>\n"
                                  "درس دیگری هم هست؟ بزن، یا «✅ تمام».", reply_markup=_report_step_kb(key, data, uid))
            return True
        if text == _B_DONE:
            data[key] = "، ".join(data.get("subj_pick") or []) or data.get(key, "")
        elif text == _B_NOSUBJ or text == "-":
            data[key] = ""
        else:
            data[key] = text[:300]
        data.pop("subj_pick", None)
    else:  # notes
        data[key] = "" if text in ("-", _B_NONOTE) else text[:1500]

    step_index += 1
    if step_index >= len(REPORT_STEP_ORDER):
        return _report_save_and_finish(message, data)
    data["step_index"] = step_index
    set_state(uid, "report_flow", data)
    _report_ask_step(message.chat.id, uid, data, reply_to=message)
    return True


# =========================
# جریان‌های مدیریتی ادمین
# =========================

def parse_id_list(text: str) -> List[int]:
    parts = re.split(r"[\s,،;؛|]+", text or "")
    ids = []
    for p in parts:
        if p.isdecimal() and int(p) < 2 ** 63:     # سقف عدد در SQLite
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
        f"⛔ <b>مدت محرومیت خودکار</b>\n\nمقدار فعلی: <b>{current}</b> روز\nمقدار جدید را به‌صورت عدد بفرست. مثال: 14\n\nبرای لغو: /cancel"
    )

def start_ban_after_flow(message):
    current = get_autoban_after_days()
    set_state(message.from_user.id, "ban_after", {})
    bot.send_message(
        message.chat.id,
        f"⏳ <b>روزهای پیاپی بدون گزارش تا محرومیت</b>\n\nمقدار فعلی: <b>{current}</b> روز\n"
        "کاربری که این تعداد روز پشت‌سرهم گزارش ثبت نکند، محروم می‌شود.\n"
        "عدد جدید را بفرست. مثال: 7\n\nبرای لغو: /cancel"
    )

def start_report_window_flow(message):
    back, ahead = get_report_window()
    set_state(message.from_user.id, "report_window", {})
    bot.send_message(
        message.chat.id,
        "📅 <b>بازه‌ی انتخاب روز گزارش</b>\n\n"
        f"مقدار فعلی: <b>{back}</b> روز گذشته و <b>{ahead}</b> روز آینده\n\n"
        "دو عدد بفرست: اول تعداد روز گذشته، بعد تعداد روز آینده.\n"
        "مثال: <code>7 7</code>\n"
        "برای غیرفعال کردن ثبت روزهای آینده: <code>7 0</code>\n"
        "(هر عدد از ۰ تا ۶۰)\n\nبرای لغو: /cancel"
    )

def start_backup_interval_flow(message):
    cur = get_backup_interval_minutes()
    set_state(message.from_user.id, "backup_interval", {})
    bot.send_message(
        message.chat.id,
        "⏱ فاصله‌ی ارسال بک‌آپ خودکار را بفرست.\n"
        f"مقدار فعلی: <b>{format_backup_interval(cur)}</b>\n\n"
        "مثال‌ها:\n"
        "<code>30m</code> یا <code>30 دقیقه</code>\n"
        "<code>6h</code> یا <code>6 ساعت</code>\n"
        "<code>1d</code> یا <code>1 روز</code>\n"
        "عدد بدون واحد = ساعت\n"
        "<code>0</code> یا <code>off</code> = خاموش کردن بک‌آپ خودکار\n\n"
        f"حداقل {MIN_BACKUP_INTERVAL_MIN} دقیقه و حداکثر ۳۰ روز.\n"
        "برای لغو: /cancel"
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
        "🔓 <b>آزاد کردن کاربر</b>\n\n"
        "آیدی، یوزرنیم یا نام کاربر را بفرست. می‌توانی چند نفر را پشت‌سرهم انتخاب کنی و آخر با یک دکمه همه را آزاد کنی.\n\n"
        "برای لغو: /cancel"
    )

def start_admin_date_flow(message, target_user_id: int):
    set_state(message.from_user.id, "admin_pick_date", {"target_user_id": target_user_id})
    bot.send_message(message.chat.id, f"تاریخ گزارش را به شمسی بفرست (مثلاً {to_jalali(today())}). اگر برای امروز است، بنویس today.\n\nبرای لغو: /cancel")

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

ADMIN_GUIDE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs", "admin_guide.html")

GUIDE_OPEN_TEXT = (
    "🧭 <b>چطور فایل راهنما را باز کنم؟</b>\n\n"
    "📱 <b>اندروید</b>\n"
    "روی فایل بزن و دانلودش کن، دوباره روی آن بزن و در پنجره‌ی «Open with / باز کردن با» "
    "<b>Chrome</b> (یا هر مرورگر دیگر) را انتخاب کن. از ⋮ بالای فایل هم می‌شود «Open in browser» را زد.\n\n"
    "🍎 <b>آیفون و آیپد</b>\n"
    "روی فایل بزن، دکمه‌ی اشتراک‌گذاری (مربع با فلش) را بزن و <b>Save to Files</b> را انتخاب کن. "
    "بعد برنامه‌ی <b>Files</b> را باز کن و روی فایل بزن، یا از Share گزینه‌ی <b>Safari</b> را انتخاب کن.\n\n"
    "💻 <b>ویندوز</b>\n"
    "فایل را دانلود کن و دوبار کلیک کن. با Chrome، Edge یا Firefox باز می‌شود. "
    "اگر با برنامه‌ی دیگری (مثل Notepad) باز شد، راست‌کلیک ← Open with ← مرورگر.\n\n"
    "🖥 <b>مک</b>\n"
    "دوبار کلیک کن تا در Safari باز شود، یا راست‌کلیک ← Open With ← Chrome.\n\n"
    "🐧 <b>لینوکس</b>\n"
    "دوبار کلیک کن یا در ترمینال بزن: <code>xdg-open Guide.html</code>\n\n"
    "💡 <b>نکته‌ها</b>\n"
    "• فایل را با ویرایشگر متن باز نکن؛ کد خام می‌بینی.\n"
    "• فونت زیبا با اینترنت لود می‌شود، ولی بدون اینترنت هم کامل خوانده می‌شود.\n"
    "• فایل را ذخیره کن تا هر وقت خواستی دوباره بازش کنی."
)

def _send_guide_file(chat_id: int, path: str, visible_name: str, caption: str):
    try:
        with open(path, "rb") as f:
            bot.send_document(chat_id, f, visible_file_name=visible_name, caption=caption, parse_mode="HTML")
    except Exception as e:
        bot.send_message(chat_id, user_error(e, "فایل راهنما در دسترس نیست."))
        return
    bot.send_message(chat_id, GUIDE_OPEN_TEXT, parse_mode="HTML")

def send_admin_guide(chat_id: int):
    """راهنمای کامل ادمین (فایل HTML) را می‌فرستد و روش باز کردنش در هر دستگاه را می‌گوید."""
    _send_guide_file(chat_id, ADMIN_GUIDE_PATH, "Admin-Guide.html",
                     "📖 <b>راهنمای کامل ادمین</b>\n\nفایل را دانلود کن و با <b>مرورگر</b> باز کن (راهنمای هر دستگاه در پیام بعد).")

_DOCS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs")

def send_user_guide(chat_id: int):
    """راهنمای کاربر (فایل HTML)؛ نسخه‌ی مادر یا فرزند."""
    name = "user_guide_child.html" if IS_CHILD_BOT else "user_guide.html"
    _send_guide_file(chat_id, os.path.join(_DOCS_DIR, name), "Study-Bot-Guide.html",
                     "📖 <b>راهنمای کامل ربات مطالعه</b>\n\nفایل را دانلود کن و با <b>مرورگر</b> باز کن (راهنمای هر دستگاه در پیام بعد).")

def user_guide_kb():
    kb = types.InlineKeyboardMarkup()
    kb.add(types.InlineKeyboardButton("📄 دریافت راهنمای کامل (فایل HTML)", callback_data="ug:file"))
    return kb

def reset_bot():
    tables = [
        "users", "reports", "test_records", "user_state",
        "allowed_users", "memberships", "settings", "audit_log", "managed_groups",
        "quizzes", "quiz_admins", "quiz_sessions", "quiz_session_users",
        "quiz_round_assignments", "user_quiz_history", "subjects",
        "study_groups", "study_group_members", "group_members", "user_profiles",
        "supporters", "supporter_invites"
    ]
    for tbl in tables:
        db_exec(f"DELETE FROM {tbl}")
    set_setting("required_channel_id", "")
    set_setting("required_channel_link", "")
    set_setting("auto_ban_days", str(DEFAULT_AUTO_BAN_DAYS))
    set_setting("autoban_enabled", "1")
    set_setting("autoban_after_days", str(DEFAULT_AUTOBAN_AFTER_DAYS))
    set_setting("report_back_days", str(DEFAULT_REPORT_BACK_DAYS))
    set_setting("report_ahead_days", str(DEFAULT_REPORT_AHEAD_DAYS))


# ---------- ریست سطح‌بندی‌شده (ادمین انتخاب می‌کند چه چیزهایی و در کدام گروه‌ها پاک شود) ----------
# (کلید، عنوان، وابسته به گروه؟)
RESET_CATS = [
    ("reports",     "📚 گزارش‌ها و رکوردهای تست", True),
    ("groups",      "👥 ثبت گروه‌ها (مطالعاتی/مدیریتی و اعضا)", True),
    ("bans",        "⛔ محرومیت‌ها (آزاد شدن همه)", False),
    ("access",      "💎 لیست مجاز و عضویت‌ها (VIP/رایگان)", False),
    ("audit",       "🧾 لاگ ممیزی", False),
    ("quiz_bank",   "📝 درس‌های تست", False),
    ("settings",    "⚙️ تنظیمات ربات (به پیش‌فرض)", False),
    ("users",       "🧑‍🎓 کاربران (همه‌چیزِ کاربر: گزارش، دسترسی، وضعیت…)", False),
]
RESET_LABEL = {k: t for k, t, _ in RESET_CATS}
RESET_SCOPED = {k for k, _, sc in RESET_CATS if sc}
RESET_PRESETS = {
    "1": ["reports"],
    "2": ["reports", "groups", "bans", "access", "audit"],
    "3": [k for k, _, _ in RESET_CATS],
}
RESET_PRESET_TITLE = {
    "1": "سطح ۱ — فقط فعالیت‌ها",
    "2": "سطح ۲ — فعالیت‌ها + ساختار و دسترسی",
    "3": "سطح ۳ — ریست کامل",
}
_RESET_KEEP_SETTINGS = ("staff_admins", "backup_chat_id", "access_chat_id", "backup_pin_msg_id", "last_backup_ts", "last_backup_time")


def reset_known_chats() -> list:
    """همه‌ی گروه‌هایی که ربات می‌شناسد: [(chat_id, title)]"""
    seen: Dict[int, str] = {}
    for sql in ("SELECT chat_id, chat_title FROM study_groups", "SELECT chat_id, chat_title FROM managed_groups"):
        for r in db_exec(sql, fetchall=True) or []:
            seen.setdefault(int(r["chat_id"]), (r["chat_title"] or "").strip())
    for sql in ("SELECT DISTINCT chat_id FROM quiz_admins", "SELECT DISTINCT chat_id FROM quiz_sessions"):
        for r in db_exec(sql, fetchall=True) or []:
            seen.setdefault(int(r["chat_id"]), "")
    return [(cid, t or f"گروه {cid}") for cid, t in sorted(seen.items())]


def reset_selective(sel: set, chat_ids: Optional[list]) -> Dict[str, int]:
    """sel: کلید دسته‌ها. chat_ids=None یعنی همه‌ی گروه‌ها. همه‌چیز در یک تراکنش انجام می‌شود."""
    counts: Dict[str, int] = {}
    ids = [int(x) for x in chat_ids] if chat_ids is not None else None
    ph = ",".join("?" * len(ids)) if ids else ""

    def run(cur, key, sql, params=()):
        cur.execute(sql, params)
        counts[key] = counts.get(key, 0) + max(0, cur.rowcount)

    with db_lock:
        cur = conn.cursor()
        try:
            if "users" in sel:
                for t in ("quiz_round_assignments", "user_quiz_history", "quiz_session_users", "study_group_members",
                          "test_records", "reports", "allowed_users", "memberships", "user_state", "sms_phones", "homework_reminders", "users"):
                    run(cur, "users" if t == "users" else t, f"DELETE FROM {t}")
            if "reports" in sel and "users" not in sel:
                if ids is None:
                    run(cur, "reports", "DELETE FROM reports")
                    run(cur, "test_records", "DELETE FROM test_records")
                elif ids:
                    sub = f"(SELECT user_id FROM study_group_members WHERE chat_id IN ({ph}))"
                    run(cur, "reports", f"DELETE FROM reports WHERE user_id IN {sub}", ids)
                    run(cur, "test_records", f"DELETE FROM test_records WHERE user_id IN {sub}", ids)
            if "quiz_hist" in sel and "users" not in sel:
                if ids is None:
                    for t in ("quiz_round_assignments", "quiz_session_users", "quiz_sessions", "user_quiz_history"):
                        run(cur, t, f"DELETE FROM {t}")
                elif ids:
                    sess = f"(SELECT id FROM quiz_sessions WHERE chat_id IN ({ph}))"
                    run(cur, "quiz_round_assignments", f"DELETE FROM quiz_round_assignments WHERE session_id IN {sess}", ids)
                    run(cur, "quiz_session_users", f"DELETE FROM quiz_session_users WHERE session_id IN {sess}", ids)
                    run(cur, "user_quiz_history", f"DELETE FROM user_quiz_history WHERE chat_id IN ({ph}) OR session_id IN {sess}", ids + ids)
                    run(cur, "quiz_sessions", f"DELETE FROM quiz_sessions WHERE chat_id IN ({ph})", ids)
            if "quiz_admins" in sel:
                if ids is None:
                    run(cur, "quiz_admins", "DELETE FROM quiz_admins")
                elif ids:
                    run(cur, "quiz_admins", f"DELETE FROM quiz_admins WHERE chat_id IN ({ph})", ids)
            if "groups" in sel:
                for t in ("study_group_members", "study_groups", "managed_groups", "group_members"):
                    if t == "study_group_members" and "users" in sel:
                        continue
                    if ids is None:
                        run(cur, t, f"DELETE FROM {t}")
                    elif ids:
                        run(cur, t, f"DELETE FROM {t} WHERE chat_id IN ({ph})", ids)
            if "bans" in sel:
                run(cur, "bans", "UPDATE users SET is_banned=0, ban_reason='', banned_at='', banned_by=NULL, "
                                 "banned_until='', auto_ban_hits=0, grace_until='' WHERE is_banned=1")
            if "access" in sel and "users" not in sel:
                run(cur, "allowed_users", "DELETE FROM allowed_users")
                run(cur, "memberships", "DELETE FROM memberships")
            if "users" in sel:
                run(cur, "supporters", "DELETE FROM supporters")
                run(cur, "supporter_invites", "DELETE FROM supporter_invites")
            if "audit" in sel:
                run(cur, "audit_log", "DELETE FROM audit_log")
            if "quiz_bank" in sel:
                run(cur, "quizzes", "DELETE FROM quizzes")
                run(cur, "subjects", "DELETE FROM subjects")
            if "settings" in sel:
                keep = ",".join("?" * len(_RESET_KEEP_SETTINGS))
                run(cur, "settings", f"DELETE FROM settings WHERE key NOT IN ({keep})", _RESET_KEEP_SETTINGS)
            conn.commit()
        except Exception:
            conn.rollback()
            raise
    if "settings" in sel:
        set_setting("required_channel_id", "")
        set_setting("required_channel_link", "")
        set_setting("auto_ban_days", str(DEFAULT_AUTO_BAN_DAYS))
        set_setting("autoban_enabled", "1")
        set_setting("autoban_after_days", str(DEFAULT_AUTOBAN_AFTER_DAYS))
        set_setting("report_back_days", str(DEFAULT_REPORT_BACK_DAYS))
        set_setting("report_ahead_days", str(DEFAULT_REPORT_AHEAD_DAYS))
    return counts


def _reset_scope_text(data: dict) -> str:
    if data.get("all_groups", True):
        return "همه‌ی گروه‌ها"
    names = dict(reset_known_chats())
    return "، ".join(html.escape(names.get(int(c), str(c)), quote=False) for c in data.get("groups", [])) or "—"


def reset_menu_text(data: dict) -> str:
    sel = set(data.get("sel", []))
    lines = ["🗑 <b>ریست ربات (سطح‌بندی‌شده)</b>", "━━━━━━━━━━━━━━",
             "یک سطح آماده را بزن یا موارد را یکی‌یکی تیک بزن؛ بعد «ادامه».", ""]
    for k, t, sc in RESET_CATS:
        lines.append(f"{'☑️' if k in sel else '⬜'} {t}" + (" 🎯" if sc else ""))
    lines += ["", "🎯 = قابل محدود شدن به گروه‌های دلخواه (مرحله‌ی بعد)",
              "⚠️ «کاربران» همه‌ی اطلاعات کاربران را هم پاک می‌کند (گزارش، دسترسی، وضعیت‌ها)."]
    return "\n".join(lines)


def reset_menu_kb(data: dict):
    sel = set(data.get("sel", []))
    kb = types.InlineKeyboardMarkup()
    kb.row(*[types.InlineKeyboardButton(f"سطح {n}", callback_data=f"rs:p:{n}") for n in ("1", "2", "3")])
    for k, t, _ in RESET_CATS:
        kb.add(types.InlineKeyboardButton(f"{'☑️' if k in sel else '⬜'} {t}", callback_data=f"rs:t:{k}"))
    kb.row(types.InlineKeyboardButton("✅ ادامه", callback_data="rs:next"),
           types.InlineKeyboardButton("❌ انصراف", callback_data="rs:x"))
    return kb


def reset_groups_text(data: dict) -> str:
    return ("🎯 <b>محدوده‌ی پاک‌سازی</b>\n━━━━━━━━━━━━━━\n"
            "مواردِ 🎯دار فقط برای گروه‌هایی که انتخاب می‌کنی پاک می‌شوند.\n"
            "(گزارش‌ها = گزارش اعضای همان گروه‌ها)\n\n"
            f"محدوده‌ی فعلی: <b>{_reset_scope_text(data)}</b>")


def reset_groups_kb(data: dict):
    kb = types.InlineKeyboardMarkup()
    allg = data.get("all_groups", True)
    chosen = {int(c) for c in data.get("groups", [])}
    kb.add(types.InlineKeyboardButton(f"{'☑️' if allg else '⬜'} همه‌ی گروه‌ها", callback_data="rs:ga"))
    for cid, title in reset_known_chats()[:40]:
        on = (not allg) and cid in chosen
        kb.add(types.InlineKeyboardButton(f"{'☑️' if on else '⬜'} {title[:32]}", callback_data=f"rs:g:{cid}"))
    kb.row(types.InlineKeyboardButton("✅ ادامه", callback_data="rs:next2"),
           types.InlineKeyboardButton("🔙 بازگشت", callback_data="rs:back"))
    return kb


def reset_confirm_text(data: dict) -> str:
    sel = [k for k, _, _ in RESET_CATS if k in set(data.get("sel", []))]
    scoped = [k for k in sel if k in RESET_SCOPED]
    lines = ["⚠️ <b>تأیید نهایی ریست</b>", "━━━━━━━━━━━━━━", "این موارد پاک می‌شود:"]
    lines += [f"• {RESET_LABEL[k]}" for k in sel]
    if scoped and "users" not in sel:
        lines += ["", f"🎯 محدوده‌ی موارد گروهی: <b>{_reset_scope_text(data)}</b>"]
    lines += ["", "💾 قبل از پاک‌سازی یک بک‌آپ اکسل برایت ارسال می‌شود.", "این کار برگشت‌پذیر نیست."]
    return "\n".join(lines)


def reset_confirm_kb():
    kb = types.InlineKeyboardMarkup()
    kb.row(types.InlineKeyboardButton("✅ بله، پاک کن", callback_data="rs:ok"),
           types.InlineKeyboardButton("🔙 بازگشت", callback_data="rs:back"),
           types.InlineKeyboardButton("❌ انصراف", callback_data="rs:x"))
    return kb


def start_reset_flow(chat_id: int, uid: int):
    data = {"sel": [], "all_groups": True, "groups": [], "step": "menu"}
    set_state(uid, "reset_pick", data)
    bot.send_message(chat_id, reset_menu_text(data), reply_markup=reset_menu_kb(data))


# =========================
# ویوها
# =========================

# =========================
# گزارش عملکرد کلی کاربر (خلاصه + PDF)
# =========================
_pdf_sem = threading.Semaphore(2)      # حداکثر ۲ ساخت هم‌زمان PDF (مصرف رم)
_pdf_last: Dict[int, float] = {}       # ضدتکرار: آخرین زمان درخواست هر کاربر
_PDF_COOLDOWN = 20


def _plain_user_name(u) -> str:
    if u is None:
        return "کاربر"
    full = f"{(u['first_name'] or '').strip()} {(u['last_name'] or '').strip()}".strip()
    return full or (f"@{u['username']}" if (u['username'] or '').strip() else str(u['user_id']))


def _user_report_rows(uid: int) -> List[Dict[str, Any]]:
    rows = db_exec("SELECT * FROM reports WHERE user_id=? ORDER BY report_date ASC", (uid,), fetchall=True) or []
    return [dict(r) for r in rows]


def user_profile_analysis(uid: int):
    if profile_report is None:
        return None
    return profile_report.analyze(_user_report_rows(uid), today(), to_jalali)


def user_exam_analysis(uid: int):
    """تحلیل مرکز آزمون؛ اگر مرکز آزمون نصب نباشد (مثلاً ربات فرزند) یا خطا بدهد، None."""
    try:
        if not table_columns("attempts"):
            return None
        from exam_center.analytics import analyze_exams
        return analyze_exams(lambda sql, params: db_exec(sql, params, fetchall=True) or [], uid)
    except Exception as e:
        print(f"[profile_report] exam analysis error: {e!r}")
        return None


def build_user_pdf(uid: int, out_path: str) -> str:
    try:                      # آزمون‌های تازه‌ی سایت قبل از ساخت گزارش برسند
        from exam_center import site_results
        site_results.sync_before_report()
    except Exception as e:
        print(f"[exam_center] site sync before pdf failed: {type(e).__name__}: {e}")
    u = get_user(uid)
    test_rows = db_exec(
        "SELECT subject, COALESCE(SUM(count),0) AS total, COUNT(*) AS records "
        "FROM test_records WHERE user_id=? GROUP BY subject ORDER BY total DESC",
        (uid,), fetchall=True,
    ) or []
    return profile_report.build_pdf_report(
        out_path,
        {"name": _plain_user_name(u), "group": (u["group_name"] or "") if u else ""},
        _user_report_rows(uid),
        [dict(r) for r in test_rows],
        None,
        today(),
        to_jalali,
        exam=user_exam_analysis(uid),
    )


def my_report_inline_kb():
    kb = types.InlineKeyboardMarkup()
    kb.add(types.InlineKeyboardButton("📄 دریافت گزارش کامل (PDF)", callback_data="myrep:pdf"))
    return kb


def show_my_stats(message):
    uid = message.from_user.id
    u = get_user(uid)
    if not u:
        bot.send_message(message.chat.id, "❌ کاربر پیدا نشد.", reply_markup=main_menu_kb(uid))
        return

    today_ag = period_aggregate(uid, *period_range("today"))
    week_ag = period_aggregate(uid, *period_range("week"))
    month_ag = monthly_aggregate(uid)

    # استفاده از پرانتز به جای .get()
    gh = float(u["monthly_goal_hours"] or 0)
    gt = int(u["monthly_goal_tests"] or 0)
    gp = int(u["monthly_goal_pages"] or 0)
    gr = int(u["monthly_goal_reports"] or 0)

    month_hours = float(month_ag["study_hours"] or 0)
    month_tests = int(month_ag["tests_count"] or 0)
    month_pages = int(month_ag["pages_count"] or 0)
    month_reports = int(month_ag["reports_count"] or 0)

    lines = [
        "📊 <b>آمار شخصی شما</b>",
        f"👤 {user_display_html(u)}",
        "═" * 25,
        "",
        "📅 <b>امروز:</b>",
        f"📚 {fmt_num(today_ag['study_hours'])} ساعت",
        f"📝 {today_ag['tests_count']} تست",
        f"📖 {today_ag['pages_count']} صفحه",
        f"🧾 {today_ag['reports_count']} گزارش",
        "",
        "📆 <b>این هفته:</b>",
        f"📚 {fmt_num(week_ag['study_hours'])} ساعت | 📝 {week_ag['tests_count']} تست | 📖 {week_ag['pages_count']} صفحه",
        "",
        "🌙 <b>این ماه:</b>",
        f"📚 {fmt_num(month_hours)} ساعت",
        f"📝 {month_tests} تست",
        f"📖 {month_pages} صفحه",
        f"🧾 {month_reports} گزارش",
        "",
        f"🔥 استریک فعلی: <b>{calc_streak(uid)}</b> روز",
        f"🏅 بهترین استریک: <b>{best_streak(uid)}</b> روز",
    ]

    goal_lines = []
    if gh > 0:
        p = min(100, (month_hours / gh) * 100)
        goal_lines.append(f"ساعت: {fmt_num(month_hours)}/{fmt_num(gh)} ({p:.0f}%) {progress_bar(p)}")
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
        lines.append("")
        lines.append("🎯 <b>پیشرفت اهداف ماهانه:</b>")
        lines.extend(goal_lines)
    else:
        lines.append("")
        lines.append("🎯 هدف ماهانه‌ای تنظیم نشده. از «⚙️ تنظیمات ← 🎯 تنظیم هدف ماهانه» تعیینش کن تا پیشرفتش همین‌جا نشان داده شود.")

    # خلاصه‌ی کل عملکرد + دکمه‌ی گزارش کامل PDF
    kb = None
    if profile_report is not None:
        try:
            a = user_profile_analysis(uid)
            lines.append("")
            lines.append("─" * 25)
            lines.append(profile_report.summary_html(a))
            if a or user_exam_analysis(uid):
                kb = my_report_inline_kb()
        except Exception as e:
            print(f"[profile_report] summary error: {e}")

    try:                      # کارنامه و تایمر سایت (فقط ربات مادر)
        import site_sync
        buttons = site_sync.stats_buttons(uid)
        if buttons:
            kb = kb or types.InlineKeyboardMarkup()
            for button in buttons:
                kb.add(button)
    except Exception as e:
        print(f"[site_sync] {type(e).__name__}: {e}")

    text = "\n".join(lines)
    if kb is not None:
        bot.send_message(message.chat.id, text, reply_markup=kb, parse_mode="HTML")
        # کیبورد اصلی همچنان پایین صفحه فعال است
    else:
        bot.send_message(message.chat.id, text, reply_markup=main_menu_kb(uid), parse_mode="HTML")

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
        parts.append(
            f"{i}) {rdate_jalali} | 📚 {fmt_num(r['study_hours'])}h | 📝 {r['tests_count']} | 📖 {r['pages_count']} | "
            f"درس: {html.escape((r['subjects'] or '—')[:100])}" + (f"\n   💬 {html.escape(r['notes'][:200])}" if r["notes"] else "")
        )
    bot.send_message(message.chat.id, "\n\n".join(parts), reply_markup=main_menu_kb(message.from_user.id))

def toggle_reminders(message):
    uid = message.from_user.id
    u = get_user(uid)
    enabled = int(u["reminders_enabled"] or 0)
    new_val = 0 if enabled else 1
    db_exec("UPDATE users SET reminders_enabled=? WHERE user_id=?", (new_val, uid))
    bot.send_message(message.chat.id, f"✅ یادآوری‌ها {'روشن' if new_val else 'خاموش'} شد.", reply_markup=main_menu_kb(uid))

def toggle_id_in_ranking(message):
    uid = message.from_user.id
    new_val = 0 if wants_id_in_ranking(uid) else 1
    db_exec("UPDATE users SET show_id_in_ranking=? WHERE user_id=?", (new_val, uid))
    if new_val:
        txt = "✅ از این به بعد @یوزرنیمت کنار اسمت در رتبه‌بندی‌ها نمایش داده می‌شود."
    else:
        txt = "🙈 آیدی‌ات در رتبه‌بندی‌ها پنهان شد؛ فقط اسمت نمایش داده می‌شود."
    bot.send_message(message.chat.id, txt, reply_markup=settings_kb(message.from_user.id))

def show_users_list(message):
    rows = db_exec(
        """
        SELECT u.*, CASE WHEN a.user_id IS NULL THEN 0 ELSE 1 END AS allowed
        FROM users u LEFT JOIN allowed_users a ON a.user_id = u.user_id
        ORDER BY u.created_at DESC LIMIT 100
        """, fetchall=True,
    ) or []
    if not rows:
        bot.send_message(message.chat.id, "هیچ کاربری ثبت نشده.", reply_markup=admin_kb())
        return
    lines = ["👥 کاربران اخیر:\n"]
    for r in rows:
        lines.append(
            f"• <code>{r['user_id']}</code> — {user_admin_link(r)}"
            f" | دسترسی: {access_label(int(r['user_id']))}"
            f" | بن: {'بله' if int(r['is_banned'] or 0) == 1 else 'خیر'}"
        )
    # محدودیت ۴۰۹۶ کاراکتر تلگرام: لیست را تکه‌تکه می‌فرستیم
    chunks, cur = [], lines[0]
    for ln in lines[1:]:
        if len(cur) + len(ln) + 1 > 3500:
            chunks.append(cur); cur = ln
        else:
            cur += "\n" + ln
    chunks.append(cur)
    for i, ch in enumerate(chunks):
        bot.send_message(message.chat.id, ch, reply_markup=admin_users_kb() if i == len(chunks) - 1 else None,
                         disable_web_page_preview=True)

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
    _ms = membership_stats()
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
        f"⚠️ محرومیت خودکار پس از <b>{get_autoban_after_days()}</b> روز پیاپی بدون گزارش\n"
        f"📅 بازه‌ی ثبت گزارش: <b>{get_report_window()[0]}</b> روز گذشته، <b>{get_report_window()[1]}</b> روز آینده\n"
        f"🚦 وضعیت محرومیت خودکار: <b>{'فعال' if autoban_is_enabled() else 'غیرفعال'}</b>\n"
        f"🔄 بک‌آپ خودکار: <b>{format_backup_interval(get_backup_interval_minutes())}</b>\n\n"
        f"💎 VIP فعال: <b>{_ms['vip']}</b> | 🆓 رایگان فعال: <b>{_ms['trial']}</b> | ⌛ منقضی: <b>{_ms['expired']}</b>"
    )
    if subscription_text():
        text += "\n\n" + subscription_text()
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

def leaderboard_by_sum(column: str, period: str = "month", chat_id: Optional[int] = None):
    start_date, end_date = period_range(period)
    scope_sql = ""
    params: list = [start_date, end_date]
    if chat_id is not None:
        scope_sql = "AND u.user_id IN (SELECT user_id FROM study_group_members WHERE chat_id=?)"
        params.append(chat_id)
    rows = db_exec(
        f"""
        SELECT u.user_id, u.first_name, u.username, u.group_name,
               COALESCE(SUM(r.{column}), 0) AS total
        FROM users u
        LEFT JOIN reports r ON u.user_id = r.user_id AND r.report_date BETWEEN ? AND ?
        WHERE u.user_id IN {access_ids_sql()}
          AND u.hide_from_leaderboard = 0
          {scope_sql}
        GROUP BY u.user_id
        HAVING total > 0
        ORDER BY total DESC, u.user_id ASC
        """,
        tuple(params), fetchall=True,
    ) or []
    return rows

def leaderboard_streak(chat_id: Optional[int] = None):
    if chat_id is not None:
        users = db_exec(
            f"""SELECT user_id, first_name, username, group_name FROM users
               WHERE hide_from_leaderboard=0
                 AND user_id IN {access_ids_sql()}
                 AND user_id IN (SELECT user_id FROM study_group_members WHERE chat_id=?)""",
            (chat_id,), fetchall=True,
        ) or []
    else:
        users = db_exec(
            f"SELECT user_id, first_name, username, group_name FROM users WHERE hide_from_leaderboard=0 AND user_id IN {access_ids_sql()}",
            fetchall=True,
        ) or []
    rows = []
    for u in users:
        st = calc_streak(int(u["user_id"]))
        if st > 0:
            rows.append((u, st))
    rows.sort(key=lambda x: (-x[1], x[0]["user_id"]))
    return rows

def scope_label_line(chat_id: Optional[int]) -> str:
    if chat_id is None:
        return "🌍 محدوده: کل ربات"
    return f"👥 محدوده: هم‌گروهی‌های «{html.escape(study_group_title(chat_id), quote=False)}»"

# ---------- قالب نمایشی رتبه‌بندی‌ها (v24.12.2) ----------
# تلگرام: حداکثر ۴۰۹۶ نویسه و ۱۰۰ entity (هر <b>/<i>/<blockquote> یک entity است) → در ردیف‌های پایین بولد نمی‌گذاریم.
_JALALI_MONTHS = ["فروردین", "اردیبهشت", "خرداد", "تیر", "مرداد", "شهریور",
                  "مهر", "آبان", "آذر", "دی", "بهمن", "اسفند"]
_RANK_MEDALS = ["🥇", "🥈", "🥉"]
_RANK_RULE = "┈┈┈┈┈┈┈┈┈┈┈┈"
_RANK_QUOTES = [
    "هر روز یک قدم؛ رتبه‌ها فقط نتیجهٔ همین قدم‌هاست.",
    "ثبات از استعداد مهم‌تر است.",
    "امروز بهتر از دیروز؛ همین کافیست.",
    "جدول عوض می‌شود، فقط ادامه بده.",
    "کوچک‌ترین پیشرفت هم پیشرفت است.",
]

def _jalali_month_label(d: Optional[date] = None) -> str:
    try:
        d = d or today()
        jy, jm, _jd = (int(x) for x in to_jalali(d).split("-"))
        return f"{_JALALI_MONTHS[jm - 1]} {_fa_num(jy)}"
    except Exception:
        return ""

def _rank_bar(value: float, top: float, width: int = 8) -> str:
    """نوار پیشرفت نسبت به نفر اول؛ مثل ▰▰▰▰▱▱▱▱"""
    try:
        if top <= 0:
            return "▱" * width
        filled = max(1, min(width, int(round(float(value) / float(top) * width)))) if value > 0 else 0
        return "▰" * filled + "▱" * (width - filled)
    except Exception:
        return ""

def _rank_pos(idx: int) -> str:
    return _RANK_MEDALS[idx - 1] if idx <= 3 else f"{_fa_num(idx)}."

def _rank_fmt_value(kind: str, v: float) -> str:
    if kind == "hours":
        return _fmt_hours_fa(v)
    unit = {"tests": "تست", "pages": "صفحه", "streak": "روز"}.get(kind, "")
    return f"{_fa_num(int(round(v)))} {unit}".strip()

def _rank_icon(kind: str) -> str:
    return {"hours": "📚", "tests": "📝", "pages": "📖", "streak": "🔥"}.get(kind, "•")

def _tg_len(text: str) -> int:
    """طول متن به روش تلگرام (بعضی ایموجی‌ها دو حرف حساب می‌شوند)."""
    return len(text.encode("utf-16-le")) // 2

def _rank_assemble(head: List[str], podium: List[str], mid: List[str], rest: List[str],
                   footer: List[str], budget: int = 3800, max_rows: int = 40) -> List[str]:
    """همه‌ی نفرات را در یک یا چند پیام می‌چیند؛ برش فقط بین نفرات است و کسی حذف نمی‌شود.
    max_rows: تلگرام قالب‌بندی بیش از حدود ۱۰۰ مورد در یک پیام را نادیده می‌گیرد."""
    head_text, foot_text = "\n".join(head), "\n".join(footer)
    rows = [(0, x) for x in podium] + [(1, x) for x in mid] + [(2, x) for x in rest]

    def build(chunk: list, with_foot: bool) -> str:
        parts = [head_text]
        for kind, tag, sep in ((0, "<blockquote>", "\n\n"), (1, "<blockquote>", "\n"), (2, "<blockquote expandable>", "\n")):
            lines = [x for k, x in chunk if k == kind]
            if lines:
                parts.append(tag + sep.join(lines) + "</blockquote>")
        if with_foot:
            parts.append(foot_text)
        return "\n\n".join(p for p in parts if p)

    messages, cur = [], []
    for row in rows:
        if cur and (len(cur) >= max_rows or _tg_len(build(cur + [row], False)) > budget):
            messages.append(build(cur, False)); cur = []
        cur.append(row)
    if cur and _tg_len(build(cur, True)) > budget:
        messages.append(build(cur, False)); cur = []
    messages.append(build(cur, True))
    return messages

def _rank_viewer_lines(kind: str, entries: list, viewer_id: Optional[int]) -> List[str]:
    """خط «جایگاه تو» با فاصله تا نفر بالاتر (فقط وقتی بیننده مشخص باشد)."""
    if viewer_id is None:
        return []
    for i, e in enumerate(entries):
        if int(e["uid"]) == int(viewer_id):
            if i == 0:
                if len(entries) > 1:
                    gap = e["value"] - entries[1]["value"]
                    return [f"👑 <b>تو نفر اولی!</b> <i>({_rank_fmt_value(kind, gap)} جلوتر از نفر دوم)</i>"]
                return ["👑 <b>تو نفر اولی!</b>"]
            gap = entries[i - 1]["value"] - e["value"]
            return [f"📍 جایگاه تو: <b>رتبهٔ {_fa_num(i + 1)}</b> <i>({_rank_fmt_value(kind, gap)} تا نفر بالاتر)</i>"]
    return ["📍 <i>هنوز در این جدول نیستی؛ با ثبت گزارش وارد رتبه‌بندی شو!</i>"]

def _rank_render(title: str, subtitle: str, scope_line: str, kind: str, entries: list,
                 viewer_id: Optional[int], summary: List[str]) -> List[str]:
    """entries: لیست دیکشنری {uid, name_html, value, extra(optional)} مرتب‌شده از بهترین به ضعیف‌ترین."""
    head = [title, f"<i>{subtitle}</i>", f"<i>{scope_line}</i>"]
    if not entries:
        return ["\n".join(head) + "\n\n<blockquote>فعلاً داده‌ای وجود ندارد.\nاولین نفر باش! 💪</blockquote>"]
    top = max((e["value"] for e in entries), default=0)
    icon = _rank_icon(kind)
    vid = int(viewer_id) if viewer_id is not None else None

    def me(e) -> str:
        return " ⭐ <i>تو</i>" if vid is not None and int(e["uid"]) == vid else ""

    podium, mid, rest = [], [], []
    for i, e in enumerate(entries, 1):
        val = _rank_fmt_value(kind, e["value"])
        if i <= 3:
            sub = f"╰ {icon} <b>{val}</b>"
            if e.get("extra"):
                sub += f"  ·  {e['extra']}"
            podium.append(f"{_rank_pos(i)} <b>{e['name_html']}</b>{me(e)}\n{sub}\n╰ <code>{_rank_bar(e['value'], top)}</code>")
        else:
            line = f"{_rank_pos(i)} {e['name_html']}{me(e)} — {val}"
            if i <= 10 and e.get("extra"):
                line += f"\n    ╰ {e['extra']}"
            (mid if i <= 10 else rest).append(line)

    total = sum(e["value"] for e in entries)
    n = len(entries)
    foot = [_RANK_RULE]
    foot.extend(summary)
    foot.extend(_rank_viewer_lines(kind, entries, viewer_id))
    foot.append(f"💬 <i>{_RANK_QUOTES[today().toordinal() % len(_RANK_QUOTES)]}</i>")
    return _rank_assemble(head, podium, mid, rest, foot)

def leaderboard_text(kind: str, period: str = "month", chat_id: Optional[int] = None,
                     viewer_id: Optional[int] = None) -> List[str]:
    if kind == "daily":
        return daily_leaderboard_text(chat_id=chat_id, viewer_id=viewer_id)
    when = "امروز" if period == "today" else "ماهانه"
    when_sub = to_jalali_str(today_str()) if period == "today" else _jalali_month_label()
    scope_line = scope_label_line(chat_id)
    entries = []
    if kind in ("hours", "tests", "pages"):
        col = {"hours": "study_hours", "tests": "tests_count", "pages": "pages_count"}[kind]
        for r in leaderboard_by_sum(col, period=period, chat_id=chat_id):
            entries.append({"uid": int(r["user_id"]), "name_html": ranked_name_html(r), "value": float(r["total"] or 0)})
        label = {"hours": "ساعت مطالعه", "tests": "تعداد تست", "pages": "تعداد صفحات"}[kind]
        title = f"🏆 <b>رتبه‌بندی {when}</b>"
        subtitle = f"{_rank_icon(kind)} {label} · 📅 {when_sub}"
    else:
        kind = "streak"
        for urow, st in leaderboard_streak(chat_id=chat_id):
            entries.append({"uid": int(urow["user_id"]), "name_html": ranked_name_html(urow), "value": float(st)})
        title = "🔥 <b>رتبه‌بندی استریک</b>"
        subtitle = "🔥 روزهای پیاپیِ گزارش‌دادن"
    summary = []
    if entries:
        total = sum(e["value"] for e in entries); n = len(entries)
        if kind == "streak":
            summary.append(f"👥 <b>{_fa_num(n)}</b> نفر استریک فعال دارند · 🔥 بلندترین: <b>{_rank_fmt_value(kind, entries[0]['value'])}</b>")
        else:
            summary.append(f"👥 <b>{_fa_num(n)}</b> نفر · {_rank_icon(kind)} مجموع: <b>{_rank_fmt_value(kind, total)}</b>")
            summary.append(f"📈 میانگین هر نفر: <b>{_rank_fmt_value(kind, total / n)}</b>")
    return _rank_render(title, subtitle, scope_line, kind, entries, viewer_id, summary)

def daily_leaderboard_text(date_str: Optional[str] = None, chat_id: Optional[int] = None,
                           viewer_id: Optional[int] = None) -> List[str]:
    ds = date_str or today_str()
    scope_sql = ""
    qparams: list = [ds, today_str()]
    if chat_id is not None:
        scope_sql = "AND u.user_id IN (SELECT user_id FROM study_group_members WHERE chat_id=?)"
        qparams.append(chat_id)

    rows = db_exec(
        f"""
        SELECT 
            u.user_id, 
            u.first_name, 
            u.username,
            COALESCE(r.study_hours, 0) AS hours,
            CASE WHEN COALESCE(r.hide_tests, 0) = 1 THEN 0 ELSE COALESCE(r.tests_count, 0) END AS tests,
            CASE WHEN COALESCE(r.hide_pages, 0) = 1 THEN 0 ELSE COALESCE(r.pages_count, 0) END AS pages,
            COALESCE(r.hide_tests, 0) AS hide_tests,
            COALESCE(r.hide_pages, 0) AS hide_pages,
            r.user_id IS NOT NULL AS has_report
        FROM users u
        LEFT JOIN reports r ON r.user_id = u.user_id AND r.report_date = ?
        WHERE u.hide_from_leaderboard = 0
          AND (u.is_banned = 0 OR COALESCE(u.grace_until, '') >= ?)
          AND (
                u.user_id IN {access_ids_sql()}
                OR u.user_id IN (SELECT user_id FROM quiz_admins)
              )
          {scope_sql}
        ORDER BY hours DESC, tests DESC, pages DESC
        """,
        tuple(qparams), fetchall=True,
    ) or []

    title = "📅 <b>رتبه‌بندی روزانه</b>"
    subtitle = f"⏱ ساعت مطالعه · 📅 {to_jalali_str(ds)}"
    scope_line = scope_label_line(chat_id)
    active = [r for r in rows if r["has_report"]]
    if not active:
        return [(f"{title}\n<i>{subtitle}</i>\n<i>{scope_line}</i>\n\n"
                "<blockquote>⚠️ هنوز هیچ گزارشی برای امروز ثبت نشده است.\n"
                "اولین نفری باش که امروز گزارش می‌دی! 📚🔥</blockquote>")]

    def extras(r) -> str:
        t = "🙈" if int(r["hide_tests"] or 0) == 1 else _fa_num(int(float(r["tests"] or 0)))
        p = "🙈" if int(r["hide_pages"] or 0) == 1 else _fa_num(int(float(r["pages"] or 0)))
        return f"📝 {t}  ·  📖 {p}"

    entries = [{"uid": int(r["user_id"]), "name_html": ranked_name_html(r),
                "value": float(r["hours"] or 0), "extra": extras(r)} for r in active]
    total = sum(e["value"] for e in entries); n = len(entries)
    summary = [f"👥 <b>{_fa_num(n)}</b> نفر گزارش داده‌اند · ⏱ مجموع: <b>{_fmt_hours_fa(total)}</b>",
               f"📈 میانگین هر نفر: <b>{_fmt_hours_fa(total / n)}</b>"]
    # ردیف‌های ۴ به بعد: ساعت + تست و صفحه در همان خط
    text_entries = entries
    body = _rank_render(title, subtitle, scope_line, "hours", text_entries, viewer_id, summary)
    return body

def send_daily_leaderboard():
    texts = daily_leaderboard_text()
    rows = db_exec(f"SELECT user_id FROM {access_ids_sql()}", fetchall=True) or []
    for r in rows:
        for text in texts:
            _send_with_retry(int(r["user_id"]), text, silent=False)
            time_module.sleep(0.05)
    study_ids = {int(g["chat_id"]) for g in get_study_groups()}
    for g in get_all_managed_groups():
        if int(g["chat_id"]) in study_ids:
            continue  # گروه‌های مطالعاتی گزارش‌کار اختصاصی خودشان را دارند
        for text in texts:
            _send_with_retry(int(g["chat_id"]), text, silent=False)
            time_module.sleep(1)

# =========================
# پروفایل کاربر
# =========================
# هر فیلد: کلید، عنوان، شکل، توضیح ورودی. فیلدها به‌صورت جداگانه قابل نمایش/پنهان‌اند.
PROFILE_FIELDS = [
    ("major",      "🎓 رشته",         ""),   # با دکمه انتخاب می‌شود (education.py)
    ("university", "🏛 دانشگاه",      "نام دانشگاه را بفرست. مثال: شهید بهشتی"),
    ("term",       "📚 ترم",          "ترم فعلی را به‌صورت عدد بفرست (۱ تا ۲۰). مثال: 5"),
    ("gpa",        "📊 معدل ترم",     "معدل ترم را بفرست (عدد ۰ تا ۲۰). مثال: 17.25"),
    ("bio",        "💬 درباره‌ی من",  "یک توضیح کوتاه درباره‌ی خودت بنویس (حداکثر ۱۵۰ حرف)."),
]
_PROFILE_KEYS = [k for k, _, _ in PROFILE_FIELDS]

def get_profile(uid: int) -> Dict[str, Any]:
    row = db_exec("SELECT * FROM user_profiles WHERE user_id=?", (uid,), fetchone=True)
    prof = {k: None for k in _PROFILE_KEYS}
    public = set()
    if row:
        for k in _PROFILE_KEYS:
            v = row[k]
            prof[k] = None if v in (None, "") else v
        public = {x for x in (row["public_fields"] or "").split(",") if x in _PROFILE_KEYS}
    return {"values": prof, "public": public}

def _save_profile(uid: int, values: Dict[str, Any], public: set):
    _save_profile_db(uid, values, public)
    _medals_hook(uid)

def _save_profile_db(uid: int, values: Dict[str, Any], public: set):
    db_exec(
        """INSERT INTO user_profiles (user_id, major, university, term, gpa, bio, public_fields, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(user_id) DO UPDATE SET major=excluded.major, university=excluded.university,
             term=excluded.term, gpa=excluded.gpa, bio=excluded.bio,
             public_fields=excluded.public_fields, updated_at=excluded.updated_at""",
        (uid, values.get("major") or "", values.get("university") or "", values.get("term"),
         values.get("gpa"), values.get("bio") or "", ",".join(k for k in _PROFILE_KEYS if k in public), dt_str()),
    )

def get_education(uid: int) -> Dict[str, str]:
    """مقطع و رشته‌ی کاربر؛ مرکز آزمون باید از همین تابع بخواند.
    level: school/university/''  ·  major: کلید education.MAJORS یا other/''  ·  title: نام رشته."""
    row = db_exec("SELECT edu_level, major_key, major FROM user_profiles WHERE user_id=?", (uid,), fetchone=True)
    if not row:
        return {"level": "", "major": "", "title": ""}
    return {"level": row["edu_level"] or "", "major": row["major_key"] or "", "title": row["major"] or ""}

def set_education(uid: int, level: str, major_key: str, custom: str = "") -> bool:
    name = education.title(level, major_key, custom.strip())
    if level not in education.LEVELS or not name or (major_key != education.OTHER and major_key not in education.MAJORS[level]):
        return False
    p = get_profile(uid)
    p["values"]["major"] = name
    _save_profile(uid, p["values"], p["public"])
    db_exec("UPDATE user_profiles SET edu_level=?, major_key=? WHERE user_id=?", (level, major_key, uid))
    return True

def education_level_kb():
    kb = types.InlineKeyboardMarkup()
    kb.row(*[types.InlineKeyboardButton(name, callback_data=f"pf:lv:{key}") for key, name in education.LEVELS.items()])
    kb.row(types.InlineKeyboardButton("🗑 پاک کردن", callback_data="pf:clr:major"))
    return kb

def education_major_kb(level: str):
    kb = types.InlineKeyboardMarkup(row_width=2)
    if level == "university":   # اول دسته، بعد رشته
        kb.add(*[types.InlineKeyboardButton(name, callback_data=f"pf:gr:{key}")
                 for key, (name, _) in education.UNIVERSITY_GROUPS.items()])
    else:
        kb.add(*[types.InlineKeyboardButton(name, callback_data=f"pf:mj:{level}.{key}")
                 for key, name in education.MAJORS[level].items()])
    kb.row(types.InlineKeyboardButton("✍️ سایر (خودم می‌نویسم)", callback_data=f"pf:mj:{level}.{education.OTHER}"))
    kb.row(types.InlineKeyboardButton("↩️ برگشت", callback_data="pf:e:major"))
    return kb

def education_group_kb(group: str):
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.add(*[types.InlineKeyboardButton(name, callback_data=f"pf:mj:university.{key}")
             for key, name in education.UNIVERSITY_GROUPS[group][1].items()])
    kb.row(types.InlineKeyboardButton("✍️ سایر (خودم می‌نویسم)", callback_data=f"pf:mj:university.{education.OTHER}"))
    kb.row(types.InlineKeyboardButton("↩️ برگشت", callback_data="pf:lv:university"))
    return kb

def _profile_value_text(key: str, v: Any) -> str:
    if v is None or v == "":
        return "—"
    if key == "gpa":
        return ("%.2f" % float(v)).rstrip("0").rstrip(".")
    return html.escape(str(v), quote=False)

def profile_text(uid: int) -> str:
    p = get_profile(uid)
    lines = ["👤 <b>پروفایل من</b>\n"]
    _b = get_badge(uid)
    if _b:
        lines.append(f"🏷 برچسب: <b>«{html.escape(_b, quote=False)}»</b>\n")
    if not IS_CHILD_BOT:
        try:
            import medals
            lines.append(medals.profile_block(uid))
        except Exception as _e:
            print(f"profile medals error: {_e!r}")
    lines.append(f"👥 گروه: {user_groups_line(uid)}\n")
    level = education.LEVELS.get(get_education(uid)["level"], "—")
    lines.append(f"🧑‍🎓 مقطع: {level}")
    for key, title, _ in PROFILE_FIELDS:
        v = p["values"][key]
        state = ""
        if v is not None:
            state = "  👁 عمومی" if key in p["public"] else "  🙈 پنهان"
        lines.append(f"{title}: {_profile_value_text(key, v)}{state}")
    lines.append("\n🙈 پنهان = فقط خودت می‌بینی.\n👁 عمومی = برای اعضای دیگر قابل نمایش است.\nپیش‌فرض همه‌ی موارد «پنهان» است.")
    return "\n".join(lines)

def profile_kb(uid: int):
    p = get_profile(uid)
    kb = types.InlineKeyboardMarkup()
    for key, title, _ in PROFILE_FIELDS:
        name = "مقطع و رشته" if key == "major" else title.split(" ", 1)[1]
        toggle = "🙈 پنهان کن" if key in p["public"] else "👁 عمومی کن"
        kb.row(types.InlineKeyboardButton(f"✏️ {name}", callback_data=f"pf:e:{key}"),
               types.InlineKeyboardButton(toggle, callback_data=f"pf:v:{key}"))
    kb.row(types.InlineKeyboardButton("👁 همه عمومی", callback_data="pf:all:1"),
           types.InlineKeyboardButton("🙈 همه پنهان", callback_data="pf:all:0"))
    kb.row(types.InlineKeyboardButton("👀 نمایش برای دیگران", callback_data="pf:pv:0"))
    if len(user_member_groups(uid)) > 1:
        kb.row(types.InlineKeyboardButton("👥 انتخاب گروه اصلی", callback_data="mg:menu"))
    if not IS_CHILD_BOT:
        kb.row(types.InlineKeyboardButton("🏅 مدال‌های من", callback_data="md:home"))
    import parent_support
    kb.row(types.InlineKeyboardButton(parent_support.BTN_PROFILE, callback_data="sp:menu"))
    import sms_reminder
    if sms_reminder.sms_enabled() or sms_reminder.get_phone(uid):
        kb.row(types.InlineKeyboardButton("📱 شماره برای یادآور پیامکی", callback_data="sms:menu"))
    return kb

def public_profile_text(uid: int) -> str:
    """متن پروفایل آن‌طور که دیگران می‌بینند (فقط فیلدهای عمومی). برای تعامل بین اعضا استفاده می‌شود."""
    p = get_profile(uid)
    lines = []
    for key, title, _ in PROFILE_FIELDS:
        if key in p["public"] and p["values"][key] is not None:
            level = education.LEVELS.get(get_education(uid)["level"]) if key == "major" else None
            if level:
                lines.append(f"🧑‍🎓 مقطع: {level}")
            lines.append(f"{title}: {_profile_value_text(key, p['values'][key])}")
    if not IS_CHILD_BOT:
        try:
            import medals
            _ml = medals.public_line(uid)
            if _ml:
                lines.append(_ml)
        except Exception as _e:
            print(f"public profile medals error: {_e!r}")
    return "\n".join(lines)

def show_profile(chat_id: int, uid: int):
    bot.send_message(chat_id, profile_text(uid), reply_markup=profile_kb(uid))

def start_profile_edit(chat_id: int, uid: int, key: str):
    info = next((f for f in PROFILE_FIELDS if f[0] == key), None)
    if not info:
        return
    if key == "major":
        clear_state(uid)
        bot.send_message(chat_id, "🧑‍🎓 دانش‌آموز هستی یا دانشجو؟", reply_markup=education_level_kb())
        return
    set_state(uid, "profile_field", {"field": key})
    bot.send_message(chat_id, f"{info[1]}\n\n{info[2]}\nبرای پاک کردن مقدار: یک خط تیره (-) بفرست.\n\nبرای لغو: /cancel")

def handle_profile_input(message, st) -> bool:
    uid = message.from_user.id
    key = (st["data"] or {}).get("field", "")
    if key not in _PROFILE_KEYS:
        clear_state(uid); return False
    raw = (message.text or "").strip()
    value: Any
    if key == "major":   # فقط گزینه‌ی «سایر»
        level = (st["data"] or {}).get("level", "")
        if not (2 <= len(raw) <= 60) or raw.startswith("/") or not set_education(uid, level, education.OTHER, raw):
            bot.reply_to(message, "❌ نام رشته را بین ۲ تا ۶۰ حرف بفرست. برای لغو: /cancel"); return True
        clear_state(uid)
        bot.send_message(message.chat.id, "✅ ذخیره شد.")
        show_profile(message.chat.id, uid)
        return True
    if raw in ("-", "—", "–"):
        value = None
    elif key == "term":
        n = safe_int(raw, None)
        if n is None or not (1 <= n <= 20):
            bot.reply_to(message, "❌ ترم را به‌صورت عدد بین ۱ تا ۲۰ بفرست. مثال: 5"); return True
        value = n
    elif key == "gpa":
        g = safe_float(raw, None)
        if g is None or not (0 <= g <= 20):
            bot.reply_to(message, "❌ معدل را به‌صورت عدد بین ۰ تا ۲۰ بفرست. مثال: 17.25"); return True
        value = round(g, 2)
    else:
        limit = 150 if key == "bio" else 60
        if len(raw) > limit:
            bot.reply_to(message, f"❌ متن بلند است؛ حداکثر {limit} حرف."); return True
        value = raw
    p = get_profile(uid)
    vals = p["values"]; vals[key] = value
    public = p["public"]
    if value is None:
        public.discard(key)
    _save_profile(uid, vals, public)
    clear_state(uid)
    bot.send_message(message.chat.id, "✅ ذخیره شد.")
    show_profile(message.chat.id, uid)
    return True

def handle_profile_callback(call):
    uid = call.from_user.id
    if not is_allowed(uid) and not is_staff(uid):
        bot.answer_callback_query(call.id, "⛔ دسترسی ندارید.", show_alert=True); return
    if is_banned(uid):
        bot.answer_callback_query(call.id, "⛔ فعلاً دسترسی نداری.", show_alert=True); return
    parts = (call.data or "").split(":")
    if len(parts) != 3:
        bot.answer_callback_query(call.id); return
    action, arg = parts[1], parts[2]
    chat_id = call.message.chat.id
    p = get_profile(uid)
    if action == "e" and arg in _PROFILE_KEYS:
        bot.answer_callback_query(call.id)
        start_profile_edit(chat_id, uid, arg); return
    if action == "lv" and arg in education.LEVELS:
        bot.answer_callback_query(call.id)
        bot.send_message(chat_id, "🎓 رشته‌ات را انتخاب کن:", reply_markup=education_major_kb(arg))
        return
    if action == "gr" and arg in education.UNIVERSITY_GROUPS:
        bot.answer_callback_query(call.id)
        bot.send_message(chat_id, "🎓 رشته‌ات را انتخاب کن:", reply_markup=education_group_kb(arg))
        return
    if action == "mj":
        level, _, major_key = arg.partition(".")
        if level in education.LEVELS and major_key == education.OTHER:
            bot.answer_callback_query(call.id)
            set_state(uid, "profile_field", {"field": "major", "level": level})
            bot.send_message(chat_id, "✍️ نام رشته‌ات را بنویس.\n\nبرای لغو: /cancel")
        elif set_education(uid, level, major_key):
            clear_state(uid)
            bot.answer_callback_query(call.id, "✅ ذخیره شد")
            show_profile(chat_id, uid)
        else:
            bot.answer_callback_query(call.id)
        return
    if action == "clr" and arg == "major":
        p["values"]["major"] = None
        p["public"].discard("major")
        _save_profile(uid, p["values"], p["public"])
        db_exec("UPDATE user_profiles SET edu_level='', major_key='' WHERE user_id=?", (uid,))
        clear_state(uid)
        bot.answer_callback_query(call.id, "پاک شد")
        show_profile(chat_id, uid)
        return
    if action == "pv":
        bot.answer_callback_query(call.id)
        txt = public_profile_text(uid)
        bot.send_message(chat_id, "👀 <b>دیگران این را می‌بینند:</b>\n\n" + (txt or "هیچ موردی عمومی نشده؛ پروفایل تو برای دیگران خالی است."))
        return
    if action == "v" and arg in _PROFILE_KEYS:
        if p["values"][arg] is None:
            bot.answer_callback_query(call.id, "اول مقدارش را وارد کن.", show_alert=True); return
        p["public"] ^= {arg}
        msg = "👁 عمومی شد" if arg in p["public"] else "🙈 پنهان شد"
    elif action == "all" and arg in ("0", "1"):
        filled = {k for k in _PROFILE_KEYS if p["values"][k] is not None}
        p["public"] = filled if arg == "1" else set()
        msg = "👁 همه عمومی شد" if arg == "1" else "🙈 همه پنهان شد"
    else:
        bot.answer_callback_query(call.id); return
    _save_profile(uid, p["values"], p["public"])
    bot.answer_callback_query(call.id, msg)
    try:
        bot.edit_message_text(profile_text(uid), chat_id, call.message.message_id, reply_markup=profile_kb(uid))
    except Exception:
        pass

# =========================
# اکسل
# =========================

def export_excel_bytes() -> bytes:
    if Workbook is None:
        raise RuntimeError("openpyxl نصب نیست")
    fd_, fname = tempfile.mkstemp(prefix="study_bot_export_", suffix=".xlsx"); os.close(fd_)   # نام یکتا؛ رباتای ساخته‌شده یک /tmp مشترک دارند
    import excel_safety
    wb = excel_safety.guard(Workbook())
    ws = wb.active
    ws.title = "users"
    user_headers = [
        "user_id", "username", "first_name", "last_name", "role", "group_name", "created_at", "last_seen",
        "reminder_time", "reminders_enabled", "monthly_goal_hours", "monthly_goal_tests", "monthly_goal_pages",
        "monthly_goal_reports", "last_reminder_date", "is_banned", "ban_reason", "banned_at", "banned_by",
        "banned_until", "auto_ban_hits", "grace_until", "unban_count", "hide_from_leaderboard", "badge", "show_id_in_ranking", "display_nickname"
    ]
    ws.append(user_headers)
    for r in db_exec("SELECT * FROM users ORDER BY user_id ASC", fetchall=True) or []:
        ws.append([r[h] if h in r.keys() else None for h in user_headers])
    ws2 = wb.create_sheet("reports")
    report_headers = ["id", "user_id", "report_date", "study_hours", "tests_count", "pages_count", "subjects",
                       "notes", "created_at", "updated_at", "edited_by", "edit_count", "hide_tests", "hide_pages"]
    ws2.append(report_headers)
    for r in db_exec("SELECT * FROM reports ORDER BY user_id ASC, report_date ASC", fetchall=True) or []:
        ws2.append([r[h] if h in r.keys() else None for h in report_headers])
    for sheet_name, headers in [
        ("test_records", ["id", "user_id", "subject", "count", "created_at"]),
        ("allowed_users", ["user_id", "added_by", "added_at"]),
        ("memberships", ["user_id", "status", "started_at", "trial_ends", "vip_until", "decided_by", "decided_at", "expiry_notified"]),
        ("settings", ["key", "value"]),
        ("user_state", ["user_id", "state", "data_json", "updated_at"]),
        ("audit_log", ["id", "actor_user_id", "action", "target_user_id", "detail", "created_at"]),
        ("managed_groups", ["chat_id", "chat_title", "added_by", "added_at"]),
        ("study_groups", ["chat_id", "chat_title", "added_by", "added_at", "scold_tone"]),
        ("study_group_members", ["chat_id", "user_id", "verified_at", "is_main"]),
        ("quizzes", ["id", "subject", "question", "options", "correct_index", "explanation", "added_by", "added_at"]),
        ("subjects", ["name", "created_at"]),
        ("kb_entries", ["key", "titles", "answer"]),
        ("user_profiles", ["user_id", "major", "university", "term", "gpa", "bio", "public_fields", "updated_at",
                           "edu_level", "major_key"]),
    ]:
        ws = wb.create_sheet(sheet_name)
        ws.append(headers)
        for r in db_exec(f"SELECT * FROM {sheet_name}", fetchall=True) or []:
            ws.append([r[h] if h in r.keys() else None for h in headers])
    try:   # شماره‌ها فقط رمزشده + یادآورهای تکلیف
        import sms_reminder
        sms_reminder.add_sheets(wb)
    except Exception as e:
        print(f"⚠️ ثبت یادآور پیامکی در بک‌آپ ناموفق: {type(e).__name__}")
    try:
        import parent_support
        parent_support.add_sheets(wb)
    except Exception as e:
        print(f"⚠️ ثبت حامی‌های مطالعاتی در بک‌آپ ناموفق: {type(e).__name__}")
    if not IS_CHILD_BOT:
        try:   # اطلاعات مشتری‌ها و ربات‌های ساخته‌شده (با گروه بک‌آپ هرکدام) هم در بک‌آپ ربات اصلی ذخیره شود
            import bot_factory
            bot_factory.add_sheets(wb)
        except Exception as e:
            print(f"⚠️ ثبت مشتری‌ها در بک‌آپ ناموفق: {e}")
        try:   # کیف پول کاربران (موجودی، درخواست‌های واریز و تراکنش‌ها) هم در بک‌آپ ذخیره شود
            import wallet
            wallet.add_sheets(wb)
        except Exception as e:
            print(f"⚠️ ثبت کیف پول در بک‌آپ ناموفق: {e}")
        try:   # مدال‌ها (مالکیت، فروش‌ها، ویترین و رتبه‌ها) هم در بک‌آپ ذخیره شود
            import medals
            medals.add_sheets(wb)
        except Exception as e:
            print(f"⚠️ ثبت مدال‌ها در بک‌آپ ناموفق: {e}")
        try:   # هدیه‌ها (کمپین‌ها، سابقه‌ی دریافت‌ها و کوپن‌های ربات رایگان) هم در بک‌آپ ذخیره شود
            import gifts
            gifts.add_sheets(wb)
        except Exception as e:
            print(f"⚠️ ثبت هدیه‌ها در بک‌آپ ناموفق: {e}")
        try:   # مرکز آزمون (بانک سوال، کارنامه‌ها، سکه و آمار) هم در بک‌آپ ذخیره شود
            from exam_center import backup as exam_backup
            exam_backup.add_sheets(wb)
        except Exception as e:
            print(f"⚠️ ثبت مرکز آزمون در بک‌آپ ناموفق: {e}")
    _sd = subscription_dates()
    if _sd:
        wsx = wb.create_sheet("bot_subscription")
        wsx.append(["start", "end", "total_days", "remaining", "exported_at"])
        wsx.append([_sd[0].strftime(_SUB_FMT), _sd[1].strftime(_SUB_FMT), (_sd[1] - _sd[0]).days,
                    sub_remaining_text(_sd[1]), dt_str()])
    import excel_safety
    excel_safety.neutralize(wb)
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
        bot.send_message(message.chat.id, user_error(e))

MAX_RESTORE_FILE_BYTES = 15 * 1024 * 1024          # سقف حجم فایل اکسل بازیابی
MAX_RESTORE_UNZIPPED_BYTES = 150 * 1024 * 1024      # سقف حجم باز‌شده (ضد zip-bomb)
_NUMERIC_ID_RE = re.compile(r"^-?\d{1,20}$")
_SETTING_ID_KEYS = {"backup_chat_id", "access_chat_id"}
_SETTING_INT_KEYS = {"backup_interval_minutes", "backup_interval_min", "backup_pin_msg_id"}


def check_restore_file_safe(path: str):
    """قبل از load_workbook: حجم فایل و حجم باز‌شده‌ی zip را بررسی می‌کند (جلوگیری از پر شدن RAM)."""
    import zipfile
    if os.path.getsize(path) > MAX_RESTORE_FILE_BYTES:
        raise RuntimeError("فایل بازیابی بیش از حد بزرگ است.")
    try:
        with zipfile.ZipFile(path) as z:
            total = sum(i.file_size for i in z.infolist())
    except zipfile.BadZipFile:
        raise RuntimeError("فایل اکسل معتبر نیست.")
    if total > MAX_RESTORE_UNZIPPED_BYTES:
        raise RuntimeError("محتوای فایل بازیابی بیش از حد بزرگ است.")


def sanitize_setting(key, value):
    """مقدار امن برای تنظیمات واردشده از بک‌آپ؛ None یعنی این تنظیم نادیده گرفته شود."""
    key = str(key)
    v = "" if value is None else str(value)
    if "\x00" in v or len(key) > 100 or len(v) > 4000:
        return None
    if key in _SETTING_ID_KEYS and v.strip() and not _NUMERIC_ID_RE.match(v.strip()):
        return None
    if key in _SETTING_INT_KEYS and v.strip() and not re.fullmatch(r"\d{1,10}", v.strip()):
        return None
    return v


def wipe_restore_from_workbook(path: str, merge: bool = False, startup: bool = False):
    if load_workbook is None:
        raise RuntimeError("openpyxl is not installed")
    check_restore_file_safe(path)
    wb = load_workbook(path)
    required = {"users", "reports", "test_records", "allowed_users", "settings", "user_state", "audit_log"}
    missing = required - set(wb.sheetnames)
    if missing:
        raise RuntimeError(f"Missing sheets: {', '.join(sorted(missing))}")
    # در حالت استارت: اگر دیتابیس محلی خالی است (مثلاً دیسک پاک شده) تنظیمات بک‌آپ جایگزین پیش‌فرض‌ها می‌شود
    fresh_db = False
    if startup:
        fresh_db = int(db_exec("SELECT COUNT(*) AS c FROM users", fetchone=True)["c"] or 0) == 0
    if not merge:
        for tbl in ["audit_log", "user_state", "allowed_users", "memberships", "test_records", "reports", "users", "settings"]:
            # لیست ادمین‌ها با بازیابی کامل پاک نمی‌شود
            keep = " WHERE key <> 'staff_admins'" if tbl == "settings" else ""
            db_exec(f"DELETE FROM {tbl}{keep}")
        # بدون این پاک‌سازی، درج id/نام تکراری باعث IntegrityError و نیمه‌کاره ماندن بازیابی می‌شد
        if "quizzes" in wb.sheetnames:
            db_exec("DELETE FROM quizzes")
        if "subjects" in wb.sheetnames:
            db_exec("DELETE FROM subjects")

    def rows_from_sheet(ws):
        headers = [c.value for c in ws[1]]
        for row in ws.iter_rows(min_row=2, values_only=True):
            if not row or all(v is None for v in row):
                continue
            yield dict(zip(headers, row))

    if "kb_entries" in wb.sheetnames:          # بک‌آپ‌های قدیمی این برگه را ندارند
        if not merge:
            db_exec("DELETE FROM kb_entries")
        for rec in rows_from_sheet(wb["kb_entries"]):
            if rec.get("titles") and rec.get("answer"):
                db_exec("INSERT OR IGNORE INTO kb_entries (key, titles, answer) VALUES (?, ?, ?)",
                        (str(rec["key"]), str(rec["titles"]), str(rec["answer"])))

    for rec in rows_from_sheet(wb["settings"]):
        if rec.get("key") is None: continue
        if rec["key"] == "staff_admins" and not fresh_db and get_setting("staff_admins"):
            continue
        if merge:
            existing = db_exec("SELECT value FROM settings WHERE key=?", (rec["key"],), fetchone=True)
            if existing:
                local_empty = (existing["value"] or "") == ""
                backup_has = rec.get("value") not in (None, "")
                if not (startup and (fresh_db or (local_empty and backup_has))):
                    continue
        _sv = sanitize_setting(rec["key"], rec.get("value"))
        if _sv is None:
            print(f"⚠️ تنظیم نامعتبر در بک‌آپ نادیده گرفته شد: {str(rec['key'])[:60]!r}")
            continue
        set_setting(str(rec["key"]), _sv)

    for rec in rows_from_sheet(wb["users"]):
        if merge and get_user(int(rec.get("user_id") or 0)): continue
        db_exec("""INSERT INTO users (user_id, username, first_name, last_name, role, group_name, created_at, last_seen,
                    reminder_time, reminders_enabled, monthly_goal_hours, monthly_goal_tests, monthly_goal_pages,
                    monthly_goal_reports, last_reminder_date, is_banned, ban_reason, banned_at, banned_by,
                    banned_until, auto_ban_hits, grace_until, unban_count, hide_from_leaderboard)
                 VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                 (int(rec.get("user_id") or 0), rec.get("username") or "", rec.get("first_name") or "",
                  rec.get("last_name") or "", rec.get("role") or "student", rec.get("group_name") or "",
                  rec.get("created_at") or "", rec.get("last_seen") or "", rec.get("reminder_time") or "21:00",
                  int(rec.get("reminders_enabled") or 0), float(rec.get("monthly_goal_hours") or 0),
                  int(rec.get("monthly_goal_tests") or 0), int(rec.get("monthly_goal_pages") or 0),
                  int(rec.get("monthly_goal_reports") or 0), rec.get("last_reminder_date") or "",
                  int(rec.get("is_banned") or 0), rec.get("ban_reason") or "", rec.get("banned_at") or "",
                  rec.get("banned_by") if rec.get("banned_by") not in ("", None) else None,
                  rec.get("banned_until") or "", int(rec.get("auto_ban_hits") or 0),
                  rec.get("grace_until") or "", int(rec.get("unban_count") or 0),
                  int(rec.get("hide_from_leaderboard") or 0)))
        if (rec.get("display_nickname") or "").strip():
            db_exec("UPDATE users SET display_nickname=? WHERE user_id=?", (str(rec["display_nickname"]).strip(), int(rec.get("user_id") or 0)))
        if int(rec.get("show_id_in_ranking") or 0):
            db_exec("UPDATE users SET show_id_in_ranking=1 WHERE user_id=?", (int(rec.get("user_id") or 0),))
        if (rec.get("badge") or "").strip():
            db_exec("UPDATE users SET badge=? WHERE user_id=?", (str(rec["badge"]).strip(), int(rec.get("user_id") or 0)))

    for rec in rows_from_sheet(wb["reports"]):
        local_rep = get_report(int(rec.get("user_id") or 0), rec.get("report_date") or "") if merge else None
        if local_rep:
            # در استارت: اگر نسخه‌ی داخل بک‌آپ جدیدتر است، گزارش به‌روزرسانی شود
            if startup and str(rec.get("updated_at") or "") > str(local_rep["updated_at"] or ""):
                db_exec("""UPDATE reports SET study_hours=?, tests_count=?, pages_count=?, subjects=?, notes=?,
                            updated_at=?, edited_by=?, edit_count=?, hide_tests=?, hide_pages=?
                         WHERE user_id=? AND report_date=?""",
                        (float(rec.get("study_hours") or 0), int(rec.get("tests_count") or 0),
                         int(rec.get("pages_count") or 0), rec.get("subjects") or "", rec.get("notes") or "",
                         rec.get("updated_at") or "",
                         rec.get("edited_by") if rec.get("edited_by") not in ("", None) else None,
                         int(rec.get("edit_count") or 0), int(rec.get("hide_tests") or 0),
                         int(rec.get("hide_pages") or 0),
                         int(rec.get("user_id") or 0), rec.get("report_date") or ""))
            continue
        db_exec("""INSERT INTO reports (user_id, report_date, study_hours, tests_count, pages_count, subjects, notes,
                    created_at, updated_at, edited_by, edit_count, hide_tests, hide_pages)
                 VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (int(rec.get("user_id") or 0), rec.get("report_date") or today_str(),
                 float(rec.get("study_hours") or 0), int(rec.get("tests_count") or 0),
                 int(rec.get("pages_count") or 0), rec.get("subjects") or "", rec.get("notes") or "",
                 rec.get("created_at") or "", rec.get("updated_at") or "",
                 rec.get("edited_by") if rec.get("edited_by") not in ("", None) else None,
                 int(rec.get("edit_count") or 0), int(rec.get("hide_tests") or 0),
                 int(rec.get("hide_pages") or 0)))

    for rec in rows_from_sheet(wb["test_records"]):
        if merge and db_exec("SELECT id FROM test_records WHERE id=?", (int(rec.get("id") or 0),), fetchone=True): continue
        rid = rec.get("id")
        if rid not in (None, ""):
            db_exec("INSERT OR IGNORE INTO test_records (id, user_id, subject, count, created_at) VALUES (?, ?, ?, ?, ?)",
                    (int(rid), int(rec.get("user_id") or 0), rec.get("subject") or "", int(rec.get("count") or 0), rec.get("created_at") or ""))
        else:
            db_exec("INSERT INTO test_records (user_id, subject, count, created_at) VALUES (?, ?, ?, ?)",
                    (int(rec.get("user_id") or 0), rec.get("subject") or "", int(rec.get("count") or 0), rec.get("created_at") or ""))

    for rec in rows_from_sheet(wb["allowed_users"]):
        if merge and db_exec("SELECT user_id FROM allowed_users WHERE user_id=?", (int(rec.get("user_id") or 0),), fetchone=True): continue
        db_exec("INSERT INTO allowed_users (user_id, added_by, added_at) VALUES (?, ?, ?)",
                (int(rec.get("user_id") or 0), rec.get("added_by") if rec.get("added_by") not in ("", None) else None, rec.get("added_at") or ""))

    if "memberships" in wb.sheetnames:
        for rec in rows_from_sheet(wb["memberships"]):
            m_uid = int(rec.get("user_id") or 0)
            if not m_uid: continue
            if merge and db_exec("SELECT 1 FROM memberships WHERE user_id=?", (m_uid,), fetchone=True): continue
            db_exec("INSERT OR REPLACE INTO memberships (user_id, status, started_at, trial_ends, vip_until, decided_by, decided_at, expiry_notified) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (m_uid, rec.get("status") or "trial", rec.get("started_at") or "", rec.get("trial_ends") or "", rec.get("vip_until") or "",
                     rec.get("decided_by") if rec.get("decided_by") not in ("", None) else None, rec.get("decided_at") or "",
                     int(rec.get("expiry_notified") or 0)))

    if "user_profiles" in wb.sheetnames:
        for rec in rows_from_sheet(wb["user_profiles"]):
            p_uid = int(rec.get("user_id") or 0)
            if not p_uid: continue
            if merge and db_exec("SELECT 1 FROM user_profiles WHERE user_id=?", (p_uid,), fetchone=True): continue
            db_exec("INSERT OR REPLACE INTO user_profiles (user_id, major, university, term, gpa, bio, public_fields, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (p_uid, rec.get("major") or "", rec.get("university") or "",
                     int(rec["term"]) if rec.get("term") not in (None, "") else None,
                     float(rec["gpa"]) if rec.get("gpa") not in (None, "") else None,
                     rec.get("bio") or "", rec.get("public_fields") or "", rec.get("updated_at") or ""))
            db_exec("UPDATE user_profiles SET edu_level=?, major_key=? WHERE user_id=?",
                    (rec.get("edu_level") or "", rec.get("major_key") or "", p_uid))

    if "quizzes" in wb.sheetnames:
        for rec in rows_from_sheet(wb["quizzes"]):
            if merge and db_exec("SELECT id FROM quizzes WHERE id=?", (int(rec.get("id") or 0),), fetchone=True): continue
            db_exec("""INSERT INTO quizzes (id, subject, question, options, correct_index, explanation, added_by, added_at)
                     VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (int(rec.get("id") or 0), rec.get("subject") or "عمومی", rec.get("question") or "",
                     rec.get("options") or "[]", int(rec.get("correct_index") or 0),
                     rec.get("explanation") or "", rec.get("added_by") if rec.get("added_by") not in ("", None) else None,
                     rec.get("added_at") or ""))

    if "subjects" in wb.sheetnames:
        for rec in rows_from_sheet(wb["subjects"]):
            if merge and db_exec("SELECT name FROM subjects WHERE name=?", (rec.get("name"),), fetchone=True): continue
            db_exec("INSERT INTO subjects (name, created_at) VALUES (?, ?)", (rec.get("name"), rec.get("created_at") or dt_str()))

    for rec in rows_from_sheet(wb["user_state"]):
        if merge and db_exec("SELECT user_id FROM user_state WHERE user_id=?", (int(rec.get("user_id") or 0),), fetchone=True): continue
        db_exec("INSERT INTO user_state (user_id, state, data_json, updated_at) VALUES (?, ?, ?, ?)",
                (int(rec.get("user_id") or 0), rec.get("state") or "", rec.get("data_json") or "{}", rec.get("updated_at") or ""))

    for rec in rows_from_sheet(wb["audit_log"]):
        if merge and db_exec("SELECT id FROM audit_log WHERE id=?", (int(rec.get("id") or 0),), fetchone=True): continue
        db_exec("INSERT INTO audit_log (id, actor_user_id, action, target_user_id, detail, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (int(rec.get("id") or 0), rec.get("actor_user_id") if rec.get("actor_user_id") not in ("", None) else None,
                 rec.get("action") or "", rec.get("target_user_id") if rec.get("target_user_id") not in ("", None) else None,
                 rec.get("detail") or "", rec.get("created_at") or ""))

    if "managed_groups" in wb.sheetnames:
        for rec in rows_from_sheet(wb["managed_groups"]):
            if not rec.get("chat_id"): continue
            if merge and db_exec("SELECT chat_id FROM managed_groups WHERE chat_id=?", (int(rec.get("chat_id") or 0),), fetchone=True): continue
            db_exec("INSERT OR IGNORE INTO managed_groups (chat_id, chat_title, added_by, added_at) VALUES (?, ?, ?, ?)",
                    (int(rec.get("chat_id") or 0), rec.get("chat_title") or "",
                     rec.get("added_by") if rec.get("added_by") not in ("", None) else None, rec.get("added_at") or ""))
    if "study_groups" in wb.sheetnames:
        if not merge:
            db_exec("DELETE FROM study_group_members")
            db_exec("DELETE FROM study_groups")
        for rec in rows_from_sheet(wb["study_groups"]):
            if not rec.get("chat_id"): continue
            db_exec("INSERT OR IGNORE INTO study_groups (chat_id, chat_title, added_by, added_at) VALUES (?, ?, ?, ?)",
                    (int(rec.get("chat_id") or 0), rec.get("chat_title") or "",
                     rec.get("added_by") if rec.get("added_by") not in ("", None) else None, rec.get("added_at") or ""))
            if rec.get("scold_tone"):
                set_group_tone(int(rec.get("chat_id")), str(rec.get("scold_tone")))
        if "study_group_members" in wb.sheetnames:
            for rec in rows_from_sheet(wb["study_group_members"]):
                if not rec.get("chat_id") or not rec.get("user_id"): continue
                db_exec("INSERT OR IGNORE INTO study_group_members (chat_id, user_id, verified_at, is_main) VALUES (?, ?, ?, ?)",
                        (int(rec.get("chat_id") or 0), int(rec.get("user_id") or 0), rec.get("verified_at") or "",
                         1 if str(rec.get("is_main") or "0").strip() in ("1", "1.0") else 0))
    if not IS_CHILD_BOT and ("child_bots" in wb.sheetnames or "bot_orders" in wb.sheetnames):
        try:   # مشتری‌ها، ربات‌های ساخته‌شده و گروه بک‌آپ هرکدام
            import bot_factory
            bot_factory.init_tables()
            n = bot_factory.restore_sheets(wb, merge)
            print(f"✅ {n} ردیف مشتری/سفارش بازیابی شد.")
        except Exception as e:
            print(f"⚠️ بازیابی مشتری‌ها ناموفق: {e}")
    if not IS_CHILD_BOT and any(n in wb.sheetnames for n in ("wallets", "wallet_topups", "wallet_tx")):
        try:   # کیف پول کاربران
            import wallet
            wallet.init_tables()
            n = wallet.restore_sheets(wb, merge)
            print(f"✅ {n} ردیف کیف پول بازیابی شد.")
        except Exception as e:
            print(f"⚠️ بازیابی کیف پول ناموفق: {e}")
    if not IS_CHILD_BOT and any(n in wb.sheetnames for n in ("user_medals", "medal_prefs", "medal_rank", "medal_rank_done", "medal_flags")):
        try:   # مدال‌های کاربران
            import medals
            medals.init_tables()
            n = medals.restore_sheets(wb, merge)
            print(f"✅ {n} ردیف مدال بازیابی شد.")
        except Exception as e:
            print(f"⚠️ بازیابی مدال‌ها ناموفق: {e}")
    if not IS_CHILD_BOT and any(n in wb.sheetnames for n in ("gift_campaigns", "gift_claims", "gift_vouchers")):
        try:   # هدیه‌ها (سابقه‌ی دریافت‌ها باید برگردد تا کسی دوباره نگیرد)
            import gifts
            gifts.init_tables()
            n = gifts.restore_sheets(wb, merge)
            print(f"✅ {n} ردیف هدیه بازیابی شد.")
        except Exception as e:
            print(f"⚠️ بازیابی هدیه‌ها ناموفق: {e}")
    if not IS_CHILD_BOT and any(n.startswith("ex_") for n in wb.sheetnames):
        try:   # مرکز آزمون (جدول‌ها هنگام ثبت بلوپرینت ساخته شده‌اند)
            from exam_center import backup as exam_backup
            n = exam_backup.restore_sheets(wb, merge)
            print(f"✅ {n} ردیف مرکز آزمون بازیابی شد.")
        except Exception as e:
            print(f"⚠️ بازیابی مرکز آزمون ناموفق: {e}")
    try:
        import sms_reminder
        sms_reminder.restore_sheets(wb, merge)
    except Exception as e:
        print(f"⚠️ بازیابی یادآور پیامکی ناموفق: {type(e).__name__}")
    try:
        import parent_support
        parent_support.restore_sheets(wb, merge)
    except Exception as e:
        print(f"⚠️ بازیابی حامی‌های مطالعاتی ناموفق: {type(e).__name__}")
    print(f"✅ بازیابی {'ادغامی' if merge else 'کامل'} انجام شد.")

def start_restore_flow(message, merge: bool = False):
    set_state(message.from_user.id, "restore_excel", {"merge": merge})
    mode = "ادغامی" if merge else "کامل"
    bot.send_message(message.chat.id, f"فایل اکسل را برای بازیابی {mode} بفرست.\nاین فایل باید شیت‌های موردنیاز را داشته باشد.\n\nبرای لغو: /cancel")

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
    if not autoban_is_enabled(): return
    ban_days = get_auto_ban_days()
    after_days = get_autoban_after_days()
    users = db_exec("SELECT * FROM users WHERE (is_banned=0 OR is_banned IS NULL)", fetchall=True) or []
    for u in users:
        uid = int(u["user_id"])
        if is_staff(uid) or not is_allowed(uid) or is_in_grace_period(uid) or access_kind(uid) == "trial": continue
        miss = missed_days_since_last_report(uid)
        if miss >= after_days:
            until = (today() + timedelta(days=ban_days)).isoformat()
            hits = int(u["auto_ban_hits"] or 0) + 1
            db_exec("UPDATE users SET auto_ban_hits=? WHERE user_id=?", (hits, uid))
            set_user_ban(uid, True, reason=f"{miss} روز پیاپی گزارش ثبت نشده است", banned_until=until)
            try:
                bot.send_message(uid, "⛔ <b>دسترسی شما موقتاً متوقف شد</b>\n\n"
                    f"چون {miss} روز پیاپی گزارش ثبت نکردی، حسابت تا تاریخ <b>{to_jalali_str(until)}</b> محروم است.\n"
                    f"بعد از این تاریخ دسترسی‌ات خودکار برمی‌گردد.")
            except Exception:
                pass

# وضعیت بازیابی استارتی: "none" (چیزی برای بازیابی نبود) | "ok" | "failed"
_startup_restore_status = "none"

def get_backup_chat_id() -> Optional[int]:
    if IS_CHILD_BOT:
        # ربات ساخته‌شده: اگر ادمین گروه را (حتی خالی = حذف) ست کرده همان معتبر است؛
        # وگرنه (دیتابیس تازه) از BACKUP_CHAT_ID که ربات‌ساز از ثبت مشتری‌ها می‌دهد.
        v = get_setting("backup_chat_id", "\x00")
        raw = (BACKUP_CHAT_ID if v == "\x00" else v).strip()
    else:
        raw = (BACKUP_CHAT_ID or get_setting("backup_chat_id", "")).strip()
    try:
        return int(raw) if raw else None
    except ValueError:
        return None

def _notify_admins(text: str):
    for admin_id in ADMIN_IDS:
        try:
            bot.send_message(admin_id, text)
        except Exception:
            pass

def _is_backup_doc(msg) -> bool:
    doc = getattr(msg, "document", None)
    if not doc: return False
    name = (doc.file_name or "").lower()
    return name.startswith("backup_") and name.endswith(".xlsx")

def restore_from_group_pin() -> str:
    """آخرین پیام پین‌شده‌ی گروه بک‌آپ را می‌خواند و با دیتابیس فعلی ادغام می‌کند."""
    global _startup_restore_status
    chat_id = get_backup_chat_id()
    if not chat_id or load_workbook is None:
        _startup_restore_status = "none"
        return "none"
    last_err = None
    for attempt in range(3):
        try:
            chat = bot.get_chat(chat_id)
            pm = getattr(chat, "pinned_message", None)
            if not pm or not _is_backup_doc(pm):
                print("ℹ️ پیام پین‌شده‌ی بک‌آپ در گروه پیدا نشد؛ بدون بازیابی ادامه می‌دهیم.")
                _startup_restore_status = "none"
                return "none"
            me_id = bot.get_me().id      # اگر ناموفق بود استثنا می‌رود و تلاش دوباره/خطا اعلام می‌شود (بدون دور زدن چک)
            if not pm.from_user or pm.from_user.id != me_id:
                print("⚠️ آخرین پین توسط خود ربات ارسال نشده؛ نادیده گرفته شد.")
                _startup_restore_status = "none"
                return "none"
            if (getattr(pm.document, "file_size", 0) or 0) > MAX_RESTORE_FILE_BYTES:
                print("⚠️ فایل بک‌آپ پین‌شده بیش از حد بزرگ است؛ نادیده گرفته شد.")
                _startup_restore_status = "failed"
                return "failed"
            file_info = bot.get_file(pm.document.file_id)
            data = bot.download_file(file_info.file_path)
            fd_, tmp = tempfile.mkstemp(prefix="restore_pin_", suffix=".xlsx"); os.close(fd_)   # نام یکتا: دو ربات هم‌ثانیه فایل هم را بازیابی نکنند
            with open(tmp, "wb") as f:
                f.write(data)
            try:
                # ربات‌ساز با FORCE_RESTORE=replace «بازیابی کامل» را درخواست می‌کند؛ پیش‌فرض ادغام است
                _force = os.getenv("FORCE_RESTORE", "").strip().lower() if IS_CHILD_BOT else ""
                wipe_restore_from_workbook(tmp, merge=(_force != "replace"), startup=True)
            finally:
                try: os.remove(tmp)
                except Exception: pass
            try:
                set_setting("backup_pin_msg_id", str(pm.message_id))
            except Exception:
                pass
            print(f"✅ بازیابی از پین گروه انجام شد ({pm.document.file_name}).")
            _startup_restore_status = "ok"
            return "ok"
        except Exception as e:
            last_err = e
            time_module.sleep(3)
    print(f"❌ بازیابی از پین گروه ناموفق: {last_err}")
    _startup_restore_status = "failed"
    _notify_admins(f"⚠️ خواندن بک‌آپ پین‌شده از گروه ناموفق بود:\n{last_err}\n\n"
                   "تا رفع مشکل، بک‌آپ جدیدی در گروه پین نمی‌شود (برای جلوگیری از جایگزین شدن بک‌آپ سالم با داده‌ی ناقص). بک‌آپ‌ها به پیوی ادمین می‌آید.")
    return "failed"

def _sub_caption() -> str:
    d = subscription_dates()
    if not d:
        return ""
    return (f"\n📅 اشتراک تا {to_jalali(d[1].date())} — باقی‌مانده: {sub_remaining_text(d[1])}").translate(_SUB_FA)

BACKUP_UPLOAD_TIMEOUT = 180        # پیش‌فرض کتابخانه ۳۰ ثانیه است و برای آپلود فایل کم می‌آید
BACKUP_SEND_TRIES = 3
_backup_lock = threading.Lock()
_backup_again = threading.Event()

def _upload_backup(chat_id: int, data: bytes, fname: str, caption: str, **kwargs):
    """آپلود با تلاش دوباره؛ محدودیت تعداد پیام (429) و تبدیل گروه به سوپرگروه را هم رسیدگی می‌کند.
    خروجی: (پیام، آیدی چتی که واقعاً فایل را گرفت)."""
    for attempt in range(BACKUP_SEND_TRIES):
        try:
            return bot.send_document(chat_id, (fname, data), caption=caption,
                                     timeout=BACKUP_UPLOAD_TIMEOUT, **kwargs), chat_id
        except Exception as e:
            info = (getattr(e, "result_json", None) or {}).get("parameters") or {}
            code = getattr(e, "error_code", None)
            if info.get("migrate_to_chat_id"):           # آیدی گروه عوض شده
                chat_id = int(info["migrate_to_chat_id"])
                set_setting("backup_chat_id", str(chat_id))
                set_setting("backup_pin_msg_id", "")
                _notify_admins("ℹ️ گروه بک‌آپ به سوپرگروه تبدیل شده و آیدی‌اش عوض شده:\n"
                               f"<code>{chat_id}</code>\nاگر BACKUP_CHAT_ID تنظیم است، این مقدار را آنجا بگذار.")
            elif code and 400 <= code < 500 and code != 429:
                raise                                    # تکرار فایده ندارد (دسترسی، آیدی اشتباه، …)
            if attempt == BACKUP_SEND_TRIES - 1:
                raise
            time_module.sleep(min(int(info.get("retry_after") or 5 * (attempt + 1)), 60))

def _send_backup_to_group(chat_id: int, data: bytes, fname: str) -> bool:
    caption = f"🔄 بکآپ خودکار — {jalali_datetime_str(dt_str())}" + _sub_caption()
    msg, chat_id = _upload_backup(chat_id, data, fname, caption, disable_notification=True)
    old_id = get_setting("backup_pin_msg_id", "")
    try:
        bot.pin_chat_message(chat_id, msg.message_id, disable_notification=True)
    except Exception as e:
        _notify_admins(f"⚠️ بک‌آپ در گروه ارسال شد ولی پین نشد.\nربات باید ادمین گروه باشد و دسترسی «Pin messages» داشته باشد.\n{html.escape(redact(e))}")
        return True
    set_setting("backup_pin_msg_id", str(msg.message_id))
    if old_id.isdigit() and int(old_id) != msg.message_id:
        try:
            bot.unpin_chat_message(chat_id, int(old_id))
        except Exception:
            pass
    return True

def _run_backup():
    try:
        data = export_excel_bytes()
        fname = f"backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
        sent_to_group, why = False, ""
        chat_id = get_backup_chat_id()
        if chat_id and _startup_restore_status == "failed":
            why = ("\n\n⚠️ به گروه فرستاده نشد: موقع روشن شدن ربات، خواندن بک‌آپ پین‌شده ناموفق بود. "
                   "ربات را ری‌استارت کن. اگر داده‌های فعلی کامل است، در گروه /setbackup بزن.")
        elif chat_id:
            try:
                sent_to_group = _send_backup_to_group(chat_id, data, fname)
            except Exception as e:
                _notify_admins(f"⚠️ ارسال بک‌آپ به گروه <code>{chat_id}</code> ناموفق بود:\n{html.escape(redact(e))}\nبک‌آپ به پیوی ادمین‌ها ارسال می‌شود.")
        if len(data) > MAX_RESTORE_FILE_BYTES:
            _notify_admins(f"⚠️ حجم بک‌آپ {len(data) // (1024 * 1024)} مگابایت است و از سقف بازیابی خودکار بیشتر شده.")
        delivered = sent_to_group
        if not sent_to_group:
            caption = f"🔄 بکآپ خودکار — {jalali_datetime_str(dt_str())}" + _sub_caption() + why
            for admin_id in ADMIN_IDS:
                try:
                    _upload_backup(admin_id, data, fname, caption)
                    delivered = True
                except Exception as e:
                    print(f"backup to admin error: {redact(e)}")
        if delivered:
            set_setting("last_backup_time", dt_str())
    except Exception as e:
        # قبلاً بی‌صدا رد می‌شد و معلوم نبود چرا بک‌آپ نمی‌آید
        print(f"backup error: {redact(repr(e))}")
        _notify_admins(f"❌ ساخت بک‌آپ ناموفق بود:\n<code>{html.escape(redact(repr(e))[:600])}</code>")

def send_auto_backup():
    # زمان تلاش را همان اول ثبت می‌کنیم تا در صورت خطا هر دقیقه تکرار نشود
    try: set_setting("last_backup_ts", str(int(time_module.time())))
    except Exception: pass
    if Workbook is None: return
    # هم‌زمان فقط یک بک‌آپ؛ درخواست‌های وسطِ کار با هم یک بک‌آپِ بعدی می‌شوند (جلوگیری از 429)
    if not _backup_lock.acquire(blocking=False):
        _backup_again.set()
        return
    try:
        while True:
            _backup_again.clear()
            _run_backup()
            if not _backup_again.is_set():
                break
            time_module.sleep(30)
    finally:
        _backup_lock.release()

# ---------- سرزنش شبانه ----------
_FA_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")
_FA_ORD = {1: "اولین", 2: "دومین", 3: "سومین", 4: "چهارمین", 5: "پنجمین",
           6: "ششمین", 7: "هفتمین", 8: "هشتمین", 9: "نهمین", 10: "دهمین"}

def _fa_num(n: int) -> str:
    return str(n).translate(_FA_DIGITS)

def _fa_ordinal(n: int) -> str:
    return _FA_ORD.get(n) or f"{_fa_num(n)}‌امین"

# {tag} = منشن کاربر | {ord} = «دومین» | {n} = تعداد روز (فارسی)
SCOLD_TIERS = {
    1: [
        '😒 {tag}، دیروز چه غلطی می\u200cکردی که یه گزارش ندادی؟',
        '🛋 {tag}، کاناپه خوش گذشت؟ درس که نخوندی.',
        '🤨 {tag}، دیروز گزارش صفر. خجالت نکشیدی؟',
        '📱 {tag}، اینستا رو تا ته رفتی، کتاب رو تا صفحه\u200cی چند؟',
        '🙄 {tag}، باز «از فردا»؟ جمع کن این مسخره\u200cبازی رو.',
        '🥱 {tag}، تنبل\u200cخان، دیروز کجا ولو بودی؟',
        '🫵 {tag}، آره با خودتم. دیروز رو پیچوندی.',
        '🤡 {tag}، برنامه ریختی که فقط قشنگ باشه؟',
        '😏 {tag}، استریکت ترکید. مبارکه، زحمت کشیدی.',
        '🦥 {tag}، تنبل درختی هم دیروز از تو فعال\u200cتر بود.',
        '🍿 {tag}، فیلمت تموم شد؟ حالا پاشو سر درست.',
        '🛏 {tag}، تختت ازت گزارش کامل داد، ما هنوز منتظریم.',
        '🐑 {tag}، گوسفند هم برنامه\u200cش از تو منظم\u200cتره.',
        '🥔 {tag}، دیروز رسماً سیب\u200cزمینی بودی.',
        '😑 {tag}، یه گزارش دادن هم زورت اومد، مفت\u200cخور؟',
        '🫏 {tag}، خر ما از کرگی دم نداشت، تو هم از دیروز درس.',
        '🛌 {tag}، پاشو لشِتو از رو تخت جمع کن.',
        '🤏 {tag}، انقدر هم حال نداشتی یه عدد بفرستی؟ عجب جونوری.',
        '🍉 {tag}، دیروز فقط تخمه شکستی، نه؟',
        '🙈 {tag}، فکر کردی ندیدیم؟ دیدیم، آبروت رفت.',
    ],
    2: [
        '😤 {tag}، <b>{ord} روزه</b> هیچی. داری با کی لج می\u200cکنی؟',
        '🤦 {tag}، خاک تو سرت، {n} روز پشت\u200cهم؟',
        '🙄 {tag}، {n} روزه می\u200cگی «بعداً». بعداً و کوفت، الان!',
        '📵 {tag}، اون ماسماسک رو بذار کنار، {n} روزه درس تعطیله.',
        '🤨 {tag}، {ord} روزه کتابا رو دکور کردی؟',
        '🫠 {tag}، {n} روزه ولویی. یه تکونی به خودت بده.',
        '😑 {tag}، دیروزش هیچ، پریروزشم هیچ. چه پشتکاری تو نخوندن!',
        '🐌 {tag}، حلزون تو این {n} روز ازت جلو زد.',
        '💸 {tag}، کتاب خریدی که خاک بخوره؟ {n} روزه بازش نکردی.',
        '🗿 {tag}، {ord} روزه عین مجسمه\u200cای. تکون بخور بابا.',
        '🤥 {tag}، «امشب حتماً می\u200cخونم» رو {n} بار به خودت دروغ گفتی.',
        '⏰ {tag}، آلارمو {n} روزه خفه می\u200cکنی. بسه دیگه، پاشو.',
        '🫏 {tag}، {n} روز! خرس تو خواب زمستونی از تو زرنگ\u200cتره.',
        '🤦 {tag}، ای بابا، تو دیگه چه موجود بی\u200cخیالی هستی؟',
        '🥔 {tag}، {ord} روزه سیب\u200cزمینی\u200cبازی درمیاری.',
        '😤 {tag}، زهرمار و «فردا می\u200cخونم». {n} روزه منتظر فرداتیم.',
        '🗑 {tag}، حیف اون ماژیکای رنگی که خریدی، جوگیر.',
        '🫠 {tag}، {n} روزه لش کردی. خجالت هم نمی\u200cکشی.',
        '🤡 {tag}، مرده\u200cشور اون برنامه\u200cریزی فضاییت رو ببرن.',
        '🐌 {tag}، جون بکن دیگه، {n} روز شد!',
    ],
    3: [
        '😠 {tag}، <b>{n} روز!</b> دیگه شورشو درآوردی.',
        '🤬 {tag}، خاک بر سر این برنامه\u200cریزیت. {n} روزه هیچی!',
        '🚨 {tag}، {n} روزه غیبت زده. رقیبات دارن کیف می\u200cکنن.',
        '😡 {tag}، جمع کن خودتو! {ord} روزه داری ول می\u200cچرخی.',
        '🤡 {tag}، با این وضع رتبه می\u200cخوای؟ شوخیت گرفته؟',
        '🪫 {tag}، «انگیزه ندارم» بهونه\u200cست. {n} روزه حتی امتحان نکردی.',
        '🧱 {tag}، {n} روزه گند زدی به برنامه. امروز یه ساعت، بی\u200cحرف.',
        '📉 {tag}، نمودارت با کله رفته تو زمین. خسته نباشی واقعاً.',
        '🙃 {tag}، ادعات گوش فلک رو کر کرده، گزارشت کو؟',
        '🗑 {tag}، اون برنامه\u200cی خوشگلت رو {n} روزه انداختی سطل آشغال.',
        '😒 {tag}، {ord} روزه فقط حرف مفت. عمل کن.',
        '🫵 {tag}، کسی جات درس نمی\u200cخونه. {n} روزه منتظر معجزه\u200cای؟',
        '💩 {tag}، {n} روزه ریدمان کردی تو برنامه\u200cت.',
        '🤬 {tag}، مرتیکه\u200cی درس\u200cگریز... ببخشید، عزیزِ درس\u200cگریز. {n} روز!',
        '🫏 {tag}، آخه الاغ هم دو بار تو یه چاله نمی\u200cره، تو {n} روزه توشی.',
        '🔪 {tag}، زدی زحمتای خودتو لت\u200cوپار کردی. دستت درد نکنه.',
        '🤮 {tag}، بوی گند تنبلیت تا سرور ربات اومد.',
        '😡 {tag}، کوفت و خستگی! از چی خسته\u200cای؟ از نخوندن؟',
        '🧠 {tag}، {n} روزه فقط بهونه تولید می\u200cکنی، کارخونه زدی؟',
        '🫵 {tag}، پررو، با {n} روز غیبت هنوز ادعای رتبه داری؟',
    ],
    6: [
        '💀 {tag}، <b>{n} روز</b> هیچی؟! رسماً زدی به سیم آخر تنبلی.',
        '🤬 {tag}، {n} روزه غیبت داری. خجالتم خوب چیزیه والا.',
        '😤 {tag}، این دیگه استراحت نیست، فرار از درسه. برگرد ببینم.',
        '🏳️ {tag}، به همین زودی وا دادی؟ {n} روز؟ جمع کن بابا.',
        '🤦 {tag}، {n} روزه کتابات فکر می\u200cکنن بی\u200cصاحاب شدن.',
        '🛋 {tag}، با کاناپه یکی شدی؟ {n} روزه! پاشو دیگه.',
        '😑 {tag}، بهونه\u200cهات ته کشید یا هنوز داری؟ {n} روز گذشته.',
        '🔥 {tag}، {n} روز رو آتیش زدی. امروزم می\u200cخوای بسوزونی، احمقانه\u200cست.',
        '🪞 {tag}، تو آینه نگاه کن و بگو «{n} روزه هیچ کاری نکردم». زشته نه؟',
        '🚪 {tag}، درِ درس رو {n} روزه کوبیدی و رفتی. برگرد، قهر بچه\u200cبازیه.',
        '📢 {tag}، کل گروه دیدن {n} روزه پیچوندی. آبروداری کن.',
        '⚰️ {tag}، استریکت مرد، خاکشم کردیم. یکی تازه بساز، تنبل.',
        '💩 {tag}، {n} روز! گند که چه عرض کنم، فاضلاب زدی به برنامه.',
        '🤬 {tag}، ای خاک دو عالم تو سر این پشتکارت.',
        '🫏 {tag}، {n} روزه یللی تللی. مگه ارث بابای کنکور رو طلب داری؟',
        '🐢 {tag}، لاک\u200cپشتا اومدن ازت عذرخواهی کنن که باهات مقایسه\u200cشون کردیم.',
        '😤 {tag}، مرده\u200cشور این «حس ندارم» گفتنت رو ببرن.',
        '🧟 {tag}، {n} روزه فقط می\u200cخوری و می\u200cخوابی و غر می\u200cزنی، انگل جزوه\u200cها.',
        '🚽 {tag}، برنامه\u200cتو {n} روزه کشیدی رو سیفون.',
        '🗿 {tag}، پررویی هم حدی داره. {n} روز و هنوز آنلاینی؟',
    ],
    99: [
        '🪦 {tag}، <b>{n} روز!</b> استریکت استخوناشم پوسیده.',
        '👻 {tag}، {n} روزه غیبی. روحتم گزارش نمی\u200cده؟',
        '🦖 {tag}، آخرین باری که درس خوندی دایناسورا زنده بودن. {n} روز!',
        '🏚 {tag}، {n} روزه ول کردی رفتی. این چه وضعشه؟',
        '😤 {tag}، {n} روز! دیگه فحشامم ته کشید. فقط برگرد.',
        '🥶 {tag}، {n} روزه مغزت رو گذاشتی تو فریزر؟ درش بیار.',
        '📚 {tag}، کتابات {n} روزه دارن وصیت\u200cنامه می\u200cنویسن.',
        '🧟 {tag}، {n} روزه عین زامبی می\u200cچرخی و اسمشو گذاشتی زندگی. بشین سر درس.',
        '🛰 {tag}، {n} روزه از مدار خارج شدی. برگرد زمین، گیج\u200cخان.',
        '🤝 {tag}، {n} روزه نیستی. اگه گیر واقعی داری به یکی بگو؛ اگه تنبلیه، پاشو خودتو جمع کن.',
        '💩 {tag}، <b>{n} روز!</b> ریدی، اونم اساسی.',
        '🪦 {tag}، فاتحه\u200cی برنامه\u200cت رو خوندیم. {n} روز گذشته، بی\u200cمعرفت.',
        '🫏 {tag}، {n} روزه رفتی علافی، یه خبرم نمی\u200cدی، نامرد؟',
        '🤬 {tag}، دیگه فحش آبدار کم آوردیم. {n} روز آخه؟!',
        '🏴\u200d☠️ {tag}، {n} روزه زدی به چاک. فراری از درس، تحت تعقیبی.',
        '🥔 {tag}، {n} روز! سیب\u200cزمینی بودی جوونه زده بودی تا حالا.',
        '🛻 {tag}، {n} روزه دنده\u200cعقب می\u200cری. بزن جلو دیگه، مشنگ.',
    ],
}

SCOLD_QUOTES = [
    'آرزو کردن مفته، درس خوندن نه.',
    'کنکور دلش به حال بهونه\u200cهات نمی\u200cسوزه.',
    'منتظر حسش نباش؛ نمیاد. بشین بخون.',
    '«از شنبه» اسم مستعار «هیچ\u200cوقت»ـه.',
    'رقیبت الان داره می\u200cخونه، تو داری اینو می\u200cخونی.',
    'نیم ساعت خوندن از سه ساعت غر زدن بهتره.',
    'برنامه\u200cی قشنگِ اجرانشده فقط نقاشیه.',
    'گوشی رو بذار کنار؛ دنیا بدون تو هم می\u200cچرخه.',
    'تنبلی امروز، بدهی فرداست؛ با بهره.',
    'کسی که جات امتحان نمی\u200cده، پس جات هم تصمیم نگیر که ولش کنی.',
    'حرف رو همه می\u200cزنن؛ گزارش رو نشون بده.',
    'یه صفحه بخونی، از صفرِ باافتخار بهتره.',
    'خستگیِ کارِ نکرده دیگه نوبره.',
    'کتاب با نگاه کردن تو سرت نمیره، جیگر.',
    'استعداد هم داشته باشی، با لش کردن به جایی نمی\u200cرسی.',
    'ادعا کم، تست بیشتر.',
    'اون گوشی صاحاب\u200cمرده رو بذار یه اتاق دیگه.',
    'تخت دانشگاه نمی\u200cده، پاشو.',
    'هرکی گفت «شب امتحان می\u200cرسونم»، نرسوند.',
    'غر زدن واحد درسی نیست.',
]

SCOLD_TIERS_POLITE = {
    1: [
        "🥺 {tag} جان، دیروز گزارشت رو ندادی… دلم گرفته! ولی هنوز دیر نیست، برگرد 💛",
        "😏 {tag} عزیز، <b>یه روز</b> از استریکت پرید! امروز جبران کن 🔥",
        "🫣 {tag}! نکنه دیروز یادت رفت گزارش بدی؟ اشکال نداره، فقط تکرارش نکن 😉",
        "📖 {tag} جان، کتاب‌هات دلشون برات تنگ شده! یه گزارش بده تا خوشحال شن 🥹",
        "☕️ {tag}، یه قهوه بخور، یه کتاب باز کن و گزارش دیروز رو جبران کن ✨",
        "🌅 {tag} جان، دیروز تموم شد ولی امروز هنوز تازه‌ست! یه شروع دوباره بده، من بهت ایمان دارم 💪",
        "🕵️ {tag}، ما دیروز دنبال گزارشت گشتیم و پیداش نکردیم! بگو کجا قایمش کردی؟ 😅",
        "🎒 {tag} عزیز، یه روز استراحت حق‌ته، ولی قرار نیست عادت بشه! امروز با انرژی برگرد 🚀",
        "🌱 {tag}، استریک مثل یه نهاله؛ یه روز آب ندی کم‌جون می‌شه. امروز آبیاریش کن 💧",
        "🍃 {tag} جان، هیچ‌کس کامل نیست! ولی اونی که بعد از یه افتادن بلند می‌شه، برنده‌ست. بلند شو 🏆",
        "⏳ {tag}، یه روز از دستت رفت. وقت برنمی‌گرده، ولی همین الان هنوز می‌تونی بسازیش 🕰",
        "🌤 {tag}، یه روز نیومدی و جات تو لیست خالی موند! امروز جاتو پر کن، قول بده 🤞",
        "📝 {tag} جان، دفتر گزارش دیروز سفید موند… امروز یه چیزی توش بنویس، هرچی که شده ✍️",
        "🐢 {tag}، حتی لاک‌پشت هم هر روز یه قدم برمی‌داره! تو هم یه گزارش کوچیک بده 🐢",
        "🍀 {tag} عزیز، اگه دیروز نشد، امروز بهترین فرصته! بیا شروع کنیم 🌟",
        "🎬 {tag}، قسمت دیروز داستان مطالعه‌ت پخش نشد! امروز قسمت جدید رو بذار 🍿",
        "🧩 {tag} جان، یه تکه از پازل استریکت گم شده! گزارش امروز کاملش می‌کنه 🧠",
        "📬 {tag}، صندوق گزارش‌ها دیروز خالی بود و ما چشم‌به‌راه موندیم! امروز پرش کن 💌",
        "🥱 {tag} جان، دیروز تنبلی غلبه کرد؟ اشکال نداره؛ امروز نوبت توئه که ببری 😎",
        "⚡️ {tag}، فقط یه روز عقب افتادی؛ با یه جلسه‌ی خوب جبرانش می‌کنی! بزن بریم 💥",
        "🌻 {tag} عزیز، گروه بدون گزارش تو یه کم کم‌رنگ‌تره! برگرد و رنگ بده 🎨",
    ],
    2: [
        "😤 {tag}، امروز <b>{ord} روزیه</b> که پشت‌هم درس نمی‌خونی! داری کجا می‌ری؟",
        "🙄 {tag} عزیز، <b>{ord} روزه</b> پشت‌سر هم گزارش ندادی! استریکت داره از دستت می‌ره…",
        "😮‍💨 {tag} جان! {ord} روزه که خبری ازت نیست. بگو خوبی؟ بیا یه گزارش بده 📚",
        "🕰 {tag}، <b>{ord} روز</b> پشت‌هم! عادت بدی داره شکل می‌گیره‌ها، جلوشو بگیر 💪",
        "🧐 {tag}، دو روزه یه صندلی تو کتابخونه‌ی ذهن‌مون خالیه… حدس بزن مال کیه؟ 😏",
        "📉 {tag}، منحنی مطالعه‌ت <b>{ord} روزه</b> داره سقوط می‌کنه! بیا بالاش بیار 📈",
        "🥲 {tag} عزیز، گفته بودی «از فردا جدی»؛ فردا شد دو بار! امروز واقعاً همون فردا باشه 😄",
        "💭 {tag}، {ord} روز بدون مطالعه؛ هنوز ضرر کوچیکه ولی داره بزرگ می‌شه. همین الان متوقفش کن 🛑",
        "📱 {tag} جان، گوشی دستته ولی گزارشی ثبت نمی‌شه! {n} روزه این داستان تکراریه… بذارش کنار 😤",
        "🌧 {tag}، {ord} روزه که آسمون درس‌هات ابریه! یه ساعت بنشین پای کتاب تا آفتابی شه ☀️",
        "🫤 {tag}، {ord} روزه که من اسمتو تو لیست غایب‌ها می‌خونم! بیا یه بار خوشحالم کن 😭",
        "⏰ {tag}، آلارم مطالعه {ord} روزه زنگ می‌خوره و تو خاموشش می‌کنی! امروز بیدار شو 📚",
        "🥀 {tag} جان، استریکتت داره پژمرده می‌شه… {ord} روزه آب ندادی بهش! یه گزارش، یه قطره آب 💧",
        "🎢 {tag}، دو روز پشت‌هم؟ هنوز می‌شه برگشت! قبل از اینکه سه تا بشه جبران کن 🛟",
        "🤨 {tag}، {ord} روزه که کتاب‌ها رو فقط نگاه می‌کنی! یه بار هم بازشون کن 📖",
        "🐌 {tag} عزیز، سرعتت کم شده! {n} روزه جلو نرفتی. یه گزارش، یه قدم 🚶",
        "📵 {tag}، {n} روزه گزارشی نیست! هرچی که حواستو پرت کرده، امروز بذارش کنار 🔕",
        "🧠 {tag} جان، مغزت دو روزه مرخصیه! بیدارش کن، امتحان منتظر نمی‌مونه 😴",
        "🍂 {tag}، {ord} روز خاموشی… برگ‌ها دارن می‌ریزن، ولی استریکت هنوز می‌تونه دوباره سبز شه 🌳",
        "🙃 {tag}، {n} روزه می‌گی «بعداً»! بعداً همون امروزه، بیا ثبتش کن ✅",
    ],
    3: [
        "😠 {tag}!! <b>{ord} روزه</b> پشت‌هم گزارش نمیدی! دیگه دارم جدی قهر می‌کنم!",
        "🚨 {tag}، {n} روزه ناپدید شدی! کنکور منتظر کسی نمی‌مونه 😤",
        "💢 {tag} عزیز، <b>{ord} روز</b> پشت‌سرهم! بسه دیگه، برگرد سر درست!",
        "🥶 {tag}، {n} روزه که دفترت خاک می‌خوره! یه گزارش بده خاکش رو بگیر 📕",
        "⚠️ {tag}، <b>{n} روز</b> پشت‌هم! این دیگه تصادفی نیست، این یه الگوئه. بشکنش! 🔨",
        "🧱 {tag}، هر روز غیبت یه آجره که بین تو و هدفت دیوار می‌سازه! {n} تا آجر چیدی، بسه 🧗",
        "🔔 {tag}، زنگ خطر! <b>{ord} روزه</b> که ردی از مطالعه‌ت نیست. ما هنوز بهت امیدواریم 🤝",
        "😒 {tag} جان، {n} روزه فقط قول می‌دی! حرف کافیه؛ یه گزارش واقعی بده 📝",
        "🏃 {tag}، دیگران دارن می‌دون و تو {n} روزه ایستادی! بیا برسیم بهشون، هنوز می‌شه 🔥",
        "🪫 {tag}، باتری انگیزه‌ت {n} روزه خالیه؟ شارژش یه گزارش کوچیکه، فقط همین! 🔌",
        "🚧 {tag}، {n} روزه مسیر مطالعه‌ت بسته‌ست! تعمیرش فقط یه گزارش وقت می‌خواد 🔧",
        "📆 {tag} جان، {n} خونه‌ی تقویم‌ت خالی موند! با گزارش امروز جلوی خالی شدن بقیه رو بگیر 🗓",
        "😮 {tag}، باورم نمی‌شه <b>{ord} روزه</b> گزارش ندادی! تو که اینجوری نبودی، چی شده؟ 🤔",
        "🥺 {tag} عزیز، اگه مشکلی پیش اومده بگو؛ ولی اگه فقط تنبلیه، {n} روز بسه! 💬",
        "🏔 {tag}، قله‌ها با {n} روز استراحت فتح نمی‌شن! از همین امروز دوباره بالا رفتن رو شروع کن ⛏",
        "🎭 {tag}، {n} روزه داری نقش «بعداً می‌خونم» رو بازی می‌کنی! پرده رو بنداز، واقعی شو 🎬",
        "🧯 {tag}، آتیش انگیزه‌ت داره خاموش می‌شه! {n} روزه هیزم نذاشتی. یه گزارش بنداز توش 🔥",
        "⚖️ {tag}، {n} روز غیبت یه طرف ترازو و رویاهات یه طرف دیگه! کدوم سنگین‌تره؟ 🤍",
        "🕳 {tag} جان، هرچی بیشتر دور بمونی، برگشتن سخت‌تر می‌شه! {ord} روز گذشت، دیگه بسه 🔁",
        "📞 {tag}، {n} روزه تماس‌های مطالعه بی‌جواب می‌مونن! یه گزارش بده، جواب بده 📱",
    ],
    6: [
        "😡 {tag}!!! <b>{n} روز</b> پشت‌هم گزارش ندادی! این دیگه شوخی نیست، برگرد!",
        "💔 {tag}، {n} روزه که قهرم باهات… یه گزارش بده تا آشتی کنیم 🕊",
        "⛔️ {tag}، <b>{ord} روز</b> پشت‌سرهم بدون مطالعه؟! محرومیت پشت دره‌ها!",
        "🔥 {tag}، {n} روزه داری وقت‌ت رو می‌سوزونی! همین امروز دوباره شروع کن 💥",
        "🌪 {tag}، <b>{n} روزه</b> که ذهنت از درس فاصله گرفته؛ هرچی دیرتر برگردی، برگشتن سخت‌تره. امروز شروع کن!",
        "🕯 {tag} عزیز، اون آدمی که تو سرت می‌خوای باشی داره منتظره… و {n} روزه که تو نیومدی سراغش. بیا 🙏",
        "📜 {tag}، آینده‌ی تو با کارهای کوچیک هر روز ساخته می‌شه؛ و تو {n} روزه هیچ آجری نذاشتی! 🧱",
        "😔 {tag}، همه‌ی گروه می‌دونن <b>{n} روزه</b> غیبت داری، و همه ازت انتظار دارن برگردی. ناامیدمون نکن 💛",
        "🎯 {tag}، هدف‌هات هنوز سر جاشونن، فقط {n} روزه که ازشون دور شدی! یه قدم کوچیک بردار 👣",
        "🛑 {tag}، {n} روز کافیه! بیا خودت رو غافلگیر کن: امروز بدون بهانه، فقط یه گزارش 💪",
        "🌑 {tag}، <b>{n} روزه</b> که چراغ مطالعه‌ت خاموشه… دوباره روشنش کن، هنوز برقش وصله 💡",
        "🧳 {tag} عزیز، انگار {n} روزه سفر رفتی! برگرد خونه، میز درس منتظره 🏠",
        "😞 {tag}، دلم می‌خواد ناراحت نباشم ولی {n} روزه ازت گزارشی نیست… کمکم کن 🤝",
        "📚 {tag}، هر روز غیبت یه فصل عقب افتادنه! {n} فصل جاموندی، بیا جبران کنیم 💪",
        "🏁 {tag}، مسابقه تموم نشده! {n} روز عقبی ولی هنوز می‌شه برسی، فقط باید بدوی 🏃",
        "🌊 {tag} جان، موج بی‌حوصلگی {n} روزه تو رو برده؛ ولی شناگرای قوی برمی‌گردن ساحل! 🏖",
        "🪞 {tag}، یه لحظه تو آینه نگاه کن! اون آدم {n} روزه داره از رویاهاش فرار می‌کنه… اجازه نده 🙌",
        "🔗 {tag}، زنجیره‌ی استریکت {n} روزه پاره‌ست، ولی می‌شه از اول بافتش! امروز اولین حلقه 🧵",
        "⌛️ {tag}، {n} روز رفت و برنمی‌گرده؛ ولی امروز هنوز مال توئه! از دستش نده 🔑",
        "📣 {tag}، <b>{ord} روزه</b> که همه سراغتو می‌گیرن! لطفاً ظاهر شو، قول می‌دم سرزنش نکنم (زیاد) 😅",
    ],
    99: [
        "🆘 {tag}!!! <b>{n} روزه</b> هیچ خبری ازت نیست! زنده‌ای؟ یه گزارش بده نگران نشیم!",
        "🪦 {tag}، استریکتت <b>{n} روزه</b> مرده! بیا با هم زنده‌ش کنیم، از امروز 🌱",
        "📢 {tag}، {n} روز پشت‌هم! همه‌ی گروه منتظرته… برگرد 🥺",
        "🚑 {tag}، {n} روزه بدون مطالعه‌ای! اورژانسیه، یه گزارش بده زودتر!",
        "🏚 {tag}، {n} روزه خونه‌ی درس‌هات خالیه و ما هنوز چراغش رو روشن نگه داشتیم! برگرد 🕯",
        "🌌 {tag}، <b>{n} روز</b> سکوت… ما نمی‌خوایم سرزنشت کنیم، فقط دلمون برات تنگ شده. بیا از همین امروز دوباره شروع کنیم 🤍",
        "🧭 {tag}، {n} روزه مسیرت رو گم کردی؛ اما راه برگشت همیشه فقط یه گزارشه! یه قدم، همین 👣",
        "⛈ {tag}، {n} روزه که طوفان بی‌انگیزگی بردتت… ولی هر طوفانی تموم می‌شه. امروز بایست و دوباره شروع کن 🌤",
        "📕 {tag}، کتاب‌هات {n} روزه روی میزن و هیچ‌کس بازشون نکرده! هنوز دیر نیست، فقط یه صفحه 📖",
        "🔔 {tag}، این آخرین یادآوریه… نه برای ترسوندن، برای دوست‌داشتن! {n} روزه منتظریم، برگرد 💌",
        "🏜 {tag}، {n} روزه که اینجا ازت خبری نیست… کویر شده! یه گزارش بده تا بارون بیاد 🌧",
        "🛰 {tag}، {n} روزه ارتباطمون قطعه! سیگنالی بفرست، حتی یه گزارش کوتاه 📡",
        "🗝 {tag}، <b>{n} روز</b> گذشته ولی کلید برگشت هنوز دستته! فقط یه گزارش، همین 🚪",
        "🌠 {tag}، هر ستاره‌ای یه بار خاموش می‌شه ولی دوباره می‌درخشه! {n} روزه تاریکی، وقتشه بدرخشی ✨",
        "🕊 {tag} عزیز، هیچ قضاوتی در کار نیست! {n} روزه چشم‌به‌راهیم، فقط برگرد و دوباره شروع کن 🤗",
        "🧨 {tag}، {n} روز! این رکورد خوبی نیست… بیا رکورد جدیدی بزنیم: یه هفته گزارش پشت‌هم 🏅",
        "📖 {tag}، فصل جدیدی از داستانت می‌تونه امروز شروع بشه! {n} روزه صفحه‌ی بعدی منتظره ✍️",
        "💤 {tag}، {n} روزه خوابیدی! وقتشه از خواب بیدار شی؛ امتحان‌ها خواب نمی‌شن ⏰",
        "🤲 {tag}، فقط یه گزارش از تو می‌خوایم، نه بیشتر! {n} روزه صبر کردیم، لطفاً 🥹",
        "🌄 {tag}، شب‌های {n} روزه‌ی غیبتت تموم می‌شه… به شرطی که امروز یه گزارش طلوع کنه 🌅",
    ],
}

SCOLD_QUOTES_POLITE = [
    "پیروزی مال کسیه که یک روز بیشتر از بقیه ادامه بده.",
    "انگیزه می‌ره و میاد؛ عادت می‌مونه.",
    "هر صفحه‌ای که امروز می‌خونی، یه نگرانیِ فردا رو کم می‌کنه.",
    "کوه رو قدم‌به‌قدم می‌شه رفت، نه با پریدن.",
    "کار امروز رو به فردا نسپار؛ فردا خودش کلی کار داره.",
    "هیچ‌وقت برای شروع دوباره دیر نیست، فقط هر روز کمی سخته‌تر می‌شه.",
    "موفقیت مجموعه‌ی تلاش‌های کوچیکیه که هر روز تکرار می‌شن.",
    "آدم‌های بزرگ هم روزهای بد دارن، ولی بعدش برمی‌گردن سر کار.",
    "خودت رو برای کسی که یک سال دیگه می‌خوای باشی، بساز.",
    "یه ساعت امروز، یه عمر آرامش فردا.",
    "افتادن شکست نیست؛ ایستادن روی زمین شکسته.",
    "تو از اونی که فکر می‌کنی قوی‌تری، فقط باید شروع کنی.",
    "قدم اول سخت‌ترینه؛ از قدم دوم به بعد فقط ادامه دادنه.",
    "کسی که امروز خسته‌ست، فردا به خودش افتخار می‌کنه.",
    "نظم، پلی بین هدف و رسیدنه.",
    "دیر شروع کردن بهتر از هیچ‌وقت شروع نکردنه.",
    "رویاها بدون برنامه فقط آرزو هستن.",
    "هر روز یه فرصت تازه‌ست، دست‌کمش نگیر.",
    "کم بخون ولی هر روز؛ این از زیاد خوندنِ گاه‌به‌گاه ارزشمندتره.",
    "آینده‌ات رو امروز با دست‌های خودت می‌سازی.",
    "ثبات از استعداد مهم‌تره.",
    "تنبلی امروز، بدهی فرداست؛ با بهره.",
    "بهترین زمان برای شروع همین الانه.",
    "کسی که امروز عقب بیفته، فردا باید دو برابر بدوه.",
    "ارزش یه استریک تو روزهایی معلوم می‌شه که دلت نمی‌خواد ادامه بدی.",
    "نیازی به عالی بودن نیست؛ فقط به حاضر بودن نیاز داری.",
    "هر روز یه رأیه به نسخه‌ای از خودت که می‌خوای بشی.",
    "پشتکار، رازِ بی‌سر و صدای همه‌ی موفقیت‌هاست.",
    "کوچیک شروع کن، ولی شروع کن.",
    "یه صفحه بهتر از هیچه.",
]

# لحن سرزنش هر گروه
SCOLD_TONES = {"polite": "😇 باادب", "rude": "😈 بی‌ادب"}

def group_tone(chat_id: int) -> str:
    row = get_study_group(chat_id)
    tone = row["scold_tone"] if row else ""
    return tone if tone in SCOLD_TONES else "polite"

def set_group_tone(chat_id: int, tone: str):
    if tone in SCOLD_TONES:
        db_exec("UPDATE study_groups SET scold_tone=? WHERE chat_id=?", (tone, chat_id))

# ---------- لحن شخصی: قفل ادمین > انتخاب خود کاربر > لحن گروه ----------
DEFAULT_RUDE_AFTER_DAYS = 2
RUDE_DAY_CHOICES = (1, 2, 3, 5, 7, 14)

def rude_after_days() -> int:
    try:
        return max(1, int(get_setting("rude_after_days", str(DEFAULT_RUDE_AFTER_DAYS))))
    except ValueError:
        return DEFAULT_RUDE_AFTER_DAYS

def locked_tone(uid: int) -> str:
    tone = get_setting(f"tone_lock:{uid}", "")
    return tone if tone in SCOLD_TONES else ""

def chosen_tone(uid: int) -> str:
    tone = get_setting(f"tone_user:{uid}", "")
    return tone if tone in SCOLD_TONES else ""

def set_personal_tone(uid: int, tone: str, by_admin: bool = False) -> bool:
    """tone='' یعنی برداشتن. کاربر وقتی ادمین قفل کرده نمی‌تواند چیزی را عوض کند."""
    if tone and tone not in SCOLD_TONES:
        return False
    if not by_admin and locked_tone(uid):
        return False
    set_setting(f"tone_{'lock' if by_admin else 'user'}:{uid}", tone)
    return True

def base_tone(uid: int, chat_id: Optional[int] = None) -> str:
    if chat_id is None:
        chat_id = user_main_group_id(uid)
    return locked_tone(uid) or chosen_tone(uid) or (group_tone(chat_id) if chat_id is not None else "polite")

def idle_days(uid: int, ref: date) -> int:
    """چند روزِ کامل تا پایان ref بدون مطالعه و تست گذشته (فعال در همان روز = ۰)."""
    upto = today().isoformat()
    days = []
    for sql in ("SELECT MAX(report_date) AS d FROM reports WHERE user_id=? AND report_date<=? "
                "AND (study_hours>0 OR tests_count>0 OR pages_count>0)",
                "SELECT MAX(substr(created_at,1,10)) AS d FROM test_records WHERE user_id=? "
                "AND substr(created_at,1,10)<=?"):
        row = db_exec(sql, (uid, upto), fetchone=True)
        if row and row["d"]:
            days.append(str(row["d"])[:10])
    try:
        if days:
            return max(0, (ref - date.fromisoformat(max(days))).days)
        row = db_exec("SELECT created_at FROM users WHERE user_id=?", (uid,), fetchone=True)
        if row and row["created_at"]:
            return max(0, (ref - date.fromisoformat(str(row["created_at"])[:10])).days + 1)
    except ValueError:
        pass
    return 0

def effective_tone(uid: int, idle: int, chat_id: Optional[int] = None) -> str:
    """بی‌ادبی فقط برای کسی که حداقل rude_after_days روز فعالیتی نداشته."""
    tone = base_tone(uid, chat_id)
    return "polite" if tone == "rude" and idle < rude_after_days() else tone

def my_tone_view(uid: int):
    head = "🎭 <b>لحن ربات با تو</b>\n\n"
    note = (f"\n\n<i>حتی در حالت بی‌ادب، فحش فقط وقتی می‌شنوی که {_fa_num(rude_after_days())} روز یا بیشتر "
            "درس و تستی ثبت نکرده باشی.</i>")
    if locked_tone(uid):
        return head + f"🔒 ادمین لحن تو را «{SCOLD_TONES[locked_tone(uid)]}» گذاشته و قابل تغییر نیست." + note, None
    mine = chosen_tone(uid)
    kb = types.InlineKeyboardMarkup()
    for key, label in (("polite", "😇 باادب"), ("rude", "😈 بی‌ادب (با فحش)"), ("", "👥 مثل گروهم")):
        kb.row(types.InlineKeyboardButton(("✅ " if key == mine else "") + label,
                                          callback_data=f"utone:me:{key or 'free'}"))
    return head + f"الان: <b>{SCOLD_TONES[base_tone(uid)]}</b>" + note, kb

def user_tone_admin_view(uid: int):
    lock = locked_tone(uid)
    now_text = (f"🔒 قفل روی {SCOLD_TONES[lock]}" if lock else
                f"🔓 آزاد (الان {SCOLD_TONES[base_tone(uid)]})")
    kb = types.InlineKeyboardMarkup()
    for key, label in (("polite", "🔒 قفل باادب"), ("rude", "🔒 قفل بی‌ادب"), ("", "🔓 آزاد (انتخاب با کاربر)")):
        kb.row(types.InlineKeyboardButton(("✅ " if key == lock else "") + label,
                                          callback_data=f"utone:a:{uid}:{key or 'free'}"))
    return (f"🎭 <b>لحن کاربر</b> <code>{uid}</code>\n\n{now_text}\n"
            f"😴 بی‌فعالیت: {_fa_num(idle_days(uid, today() - timedelta(days=1)))} روز"), kb

def tone_view(chat_id: int = None):
    """(متن، کیبورد). بدون chat_id همه‌ی گروه‌ها (در پیوی)، با آن فقط همان گروه."""
    groups = [g for g in get_study_groups() if chat_id is None or int(g["chat_id"]) == chat_id]
    if not groups and chat_id is not None:
        return "❌ هنوز گروه مطالعاتی ثبت نشده. در گروه موردنظر /addgroup را بزن.", None
    kb = types.InlineKeyboardMarkup()
    lines = ["🎭 <b>لحن سرزنش شبانه</b>\n"]
    scope = "a" if chat_id is None else "g"
    for g in groups:
        cid = int(g["chat_id"])
        now = group_tone(cid)
        title = study_group_title(cid)
        lines.append(f"• {html.escape(title, quote=False)}: <b>{SCOLD_TONES[now]}</b>")
        if chat_id is None:
            kb.row(types.InlineKeyboardButton(f"👥 {title[:40]}", callback_data="noop"))
        kb.row(*[types.InlineKeyboardButton(("✅ " if key == now else "") + label,
                                            callback_data=f"tone:{scope}:{cid}:{key}")
                 for key, label in SCOLD_TONES.items()])
    if chat_id is None:
        limit = rude_after_days()
        lines.append(f"\n⏳ بی‌ادبی فقط بعد از <b>{_fa_num(limit)} روز</b> بی‌فعالیتی (دکمه‌های پایین)."
                     "\n👤 لحن یک نفر: «🔎 جستجوی کاربر» ← «🎭 لحن».")
        kb.row(*[types.InlineKeyboardButton(("✅ " if n == limit else "") + _fa_num(n), callback_data=f"tone:d:{n}")
                 for n in RUDE_DAY_CHOICES])
    return "\n".join(lines), kb

def _scold_tier(streak: int) -> int:
    if streak <= 3:
        return max(1, streak)
    if streak <= 6:
        return 6
    return 99

def _streak_bar(streak: int) -> str:
    k = min(streak, 7)
    bar = "🟥" * k + "⬜️" * (7 - k)
    return bar + (" 🚨" if streak >= 7 else "")

def _missed_streak(uid: int, created_at: str, report_date: str) -> int:
    """تعداد روزهای پشت‌هم بدون گزارش تا report_date (حداقل ۱)."""
    row = db_exec("SELECT MAX(report_date) AS d FROM reports WHERE user_id=? AND report_date<=?",
                  (uid, report_date), fetchone=True)
    try:
        rd = date.fromisoformat(report_date)
        if row and row["d"]:
            return max(1, (rd - date.fromisoformat(str(row["d"])[:10])).days)
        created = str(created_at or "")[:10]
        if created:
            return max(1, (rd - date.fromisoformat(created)).days + 1)
    except Exception:
        pass
    return 1

def _scold_targets(report_date: str) -> list:
    """لیست (کاربر، تعداد روز پشت‌هم) برای کسانی که برای report_date گزارش نداده‌اند."""
    rows = db_exec(
        """
        SELECT u.user_id, u.first_name, u.username, u.created_at, u.role, u.grace_until
        FROM users u
        LEFT JOIN reports r ON u.user_id = r.user_id AND r.report_date = ?
        WHERE r.user_id IS NULL
          AND (u.is_banned = 0 OR u.is_banned IS NULL)
          AND (u.role = 'student' OR u.role IS NULL OR u.role = '')
        ORDER BY u.user_id ASC
        """,
        (report_date,), fetchall=True,
    ) or []
    result = []
    for u in rows:
        uid = int(u["user_id"])
        if uid in ADMIN_IDS or not is_allowed(uid):   # ادمین کمکی هم درس می‌خواند
            continue
        grace = str(u["grace_until"] or "")[:10]
        if grace and report_date <= grace:
            continue
        created = str(u["created_at"] or "")[:10]
        if created and created > report_date:
            continue
        result.append((u, _missed_streak(uid, u["created_at"], report_date)))
    return result

def _load_scold_state() -> dict:
    try:
        d = json.loads(get_setting("scold_used", "") or "{}")
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}

def _save_scold_state(state: dict):
    try:
        set_setting("scold_used", json.dumps(state, ensure_ascii=False))
    except Exception:
        pass

def _pick_unused(state: dict, key: str, size: int) -> int:
    """یک ایندکس انتخاب می‌کند که تا کامل شدن یک دور (حتی بین شب‌های مختلف) تکرار نشود."""
    used = [i for i in state.get(key, []) if isinstance(i, int) and 0 <= i < size]
    free = [i for i in range(size) if i not in used]
    if not free:
        # دور جدید؛ آخرین مورد دور قبل را کنار می‌گذاریم تا پشت‌سرهم تکرار نشود
        last = used[-1] if used else None
        used = []
        free = [i for i in range(size) if i != last] or list(range(size))
    idx = random.choice(free)
    used.append(idx)
    state[key] = used
    return idx

def _build_scold_block(uid: int, name: str, streak: int, state: dict, tone: str = "polite") -> str:
    tier = _scold_tier(streak)
    rude = tone == "rude"
    pool = (SCOLD_TIERS if rude else SCOLD_TIERS_POLITE)[tier]
    quotes = SCOLD_QUOTES if rude else SCOLD_QUOTES_POLITE
    tpl = pool[_pick_unused(state, f"{tone}_t{tier}", len(pool))]
    quote = quotes[_pick_unused(state, f"{tone}_q", len(quotes))]
    line = tpl.format(tag=user_link(uid, name), ord=_fa_ordinal(streak), n=_fa_num(streak))
    footer = f"{_streak_bar(streak)}  <i>{_fa_num(streak)} روز پشت‌هم</i>"
    return f"<blockquote>{line}\n\n💭 <i>{quote}</i>\n\n{footer}</blockquote>"

def _chunk_blocks(header: str, blocks: list, footer: str = "", limit: int = 3600) -> list:
    chunks, cur, size = [], [], len(header)
    for b in blocks:
        extra = len(b) + 2
        if cur and size + extra > limit:
            chunks.append(header + "\n\n" + "\n\n".join(cur))
            cur, size = [], len(header)
        cur.append(b)
        size += extra
    if cur:
        chunks.append(header + "\n\n" + "\n\n".join(cur))
    if chunks and footer:
        chunks[-1] += "\n\n" + footer
    return chunks

def _send_with_retry(chat_id: int, text: str, silent: bool = True) -> bool:
    for _ in range(3):
        try:
            bot.send_message(chat_id, text, parse_mode="HTML", disable_notification=silent, disable_web_page_preview=True)
            return True
        except Exception as e:
            retry_after = None
            try:
                retry_after = int(((getattr(e, "result_json", None) or {}).get("parameters") or {}).get("retry_after"))
            except Exception:
                pass
            if not retry_after:
                return False
            time_module.sleep(min(retry_after + 1, 30))
    return False

def send_nightly_scold():
    # بعد از نیمه‌شب اجرا می‌شود؛ پس گزارش «دیروز» بررسی می‌شود
    report_date = (today() - timedelta(days=1)).isoformat()
    groups = get_study_groups()
    if not groups: return
    all_targets = _scold_targets(report_date)
    if not all_targets: return
    try:
        jdate = to_jalali_str(report_date)
    except Exception:
        jdate = report_date
    state = _load_scold_state()
    for group in groups:
        chat_id = int(group["chat_id"])
        members = study_group_primary_member_ids(chat_id)
        # فقط کسانی که «گروه اصلی»‌شان همین گروه است سرزنش می‌شوند (عضو چند گروه فقط یک‌جا)
        targets = [t for t in all_targets if int(t[0]["user_id"]) in members]
        if not targets:
            continue
        targets.sort(key=lambda t: -t[1])  # بیشترین غیبت اول
        lists = {"polite": [], "rude": []}
        for u, streak in targets:
            uid = int(u["user_id"])
            name = (u["first_name"] or u["username"] or f"User{uid}").strip()
            idle = idle_days(uid, today() - timedelta(days=1))
            tone = effective_tone(uid, idle, chat_id)
            if tone == "rude":
                streak = min(streak, idle)
            lists[tone].append(_build_scold_block(uid, name, streak, state, tone))
        for tone, blocks in lists.items():
            if not blocks:
                continue
            title = random.choice(RUDE_SCOLD_HEADERS) if tone == "rude" else "🌙 <b>پیام شبانه ربات</b> 🌙"
            header = (f"{title}\n"
                      f"👥 {html.escape(study_group_title(chat_id), quote=False)}\n"
                      f"📅 گزارش‌نزده‌های دیروز ({jdate}) — <b>{_fa_num(len(blocks))}</b> نفر")
            footer = (f"✍️ <i>{random.choice(RUDE_SCOLD_FOOTERS)}</i>" if tone == "rude"
                      else "✍️ <i>همین الان گزارش بده تا استریکتت زنده بمونه!</i>")
            for chunk in _chunk_blocks(header, blocks, footer):
                _send_with_retry(chat_id, chunk)
                time_module.sleep(1)
    _save_scold_state(state)

# ---------- گزارش‌کار شبانه در گروه ----------
# ---------- لحن بی‌ادب در بقیه‌ی پیام‌ها ----------
RUDE_SCOLD_HEADERS = [
    "🤬 <b>ساعت فحش‌خوری رسید</b>", "🚨 <b>لیست علافای دیشب</b>", "🤡 <b>سیرک شبانه‌ی درس‌نخونا</b>",
    "💀 <b>قبرستون استریک‌ها</b>", "🥔 <b>جشنواره‌ی سیب‌زمینی‌ها</b>", "📢 <b>آبروریزی امشب شروع شد</b>",
]
RUDE_SCOLD_FOOTERS = [
    "غر نزن، گزارش بده. امروزم بپیچونی فرداشب دوباره همین‌جایی.",
    "حالا هی پیامو نگاه کن. پاشو برو سر درست دیگه!",
    "فرداشب اسمتو این‌جا ببینم، خودت می‌دونی.",
    "آبروت که رفت، حداقل استریکتو نجات بده.",
    "بهونه‌هاتو جمع کن بریز دور، کتابو باز کن.",
]
RUDE_EMPTY_REPORTS = [
    "💩 امروز <b>هیچ‌کس</b> گزارش نداده. گروه درسیه یا خوابگاه علافا؟",
    "🦗 صدای جیرجیرک میاد. یه نفرم درس نخونده؟ خاک تو سر همه‌تون.",
    "🥔 صفر گزارش. کل گروه سیب‌زمینی شده.",
]
RUDE_REPORT_HEADERS = [
    "🧾 <b>ببینیم امروز کی آدم بود</b>", "📊 <b>کارنامه‌ی امشب، گریه ممنوع</b>",
    "👀 <b>کیا خوندن، کیا ول چرخیدن</b>",
]
RUDE_REPORT_FOOTERS = [
    "هنوز گزارش ندادی؟ تا نیمه‌شب وقت داری، تنبل.",
    "اسمت تو لیست نیست؟ خجالت بکش و ثبتش کن.",
    "نفر اول داره حالتونو می‌گیره، شماها هم که انگار نه انگار.",
    "غیبت‌کرده‌ها، نیم ساعت دیگه حسابتونو می‌رسم.",
]
# یادآوری همیشه ملایم‌تر از سرزنش شبانه است: تیکه دارد ولی فحش ندارد
RUDE_REMINDERS = [
    "⏰ هوی! گزارش امروزت کو؟ چند روزه پیدات نیست.",
    "⏰ پاشو ببینم، امروز هنوز هیچی ثبت نکردی. زود باش.",
    "⏰ استریکتت داره جون می‌ده، تو هنوز تو گوشی ولویی؟",
    "⏰ یادت انداختم که بعداً نگی «یادم رفت». گزارش بده، تنبل‌خان.",
    "⏰ قبل از اینکه امشب اسمت بره تو لیست، یه گزارش بده.",
]

def _fmt_hours_fa(hours: float) -> str:
    total_min = int(round(float(hours or 0) * 60))
    h, m = divmod(total_min, 60)
    if h and m:
        return f"{_fa_num(h)} ساعت و {_fa_num(m)} دقیقه"
    if h:
        return f"{_fa_num(h)} ساعت"
    if m:
        return f"{_fa_num(m)} دقیقه"
    return "۰ دقیقه"

def build_daily_report_messages(report_date: str, chat_id: Optional[int] = None) -> list:
    """پیام(های) گزارش‌کار روز report_date را می‌سازد (فقط اعضای گروه chat_id اگر داده شود)."""
    scope_sql = ""
    scope_params: tuple = ()
    if chat_id is not None:
        scope_sql = f"AND r.user_id IN {_primary_ids_sql(chat_id)}"
    rows = db_exec(
        """
        SELECT r.user_id, r.study_hours, r.tests_count, r.pages_count, r.hide_tests, r.hide_pages,
               u.first_name, u.username, u.hide_from_leaderboard
        FROM reports r JOIN users u ON u.user_id = r.user_id
        WHERE r.report_date = ?
          {scope_sql}
        ORDER BY r.study_hours DESC, r.tests_count DESC, r.user_id ASC
        """.replace("{scope_sql}", scope_sql),
        (report_date,) + scope_params, fetchall=True,
    ) or []
    try:
        jdate = to_jalali_str(report_date)
    except Exception:
        jdate = report_date

    elig_scope = f"AND u.user_id IN {_primary_ids_sql(chat_id)}" if chat_id is not None else ""
    eligible = db_exec(
        """
        SELECT COUNT(*) AS c FROM users u JOIN {access_ids} a ON a.user_id = u.user_id
        WHERE (u.is_banned = 0 OR u.is_banned IS NULL)
          {elig_scope}
        """.replace("{elig_scope}", elig_scope).replace("{access_ids}", access_ids_sql()), scope_params, fetchone=True)
    eligible_count = int(eligible["c"] or 0) if eligible else 0
    for aid in ADMIN_IDS:
        extra = f" AND u.user_id IN {_primary_ids_sql(chat_id)}" if chat_id is not None else ""
        r = db_exec("SELECT 1 FROM users u JOIN " + access_ids_sql() + " a ON a.user_id=u.user_id "
                    "WHERE u.user_id=? AND (u.is_banned=0 OR u.is_banned IS NULL)" + extra,
                    (aid,) + scope_params, fetchone=True)
        if r: eligible_count -= 1

    group_line = f"\n👥 {html.escape(study_group_title(chat_id), quote=False)}" if chat_id is not None else ""
    header = f"🌙 <b>گزارش‌کار امروز</b> 🌙{group_line}\n<i>📅 {jdate}</i>"
    rude = chat_id is not None and group_tone(chat_id) == "rude"
    if rude:
        header = f"{random.choice(RUDE_REPORT_HEADERS)}{group_line}\n<i>📅 {jdate}</i>"
    if not rows:
        if rude:
            return [header + "\n\n" + random.choice(RUDE_EMPTY_REPORTS)]
        return [header + "\n\n😶 امروز هنوز هیچ‌کس گزارشی ثبت نکرده!\nفردا جبران کنید 💪"]

    visible = [r for r in rows if not int(r["hide_from_leaderboard"] or 0)]
    hidden_count = len(rows) - len(visible)
    medals = ["🥇", "🥈", "🥉"]
    top_h = float(visible[0]["study_hours"] or 0) if visible else 0.0
    lines = []
    for idx, r in enumerate(visible):
        uid = int(r["user_id"])
        name = html.escape(ranking_display_name(r), quote=False)
        extras = []
        if int(r["tests_count"] or 0) > 0 and not int(r["hide_tests"] or 0):
            extras.append(f"📝 {_fa_num(int(r['tests_count']))} تست")
        if int(r["pages_count"] or 0) > 0 and not int(r["hide_pages"] or 0):
            extras.append(f"📄 {_fa_num(int(r['pages_count']))} صفحه")
        if idx < 3:   # سکو: اسم و ساعت پررنگ + نوار پیشرفت (بولد فقط برای سه نفر اول؛ سقف entity تلگرام)
            line = f"{medals[idx]} <b>{name}</b>{badge_html(uid)}\n╰ ⏱ <b>{_fmt_hours_fa(r['study_hours'])}</b>"
            if extras:
                line += "  ·  " + "  ·  ".join(extras)
            line += f"\n╰ <code>{_rank_bar(float(r['study_hours'] or 0), top_h)}</code>"
        else:
            line = f"{_fa_num(idx + 1)}. {name}{badge_html(uid)} — ⏱ {_fmt_hours_fa(r['study_hours'])}"
            if extras:
                line += "\n    ╰ " + "  ·  ".join(extras)
        lines.append(line)

    total_hours = sum(float(r["study_hours"] or 0) for r in visible)
    summary = []
    n_reporters = len(rows)
    if eligible_count >= n_reporters and eligible_count > 0:
        pct = int(round(n_reporters * 100 / eligible_count))
        summary.append(f"✅ گزارش‌دهنده‌ها: <b>{_fa_num(n_reporters)}</b> از {_fa_num(eligible_count)} نفر ({_fa_num(pct)}٪)")
    else:
        summary.append(f"✅ گزارش‌دهنده‌ها: <b>{_fa_num(n_reporters)}</b> نفر")
    summary.append(f"⏱ مجموع مطالعه‌ی گروه: <b>{_fmt_hours_fa(total_hours)}</b>")
    if visible:
        summary.append(f"📈 میانگین هر نفر: <b>{_fmt_hours_fa(total_hours / len(visible))}</b>")
    if visible and top_h > 0:
        top = visible[0]
        summary.append(f"👑 بیشترین مطالعه: {html.escape(ranking_display_name(top), quote=False)} ({_fmt_hours_fa(top['study_hours'])})")
    summary = ["<blockquote>" + "\n".join(summary) + "</blockquote>"]
    if hidden_count:
        summary.append(f"<i>🙈 {_fa_num(hidden_count)} نفر هم گزارش دادن ولی ترجیح دادن اسمشون نمایش داده نشه</i>")
    summary.append("\n✍️ <i>هر کسی امشب گزارش نداده، هنوز فرصت داره… البته تا نیمه‌شب!</i>")
    if rude:
        summary[-1] = f"\n✍️ <i>{random.choice(RUDE_REPORT_FOOTERS)}</i>"
    summary.insert(0, "┈┈┈┈┈┈┈┈┈┈┈┈")

    # تقسیم لیست به چند پیام در صورت طولانی بودن
    chunks, cur, size = [], [], 0
    for ln in lines:
        if cur and size + len(ln) + 2 > 3000:
            chunks.append(cur); cur, size = [], 0
        cur.append(ln); size += len(ln) + 2
    if cur: chunks.append(cur)
    messages = []
    for i, ch in enumerate(chunks):
        body = "<blockquote>" + "\n\n".join(ch) + "</blockquote>"
        text = (header + "\n\n" if i == 0 else "") + body
        if i == len(chunks) - 1:
            text += "\n\n" + "\n".join(summary)
        messages.append(text)
    return messages

def send_daily_report_summary(only_chat_id: Optional[int] = None) -> bool:
    """گزارش‌کار امروز را برای هر گروه مطالعاتی جدا می‌فرستد (فقط اعضای همان گروه)."""
    groups = get_study_groups()
    if only_chat_id is not None:
        groups = [g for g in groups if int(g["chat_id"]) == only_chat_id]
    if not groups:
        return False
    ok_all = True
    for g in groups:
        cid = int(g["chat_id"])
        try:
            if not study_group_primary_member_ids(cid):
                continue  # هنوز عضوی شناسایی نشده
            for text in build_daily_report_messages(today_str(), chat_id=cid):
                if not _send_with_retry(cid, text):
                    ok_all = False
                time_module.sleep(1)
        except Exception as e:
            ok_all = False
            _notify_admins(f"⚠️ ساخت گزارش‌کار شبانه‌ی «{html.escape(study_group_title(cid), quote=False)}» با خطا مواجه شد:\n{html.escape(str(e))}")
    if not ok_all:
        _notify_admins("⚠️ ارسال گزارش‌کار شبانه به یک یا چند گروه ناموفق بود. مطمئن شو ربات هنوز عضو گروه‌هاست و اجازه‌ی ارسال پیام دارد.")
    return ok_all

def reminder_text(uid: int) -> str:
    if effective_tone(uid, idle_days(uid, today() - timedelta(days=1))) == "rude":
        return random.choice(RUDE_REMINDERS)
    return "⏰ یادآوری ثبت گزارش:\n\nامروز هنوز گزارشت ثبت نشده. ثبتش کن تا استریکت حفظ شود."

def reminder_worker():
    last_refresh_hour = -1
    # بعد از هر روشن شدن، عضویت گروه‌های مطالعاتی از تلگرام به‌روز می‌شود
    threading.Thread(target=refresh_all_study_group_members, daemon=True).start()
    while True:
        try:
            if IS_CHILD_BOT and subscription_expired():
                print("⛔ اشتراک این ربات تمام شده؛ خاموش می‌شود.")
                _notify_admins("⛔ اشتراک ربات تمام شد و ربات خاموش شد. برای تمدید "
                               + (f"در @{os.getenv('MAIN_BOT_USERNAME', '').strip().lstrip('@')} " if os.getenv("MAIN_BOT_USERNAME", "").strip() else "از ربات اصلی ")
                               + "دستور /mybot را بزن.")
                time_module.sleep(2)
                os._exit(0)
            current = now()
            today_iso = current.date().isoformat()
            hhmm = current.strftime("%H:%M")
            hour = current.hour
            auto_unban_expired()
            auto_ban_missed_users()
            try:
                import parent_support
                threading.Thread(target=parent_support.send_daily, daemon=True).start()
            except Exception as _e:
                print(f"supporter job error: {_e!r}")
            if not IS_CHILD_BOT:
                try:
                    import medals
                    medals.daily_job()
                except Exception as _e:
                    print(f"medals daily job error: {_e!r}")
            try:
                import nudge
                nudge.tick()
            except Exception as _e:
                print(f"nudge job error: {_e!r}")
            try: check_membership_expiry()
            except Exception as _e: print(f"membership expiry error: {_e}")

            # گزارش‌کار شبانه در گروه تنظیم‌شده (بازه‌ی 23:55 تا 23:59، یک بار در روز)
            if "23:55" <= hhmm <= "23:59" and get_setting("last_report_announce_date") != today_iso:
                set_setting("last_report_announce_date", today_iso)
                if get_study_groups():
                    threading.Thread(target=send_daily_report_summary, daemon=True).start()

            if hhmm >= "23:58" and get_setting("daily_lb_sent_date") != today_iso:
                set_setting("daily_lb_sent_date", today_iso)
                threading.Thread(target=send_daily_leaderboard, daemon=True).start()

            if hour % 6 == 3 and hour != last_refresh_hour:
                last_refresh_hour = hour
                threading.Thread(target=refresh_all_study_group_members, daemon=True).start()

            # بک‌آپ خودکار: فاصله‌ی زمانی را ادمین از پنل تعیین می‌کند
            if backup_is_due():
                set_setting("last_backup_ts", str(int(time_module.time())))
                threading.Thread(target=send_auto_backup, daemon=True).start()

            # فقط در بازه‌ی 00:30 تا 02:00 (با ری‌استارت وسط روز پیام سرزنش ارسال نشود)
            if "00:30" <= hhmm < "02:00" and get_setting("last_scold_date") != today_iso:
                set_setting("last_scold_date", today_iso)
                threading.Thread(target=send_nightly_scold, daemon=True).start()

            users = db_exec("SELECT user_id, reminder_time, reminders_enabled, last_reminder_date FROM users WHERE (is_banned=0 OR is_banned IS NULL)", fetchall=True) or []
            for u in users:
                uid = int(u["user_id"])
                if uid in ADMIN_IDS or not is_allowed(uid) or not int(u["reminders_enabled"] or 0):
                    continue
                if u["last_reminder_date"] == today_iso or not u["reminder_time"]: continue
                if norm_time(u["reminder_time"]) and hhmm >= norm_time(u["reminder_time"]) and not report_exists_today(uid):
                    ok, _ = is_member_of_required_channel(uid)
                    if not ok: continue
                    try:
                        bot.send_message(uid, reminder_text(uid), reply_markup=main_menu_kb(uid))
                    except Exception:
                        pass   # مثلاً کاربر ربات را بلاک کرده؛ نباید هر دقیقه دوباره تلاش شود
                    db_exec("UPDATE users SET last_reminder_date=? WHERE user_id=?", (today_iso, uid))
            time_module.sleep(60)
        except Exception:
            time_module.sleep(60)

# =========================
# مدیریت محرومان
# =========================

# =========================
# مدیریت کاربران: کارت کاربر، حذف، محرومیت
# =========================
_USER_DATA_TABLES = [
    "reports", "test_records", "user_state", "allowed_users", "memberships", "study_group_members",
    "quiz_session_users", "quiz_round_assignments", "user_quiz_history", "group_members", "user_profiles",
    "sms_phones", "homework_reminders",
]

def delete_user_account(target_id: int, actor_id: int, block: bool = False) -> Tuple[bool, str]:
    """کاربر و همه‌ی داده‌هایش را حذف می‌کند. block=True: بعد از حذف، یک مسدودی دائمی می‌ماند تا دوباره وارد نشود."""
    if is_staff(target_id):
        return False, "ادمین‌ها را نمی‌شود حذف کرد."
    if not user_exists(target_id):
        return False, "این کاربر پیدا نشد."
    for t in _USER_DATA_TABLES:
        try:
            db_exec(f"DELETE FROM {t} WHERE user_id=?", (target_id,))
        except Exception as e:
            print(f"delete_user_account {t}: {e}")
    db_exec("DELETE FROM users WHERE user_id=?", (target_id,))
    import parent_support
    parent_support.delete_user(target_id)
    if block:
        db_exec("INSERT OR REPLACE INTO users (user_id, created_at, is_banned, ban_reason, banned_at, banned_by, banned_until) VALUES (?, ?, 1, ?, ?, ?, '')",
                (target_id, dt_str(), "حذف‌شده توسط ادمین", dt_str(), actor_id))
    audit(actor_id, "user_delete_block" if block else "user_delete", target_id, "")
    return True, "ok"

def user_card_text(r) -> str:
    uid = int(r["user_id"])
    rep = db_exec("SELECT COUNT(*) AS c, MAX(report_date) AS last FROM reports WHERE user_id=? AND report_date<=?",
                  (uid, today_str()), fetchone=True)
    banned = int(r["is_banned"] or 0) == 1
    until = (r["banned_until"] or "").strip()
    lines = [
        f"👤 <b>{user_admin_link(r)}</b>",
        f"🆔 <code>{uid}</code>",
        f"👥 گروه: {user_groups_line(uid)}",
        f"🔑 دسترسی: {access_label(uid)}",
        f"🏷 برچسب: {html.escape(get_badge(uid) or '—', quote=False)}",
        f"🎭 اسم مستعار: {html.escape(get_nickname(uid) or '—', quote=False)}",
        f"🧾 گزارش‌ها: {rep['c']}" + (f" (آخرین: {to_jalali_str(rep['last'])})" if rep and rep["last"] else ""),
    ]
    if not IS_CHILD_BOT:
        try:
            import medals
            lines.append(medals.admin_card_line(uid))
        except Exception:
            pass
    if banned:
        lines.append("⛔ وضعیت: محروم" + (f" تا {to_jalali_str(until)}" if until else " (دائمی)"))
        if (r["ban_reason"] or "").strip():
            lines.append(f"دلیل: {html.escape(r['ban_reason'], quote=False)}")
    else:
        lines.append("✅ وضعیت: فعال")
    return "\n".join(lines)

def user_card_kb(r):
    uid = int(r["user_id"])
    banned = int(r["is_banned"] or 0) == 1
    kb = types.InlineKeyboardMarkup()
    kb.row(types.InlineKeyboardButton("🔓 آزاد کردن" if banned else "⛔ محروم کردن", callback_data=f"ub:{uid}"),
           types.InlineKeyboardButton("🗑 حذف کاربر", callback_data=f"udel:ask:{uid}"))
    kb.row(types.InlineKeyboardButton("🏷 برچسب", callback_data=f"bg:ask:{uid}"))
    kb.row(types.InlineKeyboardButton("🎭 لحن", callback_data=f"utone:v:{uid}"))
    if get_nickname(uid):
        kb.row(types.InlineKeyboardButton("🧹 حذف اسم مستعار", callback_data=f"nk:del:{uid}"))
    return kb

def user_pick_kb(rows, prefix: str):
    kb = types.InlineKeyboardMarkup(row_width=1)
    for r in rows:
        kb.add(types.InlineKeyboardButton(f"{user_display_name(r)} · {int(r['user_id'])}", callback_data=f"{prefix}:{int(r['user_id'])}"))
    return kb

def start_user_search(message, mode: str):
    """mode: card (جستجو و مدیریت) | delete (حذف کاربر)"""
    set_state(message.from_user.id, "admin_user_search", {"mode": mode})
    title = {"delete": "🗑 <b>حذف کاربر</b>", "badge": "🏷 <b>برچسب‌گذاری</b>"}.get(mode, "🔎 <b>جستجوی کاربر</b>")
    bot.send_message(message.chat.id, f"{title}\n\nآیدی عددی، یوزرنیم یا نام کاربر را بفرست.\n\nبرای لغو: /cancel")

def handle_user_search(message, st) -> bool:
    uid = message.from_user.id
    mode = (st["data"] or {}).get("mode", "card")
    rows = search_users((message.text or "").strip(), limit=10)
    if not rows:
        bot.reply_to(message, "❌ کاربری پیدا نشد. دوباره جستجو کن یا /cancel بزن.")
        return True
    clear_state(uid)
    if len(rows) == 1:
        r = rows[0]
        if mode == "delete":
            bot.send_message(message.chat.id, delete_confirm_text(r), reply_markup=delete_confirm_kb(int(r["user_id"])))
        elif mode == "badge":
            badge_prompt(message.chat.id, int(r["user_id"]))
        else:
            bot.send_message(message.chat.id, user_card_text(r), reply_markup=user_card_kb(r))
        return True
    prefix = {"delete": "udel:ask", "badge": "bg:ask"}.get(mode, "uc")
    bot.send_message(message.chat.id, f"🔎 {len(rows)} نتیجه پیدا شد. یکی را انتخاب کن:", reply_markup=user_pick_kb(rows, prefix))
    return True

def badge_prompt(chat_id: int, target: int):
    r = get_user(target)
    if not r:
        bot.send_message(chat_id, "❌ کاربر پیدا نشد."); return
    cur = get_badge(target)
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.add(*[types.InlineKeyboardButton(p, callback_data=f"bg:set:{target}:{i}") for i, p in enumerate(BADGE_PRESETS)])
    kb.row(types.InlineKeyboardButton("✏️ متن دلخواه", callback_data=f"bg:txt:{target}"))
    if cur:
        kb.row(types.InlineKeyboardButton("🗑 حذف برچسب", callback_data=f"bg:del:{target}"))
    preview = f"{user_display_html(r)}{badge_html(target)}"
    bot.send_message(chat_id,
        f"🏷 <b>برچسب کاربر</b>\n\nکاربر: {preview}\nبرچسب فعلی: {html.escape(cur or '—', quote=False)}\n\n"
        "یکی از برچسب‌های آماده را بزن یا متن دلخواه بفرست. برچسب کنار اسم در همه‌ی رتبه‌بندی‌ها نمایش داده می‌شود.", reply_markup=kb)

def delete_confirm_text(r) -> str:
    return ("🗑 <b>حذف کاربر</b>\n\n" + user_card_text(r) +
            "\n\n⚠️ همه‌ی اطلاعات این کاربر (گزارش‌ها، رکوردها، پروفایل، دسترسی) پاک می‌شود و برگشت‌پذیر نیست.\n\n"
            "• <b>حذف</b>: اگر دوباره ربات را استارت کند، مثل کاربر تازه وارد می‌شود.\n"
            "• <b>حذف و مسدود</b>: دیگر نمی‌تواند وارد شود (تا وقتی آزادش کنی).")

def delete_confirm_kb(target: int):
    kb = types.InlineKeyboardMarkup()
    kb.row(types.InlineKeyboardButton("🗑 حذف", callback_data=f"udel:full:{target}"),
           types.InlineKeyboardButton("⛔ حذف و مسدود", callback_data=f"udel:perm:{target}"))
    kb.row(types.InlineKeyboardButton("↩️ انصراف", callback_data="udel:no:0"))
    return kb

def temp_banned_rows():
    """محرومان موقت (دارای تاریخ پایان). محرومیت دائمی (حذف و مسدود) شامل نمی‌شود."""
    return db_exec("SELECT * FROM users WHERE is_banned=1 AND banned_until<>''", fetchall=True) or []

def apply_ban_duration_to_current(days: int, actor_id: int) -> Tuple[int, int]:
    """پایان محرومیت همه‌ی محرومان موقت را = (تاریخ شروع محرومیت + days) می‌کند.
    اگر تاریخ جدید گذشته/امروز باشد، همان لحظه آزاد می‌شوند. خروجی: (تغییرکرده، آزادشده)."""
    changed = released = 0
    base_today = today()
    for r in temp_banned_rows():
        uid = int(r["user_id"])
        try:
            start = date.fromisoformat(str(r["banned_at"] or "")[:10])
        except Exception:
            start = base_today
        new_until = start + timedelta(days=days)
        if new_until.isoformat() == (r["banned_until"] or "").strip():
            continue
        if new_until <= base_today:
            set_user_ban(uid, False, banned_by=actor_id)
            released += 1
            try: bot.send_message(uid, "✅ <b>محرومیت شما برداشته شد.</b>\nمی‌توانی دوباره از ربات استفاده کنی.")
            except Exception: pass
        else:
            db_exec("UPDATE users SET banned_until=? WHERE user_id=?", (new_until.isoformat(), uid))
            changed += 1
            try: bot.send_message(uid, f"ℹ️ مدت محرومیت تغییر کرد.\nپایان جدید: <b>{to_jalali_str(new_until.isoformat())}</b>")
            except Exception: pass
        audit(actor_id, "ban_duration_apply", uid, f"{days}d -> {new_until.isoformat()}")
    return changed, released

def banned_total() -> int:
    return db_exec("SELECT COUNT(*) AS c FROM users WHERE is_banned=1", fetchone=True)["c"]

def autoban_rule_text() -> str:
    on = autoban_is_enabled()
    return (f"محرومیت خودکار: <b>{'فعال' if on else 'غیرفعال'}</b>\n"
            f"قانون: {get_autoban_after_days()} روز پیاپی بدون گزارش ← {get_auto_ban_days()} روز محرومیت\n"
            f"محروم فعلی: {banned_total()} نفر")

def banned_page_view(page: int = 0):
    total = db_exec("SELECT COUNT(*) AS c FROM users WHERE is_banned=1", fetchone=True)["c"]
    pages = max(1, -(-total // BANNED_PAGE_SIZE))
    page = min(max(0, page), pages - 1)
    rows = db_exec("SELECT * FROM users WHERE is_banned=1 ORDER BY banned_at DESC LIMIT ? OFFSET ?",
                   (BANNED_PAGE_SIZE, page * BANNED_PAGE_SIZE), fetchall=True) or []
    if not rows:
        return "✅ هیچ کاربر محرومی وجود ندارد.", None
    lines = [f"⛔ <b>کاربران محروم</b> ({total} نفر) — صفحه {page + 1} از {pages}\n"]
    kb = types.InlineKeyboardMarkup()
    for r in rows:
        until = (r["banned_until"] or "").strip()
        lines.append(f"• {user_admin_link(r)} · <code>{r['user_id']}</code>\n"
                     f"   تا: {to_jalali_str(until) if until else 'دائمی'}"
                     + (f" | دلیل: {html.escape(r['ban_reason'], quote=False)}" if (r['ban_reason'] or '').strip() else ""))
        kb.row(types.InlineKeyboardButton(f"🔓 آزاد: {user_display_name(r)}", callback_data=f"bu:{int(r['user_id'])}:{page}"),
               types.InlineKeyboardButton("🗑", callback_data=f"udel:ask:{int(r['user_id'])}"))
    nav = []
    if page > 0: nav.append(types.InlineKeyboardButton("◀️ قبلی", callback_data=f"bpage:{page-1}"))
    if page + 1 < pages: nav.append(types.InlineKeyboardButton("بعدی ▶️", callback_data=f"bpage:{page+1}"))
    if nav: kb.row(*nav)
    kb.row(types.InlineKeyboardButton(f"🔓 آزاد کردن همه ({total})", callback_data="unbanallask:0"))
    return "\n".join(lines), kb

def show_banned_users_page(chat_id: int, page: int = 0):
    text, kb = banned_page_view(page)
    bot.send_message(chat_id, text, reply_markup=kb or admin_bans_kb())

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
# تابع کمکی برای پردازش stateها
# =========================

def handle_simple_state(message) -> bool:
    uid = message.from_user.id
    st = get_state(uid)
    if not st or not st["state"]: return False
    state = st["state"]
    text = normalize_text(message.text or "")

    # در گروه فقط جریان‌های مدیریتیِ عضویت پردازش می‌شوند؛ هر state دیگری (گزارش، تست و ...)
    # مال چت خصوصی است و پیام گروه نه آن را لغو می‌کند و نه جوابی در گروه می‌فرستد.
    if message.chat.type in ("group", "supergroup") \
            and state != "acc_custom_vip" and not state.startswith("mb_"):
        return False

    # خطر جانی پیش از هر مرحله‌ای: متن به‌عنوان ورودیِ مرحله ذخیره نمی‌شود.
    # «ثبت گزارش» خودش همین بررسی را دارد (تا توضیحِ گزارش از دست نرود).
    if state != "report_flow":
        crisis = smart_chat.crisis_reply(message.text)
        if crisis:
            bot.reply_to(message, crisis)
            return True

    if text == "/cancel" or (text == "لغو" and state == "report_flow"):
        cancel_flow(uid, message.chat.id)
        return True

    if handle_membership_state(message, st): return True

    if state.startswith(("hw_", "sms_")):
        import sms_reminder
        return sms_reminder.handle_state(message, st)

    # جریان گزارش
    if state == "report_flow":
        return handle_report_flow(message, st)

    # تست جدید
    if state == "test_subject":
        if not text:
            bot.reply_to(message, "❌ موضوع را بفرست.")
            return True
        set_state(uid, "test_count", {"subject": text})
        bot.reply_to(message, "📝 تعداد تست را بفرست. مثلا: 250")
        return True

    if state == "test_count":
        count = safe_int(text, None)
        if count is None or count <= 0 or count > 100000:
            bot.reply_to(message, "❌ عدد معتبر و بزرگ‌تر از صفر بفرست.")
            return True
        subject = (st["data"] or {}).get("subject", "")
        add_test_record(uid, subject, count)
        existing = get_report(uid, today_str())
        if existing:
            save_report(uid, today_str(), float(existing["study_hours"] or 0),
                        int(existing["tests_count"] or 0) + count, int(existing["pages_count"] or 0),
                        (existing["subjects"] or subject or ""), (existing["notes"] or ""), editor_id=uid,
                        hide_tests=int(existing["hide_tests"] or 0), hide_pages=int(existing["hide_pages"] or 0))
        else:
            save_report(uid, today_str(), 0, count, 0, subject, "ثبت رکورد تست", editor_id=uid)
        clear_state(uid)
        bot.send_message(message.chat.id, f"✅ رکورد تست ثبت شد.\n\n📘 درس: <b>{html.escape(subject)}</b>\n📝 تعداد: <b>{count}</b>",
                         reply_markup=main_menu_kb(uid))
        return True

    # تنظیم یادآوری
    if state == "reminder_time":
        if not norm_time(text):
            bot.reply_to(message, "❌ فرمت درست نیست. نمونه درست: 21:30")
            return True
        db_exec("UPDATE users SET reminder_time=?, reminders_enabled=1 WHERE user_id=?", (norm_time(text), uid))
        clear_state(uid)
        bot.send_message(message.chat.id, f"✅ ساعت یادآوری روی <b>{norm_time(text)}</b> تنظیم شد.", reply_markup=main_menu_kb(uid))
        return True

    # اسم مستعار برای رتبه‌بندی
    if state == "nickname":
        if normalize_text(text) in ("حذف", "پاک", "حذف اسم مستعار"):
            db_exec("UPDATE users SET display_nickname='' WHERE user_id=?", (uid,))
            clear_state(uid)
            bot.send_message(message.chat.id, "✅ اسم مستعار حذف شد؛ اسم اصلی‌ات نمایش داده می‌شود.", reply_markup=settings_kb(message.from_user.id))
            return True
        nick = clean_nickname(text)
        if nick is None:
            bot.reply_to(message, f"❌ اسم معتبر نیست. حداکثر {_fa_num(NICKNAME_MAX_LEN)} حرف، بدون @ و لینک.")
            return True
        db_exec("UPDATE users SET display_nickname=? WHERE user_id=?", (nick, uid))
        audit(uid, "nickname_set", uid, nick)
        clear_state(uid)
        bot.send_message(message.chat.id, f"✅ از این به بعد در رتبه‌بندی‌ها با اسم <b>{html.escape(nick, quote=False)}</b> نمایش داده می‌شوی.", reply_markup=settings_kb(message.from_user.id))
        return True

    # پروفایل
    if state == "profile_field":
        return handle_profile_input(message, st)

    # تنظیم گروه
    if state == "group_name":
        db_exec("UPDATE users SET group_name=? WHERE user_id=?", (text, uid))
        clear_state(uid)
        bot.send_message(message.chat.id, f"✅ گروه/کلاس شما روی <b>{html.escape(text)}</b> ثبت شد.", reply_markup=main_menu_kb(uid))
        return True

    # تنظیم اهداف (چهار مرحله)
    if state == "goal_hours":
        hours = safe_float(text, None)
        if hours is None or not (0 <= hours <= 744):     # nan و inf هم رد می‌شوند
            bot.reply_to(message, "❌ عددی بین ۰ تا ۷۴۴ بفرست. مثال: 120")
            return True
        set_state(uid, "goal_tests", {"monthly_goal_hours": hours})
        bot.reply_to(message, "🎯 هدف ماهانهٔ تست را بفرست. مثال: 3000")
        return True
    if state == "goal_tests":
        tests = safe_int(text, None)
        if tests is None or not (0 <= tests <= 100000):
            bot.reply_to(message, "❌ عدد معتبر بفرست. مثال: 3000")
            return True
        data = st["data"] or {}
        data["monthly_goal_tests"] = tests
        set_state(uid, "goal_pages", data)
        bot.reply_to(message, "📖 هدف ماهانهٔ صفحات را بفرست. اگر لازم نداری 0 بفرست.")
        return True
    if state == "goal_pages":
        pages = safe_int(text, None)
        if pages is None or not (0 <= pages <= 100000):
            bot.reply_to(message, "❌ عدد معتبر بفرست. مثال: 500")
            return True
        data = st["data"] or {}
        data["monthly_goal_pages"] = pages
        set_state(uid, "goal_reports", data)
        bot.reply_to(message, "📊 هدف ماهانهٔ تعداد گزارش را بفرست. مثال: 25")
        return True
    if state == "goal_reports":
        reports_goal = safe_int(text, None)
        if reports_goal is None or not (0 <= reports_goal <= 31):
            bot.reply_to(message, "❌ عدد معتبر بفرست. مثال: 25")
            return True
        data = st["data"] or {}
        data["monthly_goal_reports"] = reports_goal
        db_exec("UPDATE users SET monthly_goal_hours=?, monthly_goal_tests=?, monthly_goal_pages=?, monthly_goal_reports=? WHERE user_id=?",
                (float(data.get("monthly_goal_hours", 0)), int(data.get("monthly_goal_tests", 0)),
                 int(data.get("monthly_goal_pages", 0)), int(data.get("monthly_goal_reports", 0)), uid))
        clear_state(uid)
        bot.send_message(message.chat.id, "✅ اهداف ماهانه ثبت شد.", reply_markup=main_menu_kb(uid))
        _medals_hook(uid)
        return True

    # فقط ادمین
    if not is_admin(uid):
        return False

    # افزودن کاربر مجاز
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
        channel_id, channel_link, err = check_required_channel(text)
        if err:
            bot.reply_to(message, f"❌ {err}\n\nدوباره بفرست یا /cancel بزن.")
            return True
        set_setting("required_channel_id", channel_id)
        # لینک همیشه به‌روز می‌شود تا لینک کانال قبلی باقی نماند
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
        bot.send_message(message.chat.id, f"✅ مدت محرومیت روی <b>{days}</b> روز تنظیم شد.\nقانون فعلی: {get_autoban_after_days()} روز پیاپی بدون گزارش ← {days} روز محرومیت.", reply_markup=admin_bans_kb())
        n_cur = len(temp_banned_rows())
        if n_cur:
            kb = types.InlineKeyboardMarkup()
            kb.row(types.InlineKeyboardButton("🔄 اعمال روی محرومان فعلی", callback_data=f"bdur:apply:{days}"))
            kb.row(types.InlineKeyboardButton("🔒 فقط برای محرومیت‌های جدید", callback_data="bdur:keep:0"))
            bot.send_message(message.chat.id,
                f"⛔ الان <b>{n_cur}</b> نفر محروم هستند.\n\nمدت جدید روی آن‌ها هم اعمال شود؟\n\n"
                f"🔄 <b>اعمال</b>: پایان محرومیت هر نفر = تاریخ شروع محرومیتش + {days} روز (اگر گذشته باشد، همان لحظه آزاد می‌شود).\n"
                "🔒 <b>فقط جدیدها</b>: محرومان فعلی با تاریخ پایان قبلی‌شان می‌مانند.", reply_markup=kb)
        return True

    if state == "ban_after":
        days = safe_int(text, None)
        if days is None or days <= 0 or days > 365:
            bot.reply_to(message, "❌ یک عدد بین ۱ تا ۳۶۵ بفرست.")
            return True
        set_setting("autoban_after_days", str(days))
        clear_state(uid)
        bot.send_message(message.chat.id, f"✅ ذخیره شد.\nقانون فعلی: <b>{days}</b> روز پیاپی بدون گزارش ← <b>{get_auto_ban_days()}</b> روز محرومیت.", reply_markup=admin_kb())
        return True

    if state == "report_window":
        nums = re.findall(r"\d+", _digits_en(text or ""))
        if len(nums) != 2 or any(int(n) > 60 for n in nums):
            bot.reply_to(message, "❌ دو عدد بین ۰ تا ۶۰ بفرست. مثال: 7 7")
            return True
        back, ahead = int(nums[0]), int(nums[1])
        set_setting("report_back_days", str(back))
        set_setting("report_ahead_days", str(ahead))
        clear_state(uid)
        bot.send_message(message.chat.id, f"✅ ذخیره شد.\nکاربران می‌توانند برای <b>{back}</b> روز گذشته و <b>{ahead}</b> روز آینده گزارش ثبت کنند.", reply_markup=admin_kb())
        return True

    if state == "backup_interval":
        minutes = parse_backup_interval(text)
        if minutes is None:
            bot.reply_to(message, f"❌ مقدار نامعتبر. مثال: 30m ، 6h ، 1d ، off\n(بین {MIN_BACKUP_INTERVAL_MIN} دقیقه تا ۳۰ روز)")
            return True
        set_setting("backup_interval_minutes", str(minutes))
        clear_state(uid)
        if minutes == 0:
            msg_txt = "✅ بک‌آپ خودکار <b>خاموش</b> شد. (دستور /backupnow همچنان کار می‌کند)"
        else:
            # شمارش از همین لحظه شروع شود
            set_setting("last_backup_ts", str(int(time_module.time())))
            msg_txt = f"✅ بک‌آپ خودکار روی <b>{format_backup_interval(minutes)}</b> تنظیم شد.\nشمارش از همین لحظه شروع می‌شود."
        bot.send_message(message.chat.id, msg_txt, reply_markup=admin_kb())
        return True

    if state in ("broadcast", "broadcast_confirm"):
        body = message.html_text
        set_state(uid, "broadcast_confirm", {"html": body})
        kb = types.InlineKeyboardMarkup()
        kb.add(types.InlineKeyboardButton("✅ ارسال به همه", callback_data="cast:ok"),
               types.InlineKeyboardButton("❌ انصراف", callback_data="cast:no"))
        bot.send_message(message.chat.id, body)          # پیش‌نمایش دقیق
        bot.send_message(message.chat.id, "☝️ این پیام برای همه ارسال شود؟\n(برای عوض کردن، متن جدید بفرست.)", reply_markup=kb)
        return True

    if state == "admin_find_user":
        rows = search_users(text, limit=10)
        if not rows:
            bot.reply_to(message, "❌ کاربری پیدا نشد.")
            return True
        lines = ["🔎 نتایج جستجو:\n"]
        for r in rows:
            lines.append(f"• <code>{r['user_id']}</code> — {user_admin_link(r)} | مجاز: {'بله' if is_allowed(int(r['user_id'])) else 'خیر'} | بن: {'بله' if int(r['is_banned'] or 0) == 1 else 'خیر'}")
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
        bot.send_message(message.chat.id, f"تاریخ گزارش را به شمسی بفرست (مثلاً {to_jalali(today())}). اگر برای امروز است، بنویس today.\n\nبرای لغو: /cancel")
        return True

    if state == "admin_pick_date":
        target_user_id = int((st["data"] or {}).get("target_user_id", 0))
        if not target_user_id:
            clear_state(uid)
            bot.reply_to(message, "❌ خطا در کاربر هدف.")
            return True
        picked = today() if text.lower() in ("today", "امروز") else parse_jalali(text)
        if not picked:
            bot.reply_to(message, f"❌ تاریخ معتبر نیست. تاریخ شمسی بفرست، مثلاً {to_jalali(today())}")
            return True
        rdate = picked.isoformat()
        start_daily_report_flow(message, target_user_id=target_user_id, report_date=rdate)
        return True

    if state == "admin_badge_text":
        target = int((st["data"] or {}).get("target", 0))
        t = (text or "").strip()
        if not target or not is_admin(uid):
            clear_state(uid); return True
        if t in ("-", "—"):
            set_badge(target, "", uid); clear_state(uid)
            bot.send_message(message.chat.id, "✅ برچسب حذف شد.", reply_markup=admin_users_kb()); return True
        if "\n" in t or not t or len(t) > BADGE_MAX_LEN:
            bot.reply_to(message, f"❌ برچسب باید یک خط و حداکثر {BADGE_MAX_LEN} حرف باشد."); return True
        set_badge(target, t, uid); clear_state(uid)
        r = get_user(target)
        bot.send_message(message.chat.id, f"✅ ذخیره شد:\n{user_display_html(r)}{badge_html(target)}", reply_markup=admin_users_kb()); return True

    if state == "admin_user_search":
        return handle_user_search(message, st)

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
        bot.send_message(message.chat.id, "🔎 نتایج جستجو — با تپ روی هرکدام به لیست آزادسازی اضافه/حذف می‌شود:", reply_markup=kb)
        return True

    return False

# =========================
# ثبت تمام هندلرها
# =========================

def _is_menu_or_command(text: str) -> bool:
    t = normalize_text(text or "")
    if t.startswith("/"):
        return t.split()[0].split("@")[0] != "/cancel"   # /cancel مسیر خودش را دارد
    labels = {normalize_text(v) for group in (MENU_BUTTONS, ADMIN_BUTTONS, SETTINGS_BUTTONS)
              for v in group.values()}
    return t in labels or t == "↩️ انصراف" or report_date_from_text(t) is not None

def reset_pending_input(message) -> bool:
    """فیلتر بدون مصرف پیام: دکمه‌ی منو یا دستور، مرحله‌ی نیمه‌کاره را می‌بندد و پیام مسیر عادی را می‌رود."""
    try:
        if message.chat.type != "private" or not message.from_user or not _is_menu_or_command(message.text):
            return False
        uid = message.from_user.id
        st = get_state(uid)
        # تاریخِ یادآور تکلیف نباید با دکمه‌ی «تاریخ گزارش» اشتباه شود
        if st and st["state"] == "hw_date" and report_date_from_text(normalize_text(message.text)) is not None \
                and (message.text or "").strip()[:1].isdigit():
            return False
        if st and st["state"]:
            clear_state(uid)
            if st["state"] == "report_flow":
                bot.send_message(message.chat.id, "ℹ️ ثبت گزارشِ نیمه‌کاره لغو شد.", reply_markup=main_menu_kb(uid))
    except Exception as e:
        print(f"reset_pending_input error: {e}")
    return False

def register_group_command_guard(bot_instance):
    """در گروه‌ها هیچ دستوری (حتی /start) از اعضای عادی پذیرفته نمی‌شود و بی‌صدا نادیده گرفته می‌شود.
    فقط ادمین‌های ربات مجازند.
    این هندلر باید قبل از همه‌ی هندلرهای دیگر ثبت شود (اولین هندلر منطبق اجرا می‌شود)."""
    def _is_member_command_in_group(message) -> bool:
        try:
            if message.chat.type not in ("group", "supergroup"):
                return False
            if not (message.text or "").startswith("/"):
                return False
            u = message.from_user
            if u is None:
                return True
            return not is_admin(u.id)
        except Exception:
            return False

    # باید اولین هندلر باشد؛ همیشه False برمی‌گرداند و پیام را مصرف نمی‌کند
    @bot_instance.message_handler(content_types=["text"], func=reset_pending_input)
    def _never_called(message):
        return

    # «سرور خاموش/روشن»: قبل از هر هندلر دیگرِ گروه
    import group_power
    group_power.register(bot_instance)

    @bot_instance.message_handler(content_types=["text"], func=_is_member_command_in_group)
    def _ignore_member_group_commands(message):
        return

SMART_TOGGLES = {   # کلید: (برچسب، پیش‌فرض)
    "pv": ("پیوی", "1"), "group": ("گروه", "1"), "channel": ("کانال", "0"),
    "nudge": ("احوال‌پرسی از کم‌فعال‌ها", "0"),
    "admin_cmd": ("دستور کلامی ادمین", "1"),
    "admin_pv": ("جواب به ادمین در پیوی", "0"), "admin_group": ("جواب به ادمین در گروه", "0"),
}

def smart_on(where: str) -> bool:
    """where: pv یا group."""
    return get_setting(f"smart_{where}", "1") == "1"

def smart_pv_for(uid: int) -> bool:
    """پاسخ‌گوی پیوی؛ برای ادمین‌ها فقط اگر جدا اجازه داده باشند."""
    return smart_on("pv") and (not is_staff(uid) or get_setting("smart_admin_pv", "0") == "1")

def smart_group_admin_ok(bot_instance, chat_id: int, uid: int) -> bool:
    """به ادمین ربات یا ادمین همان گروه فقط با اجازه‌ی تنظیمات جواب می‌دهیم."""
    if get_setting("smart_admin_group", "0") == "1":
        return True
    if is_staff(uid):
        return False
    try:
        return bot_instance.get_chat_member(chat_id, uid).status not in ("administrator", "creator")
    except Exception:
        return False        # اگر نشد بفهمیم، ساکت می‌مانیم

def smart_stats_answer(uid: int, text: str) -> Optional[str]:
    """جواب «امروز چقدر خوندم؟» با آمار واقعی همین کاربر (فقط پیوی)."""
    kind = smart_chat.data_query(text)
    if not kind:
        return None
    if kind == "streak":
        n = calc_streak(uid)
        return (f"🔥 استریکت <b>{n}</b> روزه. آفرین، ادامه بده 💛" if n
                else "فعلاً استریک فعالی نداری 🌱 با گزارش امروز دوباره شروعش کن.")
    if kind == "month":
        row, label = monthly_aggregate(uid), "این ماه"
    else:
        start = today() - timedelta(days=6 if kind == "week" else 0)
        row, label = period_aggregate(uid, start.isoformat(), today_str()), ("۷ روز اخیر" if kind == "week" else "امروز")
    if not (row["study_hours"] or row["tests_count"] or row["pages_count"]):
        return f"برای {label} هنوز چیزی ثبت نشده عزیزم 🌱"
    return (f"📊 <b>{label}</b> تا اینجا:\n📚 {fmt_num(row['study_hours'])} ساعت\n"
            f"📝 {row['tests_count']} تست\n📖 {row['pages_count']} صفحه\nخسته نباشی 💛")

def smart_channel_answer(bot_instance, message):
    """پست کانال (نویسنده‌اش ادمین است): فقط با اجازه، و فقط وقتی ربات را صدا زده باشند."""
    try:
        if get_setting("smart_channel", "0") != "1" or getattr(message, "forward_date", None):
            return
        me = bot_instance.get_me()
        text = message.text or ""
        username = (me.username or "").lower()
        import group_power
        if not (re.search(r"(?<!\w)(?:ربات|سرور)(?!\w)", text) or (username and f"@{username}" in text.lower())):
            return
        if group_power.is_off(message.chat.id):
            return
        answer = smart_chat.group_reply(text, chat_id=message.chat.id, user_id=message.chat.id,
                                        bot_username=me.username or "", support=SUPPORT_USERNAME)
        if answer:
            bot_instance.reply_to(message, answer)
    except Exception as e:
        print(f"[smart] channel: {e!r}")

def smart_settings_text() -> str:
    return ("💬 <b>پاسخ‌گوی هوشمند</b>\n\n"
            "در پیوی: راهنمایی سوتی‌های ثبت گزارش و جواب پیام‌های معمولی.\n"
            "در گروه مطالعاتی: وقتی ربات را صدا بزنند یا روی پیامش جواب بدهند؛ و گاهی برای سؤال ثبت گزارش یا خستگی از درس.\n\n"
            "دستور کلامی ادمین: ادمین معمولی می‌گوید چه کار کند (بپرس «چی بلدی»)؛ تغییرها اول تأیید می‌خواهند.\n"
            "کانال و جواب دادن به ادمین‌ها پیش‌فرض خاموش است. در کانال فقط پستی که ربات را صدا بزند جواب می‌گیرد.\n\n"
            "ℹ️ برای گروه و کانال، ربات باید ادمین باشد.")

def smart_settings_kb():
    kb = types.InlineKeyboardMarkup()
    for key, (label, default) in SMART_TOGGLES.items():
        on = get_setting(f"smart_{key}", default) == "1"
        kb.add(types.InlineKeyboardButton(f"{'✅' if on else '❌'} {label}", callback_data=f"smart:{key}"))
    import nudge
    kb.add(types.InlineKeyboardButton(f"⏳ احوال‌پرسی بعد از {nudge.days()} روز بی‌خبری", callback_data="smart:days"))
    return kb

def smart_group_answer(bot_instance, message):
    try:
        user = message.from_user
        if not user or getattr(user, "is_bot", False) is True or getattr(message, "forward_date", None):
            return
        # خطر جانی: حتی وقتی پاسخ‌گو خاموش است یا گروه مطالعاتی نیست
        answer = smart_chat.crisis_reply(message.text)
        if not answer:
            if not smart_on("group") or not is_study_group(message.chat.id):
                return
            global _bot_identity
            if _bot_identity is None:
                me = bot_instance.get_me()
                _bot_identity = (me.id, me.username or "")
            reply = getattr(message, "reply_to_message", None)
            to_bot = bool(reply and reply.from_user and reply.from_user.id == _bot_identity[0])
            # ریپلای به یک نفر دیگر = گفت‌وگوی خودشان
            if reply and not to_bot and not getattr(reply, "forum_topic_created", None) \
                    and not re.search(r"(?<!\w)(?:ربات|سرور)(?!\w)", message.text or ""):
                return
            answer = smart_chat.group_reply(message.text, chat_id=message.chat.id, user_id=user.id,
                                            replied_to_bot=to_bot, bot_username=_bot_identity[1],
                                            support=SUPPORT_USERNAME,
                                            rude=base_tone(user.id, message.chat.id) == "rude")
        if answer and (answer == smart_chat.CRISIS_TEXT
                       or smart_group_admin_ok(bot_instance, message.chat.id, user.id)):
            bot_instance.reply_to(message, answer)
    except Exception as e:
        print(f"[smart] group: {e!r}")

_bot_identity = None

def test_subjects() -> list:
    """درس‌هایی که هنگام «ثبت تست» پیشنهاد می‌شوند."""
    rows = db_exec("SELECT rowid, name FROM subjects ORDER BY name", fetchall=True) or []
    return [{"id": r["rowid"], "name": r["name"]} for r in rows]

def register_core_handlers(bot_instance):
    import admin_assistant
    admin_assistant.register(bot_instance)

    def _send_tone(message):
        if not is_admin(message.from_user.id):
            return
        chat_id = None
        if message.chat.type in ("group", "supergroup"):
            chat_id = message.chat.id
            if not is_study_group(chat_id):
                bot_instance.reply_to(message, "❌ این گروه ثبت نشده. اول /addgroup را بزن.")
                return
        text, kb = tone_view(chat_id)
        bot_instance.send_message(message.chat.id, text, parse_mode="HTML", reply_markup=kb)

    @bot_instance.message_handler(commands=["tone"])
    def cmd_tone(message):
        _send_tone(message)

    @bot_instance.message_handler(func=lambda m: getattr(m, "text", None) == ADMIN_BUTTONS["scold_tone"]
                                  and m.chat.type == "private")
    def btn_tone(message):
        _send_tone(message)

    @bot_instance.callback_query_handler(func=lambda c: (c.data or "").startswith("tone:"))
    def cb_tone(call):
        if not is_admin(call.from_user.id):
            bot_instance.answer_callback_query(call.id, "⛔ فقط ادمین ربات می‌تواند عوض کند.", show_alert=True)
            return
        parts = call.data.split(":")
        if len(parts) == 3 and parts[1] == "d":
            if call.message.chat.type == "private" and parts[2].isdigit() and int(parts[2]) in RUDE_DAY_CHOICES:
                set_setting("rude_after_days", parts[2])
                text, kb = tone_view()
                try:
                    bot_instance.edit_message_text(text, call.message.chat.id, call.message.message_id,
                                                   parse_mode="HTML", reply_markup=kb)
                except Exception:
                    pass
            bot_instance.answer_callback_query(call.id, "✅")
            return
        try:
            _, scope, cid, tone = call.data.split(":")
            cid = int(cid)
        except ValueError:
            bot_instance.answer_callback_query(call.id)
            return
        if not is_study_group(cid) or tone not in SCOLD_TONES:
            bot_instance.answer_callback_query(call.id, "این گروه دیگر ثبت نیست.", show_alert=True)
            return
        changed = group_tone(cid) != tone
        set_group_tone(cid, tone)
        if changed:
            text, kb = tone_view(None if scope == "a" else cid)
            try:
                bot_instance.edit_message_text(text, call.message.chat.id, call.message.message_id,
                                               parse_mode="HTML", reply_markup=kb)
            except Exception:
                pass
        bot_instance.answer_callback_query(call.id, f"✅ {SCOLD_TONES[tone]}")

    @bot_instance.message_handler(commands=["mytone"], chat_types=["private"])
    @bot_instance.message_handler(func=lambda m: getattr(m, "text", None) == SETTINGS_BUTTONS["my_tone"]
                                  and m.chat.type == "private")
    def cmd_my_tone(message):
        uid = message.from_user.id
        if not user_exists(uid):
            return
        clear_state(uid)
        text, kb = my_tone_view(uid)
        bot_instance.send_message(message.chat.id, text, parse_mode="HTML", reply_markup=kb)

    @bot_instance.callback_query_handler(func=lambda c: (c.data or "").startswith("utone:"))
    def cb_user_tone(call):
        parts, uid = call.data.split(":"), call.from_user.id
        tone = "" if parts[-1] == "free" else parts[-1]
        if call.message.chat.type != "private":
            bot_instance.answer_callback_query(call.id)
            return
        if parts[1] == "me":
            ok = set_personal_tone(uid, tone)
            note = "✅ ذخیره شد" if ok else "🔒 ادمین این تنظیم را قفل کرده."
            view = my_tone_view(uid)
        elif parts[1] in ("v", "a") and is_admin(uid) and parts[2].isdigit():
            target, note = int(parts[2]), None
            if parts[1] == "a" and set_personal_tone(target, tone, by_admin=True):
                audit(uid, "tone_lock", target, tone or "free")
                note = "✅ ذخیره شد"
            view = user_tone_admin_view(target)
        else:
            bot_instance.answer_callback_query(call.id, "⛔ فقط ادمین", show_alert=True)
            return
        bot_instance.answer_callback_query(call.id, note)
        try:
            if parts[1] == "v":
                bot_instance.send_message(call.message.chat.id, view[0], parse_mode="HTML", reply_markup=view[1])
            else:
                bot_instance.edit_message_text(view[0], call.message.chat.id, call.message.message_id,
                                               parse_mode="HTML", reply_markup=view[1])
        except Exception:
            pass

    @bot_instance.message_handler(commands=["addsubject", "delsubject"], chat_types=["private"])
    def cmd_test_subject(message):
        if not is_admin(message.from_user.id):
            return
        command, _, name = (message.text or "").partition(" ")
        name = name.strip()
        if not name:
            bot_instance.reply_to(message, "نام درس را بعد از دستور بنویس. مثال: /addsubject آناتومی")
        elif command.startswith("/add"):
            db_exec("INSERT OR IGNORE INTO subjects (name, created_at) VALUES (?, ?)", (name, dt_str()))
            bot_instance.reply_to(message, "✅ درس اضافه شد.")
        else:
            db_exec("DELETE FROM subjects WHERE name=?", (name,))
            bot_instance.reply_to(message, "✅ درس حذف شد.")

    @bot_instance.message_handler(content_types=["new_chat_members"])
    def welcome_new_member(message):
        try:
            for new_user in message.new_chat_members:
                if new_user.is_bot: continue
                track_study_member(message.chat.id, new_user)
                try:
                    bot_instance.send_message(message.chat.id,
                        f"🌟 <b>خوش آمدی</b> {user_link(new_user.id, new_user.first_name)}!\n\n"
                        "به گروه مطالعه خوش اومدی 👋\n"
                        "• هر روز گزارش مطالعه‌ات رو ثبت کن\n"
                        "• استریک بساز و از جوایز بهره‌مند شو\n"
                        "• با /help راهنما رو ببین\n\n"
                        "موفق باشی قهرمان! 🔥", parse_mode="HTML", disable_web_page_preview=True)
                except Exception:
                    pass
        except Exception as e:
            print(f"handler error: {e!r}")
            bot_instance.send_message(message.chat.id, "❌ مشکلی پیش آمد. لطفاً دوباره تلاش کن.")

    @bot_instance.message_handler(content_types=["left_chat_member"])
    def goodbye_member(message):
        try:
            user = message.left_chat_member
            if user.is_bot: return
            remove_study_member(message.chat.id, user.id)
            bot_instance.send_message(message.chat.id, f"😔 کاربر {user_link(user.id, user.first_name)} از گروه خارج شد.", parse_mode="HTML")
        except Exception as e:
            print(f"handler error: {e!r}")
            bot_instance.send_message(message.chat.id, "❌ مشکلی پیش آمد. لطفاً دوباره تلاش کن.")

    @bot_instance.message_handler(commands=["setbackup"], chat_types=["group", "supergroup"])
    def cmd_set_backup_group(message):
        try:
            if not is_admin(message.from_user.id): return
            cid = message.chat.id
            global _startup_restore_status
            set_setting("backup_chat_id", str(cid))
            set_setting("backup_pin_msg_id", "")
            _startup_restore_status = "none"      # تصمیم صریح ادمین: از الان در همین گروه بک‌آپ بگیر
            if BACKUP_CHAT_ID and not IS_CHILD_BOT and BACKUP_CHAT_ID != str(cid):
                bot_instance.reply_to(
                    message,
                    "⚠️ متغیر <code>BACKUP_CHAT_ID</code> روی سرور آیدی دیگری دارد و بر این دستور اولویت دارد؛ "
                    f"بک‌آپ به این گروه نمی‌آید.\nمقدار آن را به <code>{cid}</code> تغییر بده یا پاکش کن.",
                    parse_mode="HTML")
                return
            bot_instance.reply_to(
                message,
                f"✅ این گروه به‌عنوان گروه بک‌آپ تنظیم شد.\n"
                f"آیدی گروه: <code>{cid}</code>\n\n"
                "⚠️ برای اینکه بعد از پاک شدن دیتابیس هم گروه فراموش نشود، این آیدی را در محیط‌متغیر "
                f"<code>BACKUP_CHAT_ID</code> هم بگذار.\n"
                "ربات باید ادمین گروه با دسترسی Pin messages باشد. اولین بک‌آپ همین الان ارسال می‌شود.",
                parse_mode="HTML")
            threading.Thread(target=send_auto_backup, daemon=True).start()
        except Exception as e:
            bot_instance.reply_to(message, user_error(e))

    @bot_instance.message_handler(commands=["unsetbackup"], chat_types=["group", "supergroup"])
    def cmd_unset_backup_group(message):
        try:
            if not is_admin(message.from_user.id): return
            set_setting("backup_chat_id", "")
            bot_instance.reply_to(message, "✅ گروه بک‌آپ حذف شد؛ بک‌آپ‌ها دوباره به پیوی ادمین‌ها می‌رود.\n(اگر BACKUP_CHAT_ID در محیط‌متغیر ست است، آن را هم پاک کن.)")
        except Exception as e:
            bot_instance.reply_to(message, user_error(e))

    @bot_instance.message_handler(commands=["setaccessgroup"], chat_types=["group", "supergroup"])
    def cmd_set_access_group(message):
        try:
            if not is_admin(message.from_user.id): return
            cid = message.chat.id
            set_setting("access_chat_id", str(cid))
            bot_instance.reply_to(
                message,
                "✅ این گروه به‌عنوان <b>گروه اعلان کاربران جدید</b> تنظیم شد.\n"
                f"آیدی گروه: <code>{cid}</code>\n\n"
                "از این به بعد با هر استارتِ کاربر جدید، مشخصاتش اینجا می‌آید و ادمین می‌تواند VIP یا رایگان را انتخاب کند.\n"
                "⚠️ برای ماندگاری بعد از پاک شدن دیتابیس، این آیدی را در محیط‌متغیر <code>ACCESS_CHAT_ID</code> هم بگذار.",
                parse_mode="HTML")
        except Exception as e:
            bot_instance.reply_to(message, user_error(e))

    @bot_instance.message_handler(commands=["unsetaccessgroup"], chat_types=["group", "supergroup"])
    def cmd_unset_access_group(message):
        try:
            if not is_admin(message.from_user.id): return
            set_setting("access_chat_id", "")
            bot_instance.reply_to(message, "✅ گروه اعلان حذف شد؛ اعلان‌ها به پیوی ادمین‌ها می‌رود.\n(اگر ACCESS_CHAT_ID در محیط‌متغیر ست است، آن را هم پاک کن.)")
        except Exception as e:
            bot_instance.reply_to(message, user_error(e))

    @bot_instance.message_handler(commands=["backupnow"])
    def cmd_backup_now(message):
        try:
            if not is_admin(message.from_user.id): return
            threading.Thread(target=send_auto_backup, daemon=True).start()
            dest = "گروه بک‌آپ" if get_backup_chat_id() else "پیوی ادمین‌ها"
            bot_instance.reply_to(message, f"⏳ بک‌آپ در حال ارسال به {dest} است.")
        except Exception as e:
            bot_instance.reply_to(message, user_error(e))

    @bot_instance.message_handler(commands=["addgroup", "setreportgroup"], chat_types=["group", "supergroup"])
    def cmd_add_study_group(message):
        try:
            if not is_admin(message.from_user.id): return
            cid = message.chat.id
            title = message.chat.title or ""
            already = is_study_group(cid)
            add_study_group(cid, title, message.from_user.id)
            register_group(cid, title, message.from_user.id)
            bot_instance.reply_to(
                message,
                ("🔄 این گروه از قبل ثبت بود؛ اطلاعاتش به‌روز شد." if already else "✅ این گروه به‌عنوان <b>گروه مطالعاتی</b> ثبت شد.") +
                "\n\nاز این به بعد:\n"
                "• هر شب ۲۳:۵۵ فقط گزارش‌کار <b>اعضای همین گروه</b> اینجا اعلام می‌شه\n"
                "• پیام سرزنش شبانه فقط برای اعضای همین گروهه\n"
                "• اعضا توی ربات می‌تونن رتبه‌بندی هم‌گروهی‌ها رو ببینن\n\n"
                "⏳ در حال شناسایی اعضا… (ربات باید ادمین گروه باشه)", parse_mode="HTML")

            def _job():
                r = refresh_study_group_members(cid)
                n = len(study_group_member_ids(cid))
                if r["no_access"]:
                    txt = ("⚠️ نتونستم عضویت افراد رو از تلگرام بپرسم. ربات رو <b>ادمین</b> گروه کن و دوباره /addgroup بزن.\n"
                           "تا اون موقع هر کسی که توی گروه پیام بده یا عضو بشه خودکار ثبت می‌شه.")
                else:
                    txt = f"👥 <b>{_fa_num(n)}</b> نفر از اعضای ثبت‌نام‌شده‌ی ربات توی این گروه شناسایی شدن."
                try: bot_instance.send_message(cid, txt, parse_mode="HTML")
                except Exception: pass
            threading.Thread(target=_job, daemon=True).start()
        except Exception as e:
            bot_instance.reply_to(message, user_error(e))

    @bot_instance.message_handler(commands=["removegroup", "unsetreportgroup"], chat_types=["group", "supergroup"])
    def cmd_remove_study_group(message):
        try:
            if not is_admin(message.from_user.id): return
            if not is_study_group(message.chat.id):
                bot_instance.reply_to(message, "این گروه جزو گروه‌های مطالعاتی نیست."); return
            remove_study_group(message.chat.id)
            bot_instance.reply_to(message, "✅ این گروه از گروه‌های مطالعاتی حذف شد؛ گزارش‌کار و سرزنش شبانه دیگه اینجا ارسال نمی‌شه.")
        except Exception as e:
            bot_instance.reply_to(message, user_error(e))

    @bot_instance.message_handler(commands=["groups"])
    def cmd_list_groups(message):
        try:
            if not is_admin(message.from_user.id): return
            groups = get_study_groups()
            if not groups:
                bot_instance.reply_to(message, "هیچ گروه مطالعاتی ثبت نشده. در گروه موردنظر /addgroup را بزن."); return
            lines = ["👥 <b>گروه‌های مطالعاتی</b>\n"]
            for g in groups:
                cid = int(g["chat_id"])
                lines.append(f"• {html.escape(study_group_title(cid), quote=False)} — <b>{len(study_group_member_ids(cid))}</b> عضو\n  <code>{cid}</code>")
            lines.append("\nبه‌روزرسانی اعضا: /refreshgroups")
            bot_instance.reply_to(message, "\n".join(lines), parse_mode="HTML")
        except Exception as e:
            bot_instance.reply_to(message, user_error(e))

    @bot_instance.message_handler(commands=["refreshgroups"])
    def cmd_refresh_groups(message):
        try:
            if not is_admin(message.from_user.id): return
            bot_instance.reply_to(message, "⏳ در حال به‌روزرسانی اعضای گروه‌ها…")
            def _job():
                out = []
                for g in get_study_groups():
                    cid = int(g["chat_id"])
                    r = refresh_study_group_members(cid)
                    flag = " ⚠️ (ربات ادمین نیست؟)" if r["no_access"] else ""
                    out.append(f"• {html.escape(study_group_title(cid), quote=False)}: {len(study_group_member_ids(cid))} عضو (+{r['added']} / -{r['removed']}){flag}")
                try: bot_instance.send_message(message.chat.id, "✅ انجام شد:\n" + ("\n".join(out) or "گروهی ثبت نشده."), parse_mode="HTML")
                except Exception: pass
            threading.Thread(target=_job, daemon=True).start()
        except Exception as e:
            bot_instance.reply_to(message, user_error(e))

    @bot_instance.message_handler(commands=["reportnow"])
    def cmd_report_now(message):
        try:
            if not is_admin(message.from_user.id): return
            only = None
            if message.chat.type in ("group", "supergroup"):
                if not is_study_group(message.chat.id):
                    bot_instance.reply_to(message, "❌ این گروه ثبت نشده. اول /addgroup را بزن."); return
                only = message.chat.id
            elif not get_study_groups():
                bot_instance.reply_to(message, "❌ هنوز گروه مطالعاتی ثبت نشده. در گروه موردنظر /addgroup را بزن."); return
            threading.Thread(target=send_daily_report_summary, args=(only,), daemon=True).start()
            bot_instance.reply_to(message, "⏳ گزارش‌کار امروز در حال ارسال است.")
        except Exception as e:
            bot_instance.reply_to(message, user_error(e))

    @bot_instance.message_handler(commands=["tagall", "tag"])
    def cmd_tag_all(message):
        try:
            if not is_admin(message.from_user.id): return
            chat_id = message.chat.id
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
            bot_instance.reply_to(message, user_error(e))

    @bot_instance.message_handler(commands=["start"])
    def cmd_start(message):
        try:
            # ==========  رفتار در گروه (حتی برای ادمین) ==========
            if message.chat.type in ("group", "supergroup"):
                chat_id = message.chat.id
                register_group(chat_id, message.chat.title or "", message.from_user.id)
                # فقط یک پیام خوش‌آمدگویی ساده، بدون هیچ پنلی
                bot_instance.send_message(
                    chat_id,
                    "🌟 <b>ربات مطالعه فعال شد!</b>\n\n"
                    "💡 امکانات مانند ثبت گزارش، آمار و تنظیمات فقط در <b>چت خصوصی</b> با ربات در دسترس هستند.",
                    parse_mode="HTML"
                )
                return

            # ==========  چت خصوصی ==========
            refresh_menu(bot_instance, message.from_user.id, force=True)
            if open_promo_section(bot_instance, message):
                return
            # فقط مالک مستقیم وارد پنل می‌شود؛ ادمین کمکی منوی عادی دارد و از دکمه‌ی پنل ادمین وارد می‌شود
            if message.from_user.id in ADMIN_IDS:
                upsert_user(message)
                touch_user(message.from_user.id)
                bot_instance.send_message(message.chat.id,
                    "🌟 <b>به پنل مدیریت خوش آمدید!</b>\n\nربات مطالعه با موفقیت فعال شد.\n"
                    "از طریق دکمه‌های زیر می‌توانید تمام بخش‌ها را مدیریت کنید.\n\n"
                    "📌 <b>راهنمای سریع:</b>\n"
                    "• برای مدیریت کاربران از بخش «👥 لیست کاربران» استفاده کنید.\n"
                    "• برای تنظیم کانال اجباری از «📢 تنظیم کانال اجباری» استفاده کنید."
                    + (("\n\n" + subscription_text()) if subscription_text() else ""),
                    reply_markup=admin_kb(), parse_mode="HTML")
                return

            if not access_gate(message): return

            u = get_user(message.from_user.id)
            greeting = (
                "🌟 <b>سلام {} عزیز!</b>\n\n"
                "به ربات مطالعه خوش آمدی 👋\n\n"
                "📚 اینجا می‌تونی:\n"
                "• گزارش مطالعه روزانه‌ات رو ثبت کنی\n"
                "• استریکت رو حفظ کنی و رکورد بزنی\n"
                "• در رتبه‌بندی گروه شرکت کنی\n\n"
                "🚀 <b>برای شروع یکی از گزینه‌های زیر رو انتخاب کن:</b>"
            ).format(html.escape(message.from_user.first_name or "کاربر", quote=False))
            _mg = user_main_group_id(message.from_user.id)
            if _mg:
                greeting += f"\n\n👥 <b>گروه شما:</b> {html.escape(study_group_title(_mg), quote=False)}"
            greeting += membership_status_line(message.from_user.id)
            bot_instance.send_message(message.chat.id, greeting, reply_markup=main_menu_kb(message.from_user.id), parse_mode="HTML")
        except Exception as e:
            print(f"handler error: {e!r}")
            bot_instance.send_message(message.chat.id, "❌ مشکلی پیش آمد. لطفاً دوباره تلاش کن.")

    @bot_instance.message_handler(commands=["help"])
    def cmd_help(message):
        try:
            if message.chat.type in ("group", "supergroup"):
                bot_instance.send_message(message.chat.id, "💡 امکانات ربات در چت خصوصی در دسترس است.")
                return

            if not access_gate(message): return
            bot_instance.send_message(message.chat.id,
                user_help_text(message.from_user.id),
                reply_markup=user_guide_kb(), parse_mode="HTML")
        except Exception as e:
            print(f"handler error: {e!r}")
            bot_instance.send_message(message.chat.id, "❌ مشکلی پیش آمد. لطفاً دوباره تلاش کن.")

    @bot_instance.message_handler(commands=["cancel"])
    def cmd_cancel(message):
        uid = message.from_user.id
        if not is_staff(uid) and not is_allowed(uid): return
        if message.chat.type in ("group", "supergroup"):
            clear_state(uid)       # در گروه بی‌صدا و بدون کیبورد؛ پیام «لغو شد» هم نمی‌آید
            return
        clear_state(uid)
        if is_allowed(uid) or is_staff(uid):
            bot_instance.send_message(message.chat.id, "✅ لغو شد.", reply_markup=main_menu_kb(uid))
        else:
            bot_instance.send_message(message.chat.id, "✅ لغو شد.")

    @bot_instance.message_handler(commands=["admin"])
    def cmd_admin(message):
        if message.chat.type in ("group", "supergroup"):
            bot_instance.reply_to(message, "⛔ پنل ادمین فقط در چت خصوصی در دسترس است.")
            return
        if not is_admin(message.from_user.id):
            bot_instance.send_message(message.chat.id, "⛔ دسترسی ادمین نداری.", reply_markup=main_menu_kb(message.from_user.id))
            return
        setup_admin_menu(bot_instance, message.from_user.id)
        bot_instance.send_message(message.chat.id, "🛠 پنل ادمین:" + (("\n\n" + subscription_text()) if subscription_text() else ""), reply_markup=admin_kb())

    @bot_instance.message_handler(commands=["commands"], chat_types=["private"])
    def cmd_admin_commands(message):
        if not is_admin(message.from_user.id): return
        setup_admin_menu(bot_instance, message.from_user.id)
        bot_instance.send_message(message.chat.id, admin_commands_text())

    @bot_instance.message_handler(commands=["misses"], chat_types=["private"])
    def cmd_parse_misses(message):
        if not is_admin(message.from_user.id): return
        rows = db_exec("SELECT text FROM parse_misses ORDER BY id DESC LIMIT 30", fetchall=True) or []
        body = "\n".join("• " + html.escape(r["text"].replace("\n", " ")[:100]) for r in rows)
        bot_instance.reply_to(message, "🧩 پیام‌هایی که کامل فهمیده نشدند:\n\n" + body if rows else "✅ چیزی ثبت نشده.")

    @bot_instance.message_handler(commands=["learn"], chat_types=["private"])
    def cmd_learn(message):
        if not is_admin(message.from_user.id): return
        parts = (message.text or "").split(maxsplit=1)
        lesson = knowledge.parse_lesson(parts[1] if len(parts) > 1 else "")
        if not lesson:
            bot_instance.reply_to(message, "این‌طوری بنویس:\n<code>/learn هموستاز | هم‌ایستایی = توضیح واژه</code>")
            return
        kb_save(*lesson)
        bot_instance.reply_to(message, "✅ یاد گرفتم:\n\n" + knowledge.format_entry((lesson[0][0], lesson[1])))

    @bot_instance.message_handler(commands=["forget"], chat_types=["private"])
    def cmd_forget(message):
        if not is_admin(message.from_user.id): return
        parts = (message.text or "").split(maxsplit=1)
        key = knowledge.fold(parts[1] if len(parts) > 1 else "").replace(" ", "")
        found = key and db_exec("SELECT key FROM kb_entries WHERE key=?", (key,), fetchone=True)
        if found:
            db_exec("DELETE FROM kb_entries WHERE key=?", (key,))
        bot_instance.reply_to(message, "🗑 پاک شد." if found else "عنوان اصلیِ واژه را درست بنویس؛ فهرست: /words")

    @bot_instance.message_handler(commands=["words"], chat_types=["private"])
    def cmd_words(message):
        if not is_admin(message.from_user.id): return
        names = [r[0][0] for r in kb_rows()]
        body = "\n".join("• " + html.escape(n) for n in names[-80:])
        bot_instance.reply_to(message, f"📚 {len(names)} واژه‌ی آموخته:\n{body}" if names else "هنوز چیزی یاد نداده‌ای: /learn")

    @bot_instance.message_handler(commands=["promo"], chat_types=["private"])
    def cmd_promo(message):
        if is_admin(message.from_user.id): send_promo_picker(bot_instance, message.chat.id)

    @bot_instance.callback_query_handler(func=lambda c: (c.data or "").startswith("promo:"))
    def cb_promo(call):
        key, style = promo.split_style(call.data.split(":", 1)[1])
        if not is_admin(call.from_user.id) or key not in promo.available(IS_CHILD_BOT):
            bot_instance.answer_callback_query(call.id, "⛔ دسترسی نداری."); return
        try:
            price = ""
            if key.startswith("bot_"):
                import bot_factory
                price = bot_factory._money(bot_factory.price_toman(key[4:]))
            text, link, label = promo.build(key, bot_instance.get_me().username, price, style)
            if style is None:
                style = promo.DEFAULT_STYLE.get(key, 0)
            fresh = call.data.count(":") == 1          # از فهرست بخش‌ها، نه از منوی قالب
            kb = types.InlineKeyboardMarkup()
            kb.add(types.InlineKeyboardButton(label, url=link))
            bot_instance.send_message(call.message.chat.id, text, parse_mode="HTML",
                                      reply_markup=kb, disable_web_page_preview=True)
            promo.send_style_picker(bot_instance, call.message.chat.id, f"promo:{key}", style,
                                    None if fresh else call.message.message_id)
            bot_instance.answer_callback_query(call.id, "✅ همین پیام را فوروارد کن.")
        except Exception as e:
            bot_instance.answer_callback_query(call.id, "❌ ساخته نشد؛ دوباره امتحان کن.")
            print(f"[promo] {e!r}")

    @bot_instance.message_handler(commands=["report"], chat_types=["private"])
    def cmd_report(message):
        if access_gate(message):
            clear_state(message.from_user.id)
            bot_instance.send_message(message.chat.id, report_date_prompt_text(),
                                      reply_markup=report_date_kb(message.from_user.id))

    @bot_instance.message_handler(commands=["stats"])
    def cmd_stats(message):
        if message.chat.type in ("group", "supergroup"):
            bot_instance.reply_to(message, "⛔ آمار شخصی فقط در چت خصوصی در دسترس است.")
            return
        if access_gate(message): show_my_stats(message)

    @bot_instance.message_handler(commands=["streak"])
    def cmd_streak(message):
        if message.chat.type in ("group", "supergroup"):
            bot_instance.reply_to(message, "⛔ استریک فقط در چت خصوصی در دسترس است.")
            return
        if access_gate(message): show_streak(message)

    @bot_instance.message_handler(commands=["goals"])
    def cmd_goals(message):
        if message.chat.type in ("group", "supergroup"):
            bot_instance.reply_to(message, "⛔ اهداف فقط در چت خصوصی در دسترس است.")
            return
        if access_gate(message): show_goals(message)

    @bot_instance.message_handler(commands=["reports"])
    def cmd_reports(message):
        if message.chat.type in ("group", "supergroup"):
            bot_instance.reply_to(message, "⛔ گزارش‌ها فقط در چت خصوصی در دسترس است.")
            return
        if access_gate(message): show_last_reports(message)

    @bot_instance.message_handler(commands=["leaderboard"])
    def cmd_leaderboard(message):
        if message.chat.type in ("group", "supergroup"):
            bot_instance.reply_to(message, "⛔ رتبه‌بندی فقط در چت خصوصی در دسترس است.")
            return
        if access_gate(message):
            sc = default_lb_scope(message.from_user.id)
            bot_instance.send_message(message.chat.id, leaderboard_intro_text(sc), reply_markup=leaderboard_inline(message.from_user.id, sc))

    @bot_instance.message_handler(commands=["groupstats"], chat_types=["group", "supergroup"])
    def cmd_group_stats(message):
        chat_id = message.chat.id
        register_group(chat_id, message.chat.title or "", message.from_user.id)
        for part in daily_leaderboard_text(chat_id=chat_id if is_study_group(chat_id) else None):
                _send_with_retry(chat_id, part, silent=False)

    @bot_instance.message_handler(content_types=["text"])
    def main_text_handler(message):
        try:
            if message.chat.type in ("group", "supergroup"):
                track_study_member(message.chat.id, message.from_user)
            uid = message.from_user.id
            chat_id = message.chat.id
            text = normalize_text(message.text or "")

            if handle_simple_state(message): return

            # در گروه: اول دستور کلامی ادمین، بعد پاسخ‌گوی مهربان (اگر پیام مال او باشد)
            if message.chat.type in ("group", "supergroup"):
                import admin_assistant
                if admin_assistant.handle(bot_instance, message): return
                smart_group_answer(bot_instance, message)
                return

            # ========== چت خصوصی ==========
            crisis = smart_chat.crisis_reply(message.text)
            if crisis:
                bot_instance.reply_to(message, crisis)
                return
            # دسترسی عمومی
            if not access_gate(message): return

            # دکمه ثبت/ویرایش گزارش
            if text == MENU_BUTTONS["report_today"]:
                bot_instance.send_message(chat_id, report_date_prompt_text(), reply_markup=report_date_kb(uid))
                return

            # انتخاب تاریخ گزارش
            picked = report_date_from_text(text)
            if picked is not None:
                target_date_str = picked.isoformat()
                target_jalali = to_jalali(picked)
                if get_report(uid, target_date_str):
                    bot_instance.send_message(chat_id, f"📝 برای {target_jalali} قبلاً گزارش ثبت شده. در حال ویرایش…")
                else:
                    bot_instance.send_message(chat_id, f"📝 ثبت گزارش برای {target_jalali} شروع شد.")
                start_daily_report_flow(message, report_date=target_date_str)
                return

            if text == "↩️ انصراف":
                bot_instance.send_message(chat_id, "✅ انصراف از ثبت گزارش.", reply_markup=main_menu_kb(uid))
                return

            # سایر دکمه‌های منوی اصلی
            if text == MENU_BUTTONS["my_stats"]: show_my_stats(message); return
            if text == MENU_BUTTONS["leaderboard"]:
                sc = default_lb_scope(uid)
                bot_instance.send_message(chat_id, leaderboard_intro_text(sc), reply_markup=leaderboard_inline(uid, sc)); return
            if text == MENU_BUTTONS["goals"]: show_goals(message); return
            if text == MENU_BUTTONS["streak"]: show_streak(message); return
            if text == MENU_BUTTONS["add_test"]:
                subjects = test_subjects()
                if not subjects:
                    set_state(uid, "test_subject", {})
                    bot_instance.send_message(chat_id, "📝 نام درس را بفرست.\n\nبرای لغو: /cancel")
                    return
                kb = types.InlineKeyboardMarkup(row_width=2)
                for subj in subjects:
                    kb.add(types.InlineKeyboardButton(subj["name"], callback_data=f"test_subject:{subj['id']}"))
                kb.add(types.InlineKeyboardButton("➕ درس جدید", callback_data="test_new_subject"))
                bot_instance.send_message(chat_id, "📝 درس مورد نظر را انتخاب کن:", reply_markup=kb)
                return
            if text == MENU_BUTTONS["prev_reports"]: show_last_reports(message); return
            if text == MENU_BUTTONS["settings"]: bot_instance.send_message(chat_id, "⚙️ تنظیمات:", reply_markup=settings_kb(uid)); return
            if text == MENU_BUTTONS["help"]: cmd_help(message); return
            if text == MENU_BUTTONS["back"]: bot_instance.send_message(chat_id, "↩️ بازگشت به منوی اصلی:", reply_markup=main_menu_kb(uid)); return

            import sms_reminder
            if sms_reminder.handle_text(message, text): return

            # دکمه‌های تنظیمات
            if text == SETTINGS_BUTTONS["set_reminder"]:
                set_state(uid, "reminder_time", {}); bot_instance.send_message(chat_id, "⏰ ساعت یادآوری را به فرم 24 ساعته بفرست. مثال: 21:30\n\nبرای لغو: /cancel"); return
            if text == SETTINGS_BUTTONS["toggle_reminder"]: toggle_reminders(message); return
            if text == SETTINGS_BUTTONS["toggle_id"]: toggle_id_in_ranking(message); return
            if text == SETTINGS_BUTTONS["nickname"]:
                cur = get_nickname(uid)
                set_state(uid, "nickname", {})
                bot_instance.send_message(chat_id,
                    "🎭 <b>اسم مستعار</b>\n"
                    "اسمی که می‌خواهی به‌جای اسم اکانتت در رتبه‌بندی‌ها نمایش داده شود را بفرست (حداکثر "
                    f"{_fa_num(NICKNAME_MAX_LEN)} حرف، بدون @ و لینک).\n"
                    + (f"اسم مستعار فعلی: <b>{html.escape(cur, quote=False)}</b>\n" if cur else "")
                    + "برای حذف اسم مستعار و برگشت به اسم اصلی، «حذف» را بفرست.\n\nبرای لغو: /cancel"); return
            if text == SETTINGS_BUTTONS["profile"]: show_profile(chat_id, uid); return
            if text == SETTINGS_BUTTONS["set_group"]:
                bot_instance.send_message(chat_id, my_group_text(uid), reply_markup=my_group_kb(uid)); return
            if text == SETTINGS_BUTTONS["set_goal"]:
                set_state(uid, "goal_hours", {}); bot_instance.send_message(chat_id, "🎯 هدف ماهانهٔ ساعت مطالعه را بفرست. مثال: 120\n\nبرای لغو: /cancel"); return

            # دکمه‌های ادمین
            if is_admin(uid):
                if text == MENU_BUTTONS["admin_panel"]: bot_instance.send_message(chat_id, "🛠 پنل ادمین:" + (("\n\n" + subscription_text()) if subscription_text() else ""), reply_markup=admin_kb()); return
                if text == ADMIN_BUTTONS["guide"]: send_admin_guide(chat_id); return
                if text == ADMIN_BUTTONS["promo"]: send_promo_picker(bot_instance, chat_id); return
                if text == ADMIN_BUTTONS["commands"]: bot_instance.send_message(chat_id, admin_commands_text()); return
                if text == ADMIN_BUTTONS["broadcast"]: start_broadcast_flow(message); return
                if text == ADMIN_BUTTONS["export_excel"]: export_excel(message); return
                if text == ADMIN_BUTTONS["backup_tests"]: bot_instance.send_document(chat_id, ("test_backup.json", export_test_backup()), caption="📤 بک‌آپ تمام رکوردهای تست"); return
                if text == ADMIN_BUTTONS["restore"]: start_restore_flow(message, merge=False); return
                if text == ADMIN_BUTTONS["restore_merge"]: start_restore_flow(message, merge=True); return
                if text == ADMIN_BUTTONS["reset"]: start_reset_flow(chat_id, uid); return
                if text == ADMIN_BUTTONS["users_list"]: show_users_list(message); return
                if text == ADMIN_BUTTONS["add_allowed"]: start_allow_add_flow(message); return
                if text == ADMIN_BUTTONS["remove_allowed"]: start_allow_remove_flow(message); return
                if text == ADMIN_BUTTONS["set_channel"]: start_channel_flow(message); return
                if text == ADMIN_BUTTONS["remove_channel"]: remove_channel_flow(message); return
                if text == ADMIN_BUTTONS["set_ban_days"]: start_ban_duration_flow(message); return
                if text == ADMIN_BUTTONS["set_ban_after"]: start_ban_after_flow(message); return
                if text == ADMIN_BUTTONS["set_report_window"]: start_report_window_flow(message); return
                if text == ADMIN_BUTTONS["set_backup_interval"]: start_backup_interval_flow(message); return
                if text == ADMIN_BUTTONS["membership"]: show_membership_panel(chat_id); return
                if text == ADMIN_BUTTONS["new_members"]: bot_instance.send_message(chat_id, new_members_text(), reply_markup=new_members_kb()); return
                if text == ADMIN_BUTTONS["menu_button"]: bot_instance.send_message(chat_id, toggle_menu_button(bot_instance, uid), reply_markup=admin_settings_kb()); return
                if text == ADMIN_BUTTONS["menu_users"]: bot_instance.send_message(chat_id, "👥 <b>مدیریت کاربران</b>", reply_markup=admin_users_kb()); return
                if text == ADMIN_BUTTONS["menu_bans"]: bot_instance.send_message(chat_id, "⛔ <b>محرومیت‌ها</b>\n\n" + autoban_rule_text(), reply_markup=admin_bans_kb()); return
                if text == ADMIN_BUTTONS["menu_settings"]: bot_instance.send_message(chat_id, "⚙️ <b>تنظیمات ربات</b>", reply_markup=admin_settings_kb()); return
                if text == ADMIN_BUTTONS["menu_backup"]: bot_instance.send_message(chat_id, "💾 <b>بک‌آپ و ابزار</b>", reply_markup=admin_backup_kb()); return
                if text == ADMIN_BUTTONS["home"]: clear_state(uid); bot_instance.send_message(chat_id, "🛠 <b>پنل ادمین</b>", reply_markup=admin_kb()); return
                if text == ADMIN_BUTTONS["search_user"]: start_user_search(message, "card"); return
                if text == ADMIN_BUTTONS["delete_user"]: start_user_search(message, "delete"); return
                if text == ADMIN_BUTTONS["badge_user"]: start_user_search(message, "badge"); return
                if text == ADMIN_BUTTONS["view_banned"]: show_banned_users(message); return
                if text == ADMIN_BUTTONS["unban_all"]:
                    kb = types.InlineKeyboardMarkup()
                    kb.add(types.InlineKeyboardButton("✅ بله، همه را آزاد کن", callback_data="unbanall:yes"),
                           types.InlineKeyboardButton("❌ انصراف", callback_data="unbanall:no"))
                    bot_instance.send_message(chat_id, f"⚠️ همه‌ی {banned_total()} کاربر محروم آزاد شوند؟", reply_markup=kb); return
                if text == ADMIN_BUTTONS["edit_user_report"]: start_user_search_for_edit(message); return
                if text == ADMIN_BUTTONS["unban_user"]: start_unban_flow(message); return
                if text == ADMIN_BUTTONS["global_stats"]: show_global_stats(message); return
                if text == ADMIN_BUTTONS["toggle_autoban"]:
                    new_val = "0" if autoban_is_enabled() else "1"
                    set_setting("autoban_enabled", new_val)
                    bot_instance.send_message(chat_id, f"🚦 محرومیت خودکار الان: <b>{'فعال' if new_val=='1' else 'غیرفعال'}</b>", reply_markup=admin_kb()); return
                if text == ADMIN_BUTTONS["back"]: bot_instance.send_message(chat_id, "↩️ بازگشت به منوی اصلی:", reply_markup=main_menu_kb(uid)); return
                if text == ADMIN_BUTTONS["smart_chat"]: bot_instance.send_message(chat_id, smart_settings_text(), reply_markup=smart_settings_kb()); return
                import admin_assistant
                if admin_assistant.handle(bot_instance, message): return
                unknown = smart_chat.private_reply(message.text, SUPPORT_USERNAME, base_tone(uid) == "rude", key=(uid, uid)) if smart_pv_for(uid) else "❌ دستور ناشناخته است."
                bot_instance.send_message(chat_id, unknown, reply_markup=admin_kb()); return

            if text in ADMIN_BUTTONS.values() and is_staff(uid):
                bot_instance.send_message(chat_id, "⛔ به این بخش دسترسی نداری.", reply_markup=main_menu_kb(uid)); return

            if text == ADMIN_BUTTONS["smart_chat"] and is_staff(uid):
                bot_instance.send_message(chat_id, smart_settings_text(), reply_markup=smart_settings_kb()); return
            if is_staff(uid):               # ادمین کمکی: فقط دستورهای بخش‌های خودش
                import admin_assistant
                if admin_assistant.handle(bot_instance, message): return
            stats = smart_stats_answer(uid, message.text) if smart_pv_for(uid) else None
            if stats:
                bot_instance.send_message(chat_id, stats, reply_markup=main_menu_kb(uid))
                return
            if smart_pv_for(uid) and not smart_chat.can_reply(message.text, (uid, uid)):
                log_parse_miss(text)        # ادمین با /misses می‌بیند چه چیزهایی را نفهمیدیم
            if not is_staff(uid):           # «با من بی‌ادب/مودب باش»
                import admin_assistant
                if admin_assistant.handle(bot_instance, message): return
            unknown = (smart_chat.private_reply(message.text, SUPPORT_USERNAME, base_tone(uid) == "rude", key=(uid, uid)) if smart_pv_for(uid)
                       else "❌ دستور را از منو انتخاب کن یا /help را بزن.")
            bot_instance.send_message(chat_id, unknown, reply_markup=main_menu_kb(uid))
        except Exception as e:
            print(f"handler error: {e!r}")
            bot_instance.send_message(message.chat.id, "❌ مشکلی پیش آمد. لطفاً دوباره تلاش کن.")

    @bot_instance.message_handler(content_types=["document"])
    def on_document(message):
        try:
            if message.chat.type != "private": return      # فایل در گروه به stateهای پیوی ربط ندارد
            uid = message.from_user.id
            st = get_state(uid)
            if st and st["state"] == "restore_excel":
                if not is_admin(uid): return
                doc = message.document
                if not (doc.file_name or "").lower().endswith((".xlsx", ".xlsm")):
                    bot_instance.reply_to(message, "❌ فقط فایل اکسل ارسال کنید."); return
                if (doc.file_size or 0) > MAX_RESTORE_FILE_BYTES:
                    bot_instance.reply_to(message, "❌ حجم فایل بیش از حد مجاز (۱۵ مگابایت) است."); return
                try:
                    file_info = bot_instance.get_file(doc.file_id)
                    downloaded = bot_instance.download_file(file_info.file_path)
                    fd_, temp_name = tempfile.mkstemp(prefix=f"restore_{uid}_", suffix=".xlsx"); os.close(fd_)
                    with open(temp_name, "wb") as f: f.write(downloaded)
                    merge = st["data"].get("merge", False)
                    wipe_restore_from_workbook(temp_name, merge=merge)
                    clear_state(uid)
                    threading.Thread(target=lambda: (time_module.sleep(2), broadcast_to_all_including_banned("🔄 اطلاعات ربات بازیابی شد.\n\nلطفاً /start بزنید."))).start()
                    bot_instance.send_message(message.chat.id, f"✅ بازیابی {'ادغامی' if merge else 'کامل'} با موفقیت انجام شد.", reply_markup=admin_kb())
                    try: os.remove(temp_name)
                    except Exception: pass
                    kb = types.InlineKeyboardMarkup()
                    kb.add(types.InlineKeyboardButton("❌ نه، محرومیت خودکار اعمال نشود", callback_data="restoreautoban:no"),
                           types.InlineKeyboardButton("✅ بله، طبق این اطلاعات محروم شوند", callback_data="restoreautoban:yes"))
                    bot_instance.send_message(message.chat.id, "⚠️ این بک‌آپ ممکن است قدیمی باشد. محرومیت خودکار اعمال شود؟", reply_markup=kb)
                except Exception as e:
                    clear_state(uid)
                    bot_instance.send_message(message.chat.id, user_error(e, "بازیابی انجام نشد؛ فایل را بررسی کن."), reply_markup=admin_kb())
                return
            if is_admin(uid): bot_instance.reply_to(message, "این فایل در این مرحله استفاده نمی‌شود.")
        except Exception as e:
            print(f"handler error: {e!r}")
            bot_instance.send_message(message.chat.id, "❌ مشکلی پیش آمد. لطفاً دوباره تلاش کن.")

    @bot_instance.message_handler(content_types=["photo", "audio", "video", "voice", "sticker"])
    def non_text(message):
        if message.chat.type in ("group", "supergroup"): return
        if not access_gate(message, require_channel=False): return
        bot_instance.reply_to(message, "عزیزم من فعلاً فقط متن رو می‌فهمم 🌱 برام بنویسش.")

    # Callback handlers (همگی با try/except)
    import nudge
    nudge.register(bot_instance)

    @bot_instance.channel_post_handler(content_types=["text"], func=lambda m: get_setting("smart_channel", "0") == "1")
    def on_channel_post(message):
        smart_channel_answer(bot_instance, message)

    @bot_instance.callback_query_handler(func=lambda call: (call.data or "").startswith("smart:"))
    def cb_smart(call):
        try:
            if not is_staff(call.from_user.id):
                bot_instance.answer_callback_query(call.id, "⛔ فقط ادمین", show_alert=True); return
            key = call.data.split(":", 1)[1]
            if key == "days":
                import nudge
                nudge.next_days()
            if key in SMART_TOGGLES:
                on = get_setting(f"smart_{key}", SMART_TOGGLES[key][1]) == "1"
                set_setting(f"smart_{key}", "0" if on else "1")
            bot_instance.edit_message_reply_markup(call.message.chat.id, call.message.message_id,
                                                   reply_markup=smart_settings_kb())
            bot_instance.answer_callback_query(call.id, "✅ ذخیره شد")
        except Exception as e:
            bot_instance.answer_callback_query(call.id, user_error(e), show_alert=True)

    @bot_instance.callback_query_handler(func=lambda call: call.data.startswith("lbs:"))
    def cb_leaderboard_scope(call):
        try:
            uid = call.from_user.id
            if not is_allowed(uid) and not is_staff(uid):
                bot_instance.answer_callback_query(call.id, "⛔ دسترسی ندارید.", show_alert=True); return
            scope = call.data.split(":", 1)[1]
            if scope not in ("a", "b"):
                if not scope.lstrip("-").isdigit() or not can_view_group_scope(uid, int(scope)):
                    bot_instance.answer_callback_query(call.id, "⛔ عضو این گروه نیستی.", show_alert=True); return
            bot_instance.answer_callback_query(call.id)
            try:
                bot_instance.edit_message_text(leaderboard_intro_text(scope), chat_id=call.message.chat.id,
                                               message_id=call.message.message_id,
                                               reply_markup=leaderboard_inline(uid, scope))
            except Exception:
                pass
        except Exception as e:
            bot_instance.answer_callback_query(call.id, user_error(e), show_alert=True)

    @bot_instance.callback_query_handler(func=lambda call: (call.data or "").startswith("mg:"))
    def cb_main_group(call):
        try:
            uid = call.from_user.id
            arg = call.data.split(":", 1)[1]
            if arg == "menu":
                bot_instance.answer_callback_query(call.id)
                bot_instance.send_message(call.message.chat.id, my_group_text(uid), reply_markup=my_group_kb(uid)); return
            if not arg.lstrip("-").isdigit() or not set_user_main_group(uid, int(arg)):
                bot_instance.answer_callback_query(call.id, "⛔ عضو این گروه نیستی.", show_alert=True); return
            bot_instance.answer_callback_query(call.id, "✅ گروه اصلی تغییر کرد")
            try:
                bot_instance.edit_message_text(my_group_text(uid), chat_id=call.message.chat.id,
                                               message_id=call.message.message_id, reply_markup=my_group_kb(uid))
            except Exception:
                pass
        except Exception as e:
            bot_instance.answer_callback_query(call.id, user_error(e), show_alert=True)

    @bot_instance.callback_query_handler(func=lambda call: (call.data or "").startswith("pf:"))
    def cb_profile(call):
        try:
            handle_profile_callback(call)
        except Exception as e:
            bot_instance.answer_callback_query(call.id, user_error(e), show_alert=True)

    @bot_instance.callback_query_handler(func=lambda call: call.data.startswith("lb:"))
    def cb_leaderboard(call):
        try:
            uid = call.from_user.id
            if not is_allowed(uid) and not is_staff(uid):
                bot_instance.answer_callback_query(call.id, "⛔ دسترسی ندارید.", show_alert=True); return
            parts = call.data.split(":")
            if len(parts) == 2:      # فرمت قدیمی: lb:kind → کل ربات
                scope, kind = "a", parts[1]
            else:
                scope, kind = parts[1], parts[2]
            chat_id = None
            if scope == "b":          # هم گروه(های) خودش، هم کل ربات
                texts = [t for g in user_member_groups(uid) for t in leaderboard_text(kind, chat_id=int(g["chat_id"]), viewer_id=uid)]
                texts.extend(leaderboard_text(kind, viewer_id=uid))
                bot_instance.answer_callback_query(call.id)
                for i, t in enumerate(texts):
                    bot_instance.send_message(call.message.chat.id, t,
                                              reply_markup=main_menu_kb(uid) if i == len(texts) - 1 else None)
                return
            if scope != "a":
                if not scope.lstrip("-").isdigit() or not can_view_group_scope(uid, int(scope)):
                    bot_instance.answer_callback_query(call.id, "⛔ عضو این گروه نیستی.", show_alert=True); return
                chat_id = int(scope)
            texts = leaderboard_text(kind, chat_id=chat_id, viewer_id=uid)
            bot_instance.answer_callback_query(call.id)
            for i, t in enumerate(texts):
                bot_instance.send_message(call.message.chat.id, t,
                                          reply_markup=main_menu_kb(uid) if i == len(texts) - 1 else None)
        except Exception as e:
            bot_instance.answer_callback_query(call.id, user_error(e), show_alert=True)

    @bot_instance.callback_query_handler(func=lambda call: (call.data or "").split(":")[0] in ("bu", "uc", "ub", "udel", "unbanallask"))
    def cb_user_admin(call):
        try:
            if not is_admin(call.from_user.id):
                bot_instance.answer_callback_query(call.id, "⛔ فقط ادمین", show_alert=True); return
            parts = call.data.split(":")
            kind = parts[0]; chat_id = call.message.chat.id; mid = call.message.message_id
            if kind == "unbanallask":
                kb = types.InlineKeyboardMarkup()
                kb.row(types.InlineKeyboardButton("✅ بله، همه آزاد شوند", callback_data="unbanall:yes"),
                       types.InlineKeyboardButton("❌ انصراف", callback_data="unbanall:no"))
                bot_instance.answer_callback_query(call.id)
                bot_instance.send_message(chat_id, f"⚠️ همه‌ی {banned_total()} کاربر محروم آزاد شوند؟", reply_markup=kb); return
            if kind == "bu":      # آزادسازی از داخل لیست محرومان
                target, page = int(parts[1]), int(parts[2])
                set_user_ban(target, False, banned_by=call.from_user.id)
                try: bot_instance.send_message(target, "✅ محرومیت شما برداشته شد. می‌توانی دوباره از ربات استفاده کنی.")
                except Exception: pass
                audit(call.from_user.id, "manual_unban", target, "banned list")
                bot_instance.answer_callback_query(call.id, "✅ آزاد شد")
                text, kb = banned_page_view(page)
                bot_instance.edit_message_text(text, chat_id, mid, reply_markup=kb); return
            if kind == "uc":
                r = get_user(int(parts[1]))
                bot_instance.answer_callback_query(call.id)
                if not r: bot_instance.send_message(chat_id, "❌ کاربر پیدا نشد."); return
                bot_instance.send_message(chat_id, user_card_text(r), reply_markup=user_card_kb(r)); return
            if kind == "ub":      # محروم/آزاد از کارت کاربر
                target = int(parts[1]); r = get_user(target)
                if not r: bot_instance.answer_callback_query(call.id, "❌ کاربر پیدا نشد.", show_alert=True); return
                if int(r["is_banned"] or 0) == 1:
                    set_user_ban(target, False, banned_by=call.from_user.id)
                    try: bot_instance.send_message(target, "✅ محرومیت شما برداشته شد.")
                    except Exception: pass
                    note = "✅ آزاد شد"
                else:
                    if is_staff(target): bot_instance.answer_callback_query(call.id, "ادمین را نمی‌شود محروم کرد.", show_alert=True); return
                    until = (today() + timedelta(days=get_auto_ban_days())).isoformat()
                    set_user_ban(target, True, reason="محرومیت توسط ادمین", banned_by=call.from_user.id, banned_until=until)
                    try: bot_instance.send_message(target, f"⛔ <b>دسترسی شما موقتاً متوقف شد</b>\n\nپایان محرومیت: <b>{to_jalali_str(until)}</b>")
                    except Exception: pass
                    note = "⛔ محروم شد"
                bot_instance.answer_callback_query(call.id, note)
                r = get_user(target)
                bot_instance.edit_message_text(user_card_text(r), chat_id, mid, reply_markup=user_card_kb(r)); return
            if kind == "udel":
                action, target = parts[1], int(parts[2])
                if action == "no":
                    bot_instance.answer_callback_query(call.id)
                    bot_instance.edit_message_text("↩️ انصراف شد.", chat_id, mid); return
                if action == "ask":
                    r = get_user(target)
                    bot_instance.answer_callback_query(call.id)
                    if not r: bot_instance.send_message(chat_id, "❌ کاربر پیدا نشد."); return
                    bot_instance.send_message(chat_id, delete_confirm_text(r), reply_markup=delete_confirm_kb(target)); return
                if action in ("full", "perm"):
                    ok, msg = delete_user_account(target, call.from_user.id, block=(action == "perm"))
                    bot_instance.answer_callback_query(call.id, "✅ حذف شد" if ok else "❌", show_alert=not ok)
                    bot_instance.edit_message_text(
                        (f"🗑 کاربر <code>{target}</code> حذف شد" + (" و مسدود ماند." if action == "perm" else ".")) if ok else f"❌ {msg}",
                        chat_id, mid)
                    return
            bot_instance.answer_callback_query(call.id)
        except Exception as e:
            bot_instance.answer_callback_query(call.id, user_error(e), show_alert=True)

    @bot_instance.callback_query_handler(func=lambda call: (call.data or "").startswith("bg:"))
    def cb_badge(call):
        try:
            if not is_admin(call.from_user.id):
                bot_instance.answer_callback_query(call.id, "⛔ فقط ادمین", show_alert=True); return
            parts = call.data.split(":")
            action, target = parts[1], int(parts[2]); chat_id = call.message.chat.id
            if not user_exists(target):
                bot_instance.answer_callback_query(call.id, "❌ کاربر پیدا نشد.", show_alert=True); return
            if action == "ask":
                bot_instance.answer_callback_query(call.id); badge_prompt(chat_id, target); return
            if action == "txt":
                set_state(call.from_user.id, "admin_badge_text", {"target": target})
                bot_instance.answer_callback_query(call.id)
                bot_instance.send_message(chat_id, f"✏️ متن برچسب را بفرست (حداکثر {BADGE_MAX_LEN} حرف؛ ایموجی هم می‌شود).\nبرای حذف برچسب: -\n\nبرای لغو: /cancel"); return
            if action == "set":
                idx = int(parts[3])
                if not (0 <= idx < len(BADGE_PRESETS)): bot_instance.answer_callback_query(call.id); return
                set_badge(target, BADGE_PRESETS[idx], call.from_user.id); note = "✅ برچسب ثبت شد"
            elif action == "del":
                set_badge(target, "", call.from_user.id); note = "🗑 برچسب حذف شد"
            else:
                bot_instance.answer_callback_query(call.id); return
            bot_instance.answer_callback_query(call.id, note)
            r = get_user(target)
            bot_instance.edit_message_text(f"{note}\n\n{user_display_html(r)}{badge_html(target)}", chat_id, call.message.message_id)
        except Exception as e:
            bot_instance.answer_callback_query(call.id, user_error(e), show_alert=True)

    @bot_instance.callback_query_handler(func=lambda call: (call.data or "").startswith("nk:"))
    def cb_nickname_admin(call):
        try:
            if not is_admin(call.from_user.id):
                bot_instance.answer_callback_query(call.id, "⛔ فقط ادمین", show_alert=True); return
            parts = call.data.split(":")
            action, target = parts[1], int(parts[2])
            if action != "del" or not user_exists(target):
                bot_instance.answer_callback_query(call.id, "❌ کاربر پیدا نشد.", show_alert=True); return
            old = get_nickname(target)
            db_exec("UPDATE users SET display_nickname='' WHERE user_id=?", (target,))
            audit(call.from_user.id, "nickname_clear", target, old)
            bot_instance.answer_callback_query(call.id, "🧹 اسم مستعار حذف شد")
            r = get_user(target)
            try:
                bot_instance.edit_message_text(user_card_text(r), call.message.chat.id, call.message.message_id,
                                               reply_markup=user_card_kb(r))
            except Exception:
                pass
            try:
                bot_instance.send_message(target, "ℹ️ اسم مستعار تو در رتبه‌بندی‌ها توسط ادمین حذف شد. می‌توانی از «⚙️ تنظیمات ← 🎭 اسم مستعار در رتبه‌بندی» اسم مناسب دیگری بگذاری.")
            except Exception:
                pass
        except Exception as e:
            bot_instance.answer_callback_query(call.id, user_error(e), show_alert=True)

    @bot_instance.callback_query_handler(func=lambda call: (call.data or "").startswith("bdur:"))
    def cb_ban_duration(call):
        try:
            if not is_admin(call.from_user.id):
                bot_instance.answer_callback_query(call.id, "⛔ فقط ادمین", show_alert=True); return
            _, action, arg = call.data.split(":")
            chat_id, mid = call.message.chat.id, call.message.message_id
            bot_instance.answer_callback_query(call.id)
            if action == "keep":
                bot_instance.edit_message_text("🔒 مدت جدید فقط برای محرومیت‌های بعدی اعمال می‌شود. محرومان فعلی تغییری نکردند.", chat_id, mid); return
            days = int(arg)
            changed, released = apply_ban_duration_to_current(days, call.from_user.id)
            bot_instance.edit_message_text(
                f"✅ اعمال شد.\n\n🔄 تاریخ پایان عوض شد: <b>{changed}</b> نفر\n🔓 آزاد شدند (مدت‌شان تمام شده بود): <b>{released}</b> نفر", chat_id, mid)
        except Exception as e:
            bot_instance.answer_callback_query(call.id, user_error(e), show_alert=True)

    @bot_instance.callback_query_handler(func=lambda call: call.data.startswith("unban:"))
    def cb_unban(call):
        try:
            if not is_admin(call.from_user.id): bot_instance.answer_callback_query(call.id, "⛔ فقط ادمین", show_alert=True); return
            target_id = int(call.data.split(":")[1])
            set_user_ban(target_id, False, banned_by=call.from_user.id)
            try: bot_instance.send_message(target_id, "✅ محرومیت شما برداشته شد.")
            except: pass
            bot_instance.answer_callback_query(call.id, f"✅ کاربر {target_id} آزاد شد.")
            bot_instance.edit_message_reply_markup(call.message.chat.id, call.message.message_id, reply_markup=None)
            u = get_user(target_id)
            bot_instance.send_message(call.message.chat.id, f"✅ کاربر <b>{user_display_html(u) if u else target_id}</b> از محرومیت آزاد شد.", reply_markup=admin_kb())
            audit(call.from_user.id, "manual_unban", target_id, "via inline button")
        except Exception as e:
            bot_instance.answer_callback_query(call.id, user_error(e), show_alert=True)

    @bot_instance.callback_query_handler(func=lambda call: call.data.startswith("unbanall:"))
    def cb_unban_all(call):
        try:
            if not is_admin(call.from_user.id): bot_instance.answer_callback_query(call.id, "⛔ دسترسی نداری.", show_alert=True); return
            choice = call.data.split(":")[1]
            if choice == "no":
                bot_instance.edit_message_text("✅ لغو شد.", chat_id=call.message.chat.id, message_id=call.message.message_id)
                bot_instance.answer_callback_query(call.id)
                return
            n = unban_all_users(call.from_user.id)
            bot_instance.edit_message_text(f"✅ {n} کاربر آزاد شدند.", chat_id=call.message.chat.id, message_id=call.message.message_id)
            bot_instance.answer_callback_query(call.id)
        except Exception as e:
            bot_instance.answer_callback_query(call.id, user_error(e), show_alert=True)

    @bot_instance.callback_query_handler(func=lambda call: call.data.startswith("bpage:"))
    def cb_banned_page(call):
        try:
            if not is_admin(call.from_user.id): bot_instance.answer_callback_query(call.id, "⛔ دسترسی نداری.", show_alert=True); return
            page = int(call.data.split(":")[1])
            bot_instance.answer_callback_query(call.id)
            text, kb = banned_page_view(page)
            bot_instance.edit_message_text(text, call.message.chat.id, call.message.message_id, reply_markup=kb)
        except Exception as e:
            bot_instance.answer_callback_query(call.id, user_error(e), show_alert=True)

    @bot_instance.callback_query_handler(func=lambda call: call.data.startswith("ubstage:"))
    def cb_unban_stage(call):
        try:
            if not is_admin(call.from_user.id): bot_instance.answer_callback_query(call.id, "⛔ دسترسی نداری.", show_alert=True); return
            target_id = int(call.data.split(":")[1])
            st = get_state(call.from_user.id) or {"state": "admin_unban_search", "data": {}}
            staged = set((st["data"] or {}).get("staged", []))
            if target_id in staged: staged.discard(target_id)
            else: staged.add(target_id)
            st["data"]["staged"] = list(staged)
            set_state(call.from_user.id, "admin_unban_search", st["data"])
            kb = types.InlineKeyboardMarkup(row_width=1)
            if call.message.reply_markup:
                for row in call.message.reply_markup.keyboard:
                    for btn in row:
                        if btn.callback_data and btn.callback_data.startswith("ubstage:"):
                            rid = int(btn.callback_data.split(":")[1])
                            label = btn.text.replace("✅ ", "")
                            kb.add(types.InlineKeyboardButton(f"{'✅ ' if rid in staged else ''}{label}", callback_data=f"ubstage:{rid}"))
            if staged: kb.add(types.InlineKeyboardButton(f"✅ ارسال و آزادسازی ({len(staged)} نفر)", callback_data="ubsend"))
            bot_instance.edit_message_reply_markup(call.message.chat.id, call.message.message_id, reply_markup=kb)
            bot_instance.answer_callback_query(call.id)
        except Exception as e:
            bot_instance.answer_callback_query(call.id, user_error(e), show_alert=True)

    @bot_instance.callback_query_handler(func=lambda call: call.data == "ubsend")
    def cb_unban_send(call):
        try:
            if not is_admin(call.from_user.id): bot_instance.answer_callback_query(call.id, "⛔ دسترسی نداری.", show_alert=True); return
            st = get_state(call.from_user.id)
            staged = (st["data"].get("staged") if st else None) or []
            if not staged: bot_instance.answer_callback_query(call.id, "❌ لیست خالی است.", show_alert=True); return
            for target_id in staged: set_user_ban(int(target_id), False, banned_by=call.from_user.id)
            clear_state(call.from_user.id)
            bot_instance.edit_message_text(f"✅ {len(staged)} کاربر آزاد شدند.", chat_id=call.message.chat.id, message_id=call.message.message_id)
            bot_instance.answer_callback_query(call.id)
        except Exception as e:
            bot_instance.answer_callback_query(call.id, user_error(e), show_alert=True)

    @bot_instance.callback_query_handler(func=lambda call: call.data.startswith("restoreautoban:"))
    def cb_restore_autoban(call):
        try:
            if not is_admin(call.from_user.id): bot_instance.answer_callback_query(call.id, "⛔ دسترسی نداری.", show_alert=True); return
            choice = call.data.split(":")[1]
            if choice == "no":
                set_setting("autoban_enabled", "0")
                text = "🚦 محرومیت خودکار غیرفعال شد."
            else:
                set_setting("autoban_enabled", "1")
                text = "🚦 محرومیت خودکار فعال ماند/شد."
            bot_instance.edit_message_text(text, chat_id=call.message.chat.id, message_id=call.message.message_id)
            bot_instance.answer_callback_query(call.id)
        except Exception as e:
            bot_instance.answer_callback_query(call.id, user_error(e), show_alert=True)

    @bot_instance.callback_query_handler(func=lambda call: (call.data or "").startswith("rs:"))
    def cb_reset_levels(call):
        try:
            uid = call.from_user.id
            if not is_admin(uid):
                bot_instance.answer_callback_query(call.id, "⛔ دسترسی نداری.", show_alert=True); return
            chat_id, mid = call.message.chat.id, call.message.message_id
            parts = call.data.split(":")
            act = parts[1]

            def edit(text, kb):
                try:
                    bot_instance.edit_message_text(text, chat_id=chat_id, message_id=mid, reply_markup=kb)
                except Exception as e:
                    if "not modified" not in str(e).lower():
                        raise

            if act == "x":
                clear_state(uid)
                edit("✅ ریست لغو شد.", None)
                bot_instance.answer_callback_query(call.id); return

            st = get_state(uid)
            if not st or st["state"] != "reset_pick":
                bot_instance.answer_callback_query(call.id, "⌛ این منو منقضی شده؛ دوباره «ریست ربات» را بزن.", show_alert=True); return
            data = st["data"]
            data.setdefault("sel", []); data.setdefault("groups", []); data.setdefault("all_groups", True)

            if act == "t":
                key = parts[2]
                if key in RESET_LABEL:
                    cur = set(data["sel"])
                    cur.symmetric_difference_update({key})
                    data["sel"] = [k for k, _, _ in RESET_CATS if k in cur]
            elif act == "p":
                data["sel"] = list(RESET_PRESETS.get(parts[2], []))
                data["all_groups"] = True; data["groups"] = []
                bot_instance.answer_callback_query(call.id, RESET_PRESET_TITLE.get(parts[2], ""))
                set_state(uid, "reset_pick", data)
                edit(reset_menu_text(data), reset_menu_kb(data)); return
            elif act == "next":
                if not data["sel"]:
                    bot_instance.answer_callback_query(call.id, "حداقل یک مورد را انتخاب کن.", show_alert=True); return
                if set(data["sel"]) & RESET_SCOPED:
                    data["step"] = "groups"
                    set_state(uid, "reset_pick", data)
                    edit(reset_groups_text(data), reset_groups_kb(data))
                else:
                    data["step"] = "confirm"
                    set_state(uid, "reset_pick", data)
                    edit(reset_confirm_text(data), reset_confirm_kb())
                bot_instance.answer_callback_query(call.id); return
            elif act == "ga":
                data["all_groups"] = True; data["groups"] = []
                set_state(uid, "reset_pick", data)
                edit(reset_groups_text(data), reset_groups_kb(data))
                bot_instance.answer_callback_query(call.id); return
            elif act == "g":
                cid = int(parts[2])
                cur = {int(c) for c in data["groups"]}
                cur.symmetric_difference_update({cid})
                data["groups"] = sorted(cur)
                data["all_groups"] = not cur
                set_state(uid, "reset_pick", data)
                edit(reset_groups_text(data), reset_groups_kb(data))
                bot_instance.answer_callback_query(call.id); return
            elif act == "next2":
                if not data["all_groups"] and not data["groups"]:
                    bot_instance.answer_callback_query(call.id, "حداقل یک گروه را انتخاب کن.", show_alert=True); return
                data["step"] = "confirm"
                set_state(uid, "reset_pick", data)
                edit(reset_confirm_text(data), reset_confirm_kb())
                bot_instance.answer_callback_query(call.id); return
            elif act == "back":
                data["step"] = "menu"
                set_state(uid, "reset_pick", data)
                edit(reset_menu_text(data), reset_menu_kb(data))
                bot_instance.answer_callback_query(call.id); return
            elif act == "ok":
                sel = set(data["sel"])
                if not sel:
                    bot_instance.answer_callback_query(call.id, "چیزی انتخاب نشده.", show_alert=True); return
                bot_instance.answer_callback_query(call.id, "⏳ در حال پاک‌سازی…")
                try:   # بک‌آپ قبل از هر پاک‌سازی
                    bot_instance.send_document(chat_id, (f"before_reset_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx", export_excel_bytes()),
                                               caption="💾 بک‌آپ قبل از ریست")
                except Exception as e:
                    print(f"[reset] backup failed: {e}")
                notify_ids = []
                if "users" in sel:   # لیست کاربران باید قبل از پاک شدن گرفته شود
                    notify_ids = [int(r["user_id"]) for r in (db_exec("SELECT user_id FROM users", fetchall=True) or [])]
                chats = None if data["all_groups"] else [int(c) for c in data["groups"]]
                counts = reset_selective(sel, chats)
                audit(uid, "reset", None, f"sel={sorted(sel)} chats={'all' if chats is None else chats}")
                clear_state(uid)
                done = ["✅ <b>ریست انجام شد</b>", "━━━━━━━━━━━━━━"]
                done += [f"• {RESET_LABEL[k]}" for k, _, _ in RESET_CATS if k in sel]
                if counts:
                    done += ["", "🔢 ردیف‌های پاک‌شده: " + "، ".join(f"{t}={n}" for t, n in counts.items() if n)]
                edit("\n".join(done), None)
                if notify_ids:
                    def _notify_reset(ids=notify_ids):
                        for _uid in ids:
                            try:
                                bot_instance.send_message(_uid, "🔄 ربات ریست شد. لطفاً /start بزنید.")
                            except Exception:
                                pass
                            time_module.sleep(0.03)
                    threading.Thread(target=_notify_reset, daemon=True).start()
                return

            set_state(uid, "reset_pick", data)
            edit(reset_menu_text(data), reset_menu_kb(data))
            bot_instance.answer_callback_query(call.id)
        except Exception as e:
            try: bot_instance.answer_callback_query(call.id, user_error(e), show_alert=True)
            except Exception: pass

    @bot_instance.callback_query_handler(func=lambda call: call.data == "back_to_admin")
    def cb_back_to_admin(call):
        try:
            if not is_admin(call.from_user.id): bot_instance.answer_callback_query(call.id, "⛔ دسترسی نداری.", show_alert=True); return
            bot_instance.edit_message_reply_markup(call.message.chat.id, call.message.message_id, reply_markup=None)
            bot_instance.send_message(call.message.chat.id, "🛠 پنل ادمین:", reply_markup=admin_kb())
            bot_instance.answer_callback_query(call.id)
        except Exception as e:
            bot_instance.answer_callback_query(call.id, user_error(e), show_alert=True)

    @bot_instance.callback_query_handler(func=lambda call: call.data.startswith("test_subject:"))
    def cb_test_subject(call):
        try:
            subject_id = int(call.data.split(":", 1)[1])
            row = db_exec("SELECT name FROM subjects WHERE rowid=?", (subject_id,), fetchone=True)
            if not row:
                bot_instance.answer_callback_query(call.id, "❌ درس پیدا نشد", show_alert=True)
                return
            subject = row["name"]
            set_state(call.from_user.id, "test_count", {"subject": subject})
            bot_instance.send_message(call.message.chat.id, f"📝 تعداد تست درس {html.escape(subject)} را بفرست. مثال: 250\n\nبرای لغو: /cancel")
            bot_instance.answer_callback_query(call.id)
        except Exception as e:
            bot_instance.answer_callback_query(call.id, user_error(e), show_alert=True)

    @bot_instance.callback_query_handler(func=lambda call: call.data == "test_new_subject")
    def cb_test_new_subject(call):
        try:
            set_state(call.from_user.id, "test_subject", {})
            bot_instance.send_message(call.message.chat.id, "📝 نام درس جدید را بفرست.\n\nبرای لغو: /cancel")
            bot_instance.answer_callback_query(call.id)
        except Exception as e:
            bot_instance.answer_callback_query(call.id, user_error(e), show_alert=True)


    @bot_instance.callback_query_handler(func=lambda call: call.data == "ug:file")
    def cb_user_guide_file(call):
        try:
            uid = call.from_user.id
            if not (is_staff(uid) or is_allowed(uid)):
                bot_instance.answer_callback_query(call.id, "⛔ دسترسی نداری.", show_alert=True)
                return
            bot_instance.answer_callback_query(call.id, "📄 در حال ارسال فایل…")
            send_user_guide(call.message.chat.id)
        except Exception as e:
            print(f"handler error: {e!r}")

    @bot_instance.callback_query_handler(func=lambda call: call.data == "myrep:pdf")
    def cb_my_report_pdf(call):
        uid = call.from_user.id
        chat_id = call.message.chat.id
        try:
            if profile_report is None:
                bot_instance.answer_callback_query(call.id, "❌ این بخش در دسترس نیست.", show_alert=True); return
            if not is_allowed(uid) and not is_staff(uid):
                bot_instance.answer_callback_query(call.id, "⛔ دسترسی ندارید.", show_alert=True); return
            last = _pdf_last.get(uid, 0.0)
            if time_module.time() - last < _PDF_COOLDOWN:
                bot_instance.answer_callback_query(call.id, "⏳ چند ثانیه صبر کن؛ گزارش قبلی در حال ساخت است.", show_alert=True); return
            _pdf_last[uid] = time_module.time()
            bot_instance.answer_callback_query(call.id, "⏳ در حال ساخت گزارش…")
            wait_msg = bot_instance.send_message(chat_id, "⏳ در حال ساخت گزارش کامل PDF... چند ثانیه صبر کن.")
            fd_, path = tempfile.mkstemp(prefix=f"study_report_{uid}_", suffix=".pdf"); os.close(fd_)
            try:
                with _pdf_sem:
                    build_user_pdf(uid, path)
                fname = f"گزارش-عملکرد-{to_jalali(today())}.pdf"
                with open(path, "rb") as fh:
                    bot_instance.send_document(
                        chat_id, fh, visible_file_name=fname,
                        caption="📄 گزارش کامل عملکرد شما\nشامل گزارش‌های مطالعه، نمودارها، نقاط قوت و ضعف و تحلیل آزمون‌ها.",
                        reply_markup=main_menu_kb(uid),
                    )
            finally:
                if os.path.exists(path):
                    try: os.remove(path)
                    except Exception: pass
                try: bot_instance.delete_message(chat_id, wait_msg.message_id)
                except Exception: pass
        except Exception as e:
            print(f"[profile_report] pdf error: {e}")
            try:
                bot_instance.send_message(chat_id, user_error(e, "ساخت گزارش با مشکل مواجه شد."))
            except Exception:
                pass

    @bot_instance.callback_query_handler(func=lambda call: call.data.startswith("cast:"))
    def cb_broadcast_confirm(call):
        try:
            uid = call.from_user.id
            if not is_admin(uid):
                bot_instance.answer_callback_query(call.id, "⛔ دسترسی نداری.", show_alert=True)
                return
            st = get_state(uid)
            if not st or st["state"] != "broadcast_confirm":
                bot_instance.answer_callback_query(call.id, "این درخواست منقضی شده است.", show_alert=True)
                return
            clear_state(uid)                                   # قبل از ارسال؛ دو بار کلیک = یک بار ارسال
            chat_id = call.message.chat.id
            try: bot_instance.edit_message_reply_markup(chat_id, call.message.message_id, reply_markup=None)
            except Exception: pass
            if call.data != "cast:ok":
                bot_instance.answer_callback_query(call.id, "لغو شد.")
                bot_instance.send_message(chat_id, "✅ ارسال همگانی لغو شد.", reply_markup=admin_kb())
                return
            bot_instance.answer_callback_query(call.id, "⏳ در حال ارسال...")
            sent, failed = broadcast_to_all(st["data"].get("html", ""))
            bot_instance.send_message(chat_id, f"✅ ارسال شد.\n\n👥 موفق: {sent}\n❌ ناموفق: {failed}", reply_markup=admin_kb())
        except Exception as e:
            print(f"cb_broadcast_confirm error: {e}")

    @bot_instance.callback_query_handler(func=lambda call: call.data == "noop")
    def cb_noop(call):
        bot_instance.answer_callback_query(call.id)
