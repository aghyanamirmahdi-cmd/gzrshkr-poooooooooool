# -*- coding: utf-8 -*-
"""احراز هویت و بازبینی دوره‌ای فروشنده‌های ربات فروشگاهی (فقط در ربات مادر)."""
import html
import hashlib
import io
import os
import re
import sqlite3
import time
from datetime import datetime, timedelta

from telebot import types

import bot_factory as factory
import suspicious
import token_crypto as tc
import staff
from bot_core import (ADMIN_IDS, is_admin, ADMIN_BUTTONS, db_exec, get_setting, set_setting,
                      set_state, get_state, clear_state)

GRACE_DAYS = 7      # مهلت فروشگاه‌های قبلی و احراز دوباره
REVIEW_DAYS = 90    # فاصله‌ی بازبینی دوره‌ای
FMT = "%Y-%m-%d %H:%M:%S"
COLS = ["user_id", "username", "full_name", "national_id", "phone", "doc_file_id", "status",
        "reason", "submitted_at", "decided_at", "deadline", "next_review_at"]
LABEL = {"none": "⚪️ احراز نشده", "pending": "🟡 منتظر بررسی", "approved": "🟢 تأیید شده",
         "rejected": "🔴 رد شده", "suspended": "⛔ مسدود", "recheck": "🟠 احراز دوباره"}
_bot = None
# شدت هر دسته: ۳ خطرناک، ۲ ممنوع، ۱ بقیه (حق نشر، تقلبی و …)
SEVERITY = {"سلاح و مهمات": 3, "مواد مخدر": 3, "داروی غیرمجاز": 3, "مدارک جعلی": 3, "جاسوسی و هک": 3,
            "حیات وحش": 3, "مشروبات الکلی": 2, "قمار و شرط‌بندی": 2, "محتوای بزرگسال": 2,
            "اطلاعات شخصی": 2, "واژه‌های تو": 2}


def _now():
    return datetime.now()


def _s(dt):
    return dt.strftime(FMT)


def _dt(text):
    try:
        return datetime.strptime(str(text), FMT)
    except ValueError:
        return None


def _e(value):
    return html.escape(str(value or ""))


EXTRA = {"seller_warnings": ["user_id", "text", "created_at"],
         "abuse_reports": ["shop_id", "user_id", "text", "created_at"],
         "kyc_demand": ["user_id", "created_at"],
         "terms_accept": ["user_id", "version", "accepted_at"],
         "product_flags": ["shop_id", "product_id", "digest", "title", "words", "status"]}
_last_poll = 0.0


def _custom_words():
    return [w.strip() for w in re.split(r"[,،\n]", get_setting("kyc_words", "")) if len(w.strip()) >= 2]


def scan_products():
    """کالاهای تازه یا ویرایش‌شده‌ی مشکوک را ثبت و به مدیر خبر می‌دهد (هر متن فقط یک بار)."""
    total, extra = 0, _custom_words()
    for ch in _all_shops():
        sid, new = str(ch["id"]), []
        products = _query_shop(ch, "SELECT id,title,description FROM products WHERE active=1")
        if products is None:   # دیتابیس در دسترس نیست؛ به هشدارهای قبلی دست نزن
            continue
        variants = {}
        for pid, name in _query_shop(ch, "SELECT product_id,title FROM variants WHERE active=1 ORDER BY id") or []:
            variants.setdefault(pid, []).append(str(name))
        current = set()
        for pid, title, desc in products:
            desc = " ".join([str(desc or "")] + variants.get(pid, []))
            digest = hashlib.sha256(f"{title}\n{desc}".encode()).hexdigest()[:20]
            hits = suspicious.detect(title, desc, extra)
            if not hits:
                continue
            current.add((str(pid), digest))
            old = db_exec("SELECT status FROM product_flags WHERE shop_id=? AND product_id=? AND digest=?",
                          (sid, str(pid), digest), fetchone=True)
            if old and old["status"] not in ("gone", "removed"):
                continue
            hits.sort(key=lambda h: -SEVERITY.get(h[0], 1))
            words = "، ".join(f"{word} ({cat})" for cat, word in hits[:4])
            note = ""
            if old:          # کالای حذف‌شده یا پنهان‌شده دوباره فعال شده
                db_exec("UPDATE product_flags SET status='open', words=? WHERE shop_id=? AND product_id=? AND digest=?",
                        (words, sid, str(pid), digest))
                note = "\n  ♻️ دوباره فعال شده"
            else:
                db_exec("INSERT INTO product_flags VALUES (?,?,?,?,?,?)",
                        (sid, str(pid), digest, str(title)[:80], words, "open"))
            level = _level(words)
            new.append((level, f"{_icon(level)} {_e(str(title)[:80])}\n  🔎 {_e(words)}{note}"))
        for r in db_exec("SELECT product_id,digest FROM product_flags WHERE shop_id=? AND status='open'",
                         (sid,), fetchall=True) or []:
            if (r["product_id"], r["digest"]) not in current:
                db_exec("UPDATE product_flags SET status='gone' WHERE shop_id=? AND product_id=? AND digest=?",
                        (sid, r["product_id"], r["digest"]))
        if new:
            total += len(new)
            new = [line for _, line in sorted(new, key=lambda x: -x[0])]
            more = f"\n… و {len(new) - 8} مورد دیگر" if len(new) > 8 else ""
            for a in ADMIN_IDS:
                _tell(a, f"🚨 کالای مشکوک در @{_e(ch['bot_username'])}\n" + "\n".join(new[:8]) + more,
                      reply_markup=_kb([("بررسی فروشنده", f"kv:view:{ch['owner_id']}")],
                                       [("🚨 همه‌ی موارد باز", "kv:flags")]))
    return total


def _level(words):
    return max([v for cat, v in SEVERITY.items() if f"({cat})" in str(words)] or [1])


def _icon(level):
    return {3: "🔴", 2: "🟠"}.get(level, "🟡")


def flag_risk(row, ch):
    """امتیاز خطر: شدت دسته + سابقه‌ی فروشنده (اخطار، گزارش خریدار، کالای حذف‌شده)."""
    reports = db_exec("SELECT COUNT(DISTINCT user_id) AS c FROM abuse_reports WHERE shop_id=?",
                      (row["shop_id"],), fetchone=True)["c"]
    removed = db_exec("SELECT COUNT(DISTINCT product_id) AS c FROM product_flags WHERE shop_id=? AND status='removed'",
                      (row["shop_id"],), fetchone=True)["c"]
    warned = len(warnings(ch["owner_id"]))
    level = _level(row["words"])
    score = level * 10 + min(reports, 3) * 3 + min(warned, 3) * 2 + min(removed, 3) * 3
    history = [f"{label}: {n}" for label, n in (("خریدار شاکی", reports), ("اخطار", warned), ("حذف قبلی", removed)) if n]
    return score, level, " · ".join(history)


def open_flags(limit=8):
    """موارد باز، پرخطرترین اول. هر کالا فقط یک بار."""
    shops = {str(ch["id"]): ch for ch in _all_shops()}
    unique = {(r["shop_id"], r["product_id"]): r for r in
              db_exec("SELECT * FROM product_flags WHERE status='open'", fetchall=True) or []
              if r["shop_id"] in shops}
    ranked = sorted(((flag_risk(r, shops[r["shop_id"]]), r, shops[r["shop_id"]]) for r in unique.values()),
                    key=lambda x: -x[0][0])
    return ranked[:limit], len(ranked)


def remove_product(shop_id, product_id):
    """کالا را در فروشگاه مخفی می‌کند و برای فروشنده اخطار ثبت می‌کند. خروجی: متن نتیجه."""
    ch = next((c for c in _all_shops() if str(c["id"]) == str(shop_id)), None)
    flag = db_exec("SELECT title,words FROM product_flags WHERE shop_id=? AND product_id=? AND status='open'",
                   (str(shop_id), str(product_id)), fetchone=True)
    if not ch or not flag:
        return "این مورد دیگر باز نیست."
    path = os.path.join(factory.CHILD_ROOT, str(ch["id"]), factory.PRODUCTS["shop"]["db_name"])
    try:
        con = sqlite3.connect(f"file:{path}?mode=rw", uri=True, timeout=10)
        try:
            with con:
                done = con.execute("UPDATE products SET active=0, updated_at=CURRENT_TIMESTAMP WHERE id=?",
                                   (int(product_id),)).rowcount
        finally:
            con.close()
    except sqlite3.Error:
        return "❌ دیتابیس فروشگاه در دسترس نیست؛ دوباره امتحان کن."
    if not done:
        return "کالا در فروشگاه پیدا نشد."
    db_exec("UPDATE product_flags SET status='removed' WHERE shop_id=? AND product_id=? AND status='open'",
            (str(shop_id), str(product_id)))
    reason = f"کالای «{flag['title']}» به دلیل مغایرت با قوانین از فروشگاه برداشته شد."
    db_exec("INSERT INTO seller_warnings VALUES (?,?,?)", (str(ch["owner_id"]), reason[:300], _s(_now())))
    count = len(warnings(ch["owner_id"]))
    _tell(ch["owner_id"], f"⚠️ اخطار شماره {count} از مدیر پلتفرم:\n{_e(reason)}")
    return (f"✅ کالا مخفی شد و اخطار {count} برای فروشنده ثبت شد."
            + ("\nسه اخطار یا بیشتر دارد؛ می‌توانی مسدودش کنی." if count >= 3 else ""))


def collect_reports():
    """گزارش‌های تازه‌ی خریدارها را از دیتابیس فروشگاه‌ها برمی‌دارد و به مدیر خبر می‌دهد."""
    for ch in _all_shops():
        for uid, text, ts in _query_shop(ch, "SELECT user_id,text,created_at FROM abuse_reports ORDER BY id") or []:
            key = (str(ch["id"]), str(uid), str(ts))
            if db_exec("SELECT 1 FROM abuse_reports WHERE shop_id=? AND user_id=? AND created_at=?", key, fetchone=True):
                continue
            db_exec("INSERT INTO abuse_reports (shop_id,user_id,text,created_at) VALUES (?,?,?,?)",
                    (key[0], key[1], text, key[2]))
            for a in ADMIN_IDS:
                _tell(a, f"🚩 گزارش تخلف از @{_e(ch['bot_username'])}\nخریدار: <code>{uid}</code>\n\n{_e(text)}",
                      reply_markup=_kb([("بررسی فروشنده", f"kv:view:{ch['owner_id']}")]))


def warnings(uid):
    return db_exec("SELECT text,created_at FROM seller_warnings WHERE user_id=? ORDER BY created_at",
                   (str(uid),), fetchall=True) or []


def recent_reports(limit=10):
    return db_exec("SELECT shop_id,text FROM abuse_reports ORDER BY CAST(created_at AS REAL) DESC LIMIT ?",
                   (limit,), fetchall=True) or []


def init_tables():
    for name, cols in EXTRA.items():
        db_exec(f"CREATE TABLE IF NOT EXISTS {name} ({', '.join(c + ' TEXT' for c in cols)})")
    db_exec("CREATE TABLE IF NOT EXISTS seller_kyc (user_id INTEGER PRIMARY KEY, "
            + ", ".join(f"{c} TEXT DEFAULT ''" for c in COLS[1:]) + ")")


def banned_twins(uid, national_id):
    """حساب‌های مسدودِ دیگری که همین کد ملی را دارند."""
    twins = []
    for r in db_exec("SELECT user_id,national_id FROM seller_kyc WHERE status='suspended'", fetchall=True) or []:
        try:
            if int(r["user_id"]) != int(uid) and tc.dec(r["national_id"] or "") == national_id:
                twins.append(int(r["user_id"]))
        except tc.TokenCryptoError:
            continue
    return twins


def seller(uid):
    row = db_exec("SELECT * FROM seller_kyc WHERE user_id=?", (int(uid),), fetchone=True)
    return dict(row) if row else {"user_id": int(uid), "status": "none"}


def _update(uid, **values):
    db_exec("INSERT OR IGNORE INTO seller_kyc (user_id,status) VALUES (?, 'none')", (int(uid),))
    sets = ",".join(f"{k}=?" for k in values)
    db_exec(f"UPDATE seller_kyc SET {sets} WHERE user_id=?", (*values.values(), int(uid)))


def enforced_since():
    return _dt(get_setting("kyc_enforced_at", ""))


def blocked(child) -> bool:
    """آیا این ربات باید خاموش بماند؟ مسدودی همیشه اعمال می‌شود، الزام احراز فقط وقتی روشن باشد."""
    if factory._row_product(child) != "shop":
        return False
    s = seller(child["owner_id"])
    if s["status"] == "suspended":
        return True
    since = enforced_since()
    if not since or s["status"] == "approved":
        return False
    deadline = _dt(s.get("deadline"))
    if deadline and _now() < deadline:
        return False
    created = _dt(child["created_at"])
    if created and created < since and _now() < since + timedelta(days=GRACE_DAYS):
        return False
    return True


def valid_national_id(code):
    if not re.fullmatch(r"\d{10}", code) or len(set(code)) == 1:
        return False
    r = sum(int(code[i]) * (10 - i) for i in range(9)) % 11
    return int(code[9]) == (r if r < 2 else 11 - r)


def _tell(uid, text, **kw):
    try:
        _bot.send_message(uid, text, parse_mode="HTML", **kw)
    except Exception:
        pass


def required(uid) -> bool:
    """مالک احراز این فروشنده را خواسته و هنوز تأیید نشده است."""
    return bool(db_exec("SELECT 1 FROM kyc_demand WHERE user_id=?", (str(uid),), fetchone=True)) \
        and seller(uid)["status"] != "approved"


def sync_demands(owner=None):
    """وضعیت درخواست احراز را در دیتابیس فروشگاه‌ها می‌نویسد؛ خود ربات فروشنده مدیریت را قفل می‌کند."""
    for ch in _all_shops():
        if owner is not None and int(ch["owner_id"]) != int(owner):
            continue
        path = os.path.join(factory.CHILD_ROOT, str(ch["id"]), factory.PRODUCTS["shop"]["db_name"])
        try:
            con = sqlite3.connect(f"file:{path}?mode=rw", uri=True, timeout=5)
            try:
                with con:
                    con.execute("INSERT INTO settings(key,value) VALUES('kyc_required',?) "
                                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                                ("1" if required(ch["owner_id"]) else "0",))
            finally:
                con.close()
        except sqlite3.Error:
            pass      # دیتابیس هنوز ساخته نشده؛ دور بعدی دوباره تلاش می‌شود


def demand(uid):
    s = seller(uid)
    if s["status"] == "suspended" or db_exec("SELECT 1 FROM kyc_demand WHERE user_id=?", (str(uid),), fetchone=True):
        return False
    db_exec("INSERT INTO kyc_demand VALUES (?,?)", (str(uid), _s(_now())))
    if s["status"] == "approved":      # احراز دوباره
        _update(uid, status="recheck", deadline=_s(_now() + timedelta(days=GRACE_DAYS)))
    sync_demands(uid)
    for ch in _shops(uid):      # سفارش‌های باز برای پیگیری مالک، تا حق خریدار گم نشود
        rows = _query_shop(ch, "SELECT id,user_id,total,payment_status FROM orders "
                               "WHERE status NOT IN ('delivered','cancelled') AND payment_status IN "
                               "('approved','pending_review') ORDER BY id DESC") or []
        if rows:
            lines = "\n".join(f"• #{i} · خریدار <code>{u}</code> · {t:,} تومان · "
                              + ("پرداخت تأییدشده" if st == "approved" else "فیش منتظر بررسی") for i, u, t, st in rows[:30])
            for a in ADMIN_IDS:
                _tell(a, f"📦 سفارش‌های پولیِ تحویل‌نشده‌ی @{_e(ch['bot_username'])}: {len(rows)}\n{lines}")
    _tell(uid, "🛡 مالک پلتفرم گفته برای ادامه‌ی کار، احراز هویت از سمت فروشگاه شما لازم است.\n"
               "تا تأیید، فروش بسته است و فقط می‌توانی سفارش‌های قبلی را تحویل دهی. همین‌جا /verify را بزن.")
    return True


def cancel_demand(uid):
    db_exec("DELETE FROM kyc_demand WHERE user_id=?", (str(uid),))
    if seller(uid)["status"] == "recheck":
        _update(uid, status="approved", deadline="")
    sync_demands(uid)


REPORT_DAYS = 7


def shop_report(ch) -> str:
    row = _query_shop(ch, "SELECT (SELECT COUNT(*) FROM products WHERE active=1),"
                          "(SELECT COUNT(*) FROM orders WHERE created_at>=datetime('now','-7 days')),"
                          "(SELECT COALESCE(SUM(total),0) FROM orders WHERE payment_status='approved' "
                          "AND status!='cancelled' AND created_at>=datetime('now','-7 days')),"
                          "(SELECT COUNT(*) FROM orders WHERE status='cancelled' AND created_at>=datetime('now','-7 days')),"
                          "(SELECT COUNT(*) FROM orders WHERE payment_status='pending_review'),"
                          "(SELECT COUNT(*) FROM reviews WHERE rating<=2)")
    head = (f"📋 <b>گزارش هفتگی @{_e(ch['bot_username'])}</b>\nفروشنده: <code>{ch['owner_id']}</code> · "
            f"{LABEL[seller(ch['owner_id'])['status']]} · ربات: {_e(ch['status'])}")
    if not row:
        return head + "\nآمار فروشگاه در دسترس نیست."
    active, orders, sales, cancelled, waiting, bad = row[0]
    reports = db_exec("SELECT COUNT(*) AS c FROM abuse_reports WHERE shop_id=?", (str(ch["id"]),), fetchone=True)["c"]
    flags = db_exec("SELECT COUNT(DISTINCT product_id) AS c FROM product_flags WHERE shop_id=? AND status='open'",
                    (str(ch["id"]),), fetchone=True)["c"]
    new = _query_shop(ch, "SELECT title FROM products WHERE created_at>=datetime('now','-7 days') "
                          "ORDER BY id DESC LIMIT 8") or []
    return (f"{head}\nکالای فعال: {active}\nسفارش ۷ روز: {orders} · فروش تأییدشده: {sales:,} تومان · لغو: {cancelled}\n"
            f"فیش منتظر: {waiting} · امتیاز ۱ و ۲: {bad}\n"
            f"🚩 گزارش تخلف: {reports} · 🚨 کالای مشکوک باز: {flags} · ⚠️ اخطار: {len(warnings(ch['owner_id']))}"
            + ("\n🆕 کالاهای تازه: " + _e("، ".join(str(t[0])[:30] for t in new)) if new else ""))


def send_shop_reports():
    for ch in _all_shops():
        for a in ADMIN_IDS:
            _tell(a, shop_report(ch), reply_markup=_kb([("بررسی فروشنده", f"kv:view:{ch['owner_id']}"),
                                                        ("🪪 بخواه احراز کند", f"kv:demand:{ch['owner_id']}")]))
        time.sleep(0.05)


def _apply(uid):
    """بعد از تغییر وضعیت، ربات‌های فروشنده فوراً خاموش یا روشن شوند."""
    if seller(uid)["status"] == "approved":
        db_exec("DELETE FROM kyc_demand WHERE user_id=?", (str(uid),))
    sync_demands(uid)
    for ch in db_exec("SELECT * FROM child_bots WHERE owner_id=? AND status='active'", (int(uid),), fetchall=True) or []:
        if blocked(ch):
            factory._stop(int(ch["id"]))
        else:
            factory._reset_backoff(int(ch["id"]))
            factory._spawn(ch)


def _shops(uid):
    return db_exec("SELECT * FROM child_bots WHERE owner_id=? AND product='shop'", (int(uid),), fetchall=True) or []


def _query_shop(ch, sql):
    path = os.path.join(factory.CHILD_ROOT, str(ch["id"]), factory.PRODUCTS["shop"]["db_name"])
    try:
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=2)
        try:
            return con.execute(sql).fetchall()
        finally:
            con.close()
    except sqlite3.Error:
        return None


def shop_summary(uid):
    lines = []
    for ch in _shops(uid):
        row = _query_shop(ch, "SELECT (SELECT COUNT(*) FROM products WHERE active=1),(SELECT COUNT(*) FROM orders),"
                              "(SELECT COUNT(*) FROM orders WHERE status='cancelled'),"
                              "(SELECT COUNT(*) FROM orders WHERE payment_status='pending_review'),"
                              "(SELECT COUNT(*) FROM reviews WHERE rating<=2)")
        lines.append(f"\n🛍 @{_e(ch['bot_username'])} ({_e(ch['status'])})")
        lines.append("آمار در دسترس نیست." if not row else
                     "کالای فعال: {} · سفارش: {} · لغوشده: {}\nفیش بررسی‌نشده: {} · امتیاز ۱ و ۲: {}".format(*row[0]))
    return "\n".join(lines) or "\nفروشگاهی ندارد."


def products_report(uid) -> bytes:
    out = []
    for ch in _shops(uid):
        out.append(f"=== @{ch['bot_username']} ===")
        rows = _query_shop(ch, "SELECT title,price,stock,active,description FROM products ORDER BY id DESC")
        for title, price, stock, active, desc in rows or []:
            out.append(f"\n• {title} | {price} تومان | موجودی {stock} | {'فعال' if active else 'غیرفعال'}\n{desc or ''}")
    return "\n".join(out).encode("utf-8-sig")


def _all_shops():
    return db_exec("SELECT * FROM child_bots WHERE product='shop' ORDER BY id", fetchall=True) or []


def overview_report() -> bytes:
    """گزارش همه‌ی فروشگاه‌ها؛ فروش = سفارش‌های تأییدشده به بعد."""
    out = []
    for ch in _all_shops():
        s = seller(ch["owner_id"])
        row = _query_shop(ch, "SELECT (SELECT COUNT(*) FROM products WHERE active=1),(SELECT COUNT(*) FROM orders),"
                              "(SELECT COALESCE(SUM(total),0) FROM orders WHERE status IN "
                              "('confirmed','processing','shipped','delivered')),"
                              "(SELECT COUNT(*) FROM reviews WHERE rating<=2)")
        out.append(f"@{ch['bot_username']} | {s.get('full_name') or ch['owner_id']} | {LABEL[s['status']]} | {ch['status']}")
        out.append("  آمار در دسترس نیست" if not row else
                   "  کالا: {} · سفارش: {} · فروش: {} تومان · امتیاز بد: {}".format(*row[0]))
    return "\n".join(out).encode("utf-8-sig")


def _plain(text):
    return str(text or "").replace("ي", "ی").replace("ك", "ک").replace("\u200c", " ").lower()


def search_products(query, limit=30):
    """(owner_id, bot_username, title) کالاهایی که یکی از عبارت‌ها در عنوان یا توضیحشان هست."""
    words = [w.strip() for w in re.split(r"[,،\n]", _plain(query)) if len(w.strip()) >= 2]
    found = []
    for ch in _all_shops() if words else []:
        for title, desc in _query_shop(ch, "SELECT title,description FROM products") or []:
            text = _plain(f"{title} {desc}")
            if any(w in text for w in words):
                found.append((ch["owner_id"], ch["bot_username"], title))
                if len(found) >= limit:
                    return found
    return found


def message_sellers(text) -> tuple:
    sent = failed = 0
    for uid in sorted({ch["owner_id"] for ch in _all_shops()}):
        try:
            _bot.send_message(uid, "📣 پیام مدیر پلتفرم:\n\n" + _e(text), parse_mode="HTML")
            sent += 1
        except Exception:
            failed += 1
        time.sleep(0.05)
    return sent, failed


def _kb(*rows):
    kb = types.InlineKeyboardMarkup()
    for row in rows:
        kb.row(*[types.InlineKeyboardButton(t, callback_data=d) for t, d in row])
    return kb


def panel():
    on = enforced_since() is not None
    text = ("🛡 <b>فروشنده‌ها</b>\nالزام احراز هویت: " + ("روشن ✅" if on else "خاموش")
            + f"\nبا روشن کردن، فروشگاه‌های فعلی {GRACE_DAYS} روز مهلت دارند.")
    return text, _kb([("خاموش کردن الزام" if on else "روشن کردن الزام", "kv:toggle")],
                     [("🟡 منتظر بررسی", "kv:list:pending:0"), ("👥 همه", "kv:list:all:0")],
                     [("📅 وقت بازبینی", "kv:list:due:0")],
                     [("📊 گزارش فروشگاه‌ها", "kv:report"), ("🔍 جستجوی کالا", "kv:search")],
                     [("📣 پیام به فروشنده‌ها", "kv:msg")],
                     [("📨 گزارش تک‌تک فروشگاه‌ها", "kv:each")],
                     [("🚩 گزارش‌های تخلف", "kv:abuse"), ("📜 قوانین فروشندگی", "kv:rules")],
                     [("🚨 کالاهای مشکوک", "kv:flags"), ("➕ واژه‌های من", "kv:words")])


def _ids(kind):
    if kind == "pending":
        sql = "SELECT user_id FROM seller_kyc WHERE status='pending' ORDER BY submitted_at"
        params = ()
    elif kind == "due":
        sql = "SELECT user_id FROM seller_kyc WHERE status='approved' AND next_review_at<=? ORDER BY next_review_at"
        params = (_s(_now()),)
    else:
        sql = ("SELECT owner_id user_id FROM child_bots WHERE product='shop' "
               "UNION SELECT user_id FROM seller_kyc ORDER BY 1")
        params = ()
    return [r["user_id"] for r in db_exec(sql, params, fetchall=True) or []]


def _list_view(kind, page):
    ids = _ids(kind)
    rows = [[(f"{LABEL[seller(u)['status']]} · {seller(u).get('full_name') or u}", f"kv:view:{u}")]
            for u in ids[page * 10:page * 10 + 10]]
    nav = []
    if page:
        nav.append(("قبلی", f"kv:list:{kind}:{page - 1}"))
    if len(ids) > page * 10 + 10:
        nav.append(("بعدی", f"kv:list:{kind}:{page + 1}"))
    rows += ([nav] if nav else []) + [[("↩️ پنل", "kv:home")]]
    return (f"{len(ids)} فروشنده" if ids else "موردی نیست."), _kb(*rows)


def _view(uid):
    s = seller(uid)
    try:
        nid, phone = tc.dec(s.get("national_id") or ""), tc.dec(s.get("phone") or "")
    except tc.TokenCryptoError:
        nid = phone = "(کلید رمزگشایی نیست)"
    text = (f"{LABEL[s['status']]}\n👤 {_e(s.get('full_name') or '-')} @{_e(s.get('username'))}\n"
            f"شناسه: <code>{uid}</code>\nکد ملی: <code>{_e(nid or '-')}</code>\nموبایل: <code>{_e(phone or '-')}</code>\n"
            f"بازبینی بعدی: {_e(s.get('next_review_at') or '-')}\n"
            + (f"توضیح: {_e(s['reason'])}\n" if s.get("reason") else "") + f"اخطارها: {len(warnings(uid))}\n"
            + "".join(f"• {_e(w['text'][:100])}\n" for w in warnings(uid)[-3:]) + shop_summary(uid))
    import legal_terms
    signed = legal_terms.last_accept(uid)
    text += "\n📜 قرارداد: " + (f"پذیرفته در {signed['accepted_at']}" if signed else "هنوز نپذیرفته")
    rows = []
    if s["status"] == "pending":
        rows.append([("✅ تأیید", f"kv:ok:{uid}"), ("❌ رد", f"kv:no:{uid}")])
    if s["status"] == "approved":
        rows.append([("☑️ بازبینی شد", f"kv:reviewed:{uid}"), ("🟠 احراز دوباره", f"kv:recheck:{uid}")])
    rows.append([("🔓 رفع مسدودی", f"kv:unban:{uid}") if s["status"] == "suspended" else ("⛔ مسدود", f"kv:ban:{uid}")])
    rows.append([("⚠️ اخطار", f"kv:warn:{uid}")])
    if required(uid):
        rows.append([("↩️ لغو درخواست احراز", f"kv:undemand:{uid}")])
    elif s["status"] != "suspended":
        rows.append([("🪪 بخواه احراز کند", f"kv:demand:{uid}")])
    extra = [("📄 کالاها", f"kv:products:{uid}")]
    if s.get("doc_file_id"):
        extra.append(("🪪 مدرک", f"kv:doc:{uid}"))
    rows += [extra, [("↩️ پنل", "kv:home")]]
    return text, _kb(*rows)


def daily_tick():
    """از حلقه‌ی نگهبان صدا زده می‌شود؛ روزی یک بار موارد سررسیده را یادآوری می‌کند."""
    global _last_poll
    if time.time() - _last_poll > 120:
        _last_poll = time.time()
        collect_reports()
        scan_products()
        sync_demands()
    last = _dt(get_setting("kyc_report_at", ""))
    if not last or _now() - last >= timedelta(days=REPORT_DAYS):
        set_setting("kyc_report_at", _s(_now()))
        send_shop_reports()
    today = _now().strftime("%Y-%m-%d")
    if get_setting("kyc_last_tick", "") == today:
        return
    set_setting("kyc_last_tick", today)
    pending, due = len(_ids("pending")), len(_ids("due"))
    if pending or due:
        for a in ADMIN_IDS:
            _tell(a, f"🛡 فروشنده‌ها: {pending} درخواست منتظر، {due} مورد وقت بازبینی.\n/sellers")


def add_sheets(wb):
    init_tables()
    ws = wb.create_sheet("seller_kyc")
    ws.append(COLS)
    for r in db_exec("SELECT * FROM seller_kyc", fetchall=True) or []:
        ws.append([r[c] for c in COLS])
    for name, cols in EXTRA.items():
        ws = wb.create_sheet(name)
        ws.append(cols)
        for r in db_exec(f"SELECT * FROM {name}", fetchall=True) or []:
            ws.append([r[c] for c in cols])


def restore_sheets(wb, merge: bool) -> int:
    if "seller_kyc" not in wb.sheetnames:
        return 0
    init_tables()
    for name, cols in EXTRA.items():
        if name not in wb.sheetnames:
            continue
        if not merge:
            db_exec(f"DELETE FROM {name}")
        header = [c.value for c in wb[name][1]]
        for row in wb[name].iter_rows(min_row=2, values_only=True):
            rec = dict(zip(header, row))
            vals = tuple(str(rec.get(c) or "") for c in cols)
            where = " AND ".join(f"{c}=?" for c in cols)
            if any(vals) and not db_exec(f"SELECT 1 FROM {name} WHERE {where}", vals, fetchone=True):
                db_exec(f"INSERT INTO {name} VALUES ({','.join('?' * len(cols))})", vals)
    if not merge:
        db_exec("DELETE FROM seller_kyc")
    ws, count = wb["seller_kyc"], 0
    header = [c.value for c in ws[1]]
    for row in ws.iter_rows(min_row=2, values_only=True):
        rec = dict(zip(header, row))
        if rec.get("user_id"):
            db_exec(f"INSERT OR IGNORE INTO seller_kyc ({','.join(COLS)}) VALUES ({','.join('?' * len(COLS))})",
                    tuple(rec.get(c) if rec.get(c) is not None else "" for c in COLS))
            count += 1
    return count


def register_handlers(bot):
    global _bot
    _bot = bot
    init_tables()

    def private(m):
        return getattr(m.chat, "type", "") == "private"

    @bot.message_handler(commands=["verify"], chat_types=["private"])
    def cmd_verify(m):
        status = seller(m.from_user.id)["status"]
        if status in ("approved", "pending", "suspended"):
            _tell(m.chat.id, f"وضعیت: {LABEL[status]}")
            return
        rules = get_setting("kyc_rules", "")
        if rules:
            _tell(m.chat.id, "📜 <b>قوانین فروشندگی</b>\n\n" + _e(rules),
                  reply_markup=_kb([("✅ می‌پذیرم", "kvr:accept")]))
            return
        ask_name(m.from_user.id, m.chat.id)

    def ask_name(uid, chat_id):
        set_state(uid, "kyc_name", {})
        _tell(chat_id, "🪪 <b>احراز هویت فروشنده</b>\nنام، کد ملی، موبایل و عکس تو فقط برای بررسی مدیر پلتفرم "
                         "نگه‌داری می‌شود. اگر موافقی نام و نام خانوادگی‌ات را بفرست؛ وگرنه /cancel")

    def cmd_sellers(m):
        if is_admin(m.from_user.id):
            clear_state(m.from_user.id)   # دکمه وسط یک مرحله: مرحله بسته شود
            text, kb = panel()
            _tell(m.chat.id, text, reply_markup=kb)

    bot.message_handler(commands=["sellers"], chat_types=["private"])(cmd_sellers)
    bot.message_handler(func=lambda m: private(m) and m.text == ADMIN_BUTTONS["sellers"])(cmd_sellers)

    def in_flow(m):
        st = private(m) and get_state(m.from_user.id)
        if not st or not str(st["state"]).startswith(("kyc_", "kycadm_")):
            return False
        if (m.text or "").startswith("/") or m.text == "↩️ انصراف" or m.text in ADMIN_BUTTONS.values():
            clear_state(m.from_user.id)
            if m.text in ("/cancel", "↩️ انصراف"):
                _tell(m.chat.id, "لغو شد.", reply_markup=types.ReplyKeyboardRemove())
            return False
        return True

    @bot.message_handler(content_types=["text", "contact", "photo"], func=in_flow)
    def on_step(m):
        uid = m.from_user.id
        st = get_state(uid)
        state, data = st["state"], st.get("data") or {}
        text = (m.text or "").strip()
        if state == "kyc_name":
            if len(text) < 5 or " " not in text or not re.fullmatch(r"[^\d=+@<>]{5,80}", text):
                return _tell(uid, "نام و نام خانوادگی کامل را بنویس.")
            set_state(uid, "kyc_nid", {"name": text})
            _tell(uid, "کد ملی ۱۰ رقمی را بفرست.")
        elif state == "kyc_nid":
            code = factory._digits_en(text)
            if not valid_national_id(code):
                return _tell(uid, "کد ملی معتبر نیست؛ دوباره بفرست.")
            set_state(uid, "kyc_phone", {**data, "nid": tc.enc(code)})
            kb = types.ReplyKeyboardMarkup(resize_keyboard=True, one_time_keyboard=True)
            kb.add(types.KeyboardButton("📱 ارسال شماره‌ی خودم", request_contact=True))
            _tell(uid, "با دکمه‌ی پایین شماره‌ات را بفرست.", reply_markup=kb)
        elif state == "kyc_phone":
            if not m.contact or m.contact.user_id != uid:
                return _tell(uid, "فقط با دکمه، شماره‌ی خود این حساب را بفرست.")
            set_state(uid, "kyc_doc", {**data, "phone": tc.enc(m.contact.phone_number)})
            _tell(uid, "یک عکس سلفی بفرست که کارت ملی و کاغذی با نوشته‌ی «احراز فروشگاه» و تاریخ امروز در دستت باشد.",
                  reply_markup=types.ReplyKeyboardRemove())
        elif state == "kyc_doc":
            if not m.photo:
                return _tell(uid, "عکس را به صورت تصویر بفرست.")
            _update(uid, username=m.from_user.username or "", full_name=data["name"], national_id=data["nid"],
                    phone=tc.enc(data["phone"]), doc_file_id=m.photo[-1].file_id, status="pending", reason="",
                    submitted_at=_s(_now()))
            clear_state(uid)
            _tell(uid, "✅ ارسال شد. نتیجه همین‌جا خبر داده می‌شود.")
            for a in staff.recipients("sellers"):
                _tell(a, "🛡 درخواست احراز هویت تازه", reply_markup=_kb([("بررسی", f"kv:view:{uid}")]))
                for old in banned_twins(uid, tc.dec(data["nid"])):
                    _tell(a, "⛔ هشدار: کد ملی این درخواست متعلق به یک فروشنده‌ی مسدود است.",
                          reply_markup=_kb([("حساب مسدود", f"kv:view:{old}")]))
        elif state == "kycadm_search" and is_admin(uid):
            clear_state(uid)
            found = search_products(text)
            if not found:
                return _tell(uid, "کالایی پیدا نشد (عبارت باید حداقل ۲ حرف باشد).")
            lines = [f"• @{_e(name)}: {_e(str(title)[:60])}" for _, name, title in found]
            owners = dict((owner, name) for owner, name, _ in found)
            _tell(uid, f"🔍 {len(found)} نتیجه (حداکثر ۳۰)\n" + "\n".join(lines),
                  reply_markup=_kb(*[[(f"بررسی @{name}", f"kv:view:{o}")] for o, name in list(owners.items())[:10]]))
        elif state == "kycadm_msg" and is_admin(uid):
            if not text:
                return _tell(uid, "فقط متن بفرست.")
            set_state(uid, "kycadm_msgok", {"text": text[:3000]})
            _tell(uid, f"پیش‌نمایش:\n\n{_e(text[:3000])}",
                  reply_markup=_kb([("✅ ارسال", "kv:send"), ("❌ لغو", "kv:abort")]))
        elif state == "kycadm_words" and is_admin(uid):
            if not text:
                return _tell(uid, "فقط متن بفرست.")
            set_setting("kyc_words", "" if text == "-" else text[:2000])
            clear_state(uid)
            _tell(uid, "✅ ذخیره شد.\n/sellers")
        elif state == "kycadm_rules" and is_admin(uid):
            if not text:
                return _tell(uid, "فقط متن بفرست.")
            set_setting("kyc_rules", "" if text == "-" else text[:3000])
            clear_state(uid)
            _tell(uid, "✅ ذخیره شد.\n/sellers")
        elif state == "kycadm_warn" and is_admin(uid):
            if not text:
                return _tell(uid, "دلیل را به صورت متن بفرست.")
            target = data["uid"]
            db_exec("INSERT INTO seller_warnings VALUES (?,?,?)", (str(target), text[:300], _s(_now())))
            clear_state(uid)
            count = len(warnings(target))
            _tell(target, f"⚠️ اخطار شماره {count} از مدیر پلتفرم:\n{_e(text[:300])}")
            _tell(uid, f"✅ ثبت شد. تعداد اخطارها: {count}" + ("\nمی‌توانی مسدودش کنی." if count >= 3 else ""),
                  reply_markup=_kb([("مشاهده‌ی فروشنده", f"kv:view:{target}")]))
        elif state in ("kycadm_no", "kycadm_ban") and is_admin(uid):
            target, action = data["uid"], state.split("_", 1)[1]
            status = {"no": "rejected", "ban": "suspended"}[action]
            if not text:
                return _tell(uid, "دلیل را به صورت متن بفرست.")
            _update(target, status=status, reason=text[:300], deadline="", decided_at=_s(_now()))
            clear_state(uid)
            _apply(target)
            _tell(target, f"{LABEL[status]}\nدلیل: {_e(text[:300])}" + ("\nدوباره: /verify" if action == "no" else ""))
            _tell(uid, "✅ ثبت شد.\n/sellers")

    @bot.callback_query_handler(func=lambda c: c.data == "kvr:accept")
    def on_accept(c):
        bot.answer_callback_query(c.id)
        if seller(c.from_user.id)["status"] not in ("approved", "pending", "suspended"):
            ask_name(c.from_user.id, c.from_user.id)

    @bot.callback_query_handler(func=lambda c: (c.data or "").startswith("kv:"))
    def on_admin(c):
        uid = c.from_user.id
        if not is_admin(uid):
            return bot.answer_callback_query(c.id, "دسترسی نداری")
        bot.answer_callback_query(c.id)
        parts = c.data.split(":")
        act = parts[1]
        if act in ("home", "toggle"):
            if act == "toggle":
                set_setting("kyc_enforced_at", "" if enforced_since() else _s(_now()))
                if enforced_since():
                    for owner in _ids("all"):
                        if seller(owner)["status"] != "approved":
                            _tell(owner, f"🛡 احراز هویت فروشنده‌ها لازم شد. تا {GRACE_DAYS} روز /verify را انجام بده.")
                for owner in _ids("all"):
                    _apply(owner)
            text, kb = panel()
            return _tell(uid, text, reply_markup=kb)
        if act == "words":
            set_state(uid, "kycadm_words", {})
            return _tell(uid, f"واژه‌های فعلی تو: {_e(get_setting('kyc_words', '') or '-')}\n"
                              "فهرست تازه را با ویرگول بفرست؛ «-» برای حذف. لغو: /cancel")
        if act == "rm":
            return _tell(uid, "کالا از فروشگاه مخفی شود و فروشنده اخطار بگیرد؟",
                         reply_markup=_kb([("✅ بله، حذف شود", f"kv:rmok:{parts[2]}:{parts[3]}"),
                                           ("❌ انصراف", "kv:home")]))
        if act == "rmok":
            return _tell(uid, remove_product(parts[2], parts[3]),
                         reply_markup=_kb([("🚨 بقیه‌ی موارد", "kv:flags")]))
        if act in ("flags", "fine"):
            if act == "fine":
                db_exec("UPDATE product_flags SET status='fine' WHERE shop_id=? AND product_id=?", (parts[2], parts[3]))
            else:
                scan_products()
            found, total = open_flags()
            if not found:
                return _tell(uid, "✅ مورد بازی نیست.")
            _tell(uid, f"🚨 {total} کالای مشکوک باز؛ {len(found)} مورد پرخطرتر:")
            for (_, level, history), r, ch in found:
                _tell(uid, f"{_icon(level)} @{_e(ch['bot_username'])}\n{_e(r['title'])}\n🔎 {_e(r['words'])}"
                           + (f"\n📂 {history}" if history else ""),
                      reply_markup=_kb([("⛔ حذف کالا + اخطار", f"kv:rm:{r['shop_id']}:{r['product_id']}")],
                                       [("بررسی فروشنده", f"kv:view:{ch['owner_id']}"),
                                        ("مشکلی نیست ✔️", f"kv:fine:{r['shop_id']}:{r['product_id']}")]))
            return
        if act == "rules":
            set_state(uid, "kycadm_rules", {})
            return _tell(uid, f"قوانین فعلی:\n{_e(get_setting('kyc_rules', '') or '-')}\n\n"
                              "متن تازه را بفرست؛ «-» برای حذف. لغو: /cancel")
        if act == "abuse":
            collect_reports()
            names = {str(ch["id"]): ch for ch in _all_shops()}
            found = [(names[r["shop_id"]], r["text"]) for r in recent_reports() if r["shop_id"] in names]
            if not found:
                return _tell(uid, "گزارشی نیست.")
            return _tell(uid, "🚩 آخرین گزارش‌ها\n" + "\n".join(
                f"• @{_e(ch['bot_username'])}: {_e(t[:200])}" for ch, t in found),
                reply_markup=_kb(*[[(f"بررسی @{ch['bot_username']}", f"kv:view:{ch['owner_id']}")]
                                   for ch in {ch['id']: ch for ch, _ in found}.values()]))
        if act == "each":
            return send_shop_reports() if _all_shops() else _tell(uid, "فروشگاهی نیست.")
        if act == "report":
            report = io.BytesIO(overview_report())
            report.name = "shops_report.txt"
            return bot.send_document(uid, report)
        if act in ("search", "msg"):
            set_state(uid, f"kycadm_{act}", {})
            return _tell(uid, ("عبارت‌های مورد نظر را بفرست (با ویرگول جدا کن)." if act == "search"
                               else "متن پیام به همه‌ی فروشنده‌ها را بفرست.") + " لغو: /cancel")
        if act in ("send", "abort"):
            st = get_state(uid) or {}
            if st.get("state") != "kycadm_msgok":
                return _tell(uid, "این دکمه منقضی شده است.")
            clear_state(uid)   # قبل از ارسال، تا دو بار زدن دو بار نفرستد
            if act == "abort":
                return _tell(uid, "لغو شد.")
            sent, failed = message_sellers(st["data"]["text"])
            return _tell(uid, f"📣 ارسال شد: {sent} · ناموفق: {failed}")
        if act == "list":
            text, kb = _list_view(parts[2], int(parts[3]))
            return _tell(uid, text, reply_markup=kb)
        target = int(parts[2])
        status = seller(target)["status"]
        if act == "warn":
            set_state(uid, "kycadm_warn", {"uid": target})
            return _tell(uid, "دلیل اخطار را بنویس (برای فروشنده فرستاده می‌شود). لغو: /cancel")
        if act in ("no", "ban"):
            if act == "no" and status != "pending":
                return _tell(uid, "این درخواست دیگر منتظر بررسی نیست.")
            set_state(uid, f"kycadm_{act}", {"uid": target})
            return _tell(uid, "دلیل را بنویس (برای فروشنده فرستاده می‌شود). لغو: /cancel")
        if act in ("demand", "undemand"):
            if act == "demand":
                _tell(uid, "✅ درخواست احراز ثبت شد." if demand(target) else "قبلاً درخواست شده یا فروشنده مسدود است.")
            else:
                cancel_demand(target)
            text, kb = _view(target)
            return _tell(uid, text, reply_markup=kb)
        if act == "doc":
            return bot.send_photo(uid, seller(target)["doc_file_id"], protect_content=True)
        if act == "products":
            report = io.BytesIO(products_report(target))
            report.name = f"products_{target}.txt"
            return bot.send_document(uid, report)
        later = _s(_now() + timedelta(days=REVIEW_DAYS))
        if act == "ok" and status == "pending":
            try:
                twins = banned_twins(target, tc.dec(seller(target).get("national_id") or ""))
            except tc.TokenCryptoError:
                return _tell(uid, "کد ملی رمزگشایی نشد؛ تأیید انجام نشد. TOKEN_ENC_KEY را بررسی کن.")
            if twins:
                return _tell(uid, "⛔ تأیید نشد: این کد ملی متعلق به فروشنده‌ی مسدود است. اگر اشتباه است اول رفع مسدودی کن.",
                             reply_markup=_kb([("حساب مسدود", f"kv:view:{twins[0]}")]))
            _update(target, status="approved", reason="", deadline="", decided_at=_s(_now()), next_review_at=later)
            _tell(target, "✅ هویت تو تأیید شد.")
        elif act == "reviewed" and status == "approved":
            _update(target, next_review_at=later)
        elif act == "recheck" and status == "approved":
            _update(target, status="recheck", deadline=_s(_now() + timedelta(days=GRACE_DAYS)))
            _tell(target, f"🟠 لطفاً تا {GRACE_DAYS} روز دوباره احراز هویت کن: /verify")
        elif act == "unban" and status == "suspended":
            _update(target, status="none", reason="", deadline=_s(_now() + timedelta(days=GRACE_DAYS)))
            _tell(target, f"🔓 مسدودی برداشته شد. تا {GRACE_DAYS} روز /verify را انجام بده.")
        _apply(target)
        text, kb = _view(target)
        _tell(uid, text, reply_markup=kb)
