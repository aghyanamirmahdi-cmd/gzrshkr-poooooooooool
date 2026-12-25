# -*- coding: utf-8 -*-
"""ورود به مرکز آزمون سایت و فرستادن وضعیت دسترسی کاربر (مرحله‌ی ۲).

سایت به ربات وصل نمی‌شود: ربات هر چند ثانیه می‌پرسد کدام کاربرِ فعال وضعیت تازه می‌خواهد.
EXAM_MODE=site دکمه‌ی «مرکز آزمون» را به سایت می‌برد؛ پیش‌فرض bot است.
"""
import hashlib
import hmac
import os
import secrets
import threading
import time

import online_pay

from . import errlog, site_export

LINK_TTL = 600
INTERVAL = 15
MAX_BACKOFF = 300


def site_mode() -> bool:
    return os.getenv("EXAM_MODE", "bot").strip().lower() == "site" and online_pay.enabled()


def tester_ids() -> set:
    raw = os.getenv("EXAM_SITE_TESTERS", "").replace(" ", "")
    return {int(x) for x in raw.split(",") if x.isdigit()}


def login_url(uid: int, now: float = None) -> str:
    data = f"{int(uid)}.{int(now or time.time()) + LINK_TTL}.{secrets.token_hex(16)}"
    key = hmac.new(online_pay._secret().encode(), b"exam-login-v1", hashlib.sha256).hexdigest().encode()
    sign = hmac.new(key, f"login|{data}".encode(), hashlib.sha256).hexdigest()
    return f"{online_pay._site()}/exam/login?d={data}&s={sign}"


def user_state(uid: int, access_check) -> dict:
    """همان قاعده‌ی دسترسی مینی‌اپ (ثبت‌نام، مسدودی، VIP/دوره، کانال) + مسیر تحصیلی و سکه."""
    import bot_core
    import coins

    allowed, reason = access_check(uid)
    edu = bot_core.get_education(uid)
    return {
        "tg_id": int(uid), "allowed": int(bool(allowed)), "reason": "" if allowed else reason,
        "exam_blocked": int(bool(bot_core.db_exec(
            "SELECT 1 FROM exam_settings WHERE key=?", (f"block:{uid}",), fetchone=True))),
        "edu_level": edu.get("level", ""), "major_key": edu.get("major", ""),
        "edu_title": edu.get("title", ""),
        "coins": coins.balance(bot_core.conn, bot_core.db_lock, uid),
    }


def push(uids, access_check, send=None) -> int:
    send = send or site_export.call
    states = []
    for uid in uids:
        try:
            states.append(user_state(uid, access_check))
        except Exception as e:
            print(f"[exam_center] access state failed for {uid}: {type(e).__name__}: {e}")
    if states:
        send({"op": "users", "users": states})
    return len(states)


def sync_once(access_check, send=None) -> int:
    send = send or site_export.call
    wanted = [int(x) for x in send({"op": "poll"}).get("refresh", [])][:100]
    return push(wanted, access_check, send)


def _loop(access_check):
    delay, last = INTERVAL, ""
    while True:
        time.sleep(delay)
        try:
            sync_once(access_check)
            delay, last = INTERVAL, ""
        except Exception as e:
            delay = min(MAX_BACKOFF, delay * 2)
            if str(e) != last:          # همان خطا هر بار در لاگ تکرار نشود
                last = str(e)
                errlog.log("access", e)


def send_link(bot, chat: int, uid: int, access_check) -> None:
    from telebot import types

    if not online_pay.enabled():
        bot.send_message(chat, "⚠️ اتصال سایت تنظیم نشده است (SITE_URL و BOT_PAY_SECRET).")
        return
    allowed, reason = access_check(uid)
    if not allowed:
        bot.send_message(chat, reason, parse_mode="")
        return
    try:
        if not push([uid], access_check):       # وضعیت باید قبل از لینک به سایت برسد
            raise site_export.ExportError("وضعیت کاربر ساخته نشد")
    except Exception as e:
        errlog.log("login", f"{uid}: {e}")
        bot.send_message(chat, "⚠️ سایت فعلاً در دسترس نیست؛ چند دقیقه دیگر دوباره بزن.")
        return
    kb = types.InlineKeyboardMarkup()
    kb.add(types.InlineKeyboardButton("🌐 ورود به مرکز آزمون", url=login_url(uid)))
    import bot_core
    from .botside import intro_text
    bot.send_message(chat, intro_text(coins=not bot_core.IS_CHILD_BOT)
                     + "\n\n🔐 <i>این لینک مخصوص خودت است؛ ۱۰ دقیقه اعتبار دارد و فقط یک بار کار می‌کند. "
                       "آن را برای کسی نفرست.</i>", reply_markup=kb, parse_mode="HTML")


def register_site_access(bot, access_check) -> None:
    from telebot import types
    from .qbank import owner_ids

    @bot.message_handler(commands=["examsite"], chat_types=["private"],
                         func=lambda m: m.from_user.id in (owner_ids() | tester_ids()))
    def cmd_examsite(m):
        send_link(bot, m.chat.id, m.from_user.id, access_check)

    if not online_pay.enabled():
        return
    if site_mode():
        try:            # دکمه‌ی Menu قبلی مینی‌اپ را باز می‌کرد
            bot.set_chat_menu_button(menu_button=types.MenuButtonDefault(type="default"))
        except Exception as e:
            print(f"[exam_center] reset menu button failed: {e!r}")
    threading.Thread(target=_loop, args=(access_check,), daemon=True, name="exam-access").start()
