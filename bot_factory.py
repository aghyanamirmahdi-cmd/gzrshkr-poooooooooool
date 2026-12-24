# -*- coding: utf-8 -*-
"""
بخش «ساخت ربات من»

جریان کار:
  کاربر ← «🤖 ساخت ربات من» (یا /mybot) ← خواندن قیمت و شماره کارت ← ارسال توکن ربات (از BotFather)
        ← واریز و ارسال عکس فیش ← فیش با دکمه‌های تایید/رد برای ادمین‌های ربات اصلی می‌رود
        ← با تایید ادمین، یک نسخه‌ی مستقل از همین ربات (توکن، دیتابیس و ادمین جدا) اجرا می‌شود
          و خریدار ادمین کامل ربات خودش می‌شود.

هر ربات ساخته‌شده یک پروسه‌ی جدا با متغیرهای محیطی اختصاصی است؛ بنابراین داده‌ی هیچ ربات‌ی با دیگری قاطی نمی‌شود.

محصولات قابل فروش (PRODUCTS):
  • study    ← «ربات مطالعه و رتبه‌بندی»  (همین ربات؛ python main.py)
  • uploader ← «کتابخانه اپلودی هوشمند»   (python -m uploader_bot.main)
  • shop     ← «ربات فروشگاهی»             (python -m shop_bot.main)
هر محصول قیمت جدا دارد که ادمین از «💳 تنظیمات فروش ربات» تغییر می‌دهد.
"""

import html
import os
import hmac
import hashlib
import base64
import re
import signal
try:
    import resource as _resource      # فقط یونیکس
except ImportError:
    _resource = None
import subprocess
import sys
import sqlite3
import threading
import time as time_module
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from typing import Optional

import requests
from telebot import types

import bot_core
import bot_guides
import token_crypto as tc
from redact import redact
import staff
from bot_core import (
    bot, db_exec, db_lock, get_setting, set_setting, set_state, get_state, clear_state,
    is_admin, ADMIN_IDS, dt_str, normalize_text, user_link, audit,
    MENU_BUTTONS, ADMIN_BUTTONS, DB_PATH, BOT_TOKEN, SUPPORT_USERNAME,
    now, parse_sub_dt, sub_remaining_text, sub_summary, to_jalali, jalali_datetime_str, _SUB_FMT,
)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ENTRY_SCRIPT = os.path.join(BASE_DIR, "main.py")
# دیتابیس و لاگ هر ربات کنار دیتابیس ربات اصلی نگه‌داری می‌شود (روی دیسک پایدار بگذارید)
CHILD_ROOT = os.path.join(os.path.dirname(os.path.abspath(DB_PATH)), "child_bots")

DEFAULT_PRICE_TOMAN = 450000        # قیمت پیش‌فرض ربات مطالعه (سازگاری با نسخه‌ی قبل)
DEFAULT_PRODUCT = "study"
PRODUCTS = {
    "study": {
        "emoji": "📚",
        "title": "ربات مطالعه و رتبه‌بندی",
        "price_key": "bot_price_toman",
        "default_price": 450000,
        "cmd": [sys.executable, ENTRY_SCRIPT],
        "db_name": "study_reports.db",
        "features": (
            "گزارش مطالعه، رتبه‌بندی، استریک، گروه‌های مطالعاتی، پنل ادمین کامل و ..."
        ),
        "after_create": "برای آموزش کامل، در پنل مدیریت دکمه‌ی «راهنمای ادمین» را بزن.\nکاربران و گروه‌هایت را از همان‌جا مدیریت کن.",
    },
    "shop": {
        "emoji": "🛍",
        "title": "ربات فروشگاهی + مینی‌اپ",
        "price_key": "bot_price_shop",
        "default_price": 650000,
        "cmd": [sys.executable, "-m", "shop_bot.main"],
        "db_name": "shop.db",
        "features": (
            "فروشگاه مستقل با دسته‌بندی و تنوع محصول، چند تصویر، سبد مشترک چت و مینی‌اپ، کد تخفیف، "
            "ثبت سفارش و کارت‌به‌کارت، پیگیری سفارش، پنل مدیریت، خروجی اکسل و بک‌آپ کامل"
        ),
        "after_create": "وارد ربات شو و /start را بزن. برای مدیریت فروشگاه /panel را بزن؛ "
                        "مینی‌اپ از دکمه‌ی «ورود به فروشگاه» باز می‌شود. برای نمایش مینی‌اپ، دامنه‌ی HTTPS سرور مادر "
                        "باید در SHOP_WEBAPP_BASE_URL تنظیم شده باشد.",
    },
    "uploader": {
        "emoji": "🗄",
        "title": "کتابخانه اپلودی هوشمند",
        "price_key": "bot_price_uploader",
        "default_price": 350000,
        "cmd": [sys.executable, "-m", "uploader_bot.main"],
        "db_name": "uploader.db",
        "features": (
            "ربات آپلود و دسته‌بندی فایل با پوشه‌های تو‌در‌تو، جستجو، دریافت همه‌ی فایل‌ها، عضویت اجباری، "
            "محافظت از فایل (ضد فوروارد)، حذف خودکار، ادمین با دسترسی محدود، آمار، پیام همگانی و بکاپ؛ "
            "<b>همه‌چیز کاملاً قابل تنظیم از داخل خود ربات</b> + راهنمای کامل"
        ),
        "after_create": "وارد ربات شو، <b>/start</b> و بعد <b>/panel</b> را بزن و از «📖 راهنمای کامل» شروع کن؛ "
                        "متن‌ها، دکمه‌ها و همه‌ی تنظیمات را از «⚙️ تنظیمات ربات» عوض کن.",
    },
}
# محدودیت تلگرام: حداکثر ۱۰۰ دکمه در یک کیبورد (هر ردیف ربات فعال ۴ دکمه) و ۴۰۹۶ نویسه در هر پیام
CHILD_LIST_LIMIT = 20
SUB_DAYS = 365                      # مدت اشتراک هر ربات: ۱ سال
WARN_STEPS = (30, 7, 3, 1)          # هشدار تمدید: این تعداد روز مانده به پایان

TOKEN_RE = re.compile(r"^\d{6,}:[A-Za-z0-9_-]{30,}$")
_FA = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")
_EN = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")

# متغیرهایی که نباید از ربات اصلی به ربات‌های ساخته‌شده برسد
_STRIP_ENV = {
    "BOT_TOKEN", "ADMIN_IDS", "DB_PATH", "PORT",
    "BACKUP_CHAT_ID", "ACCESS_CHAT_ID",
    "REQUIRED_CHANNEL", "REQUIRED_CHANNEL_LINK",
    "PUNISHMENT_CHANNEL", "PUNISHMENT_CHANNEL_LINK",
}

# ---- ایزولاسیون ربات‌های فرزند ------------------------------------------------------------
# env فرزند «فهرست مجاز» است: فقط این‌ها از مادر می‌رسد و بقیه (کلید رمزگذاری، رازهای دیگر سرویس و ...) نه.
_CHILD_ENV_ALLOW = {
    "PATH", "HOME", "USER", "LOGNAME", "SHELL", "LANG", "LANGUAGE", "TZ", "TMPDIR", "TEMP", "TMP",
    "VIRTUAL_ENV", "LD_LIBRARY_PATH", "SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE",
    "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "no_proxy",
    "MPLCONFIGDIR", "XDG_CACHE_HOME", "XDG_CONFIG_HOME",
    # تنظیمات رفتاری که قبلاً از مادر به ارث می‌رسید
    "AUTO_BAN_DAYS", "AUTOBAN_AFTER_DAYS", "REPORT_BACK_DAYS", "REPORT_AHEAD_DAYS",
}
_CHILD_ENV_PREFIXES = ("LC_", "PYTHON")
_NEVER_TO_CHILD = _STRIP_ENV | {"TOKEN_ENC_KEY", "TOKEN_ENC_DECRYPT_ALL", "FORCE_RESTORE", "IS_CHILD_BOT",
                                "SUBSCRIPTION_START", "SUBSCRIPTION_END", "MAIN_BOT_USERNAME", "OWNER_ID"}


def _child_base_env() -> dict:
    """env پایه‌ی فرزند. اگر چیز لازمی جا افتاد، اسمش را در CHILD_ENV_EXTRA (با کاما) بگذار."""
    extra = {x.strip() for x in os.getenv("CHILD_ENV_EXTRA", "").split(",") if x.strip()}
    out = {}
    for k, v in os.environ.items():
        if k in _NEVER_TO_CHILD:
            continue
        if k in _CHILD_ENV_ALLOW or k in extra or k.startswith(_CHILD_ENV_PREFIXES):
            out[k] = v
    return out


def _env_int(name: str, default: int) -> int:
    try:
        return max(0, int(os.getenv(name, str(default)).strip()))
    except ValueError:
        return default


# سقف‌ها سخاوتمندانه‌اند (ربات چندصدنفره‌ی عادی به آن‌ها نمی‌رسد)؛ مقدار ۰ = بدون محدودیت
CHILD_MAX_RSS_MB = _env_int("CHILD_MAX_RSS_MB", 768)      # حافظه‌ی واقعی؛ نگهبان بررسی می‌کند (نه setrlimit)
CHILD_MAX_FILE_MB = _env_int("CHILD_MAX_FILE_MB", 1024)   # بزرگ‌ترین فایلی که فرزند می‌تواند بنویسد (دیتابیس/لاگ)
CHILD_NOFILE = _env_int("CHILD_NOFILE", 2048)             # تعداد فایل/سوکت باز
CHILD_NICE = _env_int("CHILD_NICE", 5)                    # اولویت پایین‌تر از مادر؛ مادر همیشه پاسخگو می‌ماند
_RSS_STRIKES_NEEDED = 3                                   # ۳ بررسی پشت‌سرهم (~۴۵ ثانیه) بالای سقف، نه یک اوج لحظه‌ای
_rss_strikes = {}
_rss_notified = {}


def _apply_limits():
    """داخل پروسه‌ی فرزند، قبل از اجرا (فقط syscallهای ساده؛ مثل _preexec ایمن)."""
    try:
        if _resource is not None:
            def cap(res, val):
                soft, hard = _resource.getrlimit(res)
                if hard != _resource.RLIM_INFINITY:
                    val = min(val, hard)
                _resource.setrlimit(res, (val, val))
            if CHILD_MAX_FILE_MB:
                cap(_resource.RLIMIT_FSIZE, CHILD_MAX_FILE_MB * 1024 * 1024)
            if CHILD_NOFILE:
                cap(_resource.RLIMIT_NOFILE, CHILD_NOFILE)
        if CHILD_NICE:
            os.nice(CHILD_NICE)
    except Exception:
        pass


def _rss_mb(pid: int) -> Optional[float]:
    try:
        with open(f"/proc/{pid}/status", "rb") as f:
            for line in f:
                if line.startswith(b"VmRSS:"):
                    return int(line.split()[1]) / 1024.0
    except Exception:
        pass
    return None


def _check_rss(cid: int, ch) -> bool:
    """فرزندی که مدتی طولانی بالای سقف حافظه است بسته می‌شود (نگهبان دوباره سالمش بالا می‌آورد). True = بسته شد."""
    if not CHILD_MAX_RSS_MB:
        return False
    with _procs_lock:
        p = _procs.get(cid)
    if p is None or p.poll() is not None:
        return False
    mb = _rss_mb(p.pid)
    if mb is None or mb <= CHILD_MAX_RSS_MB:
        _rss_strikes.pop(cid, None)
        return False
    _rss_strikes[cid] = _rss_strikes.get(cid, 0) + 1
    if _rss_strikes[cid] < _RSS_STRIKES_NEEDED:
        return False
    _rss_strikes.pop(cid, None)
    print(f"🧯 ربات #{cid} حافظه‌ی زیاد مصرف کرد ({mb:.0f}MB > {CHILD_MAX_RSS_MB}MB)؛ ری‌استارت شد.")
    _stop(cid)
    if time_module.time() - _rss_notified.get(cid, 0) > 3600:      # حداکثر ساعتی یک اعلان
        _rss_notified[cid] = time_module.time()
        for a in ADMIN_IDS:
            _tell_owner(a, f"🧯 ربات #{_fa(cid)} (@{_esc(ch['bot_username'])}) بیش از حد حافظه مصرف کرد "
                           f"({_fa(int(mb))}MB) و ری‌استارت شد.")
    return True


_BUY_BTN = MENU_BUTTONS["make_bot"]
_ADM_ORDERS_BTN = ADMIN_BUTTONS["bot_manage"]
_ADM_SETTINGS_BTN = ADMIN_BUTTONS["bot_settings"]
_ALL_BTNS = {_BUY_BTN, _ADM_ORDERS_BTN, _ADM_SETTINGS_BTN}
# بقیه‌ی دکمه‌های منو؛ زدنشان وسط مراحل ثبت سفارش باید مرحله را ببندد (نه اینکه به‌عنوان توکن/فیش پردازش شود)
_OTHER_BTNS = ({normalize_text(v) for v in MENU_BUTTONS.values()}
               | {normalize_text(v) for v in ADMIN_BUTTONS.values()}) - _ALL_BTNS


# =========================
# ابزارهای کوچک
# =========================
def _fa(n) -> str:
    return str(n).translate(_FA)


def _money(n: int) -> str:
    return _fa(f"{int(n):,}").replace(",", "٬")


def _esc(s) -> str:
    return html.escape(str(s or ""), quote=False)


def _digits_en(s: str) -> str:
    return (s or "").translate(_EN)


def _prod(pid) -> dict:
    return PRODUCTS.get(pid or DEFAULT_PRODUCT, PRODUCTS[DEFAULT_PRODUCT])


def _pid(pid) -> str:
    return pid if pid in PRODUCTS else DEFAULT_PRODUCT


def price_toman(pid: str = DEFAULT_PRODUCT) -> int:
    pr = _prod(pid)
    try:
        v = int(_digits_en(get_setting(pr["price_key"], str(pr["default_price"]))).replace(",", "") or 0)
        return v if v > 0 else pr["default_price"]
    except Exception:
        return pr["default_price"]


def _ptitle(pid) -> str:
    pr = _prod(pid)
    return f"{pr['emoji']} {pr['title']}"


def _row_product(row) -> str:
    try:
        return _pid(row["product"])
    except Exception:
        return DEFAULT_PRODUCT


def sales_enabled() -> bool:
    return get_setting("bot_sales_enabled", "1") != "0"


def card_number() -> str:
    return get_setting("bot_card_number", "").strip()


def card_holder() -> str:
    return get_setting("bot_card_holder", "").strip()


# روش‌های پرداخت خرید/تمدید که ادمین می‌تواند مخفی کند (کلید → نام)
PAY_METHODS = {"online": "پرداخت آنلاین", "card": "کارت‌به‌کارت", "wallet": "کیف پول"}


def hidden_pay_methods() -> set:
    return set(get_setting("bot_pay_hidden", "").split(",")) & set(PAY_METHODS)


def pay_visible(method: str) -> bool:
    return method not in hidden_pay_methods()


def toggle_pay_method(method: str):
    set_setting("bot_pay_hidden", ",".join(sorted(hidden_pay_methods() ^ {method})))


def _card_ready() -> bool:
    """کارت‌به‌کارت فقط وقتی پیشنهاد می‌شود که کارت ثبت شده و روش مخفی نباشد."""
    return bool(card_number()) and pay_visible("card")


def _fmt_card(c: str) -> str:
    d = re.sub(r"\D", "", c)
    if len(d) == 16:
        return " ".join(d[i:i + 4] for i in range(0, 16, 4))
    return c


def _support() -> str:
    return SUPPORT_USERNAME or ""


# =========================
# دیتابیس
# =========================
def init_tables():
    db_exec("""
    CREATE TABLE IF NOT EXISTS bot_orders (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        username TEXT DEFAULT '',
        first_name TEXT DEFAULT '',
        token TEXT DEFAULT '',
        bot_id INTEGER DEFAULT 0,
        bot_username TEXT DEFAULT '',
        amount INTEGER DEFAULT 0,
        receipt_file_id TEXT DEFAULT '',
        status TEXT DEFAULT 'pending',
        created_at TEXT DEFAULT '',
        decided_at TEXT DEFAULT '',
        decided_by INTEGER DEFAULT NULL
    )
    """)
    db_exec("""
    CREATE TABLE IF NOT EXISTS child_bots (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        order_id INTEGER DEFAULT NULL,
        owner_id INTEGER NOT NULL,
        owner_username TEXT DEFAULT '',
        token TEXT NOT NULL,
        bot_id INTEGER DEFAULT 0,
        bot_username TEXT DEFAULT '',
        status TEXT DEFAULT 'active',
        created_at TEXT DEFAULT '',
        expires_at TEXT DEFAULT '',
        warn_level INTEGER DEFAULT 999
    )
    """)
    bot_core.ensure_column("child_bots", "expires_at TEXT DEFAULT ''", "expires_at")
    bot_core.ensure_column("child_bots", "warn_level INTEGER DEFAULT 999", "warn_level")
    bot_core.ensure_column("bot_orders", "renew_child_id INTEGER DEFAULT NULL", "renew_child_id")
    bot_core.ensure_column("bot_orders", "product TEXT DEFAULT 'study'", "product")
    bot_core.ensure_column("bot_orders", "pay_method TEXT DEFAULT 'card'", "pay_method")   # card | wallet | voucher | online
    bot_core.ensure_column("bot_orders", "pay_nonce TEXT DEFAULT ''", "pay_nonce")        # فقط پرداخت آنلاین
    bot_core.ensure_column("child_bots", "product TEXT DEFAULT 'study'", "product")
    # ثبت گروه بک‌آپ هر ربات ساخته‌شده؛ بعد از پاک شدن دیسک از اینجا به ربات برمی‌گردد (BACKUP_CHAT_ID)
    bot_core.ensure_column("child_bots", "backup_chat_id TEXT DEFAULT ''", "backup_chat_id")
    bot_core.ensure_column("child_bots", "backup_last TEXT DEFAULT ''", "backup_last")
    bot_core.ensure_column("child_bots", "backup_interval TEXT DEFAULT ''", "backup_interval")
    # کدهای فعال‌سازی خرید سایت (هر کد یک‌بار)
    db_exec("""
    CREATE TABLE IF NOT EXISTS bot_activations (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        code_id TEXT UNIQUE NOT NULL,
        product TEXT NOT NULL,
        user_id INTEGER NOT NULL,
        status TEXT DEFAULT 'claimed',
        order_id INTEGER DEFAULT NULL,
        created_at TEXT DEFAULT ''
    )
    """)
    # ۶: فیش‌های دیده‌شده؛ یک عکس فیش فقط یک‌بار قابل استفاده است (کلید = file_unique_id تلگرام)
    db_exec("""
    CREATE TABLE IF NOT EXISTS receipt_seen (
        unique_id TEXT PRIMARY KEY,
        user_id INTEGER NOT NULL,
        kind TEXT DEFAULT '',
        created_at TEXT DEFAULT ''
    )
    """)


def _claim_order(order_id: int, new_status: str, admin_id: int) -> bool:
    """فقط یک ادمین می‌تواند سفارشِ در انتظار را تعیین تکلیف کند (جلوگیری از دوبار ساخت)."""
    with db_lock:
        cur = bot_core.conn.cursor()
        cur.execute(
            "UPDATE bot_orders SET status=?, decided_at=?, decided_by=? WHERE id=? AND status='pending'",
            (new_status, dt_str(), admin_id, order_id),
        )
        bot_core.conn.commit()
        return cur.rowcount == 1


def _get_order(order_id: int):
    return db_exec("SELECT * FROM bot_orders WHERE id=?", (order_id,), fetchone=True)


_CHAT_ID_RE = re.compile(r"^-?\d{1,20}$")


def _clean_chat(v) -> str:
    v = str(v or "").strip()
    return v if _CHAT_ID_RE.match(v) else ""


def _clean_iv(v) -> str:
    v = str(v or "").strip()
    return v if re.fullmatch(r"\d{1,10}", v) else ""


def _clean_last(v) -> str:
    v = str(v or "").replace("\x00", "").strip()
    return v[:40]


def receipt_message_unique_id(message) -> Optional[str]:
    """file_unique_id عکس/تصویر فیش (برای جلوگیری از استفاده‌ی دوباره)."""
    try:
        if message.content_type == "photo":
            return message.photo[-1].file_unique_id
        if message.content_type == "document":
            return message.document.file_unique_id
    except Exception:
        pass
    return None


def receipt_claim(unique_id: Optional[str], uid: int, kind: str) -> bool:
    """True = فیش تازه است و ثبت شد؛ False = قبلاً (توسط هر کاربری) استفاده شده."""
    if not unique_id:
        return True
    with db_lock:
        cur = bot_core.conn.cursor()
        cur.execute("INSERT OR IGNORE INTO receipt_seen (unique_id, user_id, kind, created_at) VALUES (?, ?, ?, ?)",
                    (unique_id, uid, kind, dt_str()))
        bot_core.conn.commit()
        return cur.rowcount == 1


def receipt_release(unique_id: Optional[str]):
    """اگر ثبت سفارش بعد از claim شکست خورد، فیش آزاد شود."""
    if unique_id:
        db_exec("DELETE FROM receipt_seen WHERE unique_id=?", (unique_id,))


_DUP_RECEIPT_MSG = ("❌ این عکس فیش قبلاً استفاده شده است و دوباره پذیرفته نمی‌شود.\n"
                    "اگر فیش جدیدی داری همان را بفرست؛ وگرنه /cancel بزن.")


def _token_stored(table: str, token: str, where: str = "") -> bool:
    """آیا این توکن (متن ساده) در جدول هست؟ مقدارهای رمزشده و قدیمیِ متن‌ساده هر دو بررسی می‌شوند."""
    if not token:
        return False
    for r in db_exec(f"SELECT token FROM {table} {where}", fetchall=True) or []:
        try:
            if tc.dec(r["token"]) == token:
                return True
        except tc.TokenCryptoError:
            continue
    return False


def _token_in_use(token: str) -> Optional[str]:
    if token == BOT_TOKEN:
        return "این توکنِ همین ربات است و قابل استفاده نیست."
    if _token_stored("child_bots", token):
        return "برای این توکن قبلاً ربات ساخته شده است."
    if _token_stored("bot_orders", token, "WHERE status='pending'"):
        return "برای این توکن یک سفارش در انتظار تایید وجود دارد."
    return None


# =========================
# تلگرام: بررسی توکن
# =========================
def _tg_call(token: str, method: str, **params):
    r = requests.get(f"https://api.telegram.org/bot{token}/{method}", params=params, timeout=15)
    return r.json()


def validate_token(token: str):
    """(ok, info_or_error)"""
    try:
        data = _tg_call(token, "getMe")
    except Exception:
        return False, "ارتباط با تلگرام برقرار نشد. چند لحظه بعد دوباره تلاش کن."
    if not data.get("ok"):
        return False, "این توکن معتبر نیست. دوباره از BotFather کپی کن."
    res = data["result"]
    if not res.get("is_bot"):
        return False, "این توکن مربوط به ربات نیست."
    return True, res


# =========================
# اجرای ربات‌های ساخته‌شده
# =========================
_procs = {}            # child_id -> Popen
_last_start = {}       # child_id -> time
_crash_seen = set()
_quick_fails = {}      # child_id -> تعداد کرش‌های پشت‌سرهم (کمتر از ۲ دقیقه بعد از اجرا)
_procs_lock = threading.Lock()


def _child_dir(child_id: int) -> str:
    d = os.path.join(CHILD_ROOT, str(child_id))
    os.makedirs(d, exist_ok=True)
    return d


# libc باید «قبل از fork» و در پروسه‌ی اصلی بارگذاری شود؛ import/dlopen داخل preexec_fn در پروسه‌ی چندترده
# می‌تواند روی قفل import بن‌بست (deadlock) بسازد و اجرای ربات فرزند برای همیشه گیر کند.
try:
    import ctypes as _ctypes
    try:
        _LIBC = _ctypes.CDLL("libc.so.6", use_errno=True)
    except OSError:
        _LIBC = _ctypes.CDLL(None, use_errno=True)      # musl/Alpine و بقیه‌ی توزیع‌ها
    if not hasattr(_LIBC, "prctl"):                     # مثلاً macOS
        _LIBC = None
except Exception:
    _LIBC = None


def _preexec():
    _apply_limits()
    # اگر ربات اصلی بسته شد، ربات‌های فرزند هم بسته شوند (جلوگیری از اجرای دوباره و تداخل polling)
    try:
        if _LIBC is None:
            return
        parent = os.getppid()
        _LIBC.prctl(1, int(signal.SIGTERM))             # PR_SET_PDEATHSIG
        if os.getppid() != parent:                      # والد همین حالا مرده؛ سیگنالی نمی‌آید
            os._exit(0)
    except Exception:
        pass


_main_username = None


def _main_bot_username() -> str:
    global _main_username
    if _main_username is None:
        try:
            _main_username = bot.get_me().username or ""
        except Exception:
            return ""
    return _main_username


# همه‌ی اجراها از یک ترد دائمی انجام می‌شود:
#  ۱) PR_SET_PDEATHSIG به «ترد» سازنده وصل است نه پروسه؛ اگر ربات از ترد کارگرِ تلگرام اجرا شود و آن ترد بمیرد
#     (ری‌استارت polling)، ربات فرزند هم SIGTERM می‌گیرد.
#  ۲) چون فقط یک ترد دارد، بررسی «در حال اجراست؟» اتمیک است و دو پروسه با یک توکن بالا نمی‌آید (خطای 409).
_spawner = ThreadPoolExecutor(max_workers=1, thread_name_prefix="child-spawner")


def _spawn(child, force_restore: Optional[str] = None, replace: bool = False) -> bool:
    try:
        return _spawner.submit(_spawn_impl, child, force_restore, replace).result(timeout=90)
    except Exception as e:
        print(f"❌ اجرای ربات فرزند ناموفق (spawner): {e}")
        return False


def _spawn_impl(child, force_restore: Optional[str] = None, replace: bool = False) -> bool:
    cid = int(child["id"])
    # ردیفِ ورودی ممکن است کهنه باشد (نگهبان/دکمه‌ها همزمان کار می‌کنند)؛ وضعیت تازه از دیتابیس خوانده می‌شود
    fresh = db_exec("SELECT * FROM child_bots WHERE id=?", (cid,), fetchone=True)
    if not fresh or fresh["status"] != "active":
        return False        # ادمین همین حالا متوقفش کرده یا اشتراک تمام شده؛ نباید دوباره بالا بیاید
    child = fresh
    import seller_verify
    if seller_verify.blocked(child):
        _stop(cid)
        return False
    if _is_running(cid):
        if not (force_restore or replace):
            return True
        _stop(cid)     # نگهبان همزمان یک نسخه‌ی بدون FORCE_RESTORE / با تاریخ اشتراک قدیمی بالا آورده بود
    with _procs_lock:
        _last_start[cid] = time_module.time()   # حتی اگر اجرا شکست بخورد، نگهبان هر ۱۵ ثانیه تلاش نکند
    pr = _prod(_row_product(child))
    d = _child_dir(cid)
    env = _child_base_env()
    # کلید رمزگذاری جدا برای هر ربات (مشتق از کلید مادر؛ خود کلید مادر به فرزند نمی‌رسد)
    env.pop("PHONE_ENC_KEY", None)
    master = os.getenv("PHONE_ENC_KEY", "").strip()
    if master:
        env["PHONE_ENC_KEY"] = base64.urlsafe_b64encode(
            hmac.new(master.encode(), f"child:{cid}".encode(), hashlib.sha256).digest()).decode()
    env.update({
        "BOT_TOKEN": tc.dec(child["token"]),
        "ADMIN_IDS": str(child["owner_id"]),
        "DB_PATH": os.path.join(d, pr["db_name"]),
        "MAIN_BOT_USERNAME": _main_bot_username(),
        "IS_CHILD_BOT": "1",
        "SUBSCRIPTION_START": child["created_at"] or "",
        "SUBSCRIPTION_END": child["expires_at"] or "",
        "DISABLE_WEB": "1",
        "SHOP_ID": str(cid),
        "SHOP_WEBAPP_BASE_URL": (os.getenv("SHOP_WEBAPP_BASE_URL", "").strip().rstrip("/")
                                  or os.getenv("RENDER_EXTERNAL_URL", "").strip().rstrip("/")),
        "PYTHONUNBUFFERED": "1",
    })
    try:
        bc = _clean_chat(child["backup_chat_id"])
    except Exception:
        bc = ""
    if bc:
        env["BACKUP_CHAT_ID"] = bc
    if force_restore in ("merge", "replace"):
        env["FORCE_RESTORE"] = force_restore
    else:
        env.pop("FORCE_RESTORE", None)
    if (child["owner_username"] or "").strip():
        env["SUPPORT_USERNAME"] = "@" + child["owner_username"].lstrip("@")
    log_path = os.path.join(d, "bot.log")
    try:   # لاگ بی‌انتها بزرگ نشود (دیسک پر می‌شد)
        if os.path.getsize(log_path) > 5 * 1024 * 1024:
            os.replace(log_path, log_path + ".1")
    except OSError:
        pass
    try:
        log = open(log_path, "ab")
        p = subprocess.Popen(
            pr["cmd"], cwd=BASE_DIR, env=env,
            stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, preexec_fn=_preexec,
        )
        log.close()   # پروسه‌ی فرزند نسخه‌ی خودش را دارد؛ بدون این، با هر ری‌استارت یک fd نشت می‌کرد
    except Exception as e:
        print(f"❌ اجرای ربات فرزند {cid} ناموفق: {e}")
        try:
            log.close()
        except Exception:
            pass
        return False
    with _procs_lock:
        _procs[cid] = p
        _last_start[cid] = time_module.time()
    cur = db_exec("SELECT status FROM child_bots WHERE id=?", (cid,), fetchone=True)
    if not cur or cur["status"] != "active":    # در فاصله‌ی اجرا، ادمین «توقف» را زده بود؛ پروسه‌ی یتیم نماند
        _stop(cid)
        return False
    print(f"🤖 ربات ساخته‌شده #{cid} [{_row_product(child)}] (@{child['bot_username']}) اجرا شد؛ pid={p.pid}")
    return True


def _reset_backoff(cid: int):
    """بعد از دخالت دستی ادمین (اجرا/ریستارت/تمدید/بازیابی) شمارنده‌ی کرش و زمان‌بندی نگهبان صفر شود."""
    with _procs_lock:
        _last_start.pop(cid, None)
        _quick_fails.pop(cid, None)
        _crash_seen.discard(cid)


def _is_running(cid: int) -> bool:
    with _procs_lock:
        p = _procs.get(cid)
    return p is not None and p.poll() is None


def _stop(cid: int):
    with _procs_lock:
        p = _procs.pop(cid, None)
    if p and p.poll() is None:
        try:
            p.terminate()
            p.wait(timeout=8)
        except Exception:
            try:
                p.kill()
                p.wait(timeout=5)     # بدون wait پروسه‌ی کشته‌شده زامبی می‌ماند
            except Exception:
                pass


def _sub_over(ch) -> bool:
    end = parse_sub_dt(ch["expires_at"])
    return bool(end and now() >= end)


def _tell_owner(owner_id: int, text: str):
    try:
        bot.send_message(owner_id, text)
    except Exception:
        pass


def _expire(ch):
    cid = int(ch["id"])
    _stop(cid)
    db_exec("UPDATE child_bots SET status='expired' WHERE id=?", (cid,))
    print(f"⛔ اشتراک ربات #{cid} تمام شد و متوقف شد.")
    _tell_owner(
        ch["owner_id"],
        f"⛔ <b>اشتراک ربات @{_esc(ch['bot_username'])} تمام شد</b> و ربات خاموش شد.\n\n"
        "اطلاعاتش نگه‌داری می‌شود. با /mybot و دکمه‌ی «تمدید» اشتراک را یک سال دیگر تمدید کن؛ "
        "بعد از تایید فیش، ربات با همان اطلاعات دوباره روشن می‌شود.")
    for a in ADMIN_IDS:
        _tell_owner(a, f"⛔ اشتراک ربات #{_fa(cid)} (@{_esc(ch['bot_username'])}) تمام شد و متوقف شد.")


def _maybe_warn(ch, end):
    left_days = (end - now()).total_seconds() / 86400
    level = next((t for t in sorted(WARN_STEPS) if left_days <= t), None)
    if level is None or level >= int(ch["warn_level"] if ch["warn_level"] is not None else 999):
        return
    db_exec("UPDATE child_bots SET warn_level=? WHERE id=?", (level, ch["id"]))
    _tell_owner(
        ch["owner_id"],
        f"⏳ <b>تمدید اشتراک</b>\n\nاشتراک ربات @{_esc(ch['bot_username'])} "
        f"<b>{sub_remaining_text(end)}</b> دیگر اعتبار دارد (تا {_fa(to_jalali(end.date()))}).\n"
        "برای تمدید یک‌ساله /mybot را بزن.")


def extend_child(cid: int, days: int = SUB_DAYS) -> Optional[str]:
    """تمدید اشتراک؛ تاریخ پایان جدید را برمی‌گرداند. ربات منقضی‌شده دوباره روشن می‌شود."""
    row = db_exec("SELECT * FROM child_bots WHERE id=?", (cid,), fetchone=True)
    if not row:
        return None
    base = max(now(), parse_sub_dt(row["expires_at"]) or now())
    new_end = (base + timedelta(days=days)).strftime(_SUB_FMT)
    new_status = "active" if row["status"] == "expired" else row["status"]
    db_exec("UPDATE child_bots SET expires_at=?, status=?, warn_level=999 WHERE id=?", (new_end, new_status, cid))
    _stop(cid)  # با تاریخ جدید دوباره بالا می‌آید
    _reset_backoff(cid)
    if new_status == "active":
        _spawn(db_exec("SELECT * FROM child_bots WHERE id=?", (cid,), fetchone=True), replace=True)
    return new_end


def _read_child_settings(ch) -> dict:
    """تنظیمات دیتابیس خودِ ربات ساخته‌شده را (فقط‌خواندنی) می‌خواند."""
    path = os.path.join(CHILD_ROOT, str(ch["id"]), _prod(_row_product(ch))["db_name"])
    if not os.path.exists(path):
        return {}
    try:
        c = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=2)
        try:
            return {k: v for k, v in c.execute(
                "SELECT key, value FROM settings WHERE key IN "
                "('backup_chat_id','last_backup_time','backup_interval_minutes','backup_interval_min')").fetchall()}
        finally:
            c.close()
    except Exception:
        return {}


def sync_backup_info():
    """گروه بک‌آپ و زمان آخرین بک‌آپ هر ربات را در جدول child_bots ثبت می‌کند (تا در بک‌آپ ربات اصلی هم بیاید)."""
    for ch in db_exec("SELECT * FROM child_bots", fetchall=True) or []:
        st = _read_child_settings(ch)
        if not st:
            continue
        chat = _clean_chat(ch["backup_chat_id"])
        if st.get("backup_chat_id"):     # مقدار خالی (دیتابیس تازه‌ساخته) گروه ثبت‌شده را پاک نکند
            chat = _clean_chat(st["backup_chat_id"])      # دیتابیس فرزند غیرقابل‌اعتماد است
        last = _clean_last(st.get("last_backup_time") or ch["backup_last"] or "")
        iv = _clean_iv(st.get("backup_interval_minutes") or st.get("backup_interval_min") or ch["backup_interval"] or "")
        if (chat, last, str(iv)) != (ch["backup_chat_id"] or "", ch["backup_last"] or "", ch["backup_interval"] or ""):
            db_exec("UPDATE child_bots SET backup_chat_id=?, backup_last=?, backup_interval=? WHERE id=?",
                    (chat, last, str(iv), ch["id"]))


# ---- ثبت مشتری‌ها در بک‌آپ ربات اصلی (شیت‌های child_bots / bot_orders)
_REG_TABLES = {
    "child_bots": ["id", "order_id", "owner_id", "owner_username", "token", "bot_id", "bot_username", "status",
                   "created_at", "expires_at", "warn_level", "product", "backup_chat_id", "backup_last", "backup_interval"],
    "bot_orders": ["id", "user_id", "username", "first_name", "token", "bot_id", "bot_username", "amount",
                   "receipt_file_id", "status", "created_at", "decided_at", "decided_by", "renew_child_id", "product", "pay_method",
                   "pay_nonce"],
    "bot_activations": ["id", "code_id", "product", "user_id", "status", "order_id", "created_at"],
}


_RECEIPT_HEADERS = ["unique_id", "user_id", "kind", "created_at"]


def add_sheets(wb):
    """به اکسل بک‌آپ، اطلاعات مشتری‌ها و ربات‌های ساخته‌شده (با گروه بک‌آپ هرکدام) اضافه می‌شود."""
    try:
        sync_backup_info()
    except Exception:
        pass
    for name, headers in _REG_TABLES.items():
        ws = wb.create_sheet(name)
        ws.append(headers)
        for r in db_exec(f"SELECT * FROM {name}", fetchall=True) or []:
            keys = r.keys()
            ws.append([r[h] if h in keys else None for h in headers])
    import seller_verify
    seller_verify.add_sheets(wb)
    # تاریخچه‌ی فیش‌ها (ضد استفاده‌ی دوباره‌ی یک عکس فیش)
    ws = wb.create_sheet("receipt_seen")
    ws.append(_RECEIPT_HEADERS)
    for r in db_exec("SELECT * FROM receipt_seen", fetchall=True) or []:
        ws.append([r[h] for h in _RECEIPT_HEADERS])


def restore_sheets(wb, merge: bool):
    """بازیابی مشتری‌ها از بک‌آپ؛ ادغام = ردیف‌های موجود دست‌نخورده می‌مانند (فقط خالی‌ها پر می‌شوند)."""
    restored = 0
    for name, headers in _REG_TABLES.items():
        if name not in wb.sheetnames:
            continue
        ws = wb[name]
        hdr = [c.value for c in ws[1]]
        if not merge:
            if name == "child_bots":     # شناسه‌ها عوض می‌شوند؛ پروسه‌های قدیمی با همان توکن نباید زنده بمانند (409)
                with _procs_lock:
                    _ids = list(_procs)
                for _cid in _ids:
                    _stop(_cid)
                with _procs_lock:
                    _last_start.clear()
                    _quick_fails.clear()
                    _crash_seen.clear()
            db_exec(f"DELETE FROM {name}")
        cols = [h for h in hdr if h in headers]
        for row in ws.iter_rows(min_row=2, values_only=True):
            if not row or all(v is None for v in row):
                continue
            rec = dict(zip(hdr, row))
            if name == "child_bots":
                rec["backup_chat_id"] = _clean_chat(rec.get("backup_chat_id"))
                rec["backup_last"] = _clean_last(rec.get("backup_last"))
                rec["backup_interval"] = _clean_iv(rec.get("backup_interval"))
            vals = [rec.get(c) for c in cols]
            exists = merge and rec.get("id") is not None and db_exec(
                f"SELECT * FROM {name} WHERE id=?", (rec["id"],), fetchone=True)
            if exists:
                if name == "child_bots":     # فقط اطلاعات خالی محلی از بک‌آپ پر شود
                    for c in ("backup_chat_id", "backup_last", "backup_interval"):
                        if rec.get(c) and not (exists[c] or ""):
                            db_exec(f"UPDATE child_bots SET {c}=? WHERE id=?", (rec[c], rec["id"]))
                continue
            if name == "child_bots" and rec.get("token"):
                try:
                    _plain = tc.dec(rec["token"])
                except tc.TokenCryptoError:
                    _plain = rec["token"]
                if _token_stored("child_bots", _plain):
                    continue    # همان توکن با شناسه‌ی دیگر وجود دارد؛ ردیف دوم = دو پروسه با یک توکن (خطای 409)
            db_exec(f"INSERT OR IGNORE INTO {name} ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", tuple(vals))
            restored += 1
    import seller_verify
    restored += seller_verify.restore_sheets(wb, merge)
    if "receipt_seen" in wb.sheetnames:
        # فقط افزوده می‌شود (حتی در بازیابی کامل پاک نمی‌شود)؛ تاریخچه‌ی فیش‌ها نباید کم شود
        ws = wb["receipt_seen"]
        hdr = [c.value for c in ws[1]]
        for row in ws.iter_rows(min_row=2, values_only=True):
            if not row or all(v is None for v in row):
                continue
            rec = dict(zip(hdr, row))
            uid_ = str(rec.get("unique_id") or "").strip()
            if not uid_ or len(uid_) > 200 or "\x00" in uid_:
                continue
            try:
                u = int(rec.get("user_id") or 0)
            except (TypeError, ValueError):
                u = 0
            db_exec("INSERT OR IGNORE INTO receipt_seen (unique_id, user_id, kind, created_at) VALUES (?, ?, ?, ?)",
                    (uid_, u, str(rec.get("kind") or "")[:20], str(rec.get("created_at") or "")[:40]))
            restored += 1
    try:
        migrate_tokens()      # بک‌آپ قدیمی ممکن است توکن متن‌ساده داشته باشد
    except Exception as e:
        print(f"⚠️ مهاجرت رمزگذاری توکن ناموفق: {e}")
    return restored


def migrate_tokens() -> dict:
    """
    توکن‌های متن‌ساده را (در child_bots، bot_orders و حالت‌های نیمه‌تمام) رمز می‌کند؛ اجرای چندباره بی‌خطر است.
    TOKEN_ENC_DECRYPT_ALL=1 ← برگشت به متن ساده (برای بازگشت اضطراری؛ نیاز به کلید درست).
    هیچ‌وقت وسط کار چیزی را خراب نمی‌کند: ردیفی که رمزگشایی نشود دست‌نخورده می‌ماند و به ادمین خبر می‌رسد.
    """
    import json as _json
    out = {"encrypted": 0, "decrypted": 0, "bad": 0, "mode": "off"}
    back = os.getenv("TOKEN_ENC_DECRYPT_ALL", "").strip() == "1"
    if not tc.enabled():
        if tc.key_configured():
            _warn_admins("⚠️ <b>TOKEN_ENC_KEY نامعتبر است</b> (باید خروجی Fernet.generate_key باشد). "
                         "رمزگذاری توکن غیرفعال ماند؛ اگر توکن رمزشده داری ربات‌هایشان بالا نمی‌آید تا کلید درست شود.")
        return out
    out["mode"] = "decrypt" if back else "encrypt"
    fn = tc.dec if back else tc.enc

    def _conv(v):
        try:
            if tc.is_enc(v):
                tc.dec(v)          # تست باز شدن با کلید فعلی (کلید اشتباه همین‌جا معلوم می‌شود)
            return fn(v)
        except tc.TokenCryptoError:
            out["bad"] += 1
            return v

    for table in ("child_bots", "bot_orders"):
        for r in db_exec(f"SELECT id, token FROM {table}", fetchall=True) or []:
            t = r["token"] or ""
            if not t:
                continue
            new = _conv(t)
            if new != t:
                db_exec(f"UPDATE {table} SET token=? WHERE id=?", (new, r["id"]))
                out["decrypted" if back else "encrypted"] += 1
    for r in db_exec("SELECT user_id, data_json FROM user_state WHERE data_json LIKE '%\"token\"%'", fetchall=True) or []:
        try:
            d = _json.loads(r["data_json"] or "{}")
        except Exception:
            continue
        if isinstance(d, dict) and d.get("token"):
            new = _conv(d["token"])
            if new != d["token"]:
                d["token"] = new
                db_exec("UPDATE user_state SET data_json=? WHERE user_id=?",
                        (_json.dumps(d, ensure_ascii=False), r["user_id"]))
                out["decrypted" if back else "encrypted"] += 1
    if out["bad"]:
        _warn_admins(f"⚠️ <b>{_fa(out['bad'])} توکن رمزشده با TOKEN_ENC_KEY فعلی باز نمی‌شود.</b>\n"
                     "احتمالاً کلید عوض شده یا اشتباه است. ربات‌های مربوط تا درست‌شدنِ کلید بالا نمی‌آیند؛ "
                     "کلید قبلی را در Render بگذار.")
    print(f"🔐 توکن‌ها: {out}")
    return out


def _warn_admins(text: str):
    for a in ADMIN_IDS:
        _tell_owner(a, text)


def export_customers_xlsx() -> Optional[bytes]:
    if bot_core.Workbook is None:
        return None
    import io
    try:
        sync_backup_info()
    except Exception:
        pass
    wb = bot_core.Workbook()
    ws = wb.active
    ws.title = "customers"
    ws.append(["ربات", "محصول", "یوزرنیم ربات", "آیدی مالک", "یوزرنیم مالک", "وضعیت", "ساخت", "پایان اشتراک",
               "گروه بک‌آپ", "آخرین بک‌آپ", "فاصله‌ی بک‌آپ", "توکن"])
    for r in db_exec("SELECT * FROM child_bots ORDER BY id", fetchall=True) or []:
        ws.append([r["id"], _prod(_row_product(r))["title"], r["bot_username"], r["owner_id"], r["owner_username"],
                   r["status"], r["created_at"], r["expires_at"], r["backup_chat_id"], r["backup_last"],
                   r["backup_interval"], tc.mask(r["token"])])
    import excel_safety
    excel_safety.neutralize(wb)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def supervisor_loop():
    """ربات‌های فعالی که پروسه‌شان بسته شده را دوباره بالا می‌آورد."""
    last_sync = 0.0
    while True:
        try:
            if time_module.time() - last_sync > 120:
                last_sync = time_module.time()
                sync_backup_info()
            for ch in db_exec("SELECT * FROM child_bots WHERE status='active'", fetchall=True) or []:
                cid = int(ch["id"])
                end = parse_sub_dt(ch["expires_at"])
                if end and now() >= end:
                    _expire(ch)
                    continue
                if end:
                    _maybe_warn(ch, end)
                import seller_verify
                if seller_verify.blocked(ch):
                    _stop(cid)
                    continue
                if _is_running(cid):
                    if time_module.time() - _last_start.get(cid, 0) > 120:
                        _quick_fails.pop(cid, None)      # پایدار شد
                    try:
                        _check_rss(cid, ch)
                    except Exception as e:
                        print(f"rss check error: {e}")
                    continue
                since = time_module.time() - _last_start.get(cid, 0)
                if cid in _last_start and since < 120 and cid not in _crash_seen:
                    _crash_seen.add(cid)                  # این مرگِ زودهنگام را فقط یک بار بشمار
                    _quick_fails[cid] = _quick_fails.get(cid, 0) + 1
                    if _quick_fails[cid] == 5:
                        for a in ADMIN_IDS:
                            _tell_owner(a, f"🚨 ربات #{_fa(cid)} (@{_esc(ch['bot_username'])}) پشت‌سرهم کرش می‌کند "
                                           f"(احتمالاً توکن باطل یا خطای 409). لاگ: child_bots/{cid}/bot.log")
                # توقف تدریجی: ۳۰ ثانیه، ۶۰، ۱۲۰ ... حداکثر ۱۰ دقیقه
                wait = min(600, 30 * (2 ** min(_quick_fails.get(cid, 0), 5)))
                if since < wait:
                    continue
                _crash_seen.discard(cid)
                _spawn(ch)
            import seller_verify
            seller_verify.daily_tick()
        except Exception as e:
            print(f"supervisor error: {e}")
        time_module.sleep(15)


def start_supervisor():
    os.makedirs(CHILD_ROOT, exist_ok=True)
    threading.Thread(target=supervisor_loop, daemon=True).start()


def provision_child(order) -> Optional[int]:
    """ساخت ربات برای سفارش تاییدشده؛ آیدی ربات ساخته‌شده را برمی‌گرداند."""
    token = tc.dec(order["token"])
    again = db_exec("SELECT * FROM child_bots WHERE order_id=? ORDER BY id DESC", (order["id"],), fetchone=True)
    if again:      # تلاش دوباره بعد از خطا؛ ردیف دوم با همان توکن نسازیم (دو پروسه = 409)
        if not _is_running(int(again["id"])):
            _spawn(again)
        return int(again["id"])
    if _token_stored("child_bots", token):
        raise RuntimeError("برای این توکن قبلاً ربات ساخته شده است (سفارش تکراری)")
    try:  # اگر وب‌هوک داشته باشد polling کار نمی‌کند
        _tg_call(token, "deleteWebhook", drop_pending_updates="true")
    except Exception:
        pass
    started = now()
    db_exec(
        "INSERT INTO child_bots (order_id, owner_id, owner_username, token, bot_id, bot_username, status, created_at, expires_at, product) "
        "VALUES (?, ?, ?, ?, ?, ?, 'active', ?, ?, ?)",
        (order["id"], order["user_id"], order["username"] or "", tc.enc(token),
         order["bot_id"], order["bot_username"], started.strftime(_SUB_FMT),
         (started + timedelta(days=SUB_DAYS)).strftime(_SUB_FMT), _row_product(order)),
    )
    row = db_exec("SELECT * FROM child_bots WHERE order_id=? ORDER BY id DESC", (order["id"],), fetchone=True)
    if not row:
        return None
    import seller_verify
    if seller_verify.blocked(row):
        _tell_owner(row["owner_id"], "🛡 فروشگاهت ساخته شد. برای روشن شدن، اول احراز هویت کن: /verify")
    elif not _spawn(row):
        for a in ADMIN_IDS:
            _tell_owner(a, f"⚠️ ربات #{_fa(row['id'])} (@{_esc(row['bot_username'])}) ثبت شد ولی اجرای اولیه‌اش ناموفق بود؛ "
                           "نگهبان دوباره تلاش می‌کند. لاگ: child_bots/{}/bot.log".format(row["id"]))
    return int(row["id"])


# =========================
# متن‌ها و کیبوردها
# =========================
def _my_bots(uid: int):
    return db_exec("SELECT * FROM child_bots WHERE owner_id=? ORDER BY id", (uid,), fetchall=True) or []


def _sub_line(ch) -> str:
    end = parse_sub_dt(ch["expires_at"])
    if not end:
        return ""
    if ch["status"] == "expired" or now() >= end:
        return f"⛔ اشتراک تمام شده ({_fa(to_jalali(end.date()))})"
    return f"⏳ {sub_remaining_text(end)} مانده — تا {_fa(to_jalali(end.date()))}"


def _intro_text(uid: Optional[int] = None) -> str:
    mine = ""
    if uid:
        rows = _my_bots(uid)
        if rows:
            mine = "🗂 <b>ربات‌های تو</b>\n" + "\n".join(
                f"• {_prod(_row_product(r))['emoji']} @{_esc(r['bot_username'])} — {_sub_line(r)}" for r in rows) + "\n\n"
    try:
        import gifts
        nv = gifts.voucher_count(uid) if uid else 0
    except Exception:
        nv = 0
    if nv:
        mine += (f"🎟 <b>ربات رایگان هدیه:</b> {_fa(nv)} عدد دارید — بعد از ارسال توکن، "
                 "دکمه‌ی «ساخت با ربات رایگان» را بزن (بدون پرداخت).\n\n")
    return mine + (
        "🤖 <b>ربات اختصاصی خودت را داشته باش</b>\n\n"
        "با اسم و توکن خودت، تو <b>ادمین کامل</b> و اطلاعاتت کاملاً جدا.\n\n"
        "👇 یکی را انتخاب کن تا اول کامل با آن آشنا شوی:"
    )


def _intro_kb(uid: Optional[int] = None):
    kb = types.InlineKeyboardMarkup()
    if uid:
        try:
            import online_pay
            for button in online_pay.pending_buttons(uid):
                kb.add(button)
        except Exception as e:       # یادآوری خرید ناتمام نباید خودِ منو را از کار بیندازد
            print(f"⚠️ دکمه‌ی تکمیل خرید: {redact(e)}")
    for r in (_my_bots(uid) if uid else []):
        kb.add(types.InlineKeyboardButton(f"🔁 تمدید یک‌ساله @{r['bot_username']}", callback_data=f"mybot:renew:{r['id']}"))
    for pid, pr in PRODUCTS.items():
        kb.add(types.InlineKeyboardButton(f"{pr['emoji']} {pr['title']}",
                                          callback_data=f"mybot:info:{pid}"))
    kb.add(types.InlineKeyboardButton("❌ انصراف", callback_data="mybot:cancel"))
    return kb


def _order_admin_kb(order_id: int):
    kb = types.InlineKeyboardMarkup()
    kb.row(types.InlineKeyboardButton("✅ تایید", callback_data=f"bo:ok:{order_id}"),
           types.InlineKeyboardButton("❌ رد فیش", callback_data=f"bo:no:{order_id}"))
    return kb


def _settings_text() -> str:
    prices = "\n".join(f"• قیمت {pr['emoji']} {pr['title']}: <b>{_money(price_toman(pid))}</b> تومان" for pid, pr in PRODUCTS.items())
    return (
        "💳 <b>تنظیمات فروش ربات</b>\n\n"
        f"• وضعیت فروش: <b>{'فعال ✅' if sales_enabled() else 'غیرفعال ⛔'}</b>\n"
        f"{prices}\n"
        f"• شماره کارت: <code>{_esc(_fmt_card(card_number())) or '— تنظیم نشده —'}</code>\n"
        f"• نام صاحب کارت: <b>{_esc(card_holder()) or '— تنظیم نشده —'}</b>\n\n"
        "<b>روش‌های پرداخت</b> (برای مخفی/نمایان کردن دکمه‌اش را بزن):\n"
        + "\n".join(f"• {name}: {'✅ نمایان' if pay_visible(m) else '🙈 مخفی'}" for m, name in PAY_METHODS.items())
        + ("\n\n⚠️ همه‌ی روش‌ها مخفی‌اند؛ کاربران نمی‌توانند پرداخت کنند."
           if len(hidden_pay_methods()) == len(PAY_METHODS) else "")
    )


def _settings_kb():
    kb = types.InlineKeyboardMarkup(row_width=1)
    for pid, pr in PRODUCTS.items():
        kb.add(types.InlineKeyboardButton(f"💰 تغییر قیمت {pr['emoji']} {pr['title']}", callback_data=f"bs:price:{pid}"))
    kb.row(types.InlineKeyboardButton("💳 شماره کارت", callback_data="bs:card"),
           types.InlineKeyboardButton("👤 نام صاحب کارت", callback_data="bs:holder"))
    for m, name in PAY_METHODS.items():
        kb.add(types.InlineKeyboardButton(f"🙈 مخفی کردن {name}" if pay_visible(m) else f"👁 نمایش {name}",
                                          callback_data=f"bs:pm:{m}"))
    kb.add(types.InlineKeyboardButton("⛔ قطع فروش" if sales_enabled() else "✅ فعال‌سازی فروش", callback_data="bs:toggle"))
    return kb


def _children_text() -> str:
    rows = db_exec(f"SELECT * FROM child_bots ORDER BY id DESC LIMIT {CHILD_LIST_LIMIT}", fetchall=True) or []
    pend = db_exec("SELECT COUNT(*) AS c FROM bot_orders WHERE status='pending'", fetchone=True)["c"]
    lines = ["🤖 <b>ربات‌های ساخته‌شده</b>", f"⏳ سفارش در انتظار تایید: <b>{_fa(pend)}</b>\n"]
    if not rows:
        lines.append("هنوز رباتی ساخته نشده.")
    for r in rows:
        if r["status"] == "expired":
            st = "⛔ منقضی"
        elif r["status"] != "active":
            st = "⏹ متوقف"
        else:
            st = "🟢 در حال اجرا" if _is_running(int(r["id"])) else "🟠 در حال بالا آمدن"
        item = f"#{_fa(r['id'])} {_prod(_row_product(r))['emoji']} @{_esc(r['bot_username'])} — {st}\n   {_sub_line(r)}\n   مالک: {user_link(r['owner_id'], str(r['owner_id']))}"
        if sum(len(x) + 1 for x in lines) + len(item) > 3800:
            lines.append("…")
            break
        lines.append(item)
    total = db_exec("SELECT COUNT(*) AS c FROM child_bots", fetchone=True)["c"]
    if total > CHILD_LIST_LIMIT:
        lines.append(f"\n(فقط {_fa(CHILD_LIST_LIMIT)} ربات آخر نمایش داده شد؛ فهرست کامل در «📄 خروجی مشتری‌ها»)")
    return "\n".join(lines)


def _child_info_text(r) -> str:
    pr = _prod(_row_product(r))
    chat = (r["backup_chat_id"] or "").strip()
    run = "🟢 در حال اجرا" if _is_running(int(r["id"])) else ("⛔ منقضی" if r["status"] == "expired" else "⏹ خاموش")
    return (
        f"🤖 <b>ربات #{_fa(r['id'])}</b> {pr['emoji']} {_esc(pr['title'])}\n"
        f"🔗 @{_esc(r['bot_username'])} — {run}\n"
        f"👤 مالک: {user_link(r['owner_id'], str(r['owner_id']))}"
        + (f" (@{_esc(r['owner_username'])})" if r["owner_username"] else "") + f" — <code>{r['owner_id']}</code>\n"
        f"📅 ساخت: {_esc(jalali_datetime_str(r['created_at']))}\n{_sub_line(r)}\n\n"
        f"💾 <b>بک‌آپ این ربات</b>\n"
        f"• گروه بک‌آپ: {('<code>' + _esc(chat) + '</code>') if chat else '— تنظیم نشده —'}\n"
        f"• آخرین بک‌آپ: {_esc(r['backup_last']) or '—'}\n"
        f"• فاصله: {_esc(r['backup_interval']) or '—'}\n\n"
        "اگر اطلاعات این ربات پاک شد، با «♻️ بازگردانی از گروه بک‌آپ» ربات دوباره روشن می‌شود و از آخرین پیام پین‌شده‌ی "
        "همان گروه خودش را بازیابی می‌کند (ربات باید هنوز در آن گروه ادمین باشد)."
    )


def _child_info_kb(r):
    cid = int(r["id"])
    kb = types.InlineKeyboardMarkup(row_width=2)
    if (r["backup_chat_id"] or "").strip():
        kb.add(types.InlineKeyboardButton("♻️ بازگردانی از گروه بک‌آپ (ادغام)", callback_data=f"bc:rmerge:{cid}"))
        if _row_product(r) == "uploader":    # ربات مطالعه همیشه با ادغام بازیابی می‌شود
            kb.add(types.InlineKeyboardButton("🧨 بازگردانی با جایگزینی کامل", callback_data=f"bc:rrepl:{cid}"))
    kb.add(types.InlineKeyboardButton("🔄 ریستارت", callback_data=f"bc:restart:{cid}"),
           types.InlineKeyboardButton("🔃 تازه‌سازی", callback_data=f"bc:info:{cid}"))
    return kb


def _children_kb():
    kb = types.InlineKeyboardMarkup(row_width=3)
    rows = db_exec(f"SELECT * FROM child_bots ORDER BY id DESC LIMIT {CHILD_LIST_LIMIT}", fetchall=True) or []
    for r in rows:
        cid = int(r["id"])
        label = f"#{cid} @{r['bot_username']}"
        if r["status"] == "active":
            kb.row(types.InlineKeyboardButton(label, callback_data=f"bc:info:{cid}"),
                   types.InlineKeyboardButton("🔄", callback_data=f"bc:restart:{cid}"),
                   types.InlineKeyboardButton("⏹", callback_data=f"bc:stop:{cid}"),
                   types.InlineKeyboardButton("➕۱ سال", callback_data=f"bc:extend:{cid}"))
        elif r["status"] == "expired":
            kb.row(types.InlineKeyboardButton(label, callback_data=f"bc:info:{cid}"),
                   types.InlineKeyboardButton("➕ تمدید ۱ سال", callback_data=f"bc:extend:{cid}"))
        else:
            kb.row(types.InlineKeyboardButton(label, callback_data=f"bc:info:{cid}"),
                   types.InlineKeyboardButton("▶️ اجرا", callback_data=f"bc:start:{cid}"))
    kb.add(types.InlineKeyboardButton("🔃 تازه‌سازی", callback_data="bc:refresh:0"),
           types.InlineKeyboardButton("📄 خروجی مشتری‌ها", callback_data="bc:export:0"))
    return kb


# =========================
# هندلرها
# =========================
def _begin(chat_id: int, uid: int, pid: str = DEFAULT_PRODUCT):
    pid = _pid(pid)
    if not sales_enabled():
        bot.send_message(chat_id, "⛔ فعلاً ثبت سفارش ربات جدید غیرفعال است. بعداً سر بزن.")
        return
    if not _can_pay(uid, pid):
        bot.send_message(chat_id, "⚠️ هنوز اطلاعات پرداخت توسط ادمین تنظیم نشده. کمی بعد دوباره تلاش کن"
                         + (f" یا به {_esc(_support())} پیام بده." if _support() else "."))
        return
    pend = db_exec("SELECT id FROM bot_orders WHERE user_id=? AND status='pending'", (uid,), fetchone=True)
    if pend:
        bot.send_message(chat_id, f"⏳ سفارش قبلی تو (شماره <b>{_fa(pend['id'])}</b>) هنوز در انتظار تایید ادمین است. "
                                  "بعد از بررسی نتیجه به تو اطلاع داده می‌شود.")
        return
    if pid == "shop":
        import legal_terms
        if not legal_terms.accepted(uid):
            legal_terms.ask(bot, chat_id, "new")
            return
    set_state(uid, "mybot_token", {"product": pid})
    bot.send_message(
        chat_id,
        f"{_ptitle(pid)}\n💰 {_money(price_toman(pid))} تومان\n\n"
        "🔑 <b>مرحله‌ی ۱ از ۲ — توکن ربات</b>\n\n"
        "۱) وارد @BotFather شو و دستور <code>/newbot</code> را بزن\n"
        "۲) نام و آیدی ربات را انتخاب کن\n"
        "۳) توکنی که به تو می‌دهد را همین‌جا بفرست\n\n"
        "مثال توکن: <code>123456789:AAExxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx</code>\n\n"
        "برای لغو: /cancel",
        reply_markup=types.ReplyKeyboardRemove(),
    )


def _product_kb(pid: str, guide: bool = True):
    kb = types.InlineKeyboardMarkup(row_width=1)
    if guide:
        kb.add(types.InlineKeyboardButton("📖 دیدن راهنمای کامل (رایگان)", callback_data=f"mybot:guide:{pid}"))
    else:
        kb.add(types.InlineKeyboardButton("🧭 فایل را چطور باز کنم؟", callback_data="mybot:howto"))
    kb.add(types.InlineKeyboardButton("🤖 ساخت همین ربات", callback_data=f"mybot:start:{pid}"))
    return kb


def send_product_card(chat_id: int, pid: str):
    """معرفی یک محصول: اول راهنما، بعد خرید (مقصدِ لینک تبلیغاتی هم همین است)."""
    pid = _pid(pid)
    pr = PRODUCTS[pid]
    bot.send_message(chat_id, f"{pr['emoji']} <b>{pr['title']}</b>\n\n{pr['features']}\n\n"
                              f"💰 اشتراک یک‌ساله: {_money(price_toman(pid))} تومان\n\n"
                              "اول فایل راهنما را ببین تا دقیق بدانی چه چیزی می‌گیری 👇",
                     reply_markup=_product_kb(pid))


def send_product_guide(chat_id: int, pid: str):
    pid = _pid(pid)
    try:
        data = bot_guides.build(pid, PRODUCTS[pid]["title"], _money(price_toman(pid)), _main_bot_username())
        bot.send_document(chat_id, (f"{pid}-bot-guide.html", data),
                          caption=f"📖 <b>راهنمای {_ptitle(pid)}</b>\n\nفایل را دانلود کن و با مرورگر باز کن.",
                          reply_markup=_product_kb(pid, guide=False), parse_mode="HTML")
    except Exception as e:
        print(f"❌ ارسال راهنمای {pid} ناموفق: {redact(e)}")
        bot.send_message(chat_id, "❌ ارسال راهنما ناموفق بود؛ کمی بعد دوباره تلاش کن.")


def _begin_renew(chat_id: int, uid: int, cid: int):
    ch = db_exec("SELECT * FROM child_bots WHERE id=? AND owner_id=?", (cid, uid), fetchone=True)
    if not ch:
        bot.send_message(chat_id, "❌ این ربات پیدا نشد.")
        return
    if not sales_enabled() or not _can_pay(uid):
        bot.send_message(chat_id, "⚠️ فعلاً امکان ثبت سفارش نیست. کمی بعد دوباره تلاش کن.")
        return
    if db_exec("SELECT 1 FROM bot_orders WHERE user_id=? AND status='pending'", (uid,), fetchone=True):
        bot.send_message(chat_id, "⏳ یک سفارش قبلی تو هنوز در انتظار تایید ادمین است.")
        return
    if _row_product(ch) == "shop":
        import legal_terms
        if not legal_terms.accepted(uid):
            legal_terms.ask(bot, chat_id, str(cid))
            return
    # card: آیا شماره کارت به این کاربر نشان داده شد؟ (برای پذیرش فیش)
    set_state(uid, "mybot_renew", {"child_id": cid, "card": _card_ready()})
    pid = _row_product(ch)
    bot.send_message(
        chat_id,
        f"🔁 <b>تمدید اشتراک @{_esc(ch['bot_username'])}</b>\n{_sub_line(ch)}\n\n"
        + _pay_text(price_toman(pid), "(۱ سال تمدید)"),
        reply_markup=_pay_kb(uid),
    )


def _handle_token(message, st):
    uid, chat_id = message.from_user.id, message.chat.id
    token = (message.text or "").strip()
    try:  # پیام حاوی توکن از چت پاک شود
        bot.delete_message(chat_id, message.message_id)
    except Exception:
        pass
    if not TOKEN_RE.match(token):
        bot.send_message(chat_id, "❌ فرمت توکن درست نیست. توکن را کامل از BotFather کپی کن و بفرست.\nبرای لغو: /cancel")
        return
    err = _token_in_use(token)
    if err:
        bot.send_message(chat_id, f"❌ {err}\nتوکن دیگری بفرست یا /cancel بزن.")
        return
    ok, info = validate_token(token)
    if not ok:
        bot.send_message(chat_id, f"❌ {info}\nبرای لغو: /cancel")
        return
    code_id = (st.get("data") or {}).get("activation")
    if code_id:      # خرید از سایت: پرداخت قبلاً انجام شده
        import online_pay
        online_pay.activate(chat_id, message.from_user, token, info, code_id)
        return
    pid = _pid((st.get("data") or {}).get("product"))
    set_state(uid, "mybot_receipt", {"token": token, "bot_id": info["id"], "bot_username": info.get("username", ""), "product": pid,
                                    "card": _card_ready()})
    bot.send_message(
        chat_id,
        f"✅ ربات <b>@{_esc(info.get('username'))}</b> شناسایی شد.\n\n"
        "💳 <b>مرحله‌ی ۲ از ۲ — پرداخت</b>\n\n"
        f"{_ptitle(pid)}\n" + _pay_text(price_toman(pid)),
        reply_markup=_pay_kb(uid, pid, voucher=True),
    )


def _online_enabled() -> bool:
    import online_pay
    return online_pay.enabled() and pay_visible("online")


def _can_pay(uid: int, pid: Optional[str] = None) -> bool:
    """دست‌کم یک راه برای تکمیل سفارش هست؟"""
    if _online_enabled() or _card_ready():
        return True
    # کیف پول تنها وقتی کافی است که ادمین عمداً روشی را مخفی کرده باشد
    if hidden_pay_methods() and pay_visible("wallet"):
        return True
    if pid:
        import gifts
        return bool(gifts.voucher_count(uid, pid))
    return False


def _pay_text(amount: int, extra: str = "") -> str:
    """راهنمای پرداخت؛ روش‌هایی که فعال‌اند: درگاه آنلاین، کارت‌به‌کارت، کیف پول."""
    head = f"مبلغ: <b>{_money(amount)} تومان</b> {extra}\n\n"
    if _online_enabled():
        head += "💳 با دکمه‌ی <b>پرداخت آنلاین</b> بلافاصله تحویل می‌گیری.\n"
    if _card_ready():
        holder = card_holder()
        head += (("یا " if _online_enabled() else "") + "کارت‌به‌کارت کن و <b>عکس فیش</b> را همین‌جا بفرست:\n"
                 f"<code>{_esc(_fmt_card(card_number()))}</code>\n"
                 + (f"به نام: <b>{_esc(holder)}</b>\n" if holder else ""))
    if pay_visible("wallet"):
        head += "\nاز <b>موجودی کیف پول</b> هم می‌توانی پرداخت کنی."
    return head + "\nبرای لغو: /cancel"


def _pay_kb(uid: int, pid: Optional[str] = None, voucher: bool = False):
    """دکمه‌ی پرداخت از کیف پول (و در صورت داشتن، «ربات رایگان هدیه»)، کنار گزینه‌ی ارسال فیش."""
    try:
        import wallet
        bal = wallet.get_balance(uid)
    except Exception:
        return None
    kb = types.InlineKeyboardMarkup(row_width=1)
    if _online_enabled():
        kb.add(types.InlineKeyboardButton("💳 پرداخت آنلاین (درگاه بانکی)", callback_data="mybot:opay"))
    if voucher and pid:
        try:
            import gifts
            nv = gifts.voucher_count(uid, pid)
        except Exception:
            nv = 0
        if nv:
            kb.add(types.InlineKeyboardButton(f"🎟 ساخت با ربات رایگان هدیه ({_fa(nv)} عدد)", callback_data="mybot:vpay"))
    if pay_visible("wallet"):
        kb.add(types.InlineKeyboardButton(f"💰 پرداخت از کیف پول (موجودی {_money(bal)} تومان)", callback_data="mybot:wpay"))
    return kb


_wpay_busy = set()
_wpay_lock = threading.Lock()


def _set_order_status(oid: int, status: str):
    db_exec("UPDATE bot_orders SET status=?, decided_at=? WHERE id=?", (status, dt_str(), oid))


def _wallet_pay(chat_id: int, uid: int, u):
    """پرداخت سفارش (ساخت ربات یا تمدید) از موجودی کیف پول؛ بدون نیاز به تایید ادمین."""
    import wallet
    with _wpay_lock:
        if uid in _wpay_busy:
            return
        _wpay_busy.add(uid)
    try:
        st = get_state(uid)
        if not st or st["state"] not in ("mybot_receipt", "mybot_renew"):
            bot.send_message(chat_id, "⌛ این مرحله منقضی شده؛ دوباره از /mybot شروع کن.")
            return
        if not pay_visible("wallet"):
            bot.send_message(chat_id, "⛔ پرداخت از کیف پول فعلاً در دسترس نیست.")
            return
        d = st["data"]
        renew_id = int(d["child_id"]) if st["state"] == "mybot_renew" else None
        pid = _pid(d.get("product"))
        if renew_id:
            ch = db_exec("SELECT * FROM child_bots WHERE id=? AND owner_id=?", (renew_id, uid), fetchone=True)
            if not ch:
                clear_state(uid)
                bot.send_message(chat_id, "❌ این ربات پیدا نشد.")
                return
            pid = _row_product(ch)
            d = {"token": "", "bot_id": ch["bot_id"], "bot_username": ch["bot_username"]}
        else:
            err = _token_in_use(d.get("token", ""))
            if err:
                clear_state(uid)
                bot.send_message(chat_id, f"❌ {err}")
                return
            ok_tok, info_tok = validate_token(d.get("token", ""))
            if not ok_tok:
                if "ارتباط" not in str(info_tok):
                    clear_state(uid)
                bot.send_message(chat_id, f"❌ {info_tok}")
                return
        amount = price_toman(pid)
        bal = wallet.get_balance(uid)
        if bal < amount:
            kb = types.InlineKeyboardMarkup()
            tip = ""
            if _card_ready():
                kb.add(types.InlineKeyboardButton("➕ افزایش موجودی کیف پول", callback_data="wl:add"))
                tip = ("\n\nمی‌توانی همین‌جا <b>عکس فیش واریز مستقیم</b> بفرستی، یا کیف پولت را شارژ کنی "
                       "(بعد از شارژ، برای ادامه دوباره /mybot بزن).")
            bot.send_message(
                chat_id,
                f"❌ موجودی کیف پولت کافی نیست.\n\n💵 موجودی: <b>{_money(bal)}</b> تومان\n"
                f"💰 مبلغ: <b>{_money(amount)}</b> تومان\n📉 کمبود: <b>{_money(amount - bal)}</b> تومان" + tip,
                reply_markup=kb)
            return
        with db_lock:
            cur = bot_core.conn.cursor()
            cur.execute(
                "INSERT INTO bot_orders (user_id, username, first_name, token, bot_id, bot_username, amount, "
                "receipt_file_id, status, created_at, renew_child_id, product, pay_method) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, '', 'wallet_processing', ?, ?, ?, 'wallet')",
                (uid, u.username or "", u.first_name or "", tc.enc(d.get("token", "")), d.get("bot_id", 0),
                 d.get("bot_username", ""), amount, dt_str(), renew_id, pid))
            bot_core.conn.commit()
            oid = cur.lastrowid
        new_bal = wallet.deduct_balance(uid, amount, "spend", ref=f"order:{oid}",
                                        note=("تمدید اشتراک ربات" if renew_id else "خرید ربات") + f" #{oid}")
        if new_bal is None:
            _set_order_status(oid, "failed")
            bot.send_message(chat_id, "❌ موجودی کافی نیست.")
            return

        def _refund(reason: str):
            try:
                wallet.add_balance(uid, amount, "refund", ref=f"order:{oid}", note="بازگشت وجه: " + reason)
            except Exception as e2:
                print(f"❌ بازگشت وجه سفارش #{oid} ناموفق: {e2!r}")
            _set_order_status(oid, "failed")
            bot.send_message(chat_id, f"❌ {reason}\n💵 مبلغ <b>{_money(amount)}</b> تومان به کیف پولت برگشت.")
            for a in ADMIN_IDS:
                _tell_owner(a, f"⚠️ سفارش کیف‌پولی #{_fa(oid)} ناموفق بود و مبلغ به کاربر <code>{uid}</code> برگشت: {_esc(reason)}")

        try:
            if renew_id:
                new_end = extend_child(renew_id)
                if not new_end:
                    raise RuntimeError("ربات مربوط به این تمدید پیدا نشد")
                end_dt = parse_sub_dt(new_end)
                done = (f"✅ <b>اشتراک @{_esc(d.get('bot_username'))} یک سال تمدید شد.</b>\n"
                        f"📅 پایان جدید: {_fa(to_jalali(end_dt.date()))}\n⏳ باقی‌مانده: {sub_remaining_text(end_dt)}")
            else:
                cid = provision_child(_get_order(oid))
                if not cid:
                    raise RuntimeError("ثبت ربات در دیتابیس ناموفق بود")
                exp = db_exec("SELECT expires_at FROM child_bots WHERE id=?", (cid,), fetchone=True)["expires_at"]
                done = (f"🎉 <b>رباتت ساخته شد!</b>\n{_ptitle(pid)}\n\n"
                        f"🤖 @{_esc(d.get('bot_username'))}\n🔗 https://t.me/{_esc(d.get('bot_username'))}\n\n"
                        f"📅 اشتراک: <b>۱ سال</b> — تا {_fa(to_jalali(parse_sub_dt(exp).date()))}\n\n"
                        "وارد ربات شو و <b>/start</b> بزن؛ تو ادمین کامل آن هستی و پنل مدیریت را می‌بینی.\n"
                        f"📖 {_prod(pid)['after_create']}\n\nممنون از اعتمادت 🌟")
        except Exception as e:
            print(f"❌ سفارش کیف‌پولی #{oid} ناموفق: {e!r}")
            _refund("ساخت/تمدید ربات با خطا روبه‌رو شد")
            return
        _set_order_status(oid, "approved")
        clear_state(uid)
        audit(uid, "bot_order_wallet", uid, f"order={oid} amount={amount} renew={renew_id or ''}")
        bot.send_message(chat_id, done + f"\n\n💰 پرداخت از کیف پول: {_money(amount)} تومان\n💵 موجودی باقی‌مانده: <b>{_money(new_bal)}</b> تومان",
                         reply_markup=bot_core.main_menu_kb(uid) if bot_core.is_allowed(uid) or bot_core.is_staff(uid) else None)
        for a in ADMIN_IDS:
            _tell_owner(a, f"💰 سفارش #{_fa(oid)} با <b>کیف پول</b> پرداخت شد ({'تمدید' if renew_id else 'ساخت'})\n"
                           f"👤 {user_link(uid, u.first_name or str(uid))} · <code>{uid}</code>\n"
                           f"🛍 {_ptitle(pid)} · @{_esc(d.get('bot_username'))}\n💵 {_money(amount)} تومان")
    finally:
        with _wpay_lock:
            _wpay_busy.discard(uid)


def _voucher_pay(chat_id: int, uid: int, u):
    """ساخت ربات جدید با «کوپن ربات رایگان» هدیه؛ بدون پرداخت و بدون تایید ادمین."""
    import gifts
    with _wpay_lock:
        if uid in _wpay_busy:
            return
        _wpay_busy.add(uid)
    try:
        st = get_state(uid)
        if not st or st["state"] != "mybot_receipt":
            bot.send_message(chat_id, "⌛ این مرحله منقضی شده؛ دوباره از /mybot شروع کن.")
            return
        d = st["data"]
        pid = _pid(d.get("product"))
        err = _token_in_use(d.get("token", ""))
        if err:
            clear_state(uid)
            bot.send_message(chat_id, f"❌ {err}")
            return
        ok_tok, info_tok = validate_token(d.get("token", ""))
        if not ok_tok:
            if "ارتباط" not in str(info_tok):
                clear_state(uid)
            bot.send_message(chat_id, f"❌ {info_tok}")
            return
        vid = gifts.use_voucher(uid, pid)
        if not vid:
            bot.send_message(chat_id, "🎟 ربات رایگانِ معتبری برای این محصول نداری.")
            return
        with db_lock:
            cur = bot_core.conn.cursor()
            cur.execute(
                "INSERT INTO bot_orders (user_id, username, first_name, token, bot_id, bot_username, amount, "
                "receipt_file_id, status, created_at, renew_child_id, product, pay_method) "
                "VALUES (?, ?, ?, ?, ?, ?, 0, '', 'wallet_processing', ?, NULL, ?, 'voucher')",
                (uid, u.username or "", u.first_name or "", tc.enc(d.get("token", "")), d.get("bot_id", 0),
                 d.get("bot_username", ""), dt_str(), pid))
            bot_core.conn.commit()
            oid = cur.lastrowid
        gifts.attach_voucher_order(vid, oid)

        def _fail(reason: str):
            gifts.release_voucher(vid)
            _set_order_status(oid, "failed")
            bot.send_message(chat_id, f"❌ {reason}\n🎟 ربات رایگانت مصرف نشد و سالم است؛ دوباره تلاش کن.")
            for a in ADMIN_IDS:
                _tell_owner(a, f"⚠️ ساخت ربات با کوپن هدیه (سفارش #{_fa(oid)}) برای کاربر <code>{uid}</code> ناموفق بود "
                               f"و کوپن برگشت: {_esc(reason)}")

        try:
            cid = provision_child(_get_order(oid))
            if not cid:
                raise RuntimeError("ثبت ربات در دیتابیس ناموفق بود")
            exp = db_exec("SELECT expires_at FROM child_bots WHERE id=?", (cid,), fetchone=True)["expires_at"]
        except Exception as e:
            print(f"❌ سفارش کوپنی #{oid} ناموفق: {e!r}")
            _fail("ساخت ربات با خطا روبه‌رو شد")
            return
        _set_order_status(oid, "approved")
        clear_state(uid)
        audit(uid, "bot_order_voucher", uid, f"order={oid} voucher={vid}")
        left = gifts.voucher_count(uid)
        bot.send_message(
            chat_id,
            f"🎉 <b>رباتت ساخته شد!</b> (با ربات رایگان هدیه 🎁)\n{_ptitle(pid)}\n\n"
            f"🤖 @{_esc(d.get('bot_username'))}\n🔗 https://t.me/{_esc(d.get('bot_username'))}\n\n"
            f"📅 اشتراک: <b>۱ سال</b> — تا {_fa(to_jalali(parse_sub_dt(exp).date()))}\n\n"
            "وارد ربات شو و <b>/start</b> بزن؛ تو ادمین کامل آن هستی و پنل مدیریت را می‌بینی.\n"
            f"📖 {_prod(pid)['after_create']}"
            + (f"\n\n🎟 ربات رایگانِ باقی‌مانده: <b>{_fa(left)}</b>" if left else ""),
            reply_markup=bot_core.main_menu_kb(uid) if bot_core.is_allowed(uid) or bot_core.is_staff(uid) else None)
        for a in ADMIN_IDS:
            _tell_owner(a, f"🎟 سفارش #{_fa(oid)} با <b>کوپن ربات رایگان (هدیه)</b> ساخته شد\n"
                           f"👤 {user_link(uid, u.first_name or str(uid))} · <code>{uid}</code>\n"
                           f"🛍 {_ptitle(pid)} · @{_esc(d.get('bot_username'))}")
    finally:
        with _wpay_lock:
            _wpay_busy.discard(uid)


def _handle_receipt(message, st):
    uid, chat_id = message.from_user.id, message.chat.id
    file_id = None
    if message.content_type == "photo":
        file_id = message.photo[-1].file_id
    elif message.content_type == "document" and (message.document.mime_type or "").startswith("image/"):
        file_id = message.document.file_id
    if not file_id:
        bot.send_message(chat_id, "❌ لطفاً <b>عکس فیش</b> را بفرست (به‌صورت تصویر).\nبرای لغو: /cancel")
        return
    d = st["data"]
    # کسی که قبل از مخفی‌شدن، شماره کارت را دیده شاید واریز کرده باشد؛ فیشش پذیرفته می‌شود
    if not d.get("card", True) and not _card_ready():
        bot.send_message(chat_id, "⛔ پرداخت کارت‌به‌کارت فعلاً در دسترس نیست. از دکمه‌های پرداخت استفاده کن.\nبرای لغو: /cancel")
        return
    renew_id = int(d["child_id"]) if st["state"] == "mybot_renew" else None
    pid = _pid(d.get("product"))
    if renew_id:
        ch = db_exec("SELECT * FROM child_bots WHERE id=? AND owner_id=?", (renew_id, uid), fetchone=True)
        if not ch:
            clear_state(uid)
            bot.send_message(chat_id, "❌ این ربات پیدا نشد.")
            return
        pid = _row_product(ch)
        d = {"token": "", "bot_id": ch["bot_id"], "bot_username": ch["bot_username"]}
    else:
        err = _token_in_use(d.get("token", ""))
        if err:
            clear_state(uid)
            bot.send_message(chat_id, f"❌ {err}")
            return
    u = message.from_user
    amount = price_toman(pid)
    _ruid = receipt_message_unique_id(message)
    if not receipt_claim(_ruid, uid, "order"):
        bot.send_message(chat_id, _DUP_RECEIPT_MSG)
        return
    try:
        with db_lock:
            cur = bot_core.conn.cursor()
            cur.execute(
                "INSERT INTO bot_orders (user_id, username, first_name, token, bot_id, bot_username, amount, "
                "receipt_file_id, status, created_at, renew_child_id, product) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?)",
                (uid, u.username or "", u.first_name or "", tc.enc(d["token"]), d.get("bot_id", 0),
                 d.get("bot_username", ""), amount, file_id, dt_str(), renew_id, pid),
            )
            bot_core.conn.commit()
            oid = cur.lastrowid
    except Exception:
        receipt_release(_ruid)
        raise
    clear_state(uid)
    bot.send_message(
        chat_id,
        f"✅ فیش دریافت شد. سفارش شماره <b>{_fa(oid)}</b> ثبت شد.\n\n"
        + ("⏳ بعد از بررسی و تایید ادمین، اشتراکت یک سال تمدید می‌شود و همین‌جا خبرت می‌کنم."
           if renew_id else "⏳ بعد از بررسی و تایید ادمین، رباتت ساخته می‌شود و همین‌جا خبرت می‌کنم."),
        reply_markup=bot_core.main_menu_kb(uid) if bot_core.is_allowed(uid) or bot_core.is_staff(uid) else None,
    )
    caption = (
        f"🧾 <b>{'سفارش تمدید اشتراک' if renew_id else 'سفارش ساخت ربات'} #{_fa(oid)}</b>\n\n"
        f"👤 خریدار: {user_link(uid, u.first_name or str(uid))}"
        + (f" (@{_esc(u.username)})" if u.username else "") + f"\n🆔 <code>{uid}</code>\n"
        f"🛍 محصول: <b>{_ptitle(pid)}</b>\n"
        f"🤖 ربات: @{_esc(d.get('bot_username'))}\n"
        f"💰 مبلغ: <b>{_money(amount)}</b> تومان\n\n"
        "فیش را بررسی و تصمیم بگیر 👇"
    )
    delivered = 0
    for admin_id in staff.recipients("factory"):
        try:
            bot.send_photo(admin_id, file_id, caption=caption, reply_markup=_order_admin_kb(oid))
            delivered += 1
        except Exception:
            try:
                bot.send_document(admin_id, file_id, caption=caption, reply_markup=_order_admin_kb(oid))
                delivered += 1
            except Exception:
                pass
    if not delivered:   # هیچ ادمینی پیام را نگرفت (مثلاً ربات را استارت نکرده‌اند)؛ خریدار الکی منتظر نماند
        print(f"⚠️ فیش سفارش #{oid} به هیچ ادمینی نرسید")
        bot.send_message(chat_id, "⚠️ فیش ثبت شد ولی به ادمین‌ها نرسید؛ لطفاً شماره‌ی سفارش را به "
                         + (_esc(_support()) if _support() else "پشتیبانی") + " اطلاع بده.")


def _handle_admin_state(message, st):
    uid, chat_id = message.from_user.id, message.chat.id
    text = _digits_en(normalize_text(message.text or "")).strip()
    state = st["state"]
    if not is_admin(uid):
        clear_state(uid)
        return
    if state == "mybotadm_price":
        digits = re.sub(r"[,٬\s]", "", text)
        if not re.fullmatch(r"[0-9]{1,9}", digits) or int(digits) <= 0:     # isdigit() ارقامی مثل «²» را هم می‌پذیرفت و int() می‌ترکید
            bot.send_message(chat_id, "❌ یک عدد معتبر (تومان) بفرست. مثال: 100000")
            return
        set_setting(_prod((st.get("data") or {}).get("product"))["price_key"], digits)
    elif state == "mybotadm_card":
        d = re.sub(r"\D", "", text)
        if len(d) != 16:
            bot.send_message(chat_id, "❌ شماره کارت باید ۱۶ رقم باشد. دوباره بفرست.")
            return
        set_setting("bot_card_number", d)
    elif state == "mybotadm_holder":
        if not text:
            bot.send_message(chat_id, "❌ نام را بفرست.")
            return
        set_setting("bot_card_holder", message.text.strip())
    clear_state(uid)
    bot.send_message(chat_id, "✅ ذخیره شد.\n\n" + _settings_text(), reply_markup=_settings_kb())


def register_factory_handlers(bot_instance):
    def _private(m):
        return getattr(m.chat, "type", "") == "private"

    import online_pay
    online_pay.register(bot_instance)      # برگشت از درگاه سایت: /start pay_...

    @bot_instance.message_handler(commands=["mybot"], chat_types=["private"])
    def cmd_mybot(message):
        try:
            if db_exec("SELECT 1 FROM user_state WHERE user_id=? AND state LIKE 'mybot%'", (message.from_user.id,), fetchone=True):
                clear_state(message.from_user.id)
            bot_instance.send_message(message.chat.id, _intro_text(message.from_user.id), reply_markup=_intro_kb(message.from_user.id))
        except Exception as e:
            bot_instance.send_message(message.chat.id, f"❌ خطا: <code>{_esc(redact(e))}</code>")

    def _mine_text(m):
        try:
            if not _private(m) or not m.from_user:
                return False
            t = normalize_text(m.text or "")
            st = get_state(m.from_user.id)
            in_flow = bool(st and (st["state"].startswith("mybot_") or st["state"].startswith("mybotadm_")))
            if t in _ALL_BTNS:
                if in_flow:
                    clear_state(m.from_user.id)     # دکمه‌ی منو وسط مرحله: مرحله بسته شود و دکمه اجرا شود
                return True
            if not in_flow:
                return False
            if t in _OTHER_BTNS:
                clear_state(m.from_user.id)
                return False
            if t.startswith("/") and t.split()[0].split("@")[0] != "/cancel":
                clear_state(m.from_user.id)     # /start و بقیه‌ی دستورها نباید در مرحله‌ی فیش گیر کنند
                return False
            return True
        except Exception:
            return False

    @bot_instance.message_handler(content_types=["text"], func=_mine_text)
    def on_text(message):
        try:
            uid, chat_id = message.from_user.id, message.chat.id
            text = normalize_text(message.text or "")
            st = get_state(uid)
            state = (st or {}).get("state", "")
            _cmd = text.split()[0].split("@")[0] if text.startswith("/") and text.split() else text
            if state.startswith("mybot") and _cmd in ("/cancel", "↩️ انصراف"):
                clear_state(uid)
                bot_instance.send_message(chat_id, "✅ لغو شد.",
                                          reply_markup=bot_core.main_menu_kb(uid) if (bot_core.is_allowed(uid) or bot_core.is_staff(uid)) else types.ReplyKeyboardRemove())
                return
            if state == "mybot_token":
                _handle_token(message, st); return
            if state in ("mybot_receipt", "mybot_renew"):
                ask = ("📸 لطفاً <b>عکس فیش</b> را بفرست." if (st.get("data") or {}).get("card", True) or _card_ready()
                       else "👆 از دکمه‌های پرداخت استفاده کن.")
                bot_instance.send_message(chat_id, ask + "\nبرای لغو: /cancel"); return
            if state.startswith("mybotadm_"):
                _handle_admin_state(message, st); return
            if text == _BUY_BTN:
                bot_instance.send_message(chat_id, _intro_text(message.from_user.id), reply_markup=_intro_kb(message.from_user.id)); return
            if text == _ADM_SETTINGS_BTN and is_admin(uid):
                bot_instance.send_message(chat_id, _settings_text(), reply_markup=_settings_kb()); return
            if text == _ADM_ORDERS_BTN and is_admin(uid):
                bot_instance.send_message(chat_id, _children_text(), reply_markup=_children_kb()); return
        except Exception as e:
            bot_instance.send_message(message.chat.id, f"❌ خطا: <code>{_esc(redact(e))}</code>")

    def _mine_media(m):
        try:
            if not _private(m) or not m.from_user:
                return False
            st = get_state(m.from_user.id)
            return bool(st and st["state"] in ("mybot_receipt", "mybot_renew"))
        except Exception:
            return False

    @bot_instance.message_handler(content_types=["photo", "document"], func=_mine_media)
    def on_media(message):
        try:
            _handle_receipt(message, get_state(message.from_user.id))
        except Exception as e:
            bot_instance.send_message(message.chat.id, f"❌ خطا: <code>{_esc(redact(e))}</code>")

    @bot_instance.callback_query_handler(func=lambda c: (c.data or "").startswith("mybot:"))
    def cb_user(call):
        try:
            act = call.data.split(":")[1]
            uid, chat_id = call.from_user.id, call.message.chat.id
            bot_instance.answer_callback_query(call.id)
            if act in ("info", "guide"):
                pid = call.data.split(":")[2]
                (send_product_card if act == "info" else send_product_guide)(chat_id, pid)
            elif act == "howto":
                bot_instance.send_message(chat_id, bot_core.GUIDE_OPEN_TEXT, parse_mode="HTML")
            elif act == "start":
                parts = call.data.split(":")
                _begin(chat_id, uid, parts[2] if len(parts) > 2 else DEFAULT_PRODUCT)
            elif act == "renew":
                _begin_renew(chat_id, uid, int(call.data.split(":")[2]))
            elif act == "terms":
                import legal_terms
                _, _, ver, target = call.data.split(":")
                if not legal_terms.accept(uid, ver):
                    bot_instance.send_message(chat_id, "متن قرارداد تغییر کرده؛ دوباره از /mybot شروع کن.")
                    return
                try: bot_instance.edit_message_reply_markup(chat_id, call.message.message_id, reply_markup=None)
                except Exception: pass
                if target == "act":
                    import online_pay
                    online_pay.resume(chat_id, uid)
                elif target == "new":
                    _begin(chat_id, uid, "shop")
                else:
                    _begin_renew(chat_id, uid, int(target))
            elif act == "wpay":
                _wallet_pay(chat_id, uid, call.from_user)
            elif act == "resume":
                import online_pay
                online_pay.resume(chat_id, uid)
            elif act == "opay":
                import online_pay
                online_pay.start(chat_id, uid, call.from_user)
            elif act == "vpay":
                _voucher_pay(chat_id, uid, call.from_user)
            elif act == "cancel":
                clear_state(uid)
                try: bot_instance.edit_message_reply_markup(chat_id, call.message.message_id, reply_markup=None)
                except Exception: pass
        except Exception as e:
            bot_instance.send_message(call.message.chat.id, f"❌ خطا: <code>{_esc(redact(e))}</code>")

    @bot_instance.callback_query_handler(func=lambda c: (c.data or "").startswith("bo:"))
    def cb_order(call):
        try:
            admin_id = call.from_user.id
            if not is_admin(admin_id):
                bot_instance.answer_callback_query(call.id, "⛔ فقط ادمین‌ها", show_alert=True); return
            _, act, oid = call.data.split(":")
            oid = int(oid)
            order = _get_order(oid)
            if not order:
                bot_instance.answer_callback_query(call.id, "سفارش پیدا نشد.", show_alert=True); return
            if order["status"] != "pending":
                bot_instance.answer_callback_query(call.id, "این سفارش قبلاً تعیین تکلیف شده.", show_alert=True); return
            who = call.from_user.first_name or str(admin_id)

            if act == "no":
                if not _claim_order(oid, "rejected", admin_id):
                    bot_instance.answer_callback_query(call.id, "قبلاً تعیین تکلیف شده.", show_alert=True); return
                audit(admin_id, "bot_order_reject", order["user_id"], f"order={oid}")
                bot_instance.answer_callback_query(call.id, "رد شد.")
                _mark_msg(call, f"❌ <b>رد شد</b> توسط {_esc(who)}")
                try:
                    bot_instance.send_message(
                        order["user_id"],
                        f"❌ فیش سفارش شماره <b>{_fa(oid)}</b> تایید نشد.\n"
                        "اگر فکر می‌کنی اشتباه شده"
                        + (f" به {_esc(_support())} پیام بده یا" if _support() else "")
                        + " دوباره با /mybot سفارش بده.")
                except Exception:
                    pass
                return

            if act == "ok":
                if not _claim_order(oid, "approved", admin_id):
                    bot_instance.answer_callback_query(call.id, "قبلاً تعیین تکلیف شده.", show_alert=True); return
                bot_instance.answer_callback_query(call.id, "⏳ در حال انجام...")
                if order["renew_child_id"]:
                    try:
                        new_end = extend_child(int(order["renew_child_id"]))
                    except Exception as e:
                        print(f"❌ تمدید سفارش #{oid} ناموفق: {e}")
                        new_end = None
                    if not new_end:
                        with db_lock:   # سفارش «تأییدشده» نماند؛ دوباره قابل بررسی باشد
                            bot_core.conn.execute("UPDATE bot_orders SET status='pending' WHERE id=?", (oid,))
                            bot_core.conn.commit()
                        bot_instance.send_message(call.message.chat.id, "❌ ربات مربوط به این تمدید پیدا نشد یا تمدید با خطا روبه‌رو شد؛ سفارش دوباره در انتظار است.")
                        return
                    audit(admin_id, "bot_order_renew", order["user_id"], f"order={oid} child={order['renew_child_id']}")
                    end_dt = parse_sub_dt(new_end)
                    _mark_msg(call, f"✅ <b>اشتراک تمدید شد</b> — {_esc(who)}")
                    _tell_owner(order["user_id"],
                                f"✅ <b>اشتراک @{_esc(order['bot_username'])} یک سال تمدید شد.</b>\n"
                                f"📅 پایان جدید: {_fa(to_jalali(end_dt.date()))}\n⏳ باقی‌مانده: {sub_remaining_text(end_dt)}")
                    return
                ok_tok, info_tok = validate_token(tc.dec(order["token"]))
                if not ok_tok and "ارتباط" not in str(info_tok):
                    # توکن بین ثبت سفارش و تایید باطل شده؛ ساخت ربات = حلقه‌ی کرش بی‌پایان
                    with db_lock:
                        bot_core.conn.execute("UPDATE bot_orders SET status='rejected' WHERE id=?", (oid,))
                        bot_core.conn.commit()
                    _mark_msg(call, "⚠️ <b>توکن دیگر معتبر نیست</b>؛ سفارش بسته شد")
                    _tell_owner(order["user_id"],
                                f"⚠️ توکن ربات سفارش شماره <b>{_fa(oid)}</b> دیگر معتبر نیست (احتمالاً در BotFather عوض یا حذف شده).\n"
                                "با /mybot دوباره سفارش بده و توکن جدید را بفرست؛ برای فیش قبلی به پشتیبانی پیام بده.")
                    return
                if ok_tok and (info_tok.get("username") or "") != (order["bot_username"] or ""):
                    with db_lock:   # ربات بین سفارش و تایید تغییر نام داده؛ اطلاعات تازه ثبت شود
                        bot_core.conn.execute("UPDATE bot_orders SET bot_username=?, bot_id=? WHERE id=?",
                                              (info_tok.get("username") or "", info_tok.get("id") or 0, oid))
                        bot_core.conn.commit()
                    order = _get_order(oid)
                if not ok_tok:   # فقط قطعی موقت تلگرام؛ سفارش دوباره قابل تایید باشد
                    with db_lock:
                        bot_core.conn.execute("UPDATE bot_orders SET status='pending' WHERE id=?", (oid,))
                        bot_core.conn.commit()
                    bot_instance.send_message(call.message.chat.id, "❌ ارتباط با تلگرام برقرار نشد؛ چند لحظه بعد دوباره «تایید» را بزن.")
                    return
                try:
                    cid = provision_child(order)
                    if not cid:
                        raise RuntimeError("ثبت ربات در دیتابیس ناموفق بود")
                except Exception as e:
                    with db_lock:  # برگرداندن به حالت انتظار تا دوباره قابل تلاش باشد
                        bot_core.conn.execute("UPDATE bot_orders SET status='pending' WHERE id=?", (oid,))
                        bot_core.conn.commit()
                    bot_instance.send_message(call.message.chat.id, f"❌ ساخت ربات ناموفق بود: <code>{_esc(redact(e))}</code>")
                    return
                audit(admin_id, "bot_order_approve", order["user_id"], f"order={oid} child={cid}")
                _mark_msg(call, f"✅ <b>تایید شد و ربات #{_fa(cid)} ساخته شد</b> — {_esc(who)}")
                try:
                    bot_instance.send_message(
                        order["user_id"],
                        f"🎉 <b>رباتت ساخته شد!</b>\n{_ptitle(_row_product(order))}\n\n"
                        f"🤖 @{_esc(order['bot_username'])}\n"
                        f"🔗 https://t.me/{_esc(order['bot_username'])}\n\n"
                        f"📅 اشتراک: <b>۱ سال</b> — تا {_fa(to_jalali(parse_sub_dt(db_exec('SELECT expires_at FROM child_bots WHERE id=?', (cid,), fetchone=True)['expires_at']).date()))}\n\n"
                        "وارد ربات شو و <b>/start</b> بزن؛ تو ادمین کامل آن هستی و پنل مدیریت را می‌بینی.\n"
                        f"📖 {_prod(_row_product(order))['after_create']}\n\n"
                        "ممنون از اعتمادت 🌟")
                except Exception:
                    pass
        except Exception as e:
            bot_instance.send_message(call.message.chat.id, f"❌ خطا: <code>{_esc(redact(e))}</code>")

    def _mark_msg(call, status_line: str):
        try:
            base = call.message.html_caption or call.message.caption or ""
            base = base.split("\n\nفیش را بررسی")[0]
            bot_instance.edit_message_caption(f"{base}\n\n{status_line}", call.message.chat.id,
                                              call.message.message_id, reply_markup=None, parse_mode="HTML")
        except Exception:
            try: bot_instance.edit_message_reply_markup(call.message.chat.id, call.message.message_id, reply_markup=None)
            except Exception: pass

    @bot_instance.callback_query_handler(func=lambda c: (c.data or "").startswith("bs:"))
    def cb_settings(call):
        try:
            uid, chat_id = call.from_user.id, call.message.chat.id
            if not is_admin(uid):
                bot_instance.answer_callback_query(call.id, "⛔ فقط ادمین‌ها", show_alert=True); return
            act = call.data.split(":")[1]
            bot_instance.answer_callback_query(call.id)
            if act == "toggle":
                set_setting("bot_sales_enabled", "0" if sales_enabled() else "1")
                bot_instance.edit_message_text(_settings_text(), chat_id, call.message.message_id, reply_markup=_settings_kb())
                return
            parts = call.data.split(":")
            if act == "pm":
                if len(parts) > 2 and parts[2] in PAY_METHODS:
                    toggle_pay_method(parts[2])
                    audit(uid, "bot_pay_methods", None, ",".join(sorted(hidden_pay_methods())))
                    bot_instance.edit_message_text(_settings_text(), chat_id, call.message.message_id,
                                                   reply_markup=_settings_kb())
                return
            pid = _pid(parts[2]) if len(parts) > 2 else DEFAULT_PRODUCT
            prompts = {
                "price": ("mybotadm_price", f"💰 قیمت جدید <b>{_ptitle(pid)}</b> را به <b>تومان</b> بفرست. مثال: {_prod(pid)['default_price']}"),
                "card": ("mybotadm_card", "💳 شماره کارت ۱۶ رقمی را بفرست."),
                "holder": ("mybotadm_holder", "👤 نام صاحب کارت را بفرست."),
            }
            if act in prompts:
                set_state(uid, prompts[act][0], {"product": pid})
                bot_instance.send_message(chat_id, prompts[act][1] + "\n\nبرای لغو: /cancel")
        except Exception as e:
            bot_instance.send_message(call.message.chat.id, f"❌ خطا: <code>{_esc(redact(e))}</code>")

    @bot_instance.callback_query_handler(func=lambda c: (c.data or "").startswith("bc:"))
    def cb_children(call):
        try:
            uid, chat_id = call.from_user.id, call.message.chat.id
            if not is_admin(uid):
                bot_instance.answer_callback_query(call.id, "⛔ فقط ادمین‌ها", show_alert=True); return
            _, act, cid = call.data.split(":")
            cid = int(cid)
            if act == "export":
                bot_instance.answer_callback_query(call.id, "در حال ساخت فایل...")
                data = export_customers_xlsx()
                if data:
                    bot_instance.send_document(chat_id, ("customers.xlsx", data), caption="📄 لیست کامل مشتری‌ها و ربات‌ها (گروه بک‌آپ؛ توکن‌ها فقط ۶ نویسه‌ی آخر)")
                else:
                    bot_instance.send_message(chat_id, "❌ openpyxl نصب نیست.")
                return
            if act in ("info", "rmerge", "rrepl"):
                row = db_exec("SELECT * FROM child_bots WHERE id=?", (cid,), fetchone=True)
                if not row:
                    bot_instance.answer_callback_query(call.id, "پیدا نشد.", show_alert=True); return
                if act in ("rmerge", "rrepl"):
                    if not (row["backup_chat_id"] or "").strip():
                        bot_instance.answer_callback_query(call.id, "این ربات گروه بک‌آپ ندارد.", show_alert=True); return
                    mode = "merge" if act == "rmerge" else "replace"
                    _stop(cid)
                    _reset_backoff(cid)
                    db_exec("UPDATE child_bots SET status='active' WHERE id=? AND status='stopped'", (cid,))
                    if row["status"] != "expired" and not _sub_over(row):
                        _spawn(db_exec("SELECT * FROM child_bots WHERE id=?", (cid,), fetchone=True), force_restore=mode)
                    bot_instance.answer_callback_query(
                        call.id, "ربات با بازیابی از گروه بک‌آپ روشن شد ✅" if row["status"] != "expired" and not _sub_over(row)
                        else "اشتراک تمام شده؛ اول تمدید کن.", show_alert=True)
                    return
                sync_backup_info()
                row = db_exec("SELECT * FROM child_bots WHERE id=?", (cid,), fetchone=True)
                bot_instance.answer_callback_query(call.id)
                try:
                    bot_instance.edit_message_text(_child_info_text(row), chat_id, call.message.message_id, reply_markup=_child_info_kb(row))
                except Exception:
                    bot_instance.send_message(chat_id, _child_info_text(row), reply_markup=_child_info_kb(row))
                return
            if act != "refresh":
                row = db_exec("SELECT * FROM child_bots WHERE id=?", (cid,), fetchone=True)
                if not row:
                    bot_instance.answer_callback_query(call.id, "پیدا نشد.", show_alert=True); return
                if act == "stop":
                    db_exec("UPDATE child_bots SET status='stopped' WHERE id=?", (cid,))
                    _stop(cid)
                elif act == "start":
                    if row["status"] == "expired" or _sub_over(row):
                        bot_instance.answer_callback_query(call.id, "اشتراک این ربات تمام شده؛ اول تمدید کن.", show_alert=True)
                        return
                    db_exec("UPDATE child_bots SET status='active' WHERE id=?", (cid,))
                    _reset_backoff(cid)
                    _spawn(db_exec("SELECT * FROM child_bots WHERE id=?", (cid,), fetchone=True))
                elif act == "extend":
                    new_end = extend_child(cid)
                    end_dt = parse_sub_dt(new_end) if new_end else None
                    if not end_dt:
                        bot_instance.answer_callback_query(call.id, "تمدید انجام نشد (ربات پیدا نشد).", show_alert=True)
                        return
                    _tell_owner(row["owner_id"], f"✅ اشتراک @{_esc(row['bot_username'])} توسط ادمین یک سال تمدید شد.\n"
                                f"📅 پایان جدید: {_fa(to_jalali(end_dt.date()))}")
                elif act == "restart":
                    if row["status"] == "expired" or _sub_over(row):
                        bot_instance.answer_callback_query(call.id, "اشتراک این ربات تمام شده؛ اول تمدید کن.", show_alert=True)
                        return
                    # ریستارتِ رباتِ «متوقف» = اجرای دوباره؛ بدون این، پروسه با وضعیت stopped و بدون نگهبان بالا می‌آمد
                    db_exec("UPDATE child_bots SET status='active' WHERE id=? AND status='stopped'", (cid,))
                    _stop(cid)
                    _reset_backoff(cid)
                    _spawn(db_exec("SELECT * FROM child_bots WHERE id=?", (cid,), fetchone=True))
            bot_instance.answer_callback_query(call.id, "انجام شد ✅")
            time_module.sleep(1)
            try:
                bot_instance.edit_message_text(_children_text(), chat_id, call.message.message_id, reply_markup=_children_kb())
            except Exception:
                pass
        except Exception as e:
            bot_instance.send_message(call.message.chat.id, f"❌ خطا: <code>{_esc(redact(e))}</code>")
