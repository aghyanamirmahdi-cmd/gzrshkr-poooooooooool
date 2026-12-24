# -*- coding: utf-8 -*-
"""
نقطه‌ی ورود «کتابخانه اپلودی هوشمند».

اجرا (توسط ربات‌ساز، با متغیرهای محیطی اختصاصی هر خریدار):
    python -m uploader_bot.main

متغیرها: BOT_TOKEN، ADMIN_IDS (مالک)، DB_PATH، SUBSCRIPTION_START/END، MAIN_BOT_USERNAME
"""

import re
import logging
import sys
import time
from redact import redact

from telebot import types

from . import db

logging.basicConfig(level=logging.INFO, stream=sys.stdout,
                    format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("uploader")

db.init()

from .core import bot, is_staff, is_owner, OWNER_IDS, esc, subscription_line, fa, start_cleaner   # noqa: E402
from . import user_ui, admin_ui, backup, promo as lib_promo                                              # noqa: E402


def _expired() -> bool:
    return subscription_line().startswith("⛔")


# ------------------------------------------------------------------ دستورها
_pending_feature = {}     # لینک قابلیتی که پشت عضویت اجباری مانده


@bot.message_handler(commands=["start"], chat_types=["private"])
def cmd_start(m):
    uid = m.from_user.id
    new = db.upsert_user(m.from_user)
    db.clear_state(uid)
    if new and db.flag("notify_admins_new_user"):
        for o in OWNER_IDS:
            try:
                bot.send_message(o, f"🆕 کاربر جدید: {esc(m.from_user.first_name)} "
                                    f"{('(@' + esc(m.from_user.username) + ')') if m.from_user.username else ''} <code>{uid}</code>")
            except Exception:
                pass
    args = (m.text or "").split(maxsplit=1)
    if len(args) == 2 and re.fullmatch(r"f_[0-9]{1,12}", args[1]):
        user_ui.pending_folder[uid] = int(args[1][2:])
    if len(args) == 2 and args[1].startswith("x_") and args[1][2:] in lib_promo.FEATURES:
        _pending_feature[uid] = args[1][2:]
    if not user_ui.gate(uid, m.chat.id):
        return
    nid = user_ui.pending_folder.pop(uid, None)
    feature = lib_promo.available().get(_pending_feature.pop(uid, None))
    if feature:                                                   # لینک تبلیغ یک قابلیت
        kb = types.InlineKeyboardMarkup()
        kb.add(types.InlineKeyboardButton(f"🧪 {feature[4]}", callback_data=feature[5]))
        kb.add(types.InlineKeyboardButton("🏠 منوی اصلی", callback_data="u:h"))
        bot.send_message(m.chat.id, f"<b>{feature[1]}</b>\nبرای امتحان دکمه‌ی زیر را بزن 👇", reply_markup=kb)
        return
    if nid is not None and (not nid or db.is_visible(nid)):        # از لینک تبلیغاتی
        db.log_event(uid, "open", nid)
        text, kb = user_ui.folder_view(nid)
        bot.send_message(m.chat.id, text, reply_markup=kb)
        return
    bot.send_message(m.chat.id, user_ui.welcome_text(m.from_user), reply_markup=user_ui.main_menu_kb(uid))


@bot.message_handler(commands=["panel", "admin"], chat_types=["private"])
def cmd_panel(m):
    uid = m.from_user.id
    db.upsert_user(m.from_user)
    if not is_staff(uid):
        bot.send_message(m.chat.id, "⛔ این دستور فقط برای ادمین‌هاست.")
        return
    db.clear_state(uid)
    bot.send_message(m.chat.id, admin_ui.panel_text(uid), reply_markup=admin_ui.panel_kb(uid))


@bot.message_handler(commands=["promo"], chat_types=["private"])
def cmd_promo(m):
    if is_owner(m.from_user.id):
        bot.send_message(m.chat.id, "📢 کدام بخش را تبلیغ کنیم؟", reply_markup=lib_promo.picker())


@bot.message_handler(commands=["id"], chat_types=["private"])
def cmd_id(m):
    bot.send_message(m.chat.id, f"🆔 آیدی عددی تو: <code>{m.from_user.id}</code>")


@bot.message_handler(commands=["cancel"], chat_types=["private"])
def cmd_cancel(m):
    db.clear_state(m.from_user.id)
    bot.send_message(m.chat.id, "✅ لغو شد.", reply_markup=types.ReplyKeyboardRemove())


@bot.message_handler(commands=["help"], chat_types=["private"])
def cmd_help(m):
    if is_staff(m.from_user.id):
        t, kb = admin_ui.guide.index_view(is_owner(m.from_user.id))
        bot.send_message(m.chat.id, t, reply_markup=kb)
    else:
        if not user_ui.gate(m.from_user.id, m.chat.id):
            return
        bot.send_message(m.chat.id, user_ui.help_text(), reply_markup=user_ui.help_kb())


# ------------------------------------------------------------------ دستورهای گروه بک‌آپ (فقط مالک)
@bot.message_handler(commands=["setbackup"], chat_types=["group", "supergroup"])
def cmd_setbackup(m):
    if not is_owner(m.from_user.id):
        return
    ok_, err = admin_ui.set_backup_group(m.chat.id)
    if ok_:
        bot.reply_to(m, f"✅ این گروه به‌عنوان <b>گروه بک‌آپ</b> تنظیم شد (<code>{m.chat.id}</code>).\n"
                        "اولین بک‌آپ همین الان ارسال و پین می‌شود. زمان‌بندی را از پنل ← 💾 بک‌آپ و بازیابی عوض کن.")
    else:
        bot.reply_to(m, f"❌ {err}")


@bot.message_handler(commands=["unsetbackup"], chat_types=["group", "supergroup"])
def cmd_unsetbackup(m):
    if is_owner(m.from_user.id):
        db.put("backup_chat_id", "")
        bot.reply_to(m, "✅ گروه بک‌آپ حذف شد. از این به بعد بک‌آپ خودکار "
                        "در پیوی مالک ارسال و پین می‌شود.")


@bot.message_handler(commands=["backupnow"], chat_types=["group", "supergroup", "private"])
def cmd_backupnow(m):
    if is_owner(m.from_user.id):
        import threading
        threading.Thread(target=backup.send_to_group, daemon=True).start()
        bot.reply_to(m, "⏳ بک‌آپ در حال ارسال است.")


# ------------------------------------------------------------------ کال‌بک‌ها
@bot.callback_query_handler(func=lambda c: True)
def on_callback(call):
    try:
        if call.data == "noop":
            bot.answer_callback_query(call.id)
            return
        if call.message is None:
            bot.answer_callback_query(call.id)
            return
        db.upsert_user(call.from_user)
        if (call.data or "").startswith("ad:"):
            if is_owner(call.from_user.id):
                lib_promo.handle_callback(call)
            else:
                bot.answer_callback_query(call.id, "⛔ دسترسی نداری.")
            return
        if not (user_ui.handle_callback(call) or admin_ui.handle_callback(call)):
            bot.answer_callback_query(call.id)
    except Exception as e:
        if "query is too old" in str(e) or "query ID is invalid" in str(e):
            # فقط جواب‌دادن به callback منقضی شده؛ خودِ کار انجام شده و نباید «خطا» نشان داده شود
            log.warning("callback answer expired: %s", e)
            return
        log.exception("callback error: %s", e)
        try:
            bot.answer_callback_query(call.id, "⚠️ خطایی رخ داد؛ دوباره تلاش کن.", show_alert=True)
        except Exception:
            pass
        if is_staff(call.from_user.id):
            try:
                bot.send_message(call.message.chat.id, f"⚠️ خطا: <code>{esc(redact(e))}</code>")
            except Exception:
                pass


# ------------------------------------------------------------------ پیام‌ها
ALL_TYPES = ["text", "document", "video", "audio", "photo", "voice", "animation", "video_note", "sticker", "contact", "users_shared"]


@bot.message_handler(content_types=ALL_TYPES, chat_types=["private"])
def on_message(m):
    try:
        uid = m.from_user.id
        db.upsert_user(m.from_user)
        st = db.get_state(uid)
        if st:
            if st["state"] == "search":
                if m.content_type == "text" and user_ui.gate(uid, m.chat.id):
                    user_ui.handle_search_text(m)
                return
            if is_staff(uid) and admin_ui.handle_state_message(m, st):
                return
        if m.content_type == "text":
            if user_ui.gate(uid, m.chat.id):
                bot.send_message(m.chat.id, user_ui.welcome_text(m.from_user), reply_markup=user_ui.main_menu_kb(uid))
    except Exception as e:
        log.exception("message error: %s", e)
        if is_staff(m.from_user.id):
            try:
                bot.send_message(m.chat.id, f"⚠️ خطا: <code>{esc(redact(e))}</code>")
            except Exception:
                pass


def _expiry_watchdog():
    """مثل ربات مطالعه: وقتی اشتراک تمام شد ربات خودش خاموش می‌شود (نگهبان ربات‌ساز هم متوقفش می‌کند)."""
    import os
    while True:
        try:
            if _expired():
                log.warning("اشتراک این ربات تمام شده؛ خاموش می‌شود.")
                for o in OWNER_IDS:
                    try:
                        bot.send_message(o, "⛔ اشتراک ربات تمام شد و ربات خاموش شد. برای تمدید از ربات اصلی (/mybot) اقدام کن.")
                    except Exception:
                        pass
                time.sleep(2)
                os._exit(0)
        except Exception as e:
            log.error("expiry watchdog: %s", e)
        time.sleep(60)


# ------------------------------------------------------------------ منوی ☰
USER_MENU = [("start", "🏠 منوی اصلی"), ("help", "❓ راهنما"), ("id", "🆔 آیدی عددی من"), ("cancel", "لغو عملیات")]
PANEL_MENU = [("panel", "🛠 پنل مدیریت")]
OWNER_MENU = [("backupnow", "💾 بک‌آپ فوری"), ("promo", "📢 پیام تبلیغاتی")]


def menu_commands_for(uid):
    if is_owner(uid):
        return PANEL_MENU + USER_MENU + OWNER_MENU
    return (PANEL_MENU if is_staff(uid) else []) + USER_MENU


def run():
    import threading
    import admin_alert
    import child_menu
    admin_alert.install(bot, OWNER_IDS)
    child_menu.install(bot, USER_MENU, menu_commands_for, OWNER_IDS)
    threading.Thread(target=_expiry_watchdog, daemon=True).start()
    if not OWNER_IDS:
        log.warning("ADMIN_IDS تنظیم نشده؛ هیچ مالکی وجود ندارد!")
    try:
        me = bot.get_me()
        log.info("کتابخانه اپلودی هوشمند @%s شروع شد", me.username)
    except Exception as e:
        log.warning("get_me failed: %s", e)
    # اگر get_me خطا بدهد هم باید وب‌هوک پاک شود؛ وگرنه polling برای همیشه خطای 409 می‌دهد
    for _try in range(3):
        try:
            bot.delete_webhook(drop_pending_updates=False)
            break
        except Exception as e:
            log.warning("delete_webhook failed (%s/3): %s", _try + 1, e)
            time.sleep(2)
    try:
        backup.startup_restore()          # اگر دیتابیس خالی باشد، از آخرین پین گروه بک‌آپ بازیابی می‌کند
    except Exception as e:
        log.error("startup restore error: %s", e)
    backup.start_scheduler()
    start_cleaner()
    while True:
        try:
            bot.infinity_polling(timeout=60, long_polling_timeout=60, skip_pending=False)
        except Exception as e:
            log.error("polling crashed: %s", e)
            time.sleep(5)


if __name__ == "__main__":
    run()
