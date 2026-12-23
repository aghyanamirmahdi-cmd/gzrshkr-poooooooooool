# -*- coding: utf-8 -*-
"""
سیستم مدال (فقط ربات مادر؛ ربات‌های فرزند این بخش را ندارند)

  • مدال‌ها در medals_catalog.py تعریف شده‌اند (۱۷۸ مدال در ۱۴ بخش و ۶ ردیف: برنز تا اسطوره‌ای).
  • مدال‌ها خودکار و بر پایه‌ی گزارش‌ها، تست‌ها، استریک، اهداف، رتبه‌بندی، کوییز و پروفایل داده می‌شوند.
  • هر مدال برای هر کاربر فقط «یک بار» قابل دریافت است؛ حتی اگر بفروشد، دوباره داده نمی‌شود.
  • کاربر تا ۳ مدال را «ویترین» می‌کند؛ کنار اسمش (رتبه‌بندی‌ها و …) و در پروفایل نمایش داده می‌شود.
  • فروش مدال به سیستم ← مبلغ (تومان) به کیف پول اضافه می‌شود (kind = medal_sale).
    این اعتبار نقدشدنی نیست (کیف پول اصلاً برداشت ندارد) و فقط برای خرید/تمدید ربات خرج می‌شود.
  • «ریست ربات» و «حذف کاربر» مدال‌ها را پاک نمی‌کنند (مثل کیف پول؛ وگرنه می‌شد دوباره گرفت و فروخت).

استفاده از بخش‌های دیگر:
    import medals
    medals.on_activity(uid)       # بعد از هر فعالیتی که ممکن است مدال بدهد (غیرمسدودکننده)
    medals.inline_medals(uid)     # ایموجی ویترین برای کنار اسم
"""

import html
import threading
import time as _time
from datetime import date, datetime, timedelta
from typing import Dict, List, Optional, Tuple

from telebot import types

import bot_core
from bot_core import (
    bot, db_exec, db_lock, get_setting, set_setting, set_state, get_state, clear_state,
    is_admin, dt_str, normalize_text, audit, MENU_BUTTONS, ADMIN_BUTTONS, user_display_html,
)
from medals_catalog import (
    TIERS, DEFAULT_PRICES, SECTIONS, SECTION_TITLE, METRIC_LABEL, MEDALS, BY_KEY, BY_SECTION,
)

_MEDAL_BTN = MENU_BUTTONS["medals"]
_ADM_MEDAL_BTN = ADMIN_BUTTONS["medals_admin"]

# ---- حدهای منطقی برای جلوگیری از گزارش‌های الکی (فقط برای محاسبه‌ی مدال؛ گزارش‌ها دست‌نخورده می‌مانند)
CAP_HOURS_PER_DAY = 14.0
CAP_TESTS_PER_DAY = 1000
CAP_PAGES_PER_DAY = 400
# حداقل هدفِ معتبر برای مدال‌های «اهداف ماهانه» (هدف‌های خیلی کوچک حساب نمی‌شوند)
GOAL_FLOOR = {"hours": 20, "tests": 150, "pages": 150, "reports": 10}
# رتبه‌بندی ماهانه: حداقل ساعت برای ورود به جدول مدال، و حداقل شرکت‌کننده
RANK_MIN_HOURS = 10
RANK_MIN_PARTICIPANTS_PODIUM = 3
RANK_MIN_PARTICIPANTS_TOP10 = 10
# سطح‌های «عضو قدیمی فعال»: (حداقل روز از عضویت, حداقل روزِ دارای گزارش)
VETERAN_LEVELS = [(30, 15), (90, 45), (180, 90), (365, 180), (730, 365)]

MAX_FEATURED = 3
PAGE = 8

_FA = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")
_EN = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")

_check_lock = threading.RLock()


# =========================
# ابزارهای کوچک
# =========================
def _fa(n) -> str:
    return str(n).translate(_FA)


def _num(n) -> str:
    try:
        f = float(n)
    except Exception:
        return _fa(n)
    if abs(f - round(f)) < 1e-9:
        return _fa(f"{int(round(f)):,}").replace(",", "٬")
    return _fa(f"{f:,.1f}").replace(",", "٬").replace(".", "٫")


def _money(n) -> str:
    return _fa(f"{int(n):,}").replace(",", "٬")


def _esc(s) -> str:
    return html.escape(str(s or ""), quote=False)


def _tier_emoji(t: int) -> str:
    return TIERS[t]["emoji"]


def _label(med) -> str:
    return f"{_tier_emoji(med['tier'])}{med['emoji']} {med['name']}"


_SEC_IDX = {sid: i for i, (sid, _, _) in enumerate(SECTIONS)}


def _rank_key(med) -> tuple:
    """مرتب‌سازی مدال‌ها: ردیف بالاتر اول؛ بعد ترتیب بخش‌ها؛ بعد سخت‌ترین شرط."""
    return (-med["tier"], _SEC_IDX.get(med["section"], 99), -med["need"], med["key"])


def _bar(done: int, total: int, width: int = 10) -> str:
    total = max(1, total)
    fill = int(round(width * done / total))
    return "▓" * fill + "░" * (width - fill)


def _parse_dt(s: str) -> Optional[datetime]:
    try:
        return datetime.strptime((s or "")[:19], "%Y-%m-%d %H:%M:%S")
    except Exception:
        return None


def _now_naive() -> datetime:
    return bot_core.now().replace(tzinfo=None)


def _is_child() -> bool:
    return bool(getattr(bot_core, "IS_CHILD_BOT", False))


# =========================
# دیتابیس
# =========================
_TABLES = {
    "user_medals": (["id", "user_id", "medal_key", "status", "owned_at", "sold_at", "sold_price", "source"],
                    ("user_id", "medal_key")),
    "medal_prefs": (["user_id", "featured", "show_by_name", "public_profile", "updated_at"], ("user_id",)),
    "medal_rank": (["ym", "user_id", "rank", "participants", "total"], ("ym", "user_id")),
    "medal_rank_done": (["ym", "done_at"], ("ym",)),
    "medal_flags": (["user_id", "status", "score", "reasons", "updated_at", "by_admin"], ("user_id",)),
}


def init_tables():
    db_exec("""
    CREATE TABLE IF NOT EXISTS user_medals (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        medal_key TEXT NOT NULL,
        status TEXT DEFAULT 'owned',
        owned_at TEXT DEFAULT '',
        sold_at TEXT DEFAULT '',
        sold_price INTEGER DEFAULT 0,
        source TEXT DEFAULT 'auto',
        UNIQUE(user_id, medal_key)
    )
    """)
    db_exec("""
    CREATE TABLE IF NOT EXISTS medal_prefs (
        user_id INTEGER PRIMARY KEY,
        featured TEXT DEFAULT NULL,
        show_by_name INTEGER DEFAULT 1,
        public_profile INTEGER DEFAULT 1,
        updated_at TEXT DEFAULT ''
    )
    """)
    db_exec("""
    CREATE TABLE IF NOT EXISTS medal_rank (
        ym TEXT NOT NULL,
        user_id INTEGER NOT NULL,
        rank INTEGER NOT NULL,
        participants INTEGER NOT NULL DEFAULT 0,
        total REAL DEFAULT 0,
        PRIMARY KEY (ym, user_id)
    )
    """)
    db_exec("CREATE TABLE IF NOT EXISTS medal_rank_done (ym TEXT PRIMARY KEY, done_at TEXT DEFAULT '')")
    db_exec("""
    CREATE TABLE IF NOT EXISTS medal_flags (
        user_id INTEGER PRIMARY KEY,
        status TEXT DEFAULT 'flagged',
        score INTEGER DEFAULT 0,
        reasons TEXT DEFAULT '',
        updated_at TEXT DEFAULT '',
        by_admin INTEGER DEFAULT NULL
    )
    """)
    db_exec("CREATE INDEX IF NOT EXISTS idx_user_medals_user ON user_medals (user_id, status)")


# =========================
# تنظیمات (ادمین)
# =========================
def sell_enabled() -> bool:
    return get_setting("medal_sell_enabled", "1") != "0"


def hold_hours() -> int:
    try:
        return max(0, min(720, int(get_setting("medal_sell_hold_h", "24") or 24)))
    except Exception:
        return 24


def _int_setting(key: str, default: int, lo: int = 0, hi: int = 10**9) -> int:
    try:
        return max(lo, min(hi, int(get_setting(key, str(default)) or default)))
    except Exception:
        return default


def min_age_days() -> int:        # حداقل عمر حساب برای فروش (روز)
    return _int_setting("medal_min_age_days", 14, 0, 3650)


def min_active_days() -> int:     # حداقل روزهای دارای مطالعه (معتبر) برای فروش
    return _int_setting("medal_min_active_days", 10, 0, 3650)


def daily_cap() -> int:           # سقف مجموع فروش هر کاربر در روز (تومان)؛ ۰ = بدون سقف
    return _int_setting("medal_daily_cap", 30000, 0, 999_999_999)


RISK_FLAG = 50      # امتیاز ریسکِ «توقف فروش و اعلان به ادمین»
RISK_WATCH = 30     # امتیاز «زیر نظر»


def tier_price(tier: int) -> int:
    try:
        return max(0, int(get_setting(f"medal_price_t{tier}", str(DEFAULT_PRICES[tier]))))
    except Exception:
        return DEFAULT_PRICES[tier]


def price_of(key: str) -> int:
    med = BY_KEY.get(key)
    return tier_price(med["tier"]) if med else 0


# =========================
# محاسبه‌ی متریک‌ها
# =========================
def _f(v, default=0.0) -> float:
    try:
        x = float(v)
        if x != x or x in (float("inf"), float("-inf")):
            return default
        return x
    except Exception:
        return default


def _i(v, default=0) -> int:
    try:
        return int(v)
    except Exception:
        return default


def _longest_month_run(months: List[Tuple[int, int]]) -> int:
    idx = sorted({y * 12 + (m - 1) for y, m in months})
    best = cur = 0
    prev = None
    for x in idx:
        cur = cur + 1 if prev is not None and x == prev + 1 else 1
        best = max(best, cur)
        prev = x
    return best


def compute_metrics(uid: int) -> Dict[str, float]:
    today = bot_core.today()
    td = today.isoformat()
    cur_ym = bot_core.jalali_month_bounds(today)[2]
    m: Dict[str, float] = {}

    rows = db_exec(
        "SELECT report_date, study_hours, tests_count, pages_count, created_at FROM reports "
        "WHERE user_id=? AND report_date<=?", (uid, td), fetchall=True) or []

    days: Dict[date, Tuple[float, int, int]] = {}
    punctual = early = 0
    uj = bot_core.get_user(uid)
    join_floor = None
    try:
        if uj and (uj["created_at"] or ""):
            join_floor = date.fromisoformat(str(uj["created_at"])[:10]) - timedelta(days=1)
    except Exception:
        join_floor = None
    for r in rows:
        try:
            d = date.fromisoformat(str(r["report_date"])[:10])
        except Exception:
            continue
        if join_floor and d < join_floor:
            continue            # روزهای قبل از ورود به ربات (پر کردن عقب) برای مدال حساب نمی‌شود
        h = min(max(_f(r["study_hours"]), 0.0), CAP_HOURS_PER_DAY)
        t = min(max(_i(r["tests_count"]), 0), CAP_TESTS_PER_DAY)
        p = min(max(_i(r["pages_count"]), 0), CAP_PAGES_PER_DAY)
        if not (h > 0 or t > 0 or p > 0):
            continue            # گزارشِ خالی نه استریک می‌سازد نه مدال
        days[d] = (h, t, p)
        ca = str(r["created_at"] or "")
        if ca[:10] == d.isoformat():
            punctual += 1
            try:
                if 5 <= int(ca[11:13]) < 8:
                    early += 1
            except Exception:
                pass

    m["reports_n"] = len(days)
    m["hours_total"] = sum(v[0] for v in days.values())
    m["tests_total"] = sum(v[1] for v in days.values())
    m["pages_total"] = sum(v[2] for v in days.values())
    m["max_day_hours"] = max([v[0] for v in days.values()] or [0])
    m["max_day_tests"] = max([v[1] for v in days.values()] or [0])
    m["max_day_pages"] = max([v[2] for v in days.values()] or [0])
    m["punctual_n"] = punctual
    m["early_n"] = early

    # ---- استریک
    sd = sorted(days)
    best = cur = 0
    prev = None
    for d in sd:
        cur = cur + 1 if prev is not None and (d - prev).days == 1 else 1
        best = max(best, cur)
        prev = d
    m["best_streak"] = best

    # ---- هفته‌های کامل (شنبه تا جمعه)
    weeks: Dict[date, int] = {}
    for d in sd:
        ws = d - timedelta(days=(d.weekday() - 5) % 7)
        weeks[ws] = weeks.get(ws, 0) + 1
    m["weeks_full"] = sum(1 for ws, c in weeks.items() if c == 7 and ws + timedelta(days=6) <= today)

    # ---- ماه‌ها
    months: Dict[str, List[float]] = {}
    month_len: Dict[str, int] = {}
    for d, (h, t, p) in days.items():
        start, end, k = bot_core.jalali_month_bounds(d)
        month_len[k] = (end - start).days + 1
        a = months.setdefault(k, [0.0, 0, 0, 0])
        a[0] += h; a[1] += t; a[2] += p; a[3] += 1
    m["best_month_hours"] = max([a[0] for a in months.values()] or [0])
    m["best_month_days"] = max([a[3] for a in months.values()] or [0])
    full = 0
    for k, a in months.items():
        if k >= cur_ym:
            continue
        if a[3] >= month_len[k]:
            full += 1
    m["full_months"] = full
    m["fridays_active"] = sum(1 for d in sd if d.weekday() == 4)

    # ---- اهداف ماهانه (فقط هدف‌های بالاتر از حداقلِ معتبر حساب می‌شوند)
    u = bot_core.get_user(uid)
    gh = _f(u["monthly_goal_hours"]) if u else 0
    gt = _i(u["monthly_goal_tests"]) if u else 0
    gp = _i(u["monthly_goal_pages"]) if u else 0
    gr = _i(u["monthly_goal_reports"]) if u else 0
    m["first_goal"] = 1 if (gh > 0 or gt > 0 or gp > 0 or gr > 0) else 0
    v_h, v_t = gh >= GOAL_FLOOR["hours"], gt >= GOAL_FLOOR["tests"]
    v_p, v_r = gp >= GOAL_FLOOR["pages"], gr >= GOAL_FLOOR["reports"]
    met_months = []
    if v_h or v_t or v_p or v_r:
        for k, a in months.items():
            ok = True
            if v_h: ok = ok and a[0] >= gh
            if v_t: ok = ok and a[1] >= gt
            if v_p: ok = ok and a[2] >= gp
            if v_r: ok = ok and a[3] >= gr
            if ok:
                met_months.append((int(k[:4]), int(k[5:7])))
    m["goal_months"] = len(met_months)
    m["goal_run"] = _longest_month_run(met_months)

    # ---- رتبه‌بندی ماهانه (از جدول medal_rank که ماهانه پر می‌شود)
    rk = db_exec("SELECT rank, participants FROM medal_rank WHERE user_id=?", (uid,), fetchall=True) or []
    m["rank1_months"] = sum(1 for r in rk if r["rank"] == 1 and r["participants"] >= RANK_MIN_PARTICIPANTS_PODIUM)
    m["podium_months"] = sum(1 for r in rk if r["rank"] <= 3 and r["participants"] >= RANK_MIN_PARTICIPANTS_PODIUM)
    m["top10_months"] = sum(1 for r in rk if r["rank"] <= 10 and r["participants"] >= RANK_MIN_PARTICIPANTS_TOP10)

    # ---- کوییز
    q = db_exec(
        "SELECT COUNT(*) AS n, COALESCE(SUM(correct_count),0) AS c, "
        "COALESCE(SUM(CASE WHEN total>=5 AND correct_count=total THEN 1 ELSE 0 END),0) AS perfect, "
        "COALESCE(SUM(CASE WHEN total>=10 AND correct_count*100>=80*total THEN 1 ELSE 0 END),0) AS good "
        "FROM user_quiz_history WHERE user_id=?", (uid,), fetchone=True)
    m["quiz_n"] = _i(q["n"]) if q else 0
    m["quiz_correct"] = _i(q["c"]) if q else 0
    m["quiz_perfect"] = _i(q["perfect"]) if q else 0
    m["quiz_good"] = _i(q["good"]) if q else 0

    # ---- پروفایل
    pr = db_exec("SELECT * FROM user_profiles WHERE user_id=?", (uid,), fetchone=True)
    filled = 0
    pub = 0
    if pr:
        for k in ("major", "university", "bio"):
            if (pr[k] or "").strip():
                filled += 1
        for k in ("term", "gpa"):
            if pr[k] not in (None, ""):
                filled += 1
        pub = len([x for x in (pr["public_fields"] or "").split(",")
                   if x in ("major", "university", "term", "gpa", "bio")])
    m["profile_filled"] = filled
    m["profile_public"] = pub

    # ---- درس‌های مختلف (هرکدام حداقل ۲۰ تست)
    tr = db_exec("SELECT subject, count FROM test_records WHERE user_id=?", (uid,), fetchall=True) or []
    per: Dict[str, int] = {}
    for r in tr:
        s = (r["subject"] or "").strip().lower()
        if len(s) >= 2:
            per[s] = per.get(s, 0) + min(max(_i(r["count"]), 0), CAP_TESTS_PER_DAY)
    m["subjects_n"] = sum(1 for v in per.values() if v >= 20)

    # ---- قدمت
    age_days = 0
    if u and (u["created_at"] or ""):
        try:
            age_days = (today - date.fromisoformat(str(u["created_at"])[:10])).days
        except Exception:
            age_days = 0
    m["veteran_level"] = sum(1 for a, rep in VETERAN_LEVELS if age_days >= a and len(days) >= rep)

    # ---- پرچم‌های «کارِ اول»
    m["first_report"] = 1 if len(days) >= 1 else 0
    m["first_hour"] = 1 if m["hours_total"] >= 1 else 0
    m["first_test"] = 1 if m["tests_total"] >= 1 else 0
    m["first_pages"] = 1 if m["pages_total"] >= 1 else 0
    m["first_quiz"] = 1 if m["quiz_n"] >= 1 else 0
    pf = db_exec("SELECT featured FROM medal_prefs WHERE user_id=?", (uid,), fetchone=True)
    m["showcase_set"] = 1 if (pf and (pf["featured"] or "").strip()) else 0
    m["collected"] = 0   # در check_user پر می‌شود
    return m


# =========================
# مالکیت و اعطا
# =========================
def _status_map(uid: int) -> Dict[str, str]:
    rows = db_exec("SELECT medal_key, status FROM user_medals WHERE user_id=?", (uid,), fetchall=True) or []
    return {r["medal_key"]: r["status"] for r in rows}


def _insert_medal(uid: int, key: str, source: str = "auto") -> bool:
    """INSERT OR IGNORE؛ فقط اگر واقعاً ردیف تازه ساخته شد True (یعنی «یک مدال را نمی‌شود دوبار گرفت»)."""
    with db_lock:
        cur = bot_core.conn.cursor()
        cur.execute(
            "INSERT OR IGNORE INTO user_medals (user_id, medal_key, status, owned_at, source) "
            "VALUES (?, ?, 'owned', ?, ?)", (uid, key, dt_str(), source))
        ok = cur.rowcount == 1
        bot_core.conn.commit()
        return ok


def check_user(uid: int, source: str = "auto") -> List[str]:
    """شرط‌های همه‌ی مدال‌ها را برای کاربر می‌سنجد و مدال‌های تازه را ثبت می‌کند؛ کلیدهای تازه را برمی‌گرداند."""
    if _is_child():
        return []
    with _check_lock:
        m = compute_metrics(uid)
        existing = _status_map(uid)
        new: List[str] = []
        for _ in range(4):                      # مدال‌های «کلکسیونر» به نتیجه‌ی همین دور وابسته‌اند
            m["collected"] = sum(
                1 for k, s in existing.items()
                if s in ("owned", "sold") and k in BY_KEY and BY_KEY[k]["section"] != "collector")
            added = False
            for med in MEDALS:
                k = med["key"]
                if k in existing:
                    continue
                if m.get(med["metric"], 0) >= med["need"]:
                    if _insert_medal(uid, k, source):
                        existing[k] = "owned"
                        new.append(k)
                        added = True
            if not added:
                break
        if new:
            _invalidate(uid)
        return new


def notify_new(uid: int, keys: List[str]):
    if not keys:
        return
    meds = sorted((BY_KEY[k] for k in keys if k in BY_KEY), key=lambda x: (-x["tier"], x["key"]))
    lines = ["🎉 <b>مدال جدید گرفتی!</b>\n"]
    for med in meds[:8]:
        price = tier_price(med["tier"])
        lines.append(f"{_label(med)} <i>({TIERS[med['tier']]['name']})</i>\n   ▫️ {med['desc']}")
        if price > 0 and sell_enabled():
            lines[-1] += f"\n   💰 ارزش فروش: {_money(price)} تومان"
    if len(meds) > 8:
        lines.append(f"\n… و <b>{_fa(len(meds) - 8)}</b> مدال دیگر.")
    lines.append("\nاز «🏅 مدال‌ها» می‌توانی نگهشان داری، در ویترین کنار اسمت بگذاری یا بفروشی.")
    kb = types.InlineKeyboardMarkup()
    kb.add(types.InlineKeyboardButton("🏅 مدال‌های من", callback_data="md:home"))
    try:
        bot.send_message(uid, "\n".join(lines), reply_markup=kb)
    except Exception as e:
        print(f"medals notify error ({uid}): {e!r}")


def on_activity(uid: int):
    """بعد از ثبت گزارش/تست/کوییز/هدف/پروفایل صدا زده می‌شود؛ بدون مسدود کردن جریان اصلی."""
    if _is_child() or not uid:
        return

    def _run():
        try:
            _time.sleep(2.0)            # تا پیامِ «گزارش ثبت شد» اول برسد
            notify_new(uid, check_user(uid))
        except Exception as e:
            print(f"medals on_activity error: {e!r}")

    threading.Thread(target=_run, daemon=True).start()


# =========================
# رتبه‌بندی ماهانه ← مدال‌های رتبه
# =========================
def process_rank_months() -> List[int]:
    """ماه‌های تمام‌شده‌ی پردازش‌نشده را رتبه‌بندی می‌کند؛ آیدی کاربران رتبه‌دار را برمی‌گرداند."""
    touched: List[int] = []
    first = db_exec("SELECT MIN(report_date) AS d FROM reports WHERE report_date<>''", fetchone=True)
    if not first or not first["d"]:
        return touched
    td = bot_core.today_str()
    # ماه‌هایی که قبلاً با تقویم میلادی رتبه‌بندی شده‌اند دوباره مدال رتبه نمی‌دهند
    old = db_exec("SELECT MAX(ym) AS m FROM medal_rank_done WHERE ym>='2000'", fetchone=True)
    old_end = ""
    if old and old["m"]:
        y, mo = int(old["m"][:4]), int(old["m"][5:7])
        old_end = (date(y + mo // 12, mo % 12 + 1, 1) - timedelta(days=1)).isoformat()
    cur_start = bot_core.jalali_month_bounds()[0]
    day = date.fromisoformat(str(first["d"])[:10])
    while day < cur_start:
        start, end, ym = bot_core.jalali_month_bounds(day)
        day = end + timedelta(days=1)
        if (start + timedelta(days=15)).isoformat() <= old_end:
            continue
        if db_exec("SELECT 1 FROM medal_rank_done WHERE ym=?", (ym,), fetchone=True):
            continue
        rows = db_exec(
            f"""
            SELECT r.user_id, SUM(MIN(MAX(COALESCE(r.study_hours,0),0),{CAP_HOURS_PER_DAY})) AS total
            FROM reports r JOIN users u ON u.user_id = r.user_id
            WHERE r.report_date BETWEEN ? AND ? AND r.report_date<=? AND u.hide_from_leaderboard=0
              AND r.user_id IN {bot_core.access_ids_sql()}
            GROUP BY r.user_id HAVING total>0
            ORDER BY total DESC, r.user_id ASC
            """, (start.isoformat(), end.isoformat(), td), fetchall=True) or []
        parts = len(rows)
        totals = [float(r["total"]) for r in rows]
        for r in rows:
            rank = 1 + sum(1 for t in totals if t > float(r["total"]) + 1e-9)
            if rank <= 10 and float(r["total"]) >= RANK_MIN_HOURS:
                db_exec("INSERT OR IGNORE INTO medal_rank (ym, user_id, rank, participants, total) VALUES (?,?,?,?,?)",
                        (ym, int(r["user_id"]), rank, parts, float(r["total"])))
                touched.append(int(r["user_id"]))
        db_exec("INSERT OR IGNORE INTO medal_rank_done (ym, done_at) VALUES (?, ?)", (ym, dt_str()))
    return touched


def _run_daily():
    try:
        for uid in set(process_rank_months()):
            notify_new(uid, check_user(uid, "rank"))
        scan_risk(alert=True)
    except Exception as e:
        print(f"medals daily job error: {e!r}")


def daily_job():
    """از reminder_worker هر دقیقه صدا زده می‌شود؛ خودش روزی یک‌بار اجرا می‌شود."""
    if _is_child():
        return
    td = bot_core.today_str()
    if get_setting("medal_job_date", "") == td:
        return
    set_setting("medal_job_date", td)
    threading.Thread(target=_run_daily, daemon=True).start()


def recheck_all(notify: bool) -> Tuple[int, int]:
    """همه‌ی کاربران را دوباره می‌سنجد. خروجی: (کاربران بررسی‌شده, مدال‌های تازه)"""
    users = [int(r["user_id"]) for r in (db_exec("SELECT user_id FROM users", fetchall=True) or [])]
    try:
        process_rank_months()
    except Exception as e:
        print(f"medals rank error: {e!r}")
    total_new = 0
    for uid in users:
        try:
            keys = check_user(uid, "recheck")
            total_new += len(keys)
            if notify and keys:
                notify_new(uid, keys)
                _time.sleep(0.05)
        except Exception as e:
            print(f"medals recheck {uid}: {e!r}")
    return len(users), total_new


# =========================
# ویترین (کنار اسم) و ترجیحات
# =========================
_cache: Dict[int, Tuple[float, str]] = {}


def _invalidate(uid: Optional[int] = None):
    if uid is None:
        _cache.clear()
    else:
        _cache.pop(uid, None)


def get_prefs(uid: int) -> Dict:
    r = db_exec("SELECT * FROM medal_prefs WHERE user_id=?", (uid,), fetchone=True)
    if not r:
        return {"featured": None, "show_by_name": 1, "public_profile": 1}
    feat = r["featured"]
    return {
        "featured": None if feat is None else [x for x in feat.split(",") if x],
        "show_by_name": int(r["show_by_name"] if r["show_by_name"] is not None else 1),
        "public_profile": int(r["public_profile"] if r["public_profile"] is not None else 1),
    }


def _save_prefs(uid: int, featured, show_by_name: int, public_profile: int):
    feat = None if featured is None else ",".join(featured)
    db_exec(
        "INSERT INTO medal_prefs (user_id, featured, show_by_name, public_profile, updated_at) VALUES (?,?,?,?,?) "
        "ON CONFLICT(user_id) DO UPDATE SET featured=excluded.featured, show_by_name=excluded.show_by_name, "
        "public_profile=excluded.public_profile, updated_at=excluded.updated_at",
        (uid, feat, int(show_by_name), int(public_profile), dt_str()))
    _invalidate(uid)


def set_featured(uid: int, keys: Optional[List[str]]):
    p = get_prefs(uid)
    _save_prefs(uid, keys, p["show_by_name"], p["public_profile"])


def owned_rows(uid: int):
    return db_exec("SELECT * FROM user_medals WHERE user_id=? AND status='owned'", (uid,), fetchall=True) or []


def featured_keys(uid: int) -> List[str]:
    """مدال‌های ویترین (حداکثر ۳). اگر کاربر خودش انتخاب نکرده باشد، ۳ مدالِ برترش خودکار انتخاب می‌شود."""
    owned = {r["medal_key"]: r for r in owned_rows(uid) if r["medal_key"] in BY_KEY}
    p = get_prefs(uid)
    if p["featured"] is None:
        ordered = sorted(owned, key=lambda k: _rank_key(BY_KEY[k]))
        return ordered[:MAX_FEATURED]
    return [k for k in p["featured"] if k in owned][:MAX_FEATURED]


def inline_medals(uid: int) -> str:
    """رشته‌ی ایموجی‌های ویترین برای کنار اسم (مثلاً «🔥🥇💎»)؛ اگر کاربر خاموش کرده یا مدالی ندارد خالی."""
    if _is_child():
        return ""
    hit = _cache.get(uid)
    if hit and _time.time() - hit[0] < 30:
        return hit[1]
    try:
        p = get_prefs(uid)
        s = "" if not p["show_by_name"] else "".join(BY_KEY[k]["emoji"] for k in featured_keys(uid))
    except Exception:
        s = ""
    _cache[uid] = (_time.time(), s)
    return s


def counts(uid: int) -> Dict[str, int]:
    rows = db_exec("SELECT status, COUNT(*) AS c FROM user_medals WHERE user_id=? GROUP BY status",
                   (uid,), fetchall=True) or []
    c = {"owned": 0, "sold": 0, "revoked": 0}
    for r in rows:
        c[r["status"]] = int(r["c"])
    return c


def profile_block(uid: int) -> str:
    """بخش مدال برای متن «پروفایل من» (خود کاربر)."""
    c = counts(uid)
    if not c["owned"] and not c["sold"]:
        return "🏅 مدال‌ها: هنوز مدالی نگرفته‌ای (از «🏅 مدال‌ها» شروع کن)\n"
    lines = [f"🏅 مدال‌ها: <b>{_fa(c['owned'])}</b> مدال در دست از {_fa(len(MEDALS))}"]
    keys = featured_keys(uid)
    if keys:
        lines.append("🖼 ویترین: " + "  ".join(f"{BY_KEY[k]['emoji']} {BY_KEY[k]['name']}" for k in keys))
    best = sorted((r for r in owned_rows(uid) if r["medal_key"] in BY_KEY),
                  key=lambda r: _rank_key(BY_KEY[r["medal_key"]]))
    shown = [BY_KEY[r["medal_key"]] for r in best if r["medal_key"] not in keys][:6]
    if shown:
        lines.append("✨ بقیه: " + "، ".join(f"{x['emoji']}{x['name']}" for x in shown)
                     + (f" و {_fa(len(best) - len(keys) - len(shown))} مورد دیگر" if len(best) - len(keys) > len(shown) else ""))
    return "\n".join(lines) + "\n"


def public_line(uid: int) -> str:
    """خطِ مدال برای پروفایل عمومی (آن‌چه دیگران می‌بینند)؛ اگر کاربر خاموش کرده یا مدالی ندارد خالی."""
    if _is_child():
        return ""
    p = get_prefs(uid)
    c = counts(uid)
    if not p["public_profile"] or c["owned"] == 0:
        return ""
    keys = featured_keys(uid)
    s = f"🏅 مدال‌ها: {_fa(c['owned'])} مدال"
    if keys:
        s += " — " + "، ".join(f"{BY_KEY[k]['emoji']} {BY_KEY[k]['name']}" for k in keys)
    return s


def admin_card_line(uid: int) -> str:
    c = counts(uid)
    return f"🏅 مدال‌ها: {c['owned']} در دست · {c['sold']} فروخته" + (f" · {c['revoked']} ابطال" if c["revoked"] else "")


# =========================
# فروش به سیستم ← کیف پول
# =========================
def seconds_until_sellable(owned_at: str, hold: Optional[int] = None) -> int:
    h = hold_hours() if hold is None else hold
    t0 = _parse_dt(owned_at)
    if h <= 0 or not t0:
        return 0
    left = (t0 + timedelta(hours=h) - _now_naive()).total_seconds()
    return int(left) if left > 0 else 0


def _left_text(sec: int) -> str:
    if sec >= 3600:
        return f"{_fa((sec + 3599) // 3600)} ساعت"
    return f"{_fa(max(1, (sec + 59) // 60))} دقیقه"


def sellable_rows(uid: int):
    """(مدال‌های قابل فروش الان, مدال‌های در دوره‌ی نگه‌داری)"""
    ready, waiting = [], []
    for r in owned_rows(uid):
        if r["medal_key"] not in BY_KEY or price_of(r["medal_key"]) <= 0:
            continue
        (waiting if seconds_until_sellable(r["owned_at"]) > 0 else ready).append(r)
    ready.sort(key=lambda r: (-price_of(r["medal_key"]), r["medal_key"]))
    return ready, waiting


def sell_medals(uid: int, keys: List[str]) -> Tuple[bool, str, int, int]:
    """
    فروش اتمیک: وضعیت مدال‌ها به sold می‌رود و همان لحظه مبلغ به کیف پول اضافه می‌شود (یک تراکنش دیتابیس).
    خروجی: (ok, پیام خطا, مجموع مبلغ, تعداد فروخته‌شده)
    """
    import wallet
    if _is_child():
        return False, "این بخش فقط در ربات اصلی فعال است.", 0, 0
    if not sell_enabled():
        return False, "فروش مدال فعلاً غیرفعال است.", 0, 0
    if bot_core.is_banned(uid):
        return False, "دسترسی تو فعلاً متوقف است.", 0, 0
    why = sale_block_reason(uid)
    if why:
        return False, why, 0, 0
    cap = daily_cap()
    u = bot_core.get_user(uid)
    uname = (u["username"] or "") if u else ""
    fname = (u["first_name"] or "") if u else ""
    total = 0
    done = 0
    # تنظیمات را قبل از قفل بخوان (db_lock دوباره‌ورود ندارد؛ get_setting داخل قفل بن‌بست می‌شود)
    hold = hold_hours()
    prices = {k: price_of(k) for k in dict.fromkeys(keys) if k in BY_KEY}
    with db_lock:
        cur = bot_core.conn.cursor()
        try:
            spent = 0
            if cap > 0:
                spent = int(cur.execute(
                    "SELECT COALESCE(SUM(sold_price),0) AS s FROM user_medals WHERE user_id=? AND status='sold' AND sold_at>=?",
                    (uid, bot_core.today_str())).fetchone()["s"])
            capped = False
            for k, price in prices.items():
                med = BY_KEY[k]
                if price <= 0:
                    continue
                if cap > 0 and spent + total + price > cap:
                    capped = True
                    continue
                row = cur.execute("SELECT owned_at FROM user_medals WHERE user_id=? AND medal_key=? AND status='owned'",
                                  (uid, k)).fetchone()
                if not row or seconds_until_sellable(row["owned_at"], hold) > 0:
                    continue
                cur.execute(
                    "UPDATE user_medals SET status='sold', sold_at=?, sold_price=? "
                    "WHERE user_id=? AND medal_key=? AND status='owned'", (dt_str(), price, uid, k))
                if cur.rowcount != 1:
                    continue
                wallet._apply_locked(cur, uid, price, "medal_sale", f"medal:{k}",
                                     f"فروش مدال «{med['name']}»", None, uname, fname)
                total += price
                done += 1
            if not done:
                bot_core.conn.rollback()
                if capped:
                    return False, f"به سقف فروش روزانه ({_money(cap)} تومان) رسیده‌ای؛ فردا ادامه بده.", 0, 0
                return False, "مدالِ قابل‌فروشی پیدا نشد (شاید قبلاً فروخته شده یا هنوز در دوره‌ی نگه‌داری است).", 0, 0
            bot_core.conn.commit()
        except Exception:
            bot_core.conn.rollback()
            raise
    _invalidate(uid)
    try:
        audit(uid, "medal_sell", uid, f"{done} medals, {total} toman")
    except Exception:
        pass
    return True, "", total, done


# =========================
# مچ‌گیری و ضدتقلب
# =========================
def get_flag(uid: int):
    return db_exec("SELECT * FROM medal_flags WHERE user_id=?", (uid,), fetchone=True)


def _set_flag(uid: int, status: str, score: int, reasons: List[str], by=None):
    db_exec(
        "INSERT INTO medal_flags (user_id, status, score, reasons, updated_at, by_admin) VALUES (?,?,?,?,?,?) "
        "ON CONFLICT(user_id) DO UPDATE SET status=excluded.status, score=excluded.score, reasons=excluded.reasons, "
        "updated_at=excluded.updated_at, by_admin=excluded.by_admin",
        (uid, status, int(score), " | ".join(reasons), dt_str(), by))


def risk_report(uid: int) -> Tuple[int, List[str]]:
    """نشانه‌های ثبت دروغین/اکانت تازه‌ساخته؛ (امتیاز ریسک، دلیل‌ها). فقط می‌خواند و چیزی را تغییر نمی‌دهد."""
    score, reasons = 0, []
    today = bot_core.today()
    u = bot_core.get_user(uid)
    join = None
    try:
        if u and (u["created_at"] or ""):
            join = date.fromisoformat(str(u["created_at"])[:10])
    except Exception:
        join = None
    rows = db_exec(
        "SELECT report_date, study_hours, tests_count, pages_count, created_at FROM reports "
        "WHERE user_id=? AND report_date<=?", (uid, today.isoformat()), fetchall=True) or []
    act = [r for r in rows if (_f(r["study_hours"]) > 0 or _i(r["tests_count"]) > 0 or _i(r["pages_count"]) > 0)]
    n = len(act)
    age = (today - join).days if join else 9999

    # ۱) گزارش برای روزهای قبل از ورود به ربات
    if join:
        before = sum(1 for r in act if str(r["report_date"])[:10] < (join - timedelta(days=1)).isoformat())
        if before >= 1:
            score += 10
            reasons.append(f"{before} گزارش برای روزهای قبل از ورود به ربات")

    # ۲) ثبت دسته‌جمعی (چند گزارش در چند دقیقه)
    times = sorted(t for t in (_parse_dt(str(r["created_at"] or "")) for r in act) if t)
    best, j = 0, 0
    for i, t in enumerate(times):
        while (t - times[j]).total_seconds() > 600:
            j += 1
        best = max(best, i - j + 1)
    if best >= 6:
        score += 30
        reasons.append(f"{best} گزارش در کمتر از ۱۰ دقیقه ثبت شده")
    elif best >= 4:
        score += 15
        reasons.append(f"{best} گزارش در کمتر از ۱۰ دقیقه ثبت شده")

    # ۳) سهم بالای گزارش‌های «عقب‌افتاده» (ثبت بیش از ۱ روز بعد از روزِ گزارش)
    late = 0
    for r in act:
        ca = str(r["created_at"] or "")[:10]
        try:
            if (date.fromisoformat(ca) - date.fromisoformat(str(r["report_date"])[:10])).days > 1:
                late += 1
        except Exception:
            pass
    if n >= 5 and late * 2 >= n:
        score += 25
        reasons.append(f"{late} از {n} گزارش با تاخیر بیش از یک روز ثبت شده")

    # ۴) اعداد کپی‌شده (یک‌شکلِ مشکوک)
    if n >= 7:
        cnt: Dict[tuple, int] = {}
        for r in act:
            k = (round(_f(r["study_hours"]), 2), _i(r["tests_count"]), _i(r["pages_count"]))
            cnt[k] = cnt.get(k, 0) + 1
        top = max(cnt.values())
        if top >= 7 and top * 10 >= n * 7:
            score += 20
            reasons.append(f"{top} از {n} روز دقیقاً با اعداد یکسان")

    # ۵) کلونِ اکانت دیگر (همان اعداد در همان روزها)
    cl = db_exec(
        "SELECT r2.user_id AS o, COUNT(*) AS c FROM reports r1 JOIN reports r2 "
        "ON r1.report_date=r2.report_date AND r1.study_hours=r2.study_hours AND r1.tests_count=r2.tests_count "
        "AND r1.pages_count=r2.pages_count AND r2.user_id<>r1.user_id "
        "WHERE r1.user_id=? AND (r1.study_hours>0 OR r1.tests_count>0 OR r1.pages_count>0) "
        "GROUP BY r2.user_id ORDER BY c DESC LIMIT 1", (uid,), fetchone=True)
    if cl and int(cl["c"]) >= 7:
        score += 40
        reasons.append(f"{int(cl['c'])} روز اعداد کاملاً مشابه با کاربر {int(cl['o'])}")

    # ۶) اعداد افراطی
    if n >= 7:
        avg_h = sum(min(_f(r["study_hours"]), 24) for r in act) / n
        if avg_h >= 11:
            score += 20
            reasons.append(f"میانگین مطالعه {avg_h:.1f} ساعت در روز")
    capped = sum(1 for r in act if _i(r["tests_count"]) >= CAP_TESTS_PER_DAY)
    if capped >= 3:
        score += 20
        reasons.append(f"{capped} روز با ≥{CAP_TESTS_PER_DAY} تست")

    # ۷) حساب جوان با مدال‌های زیاد و باارزش
    if age < 7:
        rich = db_exec("SELECT medal_key FROM user_medals WHERE user_id=? AND status IN ('owned','sold')",
                       (uid,), fetchall=True) or []
        if sum(1 for r in rich if r["medal_key"] in BY_KEY and BY_KEY[r["medal_key"]]["tier"] >= 2) >= 3:
            score += 15
            reasons.append(f"حساب {max(age, 0)} روزه با چند مدال نقره یا بالاتر")
    return score, reasons


def evaluate_risk(uid: int, alert: bool = True) -> Tuple[str, int, List[str]]:
    """
    ریسک را می‌سنجد؛ اگر از حد گذشت، فروش آن کاربر متوقف (flagged) و ادمین‌ها باخبر می‌شوند.
    کاربری که ادمین «تایید» کرده (cleared) دوباره خودکار مسدود نمی‌شود.
    خروجی: (وضعیت: ok / watch / flagged / blocked / cleared, امتیاز, دلیل‌ها)
    """
    score, reasons = risk_report(uid)
    fl = get_flag(uid)
    st = fl["status"] if fl else ""
    if st == "cleared":
        return "cleared", score, reasons
    if st in ("blocked", "flagged"):
        return st, score, reasons
    if score >= RISK_FLAG:
        _set_flag(uid, "flagged", score, reasons)
        if alert:
            _alert_admins(uid, score, reasons)
        return "flagged", score, reasons
    return ("watch" if score >= RISK_WATCH else "ok"), score, reasons


def _user_name(uid: int) -> str:
    u = bot_core.get_user(uid)
    return bot_core.user_display_name(u) if u else str(uid)


def _alert_admins(uid: int, score: int, reasons: List[str]):
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.row(types.InlineKeyboardButton("🔍 بررسی", callback_data=f"ma:fu:{uid}"),
           types.InlineKeyboardButton("✅ تایید و آزاد", callback_data=f"ma:fc:{uid}"))
    kb.row(types.InlineKeyboardButton("⛔ مسدود فروش", callback_data=f"ma:fb:{uid}"),
           types.InlineKeyboardButton("🔨 ابطال و بازپس‌گیری", callback_data=f"ma:fk:{uid}"))
    text = (f"🕵️ <b>کاربر مشکوک در سیستم مدال</b>\n\n👤 {_esc(_user_name(uid))} (<code>{uid}</code>)\n"
            f"⚠️ امتیاز ریسک: <b>{_fa(score)}</b>\n" + "\n".join(f"• {_esc(x)}" for x in reasons) +
            "\n\nفروش مدال‌های او تا تعیین تکلیف متوقف شد.")
    for a in bot_core.ADMIN_IDS:
        try:
            bot.send_message(a, text, reply_markup=kb)
        except Exception:
            pass


def sale_block_reason(uid: int) -> str:
    """اگر کاربر نباید الان بتواند بفروشد، دلیلش (متن کاربرپسند)؛ وگرنه رشته‌ی خالی."""
    if is_admin(uid):
        return ""
    u = bot_core.get_user(uid)
    age = 0
    try:
        if u and (u["created_at"] or ""):
            age = (bot_core.today() - date.fromisoformat(str(u["created_at"])[:10])).days
    except Exception:
        age = 0
    need_age = min_age_days()
    if age < need_age:
        return (f"برای فروش مدال باید حداقل {_fa(need_age)} روز از عضویتت گذشته باشد "
                f"(الان {_fa(age)} روز). مدال‌هایت می‌ماند و بعداً می‌فروشی.")
    need_act = min_active_days()
    have = int(compute_metrics(uid).get("reports_n", 0))
    if have < need_act:
        return f"برای فروش مدال باید حداقل {_fa(need_act)} روز مطالعه‌ی ثبت‌شده داشته باشی (الان {_fa(have)} روز)."
    st, _, _ = evaluate_risk(uid)
    if st in ("flagged", "blocked"):
        return "فروش مدال‌های تو فعلاً در حال بررسی توسط ادمین است."
    return ""


def sold_today(uid: int) -> int:
    r = db_exec("SELECT COALESCE(SUM(sold_price),0) AS s FROM user_medals WHERE user_id=? AND status='sold' AND sold_at>=?",
                (uid, bot_core.today_str()), fetchone=True)
    return int(r["s"]) if r else 0


def scan_risk(alert: bool = True) -> List[Tuple[int, str, int]]:
    """همه‌ی کاربرانِ دارای مدال را می‌سنجد؛ [(uid, وضعیت, امتیاز)] برای مشکوک‌ها."""
    out = []
    ids = [int(r["user_id"]) for r in (db_exec("SELECT DISTINCT user_id FROM user_medals", fetchall=True) or [])]
    for uid in ids:
        try:
            st, sc, _ = evaluate_risk(uid, alert=alert)
            if st in ("flagged", "blocked", "watch"):
                out.append((uid, st, sc))
        except Exception as e:
            print(f"medals risk scan {uid}: {e!r}")
    return sorted(out, key=lambda x: -x[2])


def clawback(uid: int, admin_id: int) -> Tuple[int, int, int]:
    """
    ابطال همه‌ی مدال‌های در دست + بازپس‌گیریِ مبلغِ فروش‌ها از کیف پول (تا سقف موجودی فعلی).
    خروجی: (مدال ابطال‌شده, مبلغ بازپس‌گرفته‌شده, مبلغ بازپس‌گرفته‌نشده)
    مدال‌های فروخته‌شده 'sold' می‌مانند (دوباره داده نمی‌شوند). کاربر مسدود (blocked) می‌شود.
    """
    import wallet
    with db_lock:
        cur = bot_core.conn.cursor()
        cur.execute("UPDATE user_medals SET status='revoked' WHERE user_id=? AND status='owned'", (uid,))
        revoked = cur.rowcount
        bot_core.conn.commit()
    owed = int(db_exec("SELECT COALESCE(SUM(sold_price),0) AS s FROM user_medals WHERE user_id=? AND status='sold'",
                       (uid,), fetchone=True)["s"])
    taken_before = int(db_exec("SELECT COALESCE(SUM(-amount),0) AS s FROM wallet_tx WHERE user_id=? AND kind='medal_clawback'",
                               (uid,), fetchone=True)["s"])
    owed = max(0, owed - taken_before)
    take = min(owed, wallet.get_balance(uid))
    if take > 0:
        wallet.deduct_balance(uid, take, kind="medal_clawback", note="بازپس‌گیری فروش مدال (تقلب)", by=admin_id)
    sc, rs = risk_report(uid)
    _set_flag(uid, "blocked", sc, rs or ["ابطال دستی توسط ادمین"], admin_id)
    _invalidate(uid)
    audit(admin_id, "medal_clawback", uid, f"revoked={revoked} taken={take} unrecovered={owed - take}")
    return revoked, take, owed - take


# =========================
# پشتیبان‌گیری (اکسل)
# =========================
def add_sheets(wb):
    for name, (headers, _) in _TABLES.items():
        ws = wb.create_sheet(name)
        ws.append(headers)
        for r in db_exec(f"SELECT * FROM {name}", fetchall=True) or []:
            keys = r.keys()
            ws.append([r[h] if h in keys else None for h in headers])


def _empty_text_cols(table: str) -> set:
    """ستون‌های متنی‌ای که خانه‌ی خالی اکسل باید در آن‌ها دوباره '' شود (نه NULL)."""
    info = db_exec(f"PRAGMA table_info({table})", fetchall=True) or []
    return {r["name"] for r in info
            if r["type"].upper() == "TEXT" and str(r["dflt_value"]).upper() != "NULL"}


def restore_sheets(wb, merge: bool) -> int:
    """بازیابی مدال‌ها. ادغامی: ردیف‌های موجود دست‌نخورده می‌مانند. کامل: جایگزین می‌شود."""
    restored = 0
    for name, (headers, keycols) in _TABLES.items():
        if name not in wb.sheetnames:
            continue
        ws = wb[name]
        hdr = [c.value for c in ws[1]]
        if not merge:
            db_exec(f"DELETE FROM {name}")
        cols = [h for h in hdr if h in headers and not (name == "user_medals" and h == "id")]
        empty = _empty_text_cols(name)
        for row in ws.iter_rows(min_row=2, values_only=True):
            if not row or all(v is None for v in row):
                continue
            rec = dict(zip(hdr, row))
            if any(rec.get(k) is None for k in keycols):
                continue
            where = " AND ".join(f"{k}=?" for k in keycols)
            if merge and db_exec(f"SELECT 1 FROM {name} WHERE {where}", tuple(rec[k] for k in keycols), fetchone=True):
                continue
            db_exec(f"INSERT OR IGNORE INTO {name} ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                    tuple("" if rec.get(c) is None and c in empty else rec.get(c) for c in cols))
            restored += 1
    _invalidate()
    return restored


# =========================
# متن‌ها و کیبوردهای کاربر
# =========================
_SELL_WARNING = (
    "⚠️ <b>قبل از فروش بدان:</b>\n"
    "• مدالِ فروخته‌شده از پروفایلت حذف می‌شود و <b>هرگز دوباره قابل دریافت نیست</b> "
    "(حتی اگر دوباره شرطش را داشته باشی).\n"
    "• مبلغ به <b>کیف پول</b> اضافه می‌شود؛ این اعتبار <b>درآمد نقدی نیست</b> و تبدیل یا برداشت به پول نقد ندارد.\n"
    "• فقط برای <b>خرید یا تمدید ربات</b> خرج می‌شود: «🤖 ساخت ربات من» ← «💰 پرداخت از کیف پول»."
)


def _home_text(uid: int) -> str:
    c = counts(uid)
    earned = c["owned"] + c["sold"]
    ready, waiting = sellable_rows(uid)
    value = sum(price_of(r["medal_key"]) for r in ready)
    keys = featured_keys(uid)
    p = get_prefs(uid)
    show = "".join(BY_KEY[k]["emoji"] for k in keys) or "—"
    state = "" if p["show_by_name"] else " <i>(کنار اسم خاموش است)</i>"
    t = (f"🏅 <b>مدال‌های من</b>\n\n"
         f"🎖 در دست: <b>{_fa(c['owned'])}</b> از {_fa(len(MEDALS))} مدال\n"
         f"{_bar(earned, len(MEDALS))} {_fa(int(100 * earned / len(MEDALS)))}٪ (کل دریافتی‌ها: {_fa(earned)})\n"
         f"🖼 ویترین کنار اسم: {show}{state}\n")
    if c["sold"]:
        t += f"💰 فروخته‌شده: {_fa(c['sold'])} مدال\n"
    if sell_enabled() and value:
        t += f"💵 ارزش قابل‌فروشِ الان: <b>{_money(value)}</b> تومان\n"
    t += "\nمدال‌ها خودکار با مطالعه، تست، استریک، اهداف، کوییز و رتبه‌بندی به دست می‌آیند."
    return t


def _home_kb():
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.row(types.InlineKeyboardButton("🗂 مدال‌های من", callback_data="md:mine:0"),
           types.InlineKeyboardButton("🧭 همه‌ی مدال‌ها", callback_data="md:all"))
    kb.row(types.InlineKeyboardButton("🖼 ویترین کنار اسم", callback_data="md:fs:0"),
           types.InlineKeyboardButton("💰 فروش مدال", callback_data="md:sell:0"))
    kb.row(types.InlineKeyboardButton("🏆 جدول مدال‌ها", callback_data="md:top"),
           types.InlineKeyboardButton("⚙️ تنظیم نمایش", callback_data="md:set"))
    return kb


def _back_row(kb, to="md:home", label="↩️ بازگشت"):
    kb.row(types.InlineKeyboardButton(label, callback_data=to))
    return kb


def _page(items, page: int, size: int = PAGE):
    pages = max(1, (len(items) + size - 1) // size)
    page = max(0, min(page, pages - 1))
    return items[page * size:(page + 1) * size], page, pages


def _nav_row(kb, base: str, page: int, pages: int):
    if pages <= 1:
        return
    btns = []
    if page > 0:
        btns.append(types.InlineKeyboardButton("◀️ قبلی", callback_data=f"{base}:{page - 1}"))
    btns.append(types.InlineKeyboardButton(f"{_fa(page + 1)}/{_fa(pages)}", callback_data="md:noop"))
    if page < pages - 1:
        btns.append(types.InlineKeyboardButton("بعدی ▶️", callback_data=f"{base}:{page + 1}"))
    kb.row(*btns)


def _mine_view(uid: int, page: int):
    rows = [r for r in owned_rows(uid) if r["medal_key"] in BY_KEY]
    rows.sort(key=lambda r: _rank_key(BY_KEY[r["medal_key"]]))
    chunk, page, pages = _page(rows, page, 10)
    if not rows:
        t = "🗂 <b>مدال‌های من</b>\n\nهنوز مدالی در دست نداری. با ثبت گزارش، تست و کوییز اولین مدالت را بگیر! 🌱"
    else:
        lines = [f"🗂 <b>مدال‌های من</b> ({_fa(len(rows))} مدال)\n"]
        for r in chunk:
            med = BY_KEY[r["medal_key"]]
            lines.append(f"{_label(med)}\n   ▫️ {med['desc']}")
        t = "\n".join(lines)
    kb = types.InlineKeyboardMarkup()
    _nav_row(kb, "md:mine", page, pages)
    return t, _back_row(kb)


def _all_view(uid: int):
    st = _status_map(uid)
    kb = types.InlineKeyboardMarkup(row_width=1)
    earned = sum(1 for s in st.values() if s in ("owned", "sold"))
    for sid, emo, title in SECTIONS:
        meds = BY_SECTION[sid]
        got = sum(1 for x in meds if st.get(x["key"]) in ("owned", "sold"))
        kb.add(types.InlineKeyboardButton(f"{emo} {title} · {_fa(got)}/{_fa(len(meds))}",
                                          callback_data=f"md:sec:{sid}:0"))
    _back_row(kb)
    return (f"🧭 <b>همه‌ی مدال‌ها</b>\n\nتا الان <b>{_fa(earned)}</b> از {_fa(len(MEDALS))} مدال را گرفته‌ای.\n"
            "یک بخش را باز کن تا شرط هر مدال و پیشرفتت را ببینی:"), kb


def _progress_text(med, metrics) -> str:
    need = med["need"]
    if need <= 1:
        return ""
    cur = metrics.get(med["metric"], 0)
    unit = METRIC_LABEL.get(med["metric"], "")
    return f"   ▫️ پیشرفت: {_num(min(cur, need))} از {_num(need)} {unit}".rstrip()


def _section_view(uid: int, sid: str, page: int):
    if sid not in BY_SECTION:
        return "❌ بخش پیدا نشد.", _back_row(types.InlineKeyboardMarkup(), "md:all")
    emo, title = SECTION_TITLE[sid]
    st = _status_map(uid)
    metrics = compute_metrics(uid)
    chunk, page, pages = _page(BY_SECTION[sid], page, PAGE)
    lines = [f"{emo} <b>{title}</b>\n"]
    for med in chunk:
        s = st.get(med["key"])
        if s == "owned":
            mark, extra = "✅", ""
        elif s == "sold":
            mark, extra = "💰", " <i>(فروخته‌شده)</i>"
        elif s == "revoked":
            mark, extra = "⛔", " <i>(ابطال‌شده)</i>"
        else:
            mark, extra = "🔒", ""
        lines.append(f"{mark} {_label(med)}{extra}\n   ▫️ {med['desc']}")
        if not s:
            pt = _progress_text(med, metrics)
            if pt:
                lines.append(pt)
    kb = types.InlineKeyboardMarkup()
    _nav_row(kb, f"md:sec:{sid}", page, pages)
    return "\n".join(lines), _back_row(kb, "md:all")


def _showcase_view(uid: int, page: int):
    rows = [r for r in owned_rows(uid) if r["medal_key"] in BY_KEY]
    rows.sort(key=lambda r: _rank_key(BY_KEY[r["medal_key"]]))
    sel = featured_keys(uid)
    p = get_prefs(uid)
    mode = "خودکار (بهترین‌ها)" if p["featured"] is None else "دستی"
    t = (f"🖼 <b>ویترین کنار اسم</b>\n\n"
         f"حداکثر <b>{_fa(MAX_FEATURED)}</b> مدال کنار اسمت (در رتبه‌بندی‌ها) و در پروفایلت نمایش داده می‌شود.\n"
         f"حالت: {mode}\nانتخاب‌شده ({_fa(len(sel))}/{_fa(MAX_FEATURED)}): "
         + ("".join(BY_KEY[k]["emoji"] for k in sel) or "—"))
    kb = types.InlineKeyboardMarkup(row_width=1)
    chunk, page, pages = _page(rows, page, PAGE)
    if not rows:
        t += "\n\nهنوز مدالی نداری که در ویترین بگذاری."
    for r in chunk:
        med = BY_KEY[r["medal_key"]]
        on = med["key"] in sel
        kb.add(types.InlineKeyboardButton(f"{'✅' if on else '⬜'} {_label(med)}",
                                          callback_data=f"md:ft:{med['key']}:{page}"))
    _nav_row(kb, "md:fs", page, pages)
    kb.row(types.InlineKeyboardButton("🔁 خودکار", callback_data="md:fa"),
           types.InlineKeyboardButton("🧹 خالی کردن", callback_data="md:fc"))
    return t, _back_row(kb)


def _settings_view(uid: int):
    p = get_prefs(uid)
    t = ("⚙️ <b>تنظیم نمایش مدال‌ها</b>\n\n"
         f"• کنار اسم (رتبه‌بندی‌ها و …): {'✅ روشن' if p['show_by_name'] else '🙈 خاموش'}\n"
         f"• نمایش در پروفایل عمومی: {'✅ روشن' if p['public_profile'] else '🙈 خاموش'}\n\n"
         "مدال‌ها در «پروفایل من» همیشه برای خودت نمایش داده می‌شوند.")
    kb = types.InlineKeyboardMarkup(row_width=1)
    kb.add(types.InlineKeyboardButton("🙈 خاموش‌کردن کنار اسم" if p["show_by_name"] else "👁 روشن‌کردن کنار اسم",
                                      callback_data="md:tg:name"))
    kb.add(types.InlineKeyboardButton("🙈 مخفی‌کردن از پروفایل عمومی" if p["public_profile"]
                                      else "👁 نمایش در پروفایل عمومی", callback_data="md:tg:pub"))
    return t, _back_row(kb)


def _top_view():
    rows = db_exec("SELECT user_id, medal_key FROM user_medals WHERE status IN ('owned','sold')", fetchall=True) or []
    pts: Dict[int, int] = {}
    cnt: Dict[int, int] = {}
    for r in rows:
        med = BY_KEY.get(r["medal_key"])
        if med:
            pts[r["user_id"]] = pts.get(r["user_id"], 0) + TIERS[med["tier"]]["points"]
            cnt[r["user_id"]] = cnt.get(r["user_id"], 0) + 1
    ids = db_exec(f"SELECT user_id, first_name, username, hide_from_leaderboard FROM users "
                  f"WHERE user_id IN {bot_core.access_ids_sql()}", fetchall=True) or []
    users = {int(u["user_id"]): u for u in ids if not int(u["hide_from_leaderboard"] or 0)}
    ranked = sorted((uid for uid in pts if uid in users), key=lambda x: (-pts[x], x))[:15]
    if not ranked:
        t = "🏆 <b>جدول مدال‌ها</b>\n\nهنوز کسی مدالی نگرفته."
    else:
        top_pts = pts[ranked[0]] or 1
        podium, rest = [], []
        for i, uid in enumerate(ranked, 1):
            if i <= 3:
                bar = "▰" * max(1, int(round(pts[uid] / top_pts * 8))) + "▱" * (8 - max(1, int(round(pts[uid] / top_pts * 8))))
                podium.append(f"{['🥇', '🥈', '🥉'][i - 1]} <b>{bot_core.ranking_name_html(users[uid])}</b> {inline_medals(uid)}\n"
                              f"╰ ⭐ <b>{_fa(pts[uid])}</b> امتیاز  ·  🏅 {_fa(cnt[uid])} مدال\n"
                              f"╰ <code>{bar}</code>")
            else:
                rest.append(f"{_fa(i)}. {bot_core.ranking_name_html(users[uid])} {inline_medals(uid)} — "
                            f"{_fa(pts[uid])} امتیاز · {_fa(cnt[uid])} مدال")
        t = ("🏆 <b>جدول مدال‌ها</b>\n"
             "<i>امتیاز بر پایه‌ی ردیف هر مدال؛ فروش مدال امتیاز را کم نمی‌کند</i>\n\n"
             "<blockquote>" + "\n\n".join(podium) + "</blockquote>")
        if rest:
            t += "\n\n<blockquote>" + "\n".join(rest) + "</blockquote>"
        t += f"\n\n┈┈┈┈┈┈┈┈┈┈┈┈\n👥 <b>{_fa(len(ranked))}</b> نفر در جدول"
    return t, _back_row(types.InlineKeyboardMarkup())


def _sell_view(uid: int, page: int):
    ready, waiting = sellable_rows(uid)
    t = "💰 <b>فروش مدال به سیستم</b>\n\n" + _SELL_WARNING + "\n\n"
    kb = types.InlineKeyboardMarkup(row_width=1)
    if not sell_enabled():
        t += "⛔ فروش مدال فعلاً توسط ادمین غیرفعال شده."
        return t, _back_row(kb)
    why = sale_block_reason(uid)
    if why:
        t += f"🔒 {why}"
        return t, _back_row(kb)
    cap = daily_cap()
    if cap > 0:
        t += f"📆 سقف فروش روزانه: {_money(cap)} تومان (امروز فروخته‌ای: {_money(sold_today(uid))})\n"
    total = sum(price_of(r["medal_key"]) for r in ready)
    t += (f"✅ قابل‌فروش الان: <b>{_fa(len(ready))}</b> مدال ({_money(total)} تومان)\n")
    if waiting:
        soon = min(seconds_until_sellable(r["owned_at"]) for r in waiting)
        t += (f"⏳ در دوره‌ی نگه‌داری: <b>{_fa(len(waiting))}</b> مدال "
              f"(اولی تا {_left_text(soon)} دیگر آزاد می‌شود)\n")
    if not ready:
        t += "\nفعلاً مدالی برای فروش نداری."
        return t, _back_row(kb)
    chunk, page, pages = _page(ready, page, PAGE)
    for r in chunk:
        med = BY_KEY[r["medal_key"]]
        kb.add(types.InlineKeyboardButton(f"{_label(med)} · {_money(price_of(med['key']))} ت",
                                          callback_data=f"md:sd:{med['key']}"))
    _nav_row(kb, "md:sell", page, pages)
    kb.add(types.InlineKeyboardButton(f"💰 فروش همه‌ی قابل‌فروش‌ها ({_money(total)} ت)", callback_data="md:sa"))
    return t, _back_row(kb)


# =========================
# پنل ادمین
# =========================
def _admin_text() -> str:
    tot = db_exec("SELECT COUNT(*) AS c FROM user_medals WHERE status IN ('owned','sold')", fetchone=True)
    sold = db_exec("SELECT COUNT(*) AS c, COALESCE(SUM(sold_price),0) AS s FROM user_medals WHERE status='sold'",
                   fetchone=True)
    users = db_exec("SELECT COUNT(DISTINCT user_id) AS c FROM user_medals", fetchone=True)
    prices = "  ".join(f"{_tier_emoji(t)} {_money(tier_price(t))}" for t in TIERS)
    nflag = db_exec("SELECT COUNT(*) AS c FROM medal_flags WHERE status IN ('flagged','blocked')", fetchone=True)["c"]
    return (f"🏅 <b>مدال‌ها (ادمین)</b>\n\n"
            f"📦 مدال‌های تعریف‌شده: <b>{_fa(len(MEDALS))}</b>\n"
            f"🎖 مدال‌های اعطاشده: <b>{_fa(tot['c'])}</b> (به {_fa(users['c'])} کاربر)\n"
            f"💰 فروخته‌شده: <b>{_fa(sold['c'])}</b> مدال · مجموع پرداختی به کیف‌پول‌ها: <b>{_money(sold['s'])}</b> تومان\n\n"
            f"فروش به سیستم: {'✅ فعال' if sell_enabled() else '⛔ غیرفعال'}\n"
            f"⏳ نگه‌داری قبل از فروش: <b>{_fa(hold_hours())}</b> ساعت بعد از دریافت (۰ = بدون انتظار)\n"
            f"💵 قیمت هر ردیف (تومان):\n{prices}\n\n"
            f"🛡 <b>ضدتقلب:</b> حداقل عمر حساب برای فروش: <b>{_fa(min_age_days())}</b> روز · "
            f"حداقل روز مطالعه: <b>{_fa(min_active_days())}</b> · "
            f"سقف فروش روزانه: <b>{_money(daily_cap()) if daily_cap() else 'بدون سقف'}</b>\n"
            f"🕵️ کاربران متوقف/مسدود: <b>{_fa(nflag)}</b>\n\n"
            "<i>این مبالغ اعتبار کیف پول‌اند (غیرنقدی) و فقط برای خرید/تمدید ربات خرج می‌شوند.</i>")


def _admin_kb():
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.add(types.InlineKeyboardButton("⛔ غیرفعال‌کردن فروش" if sell_enabled() else "✅ فعال‌کردن فروش",
                                      callback_data="ma:toggle"))
    kb.add(types.InlineKeyboardButton("⏳ زمان نگه‌داری قبل از فروش", callback_data="ma:hold"))
    kb.add(*[types.InlineKeyboardButton(f"{_tier_emoji(t)} {TIERS[t]['name']}", callback_data=f"ma:p:{t}") for t in TIERS])
    kb.row(types.InlineKeyboardButton("🛡 حداقل عمر حساب", callback_data="ma:s:age"),
           types.InlineKeyboardButton("🛡 حداقل روز مطالعه", callback_data="ma:s:active"))
    kb.add(types.InlineKeyboardButton("🛡 سقف فروش روزانه", callback_data="ma:s:cap"))
    kb.row(types.InlineKeyboardButton("🕵️ مشکوک‌ها", callback_data="ma:fl:0"),
           types.InlineKeyboardButton("🔍 اسکن الان", callback_data="ma:scan"))
    kb.add(types.InlineKeyboardButton("🔎 مدال‌های یک کاربر", callback_data="ma:user"))
    kb.row(types.InlineKeyboardButton("🔄 بررسی همه (با اعلان)", callback_data="ma:rc:1"),
           types.InlineKeyboardButton("🔕 بررسی همه (بی‌صدا)", callback_data="ma:rc:0"))
    return kb


def _admin_user_text(uid: int, name: str) -> str:
    c = counts(uid)
    keys = featured_keys(uid)
    return (f"👤 <b>{_esc(name)}</b>\n🆔 <code>{uid}</code>\n\n"
            f"🎖 در دست: <b>{_fa(c['owned'])}</b> · 💰 فروخته: <b>{_fa(c['sold'])}</b> · ⛔ ابطال: <b>{_fa(c['revoked'])}</b>\n"
            f"🖼 ویترین: {''.join(BY_KEY[k]['emoji'] for k in keys) or '—'}")


def _admin_user_kb(uid: int):
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.row(types.InlineKeyboardButton("🎁 اعطای دستی", callback_data=f"ma:gs:{uid}"),
           types.InlineKeyboardButton("🗑 ابطال مدال", callback_data=f"ma:rl:{uid}:0"))
    kb.row(types.InlineKeyboardButton("🕵️ ریسک این کاربر", callback_data=f"ma:fu:{uid}"),
           types.InlineKeyboardButton("🔄 بررسی دوباره", callback_data=f"ma:ck:{uid}"))
    return kb


_FLAG_LABEL = {"flagged": "⚠️ متوقف (منتظر ادمین)", "blocked": "⛔ مسدود", "cleared": "✅ تاییدشده",
               "watch": "👀 زیر نظر", "ok": "🟢 عادی"}


def _risk_view(uid: int):
    st, score, reasons = evaluate_risk(uid, alert=False)
    t = (f"🕵️ <b>ریسک مدال</b>\n\n👤 {_esc(_user_name(uid))} (<code>{uid}</code>)\n"
         f"وضعیت: {_FLAG_LABEL.get(st, st)}\nامتیاز: <b>{_fa(score)}</b> (حد توقف: {_fa(RISK_FLAG)})\n")
    t += ("\n".join(f"• {_esc(x)}" for x in reasons) if reasons else "• نشانه‌ی مشکوکی پیدا نشد") + "\n\n" + _admin_user_text(uid, _user_name(uid))
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.row(types.InlineKeyboardButton("✅ تایید و آزاد", callback_data=f"ma:fc:{uid}"),
           types.InlineKeyboardButton("⛔ مسدود فروش", callback_data=f"ma:fb:{uid}"))
    kb.add(types.InlineKeyboardButton("🔨 ابطال و بازپس‌گیری", callback_data=f"ma:fk:{uid}"))
    return t, kb


def _parse_int(text: str) -> Optional[int]:
    import re
    t = re.sub(r"[,٬،\s]", "", (text or "").translate(_EN))
    t = t.replace("تومان", "").replace("تومن", "")
    return int(t) if re.fullmatch(r"[0-9]{1,9}", t) else None


# =========================
# ثبت هندلرها
# =========================
def register_medal_handlers(bot_instance):
    def _private(m):
        return getattr(m.chat, "type", "") == "private"

    def _err(chat_id, e):
        print(f"medals error: {e!r}")
        try:
            bot_instance.send_message(chat_id, "❌ مشکلی پیش آمد. لطفاً دوباره تلاش کن.")
        except Exception:
            pass

    def _edit(call, text, kb=None):
        try:
            bot_instance.edit_message_text(text, call.message.chat.id, call.message.message_id,
                                           reply_markup=kb, disable_web_page_preview=True)
        except Exception as e:
            if "not modified" in str(e).lower():
                return
            bot_instance.send_message(call.message.chat.id, text, reply_markup=kb)

    def _user_ok(call) -> bool:
        uid = call.from_user.id
        if not (bot_core.is_allowed(uid) or is_admin(uid)):
            bot_instance.answer_callback_query(call.id, "⛔ دسترسی ندارید.", show_alert=True)
            return False
        if bot_core.is_banned(uid) and not is_admin(uid):
            bot_instance.answer_callback_query(call.id, "⛔ فعلاً دسترسی نداری.", show_alert=True)
            return False
        return True

    def _show_home(chat_id, uid):
        bot_instance.send_message(chat_id, _home_text(uid), reply_markup=_home_kb())

    # ---------- دستور و دکمه‌ی منو
    @bot_instance.message_handler(commands=["medals", "mymedals"], chat_types=["private"])
    def cmd_medals(message):
        try:
            if not bot_core.access_gate(message):
                return
            uid = message.from_user.id
            st = get_state(uid)
            if st and st["state"].startswith("medal_"):
                clear_state(uid)
            _show_home(message.chat.id, uid)
        except Exception as e:
            _err(message.chat.id, e)

    def _mine_text(m):
        try:
            if not _private(m) or not m.from_user:
                return False
            t = normalize_text(m.text or "")
            if t in (_MEDAL_BTN, _ADM_MEDAL_BTN):
                return True
            st = get_state(m.from_user.id)
            if not (st and st["state"].startswith("medal_")):
                return False
            if t.startswith("/") and t.split()[0].split("@")[0] != "/cancel":
                clear_state(m.from_user.id)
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
            if state.startswith("medal_") and text.split()[0].split("@")[0] in ("/cancel", "↩️ انصراف"):
                clear_state(uid)
                bot_instance.send_message(chat_id, "✅ لغو شد.", reply_markup=bot_core.main_menu_kb(uid))
                return
            if state == "medal_adm_hold" and is_admin(uid):
                v = _parse_int(text)
                if v is None or v > 720:
                    bot_instance.send_message(chat_id, "❌ یک عدد بین ۰ تا ۷۲۰ (ساعت) بفرست.\nبرای لغو: /cancel")
                    return
                set_setting("medal_sell_hold_h", str(v))
                clear_state(uid)
                bot_instance.send_message(chat_id, "✅ ذخیره شد.\n\n" + _admin_text(), reply_markup=_admin_kb())
                return
            if state == "medal_adm_price" and is_admin(uid):
                tier = int((st["data"] or {}).get("tier", 0))
                v = _parse_int(text)
                if tier not in TIERS or v is None:
                    bot_instance.send_message(chat_id, "❌ مبلغ را به تومان بفرست (۰ = این ردیف فروخته نشود).\nبرای لغو: /cancel")
                    return
                set_setting(f"medal_price_t{tier}", str(v))
                clear_state(uid)
                bot_instance.send_message(chat_id, "✅ ذخیره شد.\n\n" + _admin_text(), reply_markup=_admin_kb())
                return
            if state == "medal_adm_set" and is_admin(uid):
                key = (st["data"] or {}).get("key", "")
                v = _parse_int(text)
                lim = {"medal_min_age_days": 3650, "medal_min_active_days": 3650, "medal_daily_cap": 999_999_999}
                if key not in lim or v is None or v > lim[key]:
                    bot_instance.send_message(chat_id, "❌ یک عدد معتبر بفرست.\nبرای لغو: /cancel")
                    return
                set_setting(key, str(v))
                clear_state(uid)
                bot_instance.send_message(chat_id, "✅ ذخیره شد.\n\n" + _admin_text(), reply_markup=_admin_kb())
                return
            if state == "medal_adm_user" and is_admin(uid):
                import wallet
                found = wallet._find_user(text)
                if not found:
                    bot_instance.send_message(chat_id, "❌ کاربری پیدا نشد. آیدی عددی یا @یوزرنیم بفرست.\nبرای لغو: /cancel")
                    return
                tuid, name = found
                clear_state(uid)
                bot_instance.send_message(chat_id, _admin_user_text(tuid, name), reply_markup=_admin_user_kb(tuid))
                return
            if text == _ADM_MEDAL_BTN:
                if is_admin(uid):
                    bot_instance.send_message(chat_id, _admin_text(), reply_markup=_admin_kb())
                return
            if text == _MEDAL_BTN:
                if bot_core.access_gate(message):
                    _show_home(chat_id, uid)
        except Exception as e:
            _err(message.chat.id, e)

    # ---------- دکمه‌های شیشه‌ای کاربر
    @bot_instance.callback_query_handler(func=lambda c: (c.data or "").startswith("md:"))
    def cb_user(call):
        try:
            parts = call.data.split(":")
            act = parts[1] if len(parts) > 1 else ""
            if act == "noop":
                bot_instance.answer_callback_query(call.id)
                return
            if not _user_ok(call):
                return
            uid = call.from_user.id
            arg = parts[2] if len(parts) > 2 else ""
            arg2 = parts[3] if len(parts) > 3 else "0"

            def pg(x):
                try:
                    return int(x)
                except Exception:
                    return 0

            if act == "home":
                bot_instance.answer_callback_query(call.id)
                _edit(call, _home_text(uid), _home_kb())
            elif act == "mine":
                bot_instance.answer_callback_query(call.id)
                t, kb = _mine_view(uid, pg(arg)); _edit(call, t, kb)
            elif act == "all":
                bot_instance.answer_callback_query(call.id)
                t, kb = _all_view(uid); _edit(call, t, kb)
            elif act == "sec":
                bot_instance.answer_callback_query(call.id)
                t, kb = _section_view(uid, arg, pg(arg2)); _edit(call, t, kb)
            elif act == "fs":
                bot_instance.answer_callback_query(call.id)
                t, kb = _showcase_view(uid, pg(arg)); _edit(call, t, kb)
            elif act == "ft":
                med = BY_KEY.get(arg)
                if not med or _status_map(uid).get(arg) != "owned":
                    bot_instance.answer_callback_query(call.id, "این مدال دیگر در دست تو نیست.", show_alert=True)
                    return
                cur = featured_keys(uid)
                if arg in cur:
                    cur.remove(arg)
                else:
                    if len(cur) >= MAX_FEATURED:
                        bot_instance.answer_callback_query(
                            call.id, f"حداکثر {_fa(MAX_FEATURED)} مدال. اول یکی را بردار.", show_alert=True)
                        return
                    cur.append(arg)
                set_featured(uid, cur)
                bot_instance.answer_callback_query(call.id)
                t, kb = _showcase_view(uid, pg(arg2)); _edit(call, t, kb)
                on_activity(uid)        # مدال «ویترین‌دار»
            elif act in ("fa", "fc"):
                set_featured(uid, None if act == "fa" else [])
                bot_instance.answer_callback_query(call.id, "🔁 خودکار شد" if act == "fa" else "🧹 خالی شد")
                t, kb = _showcase_view(uid, 0); _edit(call, t, kb)
            elif act == "set":
                bot_instance.answer_callback_query(call.id)
                t, kb = _settings_view(uid); _edit(call, t, kb)
            elif act == "tg":
                p = get_prefs(uid)
                if arg == "name":
                    p["show_by_name"] = 0 if p["show_by_name"] else 1
                elif arg == "pub":
                    p["public_profile"] = 0 if p["public_profile"] else 1
                _save_prefs(uid, p["featured"], p["show_by_name"], p["public_profile"])
                bot_instance.answer_callback_query(call.id, "✅ ذخیره شد")
                t, kb = _settings_view(uid); _edit(call, t, kb)
            elif act == "top":
                bot_instance.answer_callback_query(call.id)
                t, kb = _top_view(); _edit(call, t, kb)
            elif act == "sell":
                bot_instance.answer_callback_query(call.id)
                t, kb = _sell_view(uid, pg(arg)); _edit(call, t, kb)
            elif act == "sd":
                med = BY_KEY.get(arg)
                ready_keys = {r["medal_key"] for r in sellable_rows(uid)[0]}
                if not med or arg not in ready_keys or not sell_enabled():
                    bot_instance.answer_callback_query(call.id, "این مدال الان قابل فروش نیست.", show_alert=True)
                    return
                bot_instance.answer_callback_query(call.id)
                kb = types.InlineKeyboardMarkup(row_width=1)
                kb.add(types.InlineKeyboardButton(f"✅ بله، بفروش ({_money(price_of(arg))} تومان)",
                                                  callback_data=f"md:sy:{arg}"))
                kb.add(types.InlineKeyboardButton("↩️ انصراف", callback_data="md:sell:0"))
                _edit(call, f"💰 <b>فروش مدال</b>\n\n{_label(med)}\n▫️ {med['desc']}\n\n"
                            f"مبلغ: <b>{_money(price_of(arg))}</b> تومان به کیف پولت\n\n{_SELL_WARNING}", kb)
            elif act == "sy":
                ok, err, total, n = sell_medals(uid, [arg])
                if not ok:
                    bot_instance.answer_callback_query(call.id, err, show_alert=True)
                    return
                bot_instance.answer_callback_query(call.id, "✅ فروخته شد")
                _after_sale(call, uid, total, n)
            elif act == "sa":
                ready, _ = sellable_rows(uid)
                total = sum(price_of(r["medal_key"]) for r in ready)
                if not ready or not sell_enabled():
                    bot_instance.answer_callback_query(call.id, "مدالِ قابل‌فروشی نداری.", show_alert=True)
                    return
                bot_instance.answer_callback_query(call.id)
                kb = types.InlineKeyboardMarkup(row_width=1)
                kb.add(types.InlineKeyboardButton(f"✅ بله، همه را بفروش ({_money(total)} تومان)", callback_data="md:say"))
                kb.add(types.InlineKeyboardButton("↩️ انصراف", callback_data="md:sell:0"))
                _edit(call, f"💰 <b>فروش همه‌ی مدال‌های قابل‌فروش</b>\n\n"
                            f"تعداد: <b>{_fa(len(ready))}</b> مدال\nمبلغ کل: <b>{_money(total)}</b> تومان\n\n{_SELL_WARNING}", kb)
            elif act == "say":
                ready, _ = sellable_rows(uid)
                ok, err, total, n = sell_medals(uid, [r["medal_key"] for r in ready])
                if not ok:
                    bot_instance.answer_callback_query(call.id, err, show_alert=True)
                    return
                bot_instance.answer_callback_query(call.id, "✅ فروخته شد")
                _after_sale(call, uid, total, n)
            else:
                bot_instance.answer_callback_query(call.id)
        except Exception as e:
            _err(call.message.chat.id, e)

    def _after_sale(call, uid, total, n):
        import wallet
        kb = types.InlineKeyboardMarkup(row_width=1)
        kb.add(types.InlineKeyboardButton("🏅 بازگشت به مدال‌ها", callback_data="md:home"))
        _edit(call,
              f"✅ <b>{_fa(n)}</b> مدال فروخته شد و <b>{_money(total)}</b> تومان به کیف پولت اضافه شد.\n"
              f"💵 موجودی کیف پول: <b>{_money(wallet.get_balance(uid))}</b> تومان\n\n"
              "یادآوری: این اعتبار نقدی نیست و فقط برای خرید/تمدید ربات است — "
              "از منوی «🤖 ساخت ربات من» و گزینه‌ی «💰 پرداخت از کیف پول».", kb)

    # ---------- دکمه‌های ادمین
    @bot_instance.callback_query_handler(func=lambda c: (c.data or "").startswith("ma:"))
    def cb_admin(call):
        try:
            admin_id = call.from_user.id
            if not is_admin(admin_id):
                bot_instance.answer_callback_query(call.id, "⛔ فقط ادمین‌ها", show_alert=True)
                return
            parts = call.data.split(":")
            act = parts[1]
            chat_id = call.message.chat.id

            def pg(x):
                try:
                    return int(x)
                except Exception:
                    return 0

            if act == "toggle":
                set_setting("medal_sell_enabled", "0" if sell_enabled() else "1")
                bot_instance.answer_callback_query(call.id, "✅ انجام شد")
                _edit(call, _admin_text(), _admin_kb())
            elif act == "hold":
                set_state(admin_id, "medal_adm_hold", {})
                bot_instance.answer_callback_query(call.id)
                bot_instance.send_message(chat_id, "⏳ چند ساعت بعد از دریافتِ مدال، اجازه‌ی فروش داده شود؟ (۰ تا ۷۲۰)\n"
                                                   "این زمان به ادمین فرصت می‌دهد گزارش‌های مشکوک را قبل از پرداخت ببیند.\n\nبرای لغو: /cancel")
            elif act == "p":
                tier = pg(parts[2])
                if tier not in TIERS:
                    bot_instance.answer_callback_query(call.id)
                    return
                set_state(admin_id, "medal_adm_price", {"tier": tier})
                bot_instance.answer_callback_query(call.id)
                bot_instance.send_message(chat_id, f"💵 قیمت فروش هر مدال ردیف {_tier_emoji(tier)} <b>{TIERS[tier]['name']}</b> را به تومان بفرست.\n"
                                                   f"الان: {_money(tier_price(tier))}\n(۰ = این ردیف فروخته نشود)\n\nبرای لغو: /cancel")
            elif act == "s":
                key = {"age": "medal_min_age_days", "active": "medal_min_active_days", "cap": "medal_daily_cap"}.get(parts[2])
                if not key:
                    bot_instance.answer_callback_query(call.id)
                    return
                label = {"medal_min_age_days": "حداقل عمر حساب برای فروش (روز)",
                         "medal_min_active_days": "حداقل تعداد روز مطالعه‌ی ثبت‌شده برای فروش",
                         "medal_daily_cap": "سقف مجموع فروش هر کاربر در روز (تومان؛ ۰ = بدون سقف)"}[key]
                set_state(admin_id, "medal_adm_set", {"key": key})
                bot_instance.answer_callback_query(call.id)
                bot_instance.send_message(chat_id, f"🛡 {label} را به‌صورت عدد بفرست.\n\nبرای لغو: /cancel")
            elif act == "scan":
                bot_instance.answer_callback_query(call.id, "⏳ در حال اسکن…")
                res = scan_risk(alert=False)
                lines = ["🔍 <b>نتیجه‌ی اسکن</b>\n"]
                for uid2, st2, sc2 in res[:25]:
                    lines.append(f"{_FLAG_LABEL.get(st2, st2)} · {_esc(_user_name(uid2))} (<code>{uid2}</code>) · امتیاز {_fa(sc2)}")
                if not res:
                    lines.append("مورد مشکوکی پیدا نشد ✅")
                kb = types.InlineKeyboardMarkup(row_width=1)
                for uid2, st2, sc2 in res[:10]:
                    kb.add(types.InlineKeyboardButton(f"🕵️ {_user_name(uid2)[:24]} · {sc2}", callback_data=f"ma:fu:{uid2}"))
                bot_instance.send_message(chat_id, "\n".join(lines), reply_markup=kb)
            elif act == "fl":
                rows = db_exec("SELECT * FROM medal_flags WHERE status IN ('flagged','blocked') ORDER BY updated_at DESC",
                               fetchall=True) or []
                chunk, page, pages = _page(rows, pg(parts[2]), 8)
                kb = types.InlineKeyboardMarkup(row_width=1)
                for r in chunk:
                    kb.add(types.InlineKeyboardButton(
                        f"{'⛔' if r['status'] == 'blocked' else '⚠️'} {_user_name(r['user_id'])[:22]} · {r['score']}",
                        callback_data=f"ma:fu:{r['user_id']}"))
                _nav_row(kb, "ma:fl", page, pages)
                bot_instance.answer_callback_query(call.id)
                _edit(call, "🕵️ <b>کاربران متوقف/مسدود</b>" + ("" if rows else "\n\nهیچ‌کس در این فهرست نیست ✅"), kb)
            elif act == "fu":
                tuid = pg(parts[2])
                bot_instance.answer_callback_query(call.id)
                t, kb = _risk_view(tuid)
                bot_instance.send_message(chat_id, t, reply_markup=kb)
            elif act == "fc":
                tuid = pg(parts[2])
                sc, rs = risk_report(tuid)
                _set_flag(tuid, "cleared", sc, rs, admin_id)
                audit(admin_id, "medal_flag_clear", tuid, "")
                bot_instance.answer_callback_query(call.id, "✅ تایید شد؛ دیگر خودکار مسدود نمی‌شود.", show_alert=True)
            elif act == "fb":
                tuid = pg(parts[2])
                sc, rs = risk_report(tuid)
                _set_flag(tuid, "blocked", sc, rs, admin_id)
                audit(admin_id, "medal_flag_block", tuid, "")
                bot_instance.answer_callback_query(call.id, "⛔ فروش این کاربر مسدود شد.", show_alert=True)
            elif act == "fk":
                tuid = pg(parts[2])
                if len(parts) > 3 and parts[3] == "y":
                    revoked, taken, left = clawback(tuid, admin_id)
                    bot_instance.answer_callback_query(call.id, "انجام شد")
                    bot_instance.send_message(chat_id, f"🔨 <b>انجام شد</b>\n👤 {_esc(_user_name(tuid))}\n"
                                                       f"🗑 مدال ابطال‌شده: {_fa(revoked)}\n💵 بازپس‌گرفته از کیف پول: {_money(taken)} تومان\n"
                                                       f"❗ بازپس‌گرفته‌نشده (خرج شده): {_money(left)} تومان\nفروش این کاربر مسدود شد.")
                    try:
                        bot_instance.send_message(tuid, "⛔ به‌دلیل مغایرت در گزارش‌ها، مدال‌های تو ابطال و فروش‌هایت بازپس‌گرفته شد.")
                    except Exception:
                        pass
                else:
                    bot_instance.answer_callback_query(call.id)
                    kb = types.InlineKeyboardMarkup(row_width=1)
                    kb.add(types.InlineKeyboardButton("🔨 بله، ابطال و بازپس‌گیری", callback_data=f"ma:fk:{tuid}:y"))
                    kb.add(types.InlineKeyboardButton("↩️ انصراف", callback_data=f"ma:fu:{tuid}"))
                    bot_instance.send_message(chat_id, f"⚠️ همه‌ی مدال‌های در دست {_esc(_user_name(tuid))} ابطال و مبلغ فروش‌هایش "
                                                       "(تا سقف موجودی کیف پولش) برگردانده می‌شود. ادامه؟", reply_markup=kb)
            elif act == "user":
                set_state(admin_id, "medal_adm_user", {})
                bot_instance.answer_callback_query(call.id)
                bot_instance.send_message(chat_id, "🔎 آیدی عددی یا @یوزرنیم کاربر را بفرست.\n\nبرای لغو: /cancel")
            elif act == "rc":
                notify = parts[2] == "1"
                bot_instance.answer_callback_query(call.id, "⏳ شروع شد")
                bot_instance.send_message(chat_id, "⏳ بررسی همه‌ی کاربران شروع شد؛ بعد از پایان گزارش می‌دهم.")

                def _job():
                    try:
                        n, new = recheck_all(notify)
                        bot_instance.send_message(chat_id, f"✅ بررسی تمام شد.\n👥 کاربران: <b>{_fa(n)}</b>\n🎖 مدال‌های تازه: <b>{_fa(new)}</b>")
                    except Exception as e:
                        bot_instance.send_message(chat_id, f"❌ خطا: {_esc(repr(e))}")
                threading.Thread(target=_job, daemon=True).start()
            elif act == "ck":
                tuid = pg(parts[2])
                keys = check_user(tuid, "admin")
                notify_new(tuid, keys)
                bot_instance.answer_callback_query(call.id, f"🎖 {len(keys)} مدال تازه", show_alert=True)
            elif act == "gs":
                tuid = pg(parts[2])
                kb = types.InlineKeyboardMarkup(row_width=1)
                for sid, emo, title in SECTIONS:
                    kb.add(types.InlineKeyboardButton(f"{emo} {title}", callback_data=f"ma:gl:{tuid}:{sid}:0"))
                kb.add(types.InlineKeyboardButton("↩️ بازگشت", callback_data=f"ma:uv:{tuid}"))
                bot_instance.answer_callback_query(call.id)
                _edit(call, "🎁 بخش مدال را انتخاب کن:", kb)
            elif act == "gl":
                tuid, sid, page = pg(parts[2]), parts[3], pg(parts[4])
                st = _status_map(tuid)
                chunk, page, pages = _page(BY_SECTION.get(sid, []), page, 8)
                kb = types.InlineKeyboardMarkup(row_width=1)
                for med in chunk:
                    mark = {"owned": "✅", "sold": "💰", "revoked": "⛔"}.get(st.get(med["key"]), "➕")
                    kb.add(types.InlineKeyboardButton(f"{mark} {_label(med)}", callback_data=f"ma:g:{tuid}:{med['key']}"))
                if pages > 1:
                    nav = []
                    if page > 0:
                        nav.append(types.InlineKeyboardButton("◀️", callback_data=f"ma:gl:{tuid}:{sid}:{page - 1}"))
                    if page < pages - 1:
                        nav.append(types.InlineKeyboardButton("▶️", callback_data=f"ma:gl:{tuid}:{sid}:{page + 1}"))
                    kb.row(*nav)
                kb.add(types.InlineKeyboardButton("↩️ بازگشت", callback_data=f"ma:gs:{tuid}"))
                bot_instance.answer_callback_query(call.id)
                _edit(call, "🎁 مدالی را که می‌خواهی اعطا کنی بزن (✅ دارد · 💰 فروخته · ⛔ ابطال‌شده):", kb)
            elif act == "g":
                tuid, key = pg(parts[2]), parts[3]
                if key not in BY_KEY:
                    bot_instance.answer_callback_query(call.id, "مدال پیدا نشد.", show_alert=True)
                    return
                s = _status_map(tuid).get(key)
                if s in ("owned", "sold"):
                    bot_instance.answer_callback_query(call.id, "این کاربر قبلاً این مدال را گرفته و دوباره داده نمی‌شود.", show_alert=True)
                    return
                if s == "revoked":
                    db_exec("UPDATE user_medals SET status='owned', owned_at=?, source='admin' WHERE user_id=? AND medal_key=?",
                            (dt_str(), tuid, key))
                else:
                    _insert_medal(tuid, key, "admin")
                _invalidate(tuid)
                audit(admin_id, "medal_grant", tuid, key)
                notify_new(tuid, [key])
                bot_instance.answer_callback_query(call.id, "✅ اعطا شد", show_alert=True)
            elif act == "rl":
                tuid, page = pg(parts[2]), pg(parts[3])
                rows = [r for r in owned_rows(tuid) if r["medal_key"] in BY_KEY]
                rows.sort(key=lambda r: (-BY_KEY[r["medal_key"]]["tier"], r["medal_key"]))
                chunk, page, pages = _page(rows, page, 8)
                kb = types.InlineKeyboardMarkup(row_width=1)
                for r in chunk:
                    kb.add(types.InlineKeyboardButton(f"🗑 {_label(BY_KEY[r['medal_key']])}",
                                                      callback_data=f"ma:r:{tuid}:{r['medal_key']}"))
                if pages > 1:
                    nav = []
                    if page > 0:
                        nav.append(types.InlineKeyboardButton("◀️", callback_data=f"ma:rl:{tuid}:{page - 1}"))
                    if page < pages - 1:
                        nav.append(types.InlineKeyboardButton("▶️", callback_data=f"ma:rl:{tuid}:{page + 1}"))
                    kb.row(*nav)
                kb.add(types.InlineKeyboardButton("↩️ بازگشت", callback_data=f"ma:uv:{tuid}"))
                bot_instance.answer_callback_query(call.id)
                _edit(call, "🗑 کدام مدال ابطال شود؟ (مدالِ ابطال‌شده دوباره خودکار داده نمی‌شود؛ مدالِ فروخته‌شده قابل ابطال نیست.)", kb)
            elif act == "r":
                tuid, key = pg(parts[2]), parts[3]
                with db_lock:
                    cur = bot_core.conn.cursor()
                    cur.execute("UPDATE user_medals SET status='revoked' WHERE user_id=? AND medal_key=? AND status='owned'",
                                (tuid, key))
                    ok = cur.rowcount == 1
                    bot_core.conn.commit()
                if not ok:
                    bot_instance.answer_callback_query(call.id, "این مدال در دست کاربر نیست.", show_alert=True)
                    return
                _invalidate(tuid)
                audit(admin_id, "medal_revoke", tuid, key)
                try:
                    bot_instance.send_message(tuid, f"⛔ مدال {_label(BY_KEY[key])} توسط ادمین ابطال شد.")
                except Exception:
                    pass
                bot_instance.answer_callback_query(call.id, "✅ ابطال شد", show_alert=True)
            elif act == "uv":
                tuid = pg(parts[2])
                u = bot_core.get_user(tuid)
                name = bot_core.user_display_name(u) if u else str(tuid)
                bot_instance.answer_callback_query(call.id)
                _edit(call, _admin_user_text(tuid, name), _admin_user_kb(tuid))
            else:
                bot_instance.answer_callback_query(call.id)
        except Exception as e:
            _err(call.message.chat.id, e)
