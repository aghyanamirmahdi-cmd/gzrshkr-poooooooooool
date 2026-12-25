# -*- coding: utf-8 -*-
"""
نمایش/مخفی‌کردن دکمه‌های کاربر از پنل ادمین (⚙️ تنظیمات ربات ← 👁 نمایش/مخفی دکمه‌ها).

دکمه‌ی مخفی از کیبورد کاربران عادی حذف می‌شود و متن دکمه (از کیبورد قدیمی)، دستور و لینک
معادلش هم کار نمی‌کند. ادمین‌ها همه‌چیز را مثل قبل می‌بینند.
"""
import json

from telebot import types

import bot_core as core
import promo

KEY = "hidden_buttons"
OFF_TEXT = "⛔ این بخش فعلاً غیرفعال است."

# کلید دکمه -> (نام جدول عنوان‌ها در bot_core، دستورهای معادل، فقط ربات مادر)
BUTTONS = {
    "report_today": ("MENU_BUTTONS", ("report",), False),
    "add_test": ("MENU_BUTTONS", (), False),
    "my_stats": ("MENU_BUTTONS", ("stats",), False),
    "prev_reports": ("MENU_BUTTONS", ("reports",), False),
    "streak": ("MENU_BUTTONS", ("streak",), False),
    "leaderboard": ("MENU_BUTTONS", ("leaderboard",), False),
    "exam_center": ("MENU_BUTTONS", ("exam",), True),
    "league": ("MENU_BUTTONS", ("league",), True),
    "medals": ("MENU_BUTTONS", ("medals", "mymedals"), True),
    "wallet": ("MENU_BUTTONS", ("wallet",), True),
    "make_bot": ("MENU_BUTTONS", ("mybot",), True),
    "settings": ("MENU_BUTTONS", (), False),
    "help": ("MENU_BUTTONS", ("help",), False),
    "set_reminder": ("SETTINGS_BUTTONS", (), False),
    "toggle_reminder": ("SETTINGS_BUTTONS", (), False),
    "set_group": ("SETTINGS_BUTTONS", (), False),
    "set_goal": ("SETTINGS_BUTTONS", ("goals",), False),
    "profile": ("SETTINGS_BUTTONS", (), False),
    "toggle_id": ("SETTINGS_BUTTONS", (), False),
    "nickname": ("SETTINGS_BUTTONS", (), False),
    "homework": ("SETTINGS_BUTTONS", (), False),
    "my_tone": ("SETTINGS_BUTTONS", ("mytone",), False),
}


def _label(key: str) -> str:
    return getattr(core, BUTTONS[key][0])[key]


def _available() -> list:
    return [k for k, (_, _, mother) in BUTTONS.items() if not (mother and core.IS_CHILD_BOT)]


def hidden() -> set:
    try:
        return set(json.loads(core.get_setting(KEY, "[]") or "[]")) & set(BUTTONS)
    except Exception as e:
        print(f"[buttons] {e!r}")
        return set()


def _save(keys: set):
    core.set_setting(KEY, json.dumps(sorted(keys)))


def hidden_commands() -> set:
    return {c for k in hidden() for c in BUTTONS[k][1]}


def filter_kb(kb, user_id=None):
    """دکمه‌های مخفی را از کیبورد برمی‌دارد؛ برای اعضای تیم مدیریت دست نمی‌زند."""
    off = hidden()
    if not off or (user_id is not None and core.is_staff(user_id)):
        return kb
    labels = {_label(k) for k in off}
    rows = ([b for b in row if b["text"] not in labels] for row in kb.keyboard)
    kb.keyboard = [r for r in rows if r]
    return kb


def is_blocked(message) -> bool:
    try:
        if message.chat.type != "private" or not message.from_user:
            return False
        off = hidden()
        if not off or core.is_staff(message.from_user.id):
            return False
        text = core.normalize_text(message.text or "")
        if text.startswith("/"):
            command = text.split()[0].split("@")[0][1:].lower()
            if command == "start":      # لینک مستقیم خرید ربات؛ بقیه‌ی لینک‌ها به دستور/دکمه تبدیل و همین‌جا بررسی می‌شوند
                key = promo.parse_payload(message.text, core.IS_CHILD_BOT) or ""
                return key.startswith("bot_") and "make_bot" in off
            return command in {c for k in off for c in BUTTONS[k][1]}
        if text in {core.normalize_text(_label(k)) for k in off}:
            return True
        # دکمه‌های تاریخ (از کیبورد قدیمی) هم بخشی از «ثبت گزارش» هستند
        if "report_today" in off and core.report_date_from_text(text) is not None:
            state = (core.get_state(message.from_user.id) or {}).get("state") or ""
            return state != "hw_date"
    except Exception as e:
        print(f"[buttons] {e!r}")
    return False


def panel_view():
    off = hidden()
    kb = types.InlineKeyboardMarkup(row_width=1)
    for key in _available():
        where = " (تنظیمات)" if BUTTONS[key][0] == "SETTINGS_BUTTONS" else ""
        kb.add(types.InlineKeyboardButton(f"{'🙈 مخفی' if key in off else '✅ نمایان'} | {_label(key)}{where}",
                                          callback_data=f"bv:t:{key}"))
    kb.add(types.InlineKeyboardButton("✅ نمایش همه", callback_data="bv:all"))
    text = ("👁 <b>نمایش/مخفی دکمه‌ها</b>\n\n"
            "روی هر دکمه بزن تا برای کاربران مخفی یا نمایان شود. تغییر همان لحظه ذخیره می‌شود.\n"
            "ادمین‌ها همیشه همه‌ی دکمه‌ها را می‌بینند.")
    return text, kb


def register(bot):
    """باید قبل از هندلرهای بخش‌ها ثبت شود (اولین هندلر منطبق اجرا می‌شود)."""
    @bot.message_handler(func=is_blocked, content_types=["text"])
    def on_hidden(message):
        uid = message.from_user.id
        allowed = core.is_allowed(uid)
        bot.send_message(message.chat.id, OFF_TEXT,
                         reply_markup=core.main_menu_kb(uid) if allowed else None)

    @bot.message_handler(func=lambda m: getattr(m, "text", None) == core.ADMIN_BUTTONS["button_visibility"]
                         and m.chat.type == "private" and core.is_admin(m.from_user.id), content_types=["text"])
    def on_panel(message):
        text, kb = panel_view()
        bot.send_message(message.chat.id, text, parse_mode="HTML", reply_markup=kb)

    @bot.callback_query_handler(func=lambda c: (c.data or "").startswith("bv:"))
    def on_toggle(call):
        if not core.is_admin(call.from_user.id):
            bot.answer_callback_query(call.id, "⛔ دسترسی نداری.", show_alert=True)
            return
        _, action, *rest = call.data.split(":")
        off = hidden()
        if action == "t" and rest and rest[0] in BUTTONS:
            off ^= {rest[0]}
            note = "🙈 مخفی شد" if rest[0] in off else "✅ نمایان شد"
        elif action == "all":
            off, note = set(), "✅ همه نمایان شدند"
        else:
            bot.answer_callback_query(call.id)
            return
        _save(off)
        core.audit(call.from_user.id, "button_visibility", None, ",".join(sorted(off)))
        text, kb = panel_view()
        try:
            bot.edit_message_text(text, call.message.chat.id, call.message.message_id,
                                  parse_mode="HTML", reply_markup=kb)
        except Exception:          # پیام عوض نشده یا قدیمی است
            pass
        bot.answer_callback_query(call.id, note)
