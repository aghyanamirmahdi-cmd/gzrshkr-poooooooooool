# -*- coding: utf-8 -*-
"""مدیریت ادمین‌ها: انتخاب کاربر، تعیین دسترسی چندتایی، حذف با تأیید."""

from telebot import types

from . import db
from .core import bot, esc, fa, en, clip, paginate, nav_row, show, OWNER_IDS, is_num

B = types.InlineKeyboardButton
ACTIONS = {"ad", "ada", "ae", "ab", "at", "adx", "adxc"}
CANCEL = "❌ انصراف"


def _name(uid) -> str:
    u = db.q("SELECT first_name, username FROM users WHERE user_id=?", (uid,), one=True)
    if not u:
        return str(uid)
    return u["first_name"] or (("@" + u["username"]) if u["username"] else str(uid))


def _access(uid) -> str:
    sc = db.admin_scopes(uid)
    if not sc:
        return "بدون دسترسی (هنوز ادمین نیست)"
    if 0 in sc:
        return "همه‌ی پوشه‌ها"
    return "، ".join(db.path_title(i) for i in sc if db.node(i)) or "—"


def admins_view():
    rows = db.list_admins()
    text = ("👥 <b>ادمین‌ها</b>\n\n👑 مالک: " + "، ".join(f"<code>{o}</code>" for o in sorted(OWNER_IDS)) +
            "\n\n" + ("برای دیدن یا تغییر دسترسی، روی ادمین بزن." if rows else "هنوز ادمین دیگری اضافه نشده.") +
            "\nادمین‌ها فقط محتوا را مدیریت می‌کنند.")
    kb = types.InlineKeyboardMarkup(row_width=1)
    for r in rows:
        uid = r["user_id"]
        kb.add(B(f"🛡 {clip(_name(uid), 20)} — {clip(_access(uid), 24)}", callback_data=f"a:ae:{uid}"))
    kb.add(B("➕ افزودن ادمین", callback_data="a:ada"))
    kb.add(B("🔙 پنل", callback_data="a:home"))
    return text, kb


def editor_view(target):
    sc = db.admin_scopes(target)
    text = (f"👤 <b>{esc(_name(target))}</b>\n🆔 <code>{target}</code>\n\n"
            f"🔑 دسترسی: <b>{esc(clip(_access(target), 600))}</b>\n\n"
            "تغییرها همان لحظه ذخیره می‌شوند.")
    kb = types.InlineKeyboardMarkup(row_width=1)
    kb.add(B(f"{'✅' if 0 in sc else '⬜️'} همه‌ی پوشه‌ها", callback_data=f"a:at:{target}:0:0:0"))
    kb.add(B("📁 انتخاب پوشه‌های خاص", callback_data=f"a:ab:{target}:0:0"))
    if sc:
        kb.add(B("🗑 حذف ادمین", callback_data=f"a:adx:{target}"))
    kb.add(B("🔙 لیست ادمین‌ها", callback_data="a:ad"))
    return text, kb


def browse_view(target, parent=0, page=0):
    if parent and not db.node(parent):
        parent = 0
    sc = set(db.admin_scopes(target))
    inherited = bool(sc & ({0} | set(db.path_ids(parent))))
    chunk, page, total = paginate(db.children(parent, only_active=False), page, 8)
    kb = types.InlineKeyboardMarkup()
    for n in chunk:
        nid = n["id"]
        mark = "☑️" if inherited else ("✅" if nid in sc else "⬜️")
        row = [B(f"{mark} {clip(n['title'], 30)}", callback_data=f"a:at:{target}:{nid}:{parent}:{page}")]
        if db.children(nid, only_active=False):
            row.append(B("📂 داخل", callback_data=f"a:ab:{target}:{nid}:0"))
        kb.row(*row)
    nr = nav_row(page, total, lambda p: f"a:ab:{target}:{parent}:{p}")
    if nr:
        kb.row(*nr)
    if parent:
        kb.row(B("🔙 بالاتر", callback_data=f"a:ab:{target}:{db.node(parent)['parent_id']}:0"))
    kb.row(B("✔️ تمام", callback_data=f"a:ae:{target}"))
    text = (f"📁 <b>پوشه‌های {esc(_name(target))}</b>\n📍 {esc(db.path_title(parent))}\n\n"
            "هر چند پوشه که می‌خواهی تیک بزن؛ زیرپوشه‌ها هم شامل می‌شوند.\n"
            "☑️ یعنی از دسترسی بالادستی به ارث رسیده.")
    if not chunk:
        text += "\n\nاینجا پوشه‌ای نیست."
    return text, kb


def toggle(target, nid) -> str:
    """دسترسی را روشن/خاموش می‌کند و پیام کوتاه نتیجه را برمی‌گرداند."""
    sc = set(db.admin_scopes(target))
    if nid in sc:
        db.q("DELETE FROM admins WHERE user_id=? AND node_id=?", (target, nid))
        return "دسترسی برداشته شد" if len(sc) > 1 else "دیگر ادمین نیست"
    if nid and not db.node(nid):
        return "این پوشه دیگر وجود ندارد."
    if nid and sc & ({0} | set(db.path_ids(nid))):
        return "از بالادست دسترسی دارد؛ اول آن تیک را بردار."
    # دسترسی بالاتر، موارد زیرمجموعه را بی‌اثر می‌کند
    for old in sc:
        if not nid or nid in db.path_ids(old):
            db.q("DELETE FROM admins WHERE user_id=? AND node_id=?", (target, old))
    db.add_admin(target, nid)
    if not sc:
        try:
            bot.send_message(target, "🛡 تو ادمین این ربات شدی. برای ورود به پنل /panel را بزن.")
        except Exception:
            pass
    return "دسترسی داده شد"


def ask_user(chat_id, uid):
    db.set_state(uid, "ada", {})
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True, one_time_keyboard=True, row_width=1)
    kb.add(types.KeyboardButton("👤 انتخاب از مخاطبین تلگرام",
                                request_users=types.KeyboardButtonRequestUsers(1, user_is_bot=False, max_quantity=1)))
    kb.add(types.KeyboardButton(CANCEL))
    bot.send_message(chat_id, "➕ <b>افزودن ادمین</b>\n\nدکمه‌ی پایین را بزن و کاربر را انتخاب کن.\n"
                              "یا آیدی عددی، @یوزرنیم یا پیام فوروارد‌شده‌ی او را بفرست.", reply_markup=kb)


def _picked_id(message):
    """(آیدی، متن خطا)"""
    shared = getattr(message, "users_shared", None)
    if shared:
        users = getattr(shared, "users", None)
        if users:
            return users[0].user_id, None
        ids = getattr(shared, "user_ids", None)
        if ids:
            return ids[0], None
    contact = getattr(message, "contact", None)
    if contact:
        return (contact.user_id, None) if contact.user_id else (None, "این مخاطب حساب تلگرام ندارد.")
    origin = getattr(message, "forward_origin", None)
    fu = getattr(message, "forward_from", None) or getattr(origin, "sender_user", None)
    if fu:
        return (None, "ربات را نمی‌شود ادمین کرد.") if fu.is_bot else (fu.id, None)
    if origin or getattr(message, "forward_date", None):
        return None, "این کاربر آیدی خود را در فوروارد مخفی کرده؛ از دکمه‌ی انتخاب استفاده کن."
    v = en((message.text or "").strip()).lstrip("@")
    if is_num(v) and int(v) > 0:
        return int(v), None
    if v:
        r = db.q("SELECT user_id FROM users WHERE lower(username)=lower(?)", (v,), one=True)
        if r:
            return r["user_id"], None
    return None, "پیدا نشد. یوزرنیم فقط برای کسی کار می‌کند که قبلاً ربات را استارت کرده."


def handle_pick_message(message):
    uid, chat_id = message.from_user.id, message.chat.id
    remove = types.ReplyKeyboardRemove()
    if (message.text or "").strip() == CANCEL:
        db.clear_state(uid)
        bot.send_message(chat_id, "لغو شد.", reply_markup=remove)
        t, kb = admins_view()
    else:
        target, err = _picked_id(message)
        if target in OWNER_IDS:
            target, err = None, "مالک از قبل دسترسی کامل دارد."
        if not target:
            bot.send_message(chat_id, f"❌ {err}")
            return
        db.clear_state(uid)
        bot.send_message(chat_id, "✅ کاربر انتخاب شد. حالا دسترسی‌اش را تعیین کن.", reply_markup=remove)
        t, kb = editor_view(target)
    bot.send_message(chat_id, t, reply_markup=kb)


def handle_callback(call, p) -> bool:
    """فقط بعد از بررسی مالک بودن صدا زده می‌شود."""
    act, uid, ans = p[1], call.from_user.id, None
    if act == "ada":
        bot.answer_callback_query(call.id)
        ask_user(call.message.chat.id, uid)
        return True
    if act == "ad":
        t, kb = admins_view()
    else:
        target = int(p[2])
        if target in OWNER_IDS:
            bot.answer_callback_query(call.id, "دسترسی مالک تغییر نمی‌کند.", show_alert=True)
            return True
        if act == "ae":
            t, kb = editor_view(target)
        elif act == "ab":
            t, kb = browse_view(target, int(p[3]), int(p[4]))
        elif act == "at":
            nid = int(p[3])
            ans = toggle(target, nid)
            t, kb = browse_view(target, int(p[4]), int(p[5])) if nid else editor_view(target)
        elif act == "adx":
            t = f"⚠️ <b>{esc(_name(target))}</b> از ادمین‌ها حذف شود؟"
            kb = types.InlineKeyboardMarkup(row_width=2)
            kb.add(B("✅ بله، حذف", callback_data=f"a:adxc:{target}"), B("❌ نه", callback_data=f"a:ae:{target}"))
        else:                                   # adxc
            db.remove_admin(target)
            db.clear_state(target)
            t, kb = admins_view()
            ans = "حذف شد"
    show(call, t, kb)
    bot.answer_callback_query(call.id, ans)
    return True
