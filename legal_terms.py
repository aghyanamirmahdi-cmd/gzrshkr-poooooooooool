# -*- coding: utf-8 -*-
"""پذیرش قرارداد و حریم خصوصی پیش از خرید یا تمدید ربات فروشگاهی (ربات مادر)."""
import hashlib
import io
import os
from datetime import datetime

from telebot import types

from bot_core import db_exec

DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "legal")
FILES = ("shop_terms.pdf", "shop_terms.html")


def version():
    """از خود متن ساخته می‌شود؛ با تغییر قرارداد دوباره پذیرش گرفته می‌شود."""
    with open(os.path.join(DIR, "shop_terms.html"), "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()[:12]


def init_table():
    db_exec("CREATE TABLE IF NOT EXISTS terms_accept (user_id TEXT, version TEXT, accepted_at TEXT)")


def accepted(uid):
    init_table()
    return bool(db_exec("SELECT 1 FROM terms_accept WHERE user_id=? AND version=?",
                        (str(uid), version()), fetchone=True))


def last_accept(uid):
    init_table()
    return db_exec("SELECT version,accepted_at FROM terms_accept WHERE user_id=? ORDER BY accepted_at DESC LIMIT 1",
                   (str(uid),), fetchone=True)


def accept(uid, ver):
    """فقط نسخه‌ی فعلی پذیرفته می‌شود؛ دکمه‌ی قدیمی False برمی‌گرداند."""
    if ver != version():
        return False
    if not accepted(uid):
        db_exec("INSERT INTO terms_accept VALUES (?,?,?)",
                (str(uid), ver, datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
    return True


def ask(bot, chat_id, target):
    """فایل‌ها و دکمه‌ی پذیرش را می‌فرستد. target: new یا شماره‌ی رباتِ تمدیدی."""
    for name in FILES:
        with open(os.path.join(DIR, name), "rb") as f:
            doc = io.BytesIO(f.read())
        doc.name = name
        bot.send_document(chat_id, doc)
    kb = types.InlineKeyboardMarkup(row_width=1)
    kb.add(types.InlineKeyboardButton("✅ خوانده‌ام و می‌پذیرم", callback_data=f"mybot:terms:{version()}:{target}"),
           types.InlineKeyboardButton("❌ نمی‌پذیرم", callback_data="mybot:cancel"))
    bot.send_message(chat_id, "📜 <b>قرارداد و حریم خصوصی</b>\nقبل از ادامه، فایل بالا را کامل بخوان (PDF و HTML متن یکسان دارند).\n\n"
                              "خلاصه: مسئولیت کالاها، فروش، خریداران و رعایت قانون کاملاً با خود توست.",
                     parse_mode="HTML", reply_markup=kb)
