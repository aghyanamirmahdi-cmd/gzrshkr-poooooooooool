# -*- coding: utf-8 -*-
"""
بعد از هر آپدیت، کاربر تا «/start» نزند هرچه بفرستد فقط پیام «ربات آپدیت شده» می‌گیرد.

نسخه خودکار از روی محتوای فایل‌های .py ساخته می‌شود؛ ری‌استارتِ بدون تغییر کد، پیامی نمی‌دهد.
فقط چت خصوصی؛ گروه‌ها دست نمی‌خورند. هر خطای ذخیره‌سازی = ربات مثل قبل کار می‌کند.
"""
import hashlib
import os
import sqlite3
import threading

from telebot import types

NOTICE = "🔄 ربات آپدیت شده!\nلطفاً استارت را بزنید 👇\n\n/start"
ALL_TYPES = ["text", "photo", "video", "document", "audio", "voice", "video_note", "animation", "sticker",
             "contact", "location", "venue", "poll", "dice", "users_shared", "chat_shared", "web_app_data"]
_SKIP = {"tests", "__pycache__", "venv", ".venv", "env", "site-packages", "node_modules", "child_bots", "data"}


def code_version(root: str = None) -> str:
    root = root or os.path.dirname(os.path.abspath(__file__))
    h = hashlib.sha256()
    for folder, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in _SKIP and not d.startswith("."))
        for name in sorted(files):
            if name.endswith(".py"):
                with open(os.path.join(folder, name), "rb") as f:
                    h.update(name.encode() + b"\0" + f.read())
    return h.hexdigest()[:16]


def install(bot, db_path: str):
    """باید قبل از ثبت همه‌ی هندلرهای دیگر صدا زده شود (اولین هندلر منطبق اجرا می‌شود)."""
    version = code_version()
    conn = sqlite3.connect(f"{db_path}.seen", check_same_thread=False, timeout=30)
    lock = threading.Lock()
    with lock, conn:
        conn.execute("CREATE TABLE IF NOT EXISTS seen (user_id INTEGER PRIMARY KEY, version TEXT NOT NULL)")

    def stale(uid: int) -> bool:
        try:
            with lock:
                row = conn.execute("SELECT version FROM seen WHERE user_id=?", (uid,)).fetchone()
            return not row or row[0] != version
        except Exception as e:
            print(f"[update_gate] {e!r}")
            return False

    def mark(uid: int):
        try:
            with lock, conn:
                conn.execute("INSERT OR REPLACE INTO seen (user_id, version) VALUES (?, ?)", (uid, version))
        except Exception as e:
            print(f"[update_gate] {e!r}")

    def blocks_message(message) -> bool:
        if message.chat.type != "private" or not message.from_user:
            return False
        words = (message.text or "").split()
        if words and words[0].split("@")[0] == "/start":      # استارت (حتی با لینک) آزاد است
            mark(message.from_user.id)
            return False
        return stale(message.from_user.id)

    def blocks_callback(call) -> bool:
        msg = call.message
        return bool(msg) and msg.chat.type == "private" and stale(call.from_user.id)

    def notify(chat_id: int):
        kb = types.ReplyKeyboardMarkup(resize_keyboard=True, one_time_keyboard=True)
        kb.row("/start")
        bot.send_message(chat_id, NOTICE, reply_markup=kb)

    @bot.message_handler(func=blocks_message, content_types=ALL_TYPES)
    def on_stale_message(message):
        notify(message.chat.id)

    @bot.callback_query_handler(func=blocks_callback)
    def on_stale_callback(call):
        try:
            bot.answer_callback_query(call.id, "🔄 ربات آپدیت شده؛ لطفاً استارت را بزنید.", show_alert=True)
        except Exception:
            pass
        notify(call.message.chat.id)
