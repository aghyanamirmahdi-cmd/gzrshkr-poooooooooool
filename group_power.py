# -*- coding: utf-8 -*-
"""«سرور خاموش» / «سرور روشن»: ساکت کردن ربات در یک گروه یا کانال.

وقتی خاموش است به هیچ پیام و دستوری در همان گروه جواب نمی‌دهد (پیام‌های زمان‌بندی‌شده مثل
گزارش‌کار و سرزنش شبانه سر جایشان هستند). وضعیت در جدول settings می‌ماند و با بک‌آپ برمی‌گردد.
"""
import admin_nlu as nlu
import bot_core as core
import smart_chat
import staff

GROUPS = ("group", "supergroup")
_bot_id = None

ALL_TYPES = ["text", "photo", "video", "document", "audio", "voice", "video_note", "animation", "sticker",
             "contact", "location", "venue", "poll", "dice", "new_chat_members", "left_chat_member"]


def is_off(chat_id: int) -> bool:
    return core.get_setting(f"muted_chat:{chat_id}", "0") == "1"


def set_off(chat_id: int, off: bool):
    core.set_setting(f"muted_chat:{chat_id}", "1" if off else "0")


def may_switch(uid: int) -> bool:
    return staff.is_owner(uid) or "groups" in staff.perms_of(uid)


def _command(bot, message):
    """'off'/'on' اگر این پیام دستور خاموش/روشن از ادمین مجاز است."""
    global _bot_id
    text, user = message.text or "", message.from_user
    if not text or text.startswith("/") or not user or getattr(message, "forward_date", None) or not may_switch(user.id):
        return None
    cmd = nlu.power(text, addressed=False)
    if cmd:
        return cmd
    if not nlu.power(text, addressed=True):
        return None
    reply = getattr(message, "reply_to_message", None)
    if not (reply and reply.from_user) and "@" not in text:
        return None
    if _bot_id is None:
        me = bot.get_me()
        _bot_id = (me.id, (me.username or "").lower())
    mine = bool(reply and reply.from_user and reply.from_user.id == _bot_id[0])
    mentioned = bool(_bot_id[1]) and f"@{_bot_id[1]}" in text.lower()
    return nlu.power(text, addressed=True) if mine or mentioned else None


def _takes(bot, message) -> bool:
    try:
        if message.chat.type not in GROUPS:
            return False
        return is_off(message.chat.id) or _command(bot, message) is not None
    except Exception as e:
        print(f"[power] {e!r}")
        return False


def _handle(bot, message):
    try:
        chat = message.chat.id
        kind = getattr(message, "content_type", "text")
        # عضویت گروه حتی در حالت خاموش به‌روز می‌ماند؛ فقط چیزی گفته نمی‌شود
        if kind == "new_chat_members":
            for u in message.new_chat_members:
                if not u.is_bot:
                    core.track_study_member(chat, u)
            return
        if kind == "left_chat_member":
            if not message.left_chat_member.is_bot:
                core.remove_study_member(chat, message.left_chat_member.id)
            return
        if message.from_user:
            core.track_study_member(chat, message.from_user)
        cmd = _command(bot, message)
        if cmd == "off" and not is_off(chat):
            set_off(chat, True)
            core.audit(message.from_user.id, "group_off", None, str(chat))
            bot.reply_to(message, "🔇 باشه، این‌جا خاموش شدم. با «سرور روشن» برمی‌گردم.")
        elif cmd == "on":
            was = is_off(chat)
            set_off(chat, False)
            if was:
                core.audit(message.from_user.id, "group_on", None, str(chat))
            bot.reply_to(message, "🔊 روشنم، در خدمتم." if was else "من روشنم 👌")
        elif not cmd and smart_chat.crisis_reply(message.text):      # خطر جانی: همیشه جواب می‌دهیم
            bot.reply_to(message, smart_chat.CRISIS_TEXT)
    except Exception as e:
        print(f"[power] {e!r}")


def register(bot):
    """باید قبل از همه‌ی هندلرهای گروه ثبت شود."""
    @bot.message_handler(func=lambda m: _takes(bot, m), content_types=ALL_TYPES)
    def on_power(message):
        _handle(bot, message)
