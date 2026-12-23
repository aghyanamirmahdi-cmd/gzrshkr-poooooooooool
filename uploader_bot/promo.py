# -*- coding: utf-8 -*-
"""پیام تبلیغاتیِ هدایت‌شونده برای مالک کتابخانه: کل کتابخانه یا هر پوشه‌ی اصلی و زیرپوشه‌هایش."""
from telebot import types

import promo

from . import db
from .core import bot


# (دکمه، تیتر، معرفی، ویژگی‌ها، متن لینک، دکمه‌ی داخل ربات، قالب پیش‌فرض)
FEATURES = {
    "browse": ("🗂 مرور فایل‌ها", "همه‌ی فایل‌ها، مرتب", "پوشه‌ها رو باز کن و فایلت رو بردار.", ["📁 دسته‌بندی منظم"], "مرور کتابخانه", "u:o:0:0", 16),
    "search": ("🔎 جستجو", "کدوم فایل رو می‌خوای؟", "بخشی از اسمش رو بنویس.", ["🔎 جستجو در فایل‌ها و پوشه‌ها"], "امتحان جستجو", "u:s", 3),
    "support": ("📞 پشتیبانی", "سؤالی داری؟", "راه ارتباط با پشتیبانی همین‌جاست.", ["📞 اطلاعات پشتیبانی"], "دیدن پشتیبانی", "u:sp", 13),
}


def available():
    off = {"search": not db.flag("allow_search"), "support": not db.get("support_text").strip()}
    return {k: v for k, v in FEATURES.items() if not off.get(k)}


def picker():
    kb = types.InlineKeyboardMarkup(row_width=1)
    kb.add(types.InlineKeyboardButton("📚 کل کتابخانه", callback_data="ad:f_0"))
    for k, v in available().items():
        kb.add(types.InlineKeyboardButton(v[0], callback_data=f"ad:x_{k}"))
    folders = []
    for root in db.children(0):
        folders.append(root)
        folders.extend(db.children(root["id"]))
    for n in folders[:40]:
        kb.add(types.InlineKeyboardButton(f"📁 {db.path_title(n['id'], ' ‹ ')[:45]}", callback_data=f"ad:f_{n['id']}"))
    return kb


def build(nid: int, username: str, style: int = None):
    """(متن، کیبورد) یا None."""
    if nid:
        n = db.node(nid)
        if not n or not db.is_visible(nid):
            return None
        title, intro = n["title"], (n["description"] or "").strip()[:250]
    else:
        title, intro = db.get("bot_name") or "کتابخانه", "فایل‌ها، مرتب و دسته‌بندی‌شده."
    features = ["📁 دسته‌بندی منظم", "📥 دریافت مستقیم در تلگرام"]
    if db.flag("allow_search"):
        features.append("🔎 جستجوی سریع")
    link = f"https://t.me/{username}?start=f_{nid}"
    kb = types.InlineKeyboardMarkup()
    kb.add(types.InlineKeyboardButton("🚀 دیدن فایل‌ها", url=link))
    return promo.card(title, intro, features, link, "دیدن فایل‌ها", style=style or 0), kb


def build_feature(name: str, username: str, style: int = None):
    """(متن، کیبورد) یا None اگر قابلیت خاموش است."""
    v = available().get(name)
    if not v:
        return None
    _, title, intro, features, cta, _, default = v
    link = f"https://t.me/{username}?start=x_{name}"
    kb = types.InlineKeyboardMarkup()
    kb.add(types.InlineKeyboardButton(f"🚀 {cta}", url=link))
    text = promo.card(title, f"{intro}\n\n🧪 امتحانش کن: لینک رو بزن.", features, link, cta,
                      style=default if style is None else style)
    return text, kb


def handle_callback(call) -> bool:
    if not (call.data or "").startswith("ad:"):
        return False
    chat_id, key = call.message.chat.id, call.data[3:]
    key, style = promo.split_style(key)
    if key == "menu":
        bot.send_message(chat_id, "📢 کدام بخش را تبلیغ کنیم؟", reply_markup=picker())
        bot.answer_callback_query(call.id)
        return True
    if key.startswith("x_"):
        built = build_feature(key[2:], bot.get_me().username, style)
        default = FEATURES.get(key[2:], (0,))[-1]
    else:
        built = build(int(key[2:]), bot.get_me().username, style)
        default = 0
    if not built:
        bot.answer_callback_query(call.id, "این مورد دیگر در دسترس نیست.", show_alert=True)
        return True
    bot.send_message(chat_id, built[0], reply_markup=built[1], disable_web_page_preview=True)
    promo.send_style_picker(bot, chat_id, f"ad:{key}", default if style is None else style,
                            None if style is None else call.message.message_id)
    bot.answer_callback_query(call.id, "✅ همین پیام را فوروارد کن.")
    return True
