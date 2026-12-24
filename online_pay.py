# -*- coding: utf-8 -*-
"""
پرداخت آنلاین خرید/تمدید ربات از راه درگاه سایت.

ربات سفارش را با وضعیت awaiting_online ثبت و لینک امضاشده می‌سازد. سایت بعد از تأیید بانک
کاربر را با /start pay_<سفارش>_<کد> برمی‌گرداند و ربات بعد از بررسی امضا محصول را تحویل می‌دهد.
ربات و سایت به هم وصل نمی‌شوند؛ فقط کلید BOT_PAY_SECRET مشترک است. توکن ربات خریدار در ربات می‌ماند.

خرید از خود سایت: سایت بعد از پرداخت «کد فعال‌سازی» می‌دهد (/start act_...). ربات امضا را بررسی،
کد را به اولین کاربری که آن را بفرستد قفل، توکن را می‌گیرد و ربات را می‌سازد (جدول bot_activations).

متغیرهای محیطی: SITE_URL (مثل https://studywithmrcreator.ir) و BOT_PAY_SECRET (حداقل ۳۲ نویسه).
تعویض کلید: کلید قبلی را موقتاً در BOT_PAY_SECRET_OLD (ربات و سایت) بگذار تا پرداخت‌های در راه نسوزند.
"""
import hashlib
import hmac
import os
import re
import secrets
import threading
import time
from datetime import datetime, timedelta

from telebot import types

import bot_core
import bot_factory as bf
from bot_core import ADMIN_IDS, bot, clear_state, db_exec, db_lock, dt_str, get_state, set_state, audit, is_admin

LINK_TTL = 24 * 3600
_START_RE = re.compile(r"^/start(?:@\w+)? pay_(\d{1,10})_([0-9a-f]{32})$")
_ACT_RE = re.compile(r"^/start(?:@\w+)? act_(\d{1,10})_([shu])_([0-9a-f]{8})_([0-9a-f]{32})$")
_PRODUCT_CODES = {"s": "study", "h": "shop", "u": "uploader"}
_busy = set()
_busy_lock = threading.Lock()


def _site() -> str:
    return os.getenv("SITE_URL", "").strip().rstrip("/")


def _secret() -> str:
    return os.getenv("BOT_PAY_SECRET", "").strip()


def enabled() -> bool:
    return _site().startswith("https://") and len(_secret()) >= 32


def _sign(msg: str, key: str = "") -> str:
    return hmac.new((key or _secret()).encode(), msg.encode(), hashlib.sha256).hexdigest()


def _verify(msg: str, mac: str) -> bool:
    """امضای سایت (۳۲ نویسه) با کلید فعلی، یا هنگام تعویض کلید با کلید قبلی."""
    keys = (_secret(), os.getenv("BOT_PAY_SECRET_OLD", "").strip())
    return any(len(k) >= 32 and hmac.compare_digest(mac, _sign(msg, k)[:32]) for k in keys)


def pay_url(order, main_bot: str, exp: int = 0) -> str:
    data = ".".join(str(x) for x in (
        order["id"], order["pay_nonce"], order["user_id"], order["amount"], bf._row_product(order),
        exp or int(time.time()) + LINK_TTL, 1 if order["renew_child_id"] else 0, order["bot_username"] or "", main_bot))
    return f"{_site()}/botpay?d={data}&s={_sign('req|' + data)}"


def _paid_msg(order) -> str:
    return f"paid|{order['id']}|{order['pay_nonce']}|{order['user_id']}|{order['amount']}"


def pending_buttons(uid: int) -> list:
    """دکمه‌های «تکمیل خرید» برای /mybot؛ تا وقتی تحویل نشده می‌مانند (۷ روز).

    لینک همان فاکتور است: اگر پرداخت شده باشد سایت دکمه‌ی تحویل را نشان می‌دهد. مهلت پرداخت
    از زمان ثبت سفارش حساب می‌شود تا فاکتور قدیمی با قیمت قدیمی دوباره معتبر نشود.
    """
    buttons = []
    if enabled():
        since = dt_str(bot_core.now() - timedelta(days=7))
        rows = db_exec("SELECT * FROM bot_orders WHERE user_id=? AND status='awaiting_online' AND created_at>=? "
                       "ORDER BY id DESC LIMIT 5", (uid, since), fetchall=True) or []
        main_bot = bf._main_bot_username() if rows else ""
        for order in rows:
            if not main_bot or not order["pay_nonce"]:
                continue
            created = datetime.strptime(order["created_at"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=bot_core.now().tzinfo)
            buttons.append(types.InlineKeyboardButton(
                f"🧾 تکمیل خرید سفارش #{bf._fa(order['id'])}",
                url=pay_url(order, main_bot, int(created.timestamp()) + LINK_TTL)))
    if db_exec("SELECT 1 FROM bot_activations WHERE user_id=? AND status<>'used'", (uid,), fetchone=True):
        buttons.append(types.InlineKeyboardButton("🔑 تکمیل خرید سایت (ارسال توکن)", callback_data="mybot:resume"))
    return buttons


def return_code(order) -> str:
    return _sign(_paid_msg(order))[:32]


def start(chat_id: int, uid: int, u):
    """دکمه‌ی «پرداخت آنلاین» در مرحله‌ی پرداخت ساخت یا تمدید."""
    st = get_state(uid)
    if not enabled() or not st or st["state"] not in ("mybot_receipt", "mybot_renew"):
        bot.send_message(chat_id, "⌛ این مرحله منقضی شده؛ دوباره از /mybot شروع کن.")
        return
    if not bf.sales_enabled():
        bot.send_message(chat_id, "⛔ فعلاً ثبت سفارش ربات غیرفعال است.")
        return
    if not bf.pay_visible("online"):
        bot.send_message(chat_id, "⛔ پرداخت آنلاین فعلاً در دسترس نیست.")
        return
    main_bot = bf._main_bot_username()
    if not main_bot:
        bot.send_message(chat_id, "❌ ارتباط با تلگرام برقرار نشد؛ چند لحظه بعد دوباره بزن.")
        return
    d = st["data"]
    renew_id = int(d["child_id"]) if st["state"] == "mybot_renew" else None
    if renew_id:
        ch = db_exec("SELECT * FROM child_bots WHERE id=? AND owner_id=?", (renew_id, uid), fetchone=True)
        if not ch:
            clear_state(uid)
            bot.send_message(chat_id, "❌ این ربات پیدا نشد.")
            return
        pid = bf._row_product(ch)
        token, bot_id, bot_username = "", ch["bot_id"], ch["bot_username"]
    else:
        pid = bf._pid(d.get("product"))
        token, bot_id, bot_username = d.get("token", ""), d.get("bot_id", 0), d.get("bot_username", "")
        err = bf._token_in_use(token)
        if err:
            clear_state(uid)
            bot.send_message(chat_id, f"❌ {err}")
            return
    amount = bf.price_toman(pid)
    with db_lock:
        cur = bot_core.conn.cursor()
        cur.execute(
            "INSERT INTO bot_orders (user_id, username, first_name, token, bot_id, bot_username, amount, "
            "receipt_file_id, status, created_at, renew_child_id, product, pay_method, pay_nonce) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, '', 'awaiting_online', ?, ?, ?, 'online', ?)",
            (uid, u.username or "", u.first_name or "", bf.tc.enc(token), bot_id, bot_username or "", amount,
             dt_str(), renew_id, pid, secrets.token_hex(6)))
        bot_core.conn.commit()
        oid = cur.lastrowid
    clear_state(uid)
    order = bf._get_order(oid)
    kb = types.InlineKeyboardMarkup()
    kb.add(types.InlineKeyboardButton("💳 ورود به درگاه پرداخت", url=pay_url(order, main_bot)))
    bot.send_message(
        chat_id,
        f"🧾 <b>فاکتور سفارش #{bf._fa(oid)}</b>\n{bf._ptitle(pid)}\n💰 {bf._money(amount)} تومان\n\n"
        "بعد از پرداخت، در صفحه‌ی بانک/سایت دکمه‌ی <b>«بازگشت به ربات و تحویل»</b> را بزن.\n"
        "اگر صفحه را بستی، دوباره همین دکمه‌ی زیر را بزن (یا از /mybot «تکمیل خرید»). مهلت فاکتور ۲۴ ساعت است.\n\n"
        "📶 اگر سایت یا بانک باز نشد، <b>فیلترشکن را خاموش کن</b>؛ بعد از پرداخت دوباره روشنش کن و به ربات برگرد.",
        reply_markup=kb)


def _claim(oid: int, old: str, new: str) -> bool:
    with db_lock:
        cur = bot_core.conn.cursor()
        cur.execute("UPDATE bot_orders SET status=?, decided_at=? WHERE id=? AND status=?", (new, dt_str(), oid, old))
        bot_core.conn.commit()
        return cur.rowcount == 1


def confirm(chat_id: int, uid: int, oid: int, code: str):
    """برگشت از سایت: اگر امضا درست بود، سفارش را یک‌بار تحویل بده."""
    order = bf._get_order(oid)
    if (not enabled() or not order or order["user_id"] != uid or order["pay_method"] != "online"
            or not order["pay_nonce"] or not _verify(_paid_msg(order), code)):
        bot.send_message(chat_id, "❌ این کد پرداخت معتبر نیست." + (f" پیگیری: {bf._esc(bf._support())}" if bf._support() else ""))
        return
    with _busy_lock:
        if oid in _busy:
            return
        _busy.add(oid)
    try:
        _deliver(chat_id, uid, oid)
    finally:
        with _busy_lock:
            _busy.discard(oid)


def _deliver(chat_id: int, uid: int, oid: int):
    order = bf._get_order(oid)
    status, renew_id = order["status"], order["renew_child_id"]
    if status == "approved":
        bot.send_message(chat_id, f"✅ سفارش #{bf._fa(oid)} قبلاً تحویل شده. با /mybot ربات‌هایت را ببین.")
        return
    if status == "credited":
        bot.send_message(chat_id, f"💵 مبلغ سفارش #{bf._fa(oid)} قبلاً به کیف پولت واریز شده.")
        return
    # سفارشی که وسط تحویل قطع شده: ساخت ربات تکرارپذیر است، تمدید نه (دو بار یک سال اضافه نشود)
    retry = status == "online_processing" and not renew_id
    if not retry and not _claim(oid, "awaiting_online", "online_processing"):
        bot.send_message(chat_id, f"⚠️ سفارش #{bf._fa(oid)} در حال بررسی است؛ به "
                                  f"{bf._esc(bf._support() or 'پشتیبانی')} پیام بده.")
        return
    order = bf._get_order(oid)
    pid = bf._row_product(order)
    amount = order["amount"]
    try:
        if renew_id:
            new_end = bf.extend_child(int(renew_id))
            if not new_end:
                raise RuntimeError("ربات مربوط به این تمدید پیدا نشد")
            end_dt = bf.parse_sub_dt(new_end)
            done = (f"✅ <b>اشتراک @{bf._esc(order['bot_username'])} یک سال تمدید شد.</b>\n"
                    f"📅 پایان جدید: {bf._fa(bf.to_jalali(end_dt.date()))}")
        else:
            ok, info = bf.validate_token(bf.tc.dec(order["token"]))
            if not ok:
                if "ارتباط" in str(info):      # قطعی موقت؛ دوباره قابل تلاش
                    _claim(oid, "online_processing", "awaiting_online")
                    bot.send_message(chat_id, "❌ ارتباط با تلگرام برقرار نشد؛ پرداختت محفوظ است. "
                                              "چند لحظه بعد دوباره دکمه‌ی بازگشت در صفحه‌ی پرداخت را بزن.")
                    return
                raise RuntimeError(str(info))
            if not bf.provision_child(order):
                raise RuntimeError("ثبت ربات در دیتابیس ناموفق بود")
            done = (f"🎉 <b>رباتت ساخته شد!</b>\n{bf._ptitle(pid)}\n\n"
                    f"🔗 https://t.me/{bf._esc(order['bot_username'])}\n📅 اشتراک: <b>۱ سال</b>\n\n"
                    "وارد ربات شو و <b>/start</b> بزن.\n" + bf._prod(pid)["after_create"])
    except Exception as e:
        print(f"❌ تحویل سفارش آنلاین #{oid} ناموفق: {bf.redact(e)}")
        _credit_wallet(chat_id, uid, oid, amount)
        return
    _claim(oid, "online_processing", "approved")
    audit(uid, "bot_order_online", uid, f"order={oid} amount={amount} renew={renew_id or ''}")
    bot.send_message(chat_id, done, reply_markup=bot_core.main_menu_kb(uid) if bot_core.is_allowed(uid) or bot_core.is_staff(uid) else None)
    for a in ADMIN_IDS:
        bf._tell_owner(a, f"💳 سفارش #{bf._fa(oid)} با <b>درگاه آنلاین</b> پرداخت شد ({'تمدید' if renew_id else 'ساخت'})\n"
                          f"🛍 {bf._ptitle(pid)} · @{bf._esc(order['bot_username'])}\n💵 {bf._money(amount)} تومان · <code>{uid}</code>")


def _credit_wallet(chat_id: int, uid: int, oid: int, amount: int):
    """پول پرداخت شده ولی تحویل ممکن نیست: مبلغ به کیف پول می‌رود."""
    import wallet
    if not _claim(oid, "online_processing", "credited"):
        return
    try:
        wallet.add_balance(uid, amount, "refund", ref=f"order:{oid}", note="پرداخت آنلاین بدون تحویل")
        text = (f"❌ تحویل سفارش #{bf._fa(oid)} ممکن نشد.\n💵 مبلغ <b>{bf._money(amount)}</b> تومان به کیف پولت "
                "واریز شد؛ با /mybot دوباره سفارش بده و از کیف پول پرداخت کن.")
    except Exception as e:
        print(f"❌ واریز سفارش #{oid} به کیف پول ناموفق: {e!r}")
        text = f"❌ تحویل سفارش #{bf._fa(oid)} ممکن نشد؛ برای برگشت وجه به پشتیبانی پیام بده."
    bot.send_message(chat_id, text)
    for a in ADMIN_IDS:
        bf._tell_owner(a, f"⚠️ سفارش آنلاین #{bf._fa(oid)} تحویل نشد (کاربر <code>{uid}</code>، {bf._money(amount)} تومان). کیف پول را بررسی کن.")


def secret_ready() -> bool:
    return len(_secret()) >= 32


def _activation(code_id: str):
    return db_exec("SELECT * FROM bot_activations WHERE code_id=?", (code_id,), fetchone=True)


def redeem(chat_id: int, uid: int, match):
    """دریافت کد فعال‌سازی خرید سایت."""
    num, letter, nonce, mac = match.groups()
    if not secret_ready() or not _verify(f"act|{num}_{letter}_{nonce}", mac):
        bot.send_message(chat_id, "❌ کد فعال‌سازی معتبر نیست.")
        return
    code_id = f"{num}-{nonce}"
    db_exec("INSERT OR IGNORE INTO bot_activations (code_id, product, user_id, status, created_at) VALUES (?, ?, ?, 'claimed', ?)",
            (code_id, _PRODUCT_CODES[letter], uid, dt_str()))
    row = _activation(code_id)
    if row["user_id"] != uid:
        bot.send_message(chat_id, "❌ این کد قبلاً با حساب دیگری استفاده شده است."
                         + (f" پیگیری: {bf._esc(bf._support())}" if bf._support() else ""))
        return
    resume(chat_id, uid, code_id)


def resume(chat_id: int, uid: int, code_id: str = ""):
    """درخواست توکن برای کدی که هنوز مصرف نشده (بعد از پذیرش قرارداد هم از اینجا ادامه می‌دهد)."""
    if code_id:
        row = _activation(code_id)
    else:
        row = db_exec("SELECT * FROM bot_activations WHERE user_id=? AND status<>'used' ORDER BY id DESC", (uid,), fetchone=True)
    if not row or row["user_id"] != uid:
        bot.send_message(chat_id, "❌ کد فعال‌سازی پیدا نشد؛ دوباره از سایت روی «فعال‌سازی» بزن.")
        return
    if row["status"] == "used":
        bot.send_message(chat_id, "✅ این کد قبلاً استفاده شده. با /mybot ربات‌هایت را ببین.")
        return
    pid = bf._pid(row["product"])
    if pid == "shop":
        import legal_terms
        if not legal_terms.accepted(uid):
            legal_terms.ask(bot, chat_id, "act")
            return
    set_state(uid, "mybot_token", {"product": pid, "activation": row["code_id"]})
    bot.send_message(
        chat_id,
        f"🔑 <b>فعال‌سازی خرید سایت</b>\n{bf._ptitle(pid)}\n\n"
        "۱) در @BotFather دستور <code>/newbot</code> را بزن\n"
        "۲) توکنی که می‌دهد را همین‌جا بفرست\n\nبرای لغو: /cancel (کدت محفوظ می‌ماند)",
        reply_markup=types.ReplyKeyboardRemove())


def activate(chat_id: int, u, token: str, info: dict, code_id: str):
    """توکن بررسی شده؛ ساخت ربات با کد پرداخت‌شده."""
    uid = u.id
    with _busy_lock:
        if code_id in _busy:
            return
        _busy.add(code_id)
    try:
        row = _activation(code_id)
        if not row or row["user_id"] != uid or row["status"] == "used":
            clear_state(uid)
            bot.send_message(chat_id, "❌ این کد قابل استفاده نیست.")
            return
        pid = bf._pid(row["product"])
        oid = row["order_id"]
        if not (oid and bf._get_order(oid)):
            with db_lock:
                cur = bot_core.conn.cursor()
                cur.execute(
                    "INSERT INTO bot_orders (user_id, username, first_name, token, bot_id, bot_username, amount, "
                    "receipt_file_id, status, created_at, product, pay_method) "
                    "VALUES (?, ?, ?, '', 0, '', 0, '', 'online_processing', ?, ?, 'site')",
                    (uid, u.username or "", u.first_name or "", dt_str(), pid))
                bot_core.conn.commit()
                oid = cur.lastrowid
            db_exec("UPDATE bot_activations SET order_id=? WHERE code_id=?", (oid, code_id))
        db_exec("UPDATE bot_orders SET token=?, bot_id=?, bot_username=?, status='online_processing' WHERE id=?",
                (bf.tc.enc(token), info.get("id", 0), info.get("username", ""), oid))
        try:
            if not bf.provision_child(bf._get_order(oid)):
                raise RuntimeError("ثبت ربات در دیتابیس ناموفق بود")
        except Exception as e:
            print(f"❌ فعال‌سازی سفارش #{oid} ناموفق: {bf.redact(e)}")
            bf._set_order_status(oid, "failed")
            bot.send_message(chat_id, "❌ ساخت ربات ناموفق بود؛ کدت مصرف نشده. توکن دیگری بفرست یا بعداً دوباره تلاش کن.")
            return
        bf._set_order_status(oid, "approved")
        db_exec("UPDATE bot_activations SET status='used' WHERE code_id=?", (code_id,))
        clear_state(uid)
        # ربات سفارش‌ِ تکرارشده را برمی‌گرداند؛ نام ربات از خود ردیف خوانده می‌شود
        child = db_exec("SELECT bot_username FROM child_bots WHERE order_id=? ORDER BY id DESC", (oid,), fetchone=True)
        name = child["bot_username"]
        audit(uid, "bot_order_site", uid, f"order={oid} code={code_id.split('-')[0]}")
        bot.send_message(
            chat_id,
            f"🎉 <b>رباتت ساخته شد!</b>\n{bf._ptitle(pid)}\n\n🔗 https://t.me/{bf._esc(name)}\n📅 اشتراک: <b>۱ سال</b>\n\n"
            "وارد ربات شو و <b>/start</b> بزن.\n" + bf._prod(pid)["after_create"],
            reply_markup=bot_core.main_menu_kb(uid) if bot_core.is_allowed(uid) or bot_core.is_staff(uid) else None)
        for a in ADMIN_IDS:
            bf._tell_owner(a, f"🌐 خرید سایت فعال شد (کد پیگیری سایت {code_id.split('-')[0]})\n"
                              f"🛍 {bf._ptitle(pid)} · @{bf._esc(name)} · <code>{uid}</code>")
    finally:
        with _busy_lock:
            _busy.discard(code_id)


def register(bot_instance):
    """قبل از هندلرهای عمومی /start ثبت می‌شود."""
    @bot_instance.message_handler(chat_types=["private"],
                                  func=lambda m: bool(_START_RE.match((m.text or "").strip())))
    def on_paid_return(message):
        m = _START_RE.match(message.text.strip())
        try:
            confirm(message.chat.id, message.from_user.id, int(m.group(1)), m.group(2))
        except Exception as e:
            print(f"❌ برگشت از درگاه: {bf.redact(e)}")
            bot_instance.send_message(message.chat.id, "❌ خطا در تحویل؛ دوباره دکمه‌ی بازگشت را بزن یا به پشتیبانی پیام بده.")

    @bot_instance.message_handler(chat_types=["private"],
                                  func=lambda m: bool(_ACT_RE.match((m.text or "").strip())))
    def on_activation(message):
        try:
            redeem(message.chat.id, message.from_user.id, _ACT_RE.match(message.text.strip()))
        except Exception as e:
            print(f"❌ فعال‌سازی: {bf.redact(e)}")
            bot_instance.send_message(message.chat.id, "❌ خطا؛ دوباره دکمه‌ی فعال‌سازی سایت را بزن.")
