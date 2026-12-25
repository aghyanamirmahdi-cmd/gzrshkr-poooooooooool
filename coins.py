# -*- coding: utf-8 -*-
"""
سکه: ارزش، موجودی، تاریخچه و تبدیل دوطرفه با کیف پول (فقط ربات مادر). دستور: /coins

مدل ارزش (همه را ادمین تعیین می‌کند: «💰 کیف پول‌ها» ← «🪙 سکه و ارزش آن»):
  coin_value        ارزش هر سکه (تومان)؛ قیمت خرید سکه همین است
  coin_sell_fee     کارمزد تبدیل سکه به پول (۰ تا ۱۰۰ درصد)
                    مبلغ فروش = ارزش منهای کارمزد؛ پس هیچ‌وقت از قیمت خرید بیشتر نمی‌شود
  coin_buy_on       خرید سکه با کیف پول روشن/خاموش
  coin_sell_on      فروش سکه به کیف پول روشن/خاموش
  coin_daily_sell   سقف سکه‌ی قابل فروش هر کاربر در روز
  coin_auto_reward  پاداش خودکار آزمون (تومان به‌ازای هر سکه)؛ وقتی فروش روشن است اعمال نمی‌شود

جاها:
  تنظیمات  → جدول exam_settings
  موجودی   → exam_user_stats.coins
  تاریخچه  → coin_tx  (هر تغییر سکه یک ردیف)

این ماژول هنگام import به bot_core و telebot نیاز ندارد (تا منطقش جدا تست شود).
"""
import html
import sqlite3
import threading
import time
from typing import NamedTuple

MAX_VALUE = 1_000_000             # سقف ارزش هر سکه (تومان)
MAX_COINS = 1_000_000
MAX_AMOUNT = 999_999_999          # همان سقف هر تراکنش کیف پول
LEAGUE_FEE_DEFAULT = 10           # سکه‌ی لازم برای راه‌اندازی لیگ گروهی
VIP_COINS = 30                    # موجودی هر عضو VIP یک بار تا این عدد پر می‌شود
_FA = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")
_EN = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")

# کلید → (برچسب، کمینه، بیشینه، متن درخواست از ادمین)
FIELDS = {
    "coin_value": ("ارزش هر سکه", 0, MAX_VALUE, "ارزش هر سکه را به تومان بفرست (۰ = تبدیل خاموش)."),
    "coin_sell_fee": ("کارمزد فروش", 0, 100, "کارمزد تبدیل سکه به پول را به درصد بفرست (۰ تا ۱۰۰)."),
    "coin_daily_sell": ("سقف فروش روزانه", 0, MAX_COINS, "هر کاربر روزی حداکثر چند سکه بفروشد؟"),
    "coin_auto_reward": ("پاداش خودکار آزمون", 0, MAX_VALUE,
                         "به‌ازای هر سکه‌ی آزمون چند تومان خودکار به کیف پول برود؟ (۰ = خاموش)"),
    "coin_buy_on": ("خرید سکه", 0, 1, ""),
    "coin_sell_on": ("فروش سکه", 0, 1, ""),
    "coin_league_fee": ("هزینه‌ی لیگ گروهی", 0, MAX_COINS,
                        "راه‌اندازی هر لیگ گروهی چند سکه لازم داشته باشد؟ (۰ = رایگان)"),
}

KIND_LABEL = {
    "exam": "🧪 پاداش آزمون",
    "buy": "💵 ➜ 🪙 خرید سکه",
    "sell": "🪙 ➜ 💵 فروش سکه",
    "admin": "👤 تغییر توسط ادمین",
    "weekly": "🏅 جایزه‌ی هفتگی",
    "exam_removed": "🗑 برداشتن سکه‌ی آزمون حذف‌شده",
    "league": "🏟 جایزه‌ی لیگ مسابقه",
    "league_fee": "🏟 هزینه‌ی راه‌اندازی لیگ",
    "vip_gift": "💎 هدیه‌ی سکه‌ی VIP",
}


class CoinError(Exception):
    pass


class Config(NamedTuple):
    value: int
    sell_fee: int
    buy_on: int
    sell_on: int
    daily_sell: int
    auto_reward: int

    @property
    def buy_price(self) -> int:
        """تومانی که کاربر برای خرید هر سکه می‌دهد؛ ۰ = خاموش."""
        return self.value if self.buy_on else 0

    @property
    def sell_price(self) -> int:
        """تومانی که کاربر بابت فروش هر سکه می‌گیرد؛ ۰ = خاموش."""
        return self.value * (100 - self.sell_fee) // 100 if self.sell_on else 0


def fa(n) -> str:
    return str(n).translate(_FA)


def money(n) -> str:
    return fa(f"{int(n):,}").replace(",", "٬")


# =========================
# تنظیمات
# =========================
def _stored(conn, lock) -> dict:
    with lock:
        rows = conn.execute("SELECT key, value FROM exam_settings WHERE key LIKE 'coin!_%' ESCAPE '!'").fetchall()
    out = {}
    for row in rows:
        try:
            out[row[0]] = int(row[1])
        except (TypeError, ValueError):
            out[row[0]] = 0
    return out


def load(conn, lock) -> Config:
    s = _stored(conn, lock)
    if "coin_auto_reward" in s:
        auto = s["coin_auto_reward"]
    else:                                   # مقدار قدیمیِ متغیر محیطی EXAM_WALLET_PER_COIN
        from exam_center import config as exam_cfg
        auto = max(0, exam_cfg.WALLET_PER_COIN)
    daily = s.get("coin_daily_sell", 100)
    if "coin_value" in s:
        return Config(s["coin_value"], s.get("coin_sell_fee", 0), s.get("coin_buy_on", 0),
                      s.get("coin_sell_on", 0), daily, auto)
    # تنظیمات v107 (دو نرخ جدا). کارمزد رو به بالا گرد می‌شود تا مبلغ فروش از قبل بیشتر نشود.
    buy, sell = s.get("coin_buy", 0), s.get("coin_sell", 0)
    fee = ((buy - sell) * 100 + buy - 1) // buy if buy > 0 and 0 < sell < buy else 0
    return Config(buy or sell, fee, int(buy > 0), int(sell > 0), daily, auto)


def league_fee(conn, lock) -> int:
    return _stored(conn, lock).get("coin_league_fee", LEAGUE_FEE_DEFAULT)


def save(conn, lock, key: str, number: int) -> Config:
    """یک تنظیم را عوض می‌کند و همه‌ی تنظیمات را یک‌جا ذخیره می‌کند."""
    if key not in FIELDS:
        raise CoinError("تنظیم ناشناخته.")
    label, low, high, _ = FIELDS[key]
    if not low <= number <= high:
        raise CoinError(f"{label} باید بین {money(low)} و {money(high)} باشد.")
    if key == "coin_league_fee":            # مستقل از تنظیمات تبدیل
        with lock:
            conn.execute("INSERT OR REPLACE INTO exam_settings (key, value) VALUES (?,?)", (key, str(number)))
            conn.commit()
        return load(conn, lock)
    values = dict(zip(("coin_value", "coin_sell_fee", "coin_buy_on", "coin_sell_on",
                       "coin_daily_sell", "coin_auto_reward"), load(conn, lock)))
    values[key] = number
    if key in ("coin_buy_on", "coin_sell_on") and number and not values["coin_value"]:
        raise CoinError("اول ارزش سکه را تعیین کن.")
    with lock:
        conn.executemany("INSERT OR REPLACE INTO exam_settings (key, value) VALUES (?,?)",
                         [(k, str(v)) for k, v in values.items()])
        conn.commit()
    return load(conn, lock)


# =========================
# قوانین گرفتن سکه از آزمون
# =========================
# کلید → (برچسب، بیشینه، نام مقدار پیش‌فرض در exam_center/config.py)
RULES = {
    "rule_per_correct": ("سکه‌ی هر پاسخ درست", 1000, "COINS_PER_CORRECT"),
    "rule_bonus_80": ("پاداش درصد ۸۰ و بالاتر", 10_000, "COINS_BONUS_80"),
    "rule_bonus_100": ("پاداش درصد ۱۰۰", 10_000, "COINS_BONUS_100"),
    "rule_daily_cap": ("سقف سکه‌ی روزانه", 100_000, "COINS_DAILY_CAP"),
    # جایزه‌ی هفتگی (۰ = بدون جایزه)
    "rule_week_1": ("جایزه‌ی نفر اول هفته", 100_000, None),
    "rule_week_2": ("جایزه‌ی نفر دوم هفته", 100_000, None),
    "rule_week_3": ("جایزه‌ی نفر سوم هفته", 100_000, None),
}


def rules(ex) -> dict:
    """قوانین فعلی. قفل نمی‌گیرد (ex: cursor یا connection) تا داخل تراکنش تصحیح هم قابل استفاده باشد."""
    from exam_center import config as exam_cfg
    out = {key: getattr(exam_cfg, attr) if attr else 0 for key, (_, _, attr) in RULES.items()}
    for row in ex.execute("SELECT key, value FROM exam_settings WHERE key LIKE 'rule!_%' ESCAPE '!'").fetchall():
        if row[0] in out and str(row[1]).isdecimal():
            out[row[0]] = int(row[1])
    return out


def set_rule(conn, lock, key: str, number: int) -> None:
    if key not in RULES:
        raise CoinError("تنظیم ناشناخته.")
    label, high, _ = RULES[key]
    if not 0 <= number <= high:
        raise CoinError(f"{label} باید بین ۰ و {money(high)} باشد.")
    with lock:
        conn.execute("INSERT OR REPLACE INTO exam_settings (key, value) VALUES (?,?)", (key, str(number)))
        conn.commit()


# =========================
# موجودی و تاریخچه
# =========================
def now_str() -> str:
    from exam_center import config as exam_cfg
    return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(time.time() + exam_cfg.DAY_OFFSET_SEC))


def log(ex, uid: int, delta: int, kind: str, ref: str = "", by=None) -> None:
    """ثبت یک تغییر سکه «بعد از» اعمال آن، داخل همان تراکنش (ex: cursor یا connection)."""
    if not delta:
        return
    after = ex.execute("SELECT coins FROM exam_user_stats WHERE user_id=?", (uid,)).fetchone()
    ex.execute("INSERT INTO coin_tx (user_id, amount, balance_after, kind, ref, created_at, by_admin) "
               "VALUES (?,?,?,?,?,?,?)", (uid, delta, after[0] if after else 0, kind, ref, now_str(), by))


def balance(conn, lock, uid: int) -> int:
    with lock:
        got = conn.execute("SELECT coins FROM exam_user_stats WHERE user_id=?", (uid,)).fetchone()
    return int(got[0]) if got else 0


def total_in_circulation(conn, lock) -> int:
    with lock:
        return int(conn.execute("SELECT COALESCE(SUM(coins),0) FROM exam_user_stats").fetchone()[0])


def adjust(conn, lock, uid: int, delta: int, by=None) -> int:
    """تغییر دستی سکه (کمتر از صفر نمی‌شود)؛ موجودی تازه را برمی‌گرداند."""
    with lock:
        try:
            conn.execute("INSERT OR IGNORE INTO exam_user_stats (user_id) VALUES (?)", (uid,))
            old = conn.execute("SELECT coins FROM exam_user_stats WHERE user_id=?", (uid,)).fetchone()[0]
            new = max(0, old + delta)
            conn.execute("UPDATE exam_user_stats SET coins=? WHERE user_id=?", (new, uid))
            log(conn, uid, new - old, "admin", by=by)
            conn.commit()
        except Exception:
            conn.rollback()
            raise
    return new


def grant_vip(conn, lock, uids) -> list:
    """موجودی هر کاربر را فقط یک بار تا VIP_COINS پر می‌کند (بیشتر از آن دست نمی‌خورد).

    نشانه‌ی «قبلاً گرفته» کنار خود سکه‌ها در exam_settings می‌ماند تا با بک‌آپ برگردد.
    خروجی: کسانی که همین حالا سکه گرفتند."""
    got = []
    with lock:
        done = {r[0] for r in conn.execute("SELECT key FROM exam_settings WHERE key LIKE 'vipgift:%'").fetchall()}
        todo = [u for u in set(uids) if f"vipgift:{u}" not in done]
        if not todo:
            return got
        try:
            for uid in todo:
                conn.execute("INSERT OR IGNORE INTO exam_user_stats (user_id) VALUES (?)", (uid,))
                old = conn.execute("SELECT coins FROM exam_user_stats WHERE user_id=?", (uid,)).fetchone()[0] or 0
                if old < VIP_COINS:
                    conn.execute("UPDATE exam_user_stats SET coins=? WHERE user_id=?", (VIP_COINS, uid))
                    log(conn, uid, VIP_COINS - old, "vip_gift")
                    got.append(uid)
                conn.execute("INSERT OR REPLACE INTO exam_settings (key, value) VALUES (?,?)",
                             (f"vipgift:{uid}", now_str()))
            conn.commit()
        except Exception:
            conn.rollback()
            raise
    return got


def history(conn, lock, uid: int, limit: int = 10) -> list:
    with lock:
        return [tuple(r) for r in conn.execute(
            "SELECT amount, balance_after, kind, created_at FROM coin_tx WHERE user_id=? "
            "ORDER BY id DESC LIMIT ?", (uid, limit)).fetchall()]


# =========================
# تبدیل
# =========================
_SOLD_SQL = "SELECT ref FROM wallet_tx WHERE user_id=? AND kind='coin_sell' AND created_at LIKE ?"


def _sum_refs(rows) -> int:
    return sum(int(r[0].split(":")[1]) for r in rows)


def sold_today(conn, lock, uid: int, today: str) -> int:
    with lock:
        return _sum_refs(conn.execute(_SOLD_SQL, (uid, today + "%")).fetchall())


def convert(conn, lock, apply_locked, today: str, uid: int, direction: str, coins: int, rate: int) -> int:
    """تبدیل اتمیک؛ مبلغ (تومان) را برمی‌گرداند.

    direction: "buy" = کیف پول → سکه ، "sell" = سکه → کیف پول.
    rate همان نرخی است که کاربر دیده؛ اگر در این فاصله عوض شده باشد انجام نمی‌شود."""
    if direction not in ("buy", "sell") or not 1 <= coins <= MAX_COINS:
        raise CoinError("تعداد سکه نامعتبر است.")
    cfg = load(conn, lock)
    current = cfg.buy_price if direction == "buy" else cfg.sell_price
    if current <= 0:
        raise CoinError("این تبدیل فعلاً غیرفعال است.")
    if current != rate:
        raise CoinError("نرخ عوض شده؛ دوباره امتحان کن.")
    amount = coins * rate
    if amount > MAX_AMOUNT:
        raise CoinError("مبلغ بیش از سقف هر تراکنش است.")
    with lock:
        cur = conn.cursor()
        cur.row_factory = sqlite3.Row
        try:
            cur.execute("INSERT OR IGNORE INTO exam_user_stats (user_id) VALUES (?)", (uid,))
            if direction == "sell":
                if cur.execute("SELECT 1 FROM exam_settings WHERE key=?", (f"block:{uid}",)).fetchone():
                    raise CoinError("دسترسی تو به مرکز آزمون مسدود است؛ فروش سکه ممکن نیست.")
                done = _sum_refs(cur.execute(_SOLD_SQL, (uid, today + "%")).fetchall())
                if done + coins > cfg.daily_sell:
                    raise CoinError(f"سقف فروش امروز {money(cfg.daily_sell)} سکه است؛ "
                                    f"امروز {money(done)} تا فروخته‌ای.")
                if cur.execute("UPDATE exam_user_stats SET coins=coins-? WHERE user_id=? AND coins>=?",
                               (coins, uid, coins)).rowcount != 1:
                    raise CoinError("سکه‌ی کافی نداری.")
                apply_locked(cur, uid, amount, "coin_sell", f"coins:{coins}", f"فروش {coins} سکه", None)
                log(cur, uid, -coins, "sell", f"toman:{amount}")
            else:
                try:
                    apply_locked(cur, uid, -amount, "coin_buy", f"coins:{coins}", f"خرید {coins} سکه", None)
                except ValueError as e:
                    if str(e) != "insufficient":
                        raise
                    raise CoinError("موجودی کیف پول کافی نیست.")
                cur.execute("UPDATE exam_user_stats SET coins=coins+? WHERE user_id=?", (coins, uid))
                log(cur, uid, coins, "buy", f"toman:{amount}")
            conn.commit()
        except Exception:
            conn.rollback()
            raise
    return amount


def parse_number(text: str):
    t = (text or "").translate(_EN).strip()
    for junk in (",", "٬", "،", " ", "تومان", "تومن", "%", "٪", "سکه"):
        t = t.replace(junk, "")
    return int(t) if t.isdecimal() and len(t) <= 9 else None


# =========================
# رابط ربات
# =========================
def register_coins(bot, conn, lock) -> None:
    from telebot import types
    import bot_core
    import wallet
    from exam_center.botside import default_access_check

    wallet.init_tables()
    pending = {}       # uid → ("buy"/"sell"، تعداد، نرخ) در انتظار تأیید
    asked = {}         # uid → ("trade", جهت) | ("set", کلید) | ("adj", کاربر)
    STATE = "coins_input"

    def backup():
        threading.Thread(target=bot_core.send_auto_backup, daemon=True).start()

    def say(chat, text, rows=None):
        k = None
        if rows:
            k = types.InlineKeyboardMarkup()
            for r in rows:
                k.row(*[types.InlineKeyboardButton(t, callback_data=d) for t, d in r])
        bot.send_message(chat, text, reply_markup=k, parse_mode="HTML")

    def ask(chat, uid, what, prompt):
        asked[uid] = what
        bot_core.set_state(uid, STATE, {})
        say(chat, prompt + "\n\nبرای لغو: /cancel")

    def home(chat, uid):
        cfg = load(conn, lock)
        have = balance(conn, lock, uid)
        lines = ["🪙 <b>سکه‌های تو</b>\n",
                 f"سکه: <b>{money(have)}</b>",
                 f"کیف پول: <b>{money(wallet.get_balance(uid))}</b> تومان", ""]
        row = []
        if cfg.sell_price:
            left = max(0, cfg.daily_sell - sold_today(conn, lock, uid, bot_core.dt_str()[:10]))
            lines.append(f"فروش: هر سکه ➜ <b>{money(cfg.sell_price)}</b> تومان (امروز تا {money(left)} سکه)")
            row.append(("🪙 ➜ 💵 فروش سکه", "cx:ask:sell"))
        if cfg.buy_price:
            lines.append(f"خرید: هر سکه <b>{money(cfg.buy_price)}</b> تومان")
            row.append(("💵 ➜ 🪙 خرید سکه", "cx:ask:buy"))
        if not row:
            lines.append("تبدیل سکه فعلاً غیرفعال است.")
        say(chat, "\n".join(lines), ([row] if row else []) +
            [[("🧾 تاریخچه‌ی سکه", "cx:hist"), ("💰 کیف پول", "wl:home")]])

    def history_text(uid, title):
        rows = history(conn, lock, uid)
        if not rows:
            return f"{title}\n\nهنوز تغییری ثبت نشده."
        lines = [title, ""]
        for amount, after, kind, at in rows:
            sign = "+" if amount > 0 else "−"
            lines.append(f"{KIND_LABEL.get(kind, kind)}: <b>{sign}{money(abs(amount))}</b> سکه\n"
                         f"   🕒 {fa(bot_core.to_jalali_str(at[:10]))} {fa(at[11:16])} · "
                         f"موجودی بعد: {money(after)}")
        return "\n".join(lines)

    def admin_home(chat):
        cfg = load(conn, lock)
        total = total_in_circulation(conn, lock)
        sell = f"<b>{money(cfg.sell_price)}</b> تومان ✅" if cfg.sell_price else "خاموش ⛔"
        buy = f"<b>{money(cfg.buy_price)}</b> تومان ✅" if cfg.buy_price else "خاموش ⛔"
        auto = f"{money(cfg.auto_reward)} تومان" if cfg.auto_reward else "خاموش"
        if cfg.auto_reward and cfg.sell_price:
            auto += " (اعمال نمی‌شود چون فروش روشن است)"
        lines = ["🪙 <b>سکه و ارزش آن</b>\n",
                 f"• ارزش هر سکه: <b>{money(cfg.value)}</b> تومان",
                 f"• کارمزد فروش: <b>{fa(cfg.sell_fee)}٪</b>",
                 f"• خرید سکه (کاربر می‌پردازد): {buy}",
                 f"• فروش سکه (کاربر می‌گیرد): {sell}",
                 f"• سقف فروش روزانه‌ی هر کاربر: <b>{money(cfg.daily_sell)}</b> سکه",
                 f"• پاداش خودکار آزمون برای هر سکه: {auto}",
                 f"• راه‌اندازی لیگ گروهی: <b>{money(league_fee(conn, lock))}</b> سکه",
                 "",
                 f"📊 سکه‌ی در دست کاربران: <b>{money(total)}</b>"]
        if cfg.sell_price:
            lines.append(f"💸 اگر همه فروخته شود: <b>{money(total * cfg.sell_price)}</b> تومان اعتبار کیف پول")

        def edit(key):
            return ("✏️ " + FIELDS[key][0], f"cx:set:{key}")

        say(chat, "\n".join(lines), [
            [edit("coin_value"), edit("coin_sell_fee")],
            [("⛔ خاموش کردن خرید" if cfg.buy_on else "✅ روشن کردن خرید", f"cx:flag:coin_buy_on:{1 - cfg.buy_on}"),
             ("⛔ خاموش کردن فروش" if cfg.sell_on else "✅ روشن کردن فروش", f"cx:flag:coin_sell_on:{1 - cfg.sell_on}")],
            [edit("coin_daily_sell"), edit("coin_auto_reward")],
            [edit("coin_league_fee")],
            [("💰 مدیریت کیف پول", "wa:home"), ("↩️ پنل آزمون", "xa:m:coins")]])

    def apply_setting(chat, uid, key, number):
        try:
            save(conn, lock, key, number)
        except CoinError as e:
            say(chat, "⚠️ " + str(e))
        else:
            bot_core.audit(uid, "coin_setting", 0, f"{key}={number}")
            backup()
        admin_home(chat)

    def private(m) -> bool:
        return m.chat.type == "private"

    def waiting(m) -> bool:
        uid = m.from_user.id
        if not private(m) or uid not in asked:
            return False
        s = bot_core.get_state(uid)
        t = m.text or ""
        menu = set(bot_core.MENU_BUTTONS.values()) | set(bot_core.ADMIN_BUTTONS.values())
        if not s or s.get("state") != STATE or t.startswith("/") or t in menu:
            asked.pop(uid, None)
            if s and s.get("state") == STATE:
                bot_core.clear_state(uid)
            return False
        return True

    @bot.message_handler(commands=["coins"], func=private)
    def cmd_coins(m):
        ok, why = default_access_check(m.from_user.id)
        if not ok:
            return say(m.chat.id, html.escape(why))
        asked.pop(m.from_user.id, None)
        home(m.chat.id, m.from_user.id)

    @bot.message_handler(content_types=["text"], func=waiting)
    def on_text(m):
        uid, chat = m.from_user.id, m.chat.id
        kind, arg = asked[uid]
        text = (m.text or "").strip()
        sign = 1
        if kind == "adj" and text.startswith(("-", "−")):
            sign, text = -1, text[1:]
        number = parse_number(text.lstrip("+"))
        if number is None:
            return say(chat, "⚠️ فقط یک عدد بفرست. برای لغو: /cancel")
        asked.pop(uid)
        bot_core.clear_state(uid)
        if kind in ("set", "adj"):
            if not bot_core.is_admin(uid):
                return
            if kind == "set":
                return apply_setting(chat, uid, arg, number)
            new = adjust(conn, lock, arg, sign * number, by=uid)
            bot_core.audit(uid, "coin_adjust", arg, f"delta={sign * number}")
            backup()
            say(chat, f"✅ انجام شد. سکه‌ی کاربر <code>{arg}</code>: <b>{money(new)}</b>")
            try:
                say(arg, f"🪙 ادمین موجودی سکه‌ی تو را تغییر داد. موجودی: <b>{money(new)}</b> سکه")
            except Exception:
                pass
            return
        cfg = load(conn, lock)
        rate = cfg.buy_price if arg == "buy" else cfg.sell_price
        if not rate or not number:
            return home(chat, uid)
        pending[uid] = (arg, number, rate)
        what = (f"فروش <b>{money(number)}</b> سکه و دریافت <b>{money(number * rate)}</b> تومان"
                if arg == "sell" else f"خرید <b>{money(number)}</b> سکه با <b>{money(number * rate)}</b> تومان")
        say(chat, what + "؟", [[("✅ تأیید", "cx:ok"), ("✖️ انصراف", "cx:home")]])

    @bot.callback_query_handler(func=lambda c: (c.data or "").startswith("cx:"))
    def on_button(c):
        uid, chat = c.from_user.id, c.message.chat.id
        if c.message.chat.type != "private":
            return bot.answer_callback_query(c.id, "فقط در چت خصوصی", show_alert=True)
        act, *args = c.data[3:].split(":")
        if act in ("admin", "set", "flag", "adj", "uhist"):
            if not bot_core.is_admin(uid):
                return bot.answer_callback_query(c.id, "⛔ فقط ادمین", show_alert=True)
        else:
            ok, why = default_access_check(uid)
            if not ok:
                return bot.answer_callback_query(c.id, why[:190], show_alert=True)
        bot.answer_callback_query(c.id)
        asked.pop(uid, None)
        if act == "home":
            pending.pop(uid, None)
            home(chat, uid)
        elif act == "hist":
            say(chat, history_text(uid, "🧾 <b>تاریخچه‌ی سکه</b>"), [[("🪙 سکه‌ها", "cx:home")]])
        elif act == "uhist":
            say(chat, history_text(int(args[0]), f"🧾 <b>تاریخچه‌ی سکه‌ی کاربر {args[0]}</b>"))
        elif act == "admin":
            admin_home(chat)
        elif act == "set" and args and FIELDS.get(args[0], ("", 0, 0, ""))[3]:
            ask(chat, uid, ("set", args[0]), FIELDS[args[0]][3])
        elif act == "flag" and len(args) == 2 and args[0] in ("coin_buy_on", "coin_sell_on"):
            apply_setting(chat, uid, args[0], 1 if args[1] == "1" else 0)
        elif act == "adj":
            target = int(args[0])
            ask(chat, uid, ("adj", target),
                f"چند سکه به کاربر <code>{target}</code> اضافه شود؟ برای کم کردن با منفی بفرست "
                f"(مثل <code>20</code> یا <code>-5</code>).\nموجودی فعلی: {money(balance(conn, lock, target))}")
        elif act == "ask" and args and args[0] in ("buy", "sell"):
            ask(chat, uid, ("trade", args[0]), "چند سکه؟ عدد بفرست.")
        elif act == "ok":
            order = pending.pop(uid, None)          # دوبار لمس کردن دوبار تبدیل نمی‌کند
            if not order:
                return say(chat, "این درخواست منقضی شده؛ دوباره از /coins شروع کن.")
            try:
                convert(conn, lock, wallet._apply_locked, bot_core.dt_str()[:10], uid, *order)
            except CoinError as e:
                say(chat, "⚠️ " + str(e))
            else:
                say(chat, "✅ انجام شد.")
                backup()
            home(chat, uid)
