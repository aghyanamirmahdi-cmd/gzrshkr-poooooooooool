# -*- coding: utf-8 -*-
"""
یادآور پیامکی (sms.ir) و یادآور تکلیف.

کلید و قالب‌های sms.ir از پنل ربات تنظیم می‌شوند. در ربات‌های ساخته‌شده پیامک پیش‌فرض خاموش است و
مالک ربات باید آن را با پنل پیامکی خودش روشن کند (اعتبار ربات مادر هرگز مصرف نمی‌شود).

حریم خصوصی شماره‌ها:
• شماره فقط با دکمه‌ی «ارسال شماره‌ی من» تلگرام و فقط برای خود کاربر پذیرفته می‌شود.
• رمزشده با کلید جداگانه‌ی PHONE_ENC_KEY ذخیره می‌شود و به user_id گره خورده است.
• هیچ صفحه، خروجی یا لاگی شماره‌ی کامل را نشان نمی‌دهد (حتی به ادمین/مالک).
• شماره، بدنه‌ی درخواست و متن خطای شبکه هیچ‌وقت چاپ نمی‌شود.

متغیرهای محیطی:
  PHONE_ENC_KEY            کلید Fernet (اجباری برای ذخیره‌ی شماره)
  SMSIR_API_KEY            کلید وب‌سرویس sms.ir
  SMSIR_TEMPLATE_HOMEWORK  شناسه‌ی قالب تکلیف  (پارامترها: NAME ، TITLE)
  SMSIR_TEMPLATE_INACTIVE  شناسه‌ی قالب بی‌مطالعه (پارامترها: NAME ، DAYS)
  SMS_MAIN_ADMIN_ID        ادمین اصلی (خالی = اولین آیدی ADMIN_IDS)
  SMS_DAILY_LIMIT          سقف پیامک روزانه (پیش‌فرض ۵۰۰)
"""
import html
import os
import re
import threading
import time
from datetime import date, datetime, timedelta

import requests
from telebot import types

import bot_core as core
from jalali import parse_jalali, to_jalali

API_URL = "https://api.sms.ir/v1/send/verify"
PREFIX = "p1:"
BTN_HOMEWORK = "📝 یادآور تکلیف"
BTN_ADMIN = "📱 یادآور پیامکی"
BTN_CONTACT = "📲 ارسال شماره‌ی من"
MAX_HOMEWORK = 10
PARAM_MAX = 25          # sms.ir مقدار بلندتر از ۲۵ نویسه را رد می‌کند
_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


# ---------------- جدول‌ها (در init_db ساخته می‌شوند) ----------------
_TABLES = {
    "sms_phones": (["user_id", "phone_enc", "created_at", "last_inactive_sent", "sent_count", "warned_for", "warned_at"], "user_id"),
    "homework_reminders": (["id", "user_id", "title", "due_at", "created_at", "sent_at", "repeat_days"], "id"),
}


def init_tables(db_exec):
    db_exec("""CREATE TABLE IF NOT EXISTS sms_phones (
        user_id INTEGER PRIMARY KEY, phone_enc TEXT DEFAULT '',
        created_at TEXT DEFAULT '', last_inactive_sent TEXT DEFAULT '')""")
    db_exec("""CREATE TABLE IF NOT EXISTS homework_reminders (
        id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, title TEXT DEFAULT '',
        due_at TEXT DEFAULT '', created_at TEXT DEFAULT '', sent_at TEXT DEFAULT '')""")
    for table, col, kind in (("sms_phones", "sent_count", "INTEGER DEFAULT 0"),
                             ("sms_phones", "warned_for", "TEXT DEFAULT ''"),
                             ("sms_phones", "warned_at", "TEXT DEFAULT ''"),
                             ("homework_reminders", "repeat_days", "INTEGER DEFAULT 0")):
        if col not in [r["name"] for r in db_exec(f"PRAGMA table_info({table})", fetchall=True)]:
            db_exec(f"ALTER TABLE {table} ADD COLUMN {col} {kind}")


# ---------------- رمزگذاری و شماره ----------------
def key_problem() -> str:
    """علت دقیق کار نکردن PHONE_ENC_KEY (خالی = سالم). مقدار کلید هرگز نمایش داده نمی‌شود."""
    raw = os.environ.get("PHONE_ENC_KEY")
    key = (raw or "").strip()
    child = os.getenv("IS_CHILD_BOT") == "1"
    if not key:
        why = "متغیر وجود ندارد." if raw is None else "متغیر هست ولی مقدارش خالی است."
        similar = [n for n in os.environ if n != "PHONE_ENC_KEY"
                   and "PHONEENC" in n.upper().replace("_", "").replace("-", "").replace(" ", "")]
        if similar:
            why += " نام مشابه (اشتباه تایپی/فاصله): " + ", ".join(repr(n) for n in similar)
    else:
        try:
            from cryptography.fernet import Fernet
        except Exception as e:
            return f"کتابخانه‌ی cryptography بارگذاری نشد ({type(e).__name__})."
        try:
            Fernet(key.encode())
            return ""
        except Exception:
            why = f"مقدار نامعتبر است: طول {len(key)} (باید 44 باشد)."
            if key[0] in "\"'" or key[-1] in "\"'":
                why += " دور آن گیومه است."
            if key.startswith("PHONE_ENC_KEY"):
                why += " نام متغیر هم داخل مقدار کپی شده."
            if not key.endswith("="):
                why += " = آخر آن جا افتاده."
    if child:
        why += "\nاین ربات فرزند است: کلید را روی سرویس ربات مادر بگذار و مادر را Redeploy کن."
    else:
        service = os.getenv("RENDER_SERVICE_NAME", "نامشخص")
        why += f"\nاین ربات مادر است. سرویس Render: {service}"
    return why


def _fernet():
    key = os.getenv("PHONE_ENC_KEY", "").strip()
    if not key:
        return None
    try:
        from cryptography.fernet import Fernet
        return Fernet(key.encode())
    except Exception:
        print("⚠️ PHONE_ENC_KEY نامعتبر است؛ ذخیره‌ی شماره غیرفعال است.")
        return None


def normalize_phone(raw: str):
    s = re.sub(r"[\s\-()]", "", str(raw or "").translate(_DIGITS))
    m = re.fullmatch(r"(?:\+98|0098|98|0)?(9\d{9})", s)
    return "0" + m.group(1) if m else None


def save_phone(uid: int, phone: str) -> bool:
    f = _fernet()
    if f is None:
        return False
    token = PREFIX + f.encrypt(f"{uid}:{phone}".encode()).decode()
    core.db_exec("""INSERT INTO sms_phones (user_id, phone_enc, created_at) VALUES (?, ?, ?)
        ON CONFLICT(user_id) DO UPDATE SET phone_enc=excluded.phone_enc, created_at=excluded.created_at,
        last_inactive_sent='', sent_count=0,
        warned_for='', warned_at=''""", (uid, token, core.dt_str()))
    return True


def get_phone(uid: int):
    """فقط برای ارسال و نمایش ماسک‌شده به خود کاربر."""
    row = core.db_exec("SELECT phone_enc FROM sms_phones WHERE user_id=?", (uid,), fetchone=True)
    f = _fernet()
    if not row or f is None or not (row["phone_enc"] or "").startswith(PREFIX):
        return None
    try:
        owner, phone = f.decrypt(row["phone_enc"][len(PREFIX):].encode()).decode().split(":", 1)
    except Exception:
        return None
    return phone if owner == str(uid) else None


def delete_phone(uid: int):
    # ردیف خالی می‌ماند تا بازیابی ادغامی، شماره‌ی حذف‌شده را برنگرداند
    core.db_exec("UPDATE sms_phones SET phone_enc='' WHERE user_id=?", (uid,))


def main_admin_id():
    for x in [os.getenv("SMS_MAIN_ADMIN_ID", "")] + os.getenv("ADMIN_IDS", "").split(","):
        if x.strip().isdigit():
            return int(x.strip())
    return None


# ---------------- تنظیمات و ارسال ----------------
def schedule() -> list:
    """[۳] = هر ۳ شب؛ [۲،۵،۱۰] = فقط در همین شب‌ها."""
    raw = core.get_setting("sms_schedule", "") or core.get_setting("sms_inactive_nights", "3")
    vals = sorted({int(x) for x in re.findall(r"\d+", raw) if 1 <= int(x) <= 60})
    return vals or [3]


def schedule_text() -> str:
    s = schedule()
    return f"هر {s[0]} شب" if len(s) == 1 else "شب‌های " + "، ".join(map(str, s))


def send_time() -> str:
    v = core.get_setting("sms_send_time", "")
    if v:
        return v
    hour = core.safe_int(core.get_setting("sms_send_hour", "21"), 21) or 21
    return f"{min(22, max(8, hour)):02d}:00"


def max_repeats() -> int:
    return core.safe_int(core.get_setting("sms_max_repeats", "0"), 0) or 0


def min_hours() -> float:
    return core.safe_float(core.get_setting("sms_min_hours", "0"), 0.0) or 0.0


def off_days() -> set:
    """شماره‌ی روز هفته به روش date.weekday(): دوشنبه=۰ ... جمعه=۴."""
    return {int(x) for x in core.get_setting("sms_off_days", "").split(",") if x.isdigit()}


def homework_sms_on() -> bool:
    return core.get_setting("sms_homework_on", "1") == "1"


def inactive_enabled() -> bool:
    return core.get_setting("sms_inactive_on", "0") == "1"


def sms_enabled() -> bool:
    return core.get_setting("sms_enabled", "0" if core.IS_CHILD_BOT else "1") == "1"


def api_key() -> str:
    """از پنل (رمزشده در دیتابیس)؛ اگر خالی بود از متغیر محیطی."""
    v, f = core.get_setting("sms_api_key", ""), _fernet()
    if v.startswith(PREFIX) and f:
        try:
            return f.decrypt(v[len(PREFIX):].encode()).decode()
        except Exception:
            return ""
    return os.getenv("SMSIR_API_KEY", "").strip()


def set_api_key(key: str) -> bool:
    f = _fernet()
    if f is None:
        return False
    core.set_setting("sms_api_key", PREFIX + f.encrypt(key.encode()).decode())
    return True


def daily_limit() -> int:
    v = core.get_setting("sms_daily_limit", "") or os.getenv("SMS_DAILY_LIMIT", "500")
    return core.safe_int(v, 500)


# متغیرهای قابل استفاده در هر قالب
PARAMS = {"HOMEWORK": ("NAME", "TITLE", "DATE", "TIME"), "INACTIVE": ("NAME", "DAYS", "DATE"),
          "WARNING": ("NAME", "DAYS", "WHEN", "BANDAYS", "DATE"), "PARENT": ("NAME", "DAYS", "DATE")}
_DEFAULT_PARAMS = {"HOMEWORK": ("NAME", "TITLE"), "INACTIVE": ("NAME", "DAYS"),
                   "WARNING": ("NAME", "DAYS", "WHEN", "BANDAYS"), "PARENT": ("NAME", "DAYS")}
KINDS = {"HOMEWORK": "تکلیف", "INACTIVE": "بی‌مطالعه", "WARNING": "اخطار محرومیت", "PARENT": "والدین"}
# متن پیشنهادی برای ثبت در پنل sms.ir (متغیرها همان پیش‌فرض‌های بالا هستند)
SUGGESTED = {
    "HOMEWORK": "#NAME# عزیز\nیادآوری تکلیف: #TITLE#\nالان وقت انجامش است.\nربات مطالعه",
    "INACTIVE": "#NAME# عزیز\n#DAYS# روز است مطالعه‌ای ثبت نکرده‌ای.\nامروز حتی با یک ساعت شروع کن.\nربات مطالعه",
    "WARNING": "#NAME# عزیز، اخطار محرومیت\n#DAYS# روز است گزارشی ثبت نکرده‌ای.\n"
               "اگر تا پایان #WHEN# ثبت نکنی، #BANDAYS# روز محروم می‌شوی.\nربات مطالعه",
    "PARENT": "ولی گرامی\n#NAME# #DAYS# روز است مطالعه‌ای ثبت نکرده است.\nربات مطالعه",
}


def parse_template(kind: str, text: str):
    """«123456» یا «123456 NAME DATE» یا «123456 student=NAME» → (شناسه، [(نام در قالب، مقدار)])."""
    parts = str(text or "").translate(_DIGITS).replace("#", "").replace("،", " ").replace(",", " ").split()
    if not parts or not re.fullmatch(r"\d{1,10}", parts[0]):
        return None
    pairs = []
    for token in parts[1:] or _DEFAULT_PARAMS[kind]:
        name, _, value = token.partition("=")
        value = (value or name).upper()
        if value not in PARAMS[kind] or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,29}", name):
            return None
        pairs.append((name, value))
    return int(parts[0]), pairs


def _template(kind: str):
    return parse_template(kind, core.get_setting("sms_tpl_" + kind.lower(), "")
                          or os.getenv("SMSIR_TEMPLATE_" + kind, ""))


def ready(kind: str) -> bool:
    return bool(sms_enabled() and api_key() and _template(kind) and _fernet())


def _sent_today() -> int:
    day, _, n = core.get_setting("sms_count", "").partition(":")
    return int(n) if day == core.today_str() and n.isdigit() else 0


def _post(phone: str, kind: str, params: dict):
    """(موفق؟، توضیح کوتاه بدون هیچ اطلاعات حساس)."""
    if not ready(kind):
        return False, "تنظیم نشده"
    if _sent_today() >= daily_limit():
        return False, "سقف روزانه پر شده"
    template_id, pairs = _template(kind)
    params = {"DATE": to_jalali(core.today()), **params}
    body = {"mobile": phone, "templateId": template_id,
            "parameters": [{"name": name, "value": (str(params.get(value, "")).strip() or "-")[:PARAM_MAX]}
                           for name, value in pairs]}
    try:
        r = requests.post(API_URL, json=body, timeout=10,
                          headers={"X-API-KEY": api_key(), "Accept": "application/json"})
        status = r.json().get("status")
        if r.status_code != 200 or status != 1:
            why = f"http={r.status_code} status={core.safe_int(status, -1)}"
            print(f"sms.ir send failed: {why}")
            return False, why
    except Exception as e:
        print(f"sms.ir send error: {type(e).__name__}")   # متن خطا عمداً چاپ نمی‌شود
        return False, "خطای ارتباط"
    core.set_setting("sms_count", f"{core.today_str()}:{_sent_today() + 1}")
    return True, "ارسال شد"


def parent_sms_on() -> bool:
    return core.get_setting("sms_parent_on", "1") == "1"


def parent_days() -> list:
    """در چند روزِ پشت‌سرهم بدون مطالعه برای والدین پیامک برود؛ هر عدد یک پیامک (حداکثر ۳ نوبت)."""
    raw = core.get_setting("sms_parent_days", "") or "3,6"
    vals = sorted({int(x) for x in re.findall(r"\d+", raw) if 1 <= int(x) <= 60})[:3]
    return vals or [3, 6]


def parent_month_cap() -> int:
    return core.safe_int(core.get_setting("sms_parent_month", "3"), 3)


def send_sms(uid: int, kind: str, params: dict) -> bool:
    phone = get_phone(uid)
    return bool(phone) and _post(phone, kind, params)[0]


def warning_on() -> bool:
    return core.get_setting("sms_warning_on", "0") == "1"


def warn_before() -> int:
    """۱ = همان شبِ آخر (امشب)، ۲ = از شب قبلش (فردا شب)."""
    return 1 if core.get_setting("sms_warn_before", "2") == "1" else 2


# ---------------- زمان‌بند ----------------
def _can_receive(uid: int) -> bool:
    return (core.is_staff(uid) or core.is_allowed(uid)) and not core.is_banned(uid)


def _name(uid: int) -> str:
    u = core.get_user(uid)
    return ((u["first_name"] if u else "") or "دوست").strip()


def _telegram(uid: int, text: str):
    try:
        core.bot.send_message(uid, text)
    except Exception:
        pass


def run_homework(current: datetime):
    now_s = current.strftime("%Y-%m-%d %H:%M")
    late = (current - timedelta(hours=6)).strftime("%Y-%m-%d %H:%M")
    rows = core.db_exec("SELECT * FROM homework_reminders WHERE sent_at='' AND due_at<=?", (now_s,), fetchall=True) or []
    for r in rows:
        uid = int(r["user_id"])
        # اول علامت «ارسال‌شده» تا هیچ‌وقت دو بار پیامک نرود
        core.db_exec("UPDATE homework_reminders SET sent_at=? WHERE id=?", (now_s, r["id"]))
        step = int(r["repeat_days"] or 0)
        if step:          # یادآور تکراری: نوبت بعدیِ آینده ساخته می‌شود
            nxt = datetime.strptime(r["due_at"], "%Y-%m-%d %H:%M")
            while nxt.strftime("%Y-%m-%d %H:%M") <= now_s:
                nxt += timedelta(days=step)
            core.db_exec("""INSERT INTO homework_reminders (user_id, title, due_at, created_at, repeat_days)
                VALUES (?, ?, ?, ?, ?)""", (uid, r["title"], nxt.strftime("%Y-%m-%d %H:%M"), core.dt_str(), step))
        if not _can_receive(uid):
            continue
        _telegram(uid, f"📝 یادآور تکلیف:\n<b>{html.escape(r['title'], quote=False)}</b>")
        if r["due_at"] >= late and homework_sms_on():   # بعد از خاموشی طولانی، پیامک دیرهنگام نرود
            send_sms(uid, "HOMEWORK", {"NAME": _name(uid), "TITLE": r["title"],
                                       "DATE": to_jalali(date.fromisoformat(r["due_at"][:10])),
                                       "TIME": r["due_at"][11:]})


def inactive_days(uid: int, since: str, today: date) -> int:
    """روزهای بدون مطالعه؛ از آخرین مطالعه یا از روز ثبت شماره (هرکدام جدیدتر)."""
    need = min_hours()
    cond = "study_hours>=?" if need > 0 else "(study_hours>? OR tests_count>0 OR pages_count>0)"
    row = core.db_exec(f"SELECT MAX(report_date) AS d FROM reports WHERE user_id=? AND report_date<=? AND {cond}",
                       (uid, today.isoformat(), need), fetchone=True)
    ref = max((row["d"] if row and row["d"] else ""), (since or "")[:10])
    try:
        return (today - date.fromisoformat(ref)).days
    except ValueError:
        return 0


def days_to_ban(uid: int, today: date):
    """(چند روز تا محرومیت خودکار، روزهای بدون گزارش) با همان قواعد محرومیت ربات؛ None = محروم نمی‌شود."""
    if core.is_staff(uid) or not core.is_allowed(uid) or core.is_banned(uid) or core.access_kind(uid) == "trial":
        return None
    missed = core.missed_days_since_last_report(uid)
    ban_day = today + timedelta(days=core.get_autoban_after_days() - missed)
    user = core.get_user(uid)
    try:
        grace = date.fromisoformat(str(user["grace_until"])[:10])
        ban_day = max(ban_day, grace + timedelta(days=1))
    except (TypeError, ValueError):
        pass
    return (ban_day - today).days, missed, ban_day


def run_warning(current: datetime):
    if (not warning_on() or not core.autoban_is_enabled() or not ready("WARNING")
            or not send_time() <= current.strftime("%H:%M") < "23:00"):
        return
    today = current.date()
    for r in core.db_exec("SELECT user_id, warned_for FROM sms_phones WHERE phone_enc<>''", fetchall=True) or []:
        uid = int(r["user_id"])
        info = days_to_ban(uid, today)
        if not info:
            continue
        left, missed, ban_day = info
        if not 1 <= left <= warn_before() or r["warned_for"] == ban_day.isoformat():
            continue
        core.db_exec("UPDATE sms_phones SET warned_for=?, warned_at=? WHERE user_id=?",
                     (ban_day.isoformat(), today.isoformat(), uid))
        when = "امشب" if left == 1 else "فردا شب"
        ban = core.get_auto_ban_days()
        if send_sms(uid, "WARNING", {"NAME": _name(uid), "DAYS": missed, "WHEN": when, "BANDAYS": ban}):
            _telegram(uid, f"⚠️ <b>اخطار محرومیت</b>\n{missed} روز است گزارشی ثبت نکرده‌ای. "
                           f"اگر تا پایان {when} ثبت نکنی، {ban} روز محروم می‌شوی.")


def run_inactive(current: datetime):
    today = current.date()
    if (not inactive_enabled() or not ready("INACTIVE") or today.weekday() in off_days()
            or not send_time() <= current.strftime("%H:%M") < "23:00"):
        return
    plan, limit = schedule(), max_repeats()
    rows = core.db_exec("""SELECT p.user_id, p.created_at, p.last_inactive_sent, p.sent_count, p.warned_at FROM sms_phones p
        JOIN users u ON u.user_id=p.user_id
        WHERE p.phone_enc<>'' AND u.reminders_enabled=1""", fetchall=True) or []
    for r in rows:
        uid = int(r["user_id"])
        days = inactive_days(uid, r["created_at"], today)
        last = date.fromisoformat(r["last_inactive_sent"][:10]) if r["last_inactive_sent"] else None
        count = int(r["sent_count"] or 0)
        if last and today - timedelta(days=days) >= last:     # دوباره درس خوانده؛ شمارش از نو
            count = 0
        if last == today or r["warned_at"] == today.isoformat():   # یک شب دو پیامک نرود
            continue
        if len(plan) > 1:
            passed = sum(1 for n in plan if n <= days)
            due, new_count = passed > count, passed
        else:
            due = days >= plan[0] and (not last or (today - last).days >= plan[0])
            due, new_count = due and (not limit or count < limit), count + 1
        if not due or not _can_receive(uid):
            continue
        core.db_exec("UPDATE sms_phones SET last_inactive_sent=?, sent_count=? WHERE user_id=?",
                     (today.isoformat(), new_count, uid))
        if send_sms(uid, "INACTIVE", {"NAME": _name(uid), "DAYS": days}):
            _telegram(uid, f"⏰ {days} روز است مطالعه‌ای ثبت نکرده‌ای. امروز یک شروع کوچک داشته باش.")


def _worker():
    while True:
        for job in (run_homework, run_warning, run_inactive):
            try:
                job(core.now())
            except Exception as e:
                print(f"sms worker error: {type(e).__name__}")
        time.sleep(60)


def start_worker():
    threading.Thread(target=_worker, daemon=True).start()


# ---------------- رابط کاربر ----------------
def _ikb(*rows):
    kb = types.InlineKeyboardMarkup()
    for row in rows:
        kb.row(*[types.InlineKeyboardButton(t, callback_data=d) for t, d in row])
    return kb


def show_phone_menu(chat_id: int, uid: int):
    p = get_phone(uid)
    status = f"ثبت‌شده: <code>{p[:4]}•••••{p[-2:]}</code>" if p else "هنوز شماره‌ای ثبت نکرده‌ای."
    rows = [[("📲 ثبت/تغییر شماره", "sms:add")]]
    if p:
        rows.append([("🗑 حذف شماره", "sms:del")])
    core.bot.send_message(chat_id, "📱 <b>یادآور پیامکی</b>\n\n" + status +
                          "\n\n🔒 شماره رمزگذاری می‌شود و در هیچ بخشی از ربات به دیگران (حتی مدیران) نمایش داده نمی‌شود."
                          "\nفقط برای پیامک یادآور استفاده می‌شود.", reply_markup=_ikb(*rows))


_REPEAT = {1: " 🔁 روزانه", 7: " 🔁 هفتگی"}


def _list_homework(chat_id: int, uid: int):
    rows = core.db_exec("SELECT * FROM homework_reminders WHERE user_id=? AND sent_at='' ORDER BY due_at",
                        (uid,), fetchall=True) or []
    lines, buttons = ["📝 <b>یادآورهای تکلیف</b>"], []
    for i, r in enumerate(rows, 1):
        d = date.fromisoformat(r["due_at"][:10])
        lines.append(f"{i}. {html.escape(r['title'], quote=False)} — {to_jalali(d)} ساعت {r['due_at'][11:]}{_REPEAT.get(int(r['repeat_days'] or 0), '')}")
        buttons.append([(f"🗑 حذف شماره‌ی {i}", f"sms:hwdel:{r['id']}")])
    if not rows:
        lines.append("یادآور فعالی نداری.")
    if sms_enabled() and not get_phone(uid):
        lines.append("\nℹ️ برای دریافت پیامک، در پروفایل شماره‌ات را ثبت کن. بدون آن فقط در تلگرام یادآوری می‌شود.")
    core.bot.send_message(chat_id, "\n".join(lines),
                          reply_markup=_ikb(*buttons, [("➕ یادآور جدید", "sms:hwnew")]))


_WEEK = [(5, "شنبه"), (6, "یکشنبه"), (0, "دوشنبه"), (1, "سه‌شنبه"), (2, "چهارشنبه"), (3, "پنجشنبه"), (4, "جمعه")]


def _admin_panel(chat_id: int):
    ok = lambda b: "✅" if b else "❌"
    if not sms_enabled():
        core.bot.send_message(chat_id, "📱 <b>پنل پیامکی: خاموش</b>\n\nبرای استفاده، پنل sms.ir خودت را لازم داری.",
                              reply_markup=_ikb([("✅ فعال‌سازی پیامک", "sms:a:power")]))
        return

    def tpl(kind):
        t = _template(kind)
        return f"{t[0]} ({' '.join(n if n == v else n + '=' + v for n, v in t[1])})" if t else "❌"

    count = core.db_exec("SELECT COUNT(*) AS c FROM sms_phones WHERE phone_enc<>''", fetchone=True)["c"]
    off = "، ".join(t for d, t in _WEEK if d in off_days()) or "ندارد"
    repeats = "" if len(schedule()) > 1 else f"\nحداکثر تکرار: {max_repeats() or 'نامحدود'}"
    text = (f"📱 <b>پنل پیامکی: روشن</b>\n\n"
            f"کلید sms.ir: {ok(api_key())}\n"
            f"پیامک تکلیف: {ok(homework_sms_on())} — قالب: {tpl('HOMEWORK')}\n"
            f"پیامک بی‌مطالعه: {ok(inactive_enabled())} — قالب: {tpl('INACTIVE')}\n"
            f"اخطار محرومیت: {ok(warning_on())} ({'امشب' if warn_before() == 1 else 'فردا شب'}) — قالب: {tpl('WARNING')}\n\n"
            f"پیامک والدین: {ok(parent_sms_on())} — قالب: {tpl('PARENT')}\n"
            f"  بعد از {'، '.join(map(str, parent_days()))} روز بی‌مطالعه؛ سقف ۳۰ روزه برای هر والد: {parent_month_cap()}\n\n"
            f"زمان‌بندی: {schedule_text()}، ساعت {send_time()}{repeats}\n"
            f"حداقل مطالعه: {f'{min_hours():g} ساعت' if min_hours() else 'هر گزارشی کافی است'}\n"
            f"روزهای بدون ارسال: {off}\n\n"
            f"کاربران ثبت‌شده: {count} | پیامک امروز: {_sent_today()} از {daily_limit()}")
    if _fernet() is None:
        text += "\n\n⚠️ پیامک کار نمی‌کند. علت (PHONE_ENC_KEY):\n" + html.escape(key_problem(), quote=False)
    if warning_on() and not core.autoban_is_enabled():
        text += "\n\n⚠️ محرومیت خودکار خاموش است؛ اخطاری ارسال نمی‌شود."
    if core.autoban_is_enabled() and schedule()[0] >= core.get_autoban_after_days():
        text += "\n\n⚠️ محرومیت خودکار زودتر از اولین یادآور اعمال می‌شود؛ تعداد شب‌ها را کمتر کن."
    core.bot.send_message(chat_id, text, reply_markup=_ikb(
        [("🔑 کلید sms.ir", "sms:a:apikey"), ("📊 سقف روزانه", "sms:a:limit")],
        [("📋 متن قالب‌ها و ثبت کد", "sms:a:templates")],
        [("پیامک تکلیف روشن/خاموش", "sms:a:hwtoggle")],
        [("پیامک بی‌مطالعه روشن/خاموش", "sms:a:toggle")],
        [("اخطار محرومیت روشن/خاموش", "sms:a:wtoggle")],
        [("⚠️ زمان اخطار: امشب / فردا شب", "sms:a:wwhen")],
        [("👨‍👩‍👧 پیامک والدین روشن/خاموش", "sms:a:ptoggle")],
        [("👨‍👩‍👧 روزهای ارسال", "sms:a:pdays"), ("👨‍👩‍👧 سقف ۳۰ روزه", "sms:a:pmonth")],
        [("🌙 شب‌ها", "sms:a:schedule"), ("🕘 ساعت", "sms:a:time")],
        [("🔁 حداکثر تکرار", "sms:a:repeats"), ("📚 حداقل مطالعه", "sms:a:minh")],
        [("📅 روزهای بدون ارسال", "sms:a:days")],
        [("🧪 تست با شماره‌ی دلخواه", "sms:a:test")],
        [("⛔ خاموش‌کردن پیامک", "sms:a:power")]))


def _days_kb():
    return _ikb(*[[(("🚫 " if d in off_days() else "✅ ") + t, f"sms:a:day{d}")] for d, t in _WEEK],
                [("↩️ برگشت به پنل", "sms:a:panel")])


_TPL_ACTION = {"HOMEWORK": "tplh", "INACTIVE": "tpli", "WARNING": "tplw", "PARENT": "tplp"}


def _show_templates(chat_id: int):
    core.bot.send_message(chat_id, "📋 روی متن هر قالب بزن تا کپی شود، در پنل sms.ir (بخش ارسال سریع) ثبتش کن "
                                   "و بعد از تأیید، با دکمه‌ی زیر همان متن، کدش را وارد کن.")
    for kind, label in KINDS.items():
        current = _template(kind)
        core.bot.send_message(
            chat_id, f"<b>قالب {label}</b> — کد فعلی: {current[0] if current else 'ثبت نشده'}\n\n"
                     f"<pre>{html.escape(SUGGESTED[kind], quote=False)}</pre>",
            reply_markup=_ikb([(f"✍️ ثبت کد قالب {label}", f"sms:a:{_TPL_ACTION[kind]}")]))


def _send_test(chat_id: int, phone: str):
    sample = {"NAME": "کاربر", "TITLE": "تست", "DAYS": 3, "TIME": core.now().strftime("%H:%M"),
              "WHEN": "فردا شب", "BANDAYS": core.get_auto_ban_days()}
    lines = []
    for kind, label in KINDS.items():
        ok, why = _post(phone, kind, sample)
        lines.append(f"{'✅' if ok else '❌'} {label}: {why}")
    core.bot.send_message(chat_id, "نتیجه‌ی تست:\n" + "\n".join(lines))


# دکمه -> (state، پرسش)
_ASK = {
    "apikey": ("sms_apikey", "کلید وب‌سرویس (API Key) پنل sms.ir را بفرست. پیامت بعد از ذخیره پاک می‌شود."),
    "tplh": ("sms_tplh", "شناسه‌ی قالب تکلیف و متغیرهایش را بفرست.\nمتغیرها: NAME TITLE DATE TIME\n"
                         "مثال: 123456 NAME TITLE TIME\nاگر نام متغیر در قالب فرق دارد: 123456 student=NAME"),
    "tpli": ("sms_tpli", "شناسه‌ی قالب بی‌مطالعه و متغیرهایش را بفرست.\nمتغیرها: NAME DAYS DATE\n"
                         "مثال: 123456 NAME DAYS"),
    "tplw": ("sms_tplw", "کد قالب اخطار محرومیت را بفرست. اگر متن پیشنهادی را ثبت کرده‌ای، فقط عدد کافی است.\n"
                         "متغیرها: NAME DAYS WHEN BANDAYS DATE"),
    "tplp": ("sms_tplp", "کد قالب والدین را بفرست. اگر متن پیشنهادی را ثبت کرده‌ای، فقط عدد کافی است.\n"
                         "متغیرها: NAME DAYS DATE"),
    "pdays": ("sms_pdays", "بعد از چند روز بی‌مطالعه به والدین پیامک برود؟ (حداکثر ۳ عدد، مثال: 3 6)\n"
                           "هر عدد یک پیامک است؛ بعد از آخرین عدد تا درس خواندن دوباره پیامکی نمی‌رود."),
    "pmonth": ("sms_pmonth", "هر والد در ۳۰ روز حداکثر چند پیامک بگیرد؟ (۱ تا ۳۰)"),
    "test": ("sms_testnum", "شماره‌ی تست را بفرست (مثال: 09123456789). همه‌ی قالب‌های تنظیم‌شده به آن ارسال "
                            "می‌شوند و از اعتبار پنل کم می‌شود."),
    "limit": ("sms_limit", "حداکثر چند پیامک در روز ارسال شود؟ (۱ تا ۱۰۰۰۰)"),
    "schedule": ("sms_schedule", "یک عدد = هر چند شب (مثال: 3)\nچند عدد = فقط در همان شب‌ها (مثال: 2 5 10)"),
    "time": ("sms_time", "ساعت ارسال بین 08:00 و 22:30 (مثال: 21:30)"),
    "repeats": ("sms_repeats", "پشت سر هم حداکثر چند یادآور برود؟ (0 = نامحدود)\nفقط برای حالت «هر چند شب»."),
    "minh": ("sms_minh", "کمتر از چند ساعت مطالعه «نخوانده» حساب شود؟ (0 = هر گزارشی کافی است)"),
}
_NUMERIC = {"sms_pmonth": ("sms_parent_month", 1, 30), "sms_limit": ("sms_daily_limit", 1, 10000), "sms_repeats": ("sms_max_repeats", 0, 100)}


def _parse_setting(state: str, raw: str):
    """(کلید، مقدار) یا None اگر ورودی نامعتبر بود."""
    text = raw.translate(_DIGITS).strip()
    if state == "sms_pdays":
        nums = sorted({int(n) for n in re.findall(r"\d+", text)})
        if not 1 <= len(nums) <= 3 or re.sub(r"[\d\s,،]", "", text) or not all(1 <= n <= 60 for n in nums):
            return None
        return "sms_parent_days", ",".join(map(str, nums))
    if state in ("sms_tplh", "sms_tpli", "sms_tplw", "sms_tplp"):
        kind = {"sms_tplh": "HOMEWORK", "sms_tpli": "INACTIVE", "sms_tplw": "WARNING",
                "sms_tplp": "PARENT"}[state]
        return ("sms_tpl_" + kind.lower(), text) if parse_template(kind, text) else None
    if state == "sms_schedule":
        nums = re.findall(r"\d+", text)
        if not nums or re.sub(r"[\d\s,،]", "", text) or not all(1 <= int(n) <= 60 for n in nums):
            return None
        return "sms_schedule", ",".join(map(str, sorted({int(n) for n in nums})))
    if state == "sms_time":
        m = re.fullmatch(r"(\d{1,2}):([0-5]\d)", text)
        value = f"{int(m.group(1)):02d}:{m.group(2)}" if m else ""
        return ("sms_send_time", value) if "08:00" <= value <= "22:30" else None
    if state == "sms_minh":
        h = core.safe_float(text.replace("٫", "."), None)
        return ("sms_min_hours", f"{h:g}") if h is not None and 0 <= h <= 16 else None
    key, lo, hi = _NUMERIC[state]
    n = core.safe_int(text, None)
    return (key, str(n)) if n is not None and lo <= n <= hi else None


def handle_text(message, text: str) -> bool:
    """دکمه‌های منو؛ True یعنی پیام مصرف شد."""
    uid = message.from_user.id
    if text == BTN_HOMEWORK:
        _list_homework(message.chat.id, uid)
        return True
    if text == BTN_ADMIN and uid == main_admin_id() and core.is_admin(uid):
        _admin_panel(message.chat.id)
        return True
    return False


def handle_state(message, st) -> bool:
    uid, chat_id, state = message.from_user.id, message.chat.id, st["state"]
    raw = (message.text or "").strip()
    data = st.get("data") or {}
    if not _can_receive(uid):
        core.clear_state(uid)
        return False
    if state.startswith("sms_"):
        if uid != main_admin_id() or not core.is_admin(uid) or message.chat.type != "private":
            core.clear_state(uid)
            return False
        if state == "sms_apikey":
            try:
                core.bot.delete_message(chat_id, message.message_id)
            except Exception:
                core.bot.send_message(chat_id, "⚠️ پیام کلید را خودت از چت پاک کن.")
            if not re.fullmatch(r"[A-Za-z0-9._\-]{20,200}", raw):
                core.bot.send_message(chat_id, "❌ کلید معتبر نیست. دوباره بفرست یا /cancel")
                return True
            if not set_api_key(raw):
                core.clear_state(uid)
                core.bot.send_message(chat_id, "❌ ذخیره نشد. علت (PHONE_ENC_KEY):\n" + key_problem())
                return True
        elif state == "sms_testnum":
            phone = normalize_phone(raw)
            if not phone:
                core.bot.send_message(chat_id, "❌ شماره‌ی موبایل ایران بفرست یا /cancel")
                return True
            try:
                core.bot.delete_message(chat_id, message.message_id)
            except Exception:
                pass
            core.clear_state(uid)
            _send_test(chat_id, phone)          # شماره‌ی تست جایی ذخیره نمی‌شود
            return True
        else:
            parsed = _parse_setting(state, raw)
            if parsed is None:
                core.bot.send_message(chat_id, "❌ مقدار نامعتبر است. طبق مثال دوباره بفرست یا /cancel")
                return True
            core.set_setting(*parsed)
        core.clear_state(uid)
        _admin_panel(chat_id)
    elif state == "hw_title":
        if not raw or len(raw) > 60:
            core.bot.send_message(chat_id, "❌ عنوان را کوتاه بنویس (حداکثر ۶۰ حرف).")
            return True
        core.set_state(uid, "hw_date", {"title": raw})
        core.bot.send_message(chat_id, "📅 تاریخ را بفرست: «امروز»، «فردا» یا مثلاً 1405/10/05")
    elif state == "hw_date":
        today = core.today()
        d = {"امروز": today, "فردا": today + timedelta(days=1)}.get(raw) or parse_jalali(raw)
        if d is None or not today <= d <= today + timedelta(days=365):
            core.bot.send_message(chat_id, "❌ تاریخ نامعتبر یا گذشته است. مثال: فردا یا 1405/10/05")
            return True
        core.set_state(uid, "hw_time", {**data, "date": d.isoformat()})
        core.bot.send_message(chat_id, "⏰ ساعت را بفرست. مثال: 18:30")
    elif state == "hw_time":
        m = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)", raw.translate(_DIGITS))
        due = f"{data.get('date')} {int(m.group(1)):02d}:{m.group(2)}" if m else ""
        if not due or due <= core.now().strftime("%Y-%m-%d %H:%M"):
            core.bot.send_message(chat_id, "❌ ساعتی در آینده و به شکل 18:30 بفرست.")
            return True
        core.set_state(uid, "hw_repeat", {**data, "due": due})
        core.bot.send_message(chat_id, "🔁 تکرار شود؟", reply_markup=_ikb(
            [("یک بار", "sms:hwrep:0"), ("هر روز", "sms:hwrep:1"), ("هر هفته", "sms:hwrep:7")]))
    elif state == "hw_repeat":
        core.bot.send_message(chat_id, "یکی از دکمه‌های تکرار را بزن یا /cancel")
    else:
        return False
    return True


def _handle_callback(call):
    bot, uid, chat_id = core.bot, call.from_user.id, call.message.chat.id
    if call.message.chat.type != "private" or not _can_receive(uid):
        bot.answer_callback_query(call.id, "⛔ دسترسی ندارید.", show_alert=True)
        return
    parts = call.data.split(":")
    action = parts[1]
    bot.answer_callback_query(call.id)
    if action == "menu":
        show_phone_menu(chat_id, uid)
    elif action == "add":
        if not sms_enabled() or _fernet() is None:
            bot.send_message(chat_id, "این بخش هنوز فعال نشده است.")
            return
        kb = types.ReplyKeyboardMarkup(resize_keyboard=True, one_time_keyboard=True)
        kb.row(types.KeyboardButton(BTN_CONTACT, request_contact=True))
        kb.row(core.MENU_BUTTONS["back"])
        bot.send_message(chat_id, "با دکمه‌ی پایین شماره‌ی همین حساب تلگرام را بفرست. "
                                  "با این کار با دریافت پیامک یادآور موافقت می‌کنی.", reply_markup=kb)
    elif action == "del":
        delete_phone(uid)
        bot.send_message(chat_id, "✅ شماره‌ات حذف شد و دیگر پیامکی نمی‌گیری.")
    elif action == "hwnew":
        c = core.db_exec("SELECT COUNT(*) AS c FROM homework_reminders WHERE user_id=? AND sent_at=''",
                         (uid,), fetchone=True)["c"]
        if c >= MAX_HOMEWORK:
            bot.send_message(chat_id, f"حداکثر {MAX_HOMEWORK} یادآور فعال می‌توانی داشته باشی.")
            return
        core.set_state(uid, "hw_title", {})
        bot.send_message(chat_id, "📝 عنوان تکلیف را بفرست.\n\nبرای لغو: /cancel")
    elif action == "hwrep" and len(parts) == 3 and parts[2] in ("0", "1", "7"):
        st = core.get_state(uid)
        if not st or st["state"] != "hw_repeat":
            return
        core.clear_state(uid)
        core.db_exec("""INSERT INTO homework_reminders (user_id, title, due_at, created_at, repeat_days)
            VALUES (?, ?, ?, ?, ?)""", (uid, st["data"]["title"], st["data"]["due"], core.dt_str(), int(parts[2])))
        bot.send_message(chat_id, "✅ یادآور ثبت شد.")
        _list_homework(chat_id, uid)
    elif action == "hwdel" and len(parts) == 3 and parts[2].isdigit():
        core.db_exec("UPDATE homework_reminders SET sent_at='cancelled' WHERE id=? AND user_id=?",
                     (int(parts[2]), uid))
        _list_homework(chat_id, uid)
    elif action == "a" and len(parts) == 3 and uid == main_admin_id() and core.is_admin(uid):
        what = parts[2]
        if what == "power":
            core.set_setting("sms_enabled", "0" if sms_enabled() else "1")
            _admin_panel(chat_id)
        elif what == "toggle":
            core.set_setting("sms_inactive_on", "0" if inactive_enabled() else "1")
            _admin_panel(chat_id)
        elif what == "hwtoggle":
            core.set_setting("sms_homework_on", "0" if homework_sms_on() else "1")
            _admin_panel(chat_id)
        elif what == "panel":
            _admin_panel(chat_id)
        elif what == "templates":
            _show_templates(chat_id)
        elif what == "wtoggle":
            core.set_setting("sms_warning_on", "0" if warning_on() else "1")
            _admin_panel(chat_id)
        elif what == "ptoggle":
            core.set_setting("sms_parent_on", "0" if parent_sms_on() else "1")
            _admin_panel(chat_id)
        elif what == "wwhen":
            core.set_setting("sms_warn_before", "2" if warn_before() == 1 else "1")
            _admin_panel(chat_id)
        elif what == "days":
            bot.send_message(chat_id, "در کدام روزها یادآور بی‌مطالعه ارسال نشود؟", reply_markup=_days_kb())
        elif what.startswith("day") and what[3:] in "0123456" and len(what) == 4:
            core.set_setting("sms_off_days", ",".join(map(str, sorted(off_days() ^ {int(what[3:])}))))
            bot.edit_message_reply_markup(chat_id, call.message.message_id, reply_markup=_days_kb())
        elif what in _ASK:
            core.set_state(uid, _ASK[what][0], {})
            bot.send_message(chat_id, _ASK[what][1] + "\n\nبرای لغو: /cancel")


def register_handlers(bot):
    @bot.message_handler(content_types=["contact"], chat_types=["private"])
    def on_contact(message):
        uid, chat_id = message.from_user.id, message.chat.id
        if not _can_receive(uid) or not sms_enabled():
            return
        if message.contact.user_id != uid:
            bot.send_message(chat_id, "❌ فقط شماره‌ی خودت را با دکمه‌ی «ارسال شماره‌ی من» بفرست.",
                             reply_markup=core.main_menu_kb(uid))
            return
        phone = normalize_phone(message.contact.phone_number)
        saved = bool(phone) and save_phone(uid, phone)
        try:
            bot.delete_message(chat_id, message.message_id)    # شماره در تاریخچه‌ی چت نماند
        except Exception:
            pass
        bot.send_message(chat_id, "✅ شماره ثبت شد." if saved else "❌ ثبت نشد. فقط شماره‌ی موبایل ایران پذیرفته می‌شود.",
                         reply_markup=core.main_menu_kb(uid))

    @bot.callback_query_handler(func=lambda c: (c.data or "").startswith("sms:"))
    def on_callback(call):
        try:
            _handle_callback(call)
        except Exception as e:
            print(f"sms callback error: {type(e).__name__}")


# ---------------- بک‌آپ (شماره فقط به‌صورت رمزشده) ----------------
def add_sheets(wb):
    for name, (headers, _) in _TABLES.items():
        ws = wb.create_sheet(name)
        ws.append(headers)
        for r in core.db_exec(f"SELECT * FROM {name}", fetchall=True) or []:
            ws.append([r[h] for h in headers])


def restore_sheets(wb, merge: bool):
    for name, (headers, key) in _TABLES.items():
        if name not in wb.sheetnames:
            continue
        ws = wb[name]
        hdr = [c.value for c in ws[1]]
        if not merge:
            core.db_exec(f"DELETE FROM {name}")
        for row in ws.iter_rows(min_row=2, values_only=True):
            rec = dict(zip(hdr, row))
            if rec.get(key) in (None, "") or rec.get("user_id") in (None, ""):
                continue
            if name == "sms_phones" and rec.get("phone_enc") and not str(rec["phone_enc"]).startswith(PREFIX):
                continue                     # متن ساده هرگز وارد دیتابیس نمی‌شود
            vals = [int(rec.get(h) or 0) if h in ("id", "user_id", "sent_count", "repeat_days")
                    else str(rec.get(h) or "") for h in headers]
            core.db_exec(f"INSERT OR IGNORE INTO {name} ({','.join(headers)}) VALUES ({','.join('?' * len(headers))})",
                         tuple(vals))
