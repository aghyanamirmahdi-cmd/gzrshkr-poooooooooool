# -*- coding: utf-8 -*-
"""
کیف پول کاربران (فقط ربات مادر؛ ربات‌های فرزند این بخش را ندارند)

جریان کار:
  کاربر ← «💰 کیف پول» ← «➕ افزایش موجودی» ← مبلغ (هر مقدار، تومان)
        ← واریز به شماره کارتی که ادمین تنظیم کرده ← ارسال عکس فیش
        ← فیش با دکمه‌های تایید / رد / تایید با مبلغ دیگر برای ادمین‌ها می‌رود
        ← با تایید ادمین، همان مبلغ به موجودی کیف پول کاربر اضافه می‌شود.

ادمین: پنل ادمین ← «💰 کیف پول‌ها» ← تنظیم کارت، روشن/خاموش، درخواست‌های در انتظار،
       لیست کیف‌پول‌ها، افزایش/کاهش دستی موجودی هر کاربر.

برای استفاده‌ی بخش‌های دیگر ربات (مثلاً خرید با کیف پول):
    import wallet
    wallet.get_balance(uid)
    wallet.add_balance(uid, amount, kind="refund", note="...")
    wallet.deduct_balance(uid, amount, kind="spend", note="...")   # اگر موجودی کم باشد None برمی‌گرداند
"""

import html
import re
from typing import Optional

from telebot import types

import bot_core
import staff
from bot_core import (
    bot, db_exec, db_lock, get_setting, set_setting, set_state, get_state, clear_state,
    is_admin, ADMIN_IDS, dt_str, normalize_text, user_link, audit,
    MENU_BUTTONS, ADMIN_BUTTONS, to_jalali_str,
)

MAX_AMOUNT = 999_999_999        # سقف هر تراکنش (تومان)
MAX_PENDING = 3                 # حداکثر درخواست در انتظارِ هر کاربر
PAGE_SIZE = 10

_WALLET_BTN = MENU_BUTTONS["wallet"]
_ADM_WALLET_BTN = ADMIN_BUTTONS["wallet_admin"]

_FA = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")
_EN = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")

_KIND_LABEL = {
    "topup": "➕ واریز تاییدشده",
    "admin_add": "➕ افزایش توسط ادمین",
    "admin_sub": "➖ کسر توسط ادمین",
    "spend": "➖ برداشت",
    "refund": "➕ بازگشت وجه",
    "medal_sale": "🏅 فروش مدال",
    "medal_clawback": "➖ بازپس‌گیری فروش مدال",
    "gift": "🎁 هدیه",
    "coin_buy": "🪙 خرید سکه",
    "coin_sell": "🪙 فروش سکه",
    "exam_reward": "🧪 پاداش آزمون",
}


# =========================
# ابزارهای کوچک
# =========================
def _fa(n) -> str:
    return str(n).translate(_FA)


def _money(n) -> str:
    return _fa(f"{int(n):,}").replace(",", "٬")


def _esc(s) -> str:
    return html.escape(str(s or ""), quote=False)


def _digits_en(s: str) -> str:
    return (s or "").translate(_EN)


def _fmt_card(c: str) -> str:
    d = re.sub(r"\D", "", c or "")
    if len(d) == 16:
        return " ".join(d[i:i + 4] for i in range(0, 16, 4))
    return c or ""


def parse_amount(text: str) -> Optional[int]:
    """مبلغ تومان را از متن کاربر می‌خواند (ارقام فارسی، ویرگول و واژه‌ی «تومان» مجاز)؛ نامعتبر ← None."""
    t = _digits_en(normalize_text(text or ""))
    t = re.sub(r"[,٬،\s]", "", t)
    t = t.replace("تومان", "").replace("تومن", "")
    if not re.fullmatch(r"[0-9]{1,9}", t):
        return None
    v = int(t)
    return v if 0 < v <= MAX_AMOUNT else None


def _short_dt(s: str) -> str:
    s = (s or "").strip()
    if len(s) >= 16:
        return _fa(f"{to_jalali_str(s[:10])} {s[11:16]}")
    return _fa(s)


def _name_of(row) -> str:
    n = (row["first_name"] or "").strip() if row else ""
    u = (row["username"] or "").strip() if row else ""
    if n and u:
        return f"{n} (@{u})"
    return n or (f"@{u}" if u else str(row["user_id"] if row else ""))


# =========================
# تنظیمات
# =========================
def enabled() -> bool:
    return get_setting("wallet_enabled", "1") != "0"


def card_info():
    """(شماره کارت، نام صاحب کارت، از_تنظیمات_فروش؟) ؛ اگر برای کیف پول کارت جدا تنظیم نشده باشد، کارت فروش ربات استفاده می‌شود."""
    num = get_setting("wallet_card_number", "").strip()
    holder = get_setting("wallet_card_holder", "").strip()
    if num:
        return num, holder, False
    try:
        import bot_factory
        n2 = bot_factory.card_number()
        if n2:
            return n2, bot_factory.card_holder(), True
    except Exception:
        pass
    return "", holder, False


# =========================
# دیتابیس
# =========================
_TABLES = {
    "wallets": ["user_id", "balance", "username", "first_name", "updated_at"],
    "wallet_topups": ["id", "user_id", "username", "first_name", "amount", "approved_amount",
                      "receipt_file_id", "status", "created_at", "decided_at", "decided_by"],
    "wallet_tx": ["id", "user_id", "amount", "balance_after", "kind", "ref", "note", "created_at", "by_admin"],
}


def init_tables():
    db_exec("""
    CREATE TABLE IF NOT EXISTS wallets (
        user_id INTEGER PRIMARY KEY,
        balance INTEGER NOT NULL DEFAULT 0,
        username TEXT DEFAULT '',
        first_name TEXT DEFAULT '',
        updated_at TEXT DEFAULT ''
    )
    """)
    db_exec("""
    CREATE TABLE IF NOT EXISTS wallet_topups (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        username TEXT DEFAULT '',
        first_name TEXT DEFAULT '',
        amount INTEGER NOT NULL DEFAULT 0,
        approved_amount INTEGER DEFAULT NULL,
        receipt_file_id TEXT DEFAULT '',
        status TEXT DEFAULT 'pending',
        created_at TEXT DEFAULT '',
        decided_at TEXT DEFAULT '',
        decided_by INTEGER DEFAULT NULL
    )
    """)
    db_exec("""
    CREATE TABLE IF NOT EXISTS wallet_tx (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        amount INTEGER NOT NULL,
        balance_after INTEGER NOT NULL,
        kind TEXT DEFAULT '',
        ref TEXT DEFAULT '',
        note TEXT DEFAULT '',
        created_at TEXT DEFAULT '',
        by_admin INTEGER DEFAULT NULL
    )
    """)
    db_exec("CREATE INDEX IF NOT EXISTS idx_wallet_tx_user ON wallet_tx (user_id, id)")
    db_exec("CREATE INDEX IF NOT EXISTS idx_wallet_topups_status ON wallet_topups (status, user_id)")


def get_balance(uid: int) -> int:
    row = db_exec("SELECT balance FROM wallets WHERE user_id=?", (uid,), fetchone=True)
    return int(row["balance"]) if row else 0


def _apply_locked(cur, uid: int, delta: int, kind: str, ref: str, note: str, by,
                  username: str = "", first_name: str = "") -> int:
    """تغییر موجودی + ثبت تراکنش داخل یک تراکنش دیتابیس (قفل و commit با فراخواننده)."""
    cur.execute(
        "INSERT OR IGNORE INTO wallets (user_id, balance, username, first_name, updated_at) VALUES (?, 0, ?, ?, ?)",
        (uid, username or "", first_name or "", dt_str()),
    )
    row = cur.execute("SELECT balance FROM wallets WHERE user_id=?", (uid,)).fetchone()
    new = int(row["balance"]) + int(delta)
    if new < 0:
        raise ValueError("insufficient")
    if username or first_name:
        cur.execute("UPDATE wallets SET balance=?, updated_at=?, username=?, first_name=? WHERE user_id=?",
                    (new, dt_str(), username or "", first_name or "", uid))
    else:
        cur.execute("UPDATE wallets SET balance=?, updated_at=? WHERE user_id=?", (new, dt_str(), uid))
    cur.execute(
        "INSERT INTO wallet_tx (user_id, amount, balance_after, kind, ref, note, created_at, by_admin) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (uid, int(delta), new, kind, ref or "", note or "", dt_str(), by),
    )
    return new


def add_balance(uid: int, amount: int, kind: str = "admin_add", ref: str = "", note: str = "", by=None) -> int:
    """افزودن موجودی؛ موجودی جدید را برمی‌گرداند."""
    amount = int(amount)
    if amount <= 0:
        raise ValueError("amount must be positive")
    with db_lock:
        cur = bot_core.conn.cursor()
        try:
            new = _apply_locked(cur, uid, amount, kind, ref, note, by)
            bot_core.conn.commit()
            return new
        except Exception:
            bot_core.conn.rollback()
            raise


def deduct_balance(uid: int, amount: int, kind: str = "spend", ref: str = "", note: str = "", by=None) -> Optional[int]:
    """کسر موجودی؛ اگر موجودی کافی نباشد None (و هیچ تغییری) برمی‌گرداند."""
    amount = int(amount)
    if amount <= 0:
        raise ValueError("amount must be positive")
    with db_lock:
        cur = bot_core.conn.cursor()
        try:
            new = _apply_locked(cur, uid, -amount, kind, ref, note, by)
            bot_core.conn.commit()
            return new
        except ValueError as e:
            bot_core.conn.rollback()
            if str(e) == "insufficient":
                return None
            raise
        except Exception:
            bot_core.conn.rollback()
            raise


def _decide_topup(tid: int, approve: bool, admin_id: int, amount: Optional[int] = None):
    """
    تعیین تکلیف یک درخواست در انتظار (اتمیک؛ فقط یک‌بار).
    خروجی: (ok, new_balance_or_None, row)  — ok=False یعنی قبلاً تعیین تکلیف شده یا پیدا نشد.
    """
    with db_lock:
        cur = bot_core.conn.cursor()
        try:
            cur.execute(
                "UPDATE wallet_topups SET status=?, decided_at=?, decided_by=? WHERE id=? AND status='pending'",
                ("approved" if approve else "rejected", dt_str(), admin_id, tid),
            )
            if cur.rowcount != 1:
                bot_core.conn.rollback()
                return False, None, None
            row = cur.execute("SELECT * FROM wallet_topups WHERE id=?", (tid,)).fetchone()
            new_bal = None
            if approve:
                amt = int(amount or row["amount"])
                cur.execute("UPDATE wallet_topups SET approved_amount=? WHERE id=?", (amt, tid))
                new_bal = _apply_locked(cur, row["user_id"], amt, "topup", f"topup:{tid}", "", admin_id,
                                        row["username"], row["first_name"])
            bot_core.conn.commit()
            return True, new_bal, row
        except Exception:
            bot_core.conn.rollback()
            raise


def _get_topup(tid: int):
    return db_exec("SELECT * FROM wallet_topups WHERE id=?", (tid,), fetchone=True)


def _pending_count(uid: Optional[int] = None) -> int:
    if uid is None:
        return int(db_exec("SELECT COUNT(*) AS c FROM wallet_topups WHERE status='pending'", fetchone=True)["c"])
    return int(db_exec("SELECT COUNT(*) AS c FROM wallet_topups WHERE status='pending' AND user_id=?",
                       (uid,), fetchone=True)["c"])


# =========================
# پشتیبان‌گیری (اکسل)
# =========================
def add_sheets(wb):
    for name, headers in _TABLES.items():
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
    """بازیابی کیف‌پول‌ها. ادغامی: ردیف‌های موجود دست‌نخورده می‌مانند. کامل: جایگزین می‌شود."""
    restored = 0
    keycol = {"wallets": "user_id", "wallet_topups": "id", "wallet_tx": "id"}
    for name, headers in _TABLES.items():
        if name not in wb.sheetnames:
            continue
        ws = wb[name]
        hdr = [c.value for c in ws[1]]
        if not merge:
            db_exec(f"DELETE FROM {name}")
        cols = [h for h in hdr if h in headers]
        k = keycol[name]
        empty = _empty_text_cols(name)
        for row in ws.iter_rows(min_row=2, values_only=True):
            if not row or all(v is None for v in row):
                continue
            rec = dict(zip(hdr, row))
            if rec.get(k) is None:
                continue
            if merge and db_exec(f"SELECT 1 FROM {name} WHERE {k}=?", (rec[k],), fetchone=True):
                continue
            vals = tuple("" if rec.get(c) is None and c in empty else rec.get(c) for c in cols)
            db_exec(f"INSERT OR IGNORE INTO {name} ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", vals)
            restored += 1
    return restored


# =========================
# متن‌ها و کیبوردها
# =========================
def _coin_info(uid: int):
    """(موجودی سکه، تنظیمات ارزش)؛ اگر مرکز آزمون بالا نیامده باشد None."""
    try:
        import coins
        return (coins.balance(bot_core.conn, bot_core.db_lock, uid),
                coins.load(bot_core.conn, bot_core.db_lock))
    except Exception:
        return None


def _wallet_text(uid: int) -> str:
    bal = get_balance(uid)
    pend = _pending_count(uid)
    t = f"💰 <b>کیف پول تو</b>\n\n💵 موجودی: <b>{_money(bal)}</b> تومان"
    info = _coin_info(uid)
    if info:
        have, rates = info
        t += f"\n🪙 سکه: <b>{_money(have)}</b>"
        if have and rates.sell_price:
            t += f" (قابل تبدیل به {_money(have * rates.sell_price)} تومان)"
    try:
        ms = db_exec("SELECT COALESCE(SUM(amount),0) AS s FROM wallet_tx WHERE user_id=? AND kind='medal_sale'",
                     (uid,), fetchone=True)
        if ms and int(ms["s"]) > 0:
            t += (f"\n🏅 دریافتی از فروش مدال: <b>{_money(ms['s'])}</b> تومان "
                  "<i>(اعتبار غیرنقدی؛ فقط برای خرید/تمدید ربات)</i>")
    except Exception:
        pass
    if pend:
        t += f"\n⏳ درخواست واریز در انتظار تایید: <b>{_fa(pend)}</b>"
    return t


def _wallet_kb():
    kb = types.InlineKeyboardMarkup(row_width=1)
    kb.add(types.InlineKeyboardButton("➕ افزایش موجودی", callback_data="wl:add"))
    kb.row(types.InlineKeyboardButton("🪙 سکه‌ها و تبدیل", callback_data="cx:home"),
           types.InlineKeyboardButton("🧾 تراکنش‌های پول", callback_data="wl:tx"))
    return kb


def _tx_text(uid: int, title: str = "🧾 <b>آخرین تراکنش‌ها</b>", limit: int = 10) -> str:
    rows = db_exec("SELECT * FROM wallet_tx WHERE user_id=? ORDER BY id DESC LIMIT ?", (uid, limit), fetchall=True) or []
    if not rows:
        return f"{title}\n\nهنوز تراکنشی ثبت نشده."
    lines = [title, ""]
    for r in rows:
        sign = "+" if r["amount"] > 0 else "−"
        lines.append(f"{_KIND_LABEL.get(r['kind'], r['kind'])}: <b>{sign}{_money(abs(r['amount']))}</b> تومان\n"
                     f"   🕒 {_short_dt(r['created_at'])} · موجودی بعد: {_money(r['balance_after'])}")
    return "\n".join(lines)


def _admin_text() -> str:
    num, holder, from_sales = card_info()
    tot = db_exec("SELECT COUNT(*) AS c, COALESCE(SUM(balance),0) AS s FROM wallets WHERE balance>0", fetchone=True)
    note = " <i>(از تنظیمات فروش ربات)</i>" if from_sales else ""
    info = _coin_info(0)
    coin_line = f"\n• ارزش هر سکه: <b>{_money(info[1].value)}</b> تومان" if info else ""
    return (
        "💰 <b>مدیریت کیف پول</b>\n\n"
        f"• وضعیت: <b>{'فعال ✅' if enabled() else 'غیرفعال ⛔'}</b>\n"
        f"• شماره کارت: <code>{_esc(_fmt_card(num)) or '— تنظیم نشده —'}</code>{note}\n"
        f"• نام صاحب کارت: <b>{_esc(holder) or '— تنظیم نشده —'}</b>\n"
        f"• کیف‌پول‌های دارای موجودی: <b>{_fa(tot['c'])}</b>\n"
        f"• مجموع موجودی کاربران: <b>{_money(tot['s'])}</b> تومان\n"
        f"• درخواست در انتظار تایید: <b>{_fa(_pending_count())}</b>"
        + coin_line
    )


def _admin_kb():
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.row(types.InlineKeyboardButton("💳 شماره کارت", callback_data="wa:card"),
           types.InlineKeyboardButton("👤 نام صاحب کارت", callback_data="wa:holder"))
    kb.row(types.InlineKeyboardButton(f"🧾 در انتظار ({_fa(_pending_count())})", callback_data="wa:pend"),
           types.InlineKeyboardButton("📋 لیست کیف‌پول‌ها", callback_data="wa:list:0"))
    kb.add(types.InlineKeyboardButton("🔎 مدیریت موجودی یک کاربر", callback_data="wa:user"))
    kb.add(types.InlineKeyboardButton("🪙 سکه و ارزش آن", callback_data="cx:admin"))
    kb.add(types.InlineKeyboardButton("⛔ غیرفعال کردن کیف پول" if enabled() else "✅ فعال کردن کیف پول",
                                      callback_data="wa:toggle"))
    return kb


def _topup_caption(row, status_line: Optional[str] = None) -> str:
    uname = f" (@{_esc(row['username'])})" if row["username"] else ""
    t = (
        f"💰 <b>درخواست افزایش موجودی #{_fa(row['id'])}</b>\n\n"
        f"👤 کاربر: {user_link(row['user_id'], row['first_name'] or str(row['user_id']))}{uname}\n"
        f"🆔 <code>{row['user_id']}</code>\n"
        f"💵 مبلغ اعلام‌شده: <b>{_money(row['amount'])}</b> تومان\n"
        f"📊 موجودی فعلی کاربر: {_money(get_balance(row['user_id']))} تومان"
    )
    if status_line:
        return t + f"\n\n{status_line}"
    return t + "\n\nفیش را بررسی و تصمیم بگیر 👇"


def _topup_kb(tid: int):
    kb = types.InlineKeyboardMarkup()
    kb.row(types.InlineKeyboardButton("✅ تایید", callback_data=f"wt:ok:{tid}"),
           types.InlineKeyboardButton("❌ رد فیش", callback_data=f"wt:no:{tid}"))
    kb.row(types.InlineKeyboardButton("✏️ تایید با مبلغ دیگر", callback_data=f"wt:edit:{tid}"))
    return kb


def _find_user(q: str):
    """جستجوی کاربر با آیدی عددی یا یوزرنیم؛ (user_id, name) یا None."""
    q = _digits_en(normalize_text(q or "")).strip().lstrip("@")
    if not q:
        return None
    if q.isdecimal() and int(q) < 2 ** 63:
        uid = int(q)
        u = db_exec("SELECT * FROM users WHERE user_id=?", (uid,), fetchone=True)
        w = db_exec("SELECT * FROM wallets WHERE user_id=?", (uid,), fetchone=True)
        src = u or w
        if not src:
            return None
        return uid, _name_of(src)
    u = db_exec("SELECT * FROM users WHERE LOWER(username)=LOWER(?)", (q,), fetchone=True)
    if not u:
        u = db_exec("SELECT * FROM wallets WHERE LOWER(username)=LOWER(?)", (q,), fetchone=True)
    if not u:
        return None
    return int(u["user_id"]), _name_of(u)


def _user_admin_text(uid: int, name: str) -> str:
    info = _coin_info(uid)
    return (f"👤 <b>{_esc(name)}</b>\n🆔 <code>{uid}</code>\n\n"
            f"💵 موجودی کیف پول: <b>{_money(get_balance(uid))}</b> تومان"
            + (f"\n🪙 سکه: <b>{_money(info[0])}</b>" if info else ""))


def _user_admin_kb(uid: int):
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.row(types.InlineKeyboardButton("➕ افزایش", callback_data=f"wa:add:{uid}"),
           types.InlineKeyboardButton("➖ کاهش", callback_data=f"wa:sub:{uid}"))
    kb.add(types.InlineKeyboardButton("🧾 تراکنش‌های پول", callback_data=f"wa:tx:{uid}"))
    if _coin_info(uid):
        kb.row(types.InlineKeyboardButton("🪙 افزایش/کاهش سکه", callback_data=f"cx:adj:{uid}"),
               types.InlineKeyboardButton("🧾 تاریخچه‌ی سکه", callback_data=f"cx:uhist:{uid}"))
    return kb


def _send_topup_to_admin(admin_id: int, row, file_id: str) -> bool:
    cap, kb = _topup_caption(row), _topup_kb(row["id"])
    try:
        bot.send_photo(admin_id, file_id, caption=cap, reply_markup=kb)
        return True
    except Exception:
        try:
            bot.send_document(admin_id, file_id, caption=cap, reply_markup=kb)
            return True
        except Exception:
            return False


# =========================
# جریان کاربر
# =========================
def _begin_topup(chat_id: int, uid: int):
    if not enabled():
        bot.send_message(chat_id, "⛔ فعلاً افزایش موجودی کیف پول غیرفعال است. بعداً سر بزن.")
        return
    import bot_factory
    if not bot_factory.pay_visible("card"):
        bot.send_message(chat_id, "⛔ افزایش موجودی با کارت‌به‌کارت فعلاً در دسترس نیست.")
        return
    num, _, _ = card_info()
    if not num:
        bot.send_message(chat_id, "⚠️ هنوز شماره کارت واریز توسط ادمین تنظیم نشده. کمی بعد دوباره تلاش کن"
                         + (f" یا به {_esc(bot_core.SUPPORT_USERNAME)} پیام بده." if bot_core.SUPPORT_USERNAME else "."))
        return
    if _pending_count(uid) >= MAX_PENDING:
        bot.send_message(chat_id, f"⏳ تو همین حالا <b>{_fa(MAX_PENDING)}</b> درخواست در انتظار تایید داری. "
                                  "بعد از بررسی ادمین می‌توانی درخواست جدید بدهی.")
        return
    set_state(uid, "wallet_amount", {})
    bot.send_message(
        chat_id,
        "➕ <b>افزایش موجودی</b>\n\n"
        "مبلغی که می‌خواهی واریز کنی را به <b>تومان</b> بفرست (هر مقدار دلخواه).\n"
        "مثال: <code>150000</code>\n\n"
        "برای لغو: /cancel",
        reply_markup=types.ReplyKeyboardRemove(),
    )


def _handle_amount(message):
    uid, chat_id = message.from_user.id, message.chat.id
    amount = parse_amount(message.text or "")
    if amount is None:
        bot.send_message(chat_id, f"❌ یک عدد معتبر به تومان بفرست (حداکثر {_money(MAX_AMOUNT)}).\nمثال: <code>150000</code>\n\nبرای لغو: /cancel")
        return
    import bot_factory
    num, holder, _ = card_info()
    if not bot_factory.pay_visible("card"):
        clear_state(uid)
        bot.send_message(chat_id, "⛔ افزایش موجودی با کارت‌به‌کارت فعلاً در دسترس نیست.")
        return
    if not num:
        clear_state(uid)
        bot.send_message(chat_id, "⚠️ شماره کارت واریز تنظیم نشده؛ بعداً دوباره تلاش کن.")
        return
    set_state(uid, "wallet_receipt", {"amount": amount})
    bot.send_message(
        chat_id,
        f"💳 مبلغ <b>{_money(amount)} تومان</b> را کارت‌به‌کارت کن:\n\n"
        f"<code>{_esc(_fmt_card(num))}</code>\n"
        + (f"به نام: <b>{_esc(holder)}</b>\n" if holder else "")
        + "\n📸 بعد از واریز، <b>عکس فیش</b> را همین‌جا بفرست.\n"
          "بعد از تایید ادمین، مبلغ به کیف پولت اضافه می‌شود.\n\n"
          "برای لغو: /cancel",
    )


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
    amount = int((st.get("data") or {}).get("amount") or 0)
    if amount <= 0:
        clear_state(uid)
        bot.send_message(chat_id, "❌ مبلغ پیدا نشد؛ از «💰 کیف پول» دوباره شروع کن.")
        return
    if _pending_count(uid) >= MAX_PENDING:
        clear_state(uid)
        bot.send_message(chat_id, "⏳ تعداد درخواست‌های در انتظارِ تو به سقف رسیده؛ بعد از بررسی ادمین دوباره تلاش کن.")
        return
    u = message.from_user
    import bot_factory
    _ruid = bot_factory.receipt_message_unique_id(message)
    if not bot_factory.receipt_claim(_ruid, uid, "topup"):
        bot.send_message(chat_id, bot_factory._DUP_RECEIPT_MSG)
        return
    try:
        with db_lock:
            cur = bot_core.conn.cursor()
            cur.execute(
                "INSERT INTO wallet_topups (user_id, username, first_name, amount, receipt_file_id, status, created_at) "
                "VALUES (?, ?, ?, ?, ?, 'pending', ?)",
                (uid, u.username or "", u.first_name or "", amount, file_id, dt_str()),
            )
            bot_core.conn.commit()
            tid = cur.lastrowid
    except Exception:
        bot_factory.receipt_release(_ruid)
        raise
    clear_state(uid)
    bot.send_message(
        chat_id,
        f"✅ فیش دریافت شد. درخواست شماره <b>{_fa(tid)}</b> برای مبلغ <b>{_money(amount)} تومان</b> ثبت شد.\n\n"
        "⏳ بعد از بررسی و تایید ادمین، مبلغ به کیف پولت اضافه می‌شود و همین‌جا خبرت می‌کنم.",
        reply_markup=bot_core.main_menu_kb(uid),
    )
    row = _get_topup(tid)
    delivered = sum(1 for a in staff.recipients("wallet") if _send_topup_to_admin(a, row, file_id))
    if not delivered:
        print(f"⚠️ فیش کیف پول #{tid} به هیچ ادمینی نرسید")
        bot.send_message(chat_id, "⚠️ فیش ثبت شد ولی به ادمین‌ها نرسید؛ لطفاً شماره‌ی درخواست را به "
                         + (_esc(bot_core.SUPPORT_USERNAME) if bot_core.SUPPORT_USERNAME else "پشتیبانی") + " اطلاع بده.")


# =========================
# حالت‌های ادمین (ورودی متنی)
# =========================
def _handle_admin_state(message, st):
    uid, chat_id = message.from_user.id, message.chat.id
    if not is_admin(uid):
        clear_state(uid)
        return
    state = st["state"]
    data = st.get("data") or {}
    text = _digits_en(normalize_text(message.text or "")).strip()

    if state == "wallet_adm_card":
        d = re.sub(r"\D", "", text)
        if len(d) != 16:
            bot.send_message(chat_id, "❌ شماره کارت باید ۱۶ رقم باشد. دوباره بفرست.")
            return
        set_setting("wallet_card_number", d)
    elif state == "wallet_adm_holder":
        if not text:
            bot.send_message(chat_id, "❌ نام را بفرست.")
            return
        set_setting("wallet_card_holder", message.text.strip())
    elif state == "wallet_adm_user":
        found = _find_user(message.text or "")
        if not found:
            bot.send_message(chat_id, "❌ کاربری با این مشخصات پیدا نشد (باید قبلاً ربات را استارت کرده باشد).\n"
                                      "آیدی عددی یا @یوزرنیم دیگری بفرست یا /cancel بزن.")
            return
        clear_state(uid)
        fid, name = found
        bot.send_message(chat_id, _user_admin_text(fid, name), reply_markup=_user_admin_kb(fid))
        return
    elif state == "wallet_adm_adjust":
        amount = parse_amount(message.text or "")
        if amount is None:
            bot.send_message(chat_id, "❌ یک عدد معتبر (تومان) بفرست یا /cancel بزن.")
            return
        target, sign = int(data["uid"]), data["sign"]
        try:
            if sign == "add":
                new_bal = add_balance(target, amount, "admin_add", note="افزایش دستی توسط ادمین", by=uid)
            else:
                new_bal = deduct_balance(target, amount, "admin_sub", note="کسر دستی توسط ادمین", by=uid)
        except Exception as e:
            print(f"wallet adjust error: {e!r}")
            bot.send_message(chat_id, "❌ انجام نشد؛ دوباره تلاش کن.")
            return
        if new_bal is None:
            bot.send_message(chat_id, f"❌ موجودی کاربر ({_money(get_balance(target))} تومان) برای این کسر کافی نیست.\n"
                                      "مبلغ کمتری بفرست یا /cancel بزن.")
            return
        clear_state(uid)
        audit(uid, "wallet_admin_add" if sign == "add" else "wallet_admin_sub", target, f"amount={amount}")
        bot.send_message(chat_id, f"✅ انجام شد.\n\n{_user_admin_text(target, str(target))}", reply_markup=_user_admin_kb(target))
        try:
            bot.send_message(target, ("➕ <b>" + _money(amount) + " تومان</b> توسط ادمین به کیف پولت اضافه شد." if sign == "add"
                                      else "➖ <b>" + _money(amount) + " تومان</b> توسط ادمین از کیف پولت کم شد.")
                             + f"\n💵 موجودی: <b>{_money(new_bal)}</b> تومان")
        except Exception:
            pass
        return
    elif state == "wallet_adm_edit":
        amount = parse_amount(message.text or "")
        if amount is None:
            bot.send_message(chat_id, "❌ یک عدد معتبر (تومان) بفرست یا /cancel بزن.")
            return
        clear_state(uid)
        _finish_topup(uid, int(data["id"]), True, amount, data.get("chat"), data.get("mid"), message.from_user.first_name)
        return
    clear_state(uid)
    bot.send_message(chat_id, "✅ ذخیره شد.\n\n" + _admin_text(), reply_markup=_admin_kb())


def _finish_topup(admin_id: int, tid: int, approve: bool, amount: Optional[int], chat_id, msg_id, who):
    """تعیین تکلیف درخواست، ویرایش پیام ادمین و خبر دادن به کاربر. خروجی: متن کوتاه برای ادمین."""
    ok, new_bal, row = _decide_topup(tid, approve, admin_id, amount)
    if not ok:
        bot.send_message(admin_id, "این درخواست قبلاً تعیین تکلیف شده یا پیدا نشد.")
        return
    who = _esc(who or admin_id)
    if approve:
        amt = int(amount or row["amount"])
        audit(admin_id, "wallet_topup_approve", row["user_id"], f"topup={tid} amount={amt}")
        status = f"✅ <b>تایید شد</b> — {_money(amt)} تومان به کیف پول اضافه شد — {who}"
        diff = f"\n(مبلغ اعلام‌شده‌ی تو {_money(row['amount'])} تومان بود.)" if amt != row["amount"] else ""
        user_msg = (f"✅ <b>{_money(amt)} تومان</b> به کیف پولت اضافه شد.{diff}\n"
                    f"💵 موجودی فعلی: <b>{_money(new_bal)}</b> تومان")
    else:
        audit(admin_id, "wallet_topup_reject", row["user_id"], f"topup={tid}")
        status = f"❌ <b>رد شد</b> — {who}"
        user_msg = (f"❌ فیش درخواست شماره <b>{_fa(tid)}</b> ({_money(row['amount'])} تومان) تایید نشد.\n"
                    "اگر فکر می‌کنی اشتباه شده"
                    + (f" به {_esc(bot_core.SUPPORT_USERNAME)} پیام بده یا" if bot_core.SUPPORT_USERNAME else "")
                    + " دوباره از «💰 کیف پول» درخواست بده.")
    if chat_id and msg_id:
        try:
            bot.edit_message_caption(_topup_caption(row, status), chat_id, msg_id, reply_markup=None, parse_mode="HTML")
        except Exception:
            try:
                bot.edit_message_reply_markup(chat_id, msg_id, reply_markup=None)
            except Exception:
                pass
    else:
        bot.send_message(admin_id, status)
    try:
        bot.send_message(row["user_id"], user_msg)
    except Exception:
        pass


# =========================
# ثبت هندلرها
# =========================
def register_wallet_handlers(bot_instance):
    def _private(m):
        return getattr(m.chat, "type", "") == "private"

    def _show_wallet(chat_id, uid):
        bot_instance.send_message(chat_id, _wallet_text(uid), reply_markup=_wallet_kb())

    def _err(chat_id, e):
        print(f"wallet error: {e!r}")
        try:
            bot_instance.send_message(chat_id, "❌ مشکلی پیش آمد. لطفاً دوباره تلاش کن.")
        except Exception:
            pass

    @bot_instance.message_handler(commands=["wallet"], chat_types=["private"])
    def cmd_wallet(message):
        try:
            st = get_state(message.from_user.id)
            if st and st["state"].startswith("wallet_"):
                clear_state(message.from_user.id)
            _show_wallet(message.chat.id, message.from_user.id)
        except Exception as e:
            _err(message.chat.id, e)

    def _mine_text(m):
        try:
            if not _private(m) or not m.from_user:
                return False
            t = normalize_text(m.text or "")
            if t in (_WALLET_BTN, _ADM_WALLET_BTN):
                return True
            st = get_state(m.from_user.id)
            if not (st and st["state"].startswith("wallet_")):
                return False
            if t.startswith("/") and t.split()[0].split("@")[0] != "/cancel":
                clear_state(m.from_user.id)     # بقیه‌ی دستورها نباید در مرحله گیر کنند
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
            if state.startswith("wallet_") and text.split()[0].split("@")[0] in ("/cancel", "↩️ انصراف"):
                clear_state(uid)
                bot_instance.send_message(chat_id, "✅ لغو شد.", reply_markup=bot_core.main_menu_kb(uid))
                return
            if state == "wallet_amount":
                _handle_amount(message); return
            if state == "wallet_receipt":
                bot_instance.send_message(chat_id, "📸 لطفاً <b>عکس فیش</b> را بفرست.\nبرای لغو: /cancel"); return
            if state.startswith("wallet_adm_"):
                _handle_admin_state(message, st); return
            if text == _WALLET_BTN:
                _show_wallet(chat_id, uid); return
            if text == _ADM_WALLET_BTN and is_admin(uid):
                bot_instance.send_message(chat_id, _admin_text(), reply_markup=_admin_kb()); return
        except Exception as e:
            _err(message.chat.id, e)

    def _mine_media(m):
        try:
            if not _private(m) or not m.from_user:
                return False
            st = get_state(m.from_user.id)
            return bool(st and st["state"] == "wallet_receipt")
        except Exception:
            return False

    @bot_instance.message_handler(content_types=["photo", "document"], func=_mine_media)
    def on_media(message):
        try:
            _handle_receipt(message, get_state(message.from_user.id))
        except Exception as e:
            _err(message.chat.id, e)

    # ---- دکمه‌های شیشه‌ای کاربر
    @bot_instance.callback_query_handler(func=lambda c: (c.data or "").startswith("wl:"))
    def cb_user(call):
        try:
            act = call.data.split(":")[1]
            uid, chat_id = call.from_user.id, call.message.chat.id
            bot_instance.answer_callback_query(call.id)
            if act == "home":
                _show_wallet(chat_id, uid)
            elif act == "add":
                _begin_topup(chat_id, uid)
            elif act == "tx":
                bot_instance.send_message(chat_id, _tx_text(uid))
        except Exception as e:
            _err(call.message.chat.id, e)

    # ---- تایید / رد فیش توسط ادمین
    @bot_instance.callback_query_handler(func=lambda c: (c.data or "").startswith("wt:"))
    def cb_topup(call):
        try:
            admin_id = call.from_user.id
            if not is_admin(admin_id):
                bot_instance.answer_callback_query(call.id, "⛔ فقط ادمین‌ها", show_alert=True); return
            _, act, tid = call.data.split(":")
            tid = int(tid)
            row = _get_topup(tid)
            if not row:
                bot_instance.answer_callback_query(call.id, "درخواست پیدا نشد.", show_alert=True); return
            if row["status"] != "pending":
                bot_instance.answer_callback_query(call.id, "این درخواست قبلاً تعیین تکلیف شده.", show_alert=True); return
            if act == "edit":
                set_state(admin_id, "wallet_adm_edit", {"id": tid, "chat": call.message.chat.id, "mid": call.message.message_id})
                bot_instance.answer_callback_query(call.id)
                bot_instance.send_message(
                    admin_id,
                    f"✏️ مبلغ واقعیِ فیش درخواست <b>#{_fa(tid)}</b> را به تومان بفرست.\n"
                    f"(کاربر <b>{_money(row['amount'])}</b> تومان اعلام کرده بود.)\n\n"
                    "همان مبلغ به کیف پول کاربر اضافه می‌شود. برای لغو: /cancel")
                return
            if act not in ("ok", "no"):
                bot_instance.answer_callback_query(call.id); return
            bot_instance.answer_callback_query(call.id, "✅ انجام شد." if act == "ok" else "رد شد.")
            _finish_topup(admin_id, tid, act == "ok", None, call.message.chat.id, call.message.message_id,
                          call.from_user.first_name)
        except Exception as e:
            _err(call.message.chat.id, e)

    # ---- پنل ادمین
    @bot_instance.callback_query_handler(func=lambda c: (c.data or "").startswith("wa:"))
    def cb_admin(call):
        try:
            uid, chat_id = call.from_user.id, call.message.chat.id
            if not is_admin(uid):
                bot_instance.answer_callback_query(call.id, "⛔ فقط ادمین‌ها", show_alert=True); return
            parts = call.data.split(":")
            act = parts[1]
            if act == "home":
                bot_instance.answer_callback_query(call.id)
                bot_instance.send_message(chat_id, _admin_text(), reply_markup=_admin_kb())
            elif act == "toggle":
                bot_instance.answer_callback_query(call.id)
                set_setting("wallet_enabled", "0" if enabled() else "1")
                bot_instance.edit_message_text(_admin_text(), chat_id, call.message.message_id, reply_markup=_admin_kb())
            elif act in ("card", "holder"):
                bot_instance.answer_callback_query(call.id)
                set_state(uid, f"wallet_adm_{act}", {})
                bot_instance.send_message(chat_id, ("💳 شماره کارت ۱۶ رقمی را بفرست." if act == "card"
                                                    else "👤 نام صاحب کارت را بفرست.") + "\n\nبرای لغو: /cancel")
            elif act == "user":
                bot_instance.answer_callback_query(call.id)
                set_state(uid, "wallet_adm_user", {})
                bot_instance.send_message(chat_id, "🔎 آیدی عددی یا @یوزرنیم کاربر را بفرست.\n\nبرای لغو: /cancel")
            elif act in ("add", "sub"):
                target = int(parts[2])
                bot_instance.answer_callback_query(call.id)
                set_state(uid, "wallet_adm_adjust", {"uid": target, "sign": act})
                bot_instance.send_message(
                    chat_id,
                    f"{'➕ مبلغ افزایش' if act == 'add' else '➖ مبلغ کاهش'} (تومان) برای کاربر <code>{target}</code> را بفرست.\n"
                    f"موجودی فعلی: {_money(get_balance(target))} تومان\n\nبرای لغو: /cancel")
            elif act == "tx":
                bot_instance.answer_callback_query(call.id)
                target = int(parts[2])
                bot_instance.send_message(chat_id, _tx_text(target, f"🧾 <b>تراکنش‌های کاربر {target}</b>", 15))
            elif act == "pend":
                rows = db_exec("SELECT * FROM wallet_topups WHERE status='pending' ORDER BY id LIMIT 20", fetchall=True) or []
                if not rows:
                    bot_instance.answer_callback_query(call.id, "درخواستی در انتظار نیست ✅", show_alert=True); return
                bot_instance.answer_callback_query(call.id)
                kb = types.InlineKeyboardMarkup(row_width=1)
                for r in rows:
                    kb.add(types.InlineKeyboardButton(
                        f"#{_fa(r['id'])} · {r['first_name'] or r['user_id']} · {_money(r['amount'])}",
                        callback_data=f"wa:show:{r['id']}"))
                bot_instance.send_message(chat_id, "🧾 <b>درخواست‌های در انتظار</b>\nروی هرکدام بزن تا فیش و دکمه‌هایش دوباره بیاید:", reply_markup=kb)
            elif act == "show":
                row = _get_topup(int(parts[2]))
                if not row or row["status"] != "pending":
                    bot_instance.answer_callback_query(call.id, "این درخواست دیگر در انتظار نیست.", show_alert=True); return
                bot_instance.answer_callback_query(call.id)
                if not _send_topup_to_admin(uid, row, row["receipt_file_id"]):
                    bot_instance.send_message(chat_id, "❌ ارسال فیش ممکن نشد.")
            elif act == "list":
                page = max(0, int(parts[2]))
                total = int(db_exec("SELECT COUNT(*) AS c FROM wallets WHERE balance>0", fetchone=True)["c"])
                rows = db_exec("SELECT * FROM wallets WHERE balance>0 ORDER BY balance DESC, user_id LIMIT ? OFFSET ?",
                               (PAGE_SIZE, page * PAGE_SIZE), fetchall=True) or []
                bot_instance.answer_callback_query(call.id)
                if not rows:
                    bot_instance.send_message(chat_id, "هنوز کیف‌پولی با موجودی وجود ندارد."); return
                lines = [f"📋 <b>کیف‌پول‌ها</b> ({_fa(total)} مورد)\n"]
                for i, r in enumerate(rows, start=page * PAGE_SIZE + 1):
                    lines.append(f"{_fa(i)}. {_esc(_name_of(r))} · <code>{r['user_id']}</code> — <b>{_money(r['balance'])}</b>")
                kb = types.InlineKeyboardMarkup()
                nav = []
                if page > 0:
                    nav.append(types.InlineKeyboardButton("◀️ قبلی", callback_data=f"wa:list:{page - 1}"))
                if (page + 1) * PAGE_SIZE < total:
                    nav.append(types.InlineKeyboardButton("بعدی ▶️", callback_data=f"wa:list:{page + 1}"))
                if nav:
                    kb.row(*nav)
                text = "\n".join(lines)
                if (call.message.text or "").startswith("📋"):   # ورق‌زدن: همان پیام ویرایش شود
                    try:
                        bot_instance.edit_message_text(text, chat_id, call.message.message_id, reply_markup=kb); return
                    except Exception:
                        pass
                bot_instance.send_message(chat_id, text, reply_markup=kb)
            else:
                bot_instance.answer_callback_query(call.id)
        except Exception as e:
            _err(call.message.chat.id, e)
