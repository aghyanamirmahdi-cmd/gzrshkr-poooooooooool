# -*- coding: utf-8 -*-
"""Standalone Telegram shop bot. Public mini-app routes are hosted by the mother bot."""

import csv
import html
import io
import json
import logging
import os
import re
import secrets
import sqlite3
import threading
import time
from datetime import datetime

from telebot import TeleBot, types

from . import promo as shop_promo
from . import admin_plus, ai, autoreply, backup, gift, gift_plus, post
from .db import ShopDB
from .service import TZ, VISIBLE, ShopError, ShopService, money

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s [shop] %(message)s")
log = logging.getLogger("shop")

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
if not BOT_TOKEN:
    raise RuntimeError("BOT_TOKEN is not set")
DB_PATH = os.getenv("DB_PATH", "shop.db")
OWNER_IDS = {int(x) for x in re.split(r"[,\s]+", os.getenv("ADMIN_IDS", "")) if x.isdigit()}
SHOP_ID = int(os.getenv("SHOP_ID", "0") or "0")
SHOP_WEBAPP_BASE_URL = os.getenv("SHOP_WEBAPP_BASE_URL", "").strip().rstrip("/")
MAIN_BOT_USERNAME = os.getenv("MAIN_BOT_USERNAME", "").strip().lstrip("@")
BACKUP_CHAT_ENV = os.getenv("BACKUP_CHAT_ID", "").strip()


db = ShopDB(DB_PATH)
db.init()
ai.init(db)
svc = ShopService(db)
import update_gate  # noqa: E402
from redact import redact

bot = TeleBot(BOT_TOKEN, parse_mode="HTML", threaded=True, num_threads=8)
B = types.InlineKeyboardButton
update_gate.install(bot, DB_PATH)      # باید قبل از همه‌ی هندلرها باشد


# ------------------------------------------------------------------ توقف فروش تا احراز هویت فروشنده
# این هندلرها باید اولین باشند. فقط کارهای لازم برای سفارش‌های قبلی رد می‌شود تا پول خریدار معطل نماند.
_KYC_CLOSED = "⏸ فروش این فروشگاه موقتاً بسته است.\n⚠️ لطفاً هیچ وجهی واریز نکنید."
_KYC_OPEN_ORDERS = "status NOT IN ('delivered','cancelled')"


def _kyc_on():
    return db.setting("kyc_required") == "1"


def _is_seller(uid):
    return uid in OWNER_IDS or uid in admin_plus.ids(db, "staff_ids")


def _kyc_allows_button(uid, data):
    parts = (data or "").split(":")
    head, act = ":".join(parts[:2]), parts[2] if len(parts) > 2 else ""
    if not _is_seller(uid):   # خریدار: ارسال فیش واریز قبلی، تماس با فروشنده، گزارش به مدیر
        return head in ("sh:receipt", "sh:support", "sh:abuse")
    # فروشنده: فقط تحویل سفارش‌های قبلی؛ رد فیش و لغو سفارش تا احراز بسته است
    if head == "sh:a":
        if act == "status":
            return parts[-1] != "cancelled"
        return act in ("pending", "approve", "orders", "order", "reply")
    return head in ("ap:pending", "ap:code", "ap:to")


def _kyc_allows_message(message):
    uid = message.from_user.id
    if (message.text or "").split("@")[0] == "/cancel":
        return True
    state = (db.get_state(uid) or {}).get("state")
    if _is_seller(uid):
        return state in ("ap_code", "ap_msgto", "support_reply")
    return state in ("receipt", "support", "abuse")


def _kyc_notice(chat_id, uid):
    kb = types.InlineKeyboardMarkup(row_width=1)
    if _is_seller(uid):
        where = f" در ربات @{MAIN_BOT_USERNAME}" if MAIN_BOT_USERNAME else " در ربات سازنده"
        text = ("🛡 مالک پلتفرم گفته برای ادامه‌ی کار، احراز هویت از سمت فروشگاه شما لازم است.\n"
                f"فروشنده باید{where} دستور /verify را بزند. تا تأیید، فقط سفارش‌های قبلی را می‌توانید تحویل دهید.")
        kb.add(B("🧾 فیش‌های سفارش‌های قبلی", callback_data="sh:a:pending"),
               B("📦 سفارش‌های قبلی", callback_data="sh:a:orders"))
    else:
        text = _KYC_CLOSED
        rows = db.all(f"SELECT * FROM orders WHERE user_id=? AND {_KYC_OPEN_ORDERS} ORDER BY id DESC LIMIT 5", (uid,))
        if rows:
            text += "\n\n📦 سفارش‌های قبلی شما محفوظ است:"
            for o in rows:
                text += f"\n• سفارش #{fa(o['id'])} — {money(o['total'])} تومان — {_order_status_label(o)}"
                code = db.setting(f"tracking_{o['id']}")
                if code:
                    text += f" — کد رهگیری: {code}"
                if o["status"] == "awaiting_payment" and o["payment_status"] != "pending_review":
                    kb.add(B(f"📸 قبلاً واریز کرده‌ام؛ ارسال فیش #{fa(o['id'])}", callback_data=f"sh:receipt:{o['id']}"))
            text += "\n\nاگر قبلاً پول داده‌اید فیش را نگه دارید. برای پیگیری از دکمه‌های زیر استفاده کنید."
            kb.add(B("💬 پیام به فروشنده", callback_data="sh:support"))
        kb.add(B("🚩 گزارش مشکل به مدیر پلتفرم", callback_data="sh:abuse"))
    bot.send_message(chat_id, text, reply_markup=kb, parse_mode="")


@bot.message_handler(func=lambda m: _kyc_on() and not _kyc_allows_message(m), chat_types=["private"],
                     content_types=["text", "photo", "document", "video", "voice", "audio", "contact",
                                    "location", "sticker", "animation", "video_note", "web_app_data"])
def on_kyc_hold_message(message):
    _kyc_notice(message.chat.id, message.from_user.id)


@bot.callback_query_handler(func=lambda c: _kyc_on() and not _kyc_allows_button(c.from_user.id, c.data))
def on_kyc_hold_button(call):
    bot.answer_callback_query(call.id)
    _kyc_notice(call.from_user.id, call.from_user.id)


def _kyc_tick():
    """با شروع توقف، خریدارهای دارای سفارش باز را یک بار خبر می‌کند."""
    if not _kyc_on():
        if db.setting("kyc_notified") == "1":
            db.set_setting("kyc_notified", "0")
        return
    if db.setting("kyc_notified") == "1":
        return
    db.set_setting("kyc_notified", "1")
    for r in db.all(f"SELECT DISTINCT user_id FROM orders WHERE {_KYC_OPEN_ORDERS}"):
        try:
            if not _is_seller(r["user_id"]):
                _kyc_notice(r["user_id"], r["user_id"])
        except Exception:
            log.warning("kyc notice failed")
        time.sleep(0.05)


def _kyc_worker():
    while True:
        try:
            _kyc_tick()
        except Exception:
            log.exception("kyc worker error")
        time.sleep(60)


# ------------------------------------------------------------------ utilities

def esc(value):
    return html.escape(str(value if value is not None else ""), quote=False)


def esc_limit(value, limit):
    """HTML-escape user text and truncate without cutting an entity in half."""
    raw = str(value if value is not None else "")
    parts, used = [], 0
    for char in raw:
        piece = html.escape(char, quote=False)
        if used + len(piece) > limit:
            break
        parts.append(piece)
        used += len(piece)
    if used < len(html.escape(raw, quote=False)):
        parts.append("…")
    return "".join(parts)


def is_admin(uid):
    return int(uid) in OWNER_IDS


def fa(value):
    return str(value).translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))


def webapp_url():
    # Telegram Web Apps require HTTPS; do not expose a broken/non-secure button.
    if SHOP_WEBAPP_BASE_URL.startswith("https://") and SHOP_ID:
        return f"{SHOP_WEBAPP_BASE_URL}/shop/{SHOP_ID}/"
    return ""


def en_digits(value):
    return str(value).translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"))


def price_label(p):
    return ("از " if p["price_varies"] else "") + f"{money(p['display_price'])} تومان"


def to_int(value):
    """«۱۵۰٬۰۰۰», «150,000» and «۱۵۰،۰۰۰» all mean 150000."""
    return int(re.sub(r"(?<=\d)[,،٬](?=\d{3})", "", en_digits(value).strip()))


def settings_text():
    return (f"🏬 <b>{esc(db.setting('shop_name'))}</b>\n"
            f"👥 کاربران: {fa(db.one('SELECT COUNT(*) c FROM users')['c'])}\n"
            f"📦 محصولات فعال: {fa(db.one('SELECT COUNT(*) c FROM products WHERE active=1')['c'])}\n"
            f"🧾 سفارش‌ها: {fa(db.one('SELECT COUNT(*) c FROM orders')['c'])}")


def _main_keyboard(uid):
    kb = types.InlineKeyboardMarkup(row_width=2)
    url = webapp_url()
    if url:
        kb.add(types.InlineKeyboardButton("🛍 ورود به فروشگاه", web_app=types.WebAppInfo(url=url)))
    kb.row(B("🗂 دسته‌بندی‌ها", callback_data="sh:cats"), B("🧺 سبد خرید", callback_data="sh:cart"))
    kb.row(B("📦 سفارش‌های من", callback_data="sh:orders"), B("ℹ️ درباره فروشگاه", callback_data="sh:about"))
    kb.row(B("🔎 جستجوی محصول", callback_data="sh:search"), B("💬 پیام به پشتیبانی", callback_data="sh:support"))
    kb.add(B("🎁 کادویاب", callback_data="sh:gift:start"))
    if svc._percent("wheel_max_percent"):
        kb.add(B("🎡 گردونه‌ی شانس", callback_data="sh:wheel"))
    kb.add(B("🤖 دستیار هوشمند خرید", callback_data="sh:ai"))
    kb.add(B("🚩 گزارش تخلف به مدیر پلتفرم", callback_data="sh:abuse"))
    if is_admin(uid):
        kb.add(B("⚙️ پنل مدیریت", callback_data="sh:admin"))
    return kb


def _categories_kb():
    kb = types.InlineKeyboardMarkup(row_width=2)
    categories = db.all("SELECT id,title FROM categories WHERE active=1 ORDER BY sort_order,id")
    for r in categories:
        kb.add(B(f"🗂 {r['title'][:45]}", callback_data=f"sh:cat:{r['id']}:1"))
    kb.add(B("✨ همه محصولات", callback_data="sh:cat:0:1"), B("🏠 خانه", callback_data="sh:home"))
    return kb


def _products_page(category_id, page=1):
    result = svc.list_products(category_id=category_id or None, page=page, limit=6)
    kb = types.InlineKeyboardMarkup(row_width=1)
    for p in result["items"]:
        badge = "✅" if p["stock"] > 0 else "ناموجود"
        kb.add(B(f"{p['title'][:35]} · {price_label(p)} · {badge}",
                 callback_data=f"sh:product:{p['id']}:{page}:{int(category_id or 0)}"))
    nav = []
    if page > 1:
        nav.append(B("⬅️ قبلی", callback_data=f"sh:cat:{category_id}:{page - 1}"))
    if page < result["pages"]:
        nav.append(B("بعدی ➡️", callback_data=f"sh:cat:{category_id}:{page + 1}"))
    if nav:
        kb.row(*nav)
    kb.row(B("🧺 سبد خرید", callback_data="sh:cart"), B("🏠 خانه", callback_data="sh:home"))
    return result, kb


def _product_keyboard(product_id, page=1, category_id=0):
    kb = types.InlineKeyboardMarkup(row_width=2)
    variants = db.all("SELECT v.id,v.title,v.color,v.size,v.stock,v.active,p.price+v.price_delta unit_price "
                      "FROM variants v JOIN products p ON p.id=v.product_id WHERE v.product_id=? ORDER BY v.id", (product_id,))
    if variants:
        for v in variants:
            label = " · ".join(x for x in (v["color"], v["size"], v["title"]) if x)[:34]
            if v["active"] and v["stock"] > 0:
                kb.add(B(f"{label} · {money(v['unit_price'])} ت · موجودی {fa(v['stock'])}", callback_data=f"sh:add:{product_id}:{v['id']}"))
            else:
                suffix = "غیرفعال" if not v["active"] else "ناموجود"
                kb.add(B(f"{label} · {suffix}", callback_data="sh:noop"))
    else:
        p = db.one("SELECT stock FROM products WHERE id=? AND active=1", (product_id,))
        if p and p["stock"] > 0:
            kb.add(B("➕ افزودن به سبد", callback_data=f"sh:add:{product_id}:0"))
        else:
            kb.add(B("ناموجود", callback_data="sh:noop"))
    if category_id:
        newer = db.one(f"SELECT id FROM products p WHERE {VISIBLE} AND category_id=? AND id>? ORDER BY id ASC LIMIT 1",
                       (category_id, product_id))
        older = db.one(f"SELECT id FROM products p WHERE {VISIBLE} AND category_id=? AND id<? ORDER BY id DESC LIMIT 1",
                       (category_id, product_id))
    else:
        newer = db.one(f"SELECT id FROM products p WHERE {VISIBLE} AND id>? ORDER BY id ASC LIMIT 1", (product_id,))
        older = db.one(f"SELECT id FROM products p WHERE {VISIBLE} AND id<? ORDER BY id DESC LIMIT 1", (product_id,))
    nav = []
    if newer:
        nav.append(B("⬅️ قبلی", callback_data=f"sh:product:{newer['id']}:{page}:{category_id}"))
    if older:
        nav.append(B("بعدی ➡️", callback_data=f"sh:product:{older['id']}:{page}:{category_id}"))
    if nav:
        kb.row(*nav)
    kb.row(B("🧺 سبد خرید", callback_data="sh:cart"), B("↩️ بازگشت", callback_data=f"sh:cat:{category_id}:{page}"))
    return kb


def _show_product(chat_id, product_id, page=1, message_id=None, category_id=0):
    p = svc.product(product_id)
    category = db.one("SELECT title FROM categories WHERE id=?", (p["category_id"],)) if p["category_id"] else None
    autoreply.remember(chat_id, [p["id"]])
    stock = sum(v["stock"] for v in p["variants"]) if p["variants"] else p["stock"]
    text = (f"🛍 <b>{esc_limit(p['title'], 180)}</b>\n"
            + (f"🗂 {esc_limit(category['title'], 100)}\n" if category else "")
            + f"💰 <b>{price_label(p)}</b>\n"
            + (f"<s>{money(p['compare_price'])} تومان</s>\n" if p['compare_price'] > p['price'] == p['display_price'] else "")
            + f"📦 موجودی: {fa(stock)}\n\n{esc_limit(p['description'], 450)}")
    kb = _product_keyboard(product_id, page, category_id)
    first = db.one("SELECT file_id FROM product_images WHERE product_id=? ORDER BY sort_order,id LIMIT 1", (product_id,))
    if message_id:
        try:
            if first:
                media = types.InputMediaPhoto(first["file_id"], caption=text, parse_mode="HTML")
                bot.edit_message_media(media, chat_id, message_id, reply_markup=kb)
            else:
                bot.edit_message_text(text, chat_id, message_id, reply_markup=kb)
            return
        except Exception:
            # Telegram cannot turn a media message into text (or the reverse).
            # Delete the previous card before sending its replacement so the
            # browsing flow never accumulates a trail of product messages.
            try:
                bot.delete_message(chat_id, message_id)
            except Exception:
                pass
    if first:
        bot.send_photo(chat_id, first["file_id"], caption=text, reply_markup=kb)
    else:
        bot.send_message(chat_id, text, reply_markup=kb)


def _cart_text(uid):
    cart = svc.cart(uid)
    if not cart["items"]:
        return "🧺 <b>سبد خریدت خالی است.</b>\nاز دسته‌بندی‌ها محصولی انتخاب کن.", None
    lines = ["🧺 <b>سبد خرید</b>"]
    kb = types.InlineKeyboardMarkup(row_width=2)
    for item in cart["items"]:
        variant = f" · {esc(item['variant_title'])}" if item["variant_title"] else ""
        lines.append(f"• {esc(item['title'])}{variant}\n  {fa(item['quantity'])} × {money(item['unit_price'])} = <b>{money(item['line_total'])} تومان</b>")
        if item["problem"]:
            lines.append(f"  ⚠️ {item['problem']}")
        kb.row(B(f"➖ حذف {item['title'][:18]}", callback_data=f"sh:remove:{item['id']}"))
    lines.append(f"\nجمع کالاها: <b>{money(cart['subtotal'])} تومان</b>")
    code = db.setting(f"user_coupon_{uid}")
    discount = 0
    if code:
        try:
            discount = svc.validate_coupon(code, cart["subtotal"])["discount"]
        except ShopError as exc:
            lines.append(f"⚠️ کد {esc(code)}: {esc(exc.message)}")
        kb.row(B("❌ حذف کد تخفیف", callback_data="sh:uncoupon"))
    offer = svc.best_offer(uid, cart["subtotal"])
    label = f"کد {esc(code)}"
    if offer["discount"] > discount:
        discount, label = offer["discount"], offer["label"]
    if discount:
        lines.append(f"🏷 {label}: {money(discount)} تومان تخفیف\nبعد از تخفیف (بدون ارسال): <b>{money(cart['subtotal'] - discount)} تومان</b>")
    kb.row(B("🏷 کد تخفیف", callback_data="sh:coupon"), B("✅ ادامه خرید", callback_data="sh:checkout"))
    url = webapp_url()
    if url:
        kb.add(types.InlineKeyboardButton("🛍 باز کردن سبد در مینی‌اپ", web_app=types.WebAppInfo(url=url)))
    kb.add(B("↩️ ادامه خرید", callback_data="sh:cats"))
    return "\n".join(lines), kb


def _gift_lines(order):
    if not order["gift_wrap"]:
        return ""
    text = f"🎁 بسته‌بندی کادویی: {money(order['gift_wrap_cost'])} تومان\n"
    if order["gift_message"]:
        text += f"💌 پیام کارت: {esc(order['gift_message'])}\n"
    return text


def _send_order_summary(chat_id, order, user_uid):
    card = db.setting("card_number")
    holder = db.setting("card_holder")
    instructions = db.setting("payment_instructions")
    msg = (f"✅ <b>سفارش #{fa(order['id'])} ثبت شد.</b>\n\n"
           f"مبلغ کالاها: {money(order['subtotal'])} تومان\n"
           f"تخفیف: {money(order['discount'])} تومان\n"
           f"ارسال ({esc(order['shipping_title'])}): {money(order['shipping_cost'])} تومان\n"
           + _gift_lines(order) +
           f"<b>مبلغ نهایی: {money(order['total'])} تومان</b>\n\n"
           f"💳 شماره کارت: <code>{esc(card or 'اطلاعات کارت هنوز تنظیم نشده')}</code>\n"
           + (f"👤 به نام: <b>{esc(holder)}</b>\n" if holder else "")
           + f"\n{esc(instructions)}\n\n📸 عکس فیش را همین‌جا ارسال کن.")
    db.set_state(user_uid, "receipt", {"order_id": order["id"]})
    bot.send_message(chat_id, msg)
    _notify_pending_order(order["id"])


def _notify_pending_order(order_id):
    order = svc.admin_order(order_id)
    rows = db.all("SELECT id,file_id FROM receipts WHERE order_id=? AND status='pending' ORDER BY id DESC LIMIT 1", (order_id,))
    # سفارش تازه منتظر فیش است؛ بررسی پس از دریافت فیش انجام می‌شود.
    return


def _order_status_label(row):
    status = {
        "awaiting_payment": "در انتظار پرداخت/فیش",
        "confirmed": "تایید و ثبت شده",
        "processing": "در حال آماده‌سازی",
        "shipped": "ارسال شده",
        "delivered": "تحویل شده",
        "cancelled": "لغو شده",
    }.get(row["status"], row["status"])
    payment = {"awaiting_receipt": "منتظر فیش", "pending_review": "فیش در انتظار بررسی",
               "approved": "پرداخت تایید شده", "rejected": "فیش رد شده", "cancelled": "پرداخت لغو شده"}.get(row["payment_status"], row["payment_status"])
    return f"{status} · {payment}"


# ---------------------------------------------------------------------- start
@bot.message_handler(commands=["start", "shop"], chat_types=["private"])
def cmd_start(message):
    uid = message.from_user.id
    svc.ensure_user(uid, message.from_user.username or "", message.from_user.first_name or "")
    db.clear_state(uid)
    if db.setting("maintenance") == "1" and not is_admin(uid):
        bot.send_message(message.chat.id, "🛠 فروشگاه موقتاً در حال به‌روزرسانی است.")
        return
    # The mini-app opens this deep link so the buyer can submit the receipt
    # directly in the correct shop chat, without manually finding the order.
    args = (getattr(message, "text", None) or "").split(maxsplit=1)
    if len(args) == 2 and args[1].startswith("p_") and args[1][2:].isdigit():
        try:
            _show_product(message.chat.id, int(args[1][2:]))
            return
        except Exception:
            log.warning("product deep link failed")
    if len(args) == 2 and args[1].startswith("x_") and args[1][2:] in shop_promo.FEATURES:
        feature = shop_promo.FEATURES[args[1][2:]]
        kb = types.InlineKeyboardMarkup()
        kb.add(B(f"🧪 {feature[4]}", callback_data=feature[5]))
        kb.add(B("🏠 فروشگاه", callback_data="sh:home"))
        bot.send_message(message.chat.id, f"<b>{feature[1]}</b>\nبرای امتحان دکمه‌ی زیر را بزن 👇", reply_markup=kb)
        return
    if len(args) == 2 and args[1] == "gift":
        _start_gift(message.chat.id, uid)
        return
    if len(args) == 2 and args[1].startswith("c_") and args[1][2:].isdigit():
        cat = db.one("SELECT title FROM categories WHERE id=? AND active=1", (int(args[1][2:]),))
        if cat:
            bot.send_message(message.chat.id, f"🗂 <b>{esc(cat['title'])}</b>",
                             reply_markup=_products_page(int(args[1][2:]))[1])
            return
    if len(args) == 2 and args[1].startswith("receipt_"):
        try:
            order_id = int(en_digits(args[1][8:]))
            order = svc.order(uid, order_id)
            if order["status"] != "awaiting_payment" or order["payment_status"] == "pending_review":
                bot.send_message(message.chat.id, "این سفارش در حال حاضر آماده دریافت فیش نیست.", reply_markup=_main_keyboard(uid))
                return
            db.set_state(uid, "receipt", {"order_id": order_id})
            payment = (f"📸 <b>ارسال فیش سفارش #{fa(order_id)}</b>\n"
                       f"مبلغ قابل پرداخت: <b>{money(order['total'])} تومان</b>\n"
                       f"شماره کارت: <code>{esc(db.setting('card_number') or 'هنوز تنظیم نشده')}</code>\n"
                       + (f"به نام: <b>{esc(db.setting('card_holder'))}</b>\n" if db.setting('card_holder') else "")
                       + f"\n{esc(db.setting('payment_instructions'))}\n\nتصویر یا PDF فیش را ارسال کن.")
            bot.send_message(message.chat.id, payment)
            return
        except (ValueError, ShopError):
            bot.send_message(message.chat.id, "سفارش پیدا نشد یا متعلق به حساب شما نیست.", reply_markup=_main_keyboard(uid))
            return
    name = esc(db.setting("shop_name"))
    welcome = esc(db.setting("welcome_text"))
    text = f"🏬 <b>{name}</b>\n\n{welcome}\n\nاز فروشگاه دیدن کن 👇"
    bot.send_message(message.chat.id, text, reply_markup=_main_keyboard(uid))


@bot.message_handler(commands=["panel", "admin"], chat_types=["private"])
def cmd_admin(message):
    if not is_admin(message.from_user.id):
        bot.send_message(message.chat.id, "⛔ این دستور فقط برای مدیر فروشگاه است.")
        return
    db.clear_state(message.from_user.id)
    bot.send_message(message.chat.id, settings_text(), reply_markup=_admin_keyboard())


def _admin_keyboard():
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.row(B("➕ افزودن محصول", callback_data="sh:a:add"), B("📦 محصولات", callback_data="sh:a:products:1"))
    kb.row(B("🧾 فیش‌های جدید", callback_data="sh:a:pending"), B("📦 همه سفارش‌ها", callback_data="sh:a:orders"))
    kb.row(B("📊 آمار فروش", callback_data="sh:a:stats"), B("📈 گزارش دوره‌ای", callback_data="ap:report"))
    kb.row(B("🔎 جستجوی سفارش", callback_data="ap:search"), B("⏳ پرداخت‌نشده‌ها", callback_data="ap:unpaid"))
    kb.row(B("💲 تغییر گروهی قیمت", callback_data="ap:price"), B("📑 کپی محصول", callback_data="ap:copylist"))
    kb.row(B("🚫 مسدودسازی", callback_data="ap:block"), B("👥 ادمین کمکی", callback_data="ap:staff"))
    daily = "🌙 گزارش شبانه: " + ("خاموش" if db.setting("daily_report") == "0" else "روشن")
    kb.row(B("✉️ پیام به مشتری", callback_data="ap:msg"), B("📥 موجودی گروهی", callback_data="ap:stock"))
    kb.add(B(daily, callback_data="ap:daily"))
    kb.row(B("🥇 تخفیف خرید اول", callback_data="sh:a:extra:first_order_percent"),
           B("💎 تخفیف وفاداری", callback_data="sh:a:extra:loyalty_percent"))
    kb.row(B("🎡 گردونه‌ی شانس", callback_data="sh:a:extra:wheel_max_percent"))
    kb.row(B("🎁 بسته‌بندی کادویی", callback_data="sh:a:extra:gift_wrap_price"),
           B("🆓 ارسال رایگان", callback_data="sh:a:extra:free_shipping_min"))
    kb.row(B("🎨 ظاهر فروشگاه", callback_data="sh:a:appearance"), B("🚚 روش‌های ارسال", callback_data="sh:a:shipping"))
    kb.row(B("🏷 ساخت کد تخفیف", callback_data="sh:a:coupon"), B("📣 پیام همگانی", callback_data="sh:a:broadcast"))
    kb.row(B("📤 خروجی اکسل", callback_data="sh:a:excel"), B("💾 بک‌آپ و بازیابی", callback_data="sh:a:backup"))
    kb.row(B("⚠️ موجودی کم", callback_data="sh:a:low"), B("🎟 مدیریت کدها", callback_data="sh:a:coupons"))
    kb.row(B("⭐ مدیریت نظرها", callback_data="sh:a:reviews"))
    kb.add(B("🎁 محصولات بدون برچسب هدیه", callback_data="sh:a:giftuntagged:1"))
    kb.add(B("📚 کلیدواژه‌های کادویاب", callback_data="sh:a:gk"))
    paused = db.setting("maintenance") == "1"
    kb.row(B("🏆 پرفروش‌ها", callback_data="sh:a:best"), B("👑 مشتریان برتر", callback_data="sh:a:top"))
    kb.row(B("▶️ شروع سفارش‌گیری" if paused else "⏸ توقف سفارش‌گیری", callback_data=f"sh:a:pause:{0 if paused else 1}"))
    kb.row(B("🗂 مدیریت دسته‌ها", callback_data="sh:a:catlist"), B("🚛 ثبت کد رهگیری", callback_data="sh:a:track"))
    kb.row(B("🤖 پاسخ خودکار", callback_data="sh:a:auto"))
    kb.add(B("📢 پیام تبلیغاتی", callback_data="ad:menu"))
    kb.add(B("📖 راهنما", callback_data="sh:a:help"), B("🏠 فروشگاه", callback_data="sh:home"))
    return kb


# --------------------------------------------------------------------- promo
@bot.message_handler(commands=["promo"], chat_types=["private"])
def cmd_promo(message):
    if is_admin(message.from_user.id):
        bot.send_message(message.chat.id, "📢 چه چیزی را تبلیغ کنیم؟", reply_markup=shop_promo.picker(db))


@bot.callback_query_handler(func=lambda c: (c.data or "").startswith("ad:"))
def callback_promo(call):
    if not is_admin(call.from_user.id):
        bot.answer_callback_query(call.id, "⛔ دسترسی نداری.")
        return
    key, style = shop_promo.promo.split_style(call.data[3:])
    try:
        if key == "menu":
            bot.send_message(call.message.chat.id, "📢 چه چیزی را تبلیغ کنیم؟", reply_markup=shop_promo.picker(db))
            bot.answer_callback_query(call.id)
            return
        built = shop_promo.build(db, key, bot.get_me().username, style)
        if not built:
            bot.answer_callback_query(call.id, "این مورد دیگر موجود نیست.", show_alert=True)
            return
        photo = None
        if key.startswith("p_"):
            photo = db.one("SELECT file_id FROM product_images WHERE product_id=? ORDER BY sort_order,id LIMIT 1", (int(key[2:]),))
        if photo:                       # تبلیغ محصول با عکس خودش
            bot.send_photo(call.message.chat.id, photo["file_id"], caption=built[0], reply_markup=built[1])
        else:
            bot.send_message(call.message.chat.id, built[0], reply_markup=built[1], disable_web_page_preview=True)
        fresh = style is None              # از فهرست، نه از منوی قالب
        shop_promo.promo.send_style_picker(bot, call.message.chat.id, f"ad:{key}",
                                           shop_promo.DEFAULT_STYLE.get(key, 0) if fresh else style,
                                           None if fresh else call.message.message_id)
        bot.answer_callback_query(call.id, "✅ همین پیام را فوروارد کن.")
    except Exception:
        log.exception("promo failed")
        bot.answer_callback_query(call.id, "❌ ساخته نشد؛ دوباره امتحان کن.", show_alert=True)


# ----------------------------------------------------------------- callbacks
@bot.callback_query_handler(func=lambda c: (c.data or "").startswith("sh:"))
def callback_shop(call):
    uid, chat_id, message_id = call.from_user.id, call.message.chat.id, call.message.message_id
    parts = (call.data or "").split(":")
    act = parts[1] if len(parts) > 1 else ""
    try:
        if act == "ship":
            _handle_shipping_callback(call, int(parts[2]))
            return
        if act == "gift":
            _gift_callback(call, parts[2:])
            return
        if act == "a":
            _admin_callback(call, parts[2:])
            return
        bot.answer_callback_query(call.id)
        if act == "home":
            cmd_start(type("M", (), {"from_user": call.from_user, "chat": call.message.chat})())
            return
        if act == "cats":
            bot.send_message(chat_id, "🗂 <b>دسته‌بندی محصولات</b>", reply_markup=_categories_kb()); return
        if act == "cat":
            cid, page = int(parts[2]), int(parts[3])
            result, kb = _products_page(cid, page)
            title = "همه محصولات" if cid == 0 else (db.one("SELECT title FROM categories WHERE id=?", (cid,))["title"] if db.one("SELECT title FROM categories WHERE id=?", (cid,)) else "دسته‌بندی")
            text = f"🛍 <b>{esc(title)}</b>\nمحصولات: {fa(result['total'])}"
            try:
                bot.edit_message_text(text, chat_id, message_id, reply_markup=kb)
            except Exception:
                try:
                    bot.delete_message(chat_id, message_id)
                except Exception:
                    pass
                bot.send_message(chat_id, text, reply_markup=kb)
            return
        if act == "product":
            _show_product(chat_id, int(parts[2]), int(parts[3]), message_id,
                          int(parts[4]) if len(parts) > 4 else 0); return
        if act == "add":
            pid, vid = int(parts[2]), int(parts[3])
            svc.add_to_cart(uid, pid, 1, vid or None)
            try:
                bot.send_message(chat_id, "✅ به سبد خرید اضافه شد.", reply_markup=_cart_short_kb())
            except Exception:
                pass
            return
        if act == "cart":
            text, kb = _cart_text(uid)
            bot.send_message(chat_id, text, reply_markup=kb); return
        if act in ("remove", "uncoupon"):
            if act == "remove":
                svc.remove_cart_item(uid, int(parts[2]))
            else:
                db.set_setting(f"user_coupon_{uid}", "")
            text, kb = _cart_text(uid)
            try:
                bot.edit_message_text(text, chat_id, message_id, reply_markup=kb)
            except Exception:
                bot.send_message(chat_id, text, reply_markup=kb)
            return
        if act == "coupon":
            db.set_state(uid, "coupon", {})
            bot.send_message(chat_id, "🏷 کد تخفیف را بفرست. برای انصراف /cancel")
            return
        if act == "checkout":
            if db.setting("kyc_required") == "1":     # قبل از پرسیدن مشخصات خریدار
                bot.send_message(chat_id, "⏸ فروش این فروشگاه موقتاً غیرفعال است."); return
            cart = svc.cart(uid)
            if not cart["items"]:
                bot.send_message(chat_id, "سبد خرید خالی است."); return
            if any(i["problem"] for i in cart["items"]):
                text, kb = _cart_text(uid)
                bot.send_message(chat_id, text, reply_markup=kb); return
            db.set_state(uid, "checkout_name", {})
            last = _last_address(uid)
            if last:
                kb = types.InlineKeyboardMarkup()
                kb.add(B("📍 ارسال به همین نشانی", callback_data="sh:lastaddr"))
                bot.send_message(chat_id, f"<b>نشانی سفارش قبلی:</b>\n{esc(last['receiver_name'])} · {esc(last['phone'])}\n"
                                          f"{esc_limit(last['address'], 1500)}\n\nیا برای نشانی جدید، نام و نام خانوادگی گیرنده را بفرست.",
                                 reply_markup=kb)
            else:
                bot.send_message(chat_id, "👤 نام و نام خانوادگی گیرنده را بفرست.")
            return
        if act == "orders":
            rows = svc.my_orders(uid, 15)
            if not rows:
                bot.send_message(chat_id, "هنوز سفارشی ثبت نکرده‌ای.", reply_markup=_main_keyboard(uid)); return
            kb = types.InlineKeyboardMarkup(row_width=1)
            lines = ["📦 <b>سفارش‌های من</b>"]
            for o in rows:
                lines.append(f"#{fa(o['id'])} · {money(o['total'])} تومان · {esc(_order_status_label(o))}")
                if o["status"] == "awaiting_payment" and o["payment_status"] != "pending_review":
                    kb.row(B(f"📸 فیش سفارش #{fa(o['id'])}", callback_data=f"sh:receipt:{o['id']}"),
                           B(f"لغو سفارش #{fa(o['id'])}", callback_data=f"sh:cancel:{o['id']}"))
            for o in rows:
                code = db.setting(f"tracking_{o['id']}")
                if post.url(code):
                    kb.add(types.InlineKeyboardButton(f"📮 پیگیری پستی #{fa(o['id'])}", url=post.url(code)))
                elif code:
                    lines.append(f"کد رهگیری #{fa(o['id'])}: <code>{esc(code)}</code>")
            for o in rows:
                kb.add(B(f"🔁 سفارش دوباره #{fa(o['id'])}", callback_data=f"sh:reorder:{o['id']}"))
            kb.add(B("🏠 خانه", callback_data="sh:home"))
            bot.send_message(chat_id, "\n".join(lines), reply_markup=kb); return
        if act == "gp":
            _gift_plus(chat_id, uid, parts[2], parts[3:]); return
        if act == "abuse":
            db.set_state(uid, "abuse", {})
            bot.send_message(chat_id, "🚩 مشکل را بنویس. این پیام برای مدیر پلتفرم است، نه فروشنده. برای انصراف /cancel"); return
        if act == "wheel":
            percent = svc.spin_wheel(uid)
            bot.send_message(chat_id, f"🎡 بردی: <b>{fa(percent)}٪ تخفیف</b>\nتا ۷ روز روی سفارش بعدی‌ات خودکار اعمال می‌شود.",
                             reply_markup=_cart_short_kb()); return
        if act == "reorder":
            result = svc.reorder(uid, int(parts[2]))
            text = "✅ به سبد خرید اضافه شد." if result["added"] else "❌ کالاهای این سفارش الان قابل خرید نیستند."
            if result["added"] and result["skipped"]:
                text += "\nاضافه نشد: " + "، ".join(esc(t) for t in result["skipped"])
            kb = types.InlineKeyboardMarkup()
            kb.add(B("🛒 دیدن سبد", callback_data="sh:cart"))
            bot.send_message(chat_id, text, reply_markup=kb); return
        if act in ("giftyes", "giftno", "giftskip"):
            st = db.get_state(uid) or {}
            if st.get("state") != ("checkout_giftmsg" if act == "giftskip" else "checkout_gift"):
                bot.send_message(chat_id, "این دکمه منقضی شده است؛ از سبد خرید دوباره شروع کن."); return
            data = st["data"]
            if act == "giftyes":
                data["gift_wrap"] = True
                db.set_state(uid, "checkout_giftmsg", data)
                kb = types.InlineKeyboardMarkup()
                kb.add(B("بدون پیام", callback_data="sh:giftskip"))
                bot.send_message(chat_id, "💌 پیام تبریک روی کارت را بنویس (تا ۳۰۰ نویسه):", reply_markup=kb); return
            data.setdefault("gift_wrap", False)
            _ask_shipping(chat_id, uid, data); return
        if act == "receipt":
            oid = int(parts[2])
            order = svc.order(uid, oid)
            if order["status"] != "awaiting_payment" or order["payment_status"] == "pending_review":
                bot.send_message(chat_id, "این سفارش در حال حاضر آماده دریافت فیش نیست."); return
            db.set_state(uid, "receipt", {"order_id": oid})
            bot.send_message(chat_id, f"📸 تصویر یا PDF فیش سفارش #{fa(oid)} را ارسال کن.\nمبلغ: {money(order['total'])} تومان")
            return
        if act == "cancel":
            oid = int(parts[2])
            order = svc.cancel_order(uid, oid)
            state_now = db.get_state(uid) or {}
            if state_now.get("state") == "receipt" and state_now.get("data", {}).get("order_id") == oid:
                db.clear_state(uid)
            bot.send_message(chat_id, f"✅ سفارش #{fa(oid)} لغو شد و موجودی به فروشگاه برگشت.")
            return
        if act == "search":
            db.set_state(uid, "search", {})
            bot.send_message(chat_id, "🔎 نام محصول (یا بخشی از آن) را بفرست. برای انصراف /cancel")
            return
        if act == "quick" and parts[2] in _QUICK:
            db.clear_state(uid)
            _show_quick(chat_id, parts[2]); return
        if act == "show":  # new message, so the assistant answer stays
            _show_product(chat_id, int(parts[2])); return
        if act == "ai":
            _start_ai(chat_id, uid)
            return
        if act == "support":
            db.set_state(uid, "support", {})
            bot.send_message(chat_id, "💬 پیامت را بنویس (متن یا عکس)؛ مستقیم به مدیر فروشگاه می‌رسد. برای انصراف /cancel")
            return
        if act == "lastaddr":
            if (db.get_state(uid) or {}).get("state") != "checkout_name":
                bot.send_message(chat_id, "این دکمه منقضی شده است؛ از سبد خرید دوباره شروع کن."); return
            last = _last_address(uid)
            if last:
                _ask_shipping(chat_id, uid, dict(last))
            return
        if act == "about":
            bot.send_message(chat_id, esc(db.setting("about_text")) + ("\n\n" + esc(db.setting("support_text")) if db.setting("support_text") else ""),
                             reply_markup=_main_keyboard(uid)); return
        if act == "noop":
            bot.send_message(chat_id, "این گزینه در حال حاضر موجود نیست."); return
        if act == "admin":
            if not is_admin(uid):
                bot.send_message(chat_id, "⛔ دسترسی ندارید."); return
            bot.send_message(chat_id, settings_text(), reply_markup=_admin_keyboard()); return
    except ShopError as exc:
        bot.send_message(chat_id, f"❌ {esc(exc.message)}")
    except Exception as exc:
        log.exception("callback error")
        bot.send_message(chat_id, "❌ خطایی رخ داد؛ دوباره تلاش کن.")


def _cart_short_kb():
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.row(B("🧺 مشاهده سبد", callback_data="sh:cart"), B("🗂 ادامه خرید", callback_data="sh:cats"))
    return kb


def _admin_callback(call, parts):
    uid, chat_id = call.from_user.id, call.message.chat.id
    staff_ok = parts[0] in ("approve", "reject") and admin_plus.is_staff(db, uid)
    if not (is_admin(uid) or staff_ok):
        bot.answer_callback_query(call.id, "⛔ فقط مدیر فروشگاه", show_alert=True)
        return
    try:
        bot.answer_callback_query(call.id)
    except Exception:
        pass
    act = parts[0]
    if act == "auto":
        _show_auto_panel(chat_id)
        return
    if act == "automissed":
        rows = sorted(reversed(autoreply.load_missed(db)), key=lambda x: -x["n"])
        kb = types.InlineKeyboardMarkup(row_width=1)
        for x in rows[:10]:
            kb.add(B(f"✍️ جواب بده: {x['q'][:40]}", callback_data=f"sh:a:autoteach:{autoreply.question_key(x['q'])}"))
        kb.add(B("➕ افزودن سؤال و جواب", callback_data="sh:a:autoadd"),
               B("🧹 پاک کردن فهرست", callback_data="sh:a:automissedclear"),
               B("↩️ برگشت", callback_data="sh:a:auto"))
        body = "\n".join(f"• {esc(x['q'])} ({fa(x['n'])} بار)" for x in rows) or "فهرست خالی است."
        bot.send_message(chat_id, "❔ <b>سؤال‌هایی که ربات جوابشان را نمی‌دانست</b>\n" + body, reply_markup=kb)
        return
    if act == "autoteach":
        key = parts[1] if len(parts) > 1 else ""
        question = next((x["q"] for x in autoreply.load_missed(db) if autoreply.question_key(x["q"]) == key), "")
        if not question:
            bot.send_message(chat_id, "این سؤال دیگر در فهرست نیست.")
            return
        db.set_state(uid, "auto_teach", {"q": question})
        bot.send_message(chat_id, f"✍️ جواب «{esc(question)}» را بفرست. از این به بعد ربات خودش جواب می‌دهد. برای انصراف /cancel")
        return
    if act == "automissedclear":
        db.set_setting("auto_missed", "[]")
        _show_auto_panel(chat_id)
        return
    if act == "autotoggle":
        db.set_setting("auto_enabled", "0" if db.setting("auto_enabled") == "1" else "1")
        _show_auto_panel(chat_id)
        return
    if act == "autohours":
        db.set_state(uid, "auto_hours", {})
        bot.send_message(chat_id, "🕘 ساعت‌های کار پاسخ خودکار را به وقت ایران بفرست.\n"
                                  "مثال: <code>9-13, 16:30-22</code>\nشب تا صبح: <code>22-8</code>\nشبانه‌روزی: <code>24</code>")
        return
    if act == "autoadd":
        db.set_state(uid, "auto_faq", {})
        bot.send_message(chat_id, "➕ سؤال و جواب را این‌طور بفرست:\n<code>گارانتی، ضمانت = همه کالاها ۷ روز ضمانت دارند.</code>\n"
                                  "سمت راست «=» کلمه‌های کلیدی (با ویرگول) و سمت چپ آن پاسخ است.")
        return
    if act == "autotopic":
        key = parts[1] if len(parts) > 1 else ""
        if key in autoreply.TOPICS:
            db.set_state(uid, "auto_topic", {"key": key})
            bot.send_message(chat_id, f"✏️ پاسخ «{autoreply.TOPICS[key][0]}» را بفرست. برای پاک کردن «-» و برای انصراف /cancel")
        return
    if act == "autodel":
        faq = autoreply.load_faq(db)
        index = int(parts[1]) if len(parts) > 1 else -1
        if 0 <= index < len(faq):
            del faq[index]
            db.set_setting("auto_faq", json.dumps(faq, ensure_ascii=False))
        _show_auto_panel(chat_id)
        return
    if act == "reply":
        db.set_state(uid, "support_reply", {"user_id": int(parts[1])})
        bot.send_message(chat_id, "✍️ متن پاسخ را بفرست. برای انصراف /cancel")
        return
    if act == "add":
        db.set_state(uid, "add_title", {})
        bot.send_message(chat_id, "➕ <b>افزودن محصول · مرحله ۱ از ۶</b>\nنام محصول را بفرست. برای لغو /cancel")
    elif act == "products":
        page = int(parts[1]) if len(parts) > 1 else 1
        rows = db.all(
            "SELECT p.id,p.title,p.price,p.stock,p.active, "
            "CASE WHEN EXISTS(SELECT 1 FROM variants v WHERE v.product_id=p.id) "
            "THEN (SELECT COALESCE(SUM(v2.stock),0) FROM variants v2 WHERE v2.product_id=p.id AND v2.active=1) "
            "ELSE p.stock END display_stock FROM products p ORDER BY p.id DESC LIMIT 15 OFFSET ?",
            ((page - 1) * 15,))
        kb = types.InlineKeyboardMarkup(row_width=1)
        for r in rows:
            kb.add(B(f"#{r['id']} · {r['title'][:28]} · {money(r['price'])} · موجودی {fa(r['display_stock'])} {'✅' if r['active'] else '⛔'}",
                     callback_data=f"sh:a:product:{r['id']}"))
        if page > 1: kb.add(B("⬅️ قبلی", callback_data=f"sh:a:products:{page-1}"))
        if len(rows) == 15: kb.add(B("بعدی ➡️", callback_data=f"sh:a:products:{page+1}"))
        kb.add(B("↩️ پنل", callback_data="sh:a:home"))
        bot.send_message(chat_id, "📦 <b>مدیریت محصولات</b>", reply_markup=kb)
    elif act == "product":
        pid = int(parts[1])
        p = db.one(
            "SELECT p.*,CASE WHEN EXISTS(SELECT 1 FROM variants v WHERE v.product_id=p.id) "
            "THEN (SELECT COALESCE(SUM(v2.stock),0) FROM variants v2 WHERE v2.product_id=p.id AND v2.active=1) "
            "ELSE p.stock END display_stock FROM products p WHERE p.id=?", (pid,))
        if not p:
            bot.send_message(chat_id, "محصول پیدا نشد."); return
        has_variants = bool(db.one("SELECT 1 FROM variants WHERE product_id=? LIMIT 1", (pid,)))
        kb = types.InlineKeyboardMarkup(row_width=2)
        if has_variants:
            kb.add(B("💰 تغییر قیمت", callback_data=f"sh:a:price:{pid}"))
        else:
            kb.row(B("📦 تغییر موجودی", callback_data=f"sh:a:stock:{pid}"), B("💰 تغییر قیمت", callback_data=f"sh:a:price:{pid}"))
        kb.row(B("🎨 مدیریت تنوع‌ها", callback_data=f"sh:a:variants:{pid}"), B("⭐ پیشنهاد ویژه", callback_data=f"sh:a:featured:{pid}"))
        kb.add(B("🎁 برچسب هدیه", callback_data=f"sh:a:gifttags:{pid}"))
        kb.row(B("✅ فعال‌سازی" if not p["active"] else "⛔ غیرفعال‌سازی", callback_data=f"sh:a:toggle:{pid}"))
        kb.row(B("✏️ ویرایش نام", callback_data=f"sh:a:edit:title:{pid}"), B("📝 ویرایش توضیحات", callback_data=f"sh:a:edit:description:{pid}"))
        kb.add(B("↩️ محصولات", callback_data="sh:a:products:1"))
        bot.send_message(chat_id, f"<b>#{pid} {esc(p['title'])}</b>\nقیمت: {money(p['price'])}\nموجودی قابل فروش: {fa(p['display_stock'])}", reply_markup=kb)
    elif act == "gifttags":
        pid = int(parts[1])
        _show_gift_tags(chat_id, pid)
    elif act == "giftflip":
        pid, kind, value = int(parts[1]), parts[2], parts[3]
        if value not in gift.OPTIONS.get(kind, {}) or not db.one("SELECT 1 FROM products WHERE id=?", (pid,)):
            bot.send_message(chat_id, "محصول یا برچسب پیدا نشد.")
            return
        gift.toggle_tag(db, pid, kind, value)
        _show_gift_tags(chat_id, pid)
    elif act == "giftauto":
        pid = int(parts[1])
        gift.reset_tags(db, pid)
        _show_gift_tags(chat_id, pid)
    elif act == "giftuntagged":
        page = max(1, min(int(parts[1]) if len(parts) > 1 else 1, 1000))
        found = gift.undetected_products(db)
        kb = types.InlineKeyboardMarkup(row_width=1)
        for row in found[(page - 1) * 15:page * 15]:
            kb.add(B(f"#{row['id']} · {row['title'][:38]}", callback_data=f"sh:a:gifttags:{row['id']}"))
        if page > 1:
            kb.add(B("⬅️ قبلی", callback_data=f"sh:a:giftuntagged:{page - 1}"))
        if len(found) > page * 15:
            kb.add(B("بعدی ➡️", callback_data=f"sh:a:giftuntagged:{page + 1}"))
        kb.add(B("📚 کلیدواژه‌ها", callback_data="sh:a:gk"), B("↩️ پنل", callback_data="sh:a:home"))
        bot.send_message(chat_id, f"🎁 <b>محصولاتی که برچسبی ندارند و چیزی هم تشخیص داده نشد</b>: {fa(len(found))}",
                         reply_markup=kb)
    elif act == "gk":
        kind = parts[1] if len(parts) > 1 else ""
        kb = types.InlineKeyboardMarkup(row_width=2)
        if kind in gift.OPTIONS:
            kb.add(*[B(label, callback_data=f"sh:a:gkv:{kind}:{value}") for value, label in gift.OPTIONS[kind].items()])
            kb.add(B("↩️ بازگشت", callback_data="sh:a:gk"))
        else:
            kb.add(*[B(label, callback_data=f"sh:a:gk:{key}") for key, label in _GIFT_KINDS.items()])
            kb.add(B("↩️ پنل", callback_data="sh:a:home"))
        bot.send_message(chat_id, "📚 <b>کلیدواژه‌های کادویاب</b>\nاگر یکی از این کلمه‌ها در نام، توضیح یا دسته‌ی محصول باشد، "
                                  "برچسبش خودکار تشخیص داده می‌شود.", reply_markup=kb)
    elif act == "gkv":
        kind, value = parts[1], parts[2]
        _show_gift_keywords(chat_id, kind, value, int(parts[3]) if len(parts) > 3 else 1)
    elif act == "gkdel":
        kind, value = parts[1], parts[2]
        if value in gift.OPTIONS.get(kind, {}):
            gift.remove_keyword(db, kind, value, parts[3])
            _show_gift_keywords(chat_id, kind, value)
    elif act == "gkadd":
        kind, value = parts[1], parts[2]
        if value in gift.OPTIONS.get(kind, {}):
            db.set_state(uid, "gift_keyword", {"kind": kind, "value": value})
            bot.send_message(chat_id, f"کلیدواژه‌های تازه برای «{gift.OPTIONS[kind][value]}» را بفرست؛ "
                                      "چند مورد را با ویرگول یا خط جدید جدا کن. برای انصراف /cancel")
    elif act in ("stock", "price"):
        pid = int(parts[1])
        db.set_state(uid, f"edit_{act}", {"product_id": pid})
        bot.send_message(chat_id, "مقدار جدید را به عدد بفرست.")
    elif act == "toggle":
        pid = int(parts[1]); db.execute("UPDATE products SET active=1-active,updated_at=CURRENT_TIMESTAMP WHERE id=?", (pid,))
        bot.send_message(chat_id, "✅ وضعیت محصول تغییر کرد.", reply_markup=_admin_keyboard())
    elif act == "featured":
        pid = int(parts[1]); db.execute("UPDATE products SET featured=1-featured,updated_at=CURRENT_TIMESTAMP WHERE id=?", (pid,))
        bot.send_message(chat_id, "✅ وضعیت پیشنهاد ویژه تغییر کرد.", reply_markup=_admin_keyboard())
    elif act == "pending":
        pending = svc.pending_receipt_orders(limit=10)
        if not pending:
            bot.send_message(chat_id, "✅ فیشی در انتظار بررسی نیست.", reply_markup=_admin_keyboard()); return
        for row in pending:
            receipt = db.one("SELECT * FROM receipts WHERE order_id=? AND status='pending' ORDER BY id DESC LIMIT 1", (row["id"],))
            if receipt:
                cap = (f"🧾 <b>سفارش #{fa(row['id'])}</b>\nخریدار: {esc(row['first_name'])} (@{esc(row['username'])})\n"
                       f"مبلغ: <b>{money(row['total'])} تومان</b>\nگیرنده: {esc(row['receiver_name'])}\nتلفن: {esc(row['phone'])}\n"
                       f"نشانی: {esc_limit(row['address'], 600)}")
                kb = types.InlineKeyboardMarkup()
                kb.row(B("✅ تایید فیش", callback_data=f"sh:a:approve:{receipt['id']}"), B("❌ رد فیش", callback_data=f"sh:a:reject:{receipt['id']}"))
                _send_receipt(chat_id, receipt["file_id"], cap, kb)
    elif act in ("approve", "reject"):
        rid = int(parts[1])
        receipt = db.one("SELECT * FROM receipts WHERE id=?", (rid,))
        if not receipt:
            bot.send_message(chat_id, "فیش پیدا نشد."); return
        order = svc.review_receipt(uid, rid, act == "approve")
        label = "تایید شد ✅" if act == "approve" else "رد شد ❌"
        retry_kb = None
        if act == "reject":
            retry_kb = types.InlineKeyboardMarkup().add(B("📸 ارسال فیش جدید", callback_data=f"sh:receipt:{order['id']}"))
        try:
            bot.send_message(order["user_id"], f"وضعیت فیش سفارش #{fa(order['id'])}: {label}" + ("\nسفارش وارد مرحله آماده‌سازی شد." if act == "approve" else "\nلطفاً فیش جدید بفرست یا با پشتیبانی تماس بگیر."), reply_markup=retry_kb)
        except Exception:
            pass
        bot.send_message(chat_id, f"فیش سفارش #{fa(order['id'])} {label}")
    elif act == "orders":
        rows = svc.orders_for_admin(limit=25)
        kb = types.InlineKeyboardMarkup(row_width=1)
        for row in rows:
            label = f"#{fa(row['id'])} · {money(row['total'])} تومان · {_order_status_label(row)}"
            kb.add(B(label[:60], callback_data=f"sh:a:order:{row['id']}"))
        kb.add(B("↩️ پنل", callback_data="sh:a:home"))
        bot.send_message(chat_id, "📦 <b>آخرین سفارش‌ها</b>", reply_markup=kb)
    elif act == "order":
        order = svc.admin_order(int(parts[1]))
        lines = [f"📦 <b>سفارش #{fa(order['id'])}</b>",
                 f"وضعیت: {_order_status_label(order)}",
                 f"مشتری: {esc(order['first_name'])} (@{esc(order['username'])}) · <code>{order['user_id']}</code>",
                 f"گیرنده: {esc(order['receiver_name'])} · {esc(order['phone'])}",
                 f"نشانی: {esc(order['address'])}",
                 f"ارسال: {esc(order['shipping_title'])} · {money(order['shipping_cost'])} تومان"]
        if order["gift_wrap"]:
            lines.append(_gift_lines(order).strip())
        if order["note"]:
            lines.append(f"📝 {esc(order['note'])}")
        for item in order['items']:
            lines.append(f"• {esc(item['product_title'])} {('· '+esc(item['variant_title'])) if item['variant_title'] else ''} × {fa(item['quantity'])} = {money(item['line_total'])}")
        lines.append(f"<b>جمع نهایی: {money(order['total'])} تومان</b>")
        kb = types.InlineKeyboardMarkup(row_width=2)
        transitions = {
            "awaiting_payment": [],
            "confirmed": [("در حال آماده‌سازی", "processing"), ("لغو سفارش", "cancelled")],
            "processing": [("ارسال شد", "shipped"), ("لغو سفارش", "cancelled")],
            "shipped": [("تحویل شد", "delivered")],
        }.get(order['status'], [])
        if order['status'] == "awaiting_payment" and order['payment_status'] != "pending_review":
            transitions = [("لغو سفارش", "cancelled")]
        for label, target in transitions:
            kb.add(B(label, callback_data=f"sh:a:status:{order['id']}:{target}"))
        if order['status'] in ("confirmed", "processing", "shipped"):
            kb.add(B("🚛 ثبت کد رهگیری", callback_data=f"ap:code:{order['id']}"))
        code = db.setting(f"tracking_{order['id']}")
        if post.url(code):
            kb.add(types.InlineKeyboardButton("📮 پیگیری در سایت پست", url=post.url(code)))
        kb.add(B("✉️ پیام به مشتری", callback_data=f"ap:to:{order['user_id']}"))
        kb.add(B("↩️ همه سفارش‌ها", callback_data="sh:a:orders"))
        bot.send_message(chat_id, "\n".join(lines), reply_markup=kb)
    elif act == "status":
        order = svc.transition_order(uid, int(parts[1]), parts[2])
        labels = {"processing": "در حال آماده‌سازی", "shipped": "ارسال شد", "delivered": "تحویل شد", "cancelled": "لغو شد"}
        try:
            bot.send_message(order["user_id"], f"📦 وضعیت سفارش #{fa(order['id'])} تغییر کرد: <b>{labels[order['status']]}</b>")
        except Exception:
            log.exception("order status notification failed")
        bot.send_message(chat_id, f"✅ وضعیت سفارش #{fa(order['id'])} تغییر کرد: {labels[order['status']]}")
    elif act == "variants":
        pid = int(parts[1])
        product = db.one("SELECT id,title FROM products WHERE id=?", (pid,))
        if not product:
            bot.send_message(chat_id, "محصول پیدا نشد."); return
        rows = db.all("SELECT * FROM variants WHERE product_id=? ORDER BY id", (pid,))
        kb = types.InlineKeyboardMarkup(row_width=1)
        for v in rows:
            details = f"{v['title']} · رنگ {v['color'] or '—'} · سایز {v['size'] or '—'} · موجودی {fa(v['stock'])}"
            kb.add(B(details[:60], callback_data=f"sh:a:variantstock:{v['id']}"))
            kb.add(B("⛔ غیرفعال‌سازی تنوع" if v['active'] else "✅ فعال‌سازی تنوع",
                     callback_data=f"sh:a:varianttoggle:{v['id']}"))
        kb.add(B("↩️ محصول", callback_data=f"sh:a:product:{pid}"))
        bot.send_message(chat_id, f"🎨 <b>تنوع‌های {esc(product['title'])}</b>\nبرای افزودن تنوع از دستور /variant استفاده کن.", reply_markup=kb)
    elif act == "variantstock":
        vid = int(parts[1])
        if not db.one("SELECT id FROM variants WHERE id=?", (vid,)):
            bot.send_message(chat_id, "تنوع پیدا نشد."); return
        db.set_state(uid, "edit_variant_stock", {"variant_id": vid})
        bot.send_message(chat_id, "موجودی جدید این تنوع را به عدد بفرست.")
    elif act == "varianttoggle":
        vid = int(parts[1])
        db.execute("UPDATE variants SET active=1-active WHERE id=?", (vid,))
        variant = db.one("SELECT product_id FROM variants WHERE id=?", (vid,))
        if variant:
            bot.send_message(chat_id, "✅ وضعیت تنوع تغییر کرد.", reply_markup=types.InlineKeyboardMarkup().add(
                B("↩️ بازگشت به تنوع‌ها", callback_data=f"sh:a:variants:{variant['product_id']}")))
    elif act == "stats":
        s = svc.admin_stats()
        bot.send_message(chat_id, f"📊 <b>آمار فروشگاه</b>\nکاربران: {fa(s['users'])}\nمحصولات فعال: {fa(s['products'])}\nسفارش‌های پرداخت‌شده: {fa(s['orders'])}\nدرآمد تاییدشده: {money(s['revenue'])} تومان\nفیش‌های در انتظار: {fa(s['pending_receipts'])}", reply_markup=_admin_keyboard())
    elif act == "appearance":
        kb = types.InlineKeyboardMarkup(row_width=2)
        for key, label in (("shop_name","نام فروشگاه"),("welcome_text","متن خوش‌آمد"),("about_text","درباره"),("support_text","پشتیبانی"),("brand_color","رنگ اصلی"),("card_number","شماره کارت"),("card_holder","نام صاحب کارت"),("payment_instructions","راهنمای پرداخت")):
            kb.add(B(label, callback_data=f"sh:a:setting:{key}"))
        kb.row(B("🖼 بنر فروشگاه", callback_data="sh:a:asset:banner"), B("لوگوی فروشگاه", callback_data="sh:a:asset:logo"))
        kb.add(B("↩️ پنل", callback_data="sh:a:home"))
        bot.send_message(chat_id, "🎨 <b>تنظیم ظاهر و پرداخت</b>", reply_markup=kb)
    elif act == "asset":
        kind = parts[1]
        if kind not in ("banner", "logo"): return
        db.set_state(uid, f"setting_{kind}", {})
        bot.send_message(chat_id, "تصویر را ارسال کن؛ تصویر قبلی جایگزین می‌شود.")
    elif act == "setting":
        key = parts[1]
        if key not in {"shop_name","welcome_text","about_text","support_text","brand_color","card_number","card_holder","payment_instructions"}:
            return
        db.set_state(uid, "setting", {"key": key})
        bot.send_message(chat_id, f"مقدار جدید «{esc(key)}» را بفرست."
                         + ("" if key in ("shop_name", "brand_color") else " برای پاک کردن «-» بفرست."))
    elif act == "extra" and parts[1] in ("first_order_percent", "loyalty_percent", "wheel_max_percent"):
        db.set_state(uid, "extra", {"key": parts[1]})
        bot.send_message(chat_id, "درصد را بفرست (۱ تا ۹۰)؛ ۰ = خاموش."
                         + (" برای مشتریانی با حداقل ۳ سفارش تأییدشده." if parts[1] == "loyalty_percent" else "")
                         + (" این عدد سقف جایزه است." if parts[1] == "wheel_max_percent" else ""))
    elif act == "extra" and parts[1] in ("gift_wrap_price", "free_shipping_min"):
        db.set_state(uid, "extra", {"key": parts[1]})
        bot.send_message(chat_id, "هزینه‌ی بسته‌بندی را به تومان بفرست (۰ = رایگان). برای خاموش کردن «-» بفرست."
                         if parts[1] == "gift_wrap_price" else
                         "حداقل خرید (بعد از تخفیف) برای ارسال رایگان را به تومان بفرست؛ ۰ = خاموش.")
    elif act == "shipping":
        rows = db.all("SELECT * FROM shipping_methods WHERE active=1 ORDER BY id")
        kb = types.InlineKeyboardMarkup(row_width=1)
        for r in rows:
            kb.add(B(f"{r['title']} · {money(r['cost'])} تومان", callback_data=f"sh:a:shipcost:{r['id']}"))
        kb.add(B("↩️ پنل", callback_data="sh:a:home"))
        bot.send_message(chat_id, "برای تغییر هزینه، روش ارسال را انتخاب کن:", reply_markup=kb)
    elif act == "shipcost":
        db.set_state(uid, "shipcost", {"shipping_id": int(parts[1])})
        bot.send_message(chat_id, "هزینه‌ی جدید ارسال را به تومان بفرست.")
    elif act == "coupon":
        db.set_state(uid, "coupon_code", {})
        bot.send_message(chat_id, "کد تخفیف را بفرست (حروف/عدد لاتین).")
    elif act == "broadcast":
        db.set_state(uid, "broadcast", {})
        bot.send_message(chat_id, "متن پیام همگانی را بفرست. HTML مجاز نیست؛ متن ساده ارسال می‌شود.")
    elif act == "excel":
        _send_excel(chat_id)
    elif act == "backup":
        kb = types.InlineKeyboardMarkup(row_width=2)
        kb.row(B("📤 دریافت بک‌آپ", callback_data="sh:a:backup_export"), B("📥 بازیابی بک‌آپ", callback_data="sh:a:backup_restore"))
        bot.send_message(chat_id, "💾 بک‌آپ کامل شامل محصولات، تصاویر (شناسه تلگرام)، کاربران، سفارش‌ها و تنظیمات است.", reply_markup=kb)
    elif act == "backup_export":
        data = backup.export_bytes(db)
        file_name = f"shop_backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json.gz"
        bot.send_document(chat_id, (file_name, data), caption="بک‌آپ کامل فروشگاه")
    elif act == "backup_restore":
        db.set_state(uid, "backup_restore", {})
        bot.send_message(chat_id, "فایل بک‌آپ همین فروشگاه با پسوند .json.gz را ارسال کن. برای لغو /cancel")
    elif act == "photos_done":
        st = db.get_state(uid) or {}
        if st.get("state") != "add_photos":
            return
        pid = st["data"]["product_id"]
        db.clear_state(uid)
        bot.send_message(chat_id, f"✅ محصول #{fa(pid)} آماده‌ی نمایش است.", reply_markup=_admin_keyboard())
    elif act == "couponkind":
        st = db.get_state(uid) or {}
        if st.get("state") != "coupon_type":
            return
        kind = parts[1]
        if kind not in ("percent", "fixed"): return
        db.set_state(uid, "coupon_amount", {"code": st["data"]["code"], "kind": kind})
        bot.send_message(chat_id, "مقدار تخفیف را بفرست. برای درصد، عددی بین ۱ تا ۱۰۰؛ برای ثابت، تومان.")
    elif act == "broadcast_send":
        st = db.get_state(uid) or {}
        if st.get("state") != "broadcast_confirm":
            return
        message_text = st["data"]["text"]
        db.clear_state(uid)
        ids = [r["user_id"] for r in db.all("SELECT user_id FROM users")]
        sent = failed = 0
        for target in ids:
            if _send_broadcast(target, message_text):
                sent += 1
            else:
                failed += 1
            time.sleep(0.04)
        bot.send_message(chat_id, f"✅ پایان ارسال پیام همگانی. موفق: {fa(sent)} · ناموفق: {fa(failed)}")
    elif act == "low":
        kb = types.InlineKeyboardMarkup(row_width=1)
        rows = admin_plus.stock_forecast(
            db, [svc.product(r["id"]) for r in db.all(f"SELECT id FROM products p WHERE {VISIBLE} ORDER BY id DESC")])
        lines = []
        for n, x in enumerate(rows[:15], 1):
            name = x["title"][:35] + (f" ({x['variant'][:20]})" if x["variant"] else "")
            info = f"موجودی {fa(x['stock'])}"
            if x["stock"] and x["days"] is not None:
                info += f" · حدود {fa(x['days'])} روز دیگر تمام می‌شود"
            if x["need"]:
                info += f" · پیشنهاد تأمین: {fa(x['need'])}"
            elif not x["sold"]:
                info += " · فروشی در ۳۰ روز اخیر نداشته"
            lines.append(f"{fa(n)}. {name}\n{info}")
        for pid, title in list({x["id"]: x["title"] for x in rows}.items())[:30]:
            kb.add(B(title[:45], callback_data=f"sh:a:product:{pid}"))
        kb.add(B("↩️ پنل", callback_data="sh:a:home"))
        text = f"⚠️ اقلام رو به اتمام: {fa(len(rows))}\n\n" + ("\n\n".join(lines) or "همه‌چیز موجودی کافی دارد ✅")
        bot.send_message(chat_id, text, reply_markup=kb, parse_mode="")
    elif act in ("coupons", "coupontoggle"):
        if act == "coupontoggle":
            with db.transaction() as con:
                con.execute("UPDATE coupons SET active=1-active WHERE id=?", (int(parts[1]),))
        kb = types.InlineKeyboardMarkup(row_width=1)
        for c in db.all("SELECT id,code,active,used_count,max_uses FROM coupons ORDER BY id DESC LIMIT 30"):
            limit = fa(c["max_uses"]) if c["max_uses"] else "∞"
            kb.add(B(f"{'✅' if c['active'] else '⛔'} {c['code'][:25]} · مصرف {fa(c['used_count'])}/{limit}",
                     callback_data=f"sh:a:coupontoggle:{c['id']}"))
        kb.add(B("↩️ پنل", callback_data="sh:a:home"))
        bot.send_message(chat_id, "🎟 برای فعال یا غیرفعال کردن، روی کد بزن.", reply_markup=kb)
    elif act in ("reviews", "reviewdel"):
        if act == "reviewdel":
            with db.transaction() as con:
                con.execute("DELETE FROM reviews WHERE user_id=? AND product_id=?", (int(parts[1]), int(parts[2])))
        kb = types.InlineKeyboardMarkup(row_width=1)
        lines = ["⭐ <b>آخرین نظرها</b>"]
        rows = db.all("SELECT r.user_id,r.product_id,r.rating,r.comment,p.title FROM reviews r "
                      "JOIN products p ON p.id=r.product_id ORDER BY r.created_at DESC LIMIT 8")
        for i, r in enumerate(rows, 1):
            lines.append(f"{fa(i)}) {esc_limit(r['title'], 60)} · {'★' * r['rating']}\n{esc_limit(r['comment'], 200)}")
            kb.add(B(f"🗑 حذف نظر {fa(i)}", callback_data=f"sh:a:reviewdel:{r['user_id']}:{r['product_id']}"))
        if not rows:
            lines.append("هنوز نظری ثبت نشده است.")
        kb.add(B("↩️ پنل", callback_data="sh:a:home"))
        bot.send_message(chat_id, "\n\n".join(lines), reply_markup=kb)
    elif act in ("best", "top"):
        paid = "o.status IN ('confirmed','processing','shipped','delivered')"
        if act == "best":
            rows = db.all("SELECT MAX(oi.product_title) name, SUM(oi.quantity) n, SUM(oi.line_total) total "
                          "FROM order_items oi JOIN orders o ON o.id=oi.order_id "
                          f"WHERE {paid} GROUP BY oi.product_id ORDER BY n DESC LIMIT 10")
            head, unit = "🏆 <b>۱۰ محصول پرفروش</b>", "عدد"
        else:
            rows = db.all("SELECT COALESCE(NULLIF(MAX(u.first_name),''), 'کاربر') name, COUNT(*) n, SUM(o.total) total "
                          "FROM orders o LEFT JOIN users u ON u.user_id=o.user_id "
                          f"WHERE {paid} GROUP BY o.user_id ORDER BY total DESC LIMIT 10")
            head, unit = "👑 <b>۱۰ مشتری برتر</b>", "سفارش"
        lines = [f"{fa(i)}) {esc_limit(r['name'], 60)} · {fa(r['n'])} {unit} · {money(r['total'])} تومان"
                 for i, r in enumerate(rows, 1)]
        bot.send_message(chat_id, head + "\n\n" + ("\n".join(lines) or "هنوز فروشی ثبت نشده است."),
                         reply_markup=_admin_keyboard())
    elif act == "pause":
        db.set_setting("maintenance", parts[1])
        text = "⏸ سفارش‌گیری متوقف شد." if parts[1] == "1" else "▶️ سفارش‌گیری فعال شد."
        bot.send_message(chat_id, text, reply_markup=_admin_keyboard())
    elif act == "edit" and parts[1] in ("title", "description"):
        db.set_state(uid, "edit_text", {"field": parts[1], "product_id": int(parts[2])})
        bot.send_message(chat_id, "متن جدید را بفرست. برای لغو /cancel")
    elif act in ("catlist", "cattoggle"):
        if act == "cattoggle":
            with db.transaction() as con:
                con.execute("UPDATE categories SET active=1-active WHERE id=?", (int(parts[1]),))
        kb = types.InlineKeyboardMarkup(row_width=2)
        for c in db.all("SELECT id,title,active FROM categories ORDER BY sort_order,id LIMIT 40"):
            kb.row(B(f"{'✅' if c['active'] else '⛔'} {c['title'][:25]}", callback_data=f"sh:a:cattoggle:{c['id']}"),
                   B("✏️ تغییر نام", callback_data=f"sh:a:catname:{c['id']}"))
        kb.add(B("↩️ پنل", callback_data="sh:a:home"))
        bot.send_message(chat_id, "🗂 برای نمایش یا پنهان کردن، روی نام دسته بزن.", reply_markup=kb)
    elif act == "catname":
        db.set_state(uid, "cat_rename", {"category_id": int(parts[1])})
        bot.send_message(chat_id, "نام جدید دسته را بفرست. برای لغو /cancel")
    elif act == "track":
        db.set_state(uid, "track", {})
        bot.send_message(chat_id, "شماره سفارش و کد رهگیری را با فاصله بفرست؛ مثلاً:\n<code>12 1234567890</code>\nبرای لغو /cancel")
    elif act == "help":
        bot.send_message(chat_id, _admin_help(), reply_markup=_admin_keyboard())
    elif act == "home":
        db.clear_state(uid)  # also the broadcast «لغو» button
        bot.send_message(chat_id, settings_text(), reply_markup=_admin_keyboard())


def _send_broadcast(target, text):
    for _ in range(3):
        try:
            bot.send_message(target, esc(text), disable_web_page_preview=True)
            return True
        except Exception as exc:
            if getattr(exc, "error_code", None) != 429:
                return False
            wait = (getattr(exc, "result_json", None) or {}).get("parameters", {}).get("retry_after", 5)
            time.sleep(min(int(wait), 60) + 1)
    return False


def _send_receipt(chat_id, file_id, caption, kb):
    # Telegram refuses a document file_id in send_photo (and the reverse), so try both.
    for send in (bot.send_photo, bot.send_document):
        try:
            send(chat_id, file_id, caption=caption, reply_markup=kb)
            return
        except Exception:
            pass
    log.warning("could not send receipt file")
    bot.send_message(chat_id, caption, reply_markup=kb)


def _admin_help():
    return ("📖 <b>راهنمای مدیریت فروشگاه</b>\n\n"
            "➕ افزودن محصول: نام، توضیحات، قیمت، قیمت قبل از تخفیف، موجودی، دسته و سپس عکس‌ها را وارد کن.\n"
            "📦 محصولات: موجودی، قیمت، فعال/غیرفعال و پیشنهاد ویژه را مدیریت کن؛ تنوع‌ها را از همان صفحه باز کن.\n"
            "🧾 سفارش‌های جدید: فیش را بررسی و تایید یا رد کن؛ بعد از تایید می‌توانی وضعیت ارسال را با دستور /orderstatus تغییر دهی.\n"
            "🎨 ظاهر فروشگاه: نام، متن‌ها، رنگ و اطلاعات کارت‌به‌کارت را تنظیم کن.\n"
            "🎨 تنوع: /variant PRODUCT_ID TITLE STOCK PRICE_DELTA [COLOR] [SIZE]\n"
            "🏷 کد تخفیف: قالب دستور /coupon CODE percent 10 0 100 است؛ نوع fixed برای مبلغ ثابت است.\n"
            "📤 خروجی اکسل: گزارش سفارش‌ها و محصولات.\n"
            "💾 بک‌آپ: نسخه‌ی فشرده‌ی کامل بساز و بیرون از هاست نگه‌دار.\n\n"
            "مینی‌اپ فقط از وب‌سرور ربات مادر ارائه می‌شود؛ برای لینک آن SHOP_WEBAPP_BASE_URL را در محیط ربات مادر تنظیم کن.")


def _excel_safe(value):
    """Prevent user-controlled text from being interpreted as an Excel formula."""
    if value is None:
        return ""
    text = str(value)
    probe = text.lstrip(" \t\r\n")
    if probe.startswith(("=", "+", "-", "@")):
        return "'" + text
    return text


def _send_excel(chat_id):
    try:
        from openpyxl import Workbook
        wb = Workbook()
        ws = wb.active; ws.title = "Orders"
        ws.append(["Order ID", "User ID", "Status", "Payment", "Subtotal", "Discount", "Shipping", "Total", "Date"])
        for r in db.all("SELECT * FROM orders ORDER BY id DESC"):
            ws.append([r["id"], r["user_id"], r["status"], r["payment_status"], r["subtotal"], r["discount"], r["shipping_cost"], r["total"], r["created_at"]])
        wp = wb.create_sheet("Products")
        wp.append(["ID", "Title", "Price", "Compare Price", "Stock", "Active", "Category"])
        for r in db.all("SELECT p.*,c.title category,"
                        "CASE WHEN EXISTS(SELECT 1 FROM variants v WHERE v.product_id=p.id) "
                        "THEN (SELECT COALESCE(SUM(v.stock),0) FROM variants v WHERE v.product_id=p.id AND v.active=1) "
                        "ELSE p.stock END sellable "
                        "FROM products p LEFT JOIN categories c ON c.id=p.category_id ORDER BY p.id"):
            wp.append([r["id"], _excel_safe(r["title"]), r["price"], r["compare_price"], r["sellable"], r["active"], _excel_safe(r["category"])])
        buf = io.BytesIO(); wb.save(buf); buf.seek(0)
        bot.send_document(chat_id, ("shop_report.xlsx", buf), caption="گزارش فروشگاه")
    except Exception:
        log.exception("excel export failed")
        bot.send_message(chat_id, "ساخت اکسل ناموفق بود. مطمئن شو openpyxl نصب است.")


_GIFT_KINDS = {"recipient": "مخاطب", "age": "سن", "occasion": "مناسبت", "interest": "علاقه"}


def _gift_tag_summary(tags):
    lines = []
    for kind, title in _GIFT_KINDS.items():
        labels = [label for value, label in gift.OPTIONS[kind].items() if value in tags[kind]]
        if labels:
            lines.append(f"{title}: " + "، ".join(labels))
    return "\n".join(lines)


def _show_gift_tags(chat_id, product_id):
    product = db.one("SELECT id,title FROM products WHERE id=?", (product_id,))
    if not product:
        bot.send_message(chat_id, "محصول پیدا نشد.")
        return
    manual, tags = gift.product_tags(db, product_id)
    kb = types.InlineKeyboardMarkup(row_width=2)
    lines = [f"🎁 <b>برچسب هدیه · #{product_id}</b>", esc_limit(product["title"], 100),
             "🤖 تشخیص خودکار · ✅ دستی"]
    row = db.one("SELECT p.*,c.title AS category FROM products p "
                 "LEFT JOIN categories c ON c.id=p.category_id WHERE p.id=?", (product_id,))
    why = gift.detect_evidence(dict(row), gift.library(db))
    for kind, title in _GIFT_KINDS.items():
        source = "دستی" if manual.get(kind) else "خودکار"
        marked = [label for value, label in gift.OPTIONS[kind].items() if value in tags[kind]]
        lines.append(f"{title} ({source}): " + ("، ".join(marked) if marked else "بدون برچسب"))
        reasons = dict.fromkeys(why[kind].values())
        if marked and not manual.get(kind) and reasons:
            lines.append("   ↳ از: " + esc("، ".join(reasons)))
        buttons = []
        for value, label in gift.OPTIONS[kind].items():
            prefix = ("✅ " if manual.get(kind) else "🤖 ") if value in tags[kind] else "▫️ "
            buttons.append(B(prefix + label, callback_data=f"sh:a:giftflip:{product_id}:{kind}:{value}"))
        kb.add(*buttons)
    if manual:
        kb.add(B("♻️ بازگشت به تشخیص خودکار", callback_data=f"sh:a:giftauto:{product_id}"))
    kb.add(B("↩️ بازگشت به محصول", callback_data=f"sh:a:product:{product_id}"))
    bot.send_message(chat_id, "\n".join(lines), reply_markup=kb)


def _show_gift_keywords(chat_id, kind, value, page=1):
    if value not in gift.OPTIONS.get(kind, {}):
        return
    words = sorted(gift.library(db)[kind][value].items())
    pages = max(1, (len(words) + 29) // 30)
    page = max(1, min(page, pages))
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.add(*[B(f"🗑 {word}", callback_data=f"sh:a:gkdel:{kind}:{value}:{gift.keyword_id(key)}")
             for key, word in words[(page - 1) * 30:page * 30]])
    if page > 1:
        kb.add(B("⬅️ قبلی", callback_data=f"sh:a:gkv:{kind}:{value}:{page - 1}"))
    if page < pages:
        kb.add(B("بعدی ➡️", callback_data=f"sh:a:gkv:{kind}:{value}:{page + 1}"))
    kb.add(B("➕ افزودن کلیدواژه", callback_data=f"sh:a:gkadd:{kind}:{value}"))
    kb.add(B("↩️ بازگشت", callback_data=f"sh:a:gk:{kind}"))
    bot.send_message(chat_id, f"📚 {_GIFT_KINDS[kind]} · <b>{gift.OPTIONS[kind][value]}</b>\n"
                              f"{fa(len(words))} کلیدواژه؛ برای حذف روی آن بزن.", reply_markup=kb)


# ------------------------------------------------------------------- gift finder
_GIFT_LOCK_GUARD = threading.Lock()
_GIFT_LOCKS = {}


def _gift_user_lock(uid):
    with _GIFT_LOCK_GUARD:
        return _GIFT_LOCKS.setdefault(int(uid), threading.Lock())


def _gift_age_options(recipient):
    """همه‌ی رنج‌ها؛ مخاطب بعد از انتخاب سن تنظیم می‌شود."""
    return dict(gift.AGE_CHOICES)


def _gift_prompt(chat_id, data, message_id=None):
    step = int(data.get("step", 0))
    token = data["token"]
    kb = types.InlineKeyboardMarkup(row_width=2)
    if step == 0:
        options = gift.GENDERS
        for key, label in options.items():
            kb.add(B(label, callback_data=f"sh:gift:{token}:pick:0:{key}"))
    elif step == 1:
        for key, label in _gift_age_options(data.get("recipient", "any")).items():
            kb.add(B(label, callback_data=f"sh:gift:{token}:pick:1:{key}"))
    elif step == 2:
        for key, label in gift.OCCASIONS.items():
            kb.add(B(label, callback_data=f"sh:gift:{token}:pick:2:{key}"))
    elif step == 3:
        selected = set(data.get("interests") or [])
        for key, label in gift.INTERESTS.items():
            prefix = "✅ " if key in selected else "▫️ "
            kb.add(B(prefix + label, callback_data=f"sh:gift:{token}:pick:3:{key}"))
        kb.add(B("ادامه ➡️", callback_data=f"sh:gift:{token}:next:3"))
    elif step == 4:
        options = gift.budget_options(db)
        for option in options:
            kb.add(B(option["label"], callback_data=f"sh:gift:{token}:pick:4:{option['value']}"))
        kb.add(B("✍️ مبلغ دلخواه", callback_data=f"sh:gift:{token}:custom:4"))
        kb.add(B("فرقی ندارد", callback_data=f"sh:gift:{token}:pick:4:all"))
    title = {
        0: "جنسیتِ کسی که هدیه می‌گیرد؟",
        1: "رنج سنی‌اش چقدر است؟",
        2: "هدیه برای چه مناسبتی است؟",
        3: "به چه چیزهایی علاقه دارد؟ (حداکثر ۳ مورد)",
        4: "بودجه‌ی تقریبی‌ات چقدر است؟",
    }[step]
    text = f"🎁 <b>کادویاب هوشمند</b> · مرحله {fa(step + 1)} از ۵\n{esc(title)}"
    if step == 0:
        text += ("\n\n💡 یا همه را در یک جمله بنویس، مثلاً:\n"
                 "«برای مامانم ۵۰ ساله، تولد، عاشق کتاب، تا ۵۰۰ هزار»")
    if step == 3 and data.get("interests"):
        text += "\nانتخاب‌شده: " + "، ".join(gift.INTERESTS[x] for x in data["interests"])
    if step == 4 and data.get("budget_max") is not None:
        text += f"\nبودجه‌ی فعلی: تا {money(data['budget_max'])} تومان"
    if step > 0:
        kb.add(B("⬅️ برگشت", callback_data=f"sh:gift:{token}:back:{step}"))
    else:
        kb.add(B("⬅️ بازگشت به منو", callback_data=f"sh:gift:{token}:back:0"))
    kb.add(B("✖️ انصراف", callback_data=f"sh:gift:{token}:cancel:0"))
    if message_id:
        try:
            bot.edit_message_text(text, chat_id, message_id, reply_markup=kb)
            return
        except Exception:
            pass
    bot.send_message(chat_id, text, reply_markup=kb)


def _start_gift(chat_id, uid):
    if db.setting("maintenance") == "1" and not is_admin(uid):
        db.clear_state(uid)
        bot.send_message(chat_id, "🛠 فروشگاه موقتاً در حال به‌روزرسانی است.")
        return
    # Do not overwrite an existing customer's name/username when this entry
    # point is a bare /gift command or a callback without profile details.
    db.execute("INSERT OR IGNORE INTO users(user_id) VALUES(?)", (int(uid),))
    db.execute("INSERT OR IGNORE INTO carts(user_id) VALUES(?)", (int(uid),))
    data = {"token": secrets.token_hex(3), "step": 0, "recipient": "any", "age": "18_30",
            "occasion": "none", "interests": [], "budget_max": None, "offset": 0}
    db.set_state(uid, "gift_wizard", data)
    _gift_prompt(chat_id, data)


def _gift_from_text(chat_id, uid, data, text):
    """کادویاب با یک جمله. False اگر چیزی فهمیده نشد."""
    found = gift.parse_request(text, gift.library(db))
    if not found:
        return False
    data.update(found)
    data["free"] = True
    data["known"] = sorted(set(data.get("known", [])) | set(found))
    data["token"] = secrets.token_hex(3)          # دکمه‌های قبلی دیگر معتبر نیستند
    names = {"recipient": gift.RECIPIENTS, "age": gift.AGES, "occasion": gift.OCCASIONS}
    parts = [names[k][found[k]] for k in names if k in found]
    parts += [gift.INTERESTS[x] for x in found.get("interests", [])]
    if "budget_max" in found:
        parts.append(f"تا {money(found['budget_max'])} تومان")
    bot.send_message(chat_id, "🧠 برداشت من: " + esc("، ".join(parts)) + "\nاگر اشتباه است «شروع دوباره» را بزن.")
    _gift_continue(chat_id, uid, data)
    return True


def _gift_continue(chat_id, uid, data, message_id=None):
    """در حالت جمله‌ای فقط مخاطب و سنِ نامعلوم پرسیده می‌شود."""
    known = data.get("known", [])
    missing = 0 if "recipient" not in known else 1 if "age" not in known else None
    if missing is None:
        data["step"] = 5
        _gift_show_results(chat_id, uid, data, offset=0, message_id=message_id)
        return
    data["step"] = missing
    db.set_state(uid, "gift_wizard", data)
    _gift_prompt(chat_id, data, message_id)


def _gift_answers(data):
    return {"recipient": data["recipient"], "age": data["age"], "occasion": data["occasion"],
            "interests": list(data.get("interests") or []), "budget_max": data.get("budget_max")}


def _gift_relaxed_text(relaxed):
    labels = {"interest": "علاقه‌ها", "occasion": "مناسبت", "age": "گروه سنی"}
    return "، ".join(labels[x] for x in relaxed if x in labels)


def _gift_available_product(pid, budget_max):
    """Re-read a result just before displaying/saving it; stock and visibility can change."""
    product = svc.product(pid)
    if product["stock"] <= 0:
        return None
    if product["variants"]:
        prices = [int(product["price"]) + int(v["price_delta"] or 0)
                  for v in product["variants"] if int(v["stock"] or 0) > 0]
    else:
        prices = [int(product["price"])] if int(product["stock"]) > 0 else []
    prices = [price for price in prices if price >= 0 and (budget_max is None or price <= budget_max)]
    if not prices:
        return None
    product["display_price"] = min(prices)
    return product


def _gift_result_keyboard(token, items, has_more, offset):
    kb = types.InlineKeyboardMarkup(row_width=2)
    for item in items:
        pid = item["product_id"]
        kb.row(B(f"🛍 دیدن #{fa(pid)}", callback_data=f"sh:gift:{token}:show:{offset}:{pid}"),
               B("♡ ذخیره", callback_data=f"sh:gift:{token}:favorite:{offset}:{pid}"))
    if has_more:
        kb.add(B("نمایش موارد بیشتر ➡️", callback_data=f"sh:gift:{token}:more:{offset}"))
    kb.add(B("✨ کدام را بخرم؟", callback_data=f"sh:gift:{token}:explain:{offset}"))
    kb.row(B("🎀 پک کادو", callback_data="sh:gp:pack"), B("🎲 غافلگیرم کن", callback_data="sh:gp:surprise"))
    kb.row(B("⏰ یادم بنداز", callback_data="sh:gp:remind"), B("📅 یادآورها", callback_data="sh:gp:list"))
    kb.row(B("🔄 شروع دوباره", callback_data=f"sh:gift:{token}:reset:0"),
           B("💰 تغییر بودجه", callback_data=f"sh:gift:{token}:budget:0"))
    kb.add(B("✖️ پایان", callback_data=f"sh:gift:{token}:cancel:0"))
    return kb


def _gift_plus(chat_id, uid, action, args):
    if action == "list":
        rows = db.all("SELECT * FROM gift_reminders WHERE user_id=? ORDER BY month,day", (uid,))
        kb = types.InlineKeyboardMarkup(row_width=1)
        for r in rows:
            kb.add(B(f"🗑 {r['name']} · {fa(r['day'])} {gift_plus.MONTHS[r['month'] - 1]}", callback_data=f"sh:gp:del:{r['id']}"))
        bot.send_message(chat_id, "📅 برای حذف، روی یادآور بزن:" if rows else "یادآوری نداری.", reply_markup=kb); return
    if action == "del":
        db.execute("DELETE FROM gift_reminders WHERE id=? AND user_id=?", (int(args[0]), uid))
        bot.send_message(chat_id, "حذف شد."); return
    if action == "open":   # از پیام یادآوری
        row = db.one("SELECT answers FROM gift_reminders WHERE id=? AND user_id=?", (int(args[0]), uid))
        if not row:
            bot.send_message(chat_id, "این یادآور حذف شده است."); return
        data = {"token": secrets.token_hex(3), **json.loads(row["answers"])}
        _gift_show_results(chat_id, uid, data); return
    state = db.get_state(uid) or {}
    if state.get("state") != "gift_results":
        bot.send_message(chat_id, "اول کادویاب را دوباره اجرا کن: /gift"); return
    data = state["data"]
    if action == "remind":
        db.set_state(uid, "gift_reminder", {"answers": _gift_answers(data)})
        bot.send_message(chat_id, "⏰ اسم و تاریخ را بنویس، مثلاً «مامان ۱۵ مهر». همین انتخاب‌ها هم ذخیره می‌شود."); return
    items = gift_plus.candidates(db, _gift_answers(data))
    if action == "pack":
        chosen, total = gift_plus.build_pack(items, data.get("budget_max"))
        title = f"🎀 <b>پک کادوی پیشنهادی</b> · جمع تقریبی {money(total)} تومان"
    else:
        one = gift_plus.surprise(items, data.get("last_surprise"))
        chosen = [one] if one else []
        data["last_surprise"] = one["product_id"] if one else None
        db.set_state(uid, "gift_results", data)
        title = "🎲 <b>این چطور است؟</b>"
    kb = types.InlineKeyboardMarkup(row_width=1)
    lines = [title]
    for item in chosen:
        p = svc.product(item["product_id"])
        lines.append(f"• {esc_limit(p['title'], 100)} · {money(item['display_price'])} تومان")
        kb.add(B(f"🛍 دیدن {p['title'][:30]}", callback_data=f"sh:product:{item['product_id']}:1:0"))
    bot.send_message(chat_id, "\n".join(lines) if chosen else "با این بودجه و موجودی چیزی جور نشد.", reply_markup=kb)


def _gift_reminder_worker():
    while True:
        if _kyc_on():          # یادآور خرید در زمان بسته بودن فروش فرستاده نشود
            time.sleep(60)
            continue
        try:
            for row, left, year in gift_plus.due(db):
                try:
                    kb = types.InlineKeyboardMarkup()
                    kb.add(B("🎁 دیدن پیشنهادها", callback_data=f"sh:gp:open:{row['id']}"))
                    when = "امروز است" if not left else f"{fa(left)} روز دیگر است"
                    bot.send_message(row["user_id"], f"⏰ مناسبتِ «{esc(row['name'])}» {when}!", reply_markup=kb)
                except Exception as e:
                    if getattr(e, "error_code", None) not in (400, 403):
                        continue
                db.execute("UPDATE gift_reminders SET sent_year=? WHERE id=?", (year, row["id"]))
        except Exception:
            log.exception("gift reminder worker error")
        time.sleep(3600)


def _gift_show_results(chat_id, uid, data, offset=0, message_id=None):
    answers = _gift_answers(data)
    ranked = gift.recommend(db, **answers, limit=5, offset=offset)
    visible_items, lines = [], []
    for item in ranked["items"]:
        try:
            p = _gift_available_product(item["product_id"], answers["budget_max"])
        except ShopError:
            p = None
        if not p:
            continue
        visible_items.append(item)
        reasons = " · ".join(item["reasons"])
        lines.append(f"• <b>{esc_limit(p['title'], 100)}</b>\n  💰 {price_label(p)}\n  <i>{esc_limit(reasons, 240)}</i>")
    data["offset"] = offset
    data["step"] = 5
    db.set_state(uid, "gift_results", data)
    if lines:
        text = f"🎁 <b>پیشنهادهای کادویاب</b> · {fa(offset + 1)} تا {fa(offset + len(visible_items))}\n\n" + "\n\n".join(lines)
        if ranked["relaxed"]:
            text += "\n\nℹ️ برای پیدا کردن گزینه، این شرط‌ها کنار گذاشته شد: " + esc(_gift_relaxed_text(ranked["relaxed"])) + "."
        kb = _gift_result_keyboard(data["token"], visible_items, ranked["has_more"], offset)
    else:
        text = "متأسفانه با این مخاطب، بودجه و موجودی فعلی محصول مناسبی پیدا نشد. بودجه یا انتخاب‌ها را تغییر بده."
        if ranked["relaxed"]:
            text += "\nشرط‌های کنارگذاشته‌شده: " + esc(_gift_relaxed_text(ranked["relaxed"]))
        kb = types.InlineKeyboardMarkup(row_width=2)
        kb.add(B("💰 بودجه‌ی بیشتر", callback_data=f"sh:gift:{data['token']}:budget:0"))
        kb.add(B("🔄 شروع دوباره", callback_data=f"sh:gift:{data['token']}:reset:0"),
               B("✖️ پایان", callback_data=f"sh:gift:{data['token']}:cancel:0"))
    if message_id:
        try:
            bot.edit_message_text(text, chat_id, message_id, reply_markup=kb)
            return
        except Exception:
            pass
    bot.send_message(chat_id, text, reply_markup=kb)


def _gift_explain(chat_id, uid, data):
    if data.get("ai_status") in ("running", "done"):
        bot.send_message(chat_id, "درخواست توضیح هوشمند قبلاً ثبت شده است.")
        return
    data["ai_status"] = "running"
    db.set_state(uid, "gift_results", data)
    succeeded = False
    left = ai.DAILY_LIMIT if is_admin(uid) else ai.remaining(db, uid)
    if left <= 0:
        data["ai_status"] = ""
        db.set_state(uid, "gift_results", data)
        bot.send_message(chat_id, "سهم توضیح هوشمند امروز تمام شده است؛ پیشنهادهای رایگان بالا همچنان در دسترس‌اند.")
        return
    if not ai.SLOTS.acquire(blocking=False):
        data["ai_status"] = ""
        db.set_state(uid, "gift_results", data)
        bot.send_message(chat_id, "⏳ سرویس هوشمند شلوغ است؛ چند لحظه بعد دوباره امتحان کن.")
        return
    day = None
    try:
        if not is_admin(uid):
            day = ai.reserve(db, uid)
            if not day:
                bot.send_message(chat_id, "سهم توضیح هوشمند امروز تمام شده است؛ پیشنهادهای رایگان همچنان در دسترس‌اند.")
                return
        ranked = gift.recommend(db, **_gift_answers(data), limit=5, offset=0)
        products = []
        for item in ranked["items"]:
            try:
                p = _gift_available_product(item["product_id"], data.get("budget_max"))
            except ShopError:
                p = None
            if p:
                products.append({"id": p["id"], "name": p["title"], "price": p["display_price"],
                                 "about": str(p.get("description") or "")[:60]})
        if not products:
            raise ai.AIError("gift list expired")
        answer, ids = ai.ask_gift_choice(uid, {**_gift_answers(data),
                                             "recipient": gift.RECIPIENTS[data["recipient"]],
                                             "age": gift.AGES[data["age"]],
                                             "occasion": gift.OCCASIONS[data["occasion"]],
                                             "interests": [gift.INTERESTS[x] for x in data.get("interests", [])]}, products)
        kb = types.InlineKeyboardMarkup(row_width=1)
        for pid in ids:
            if pid in {x["id"] for x in products}:
                kb.add(B(f"🛍 دیدن محصول #{fa(pid)}", callback_data=f"sh:show:{pid}"))
        kb.add(B("🎁 بازگشت به پیشنهادها", callback_data=f"sh:gift:{data['token']}:reset:0"))
        bot.send_message(chat_id, "✨ <b>راهنمای انتخاب</b>\n" + esc_limit(answer, 1800), reply_markup=kb)
        succeeded = True
    except Exception:
        log.exception("gift AI explanation failed")
        if day:
            ai.refund(db, uid, day)
        bot.send_message(chat_id, "دستیار نتوانست توضیح بدهد؛ سهمت برگردانده شد و پیشنهادهای رایگان همچنان بالاتر هستند.")
    finally:
        data["ai_status"] = "done" if succeeded else ""
        db.set_state(uid, "gift_results", data)
        ai.SLOTS.release()


def _gift_callback(call, tail):
    uid, chat_id, message_id = call.from_user.id, call.message.chat.id, call.message.message_id
    try:
        bot.answer_callback_query(call.id)
    except Exception:
        pass
    if tail and tail[0] == "start":
        _start_gift(chat_id, uid)
        return
    if len(tail) < 2:
        bot.send_message(chat_id, "این مرحله کادویاب معتبر نیست؛ با /gift دوباره شروع کن.")
        return
    token, action = tail[0], tail[1]
    step = int(tail[2]) if len(tail) > 2 and tail[2].isdigit() else -1
    value = tail[3] if len(tail) > 3 else ""
    with _gift_user_lock(uid):
        st = db.get_state(uid) or {}
        data = st.get("data", {})
        if st.get("state") not in ("gift_wizard", "gift_budget", "gift_results") or data.get("token") != token:
            bot.send_message(chat_id, "این دکمه منقضی شده است؛ با /gift دوباره شروع کن.")
            return
        if db.setting("maintenance") == "1" and not is_admin(uid):
            db.clear_state(uid)
            bot.send_message(chat_id, "🛠 فروشگاه موقتاً در حال به‌روزرسانی است.")
            return
        if action == "cancel":
            db.clear_state(uid)
            bot.send_message(chat_id, "کادویاب بسته شد.", reply_markup=_main_keyboard(uid))
            return
        if action == "reset":
            _start_gift(chat_id, uid)
            return
        if action == "show":
            pid = int(value)
            try:
                current_product = _gift_available_product(pid, data.get("budget_max"))
            except ShopError:
                current_product = None
            if not current_product:
                bot.send_message(chat_id, "این محصول دیگر موجود یا در بودجه‌ی انتخابی نیست؛ پیشنهادها را به‌روز کردم.")
                _gift_show_results(chat_id, uid, data, offset=0)
                return
            _show_product(chat_id, pid)
            return
        if action == "favorite":
            pid = int(value)
            handled = set(data.get("favorite_actions") or [])
            if str(pid) in handled:
                bot.send_message(chat_id, "این محصول قبلاً از همین فهرست بررسی شده است.")
                return
            try:
                current_product = _gift_available_product(pid, data.get("budget_max"))
            except ShopError:
                current_product = None
            if not current_product:
                bot.send_message(chat_id, "این محصول دیگر موجود یا در بودجه‌ی انتخابی نیست؛ پیشنهادها را به‌روز کردم.")
                _gift_show_results(chat_id, uid, data, offset=0)
                return
            already_saved = bool(db.one("SELECT 1 FROM favorites WHERE user_id=? AND product_id=?", (uid, pid)))
            if not already_saved:
                svc.toggle_favorite(uid, pid)
            handled.add(str(pid)); data["favorite_actions"] = sorted(handled)
            db.set_state(uid, "gift_results", data)
            bot.send_message(chat_id, "✅ این محصول در علاقه‌مندی‌ها ذخیره شده است." if not already_saved
                             else "این محصول از قبل در علاقه‌مندی‌هایت ذخیره شده بود.")
            return
        if action == "explain" and st.get("state") == "gift_results":
            _gift_explain(chat_id, uid, data)
            return
        if action == "more" and st.get("state") == "gift_results":
            if step != int(data.get("offset", 0)):
                bot.send_message(chat_id, "این دکمه قبلاً استفاده شده است.")
                return
            _gift_show_results(chat_id, uid, data, offset=step + 5)
            return
        if action == "budget" and st.get("state") == "gift_results":
            data["step"] = 4
            db.set_state(uid, "gift_wizard", data)
            _gift_prompt(chat_id, data)
            return
        if st.get("state") == "gift_budget" and action == "back":
            data["step"] = 4
            db.set_state(uid, "gift_wizard", data)
        elif st.get("state") == "gift_budget" and action not in ("cancel",):
            bot.send_message(chat_id, "مبلغ را تایپ کن یا یکی از دکمه‌های بودجه را بزن.")
            return
        if st.get("state") != "gift_wizard" and action not in ("back",):
            bot.send_message(chat_id, "این مرحله منقضی شده است؛ با /gift دوباره شروع کن.")
            return
        current = int(data.get("step", 0))
        if action == "back":
            if step != current:
                bot.send_message(chat_id, "این دکمه مربوط به مرحله‌ی قبلی است.")
                return
            if current <= 0:
                db.clear_state(uid)
                bot.send_message(chat_id, "به منوی فروشگاه برگشتی.", reply_markup=_main_keyboard(uid))
                return
            data["step"] = current - 1
            db.set_state(uid, "gift_wizard", data)
            _gift_prompt(chat_id, data, message_id)
            return
        if action == "custom" and current == 4 and step == 4:
            db.set_state(uid, "gift_budget", data)
            kb = types.InlineKeyboardMarkup(row_width=2)
            kb.row(B("⬅️ برگشت به انتخاب علاقه", callback_data=f"sh:gift:{token}:back:4"),
                   B("✖️ انصراف", callback_data=f"sh:gift:{token}:cancel:0"))
            bot.send_message(chat_id, "بودجه را به تومان بنویس؛ مثلاً ۵۰۰ هزار یا ۱.۵ میلیون.", reply_markup=kb)
            return
        if action == "next" and current == 3 and step == 3:
            data["step"] = 4
            db.set_state(uid, "gift_wizard", data)
            _gift_prompt(chat_id, data, message_id)
            return
        if action != "pick" or step != current:
            bot.send_message(chat_id, "این دکمه برای مرحله‌ی دیگری است؛ از دکمه‌های پیام آخر استفاده کن.")
            return
        if current == 0 and value in gift.GENDERS:
            data["recipient"] = value
        elif current == 1 and value in gift.AGES:
            data["age"] = value
            data["recipient"] = gift.recipient_for(data.get("recipient", "any"), value)
        elif current == 2 and value in gift.OCCASIONS:
            data["occasion"] = value
        elif current == 3 and value in gift.INTERESTS:
            last_tap = data.get("last_interest_tap") or {}
            now = time.time()
            if (last_tap.get("message_id") == message_id and last_tap.get("value") == value
                    and now - float(last_tap.get("at", 0)) < 1.2):
                bot.send_message(chat_id, "این علاقه همین الان ثبت شد؛ برای تغییر دوباره کمی صبر کن.")
                return
            data["last_interest_tap"] = {"message_id": message_id, "value": value, "at": now}
            interests = list(data.get("interests") or [])
            if value in interests:
                interests.remove(value)
            elif len(interests) >= 3:
                bot.send_message(chat_id, "حداکثر ۳ علاقه می‌توانی انتخاب کنی.")
                return
            else:
                interests.append(value)
            data["interests"] = interests
            db.set_state(uid, "gift_wizard", data)
            _gift_prompt(chat_id, data, message_id)
            return
        elif current == 4:
            if value == "all":
                data["budget_max"] = None
            elif value.isdigit():
                data["budget_max"] = int(value)
            else:
                bot.send_message(chat_id, "بازه‌ی بودجه معتبر نیست.")
                return
            data["step"] = 5
            _gift_show_results(chat_id, uid, data, offset=0, message_id=message_id)
            return
        else:
            bot.send_message(chat_id, "این انتخاب معتبر نیست.")
            return
        if data.get("free") and current in (0, 1):
            data["known"] = sorted(set(data.get("known", [])) | {("recipient", "age")[current]})
            _gift_continue(chat_id, uid, data, message_id)
            return
        data["step"] = current + 1
        db.set_state(uid, "gift_wizard", data)
        _gift_prompt(chat_id, data, message_id)


# --------------------------------------------------------------- command tools
@bot.message_handler(commands=["setbackup"], chat_types=["group", "supergroup"])
def cmd_setbackup(message):
    if not is_admin(message.from_user.id):
        return
    db.set_setting("backup_chat_id", str(message.chat.id))
    try:
        bot.send_message(message.chat.id, "✅ این گروه به‌عنوان مقصد بک‌آپ فروشگاه ذخیره شد. ربات را مدیر گروه کن تا فایل‌ها را ارسال و پین کند.")
    except Exception:
        pass


@bot.message_handler(commands=["cancel"], chat_types=["private"])
def cmd_cancel(message):
    db.clear_state(message.from_user.id)
    bot.send_message(message.chat.id, "✅ عملیات لغو شد.")


@bot.message_handler(commands=["coupon"], chat_types=["private"])
def cmd_coupon(message):
    if not is_admin(message.from_user.id):
        return
    # /coupon CODE percent|fixed AMOUNT MIN_TOTAL MAX_USES
    args = (message.text or "").split()
    if len(args) != 6 or args[2] not in ("percent", "fixed"):
        bot.send_message(message.chat.id, "فرمت: /coupon CODE percent 10 0 100\nیا: /coupon CODE fixed 50000 100000 50")
        return
    try:
        code, kind, amount, minimum, maximum = args[1].upper(), args[2], int(args[3]), int(args[4]), int(args[5])
        if not re.fullmatch(r"[A-Z0-9_-]{3,40}", code) or amount <= 0 or minimum < 0 or maximum < 0 or (kind == "percent" and amount > 100):
            raise ValueError
        db.execute("INSERT INTO coupons(code,kind,amount,min_total,max_uses) VALUES(?,?,?,?,?)",
                   (code, kind, amount, minimum, maximum))
        bot.send_message(message.chat.id, f"✅ کد تخفیف <code>{esc(code)}</code> ساخته شد.")
    except Exception:
        bot.send_message(message.chat.id, "❌ اطلاعات کد تخفیف معتبر نیست یا کد تکراری است.")


@bot.message_handler(commands=["variant"], chat_types=["private"])
def cmd_variant(message):
    if not is_admin(message.from_user.id): return
    # /variant PRODUCT_ID TITLE STOCK PRICE_DELTA [COLOR] [SIZE]
    args = (message.text or "").split(maxsplit=6)
    if len(args) < 5:
        bot.send_message(message.chat.id, "فرمت: /variant PRODUCT_ID TITLE STOCK PRICE_DELTA [COLOR] [SIZE]\nنمونه: /variant 12 قرمز-M 4 0 قرمز M")
        return
    try:
        pid, title, stock, delta = int(en_digits(args[1])), args[2], int(en_digits(args[3])), int(en_digits(args[4]))
        color = args[5][:50] if len(args) > 5 else ""
        size = args[6][:40] if len(args) > 6 else ""
        product = db.one("SELECT id,price FROM products WHERE id=?", (pid,))
        if not product or stock < 0 or len(title) > 80 or int(product["price"]) + delta < 0: raise ValueError
        db.execute("INSERT INTO variants(product_id,title,color,size,stock,price_delta) VALUES(?,?,?,?,?,?)",
                   (pid, title, color, size, stock, delta))
        bot.send_message(message.chat.id, "✅ تنوع محصول اضافه شد.", reply_markup=types.InlineKeyboardMarkup().add(
            B("مدیریت تنوع‌ها", callback_data=f"sh:a:variants:{pid}")))
    except Exception:
        bot.send_message(message.chat.id, "❌ اطلاعات تنوع معتبر نیست یا قیمت نهایی منفی می‌شود.")


@bot.message_handler(commands=["orderstatus"], chat_types=["private"])
def cmd_order_status(message):
    if not is_admin(message.from_user.id):
        return
    args = (message.text or "").split()
    if len(args) != 3:
        bot.send_message(message.chat.id, "فرمت: /orderstatus شماره_سفارش processing|shipped|delivered|cancelled")
        return
    try:
        order = svc.transition_order(message.from_user.id, int(args[1]), args[2])
        labels = {"processing": "در حال آماده‌سازی", "shipped": "ارسال شد", "delivered": "تحویل شد", "cancelled": "لغو شد"}
        try:
            bot.send_message(order["user_id"], f"📦 وضعیت سفارش #{fa(order['id'])} تغییر کرد: <b>{labels[order['status']]}</b>")
        except Exception:
            log.exception("order status notification failed")
        bot.send_message(message.chat.id, "✅ وضعیت سفارش به‌روزرسانی شد.")
    except Exception as exc:
        bot.send_message(message.chat.id, f"❌ {esc(redact(exc))}")


@bot.message_handler(commands=["ai"], chat_types=["private"])
def cmd_ai(message):
    _start_ai(message.chat.id, message.from_user.id)


@bot.message_handler(commands=["gift"], chat_types=["private"])
def cmd_gift(message):
    _start_gift(message.chat.id, message.from_user.id)


# ------------------------------------------------------------------ user states
# مرحله‌هایی که منتظر فایل یا دکمه‌اند، نه متن
_WAITING_HINTS = {
    "checkout_gift": "🎁 با دکمه‌های بالا بگو کادو شود یا نه. برای انصراف /cancel",
    "receipt": "📸 منتظر تصویر یا PDF فیش هستم. برای انصراف /cancel",
    "checkout_shipping": "🚚 روش ارسال را با دکمه‌های بالا انتخاب کن. برای انصراف /cancel",
    "add_photos": "📷 عکس محصول را بفرست یا «پایان عکس‌ها» را بزن.",
    "setting_banner": "🖼 تصویر بنر را بفرست. برای انصراف /cancel",
    "setting_logo": "🖼 تصویر لوگو را بفرست. برای انصراف /cancel",
    "backup_restore": "📥 فایل بک‌آپ را به‌صورت سند بفرست. برای انصراف /cancel",
    "coupon_type": "🏷 نوع تخفیف را با دکمه‌ها انتخاب کن. برای انصراف /cancel",
    "broadcast_confirm": "📣 ارسال یا لغو را با دکمه‌ها انتخاب کن.",
    "gift_wizard": "🎁 این مرحله‌ی کادویاب دکمه‌ای است؛ یکی از گزینه‌های پیام آخر را انتخاب کن.",
    "gift_results": "🎁 از دکمه‌های زیر پیشنهادها استفاده کن؛ برای شروع دوباره /gift را بزن.",
}


admin_plus.register(bot, db, is_admin, types, svc, OWNER_IDS)


@bot.message_handler(content_types=["text"], chat_types=["private"], func=lambda m: bool(db.get_state(m.from_user.id)))
def on_state_text(message):
    uid, chat_id = message.from_user.id, message.chat.id
    st = db.get_state(uid) or {}
    state, data = st.get("state", ""), st.get("data", {})
    text = (message.text or "").strip()
    try:
        if state == "gift_budget":
            amount = gift.parse_budget_text(text)
            if amount is None:
                raise ShopError("بودجه را به شکل عدد یا مثل «۵۰۰ هزار» و «۱.۵ میلیون» وارد کن.")
            data["budget_max"] = amount
            data["step"] = 5
            _gift_show_results(chat_id, uid, data, offset=0)
            return
        if state in ("gift_wizard", "gift_results"):
            if _gift_from_text(chat_id, uid, data, text):
                return
            bot.send_message(chat_id, _WAITING_HINTS[state])
            return
        if state == "ai":
            _answer_ai(message)
            return
        if state == "coupon":
            cart = svc.cart(uid)
            result = svc.check_coupon(uid, text, cart["subtotal"])
            db.set_setting(f"user_coupon_{uid}", result["code"])
            db.clear_state(uid)
            bot.send_message(chat_id, f"✅ کد پذیرفته شد؛ تخفیف فعلی {money(result['discount'])} تومان است.\nحالا از سبد خرید «ادامه خرید» را بزن.")
            return
        if state == "checkout_name":
            if len(text) < 2 or len(text) > 120: raise ShopError("نام گیرنده را کامل وارد کن.")
            data["receiver_name"] = text; db.set_state(uid, "checkout_phone", data)
            bot.send_message(chat_id, "📱 شماره تماس گیرنده را بفرست."); return
        if state == "checkout_phone":
            phone = re.sub(r"[^0-9+۰-۹٠-٩]", "", text)
            if len(re.sub(r"\D", "", phone)) < 8: raise ShopError("شماره تماس معتبر نیست.")
            data["phone"] = phone; db.set_state(uid, "checkout_address", data)
            bot.send_message(chat_id, "📍 نشانی کامل پستی را بفرست."); return
        if state == "checkout_address":
            if len(text) < 8 or len(text) > 1000: raise ShopError("نشانی خیلی کوتاه یا طولانی است.")
            data["address"] = text; db.set_state(uid, "checkout_postal", data)
            bot.send_message(chat_id, "📮 کد پستی را بفرست؛ اگر نداری «ندارم» بنویس."); return
        if state == "gift_reminder":
            parsed = gift_plus.parse_reminder(text)
            if not parsed:
                bot.send_message(chat_id, "این‌طور بنویس: «مامان ۱۵ مهر». برای انصراف /cancel"); return
            ok = gift_plus.add_reminder(db, uid, *parsed, data["answers"])
            db.clear_state(uid)
            bot.send_message(chat_id, f"✅ {gift_plus.REMIND_DAYS} روز قبل از مناسبتِ «{esc(parsed[0])}» خبرت می‌کنم."
                             if ok else "حداکثر ۱۰ یادآور می‌توانی داشته باشی؛ یکی را حذف کن."); return
        if state == "abuse":
            if len(text) < 10:
                bot.send_message(chat_id, "کمی بیشتر توضیح بده (حداقل ۱۰ نویسه)."); return
            day = time.time() - 86400
            if db.one("SELECT COUNT(*) c FROM abuse_reports WHERE user_id=? AND created_at>?", (uid, day))["c"] >= 3:
                db.clear_state(uid); bot.send_message(chat_id, "امروز سه گزارش فرستاده‌ای؛ فردا دوباره امتحان کن."); return
            db.execute("INSERT INTO abuse_reports(user_id,text,created_at) VALUES(?,?,?)", (uid, text[:1000], time.time()))
            db.clear_state(uid); bot.send_message(chat_id, "✅ گزارشت ثبت شد."); return
        if state == "checkout_giftmsg":
            data["gift_message"] = text[:300]
            _ask_shipping(chat_id, uid, data); return
        if state == "checkout_postal":
            data["postal_code"] = "" if text == "ندارم" else re.sub(r"\D", "", text)[:20]
            _ask_shipping(chat_id, uid, data); return
        if state == "search":
            if not 2 <= len(text) <= 60:
                raise ShopError("عبارت جستجو باید بین ۲ تا ۶۰ نویسه باشد.")
            result = svc.list_products(q=text, limit=10)
            kb = types.InlineKeyboardMarkup(row_width=1)
            for item in result["items"]:
                kb.add(B(f"{item['title'][:40]} · {price_label(item)}", callback_data=f"sh:product:{item['id']}:1:0"))
            kb.row(B("🔎 جستجوی دوباره", callback_data="sh:search"), B("🏠 خانه", callback_data="sh:home"))
            db.clear_state(uid)
            title = (f"نتایج «{esc(text)}»: {fa(result['total'])} محصول" if result["items"]
                     else f"محصولی برای «{esc(text)}» پیدا نشد.")
            if result["total"] > len(result["items"]):
                title += "\nفقط ۱۰ مورد اول نمایش داده شده؛ عبارت دقیق‌تری بفرست."
            bot.send_message(chat_id, title, reply_markup=kb); return
        if state == "support":
            if not text:
                raise ShopError("متن پیام خالی است.")
            _send_to_support(message)
            return
        if state == "auto_hours" and is_admin(uid):
            try:
                hours = autoreply.parse_hours(text)
            except ValueError:
                raise ShopError("قالب ساعت درست نیست؛ مثل 9-13, 16-22 بفرست.")
            db.set_setting("auto_hours", hours)
            db.clear_state(uid)
            _show_auto_panel(chat_id); return
        if state == "auto_topic" and is_admin(uid):
            if not text or len(text) > 1000:
                raise ShopError("پاسخ باید بین ۱ تا ۱۰۰۰ نویسه باشد.")
            db.set_setting(f"auto_topic_{data['key']}", "" if text == "-" else text)
            db.clear_state(uid)
            _show_auto_panel(chat_id); return
        if state == "auto_teach" and is_admin(uid):
            if not text or len(text) > 1000:
                raise ShopError("پاسخ باید بین ۱ تا ۱۰۰۰ نویسه باشد.")
            faq = autoreply.load_faq(db)
            if len(faq) >= 30:
                raise ShopError("حداکثر ۳۰ سؤال و جواب؛ اول یکی را حذف کن.")
            faq.append({"k": [data["q"]], "a": text})
            db.set_setting("auto_faq", json.dumps(faq, ensure_ascii=False))
            autoreply.drop_missed(db, data["q"])
            db.clear_state(uid)
            _show_auto_panel(chat_id); return
        if state == "auto_faq" and is_admin(uid):
            keys, sep, answer = text.partition("=")
            keys = [k.strip() for k in re.split("[،,]", keys) if autoreply.normalize(k)]
            answer = answer.strip()
            if not sep or not keys or not answer or len(answer) > 1000 or len(text) > 1200:
                raise ShopError("قالب درست: کلمه۱، کلمه۲ = پاسخ (پاسخ حداکثر ۱۰۰۰ نویسه)")
            faq = autoreply.load_faq(db)
            if len(faq) >= 30:
                raise ShopError("حداکثر ۳۰ سؤال و جواب؛ اول یکی را حذف کن.")
            faq.append({"k": keys[:10], "a": answer})
            db.set_setting("auto_faq", json.dumps(faq, ensure_ascii=False))
            db.clear_state(uid)
            _show_auto_panel(chat_id); return
        if state == "support_reply" and is_admin(uid):
            if not text:
                raise ShopError("متن پاسخ خالی است.")
            kb = types.InlineKeyboardMarkup()
            kb.add(B("↩️ پاسخ به پشتیبانی", callback_data="sh:support"))
            try:
                bot.send_message(data["user_id"], f"💬 <b>پاسخ پشتیبانی</b>\n\n{esc_limit(text, 3800)}", reply_markup=kb)
                result_text = "✅ پاسخ برای مشتری ارسال شد."
            except Exception:
                result_text = "❌ ارسال نشد؛ شاید مشتری ربات را مسدود کرده است."
            db.clear_state(uid)
            bot.send_message(chat_id, result_text); return
        if state == "add_title" and is_admin(uid):
            if not text or len(text) > 120: raise ShopError("نام محصول باید بین ۱ تا ۱۲۰ نویسه باشد.")
            data["title"] = text; db.set_state(uid, "add_description", data)
            bot.send_message(chat_id, "توضیحات محصول را بفرست (برای توضیح خالی، - بفرست)."); return
        if state == "add_description" and is_admin(uid):
            data["description"] = "" if text == "-" else text[:2000]; db.set_state(uid, "add_price", data)
            bot.send_message(chat_id, "قیمت فعلی محصول را به تومان و به عدد بفرست."); return
        if state == "add_price" and is_admin(uid):
            data["price"] = to_int(text);
            if data["price"] < 0: raise ValueError
            db.set_state(uid, "add_compare", data); bot.send_message(chat_id, "قیمت قبل از تخفیف را بفرست؛ اگر تخفیف ندارد ۰."); return
        if state == "add_compare" and is_admin(uid):
            data["compare_price"] = to_int(text);
            if data["compare_price"] < 0: raise ValueError
            db.set_state(uid, "add_stock", data); bot.send_message(chat_id, "موجودی محصول را به عدد بفرست."); return
        if state == "add_stock" and is_admin(uid):
            data["stock"] = to_int(text)
            if data["stock"] < 0: raise ValueError
            db.set_state(uid, "add_category", data); bot.send_message(chat_id, "نام دسته‌بندی را بفرست؛ برای بدون دسته «-» بفرست."); return
        if state == "add_category" and is_admin(uid):
            cat_id = None
            if text != "-":
                db.execute("INSERT OR IGNORE INTO categories(title) VALUES(?)", (text[:80],))
                cat_id = db.one("SELECT id FROM categories WHERE title=?", (text[:80],))["id"]
            data["category_id"] = cat_id
            pid = db.execute("INSERT INTO products(title,description,category_id,price,compare_price,stock) VALUES(?,?,?,?,?,?)",
                             (data["title"], data["description"], cat_id, data["price"], data["compare_price"], data["stock"]))
            data["product_id"] = pid
            db.set_state(uid, "add_photos", data)
            kb = types.InlineKeyboardMarkup(); kb.add(B("✅ پایان عکس‌ها", callback_data="sh:a:photos_done"))
            summary = _gift_tag_summary(gift.product_tags(db, pid)[1])
            note = f"🤖 برچسب‌های هدیه‌ی تشخیص‌داده‌شده:\n{summary}\n" if summary else "🤖 برچسب هدیه‌ای تشخیص داده نشد.\n"
            note += "اصلاح از صفحه‌ی محصول، دکمه‌ی «برچسب هدیه».\n\n"
            bot.send_message(chat_id, f"✅ محصول #{fa(pid)} ساخته شد.\n{note}حالا عکس‌های محصول را یکی‌یکی بفرست؛ در پایان «پایان عکس‌ها» را بزن.", reply_markup=kb)
            return
        if state == "gift_keyword" and is_admin(uid):
            phrases = [p.strip() for p in re.split(r"[،,\n]+", text) if p.strip()][:20]
            added, bad = [], 0
            for phrase in phrases:
                try:
                    added.append(gift.add_keyword(db, data["kind"], data["value"], phrase))
                except ValueError:
                    bad += 1
            if not added:
                raise ShopError("هر کلیدواژه باید بین ۲ تا ۴۰ نویسه باشد.")
            db.clear_state(uid)
            bot.send_message(chat_id, f"✅ {fa(len(added))} کلیدواژه ثبت شد." + (f" {fa(bad)} مورد نامعتبر بود." if bad else ""))
            _show_gift_keywords(chat_id, data["kind"], data["value"])
            return
        if state == "setting" and is_admin(uid):
            key = data.get("key")
            if text == "-" and key not in ("shop_name", "brand_color"):
                db.set_setting(key, ""); db.clear_state(uid)
                bot.send_message(chat_id, "✅ متن پاک شد.", reply_markup=_admin_keyboard()); return
            if key == "brand_color" and not re.fullmatch(r"#[0-9A-Fa-f]{6}", text):
                raise ShopError("رنگ باید در قالب #RRGGBB باشد؛ مثل #C66B4E")
            if key == "card_number":
                digits = re.sub(r"\D", "", text)
                if len(digits) != 16: raise ShopError("شماره کارت باید ۱۶ رقم باشد.")
                text = digits
            db.set_setting(key, text[:4000]); db.clear_state(uid)
            bot.send_message(chat_id, "✅ تنظیم ذخیره شد.", reply_markup=_admin_keyboard()); return
        if state == "edit_stock" and is_admin(uid):
            if db.one("SELECT 1 FROM variants WHERE product_id=? LIMIT 1", (data["product_id"],)):
                raise ShopError("این محصول تنوع دارد؛ موجودی را از بخش مدیریت تنوع‌ها تغییر بده.")
            value = to_int(text)
            if value < 0: raise ValueError
            db.execute("UPDATE products SET stock=?,updated_at=CURRENT_TIMESTAMP WHERE id=?", (value, data["product_id"]))
            db.clear_state(uid); bot.send_message(chat_id, "✅ موجودی تغییر کرد.", reply_markup=_admin_keyboard()); return
        if state == "edit_text" and is_admin(uid):
            field = data["field"]
            value = text.strip()
            if field not in ("title", "description") or not value or len(value) > (120 if field == "title" else 2000):
                raise ShopError("متن خالی یا بیش از حد طولانی است.")
            db.execute(f"UPDATE products SET {field}=?,updated_at=CURRENT_TIMESTAMP WHERE id=?", (value, data["product_id"]))
            db.clear_state(uid); bot.send_message(chat_id, "✅ ذخیره شد.", reply_markup=_admin_keyboard()); return
        if state == "cat_rename" and is_admin(uid):
            value = text.strip()
            if not value or len(value) > 60:
                raise ShopError("نام دسته باید بین ۱ تا ۶۰ نویسه باشد.")
            try:
                db.execute("UPDATE categories SET title=? WHERE id=?", (value, data["category_id"]))
            except sqlite3.IntegrityError:
                raise ShopError("دسته‌ای با این نام وجود دارد.")
            db.clear_state(uid); bot.send_message(chat_id, "✅ نام دسته تغییر کرد.", reply_markup=_admin_keyboard()); return
        if state == "track" and is_admin(uid):
            bits = text.split(maxsplit=1)
            if len(bits) != 2 or not en_digits(bits[0]).isdigit():
                raise ShopError("شماره سفارش و کد رهگیری را با فاصله بفرست.")
            result = admin_plus.save_tracking(bot, db, types, int(en_digits(bits[0])), bits[1])
            if not result.startswith("❌"):
                db.clear_state(uid)
            bot.send_message(chat_id, result, reply_markup=_admin_keyboard()); return
        if state == "edit_price" and is_admin(uid):
            value = to_int(text)
            if value < 0: raise ValueError
            low = db.one("SELECT MIN(price_delta) d FROM variants WHERE product_id=?", (data["product_id"],))["d"]
            if low is not None and value + low < 0:
                raise ShopError(f"با این قیمت، قیمت یکی از تنوع‌ها منفی می‌شود. حداقل قیمت مجاز {money(-low)} تومان است.")
            db.execute("UPDATE products SET price=?,updated_at=CURRENT_TIMESTAMP WHERE id=?", (value, data["product_id"]))
            db.clear_state(uid); bot.send_message(chat_id, "✅ قیمت تغییر کرد.", reply_markup=_admin_keyboard()); return
        if state == "edit_variant_stock" and is_admin(uid):
            value = to_int(text)
            if value < 0: raise ValueError
            db.execute("UPDATE variants SET stock=? WHERE id=?", (value, data["variant_id"]))
            db.clear_state(uid); bot.send_message(chat_id, "✅ موجودی تنوع تغییر کرد.", reply_markup=_admin_keyboard()); return
        if state == "extra" and is_admin(uid):
            key = data["key"]
            if key == "gift_wrap_price" and text.strip() == "-":
                value = ""
            else:
                value = to_int(text)
                if value < 0 or (key.endswith("_percent") and value > 90): raise ValueError
            db.set_setting(key, value)
            db.clear_state(uid); bot.send_message(chat_id, "✅ ذخیره شد.", reply_markup=_admin_keyboard()); return
        if state == "shipcost" and is_admin(uid):
            value = to_int(text)
            if value < 0: raise ValueError
            db.execute("UPDATE shipping_methods SET cost=? WHERE id=?", (value, data["shipping_id"]))
            db.clear_state(uid); bot.send_message(chat_id, "✅ هزینه ارسال تغییر کرد.", reply_markup=_admin_keyboard()); return
        if state == "coupon_code" and is_admin(uid):
            code = text.upper()
            if not re.fullmatch(r"[A-Z0-9_-]{3,40}", code): raise ShopError("کد باید ۳ تا ۴۰ نویسه لاتین/عدد باشد.")
            if db.one("SELECT 1 FROM coupons WHERE code=?", (code,)):
                raise ShopError("این کد قبلاً ساخته شده است؛ کد دیگری بفرست.")
            db.set_state(uid, "coupon_type", {"code": code})
            bot.send_message(chat_id, "نوع تخفیف را انتخاب کن: درصدی یا مبلغ ثابت.", reply_markup=_coupon_type_kb()); return
        if state == "coupon_amount" and is_admin(uid):
            amount = to_int(text)
            kind = data["kind"]
            if amount <= 0 or (kind == "percent" and amount > 100): raise ValueError
            data["amount"] = amount; db.set_state(uid, "coupon_min", data)
            bot.send_message(chat_id, "حداقل مبلغ سبد برای استفاده از این کد را به تومان بفرست؛ ۰ یعنی بدون حداقل."); return
        if state == "coupon_min" and is_admin(uid):
            minimum = to_int(text)
            if minimum < 0: raise ValueError
            data["min_total"] = minimum; db.set_state(uid, "coupon_max", data)
            bot.send_message(chat_id, "حداکثر تعداد استفاده را بفرست؛ ۰ یعنی بدون محدودیت."); return
        if state == "coupon_max" and is_admin(uid):
            maximum = to_int(text)
            if maximum < 0: raise ValueError
            try:
                db.execute("INSERT INTO coupons(code,kind,amount,min_total,max_uses) VALUES(?,?,?,?,?)",
                           (data["code"], data["kind"], data["amount"], data["min_total"], maximum))
            except sqlite3.IntegrityError:
                db.clear_state(uid)
                raise ShopError("این کد قبلاً ساخته شده است؛ از پنل دوباره شروع کن.")
            db.clear_state(uid); bot.send_message(chat_id, "✅ کد تخفیف ساخته شد.", reply_markup=_admin_keyboard()); return
        if state == "broadcast" and is_admin(uid):
            if not text: raise ShopError("متن پیام خالی است.")
            db.set_state(uid, "broadcast_confirm", {"text": text[:4000]})
            kb = types.InlineKeyboardMarkup(); kb.row(B("✅ ارسال", callback_data="sh:a:broadcast_send"), B("❌ لغو", callback_data="sh:a:home"))
            bot.send_message(chat_id, f"پیش‌نمایش (متن ساده):\n\n{esc(text[:3500])}", reply_markup=kb); return
        if state == "receipt" and _drop_stale_receipt(chat_id, uid, data):
            return
        hint = _WAITING_HINTS.get(state)
        if hint:
            bot.send_message(chat_id, hint)
            return
        raise ShopError("این مرحله شناخته نشد؛ /cancel بزن و دوباره شروع کن.")
    except (ValueError, TypeError):
        bot.send_message(chat_id, "❌ مقدار معتبر نیست. دوباره بفرست.")
    except ShopError as exc:
        bot.send_message(chat_id, f"❌ {esc(exc.message)}")


def _drop_stale_receipt(chat_id, uid, data):
    """The order may have been cancelled meanwhile (admin or mini app)."""
    row = db.one("SELECT status FROM orders WHERE id=? AND user_id=?", (data.get("order_id"), uid))
    if row and row["status"] == "awaiting_payment":
        return False
    db.clear_state(uid)
    bot.send_message(chat_id, "این سفارش دیگر منتظر فیش نیست. پیامت را دوباره بفرست.", reply_markup=_main_keyboard(uid))
    return True


def _last_address(uid):
    row = db.one("SELECT receiver_name,phone,address,postal_code FROM orders WHERE user_id=? ORDER BY id DESC LIMIT 1", (uid,))
    return dict(row) if row else None


def _ask_shipping(chat_id, uid, data):
    methods = svc.shipping_methods()
    if not methods:
        bot.send_message(chat_id, "❌ روش ارسال فعالی تعریف نشده است.")
        return
    wrap = svc.gift_wrap_price()
    if wrap is not None and "gift_wrap" not in data:
        db.set_state(uid, "checkout_gift", data)
        kb = types.InlineKeyboardMarkup(row_width=1)
        price = f"{money(wrap)} تومان" if wrap else "رایگان"
        kb.add(B(f"🎁 بله، کادو شود ({price})", callback_data="sh:giftyes"),
               B("نه، لازم نیست", callback_data="sh:giftno"))
        bot.send_message(chat_id, "بسته‌بندی کادویی می‌خواهی؟", reply_markup=kb)
        return
    db.set_state(uid, "checkout_shipping", data)
    subtotal = svc.cart(uid)["subtotal"]
    code = db.setting(f"user_coupon_{uid}")
    discount = 0
    if code:
        try:
            discount = svc.validate_coupon(code, subtotal)["discount"]
        except ShopError:
            pass
    subtotal -= max(discount, svc.best_offer(uid, subtotal)["discount"])
    kb = types.InlineKeyboardMarkup(row_width=1)
    for m in methods:
        cost = svc.shipping_cost(m["cost"], subtotal)
        label = f"{money(cost)} تومان" if cost else "رایگان"
        kb.add(B(f"{m['title']} · {label}", callback_data=f"sh:ship:{m['id']}"))
    bot.send_message(chat_id, "🚚 روش ارسال را انتخاب کن:", reply_markup=kb)


_SUPPORT_ALBUMS = set()  # (user_id, media_group_id) already going to support


def _send_to_support(message):
    """Forward one customer message (text or file) to every shop admin."""
    user = message.from_user
    group = getattr(message, "media_group_id", None)
    follow_up = bool(group) and (user.id, group) in _SUPPORT_ALBUMS
    if group:
        if len(_SUPPORT_ALBUMS) > 500:
            _SUPPORT_ALBUMS.clear()
        _SUPPORT_ALBUMS.add((user.id, group))
    head = (f"💬 <b>پیام مشتری</b>\n{esc_limit(user.first_name, 100)}"
            + (f" (@{esc(user.username)})" if user.username else "")
            + f"\nشناسه: <code>{user.id}</code>")
    kb = types.InlineKeyboardMarkup()
    kb.add(B("✍️ پاسخ", callback_data=f"sh:a:reply:{user.id}"))
    delivered = 0
    for admin_id in OWNER_IDS:
        try:
            if message.content_type == "text":
                bot.send_message(admin_id, f"{head}\n\n{esc_limit(message.text.strip(), 3500)}", reply_markup=kb)
            else:
                bot.copy_message(admin_id, message.chat.id, message.message_id)
                bot.send_message(admin_id, head, reply_markup=kb)
            delivered += 1
        except Exception:
            log.exception("support notify failed")
    if delivered:
        db.clear_state(user.id)
        if not follow_up:
            bot.send_message(message.chat.id, "✅ پیامت برای پشتیبانی ارسال شد؛ پاسخ همین‌جا می‌رسد.")
    else:
        bot.send_message(message.chat.id, "❌ پیام ارسال نشد؛ کمی بعد دوباره بفرست.")


_QUICK = {"best": ("🏆 پرفروش‌ها", {"sort": "best"}), "sale": ("🏷 تخفیف‌دارها", {"on_sale": True, "sort": "discount"}),
          "new": ("🆕 جدیدها", {"sort": "new"}), "cheap": ("💰 به‌صرفه‌ها", {"sort": "price_asc"})}


def _quick_buttons(kb):
    """Ready lists: no AI call, so they cost nothing and do not use the daily quota."""
    buttons = [B(label, callback_data=f"sh:quick:{key}") for key, (label, _) in _QUICK.items()]
    kb.row(*buttons[:2])
    kb.row(*buttons[2:])
    return kb


def _show_quick(chat_id, key):
    label, query = _QUICK[key]
    items = svc.list_products(in_stock=True, limit=5, **query)["items"]
    kb = types.InlineKeyboardMarkup(row_width=1)
    for p in items:
        kb.add(B(f"{p['title'][:35]} · {price_label(p)}", callback_data=f"sh:show:{p['id']}"))
    kb.add(B("🤖 دستیار هوشمند", callback_data="sh:ai"))
    bot.send_message(chat_id, label if items else "فعلاً موردی در این بخش نیست.", reply_markup=kb)


def _quick_answer(message):
    """Answer simple questions from the shop's own data, without the AI."""
    text = autoreply.understand(message.text)
    count = len(text.split())
    if count > 7 or autoreply.price_limit(text) is not None or autoreply.find_products(db, text):
        return False
    kind, key = autoreply.intent(text), autoreply.topic(text)
    known = autoreply.faq_answer(db, text) or (key and db.setting(f"auto_topic_{key}"))
    simple = not key and (kind in ("shipping", "payment", "howto", "coupon", "order", "cancel", "cart")
                          or (count <= 3 and kind in ("greet", "thanks", "howareyou", "bot")))
    if kind == "human" or not (known or simple):
        return False
    _auto_answer(message)
    return True


def _start_ai(chat_id, uid):
    left = ai.DAILY_LIMIT if is_admin(uid) else ai.remaining(db, uid)
    if not left:
        db.clear_state(uid)
        kb = _quick_buttons(types.InlineKeyboardMarkup())
        kb.add(B("💬 پیام به پشتیبانی", callback_data="sh:support"))
        bot.send_message(chat_id, f"⏳ سهم امروزت ({fa(ai.DAILY_LIMIT)} درخواست) تمام شده؛ فردا دوباره در خدمتم.", reply_markup=kb)
        return
    db.set_state(uid, "ai", {})
    quota = "" if is_admin(uid) else f"\nدرخواست باقی‌مانده‌ی امروز: {fa(left)}"
    bot.send_message(chat_id, "🤖 بنویس دنبال چه چیزی هستی یا چه مشکلی داری.\n"
                              "مثال: «یک هدیه برای خانم ۳۰ ساله تا ۵۰۰ هزار تومان»\n"
                              "هرچه دقیق‌تر بنویسی (بودجه، کاربرد)، پیشنهاد بهتر است.\n"
                              f"{quota}\nمتنت برای سرویس هوش مصنوعی ارسال می‌شود؛ اطلاعات شخصی ننویس.\nبرای انصراف /cancel",
                     reply_markup=_quick_buttons(types.InlineKeyboardMarkup()))


def _answer_ai(message):
    uid, chat_id = message.from_user.id, message.chat.id
    question = (message.text or "").strip()
    if len(question) < 3 or len(question) > ai.MAX_QUESTION:
        bot.send_message(chat_id, f"سؤالت را بین ۳ تا {fa(ai.MAX_QUESTION)} نویسه بنویس.")
        return
    svc.ensure_user(uid, message.from_user.username or "", message.from_user.first_name or "")
    if _quick_answer(message):  # free: no quota used
        db.clear_state(uid)
        return
    if not ai.SLOTS.acquire(blocking=False):
        bot.send_message(chat_id, "⏳ دستیار الان شلوغ است؛ چند ثانیه دیگر همین پیام را دوباره بفرست.")
        return
    day = None
    try:
        db.clear_state(uid)
        if not is_admin(uid):
            day = ai.reserve(db, uid)
            if not day:
                _start_ai(chat_id, uid)
                return
        try:
            bot.send_chat_action(chat_id, "typing")
        except Exception:
            pass
        try:
            answer, ids = ai.ask(db, svc, uid, question)
            kb = types.InlineKeyboardMarkup(row_width=1)
            for pid in ids:
                item = svc.product(pid)
                kb.add(B(f"🛍 {item['title'][:35]} · {price_label(item)}", callback_data=f"sh:show:{pid}"))
            left = None if is_admin(uid) else ai.remaining(db, uid)
            if left is None or left:
                kb.add(B("🤖 سؤال دیگر", callback_data="sh:ai"))
            kb.add(B("💬 گفت‌وگو با مدیر", callback_data="sh:support"))
            note = "" if left is None else f"\n\n<i>درخواست باقی‌مانده‌ی امروز: {fa(left)}</i>"
            bot.send_message(chat_id, f"🤖 {esc_limit(answer, 3500)}{note}", reply_markup=kb)
        except Exception:
            log.exception("AI answer failed")
            if day:
                ai.refund(db, uid, day)  # a failed request does not count
            kb = types.InlineKeyboardMarkup(row_width=1)
            kb.add(B("🔁 تلاش دوباره", callback_data="sh:ai"), B("💬 پیام به پشتیبانی", callback_data="sh:support"))
            bot.send_message(chat_id, "❌ دستیار الان جواب نداد؛ از سهمت کم نشد.", reply_markup=kb)
    finally:
        ai.SLOTS.release()


def _auto_hours():
    return db.setting("auto_hours") or "00:00-24:00"


def _show_auto_panel(chat_id):
    on = db.setting("auto_enabled") == "1"
    faq = autoreply.load_faq(db)
    lines = [f"🤖 <b>پاسخ خودکار</b>: {'✅ روشن' if on else '⛔ خاموش'}",
             f"🕘 ساعت کار (ایران): {fa(_auto_hours().replace(',', '، '))}",
             f"❓ سؤال و جواب‌ها: {fa(len(faq))}",
             "تأیید فیش همیشه با مدیر است."]
    kb = types.InlineKeyboardMarkup(row_width=1)
    kb.add(B("⛔ خاموش کن" if on else "✅ روشن کن", callback_data="sh:a:autotoggle"))
    kb.add(B("🕘 تنظیم ساعت کار", callback_data="sh:a:autohours"))
    kb.add(B("➕ افزودن سؤال و جواب", callback_data="sh:a:autoadd"))
    for key, (label, _) in autoreply.TOPICS.items():
        mark = "✅" if db.setting(f"auto_topic_{key}") else "✏️"
        kb.add(B(f"{mark} پاسخ «{label}»", callback_data=f"sh:a:autotopic:{key}"))
    for i, item in enumerate(faq):
        kb.add(B(f"🗑 حذف: {'، '.join(item['k'])[:40]}", callback_data=f"sh:a:autodel:{i}"))
    missed = autoreply.load_missed(db)
    if missed:
        kb.add(B(f"❔ سؤال‌های بی‌جواب ({fa(len(missed))})", callback_data="sh:a:automissed"))
    kb.add(B("↩️ پنل", callback_data="sh:a:home"))
    bot.send_message(chat_id, "\n".join(lines), reply_markup=kb)


def _shipping_text():
    lines = [f"• {esc(m['title'])}: {money(m['cost'])} تومان" for m in svc.shipping_methods()]
    return "🚚 <b>روش‌های ارسال</b>\n" + "\n".join(lines) if lines else "روش ارسال هنوز تعریف نشده است."


def _product_detail(item, text):
    """Price, stock and the options of one product, as far as the shop data knows."""
    variants = item["variants"]
    stock = sum(v["stock"] for v in variants) if variants else item["stock"]
    lines = [f"🛍 <b>{esc_limit(item['title'], 180)}</b>", f"💰 {price_label(item)}",
             "📦 موجود" if stock > 0 else "📦 فعلاً ناموجود"]
    for value in autoreply.mentioned(text, variants):
        left = sum(v["stock"] for v in variants if value in (str(v[k] or "").strip() for k in ("color", "size", "title")))
        lines.append(f"{'✅' if left > 0 else '⛔'} «{esc(value)}» {'موجود است' if left > 0 else 'تمام شده'}")
    for field, label in (("color", "🎨 رنگ‌های موجود"), ("size", "📏 سایزهای موجود")):
        values = list(dict.fromkeys(str(v[field]).strip() for v in variants if v[field] and v["stock"] > 0))
        if values:
            lines.append(f"{label}: {esc_limit('، '.join(values), 300)}")
    return "\n".join(lines)


def _auto_answer(message):
    uid, chat_id = message.from_user.id, message.chat.id
    text = autoreply.understand(message.text)
    if not text:
        return
    svc.ensure_user(uid, message.from_user.username or "", message.from_user.first_name or "")

    def say(body, *buttons):
        kb = types.InlineKeyboardMarkup(row_width=1)
        for button in buttons:
            kb.add(button)
        kb.add(B("🤖 دستیار هوشمند", callback_data="sh:ai"), B("💬 گفت‌وگو با مدیر", callback_data="sh:support"))
        bot.send_message(chat_id, body, reply_markup=kb)

    def show(title, items, empty):
        say(title if items else empty,
            *[B(f"{p['title'][:35]} · {price_label(p)}", callback_data=f"sh:product:{p['id']}:1:0") for p in items])

    def card_button(pid):
        return B(f"🛍 {svc.product(pid)['title'][:40]}", callback_data=f"sh:product:{pid}:1:0")

    custom = autoreply.faq_answer(db, text)
    if custom:
        say(esc(custom)); return
    kinds = autoreply.intents(text)
    kind = next(iter(kinds), "")
    if kind == "human":
        _send_to_support(message); return
    keys = autoreply.topics(text)
    if keys:
        answers = [db.setting(f"auto_topic_{k}") for k in keys]
        known = [esc(a) for a in answers if a]
        if known:
            named = autoreply.find_products(db, text, 3)
            autoreply.remember(uid, named)
            if "shipping" in kinds:
                known.append(_shipping_text())
            say("\n\n".join(known), *[card_button(pid) for pid in named])
        if len(known) == 0 or not all(answers):  # part of the question needs a person
            autoreply.log_missed(db, text)
            _send_to_support(message)
        return
    if kind == "gift":
        _start_gift(chat_id, uid)
        return
    number = autoreply.order_number(text)
    if kind in ("order", "cancel") or number is not None:
        # my_orders is limited to this buyer, so another person's number shows nothing
        orders = svc.my_orders(uid, 3 if number is None else 50)
        if number is not None:
            orders = [o for o in orders if o["id"] == number]
            if not orders:
                say(f"سفارشی با شماره‌ی {fa(number)} به نام شما پیدا نشد.", B("📦 سفارش‌های من", callback_data="sh:orders")); return
        if not orders:
            say("هنوز سفارشی به نام شما ثبت نشده است.", B("🗂 دیدن محصولات", callback_data="sh:cats")); return
        lines = ["📦 <b>آخرین سفارش‌های شما</b>"]
        for o in orders:
            code = db.setting(f"tracking_{o['id']}")
            lines.append(f"#{fa(o['id'])} · {money(o['total'])} تومان · {esc(_order_status_label(o))}"
                         + (f"\nکد رهگیری: <code>{esc(code)}</code>" if code else "")
                         + (f'\n<a href="{post.url(code)}">پیگیری در سایت پست</a>' if post.url(code) else ""))
        if kind == "cancel":
            lines.append("برای لغو سفارش پرداخت‌نشده وارد «سفارش‌های من» شوید؛ در غیر این صورت به مدیر پیام بدهید.")
        say("\n".join(lines), B("📦 سفارش‌های من", callback_data="sh:orders")); return
    if kind == "howto":
        say("🛍 <b>مراحل خرید</b>\n۱. محصول را انتخاب و به سبد اضافه کنید.\n۲. در سبد «ادامه خرید» را بزنید.\n"
            "۳. مشخصات گیرنده و روش ارسال را وارد کنید.\n۴. مبلغ را واریز و عکس فیش را بفرستید.",
            B("🗂 دسته‌بندی‌ها", callback_data="sh:cats")); return
    if kind == "cart":
        body, kb = _cart_text(uid)
        bot.send_message(chat_id, body, reply_markup=kb); return
    if kind == "payment":
        card = db.setting("card_number")
        body = ((f"💳 شماره کارت: <code>{esc(card)}</code>\nبه نام: {esc(db.setting('card_holder'))}\n" if card else "")
                + esc(db.setting("payment_instructions"))
                + "\nاول سفارش را ثبت کنید؛ بررسی و تأیید فیش با مدیر است.")
        if "shipping" in kinds:
            body += "\n\n" + _shipping_text()
        say(body, B("📦 سفارش‌های من", callback_data="sh:orders")); return
    if kind == "coupon":
        say("اگر کد تخفیف دارید، در سبد خرید دکمه‌ی کد تخفیف را بزنید.", B("🧺 سبد خرید", callback_data="sh:cart")); return
    limit = autoreply.price_limit(text)
    found = autoreply.find_products(db, text)
    if limit is not None:
        items = svc.list_products(max_price=limit, in_stock=True, sort="price_desc", limit=30)["items"]
        if found:
            matched = set(autoreply.find_products(db, text, 100))
            items = [p for p in items if p["id"] in matched]
        show(f"محصولات موجود تا {money(limit)} تومان:", items[:5], "در این محدوده‌ی قیمت محصولی پیدا نشد."); return
    if not found:  # «قیمتش چنده؟» refers to what we just showed
        last, variants = [], []
        for pid in autoreply.recall(uid):
            try:
                variants += svc.product(pid)["variants"]
                last.append(pid)
            except ShopError:  # removed or hidden meanwhile
                pass
        if last and autoreply.wants_cheaper(text):
            base = min((svc.product(pid) for pid in last), key=lambda p: p["display_price"])
            rows = svc.list_products(category_id=base["category_id"] or None, max_price=base["display_price"] - 1,
                                     in_stock=True, sort="price_desc", limit=5)["items"] if base["display_price"] > 0 else []
            title = "گزینه‌های ارزان‌تر:" if base["category_id"] else "محصولات ارزان‌تر:"
            autoreply.remember(uid, [p["id"] for p in rows] or last)
            show(title, rows, "ارزان‌تر از این فعلاً موجود نداریم."); return
        if last and autoreply.is_follow_up(text, variants):
            if len(last) > 1:
                say("کدام محصول را می‌گویید؟", *[card_button(pid) for pid in last]); return
            found = last
    if kind == "shipping" and not found:
        say(_shipping_text()); return
    if found:
        autoreply.remember(uid, found)
        extra = "\n\n" + _shipping_text() if "shipping" in kinds else ""
        first = svc.product(found[0])
        if len(found) == 1 and (autoreply.asks_detail(text) or autoreply.mentioned(text, first["variants"])):
            say(_product_detail(first, text) + extra, card_button(found[0])); return
        lines, buttons = ["این‌ها را پیدا کردم:"], []
        for pid in found:
            item = svc.product(pid)
            stock = "موجود" if item["stock"] > 0 else "ناموجود"
            lines.append(f"• {esc(item['title'])}: {price_label(item)} · {stock}")
            buttons.append(B(f"🛍 {item['title'][:40]}", callback_data=f"sh:product:{pid}:1:0"))
        lines.append("رنگ، سایز و جزئیات را در صفحه‌ی محصول ببینید.")
        say("\n".join(lines) + extra, *buttons); return
    if kind == "discount":
        show("🏷 محصولات تخفیف‌دار:", svc.list_products(on_sale=True, limit=5)["items"], "الان محصول تخفیف‌داری نداریم."); return
    if kind in ("best", "newest", "cheap"):
        title, sort = {"best": ("🏆 پیشنهاد ما از پرفروش‌ها:", "best"), "newest": ("🆕 تازه‌ترین محصولات:", "new"),
                       "cheap": ("💰 به‌صرفه‌ترین‌ها:", "price_asc")}[kind]
        show(title, svc.list_products(sort=sort, in_stock=True, limit=5)["items"], "الان محصول موجودی نداریم."); return
    if kind == "catalog":
        bot.send_message(chat_id, "🗂 <b>دسته‌بندی محصولات</b>", reply_markup=_categories_kb()); return
    if kind == "about":
        say(esc(db.setting("about_text")) + "\n" + esc(db.setting("support_text"))); return
    if kind == "howareyou":
        say("ممنون، خوبم 🌿 چه چیزی لازم دارید؟"); return
    if kind == "bot":
        say("من پاسخ‌گوی خودکار فروشگاه هستم. اگر بخواهید به مدیر وصلتان می‌کنم."); return
    if kind == "greet":
        say(f"سلام 🌿 به {esc(db.setting('shop_name'))} خوش آمدید. اسم محصول یا سؤالتان را بنویسید.",
            B("🗂 دسته‌بندی‌ها", callback_data="sh:cats")); return
    if kind == "thanks":
        say("خواهش می‌کنم 🌿"); return
    # Nothing matched: hand the question to a human instead of guessing.
    autoreply.log_missed(db, text)
    _send_to_support(message)


@bot.message_handler(content_types=["text"], chat_types=["private"],
                     func=lambda m: (db.setting("auto_enabled") == "1" and not is_admin(m.from_user.id)
                                     and not (m.text or "").startswith("/") and not db.get_state(m.from_user.id)
                                     and autoreply.in_hours(_auto_hours(), datetime.now(TZ))))
def on_auto_text(message):
    try:
        _auto_answer(message)
    except Exception:
        log.exception("auto reply failed")
        bot.send_message(message.chat.id, "❌ خطایی رخ داد؛ از دکمه‌ی پشتیبانی پیام بده.")


def _coupon_type_kb():
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.row(B("درصدی", callback_data="sh:a:couponkind:percent"), B("مبلغ ثابت", callback_data="sh:a:couponkind:fixed"))
    return kb


def _handle_shipping_callback(call, shipping_id):
    uid, chat_id = call.from_user.id, call.message.chat.id
    st = {}
    try:
        st = db.get_state(uid) or {}
        if st.get("state") != "checkout_shipping":
            bot.answer_callback_query(call.id, "مرحله‌ی پرداخت منقضی شده است", show_alert=True); return
        # claim the step atomically: a second tap must not start another checkout
        with db.transaction() as con:
            claimed = con.execute("DELETE FROM chat_state WHERE user_id=? AND state='checkout_shipping'", (uid,)).rowcount
        if not claimed:
            bot.answer_callback_query(call.id, "سفارش در حال ثبت است")
            return
        payload = dict(st["data"])
        payload["shipping_id"] = int(shipping_id)
        payload["idempotency_key"] = secrets_token()
        payload["coupon_code"] = db.setting(f"user_coupon_{uid}")
        if payload["coupon_code"]:
            try:
                svc.validate_coupon(payload["coupon_code"], svc.cart(uid)["subtotal"])
            except ShopError as exc:
                # A dead code must not stay attached to the buyer forever.
                db.set_setting(f"user_coupon_{uid}", "")
                db.set_state(uid, "checkout_shipping", st["data"])
                bot.answer_callback_query(call.id, "کد تخفیف حذف شد")
                bot.send_message(chat_id, f"⚠️ {esc(exc.message)}\nکد تخفیف حذف شد. برای ثبت بدون تخفیف، دوباره روش ارسال را انتخاب کن.")
                return
        order = svc.create_order(uid, payload)
    except Exception as exc:
        log.exception("checkout failed")
        if st.get("state") == "checkout_shipping":
            db.set_state(uid, "checkout_shipping", st["data"])  # allow another try
        try:
            bot.answer_callback_query(call.id, "ثبت سفارش ناموفق بود", show_alert=True)
        except Exception:
            pass
        message = exc.message if isinstance(exc, ShopError) else "خطایی رخ داد؛ دوباره تلاش کن."
        bot.send_message(chat_id, f"❌ {esc(message)}")
        return
    # سفارش ثبت شده است؛ خطای تلگرام بعد از این نباید «ناموفق» گزارش شود.
    if order["coupon_code"]:
        db.set_setting(f"user_coupon_{uid}", "")
    db.clear_state(uid)
    try:
        bot.answer_callback_query(call.id, "سفارش ثبت شد ✅")
    except Exception:
        log.warning("could not answer checkout callback")
    _send_order_summary(chat_id, order, uid)


def secrets_token():
    import secrets
    return secrets.token_urlsafe(24).replace(".", "_")


@bot.message_handler(content_types=["photo", "document"], chat_types=["private"])
def on_media(message):
    uid, chat_id = message.from_user.id, message.chat.id
    st = db.get_state(uid) or {}
    state, data = st.get("state", ""), st.get("data", {})
    try:
        if state in ("setting_banner", "setting_logo") and is_admin(uid):
            if message.content_type == "photo":
                file_id = message.photo[-1].file_id
            elif (message.document.mime_type or "").startswith("image/"):
                file_id = message.document.file_id
            else:
                bot.send_message(chat_id, "فقط تصویر ارسال کن."); return
            db.set_setting("banner_file_id" if state == "setting_banner" else "logo_file_id", file_id)
            db.clear_state(uid); bot.send_message(chat_id, "✅ تصویر ذخیره شد.", reply_markup=_admin_keyboard()); return
        if state == "add_photos" and is_admin(uid):
            if message.content_type == "photo":
                photo = message.photo[-1]
                file_id, unique = photo.file_id, photo.file_unique_id
            else:
                doc = message.document
                if not (doc.mime_type or "").startswith("image/"):
                    bot.send_message(chat_id, "فقط تصویر ارسال کن."); return
                file_id, unique = doc.file_id, doc.file_unique_id
            db.execute("INSERT OR IGNORE INTO product_images(product_id,file_id,file_unique_id,sort_order) VALUES(?,?,?,?)",
                       (data["product_id"], file_id, unique, db.one("SELECT COUNT(*) c FROM product_images WHERE product_id=?", (data["product_id"],))["c"]))
            bot.send_message(chat_id, "✅ عکس ذخیره شد. عکس بعدی را بفرست یا «پایان عکس‌ها» را بزن.")
            return
        if state == "support" or (uid, getattr(message, "media_group_id", None)) in _SUPPORT_ALBUMS:
            _send_to_support(message)
            return
        if state == "receipt":
            if _drop_stale_receipt(chat_id, uid, data):
                return
            if message.content_type == "photo":
                obj = message.photo[-1]
            else:
                obj = message.document
                if not ((obj.mime_type or "").startswith("image/") or (obj.mime_type or "") == "application/pdf"):
                    bot.send_message(chat_id, "فیش را به‌صورت عکس یا PDF ارسال کن."); return
            order = svc.submit_receipt(uid, data["order_id"], obj.file_id, obj.file_unique_id)
            db.clear_state(uid)
            bot.send_message(chat_id, f"✅ فیش سفارش #{fa(order['id'])} دریافت شد و برای بررسی مدیر ارسال شد.")
            receipt = db.one("SELECT id FROM receipts WHERE order_id=? AND file_unique_id=?", (order["id"], obj.file_unique_id))
            for admin_id in OWNER_IDS | admin_plus.ids(db, "staff_ids"):
                try:
                    cap = (f"🧾 <b>فیش سفارش #{fa(order['id'])}</b>\nکاربر: {esc(message.from_user.first_name)} (@{esc(message.from_user.username)})\n"
                           f"مبلغ: <b>{money(order['total'])} تومان</b>")
                    kb = types.InlineKeyboardMarkup()
                    kb.row(B("✅ تایید", callback_data=f"sh:a:approve:{receipt['id']}"), B("❌ رد", callback_data=f"sh:a:reject:{receipt['id']}"))
                    if is_admin(admin_id):
                        kb.row(B("✉️ پیام به مشتری", callback_data=f"ap:to:{uid}"))
                    if message.content_type == "photo":
                        bot.send_photo(admin_id, obj.file_id, caption=cap, reply_markup=kb)
                    else:
                        bot.send_document(admin_id, obj.file_id, caption=cap, reply_markup=kb)
                except Exception:
                    log.exception("receipt notify failed")
            return
        if state == "backup_restore" and is_admin(uid):
            doc = message.document
            if not doc:
                bot.send_message(chat_id, "فایل بک‌آپ را به‌صورت سند ارسال کن."); return
            path = bot.get_file(doc.file_id).file_path
            blob = bot.download_file(path)
            data_backup = backup.parse(blob)
            restored = backup.restore(db, data_backup, "replace")
            db.clear_state(uid)
            bot.send_message(chat_id, "✅ بازیابی کامل شد.\n" + "\n".join(f"{k}: {fa(v)}" for k, v in restored.items()), reply_markup=_admin_keyboard())
            return
        _offer_receipt_orders(chat_id, uid)
    except ShopError as exc:
        bot.send_message(chat_id, f"❌ {esc(exc.message)}")
    except Exception as exc:
        log.exception("media handler failed")
        bot.send_message(chat_id, f"❌ پردازش فایل ناموفق بود: {esc(redact(exc))}")


def _offer_receipt_orders(chat_id, uid):
    """A file arrived outside any step: ask which unpaid order it belongs to."""
    rows = db.all("SELECT id,total FROM orders WHERE user_id=? AND status='awaiting_payment' "
                  "AND payment_status!='pending_review' ORDER BY id DESC LIMIT 10", (uid,))
    if not rows:
        return
    kb = types.InlineKeyboardMarkup(row_width=1)
    for r in rows:
        kb.add(B(f"📸 سفارش #{fa(r['id'])} · {money(r['total'])} تومان", callback_data=f"sh:receipt:{r['id']}"))
    bot.send_message(chat_id, "این فایل هنوز به‌عنوان فیش ثبت نشده است.\n"
                              "سفارش موردنظر را انتخاب کن و بعد فیش را دوباره بفرست.", reply_markup=kb)


# ------------------------------------------------------------------ broadcasts


# ---------------------------------------------------------------- startup backup

def _backup_target():
    raw = db.setting("backup_chat_id") or BACKUP_CHAT_ENV
    if raw:
        try: return int(raw)
        except ValueError: pass
    return next(iter(OWNER_IDS), None)


def _backup_once():
    target = _backup_target()
    if not target:
        return False
    try:
        data = backup.export_bytes(db)
        name = f"shop_backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json.gz"
        msg = bot.send_document(target, (name, data), caption="💾 بک‌آپ خودکار فروشگاه")
        db.set_setting("last_backup_ts", str(time.time()))
        # The mother bot's «bot info» page reads this human-readable key.
        db.set_setting("last_backup_time", datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S"))
        if str(target).startswith("-100"):
            try: bot.pin_chat_message(target, msg.message_id, disable_notification=True)
            except Exception: pass
        return True
    except Exception:
        log.exception("automatic backup failed")
        return False


def _restore_pinned_if_fresh():
    """Restore the pinned backup into an empty shop. Returns True on success."""
    if not backup.is_fresh(db):
        return False
    target = _backup_target()
    if not target:
        return False
    try:
        chat = bot.get_chat(target)
        pinned = getattr(chat, "pinned_message", None)
        doc = getattr(pinned, "document", None) if pinned else None
        if not doc or not (doc.file_name or "").startswith("shop_backup_"):
            return False
        blob = bot.download_file(bot.get_file(doc.file_id).file_path)
        data = backup.parse(blob)
        backup.restore(db, data, "replace")
        log.info("restored shop DB from pinned backup")
        return True
    except Exception:
        log.exception("pinned backup restore failed")
    return False


def _startup_restore():
    """Automatic restore, plus feedback for the mother bot's «restore» button (FORCE_RESTORE)."""
    forced = os.getenv("FORCE_RESTORE", "").strip() in ("merge", "replace")
    fresh = backup.is_fresh(db)
    ok = _restore_pinned_if_fresh()
    if not forced:
        return
    if ok:
        text = "✅ اطلاعات فروشگاه از بک‌آپ پین‌شده بازیابی شد."
    elif not fresh:
        text = ("ℹ️ فروشگاه همین حالا اطلاعات دارد و برای جلوگیری از خرابی، چیزی تغییر نکرد. "
                "برای جایگزینی کامل، از /panel ← «بک‌آپ و بازیابی» استفاده کن.")
    else:
        text = "❌ بازیابی انجام نشد؛ بک‌آپ پین‌شده در گروه پیدا نشد یا خوانده نشد."
    for admin_id in OWNER_IDS:
        try:
            bot.send_message(admin_id, text)
        except Exception:
            log.warning("restore notification failed")


def _backup_worker():
    while True:
        time.sleep(60)
        try:
            interval = int(db.setting("backup_interval_min") or 180)
            last = float(db.setting("last_backup_ts") or 0)
            if interval > 0 and _backup_target() and time.time() - last >= max(interval, 5) * 60:
                _backup_once()
        except Exception:
            log.exception("backup worker error")


def _stock_alert_worker():
    while True:
        time.sleep(60)
        if _kyc_on():
            continue
        try:
            for uid, pid, title in svc.due_stock_alerts():
                try:
                    kb = types.InlineKeyboardMarkup()
                    username = bot.get_me().username
                    kb.add(types.InlineKeyboardButton("مشاهده محصول", url=f"https://t.me/{username}?start=p_{pid}"))
                    bot.send_message(uid, f"🔔 «{esc_limit(title, 180)}» دوباره موجود شد.", reply_markup=kb)
                except Exception as e:
                    if getattr(e, "error_code", None) not in (400, 403):
                        continue  # temporary failure: retry next round
                svc.clear_stock_alert(uid, pid)
        except Exception:
            log.exception("stock alert worker error")


def run():
    import admin_alert
    admin_alert.install(bot, OWNER_IDS)
    _startup_restore()
    threading.Thread(target=_kyc_worker, daemon=True, name="shop-kyc").start()
    threading.Thread(target=_stock_alert_worker, daemon=True, name="shop-stock-alerts").start()
    threading.Thread(target=_gift_reminder_worker, daemon=True, name="shop-gift-reminders").start()
    threading.Thread(target=_backup_worker, daemon=True, name="shop-backup").start()
    threading.Thread(target=admin_plus.daily_worker, args=(db, bot, OWNER_IDS), daemon=True, name="shop-daily").start()
    try:
        bot.infinity_polling(timeout=60, long_polling_timeout=60, skip_pending=True)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    run()
