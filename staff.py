# -*- coding: utf-8 -*-
"""ادمین‌های ربات با دسترسی بخش‌به‌بخش (مدیریت فقط با مالک = ADMIN_IDS).

پیش‌فرض «ممنوع» است: is_admin برای ادمین کمکی فقط وقتی True می‌شود که آپدیتِ در حال
پردازش متعلق به بخشی باشد که به او داده شده. مسیری که اینجا دسته‌بندی نشده
(ریست، بازیابی، دستورهای بک‌آپ گروهی، یادآور پیامکی و ...) فقط برای مالک باز است.
"""
import json
import threading

from telebot import types

import bot_core as core

KEY = "staff_admins"
ANY = "*"          # صفحه‌های بی‌خطر پنل؛ هر ادمین
CANCEL = "❌ انصراف"

# کلید: (عنوان، فقط ربات مادر)
SECTIONS = {
    "users": ("👥 کاربران", False),
    "bans": ("⛔ محرومیت‌ها", False),
    "stats": ("📊 آمار", False),
    "broadcast": ("📣 پیام همگانی", False),
    "settings": ("⚙️ تنظیمات ربات", False),
    "backup": ("💾 خروجی و بک‌آپ", False),
    "membership": ("💎 عضویت", False),
    "groups": ("🏫 گروه‌ها", False),
    "factory": ("🤖 فروش ربات", True),
    "wallet": ("💰 کیف پول و سکه", True),
    "medals": ("🏅 مدال‌ها", True),
    "gifts": ("🎁 هدیه‌ها", True),
    "exam": ("📝 مرکز آزمون", True),
    "sellers": ("🛡 فروشنده‌ها", True),
}

_BUTTONS = {
    "groups": ("scold_tone",),
    ANY: ("guide", "commands", "home", "back"),
    "users": ("menu_users", "users_list", "add_allowed", "remove_allowed", "search_user",
              "delete_user", "badge_user", "edit_user_report"),
    "bans": ("menu_bans", "view_banned", "unban_user", "unban_all", "toggle_autoban",
             "set_ban_days", "set_ban_after"),
    "stats": ("global_stats",),
    "broadcast": ("broadcast", "promo"),
    "settings": ("menu_settings", "set_channel", "remove_channel", "set_report_window",
                 "set_backup_interval", "button_visibility", "menu_button",
                 "smart_chat"),
    "backup": ("menu_backup", "export_excel", "backup_tests"),
    "membership": ("membership", "new_members"),
    "factory": ("bot_manage", "bot_settings"),
    "wallet": ("wallet_admin",),
    "medals": ("medals_admin",),
    "gifts": ("gifts_admin",),
    "exam": ("exam_qbank",),
    "sellers": ("sellers",),
}

_COMMANDS = {
    ANY: ("admin", "commands", "start", "help", "cancel"),
    "broadcast": ("promo",),
    "stats": ("misses",),
    "settings": ("sitetest",),
    "groups": ("addgroup", "setreportgroup", "removegroup", "unsetreportgroup", "groups",
               "refreshgroups", "reportnow", "tagall", "tag", "tone"),
    "exam": ("examadmin", "qedit"),
    "sellers": ("sellers",),
}

_CALLBACKS = {
    "groups": ("tone",),
    "settings": ("bv", "smart"),
    ANY: ("back_to_admin", "noop", "nl"),
    "users": ("uc", "udel", "bg", "nk", "utone"),
    "bans": ("ub", "bu", "unbanallask", "unbanall", "unban", "bdur", "bpage", "ubstage", "ubsend"),
    "broadcast": ("cast", "promo"),
    "membership": ("acc", "mb"),
    "factory": ("bo", "bs", "bc"),
    "wallet": ("wa", "wt", "cx"),
    "medals": ("ma", "md"),
    "gifts": ("gf",),
    "exam": ("xa", "qe", "qb", "jx"),
    "sellers": ("kv",),
}

# ترتیب مهم است: پیشوند خاص‌تر اول
_STATES = (
    ("admin_unban_search", "bans"), ("admin_", "users"), ("allow_", "users"),
    ("ban_", "bans"), ("broadcast", "broadcast"), ("backup_interval", "settings"),
    ("report_window", "settings"), ("channel_cfg", "settings"), ("mb_", "membership"),
    ("mybotadm_", "factory"), ("wallet_adm_", "wallet"), ("coins_input", "wallet"),
    ("medal_adm_", "medals"), ("gift_adm_", "gifts"), ("kycadm_", "sellers"),
    ("exam_", "exam"),
)

_ctx = threading.local()


# ------------------------------------------------------------------ ذخیره‌سازی
def all_admins() -> dict:
    try:
        raw = json.loads(core.get_setting(KEY, "{}") or "{}")
        return {int(k): {"perms": [p for p in v.get("perms", []) if p in SECTIONS],
                         "name": str(v.get("name", ""))[:40]} for k, v in raw.items()}
    except Exception as e:
        print(f"[staff] داده‌ی ادمین‌ها خوانده نشد: {e!r}")
        return {}


def _save(data: dict):
    core.set_setting(KEY, json.dumps({str(k): v for k, v in data.items()}, ensure_ascii=False))


def perms_of(uid) -> set:
    return set(all_admins().get(uid, {}).get("perms", []))


def is_owner(uid) -> bool:
    return uid in core.ADMIN_IDS


def is_staff(uid) -> bool:
    """«این شخص جزو تیم است؟» (دسترسی آزاد، محافظت از حذف/محرومیت). مجوز انجام کار نمی‌دهد."""
    return is_owner(uid) or uid in all_admins()


def allowed_now(uid) -> bool:
    """برای is_admin: آیا آپدیتِ جاری در محدوده‌ی دسترسی این ادمین کمکی است؟"""
    if getattr(_ctx, "uid", None) != uid:
        return False
    if _ctx.section == ANY:
        return uid in all_admins()
    return _ctx.section in perms_of(uid)


def current_perms():
    """دسترسی‌های ادمین کمکیِ جاری؛ None یعنی مالک یا بیرون از پردازش پیام (بدون فیلتر)."""
    uid = getattr(_ctx, "uid", None)
    if uid is None or is_owner(uid):
        return None
    return perms_of(uid)


def recipients(section: str) -> list:
    """مالک‌ها + ادمین‌هایی که این بخش را دارند (برای اعلان درخواست‌های منتظر تأیید)."""
    extra = [u for u, v in all_admins().items() if section in v["perms"] and u not in core.ADMIN_IDS]
    return list(core.ADMIN_IDS) + extra


# ------------------------------------------------------------------ تشخیص بخش
def _find(table: dict, value: str):
    return next((s for s, items in table.items() if value in items), None)


def section_of(obj):
    """بخشِ مربوط به یک پیام یا دکمه‌ی شیشه‌ای؛ None یعنی فقط مالک."""
    data = getattr(obj, "data", None)
    if isinstance(data, str):
        return _find(_CALLBACKS, data.split(":")[0])

    text = (getattr(obj, "text", None) or "").strip()
    if text.startswith("/"):
        return _find(_COMMANDS, text.split()[0].split("@")[0][1:].lower())
    if text:
        norm = core.normalize_text(text)
        if norm == core.normalize_text(core.MENU_BUTTONS["admin_panel"]):
            return ANY
        if norm == core.normalize_text("تنظیم دکتر ناسا"):
            return "quiz"
        for key, label in core.ADMIN_BUTTONS.items():
            if norm == core.normalize_text(label):
                return _find(_BUTTONS, key)

    st = core.get_state(obj.from_user.id)
    state = (st or {}).get("state") or ""
    return next((s for prefix, s in _STATES if state.startswith(prefix)), None)


def install(bot):
    """هر کار ربات را داخل «زمینه‌ی دسترسی» همان آپدیت اجرا می‌کند."""
    original = bot._exec_task

    def exec_task(task, *args, **kwargs):
        def scoped(*a, **kw):
            previous = (getattr(_ctx, "uid", None), getattr(_ctx, "section", None))
            _ctx.uid = _ctx.section = None
            try:
                obj = next((x for x in a if getattr(x, "from_user", None) is not None), None)
                if obj is not None and not is_owner(obj.from_user.id) and obj.from_user.id in all_admins():
                    section = section_of(obj)
                    _ctx.uid, _ctx.section = obj.from_user.id, section
            except Exception as e:           # خطا = بدون دسترسی
                print(f"[staff] context: {e!r}")
                _ctx.uid = _ctx.section = None
            try:
                return task(*a, **kw)
            finally:
                _ctx.uid, _ctx.section = previous

        return original(scoped, *args, **kwargs)

    bot._exec_task = exec_task


# ------------------------------------------------------------------ پنل مالک
def _visible_sections() -> list:
    return [(k, t) for k, (t, mother) in SECTIONS.items() if not (mother and core.IS_CHILD_BOT)]


def _label(uid, info) -> str:
    return info.get("name") or str(uid)


def list_view():
    admins = all_admins()
    kb = types.InlineKeyboardMarkup(row_width=1)
    for uid, info in admins.items():
        kb.add(types.InlineKeyboardButton(f"🛡 {_label(uid, info)} — {len(info['perms'])} بخش",
                                          callback_data=f"adm:e:{uid}"))
    kb.add(types.InlineKeyboardButton("➕ افزودن ادمین", callback_data="adm:add"))
    text = "👮 <b>ادمین‌های ربات</b>\n\n" + (
        "برای تغییر دسترسی یا حذف، روی ادمین بزن." if admins else "هنوز ادمینی اضافه نشده.")
    return text, kb


def edit_view(target):
    info = all_admins().get(target)
    if info is None:
        return list_view()
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.add(*[types.InlineKeyboardButton(f"{'✅' if k in info['perms'] else '⬜️'} {t}",
                                        callback_data=f"adm:t:{target}:{k}")
             for k, t in _visible_sections()])
    kb.row(types.InlineKeyboardButton("✅ همه", callback_data=f"adm:all:{target}"),
           types.InlineKeyboardButton("⬜️ هیچ‌کدام", callback_data=f"adm:none:{target}"))
    kb.row(types.InlineKeyboardButton("🗑 حذف ادمین", callback_data=f"adm:del:{target}"))
    kb.row(types.InlineKeyboardButton("🔙 لیست ادمین‌ها", callback_data="adm:list"))
    name = core.html.escape(_label(target, info), quote=False)
    return (f"👤 <b>{name}</b>\n🆔 <code>{target}</code>\n\n"
            "بخش‌های مجاز را تیک بزن؛ تغییرها همان لحظه ذخیره می‌شوند.", kb)


def _notify(bot, target, text, **kwargs):
    try:
        bot.send_message(target, text, **kwargs)
    except Exception:          # هنوز ربات را استارت نکرده
        pass


def _picked(message):
    """(آیدی، نام، متن خطا)"""
    shared = getattr(message, "users_shared", None)
    if shared:
        users = getattr(shared, "users", None)
        if users:
            return users[0].user_id, getattr(users[0], "first_name", "") or "", None
        return shared.user_ids[0], "", None
    contact = getattr(message, "contact", None)
    if contact:
        if contact.user_id:
            return contact.user_id, contact.first_name or "", None
        return None, "", "این مخاطب حساب تلگرام ندارد."
    origin = getattr(message, "forward_origin", None)
    user = getattr(message, "forward_from", None) or getattr(origin, "sender_user", None)
    if user:
        if user.is_bot:
            return None, "", "ربات را نمی‌شود ادمین کرد."
        return user.id, user.first_name or "", None
    if origin or getattr(message, "forward_date", None):
        return None, "", "این کاربر آیدی‌اش را در فوروارد مخفی کرده؛ از دکمه‌ی انتخاب استفاده کن."
    value = (message.text or "").strip().lstrip("@")
    value = value.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"))
    if value.isdecimal() and int(value) > 0:
        return int(value), "", None
    if value:
        row = core.db_exec("SELECT user_id FROM users WHERE lower(username)=lower(?)", (value,), fetchone=True)
        if row:
            return row["user_id"], "", None
    return None, "", "پیدا نشد. یوزرنیم فقط برای کسی کار می‌کند که قبلاً ربات را استارت کرده."


def register(bot):
    install(bot)

    def private_owner(m):
        return m.chat.type == "private" and is_owner(m.from_user.id)

    def picking(m):
        if not private_owner(m):
            return False
        st = core.get_state(m.from_user.id)
        if not st or st["state"] != "staff_add":
            return False
        t = (m.text or "").strip()
        if t.startswith("/") or t in core.ADMIN_BUTTONS.values():
            core.clear_state(m.from_user.id)
            return False
        return True

    def show_list(message):
        core.clear_state(message.from_user.id)
        text, kb = list_view()
        bot.send_message(message.chat.id, text, reply_markup=kb)

    bot.message_handler(commands=["admins"], func=private_owner)(show_list)
    bot.message_handler(func=lambda m: private_owner(m) and m.text == core.ADMIN_BUTTONS["staff"])(show_list)

    @bot.message_handler(content_types=["text", "contact", "users_shared", "photo"], func=picking)
    def on_pick(message):
        uid, chat = message.from_user.id, message.chat.id
        if (message.text or "").strip() == CANCEL:
            core.clear_state(uid)
            bot.send_message(chat, "لغو شد.", reply_markup=core.admin_kb())
            return
        target, name, error = _picked(message)
        if target and is_owner(target):
            target, error = None, "مالک از قبل دسترسی کامل دارد."
        if not target:
            bot.send_message(chat, f"❌ {error}")
            return
        admins = all_admins()
        if target not in admins:
            user = core.get_user(target)
            name = name or (user["first_name"] if user else "") or ""
            admins[target] = {"perms": [], "name": name[:40]}
            _save(admins)
            core.clear_state(target)
            core.audit(uid, "staff_add", target)
            core.setup_admin_menu(bot, target)
            _notify(bot, target, "🛡 ادمین ربات شدی.\nمنوی خودت مثل قبل است؛ برای مدیریت، دکمه‌ی "
                                 "«پنل ادمین» را بزن و برای برگشت «بازگشت» را.",
                    reply_markup=core.main_menu_kb(target))
        core.clear_state(uid)
        bot.send_message(chat, "✅ حالا دسترسی‌هایش را تعیین کن.", reply_markup=core.admin_kb())
        text, kb = edit_view(target)
        bot.send_message(chat, text, reply_markup=kb)

    @bot.callback_query_handler(func=lambda c: (c.data or "").startswith("adm:"))
    def on_button(call):
        uid, chat = call.from_user.id, call.message.chat.id
        if not is_owner(uid) or call.message.chat.type != "private":
            return bot.answer_callback_query(call.id, "⛔ فقط مالک ربات", show_alert=True)
        parts = call.data.split(":")
        act, note = parts[1], None
        if act == "add":
            bot.answer_callback_query(call.id)
            core.set_state(uid, "staff_add", {})
            kb = types.ReplyKeyboardMarkup(resize_keyboard=True, one_time_keyboard=True, row_width=1)
            kb.add(types.KeyboardButton("👤 انتخاب از تلگرام", request_users=types.KeyboardButtonRequestUsers(
                1, user_is_bot=False, max_quantity=1)))
            kb.add(types.KeyboardButton(CANCEL))
            bot.send_message(chat, "➕ دکمه‌ی پایین را بزن و کاربر را انتخاب کن؛\n"
                                   "یا آیدی عددی، @یوزرنیم یا پیام فورواردشده‌ی او را بفرست.", reply_markup=kb)
            return
        if act == "list":
            text, kb = list_view()
        else:
            target = int(parts[2])
            admins = all_admins()
            if target not in admins:
                text, kb = list_view()
            elif act == "e":
                text, kb = edit_view(target)
            elif act == "del":
                text = f"⚠️ <code>{target}</code> از ادمین‌ها حذف شود؟"
                kb = types.InlineKeyboardMarkup()
                kb.row(types.InlineKeyboardButton("✅ بله، حذف", callback_data=f"adm:delok:{target}"),
                       types.InlineKeyboardButton("❌ نه", callback_data=f"adm:e:{target}"))
            elif act == "delok":
                del admins[target]
                _save(admins)
                core.clear_state(target)          # مرحله‌ی نیمه‌کاره‌ی ادمینی باقی نماند
                core.audit(uid, "staff_remove", target)
                core.setup_admin_menu(bot, target)
                _notify(bot, target, "دسترسی ادمین تو برداشته شد.", reply_markup=core.main_menu_kb(target))
                text, kb = list_view()
                note = "حذف شد"
            else:
                perms = set(admins[target]["perms"])
                if act == "t" and parts[3] in SECTIONS:
                    perms ^= {parts[3]}
                elif act == "all":
                    perms = {k for k, _ in _visible_sections()}
                elif act == "none":
                    perms = set()
                admins[target]["perms"] = sorted(perms)
                _save(admins)
                core.clear_state(target)
                core.audit(uid, "staff_perms", target, ",".join(sorted(perms)))
                text, kb = edit_view(target)
                note = "ذخیره شد"
        try:
            bot.edit_message_text(text, chat, call.message.message_id, reply_markup=kb)
        except Exception:          # «تغییری نکرده»
            pass
        bot.answer_callback_query(call.id, note)
