# -*- coding: utf-8 -*-
"""منوی ☰ (فهرست دستورها کنار کادر پیام) برای ربات‌های فرزندِ فروشگاهی و آپلودی.

ربات مطالعه منوی خودش را در bot_core دارد.
"""
import logging
import threading

from telebot import types

log = logging.getLogger("child_menu")


def install(bot, default_cmds, commands_for, owner_ids=()):
    """default_cmds: منوی همه؛ commands_for(uid): منوی متناسب با دسترسی همان کاربر.

    منوی هر کاربر با پیامِ بعدی‌اش تازه می‌شود (مثلاً وقتی ادمین اضافه یا حذف شده)،
    و فقط وقتی فهرست عوض شده باشد به تلگرام درخواست می‌رود.
    """
    cache = {}
    lock = threading.Lock()

    def _commands(cmds):
        return [types.BotCommand(c, d) for c, d in cmds]

    def refresh(uid):
        try:
            cmds = tuple(commands_for(uid))
            with lock:
                if cache.get(uid) == cmds:
                    return
                cache[uid] = cmds
            bot.set_my_commands(_commands(cmds), scope=types.BotCommandScopeChat(uid))
            bot.set_chat_menu_button(chat_id=uid, menu_button=types.MenuButtonCommands(type="commands"))
        except Exception as e:
            with lock:
                cache.pop(uid, None)          # دفعه‌ی بعد دوباره تلاش شود
            log.warning("menu %s: %r", uid, e)

    def setup():
        try:
            bot.set_my_commands(_commands(default_cmds), scope=types.BotCommandScopeAllPrivateChats())
            bot.set_chat_menu_button(menu_button=types.MenuButtonCommands(type="commands"))
        except Exception as e:
            log.warning("default menu: %r", e)
        for uid in list(owner_ids):
            refresh(uid)

    def on_messages(messages):
        for m in messages:
            if getattr(m.chat, "type", "") == "private" and m.from_user:
                threading.Thread(target=refresh, args=(m.from_user.id,), daemon=True).start()

    bot.set_update_listener(on_messages)
    threading.Thread(target=setup, daemon=True).start()
    return refresh
