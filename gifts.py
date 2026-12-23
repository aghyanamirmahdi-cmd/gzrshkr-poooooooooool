# -*- coding: utf-8 -*-
"""
بخش هدیه (فقط ربات مادر؛ ربات‌های فرزند این بخش را ندارند)

ایده:
  ادمین یک «کمپین هدیه» می‌سازد:
     ✍️ یک متن مخصوص (مثلاً «سلام» یا «درود بر تو»)
     👥 تعداد نفراتی که می‌توانند بگیرند (اول‌آمده‌ها)
     🎯 جایزه — هرکدام را خواست می‌دهد (می‌توانند ترکیبی باشند):
          💰 اعتبار کیف پول (تومان)  ·  📅 روز استفاده‌ی رایگان از ربات
          🏅 یک سری مدال (انتخابی از کاتالوگ)  ·  🤖 یک ربات رایگان (هر وقت خواستند بسازند)
  عضو همان متن را «دقیق» در پیوی ربات می‌نویسد ← جایزه خودکار داده می‌شود.
  • هر نفر برای هر کمپین فقط یک بار (UNIQUE در دیتابیس)
  • ظرفیت اتمیک است؛ حتی اگر ۱۰۰ نفر همزمان بنویسند بیشتر از تعداد تعیین‌شده نمی‌گیرند
  • با پرشدن ظرفیت، کمپین خودکار بسته می‌شود (و دیگر به آن متن واکنش نشان نمی‌دهد)
  • فقط کاربران دارای دسترسی (عضو/VIP/رایگان، غیرمحروم) می‌توانند بگیرند

«ربات رایگان»: یک «کوپن» (gift_vouchers) به کاربر داده می‌شود؛ هر وقت از «🤖 ساخت ربات من»
توکنش را فرستاد، دکمه‌ی «🎟 ساخت با ربات رایگان» کنار پرداخت از کیف پول ظاهر می‌شود.

استفاده از بخش‌های دیگر:
    import gifts
    gifts.voucher_count(uid, product)        # کوپن‌های مصرف‌نشده
    gifts.use_voucher(uid, product)          # اتمیک؛ آیدی کوپن یا None
    gifts.release_voucher(vid)               # اگر ساخت ربات ناموفق بود
"""

import html
import re
import sqlite3
import threading
import time as _time
from typing import Dict, List, Optional, Tuple

from telebot import types

import bot_core
from bot_core import (
    bot, db_exec, db_lock, set_state, get_state, clear_state, is_admin,
    dt_str, normalize_text, audit, MENU_BUTTONS, ADMIN_BUTTONS,
)
from medals_catalog import TIERS, MEDALS, BY_KEY, SECTIONS

_GIFT_BTN = ADMIN_BUTTONS["gifts_admin"]

# سقف‌ها
MAX_WALLET = 50_000_000          # اعتبار کیف پول برای هر نفر (تومان)
MAX_DAYS = 3650                  # روز استفاده‌ی رایگان برای هر نفر
MAX_CLAIMS = 100_000             # ظرفیت هر کمپین
MAX_MEDALS = 20                  # تعداد مدال در یک کمپین
PHRASE_MIN, PHRASE_MAX = 2, 60
LIST_LIMIT = 30                  # تعداد کمپین در فهرست ادمین
PAGE = 8

_FA = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")
_EN = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_INVIS = dict.fromkeys(map(ord, "\u200c\u200d\u200e\u200f\u202a\u202b\u202c\u202d\u202e"
                           "\u2066\u2067\u2068\u2069\ufeff\u00a0"), " ")

_STATUS_LABEL = {
    "draft": "📝 پیش‌نویس",
    "active": "🟢 فعال",
    "paused": "⏸ متوقف",
    "done": "✅ تکمیل/بسته",
}
_STATUS_DOT = {"draft": "📝", "active": "🟢", "paused": "⏸", "done": "✅"}


def _is_child() -> bool:
    return bool(getattr(bot_core, "IS_CHILD_BOT", False))


# =========================
# ابزارهای کوچک
# =========================
def _fa(n) -> str:
    return str(n).translate(_FA)


def _money(n) -> str:
    return _fa(f"{int(n):,}").replace(",", "٬")


def _esc(s) -> str:
    return html.escape(str(s or ""), quote=False)


def _parse_int(text: str) -> Optional[int]:
    t = re.sub(r"[,٬،\s]", "", (text or "").translate(_EN))
    t = t.replace("تومان", "").replace("تومن", "")
    return int(t) if re.fullmatch(r"[0-9]{1,9}", t) else None


def norm_phrase(s: str) -> str:
    """
    شکل استاندارد متن برای مقایسه. «دقیق» یعنی:
      • حرف‌به‌حرف یکی باشد (حروف لاتین حساس به بزرگی/کوچکی‌اند)
      • فقط این تفاوت‌های نامرئی نادیده گرفته می‌شود: فاصله‌ی ابتدا/انتها، فاصله‌ی دوتایی،
        نیم‌فاصله/نشانه‌های جهت‌نما، و «ي/ك» عربی به‌جای «ی/ک» فارسی (کیبوردهای مختلف)
    """
    s = (s or "").translate(_INVIS).replace("ي", "ی").replace("ك", "ک")
    return re.sub(r"\s+", " ", s).strip()


def _user_html(uid: int) -> str:
    try:
        r = bot_core.get_user(uid)
        if r:
            return bot_core.user_display_html(r)
    except Exception:
        pass
    return f"<code>{uid}</code>"


# =========================
# دیتابیس
# =========================
_TABLES = {
    "gift_campaigns": (
        ["id", "phrase", "phrase_norm", "max_claims", "claimed", "wallet_amount", "days", "medal_keys",
         "voucher_product", "status", "created_by", "created_at", "finished_at"], ("id",)),
    "gift_claims": (["id", "campaign_id", "user_id", "claimed_at", "status", "detail"],
                    ("campaign_id", "user_id")),
    "gift_vouchers": (["id", "user_id", "campaign_id", "product", "status", "created_at", "used_at", "order_id"],
                      ("id",)),
}


def init_tables():
    db_exec("""
    CREATE TABLE IF NOT EXISTS gift_campaigns (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        phrase TEXT DEFAULT '',
        phrase_norm TEXT DEFAULT '',
        max_claims INTEGER DEFAULT 10,
        claimed INTEGER DEFAULT 0,
        wallet_amount INTEGER DEFAULT 0,
        days INTEGER DEFAULT 0,
        medal_keys TEXT DEFAULT '',
        voucher_product TEXT DEFAULT '',
        status TEXT DEFAULT 'draft',
        created_by INTEGER DEFAULT NULL,
        created_at TEXT DEFAULT '',
        finished_at TEXT DEFAULT ''
    )
    """)
    db_exec("""
    CREATE TABLE IF NOT EXISTS gift_claims (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        campaign_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        claimed_at TEXT DEFAULT '',
        status TEXT DEFAULT 'applying',
        detail TEXT DEFAULT '',
        UNIQUE(campaign_id, user_id)
    )
    """)
    db_exec("""
    CREATE TABLE IF NOT EXISTS gift_vouchers (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        campaign_id INTEGER DEFAULT NULL,
        product TEXT DEFAULT 'any',
        status TEXT DEFAULT 'unused',
        created_at TEXT DEFAULT '',
        used_at TEXT DEFAULT '',
        order_id INTEGER DEFAULT NULL
    )
    """)
    db_exec("CREATE INDEX IF NOT EXISTS idx_gift_vouchers_user ON gift_vouchers (user_id, status)")
    db_exec("CREATE INDEX IF NOT EXISTS idx_gift_campaigns_phrase ON gift_campaigns (phrase_norm, status)")
    _bust()


# =========================
# کش متن‌های فعال (تا برای هر پیام کاربر دیتابیس نخوانیم)
# =========================
_cache = {"t": 0.0, "map": {}}
_cache_lock = threading.Lock()


def _bust():
    with _cache_lock:
        _cache["t"] = 0.0


def active_phrases() -> Dict[str, int]:
    with _cache_lock:
        if _time.time() - _cache["t"] < 30 and _cache["t"] > 0:
            return _cache["map"]
    try:
        rows = db_exec("SELECT id, phrase_norm FROM gift_campaigns WHERE status='active' ORDER BY id",
                       fetchall=True) or []
        m = {r["phrase_norm"]: int(r["id"]) for r in rows}
    except Exception:
        m = {}
    with _cache_lock:
        _cache["map"] = m
        _cache["t"] = _time.time()
    return m


# =========================
# کمپین‌ها
# =========================
def get_campaign(cid: int):
    return db_exec("SELECT * FROM gift_campaigns WHERE id=?", (cid,), fetchone=True)


def medal_keys(c) -> List[str]:
    return [k for k in (c["medal_keys"] or "").split(",") if k and k in BY_KEY]


def has_reward(c) -> bool:
    return bool(int(c["wallet_amount"] or 0) > 0 or int(c["days"] or 0) > 0 or medal_keys(c)
                or (c["voucher_product"] or ""))


def _products() -> Dict[str, dict]:
    try:
        import bot_factory
        return bot_factory.PRODUCTS
    except Exception:
        return {}


def _product_title(p: str) -> str:
    if p == "any":
        return "هر ربات (به انتخاب خودش)"
    pr = _products().get(p)
    return f"{pr['emoji']} {pr['title']}" if pr else p


def validate_phrase(raw: str, exclude_cid: Optional[int] = None) -> Tuple[bool, str]:
    """(درست؟، متن استاندارد یا پیام خطا)"""
    n = norm_phrase(raw)
    if len(n) < PHRASE_MIN:
        return False, f"متن خیلی کوتاه است (حداقل {_fa(PHRASE_MIN)} حرف)."
    if len(n) > PHRASE_MAX:
        return False, f"متن خیلی بلند است (حداکثر {_fa(PHRASE_MAX)} حرف)."
    if n.startswith("/"):
        return False, "متن نباید با «/» شروع شود (دستور ربات است)."
    try:
        if bot_core._is_menu_or_command(n):
            return False, "این متن با یکی از دکمه‌های ربات یکی است؛ متن دیگری انتخاب کن."
    except Exception:
        pass
    q = "SELECT id FROM gift_campaigns WHERE phrase_norm=? AND status IN ('active','paused','draft')"
    params: tuple = (n,)
    if exclude_cid:
        q += " AND id<>?"
        params = (n, exclude_cid)
    if db_exec(q, params, fetchone=True):
        return False, "یک کمپین باز دیگر همین متن را دارد. متن دیگری بگذار."
    return True, n


def create_campaign(raw_phrase: str, admin_id: int) -> int:
    ok, n = validate_phrase(raw_phrase)
    if not ok:
        raise ValueError(n)
    with db_lock:
        cur = bot_core.conn.cursor()
        cur.execute(
            "INSERT INTO gift_campaigns (phrase, phrase_norm, max_claims, status, created_by, created_at) "
            "VALUES (?, ?, 10, 'draft', ?, ?)",
            (re.sub(r"\s+", " ", raw_phrase.translate(_INVIS)).strip(), n, admin_id, dt_str()))
        bot_core.conn.commit()
        cid = cur.lastrowid
    _bust()
    audit(admin_id, "gift_create", None, f"campaign={cid}")
    return int(cid)


def set_status(cid: int, status: str, admin_id: Optional[int] = None) -> Tuple[bool, str]:
    c = get_campaign(cid)
    if not c:
        return False, "کمپین پیدا نشد."
    if status == "active":
        if c["status"] == "done":
            return False, "این کمپین بسته شده است."
        if not has_reward(c):
            return False, "اول حداقل یک جایزه تعیین کن."
        if int(c["max_claims"]) < 1 or int(c["claimed"]) >= int(c["max_claims"]):
            return False, "ظرفیت کمپین پر است؛ اول تعداد نفرات را بیشتر کن."
        ok, n = validate_phrase(c["phrase"], exclude_cid=cid)
        if not ok:
            return False, n
    fin = dt_str() if status == "done" else ""
    db_exec("UPDATE gift_campaigns SET status=?, finished_at=? WHERE id=?", (status, fin, cid))
    _bust()
    if admin_id:
        audit(admin_id, "gift_status", None, f"campaign={cid} status={status}")
    return True, ""


def delete_campaign(cid: int, admin_id: int) -> Tuple[bool, str]:
    c = get_campaign(cid)
    if not c:
        return False, "کمپین پیدا نشد."
    if int(c["claimed"]) > 0:
        return False, "کمپینی که کسی از آن گرفته قابل حذف نیست (سابقه‌ی دریافت‌ها باید بماند). «بستن» را بزن."
    db_exec("DELETE FROM gift_campaigns WHERE id=?", (cid,))
    _bust()
    audit(admin_id, "gift_delete", None, f"campaign={cid}")
    return True, ""


def update_field(cid: int, field: str, value) -> Tuple[bool, str]:
    """ویرایش یک فیلد. بعد از اولین دریافت فقط «تعداد نفرات» قابل تغییر است."""
    c = get_campaign(cid)
    if not c:
        return False, "کمپین پیدا نشد."
    locked = int(c["claimed"]) > 0
    if field != "max" and locked:
        return False, "بعد از اولین دریافت، متن و جایزه قابل تغییر نیست (برای عدالت بین نفرات)."
    if c["status"] == "done" and field != "max":
        return False, "این کمپین بسته شده است."
    if field == "phrase":
        ok, n = validate_phrase(str(value), exclude_cid=cid)
        if not ok:
            return False, n
        db_exec("UPDATE gift_campaigns SET phrase=?, phrase_norm=? WHERE id=?",
                (re.sub(r"\s+", " ", str(value).translate(_INVIS)).strip(), n, cid))
    elif field == "max":
        v = int(value)
        if v < 1 or v > MAX_CLAIMS:
            return False, f"تعداد نفرات باید بین ۱ تا {_fa(f'{MAX_CLAIMS:,}')} باشد."
        if v < int(c["claimed"]):
            return False, f"تا الان {_fa(c['claimed'])} نفر گرفته‌اند؛ عدد کمتر از آن نمی‌شود."
        new_status = c["status"]
        if c["status"] == "done" and v > int(c["claimed"]):
            new_status = "paused"      # ظرفیت تازه؛ ادمین آگاهانه دوباره فعالش کند
        db_exec("UPDATE gift_campaigns SET max_claims=?, status=?, finished_at=? WHERE id=?",
                (v, new_status, "" if new_status != "done" else c["finished_at"], cid))
    elif field == "wallet":
        v = int(value)
        if v < 0 or v > MAX_WALLET:
            return False, f"مبلغ باید بین ۰ تا {_money(MAX_WALLET)} تومان باشد."
        db_exec("UPDATE gift_campaigns SET wallet_amount=? WHERE id=?", (v, cid))
    elif field == "days":
        v = int(value)
        if v < 0 or v > MAX_DAYS:
            return False, f"تعداد روز باید بین ۰ تا {_fa(MAX_DAYS)} باشد."
        db_exec("UPDATE gift_campaigns SET days=? WHERE id=?", (v, cid))
    elif field == "voucher":
        v = str(value)
        if v not in ("", "any") and v not in _products():
            return False, "محصول نامعتبر."
        db_exec("UPDATE gift_campaigns SET voucher_product=? WHERE id=?", (v, cid))
    elif field == "medals":
        keys = [k for k in value if k in BY_KEY][:MAX_MEDALS]
        db_exec("UPDATE gift_campaigns SET medal_keys=? WHERE id=?", (",".join(keys), cid))
    else:
        return False, "فیلد نامعتبر."
    # اگر کمپین فعال بوده و جایزه‌اش خالی شد، متوقف شود
    c2 = get_campaign(cid)
    if c2 and c2["status"] == "active" and not has_reward(c2):
        db_exec("UPDATE gift_campaigns SET status='paused' WHERE id=?", (cid,))
    _bust()
    return True, ""


# =========================
# کوپن ربات رایگان
# =========================
def voucher_count(uid: int, product: Optional[str] = None) -> int:
    if product:
        r = db_exec("SELECT COUNT(*) AS c FROM gift_vouchers WHERE user_id=? AND status='unused' "
                    "AND product IN (?, 'any')", (uid, product), fetchone=True)
    else:
        r = db_exec("SELECT COUNT(*) AS c FROM gift_vouchers WHERE user_id=? AND status='unused'",
                    (uid,), fetchone=True)
    return int(r["c"]) if r else 0


def use_voucher(uid: int, product: str) -> Optional[int]:
    """یک کوپن مصرف‌نشده را اتمیک مصرف می‌کند (اول کوپنِ مخصوص همین محصول، بعد «هرکدام»)."""
    with db_lock:
        cur = bot_core.conn.cursor()
        row = cur.execute(
            "SELECT id FROM gift_vouchers WHERE user_id=? AND status='unused' AND product IN (?, 'any') "
            "ORDER BY (product='any') ASC, id ASC LIMIT 1", (uid, product)).fetchone()
        if not row:
            return None
        cur.execute("UPDATE gift_vouchers SET status='used', used_at=? WHERE id=? AND status='unused'",
                    (dt_str(), row["id"]))
        ok = cur.rowcount == 1
        bot_core.conn.commit()
        return int(row["id"]) if ok else None


def release_voucher(vid: int):
    db_exec("UPDATE gift_vouchers SET status='unused', used_at='', order_id=NULL WHERE id=?", (vid,))


def attach_voucher_order(vid: int, order_id: int):
    db_exec("UPDATE gift_vouchers SET order_id=? WHERE id=?", (order_id, vid))


# =========================
# دریافت هدیه توسط کاربر
# =========================
def _reserve(pn: str, uid: int) -> dict:
    """جای کاربر را اتمیک رزرو می‌کند (ظرفیت + یک‌بار برای هر نفر)."""
    with db_lock:
        cur = bot_core.conn.cursor()
        c = cur.execute("SELECT * FROM gift_campaigns WHERE phrase_norm=? AND status='active' "
                        "ORDER BY id DESC LIMIT 1", (pn,)).fetchone()
        if not c:
            return {"result": "none"}
        if int(c["claimed"]) >= int(c["max_claims"]):
            cur.execute("UPDATE gift_campaigns SET status='done', finished_at=? WHERE id=?", (dt_str(), c["id"]))
            bot_core.conn.commit()
            return {"result": "full", "c": c}
        try:
            cur.execute("INSERT INTO gift_claims (campaign_id, user_id, claimed_at, status, detail) "
                        "VALUES (?, ?, ?, 'applying', '')", (c["id"], uid, dt_str()))
        except sqlite3.IntegrityError:
            bot_core.conn.rollback()
            return {"result": "dup", "c": c}
        claim_id = cur.lastrowid
        rank = int(c["claimed"]) + 1
        done = rank >= int(c["max_claims"])
        cur.execute("UPDATE gift_campaigns SET claimed=?, status=?, finished_at=? WHERE id=?",
                    (rank, "done" if done else "active", dt_str() if done else "", c["id"]))
        bot_core.conn.commit()
        return {"result": "ok", "c": c, "claim_id": int(claim_id), "rank": rank, "done": done}


def _apply_rewards(c, uid: int) -> dict:
    """جایزه‌ها را می‌دهد. هر بخش جدا try می‌شود تا خطای یکی بقیه را خراب نکند."""
    out = {"wallet": None, "balance": None, "days": None, "ends": None,
           "medals_new": [], "medals_had": [], "voucher": "", "errors": []}
    cid = int(c["id"])
    amt = int(c["wallet_amount"] or 0)
    if amt > 0:
        try:
            import wallet
            out["balance"] = wallet.add_balance(uid, amt, "gift", ref=f"gift:{cid}",
                                                note=f"هدیه «{c['phrase']}»")
            out["wallet"] = amt
        except Exception as e:
            out["errors"].append(f"wallet: {e!r}")
    days = int(c["days"] or 0)
    if days > 0:
        try:
            out["ends"] = bot_core.apply_gift(uid, days, int(c["created_by"] or 0))
            out["days"] = days
        except Exception as e:
            out["errors"].append(f"days: {e!r}")
    keys = medal_keys(c)
    if keys:
        try:
            import medals
            for k in keys:
                (out["medals_new"] if medals._insert_medal(uid, k, "gift") else out["medals_had"]).append(k)
            if out["medals_new"]:
                medals._invalidate(uid)
        except Exception as e:
            out["errors"].append(f"medals: {e!r}")
    vp = (c["voucher_product"] or "")
    if vp:
        try:
            db_exec("INSERT INTO gift_vouchers (user_id, campaign_id, product, status, created_at) "
                    "VALUES (?, ?, ?, 'unused', ?)", (uid, cid, vp, dt_str()))
            out["voucher"] = vp
        except Exception as e:
            out["errors"].append(f"voucher: {e!r}")
    return out


def _detail(out: dict) -> str:
    parts = []
    if out["wallet"]:
        parts.append(f"wallet={out['wallet']}")
    if out["days"]:
        parts.append(f"days={out['days']}")
    if out["medals_new"] or out["medals_had"]:
        parts.append(f"medals_new={','.join(out['medals_new'])}")
        if out["medals_had"]:
            parts.append(f"medals_had={','.join(out['medals_had'])}")
    if out["voucher"]:
        parts.append(f"voucher={out['voucher']}")
    if out["errors"]:
        parts.append("ERR " + " | ".join(out["errors"]))
    return "; ".join(parts)


def claim(uid: int, phrase_norm: str) -> dict:
    """
    کاربر متن را نوشته. خروجی: {"result": none|full|dup|ok, ...}
    «ok» یعنی جایزه‌ها (حتماً یک‌بار) داده شد.
    """
    r = _reserve(phrase_norm, uid)
    if r["result"] != "ok":
        if r["result"] in ("full", "none"):
            _bust()
        return r
    _bust()
    c = r["c"]
    out = _apply_rewards(c, uid)
    status = "partial" if out["errors"] else "ok"
    db_exec("UPDATE gift_claims SET status=?, detail=? WHERE id=?", (status, _detail(out)[:900], r["claim_id"]))
    audit(uid, "gift_claim", uid, f"campaign={c['id']} rank={r['rank']} {status}")
    r["out"] = out
    r["status"] = status
    return r


def _claim_text(c, r) -> str:
    out = r["out"]
    lines = ["🎉 <b>تبریک! هدیه‌ات رو گرفتی</b> 🎁", ""]
    if out["wallet"]:
        lines.append(f"💰 <b>{_money(out['wallet'])} تومان</b> به کیف پولت اضافه شد"
                     + (f" (موجودی: {_money(out['balance'])} تومان)" if out["balance"] is not None else ""))
    if out["days"]:
        lines.append(f"📅 <b>{_fa(out['days'])} روز</b> استفاده‌ی رایگان از ربات اضافه شد"
                     + (f" — تا {bot_core.jdt(out['ends'])}" if out["ends"] else ""))
    if out["medals_new"]:
        try:
            import medals
            lab = "، ".join(medals._label(BY_KEY[k]) for k in out["medals_new"][:10])
        except Exception:
            lab = "، ".join(BY_KEY[k]["name"] for k in out["medals_new"][:10])
        more = len(out["medals_new"]) - 10
        lines.append(f"🏅 <b>{_fa(len(out['medals_new']))} مدال</b> گرفتی: {lab}" + (f" و {_fa(more)} مدال دیگر" if more > 0 else ""))
    if out["medals_had"]:
        lines.append(f"ℹ️ {_fa(len(out['medals_had']))} مدالِ دیگر را از قبل داشتی.")
    if out["voucher"]:
        lines.append(f"🤖 <b>یک ربات رایگان</b> گرفتی ({_product_title(out['voucher'])})\n"
                     "   هر وقت خواستی از «🤖 ساخت ربات من» بسازش؛ مهلت ندارد.")
    if out["errors"]:
        lines.append("\n⚠️ در دادنِ بخشی از جایزه مشکلی پیش آمد؛ ادمین‌ها خبردار شدند و حلش می‌کنند.")
    lines.append(f"\n🏁 تو نفر <b>{_fa(r['rank'])}</b> از <b>{_fa(c['max_claims'])}</b> بودی.")
    return "\n".join(lines)


# =========================
# پشتیبان‌گیری (اکسل)
# =========================
# سلول خالی در اکسل موقع خواندن None می‌شود؛ مقدار پیش‌فرض ستون را جایگزین می‌کنیم
_RESTORE_DEFAULTS = {"phrase": "", "phrase_norm": "", "max_claims": 10, "claimed": 0, "wallet_amount": 0,
                     "days": 0, "medal_keys": "", "voucher_product": "", "status": "draft",
                     "created_at": "", "finished_at": "", "claimed_at": "", "detail": "",
                     "product": "any", "used_at": ""}


def add_sheets(wb):
    for name, (headers, _) in _TABLES.items():
        ws = wb.create_sheet(name)
        ws.append(headers)
        for r in db_exec(f"SELECT * FROM {name}", fetchall=True) or []:
            keys = r.keys()
            ws.append([r[h] if h in keys else None for h in headers])


def restore_sheets(wb, merge: bool) -> int:
    """بازیابی هدیه‌ها. ادغامی: ردیف‌های موجود دست‌نخورده. کامل: جایگزین. (سابقه‌ی دریافت‌ها حتماً برمی‌گردد
    تا کسی نتواند بعد از بازیابی دوباره بگیرد.)"""
    restored = 0
    for name, (headers, keycols) in _TABLES.items():
        if name not in wb.sheetnames:
            continue
        ws = wb[name]
        hdr = [c.value for c in ws[1]]
        if not merge:
            db_exec(f"DELETE FROM {name}")
        cols = [h for h in hdr if h in headers]
        for row in ws.iter_rows(min_row=2, values_only=True):
            if not row or all(v is None for v in row):
                continue
            rec = dict(zip(hdr, row))
            if any(rec.get(k) is None for k in keycols):
                continue
            where = " AND ".join(f"{k}=?" for k in keycols)
            if merge and db_exec(f"SELECT 1 FROM {name} WHERE {where}", tuple(rec[k] for k in keycols), fetchone=True):
                continue
            vals = tuple(_RESTORE_DEFAULTS.get(c, None) if rec.get(c) is None else rec.get(c) for c in cols)
            db_exec(f"INSERT OR IGNORE INTO {name} ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", vals)
            restored += 1
    db_exec("UPDATE gift_campaigns SET claimed=(SELECT COUNT(*) FROM gift_claims WHERE campaign_id=gift_campaigns.id)")
    _bust()
    return restored


# =========================
# متن‌ها و کیبوردهای ادمین
# =========================
def _reward_lines(c) -> List[str]:
    lines = []
    if int(c["wallet_amount"] or 0) > 0:
        lines.append(f"💰 اعتبار کیف پول: <b>{_money(c['wallet_amount'])}</b> تومان")
    if int(c["days"] or 0) > 0:
        lines.append(f"📅 استفاده‌ی رایگان: <b>{_fa(c['days'])}</b> روز")
    mk = medal_keys(c)
    if mk:
        try:
            import medals
            lab = "، ".join(medals._label(BY_KEY[k]) for k in mk[:6])
        except Exception:
            lab = "، ".join(BY_KEY[k]["name"] for k in mk[:6])
        lines.append(f"🏅 مدال: <b>{_fa(len(mk))}</b> عدد — {lab}" + (" …" if len(mk) > 6 else ""))
    if c["voucher_product"]:
        lines.append(f"🤖 ربات رایگان: {_product_title(c['voucher_product'])}")
    return lines


def _home_text() -> str:
    n_active = db_exec("SELECT COUNT(*) AS c FROM gift_campaigns WHERE status='active'", fetchone=True)["c"]
    tot = db_exec("SELECT COUNT(*) AS c FROM gift_claims", fetchone=True)["c"]
    return ("🎁 <b>هدیه‌ها</b>\n\n"
            "هر کمپین = یک <b>متن مخصوص</b> + <b>تعداد نفرات</b> + <b>جایزه</b>.\n"
            "عضوها متن را <b>دقیق</b> در ربات می‌نویسند و جایزه خودکار داده می‌شود "
            "(اول‌آمده‌ها؛ هر نفر فقط یک بار).\n\n"
            f"🟢 کمپین فعال: <b>{_fa(n_active)}</b> · 🎖 مجموع دریافت‌ها: <b>{_fa(tot)}</b>")


def _home_kb():
    kb = types.InlineKeyboardMarkup()
    kb.add(types.InlineKeyboardButton("➕ کمپین هدیه‌ی جدید", callback_data="gf:new"))
    rows = db_exec("SELECT * FROM gift_campaigns ORDER BY (status='active') DESC, id DESC LIMIT ?",
                   (LIST_LIMIT,), fetchall=True) or []
    for c in rows:
        kb.add(types.InlineKeyboardButton(
            f"{_STATUS_DOT.get(c['status'], '')} «{c['phrase'][:24]}» · {_fa(c['claimed'])}/{_fa(c['max_claims'])}",
            callback_data=f"gf:v:{c['id']}"))
    kb.add(types.InlineKeyboardButton("🔄 به‌روزرسانی", callback_data="gf:home"))
    return kb


def _campaign_text(c) -> str:
    left = max(0, int(c["max_claims"]) - int(c["claimed"]))
    rl = _reward_lines(c)
    t = (f"🎁 <b>کمپین #{_fa(c['id'])}</b> — {_STATUS_LABEL.get(c['status'], c['status'])}\n\n"
         f"✍️ متن: «<code>{_esc(c['phrase'])}</code>»\n"
         f"👥 ظرفیت: <b>{_fa(c['claimed'])}</b> از <b>{_fa(c['max_claims'])}</b> نفر گرفته‌اند ({_fa(left)} نفر مانده)\n\n"
         "🎯 <b>جایزه‌ی هر نفر:</b>\n" + ("\n".join(rl) if rl else "— هنوز چیزی تعیین نشده —"))
    if int(c["claimed"]) > 0:
        t += "\n\n🔒 چون دریافت شروع شده، متن و جایزه قفل است؛ فقط «تعداد نفرات» را می‌توانی بیشتر کنی."
    elif c["status"] in ("draft", "paused"):
        t += "\n\n<i>وقتی آماده شد «فعال‌سازی» را بزن تا اعضا بتوانند بگیرند.</i>"
    return t


def _campaign_kb(c):
    cid = c["id"]
    kb = types.InlineKeyboardMarkup(row_width=2)
    if c["status"] == "active":
        kb.add(types.InlineKeyboardButton("⏸ توقف موقت", callback_data=f"gf:act:{cid}"))
    elif c["status"] in ("draft", "paused"):
        kb.add(types.InlineKeyboardButton("🟢 فعال‌سازی", callback_data=f"gf:act:{cid}"))
    locked = int(c["claimed"]) > 0 or c["status"] == "done"
    if not locked:
        kb.row(types.InlineKeyboardButton("✍️ تغییر متن", callback_data=f"gf:e:{cid}:phrase"),
               types.InlineKeyboardButton("👥 تعداد نفرات", callback_data=f"gf:e:{cid}:max"))
        kb.row(types.InlineKeyboardButton("💰 اعتبار کیف پول", callback_data=f"gf:e:{cid}:wallet"),
               types.InlineKeyboardButton("📅 روز رایگان", callback_data=f"gf:e:{cid}:days"))
        kb.row(types.InlineKeyboardButton("🏅 مدال‌ها", callback_data=f"gf:m:{cid}"),
               types.InlineKeyboardButton("🤖 ربات رایگان", callback_data=f"gf:vp:{cid}"))
    else:
        kb.add(types.InlineKeyboardButton("👥 تغییر تعداد نفرات", callback_data=f"gf:e:{cid}:max"))
    kb.add(types.InlineKeyboardButton(f"📋 دریافت‌کننده‌ها ({_fa(c['claimed'])})", callback_data=f"gf:u:{cid}:0"))
    if c["status"] != "done" and int(c["claimed"]) > 0:
        kb.add(types.InlineKeyboardButton("🔒 بستن کمپین", callback_data=f"gf:end:{cid}"))
    if int(c["claimed"]) == 0:
        kb.add(types.InlineKeyboardButton("🗑 حذف کمپین", callback_data=f"gf:d:{cid}"))
    kb.add(types.InlineKeyboardButton("↩️ همه‌ی کمپین‌ها", callback_data="gf:home"))
    return kb


def _medal_sections_view(c):
    chosen = set(medal_keys(c))
    kb = types.InlineKeyboardMarkup(row_width=2)
    btns = []
    for si, (sid, emoji, title) in enumerate(SECTIONS):
        n = sum(1 for m in MEDALS if m["section"] == sid and m["key"] in chosen)
        btns.append(types.InlineKeyboardButton(f"{emoji} {title}" + (f" ({_fa(n)})" if n else ""),
                                               callback_data=f"gf:ms:{c['id']}:{si}:0"))
    kb.add(*btns)
    if chosen:
        kb.add(types.InlineKeyboardButton("🧹 پاک‌کردن همه‌ی انتخاب‌ها", callback_data=f"gf:mc:{c['id']}"))
    kb.add(types.InlineKeyboardButton("✔️ تمام", callback_data=f"gf:v:{c['id']}"))
    text = (f"🏅 <b>مدال‌های هدیه</b>\n\nیک بخش را باز کن و مدال‌ها را تیک بزن.\n"
            f"انتخاب‌شده: <b>{_fa(len(chosen))}</b> از حداکثر {_fa(MAX_MEDALS)}\n"
            "<i>مدال‌هایی که کاربر از قبل دارد دوباره داده نمی‌شود.</i>")
    return text, kb


def _medal_section_view(c, si: int, page: int):
    sid, emoji, title = SECTIONS[si]
    items = [(i, m) for i, m in enumerate(MEDALS) if m["section"] == sid]
    pages = max(1, (len(items) + PAGE - 1) // PAGE)
    page = max(0, min(page, pages - 1))
    chosen = set(medal_keys(c))
    try:
        import medals
        lab = medals._label
    except Exception:
        lab = lambda m: m["name"]
    kb = types.InlineKeyboardMarkup(row_width=1)
    lines = [f"{emoji} <b>{title}</b> — انتخاب‌شده در کل: <b>{_fa(len(chosen))}</b>/{_fa(MAX_MEDALS)}\n"]
    for i, m in items[page * PAGE:(page + 1) * PAGE]:
        on = m["key"] in chosen
        lines.append(f"{'✅' if on else '⬜'} {lab(m)} <i>({TIERS[m['tier']]['name']})</i> — {m['desc']}")
        kb.add(types.InlineKeyboardButton(f"{'✅' if on else '⬜'} {lab(m)}",
                                          callback_data=f"gf:mt:{c['id']}:{i}:{si}:{page}"))
    nav = []
    if page > 0:
        nav.append(types.InlineKeyboardButton("◀️", callback_data=f"gf:ms:{c['id']}:{si}:{page - 1}"))
    nav.append(types.InlineKeyboardButton(f"{_fa(page + 1)}/{_fa(pages)}", callback_data="gf:noop"))
    if page < pages - 1:
        nav.append(types.InlineKeyboardButton("▶️", callback_data=f"gf:ms:{c['id']}:{si}:{page + 1}"))
    kb.row(*nav)
    kb.add(types.InlineKeyboardButton("↩️ بخش‌ها", callback_data=f"gf:m:{c['id']}"))
    return "\n".join(lines), kb


def _voucher_view(c):
    kb = types.InlineKeyboardMarkup(row_width=1)
    cur = c["voucher_product"] or ""
    mark = lambda v: "◉" if cur == v else "○"
    kb.add(types.InlineKeyboardButton(f"{mark('')} بدون ربات رایگان", callback_data=f"gf:vps:{c['id']}:none"))
    for pid, pr in _products().items():
        kb.add(types.InlineKeyboardButton(f"{mark(pid)} {pr['emoji']} {pr['title']}", callback_data=f"gf:vps:{c['id']}:{pid}"))
    kb.add(types.InlineKeyboardButton(f"{mark('any')} 🎁 هر کدام (خودش انتخاب کند)", callback_data=f"gf:vps:{c['id']}:any"))
    kb.add(types.InlineKeyboardButton("↩️ بازگشت", callback_data=f"gf:v:{c['id']}"))
    text = ("🤖 <b>ربات رایگان</b>\n\nبه هر نفر یک «کوپن ربات رایگان» داده می‌شود؛ هر وقت خواست از «🤖 ساخت ربات من» "
            "(با ارسال توکن) آن را می‌سازد، بدون پرداخت و بدون مهلت. اشتراکش مثل رباتِ خریداری‌شده ۱ سال است.\n\n"
            "کوپن برای کدام ربات باشد؟")
    return text, kb


def _recipients_view(c, page: int):
    size = 10
    total = int(db_exec("SELECT COUNT(*) AS c FROM gift_claims WHERE campaign_id=?", (c["id"],), fetchone=True)["c"])
    pages = max(1, (total + size - 1) // size)
    page = max(0, min(page, pages - 1))
    rows = db_exec("SELECT * FROM gift_claims WHERE campaign_id=? ORDER BY id LIMIT ? OFFSET ?",
                   (c["id"], size, page * size), fetchall=True) or []
    lines = [f"📋 <b>دریافت‌کننده‌های «{_esc(c['phrase'])}»</b> ({_fa(total)} نفر)\n"]
    for i, r in enumerate(rows, start=page * size + 1):
        mark = " ⚠️" if r["status"] != "ok" else ""
        lines.append(f"{_fa(i)}. {_user_html(int(r['user_id']))} · <code>{r['user_id']}</code> · "
                     f"{bot_core.to_jalali_str(str(r['claimed_at'])[:10])}{mark}")
        if r["status"] == "partial":
            lines.append(f"   <i>{_esc(r['detail'])[:160]}</i>")
    if not rows:
        lines.append("— هنوز کسی نگرفته —")
    kb = types.InlineKeyboardMarkup()
    nav = []
    if page > 0:
        nav.append(types.InlineKeyboardButton("◀️", callback_data=f"gf:u:{c['id']}:{page - 1}"))
    if page < pages - 1:
        nav.append(types.InlineKeyboardButton("▶️", callback_data=f"gf:u:{c['id']}:{page + 1}"))
    if nav:
        kb.row(*nav)
    kb.add(types.InlineKeyboardButton("↩️ بازگشت", callback_data=f"gf:v:{c['id']}"))
    return "\n".join(lines), kb


_FIELD_PROMPT = {
    "phrase": "✍️ متن جدید را بفرست (کاربر باید دقیقاً همین را بنویسد):",
    "max": f"👥 چند نفر بتوانند بگیرند؟ (عدد ۱ تا {_fa(f'{MAX_CLAIMS:,}')})",
    "wallet": f"💰 اعتبار کیف پول برای هر نفر چند تومان؟ (۰ = بدون اعتبار، حداکثر {_money(MAX_WALLET)})",
    "days": f"📅 چند روز استفاده‌ی رایگان به هر نفر داده شود؟ (۰ = هیچ، حداکثر {_fa(MAX_DAYS)})",
}


# =========================
# ثبت هندلرها
# =========================
def register_gift_handlers(bot_instance):
    def _private(m):
        return getattr(m.chat, "type", "") == "private"

    def _err(chat_id, e):
        print(f"gifts error: {e!r}")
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

    def _show_campaign(chat_id, cid, call=None, prefix=""):
        c = get_campaign(cid)
        if not c:
            bot_instance.send_message(chat_id, "❌ کمپین پیدا نشد.")
            return
        text = prefix + _campaign_text(c)
        if call is not None:
            _edit(call, text, _campaign_kb(c))
        else:
            bot_instance.send_message(chat_id, text, reply_markup=_campaign_kb(c))

    # ---------- ورودی ادمین: دکمه‌ی پنل + stateها
    def _admin_text(m):
        try:
            if _is_child() or not _private(m) or not m.from_user:
                return False
            t = normalize_text(m.text or "")
            if t == _GIFT_BTN:
                return is_admin(m.from_user.id)
            st = get_state(m.from_user.id)
            if not (st and st["state"].startswith("gift_adm_")):
                return False
            if t.startswith("/") and t.split()[0].split("@")[0] != "/cancel":
                clear_state(m.from_user.id)
                return False
            return True
        except Exception:
            return False

    @bot_instance.message_handler(content_types=["text"], func=_admin_text)
    def on_admin_text(message):
        try:
            uid, chat_id = message.from_user.id, message.chat.id
            if not is_admin(uid):
                return
            raw = message.text or ""
            text = normalize_text(raw)
            st = get_state(uid)
            state = (st or {}).get("state", "")
            if state.startswith("gift_adm_") and text.split()[0].split("@")[0] in ("/cancel", "↩️ انصراف"):
                clear_state(uid)
                bot_instance.send_message(chat_id, "✅ لغو شد.", reply_markup=bot_core.admin_kb())
                return
            if text == _GIFT_BTN:
                clear_state(uid)
                bot_instance.send_message(chat_id, _home_text(), reply_markup=_home_kb())
                return
            data = (st or {}).get("data") or {}
            if state == "gift_adm_newphrase":
                ok, res = validate_phrase(raw)
                if not ok:
                    bot_instance.send_message(chat_id, f"❌ {res}\nمتن دیگری بفرست یا /cancel.")
                    return
                cid = create_campaign(raw, uid)
                clear_state(uid)
                _show_campaign(chat_id, cid, prefix="✅ کمپین ساخته شد. حالا تعداد نفرات و جایزه را تعیین کن.\n\n")
                return
            if state == "gift_adm_phrase":
                cid = int(data.get("cid", 0))
                ok, msg = update_field(cid, "phrase", raw)
                if not ok:
                    bot_instance.send_message(chat_id, f"❌ {msg}\nمتن دیگری بفرست یا /cancel.")
                    return
                clear_state(uid)
                _show_campaign(chat_id, cid, prefix="✅ ذخیره شد.\n\n")
                return
            if state == "gift_adm_num":
                cid, field = int(data.get("cid", 0)), data.get("field", "")
                v = _parse_int(text)
                if v is None:
                    bot_instance.send_message(chat_id, "❌ یک عدد بفرست.\nبرای لغو: /cancel")
                    return
                ok, msg = update_field(cid, field, v)
                if not ok:
                    bot_instance.send_message(chat_id, f"❌ {msg}\nعدد دیگری بفرست یا /cancel.")
                    return
                clear_state(uid)
                _show_campaign(chat_id, cid, prefix="✅ ذخیره شد.\n\n")
                return
        except Exception as e:
            _err(message.chat.id, e)

    # ---------- کالبک‌های ادمین
    @bot_instance.callback_query_handler(func=lambda c: (c.data or "").startswith("gf:"))
    def on_cb(call):
        try:
            uid = call.from_user.id
            parts = call.data.split(":")
            act = parts[1] if len(parts) > 1 else ""

            if act == "mybot":            # دکمه‌ی پیام هدیه‌ی کاربر
                bot_instance.answer_callback_query(call.id)
                import bot_factory
                bot_instance.send_message(call.message.chat.id, bot_factory._intro_text(uid),
                                          reply_markup=bot_factory._intro_kb(uid))
                return
            if act == "noop":
                bot_instance.answer_callback_query(call.id)
                return
            if not is_admin(uid):
                bot_instance.answer_callback_query(call.id, "⛔ فقط ادمین.", show_alert=True)
                return

            def cid_():
                return int(parts[2])

            if act == "home":
                bot_instance.answer_callback_query(call.id)
                _edit(call, _home_text(), _home_kb())
            elif act == "new":
                bot_instance.answer_callback_query(call.id)
                set_state(uid, "gift_adm_newphrase", {})
                bot_instance.send_message(
                    call.message.chat.id,
                    "✍️ <b>متن هدیه</b> را بفرست — همان چیزی که عضو باید <b>دقیق</b> در ربات بنویسد.\n"
                    "مثال: <code>سلام</code> یا <code>درود بر تو</code>\n\n"
                    "• فاصله‌ی اول/آخر و «ي/ك» عربی فرقی نمی‌کند؛ بقیه‌ی حروف باید یکی باشد.\n"
                    "• هر متنی که کوتاه و رایج باشد (مثل «سلام») تا وقتی کمپین فعال است توسط همه خوردنش جایزه می‌دهد؛ "
                    "بعد از پرشدن ظرفیت دیگر واکنشی ندارد.\n\nبرای لغو: /cancel",
                    reply_markup=types.ReplyKeyboardRemove())
            elif act == "v":
                bot_instance.answer_callback_query(call.id)
                clear_state(uid)
                _show_campaign(call.message.chat.id, cid_(), call)
            elif act == "act":
                c = get_campaign(cid_())
                if not c:
                    bot_instance.answer_callback_query(call.id, "پیدا نشد.", show_alert=True)
                    return
                ok, msg = set_status(c["id"], "paused" if c["status"] == "active" else "active", uid)
                if not ok:
                    bot_instance.answer_callback_query(call.id, "❌ " + msg, show_alert=True)
                    return
                bot_instance.answer_callback_query(call.id, "✅")
                _show_campaign(call.message.chat.id, c["id"], call)
            elif act == "e":
                cid, field = cid_(), parts[3]
                c = get_campaign(cid)
                if not c:
                    bot_instance.answer_callback_query(call.id, "پیدا نشد.", show_alert=True)
                    return
                if field != "max" and (int(c["claimed"]) > 0 or c["status"] == "done"):
                    bot_instance.answer_callback_query(call.id, "🔒 بعد از اولین دریافت قابل تغییر نیست.", show_alert=True)
                    return
                bot_instance.answer_callback_query(call.id)
                if field == "phrase":
                    set_state(uid, "gift_adm_phrase", {"cid": cid})
                else:
                    set_state(uid, "gift_adm_num", {"cid": cid, "field": field})
                bot_instance.send_message(call.message.chat.id, _FIELD_PROMPT.get(field, "مقدار را بفرست:") + "\n\nبرای لغو: /cancel")
            elif act == "m":
                c = get_campaign(cid_())
                if not c or int(c["claimed"]) > 0:
                    bot_instance.answer_callback_query(call.id, "🔒 قابل تغییر نیست.", show_alert=True)
                    return
                bot_instance.answer_callback_query(call.id)
                text, kb = _medal_sections_view(c)
                _edit(call, text, kb)
            elif act == "ms":
                c = get_campaign(cid_())
                if not c or int(c["claimed"]) > 0:
                    bot_instance.answer_callback_query(call.id, "🔒 قابل تغییر نیست.", show_alert=True)
                    return
                bot_instance.answer_callback_query(call.id)
                text, kb = _medal_section_view(c, int(parts[3]), int(parts[4]))
                _edit(call, text, kb)
            elif act == "mt":
                cid, mi, si, pg = cid_(), int(parts[3]), int(parts[4]), int(parts[5])
                c = get_campaign(cid)
                if not c or int(c["claimed"]) > 0 or not (0 <= mi < len(MEDALS)):
                    bot_instance.answer_callback_query(call.id, "🔒 قابل تغییر نیست.", show_alert=True)
                    return
                key = MEDALS[mi]["key"]
                keys = medal_keys(c)
                if key in keys:
                    keys.remove(key)
                else:
                    if len(keys) >= MAX_MEDALS:
                        bot_instance.answer_callback_query(call.id, f"حداکثر {_fa(MAX_MEDALS)} مدال.", show_alert=True)
                        return
                    keys.append(key)
                update_field(cid, "medals", keys)
                bot_instance.answer_callback_query(call.id)
                text, kb = _medal_section_view(get_campaign(cid), si, pg)
                _edit(call, text, kb)
            elif act == "mc":
                c = get_campaign(cid_())
                if not c or int(c["claimed"]) > 0:
                    bot_instance.answer_callback_query(call.id, "🔒 قابل تغییر نیست.", show_alert=True)
                    return
                update_field(c["id"], "medals", [])
                bot_instance.answer_callback_query(call.id, "پاک شد")
                text, kb = _medal_sections_view(get_campaign(c["id"]))
                _edit(call, text, kb)
            elif act == "vp":
                c = get_campaign(cid_())
                if not c or int(c["claimed"]) > 0:
                    bot_instance.answer_callback_query(call.id, "🔒 قابل تغییر نیست.", show_alert=True)
                    return
                bot_instance.answer_callback_query(call.id)
                text, kb = _voucher_view(c)
                _edit(call, text, kb)
            elif act == "vps":
                cid, p = cid_(), parts[3]
                ok, msg = update_field(cid, "voucher", "" if p == "none" else p)
                if not ok:
                    bot_instance.answer_callback_query(call.id, "❌ " + msg, show_alert=True)
                    return
                bot_instance.answer_callback_query(call.id, "✅")
                text, kb = _voucher_view(get_campaign(cid))
                _edit(call, text, kb)
            elif act == "u":
                c = get_campaign(cid_())
                if not c:
                    bot_instance.answer_callback_query(call.id, "پیدا نشد.", show_alert=True)
                    return
                bot_instance.answer_callback_query(call.id)
                text, kb = _recipients_view(c, int(parts[3]))
                _edit(call, text, kb)
            elif act == "end":
                c = get_campaign(cid_())
                if not c:
                    bot_instance.answer_callback_query(call.id, "پیدا نشد.", show_alert=True)
                    return
                if len(parts) > 3 and parts[3] == "y":
                    set_status(c["id"], "done", uid)
                    bot_instance.answer_callback_query(call.id, "🔒 بسته شد")
                    _show_campaign(call.message.chat.id, c["id"], call)
                else:
                    bot_instance.answer_callback_query(call.id)
                    kb = types.InlineKeyboardMarkup()
                    kb.row(types.InlineKeyboardButton("✅ بله، ببند", callback_data=f"gf:end:{c['id']}:y"),
                           types.InlineKeyboardButton("↩️ نه", callback_data=f"gf:v:{c['id']}"))
                    _edit(call, f"🔒 کمپین «{_esc(c['phrase'])}» بسته شود؟\n"
                                "دیگر کسی نمی‌تواند بگیرد (و دوباره باز نمی‌شود). سابقه‌ی دریافت‌ها می‌ماند.", kb)
            elif act == "d":
                c = get_campaign(cid_())
                if not c:
                    bot_instance.answer_callback_query(call.id, "پیدا نشد.", show_alert=True)
                    return
                if len(parts) > 3 and parts[3] == "y":
                    ok, msg = delete_campaign(c["id"], uid)
                    if not ok:
                        bot_instance.answer_callback_query(call.id, "❌ " + msg, show_alert=True)
                        return
                    bot_instance.answer_callback_query(call.id, "🗑 حذف شد")
                    _edit(call, _home_text(), _home_kb())
                else:
                    bot_instance.answer_callback_query(call.id)
                    kb = types.InlineKeyboardMarkup()
                    kb.row(types.InlineKeyboardButton("🗑 بله، حذف", callback_data=f"gf:d:{c['id']}:y"),
                           types.InlineKeyboardButton("↩️ نه", callback_data=f"gf:v:{c['id']}"))
                    _edit(call, f"🗑 کمپین «{_esc(c['phrase'])}» حذف شود؟", kb)
            else:
                bot_instance.answer_callback_query(call.id)
        except Exception as e:
            try:
                bot_instance.answer_callback_query(call.id)
            except Exception:
                pass
            _err(call.message.chat.id, e)

    # ---------- دریافت هدیه توسط کاربر (نوشتن متن دقیق در پیوی)
    def _is_claim_text(m):
        try:
            if _is_child() or not _private(m) or not m.from_user or not m.text:
                return False
            if m.text.startswith("/"):
                return False
            if norm_phrase(m.text) not in active_phrases():
                return False
            st = get_state(m.from_user.id)
            return not (st and st.get("state"))        # وسط یک مرحله (گزارش و ...) نباشد
        except Exception:
            return False

    @bot_instance.message_handler(content_types=["text"], func=_is_claim_text)
    def on_claim(message):
        try:
            uid, chat_id = message.from_user.id, message.chat.id
            if not bot_core.access_gate(message):
                return
            r = claim(uid, norm_phrase(message.text))
            res = r["result"]
            if res == "ok":
                c = r["c"]
                kb = None
                if r["out"]["voucher"]:
                    kb = types.InlineKeyboardMarkup()
                    kb.add(types.InlineKeyboardButton("🤖 ساخت ربات من", callback_data="gf:mybot"))
                bot_instance.send_message(chat_id, _claim_text(c, r), reply_markup=kb)
                if r["out"]["medals_new"]:
                    try:
                        import medals
                        medals.on_activity(uid)        # شاید مدال «کلکسیونر» هم باز شود
                    except Exception:
                        pass
                if r["status"] == "partial":
                    bot_core._notify_admins(
                        f"⚠️ <b>هدیه‌ی ناقص</b>\nکمپین «{_esc(c['phrase'])}» · کاربر {_user_html(uid)} (<code>{uid}</code>)\n"
                        f"<code>{_esc(_detail(r['out']))[:600]}</code>\n"
                        "بخشی از جایزه داده نشد؛ دستی جبران کن (کیف پول/مدال/عضویت).")
                if r.get("done"):
                    bot_core._notify_admins(
                        f"🎁 کمپین «{_esc(c['phrase'])}» با {_fa(c['max_claims'])} نفر <b>تکمیل و بسته شد</b> ✅")
            elif res == "dup":
                bot_instance.send_message(chat_id, "ℹ️ این هدیه را قبلاً گرفته‌ای؛ هر نفر فقط یک بار می‌تواند. 🙂")
            elif res == "full":
                bot_instance.send_message(chat_id, "😔 ظرفیت این هدیه تکمیل شد. دفعه‌ی بعد زودتر بنویس!")
            # none: بی‌صدا (کمپین بسته یا متوقف شد؛ پیام عادی است)
        except Exception as e:
            _err(message.chat.id, e)
