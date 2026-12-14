# -*- coding: utf-8 -*-
"""بخش کاربر: منو، مرور پوشه‌ها، جستجو، دریافت فایل."""

import threading
import time

from telebot import types

from . import db
from .core import (bot, esc, fa, clip, human_size, paginate, nav_row, show, send_file, fill,
                   is_staff, is_owner, missing_channels, join_markup, KIND_ICON, log, last_send_unreachable)

_busy_sendall = set()
_busy_lock = threading.Lock()


def welcome_text(user) -> str:
    return fill(db.get("welcome_text"), name=esc(user.first_name or ""), bot=esc(db.get("bot_name")))


def main_menu_kb(uid):
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.add(types.InlineKeyboardButton(db.get("btn_browse"), callback_data="u:o:0:0"))
    row = []
    if db.flag("allow_search"):
        row.append(types.InlineKeyboardButton(db.get("btn_search"), callback_data="u:s"))
    row.append(types.InlineKeyboardButton(db.get("btn_about"), callback_data="u:ab"))
    kb.row(*row)
    if db.get("support_text").strip():
        kb.add(types.InlineKeyboardButton(db.get("btn_support"), callback_data="u:sp"))
    if is_staff(uid):
        kb.add(types.InlineKeyboardButton("⚙️ پنل مدیریت", callback_data="a:home"))
    return kb


def gate(uid, chat_id) -> bool:
    """True یعنی کاربر اجازه‌ی ادامه دارد. در غیر این صورت خودش پیام مناسب را می‌فرستد."""
    if is_staff(uid):
        return True
    if db.is_banned(uid):
        bot.send_message(chat_id, "⛔ دسترسی تو به این ربات محدود شده است.")
        return False
    if not db.flag("bot_on"):
        bot.send_message(chat_id, db.get("maintenance_text"))
        return False
    miss = missing_channels(uid)
    if miss:
        bot.send_message(chat_id, db.get("join_text"), reply_markup=join_markup(miss))
        return False
    return True


def folder_view(nid, page=0):
    page_size = db.get_int("page_size", 3, 20)
    if nid:
        n = db.node(nid)
        if not n or not db.is_visible(nid):
            return "❌ این پوشه وجود ندارد یا مخفی شده است.", home_only_kb()
        title = f"📁 <b>{esc(db.path_title(nid))}</b>"
        desc = f"\n{esc(n['description'])}" if n["description"] else ""
        parent = n["parent_id"]
    else:
        title = f"{esc(db.get('btn_browse'))}"
        desc = ""
        parent = None
    subs = db.children(nid)
    fls = db.files_in(nid)
    items = [("n", r) for r in subs] + [("f", r) for r in fls]
    chunk, page, total = paginate(items, page, page_size)

    kb = types.InlineKeyboardMarkup(row_width=1)
    for kind, r in chunk:
        if kind == "n":
            c = len(db.children(r["id"])) + len(db.files_in(r["id"]))
            kb.add(types.InlineKeyboardButton(f"📁 {clip(r['title'], 38)}" + (f"  ({fa(c)})" if c else ""),
                                              callback_data=f"u:o:{r['id']}:0"))
        else:
            label = f"{KIND_ICON.get(r['kind'], '📄')} {clip(r['name'], 34)}"
            if db.flag("show_size") and r["size"]:
                label += f" · {human_size(r['size'])}"
            if db.flag("show_counts") and r["downloads"]:
                label += f" · ⬇️{fa(r['downloads'])}"
            kb.add(types.InlineKeyboardButton(label, callback_data=f"u:d:{r['id']}"))
    nr = nav_row(page, total, lambda p: f"u:o:{nid}:{p}")
    if nr:
        kb.row(*nr)
    if fls and db.flag("allow_send_all"):
        kb.add(types.InlineKeyboardButton(f"📥 دریافت همه‌ی فایل‌های این بخش ({fa(len(fls))})", callback_data=f"u:a:{nid}"))
    back = []
    if parent is not None:
        back.append(types.InlineKeyboardButton("🔙 بازگشت", callback_data=f"u:o:{parent}:0"))
    back.append(types.InlineKeyboardButton("🏠 منوی اصلی", callback_data="u:h"))
    kb.row(*back)

    if not items:
        body = "\n\nاین بخش هنوز خالی است."
    else:
        body = f"\n\n📂 {fa(len(subs))} پوشه · 📄 {fa(len(fls))} فایل" if subs or fls else ""
    return title + desc + body, kb


def home_only_kb():
    kb = types.InlineKeyboardMarkup()
    kb.add(types.InlineKeyboardButton("🏠 منوی اصلی", callback_data="u:h"))
    return kb


def search_results_kb(nodes_, files_):
    kb = types.InlineKeyboardMarkup(row_width=1)
    for n in nodes_:
        kb.add(types.InlineKeyboardButton(f"📁 {clip(db.path_title(n['id'], ' ‹ '), 46)}", callback_data=f"u:o:{n['id']}:0"))
    for f in files_:
        kb.add(types.InlineKeyboardButton(f"{KIND_ICON.get(f['kind'], '📄')} {clip(f['name'], 44)}", callback_data=f"u:d:{f['id']}"))
    kb.add(types.InlineKeyboardButton("🔎 جستجوی تازه", callback_data="u:s"),
           types.InlineKeyboardButton("🏠 منوی اصلی", callback_data="u:h"))
    return kb


def _send_all(chat_id, uid, nid):
    try:
        fls = db.files_in(nid)
        sent, unreachable = 0, False
        for f in fls:
            if send_file(chat_id, f, uid):
                sent += 1
            elif last_send_unreachable():      # کاربر ربات را بلاک کرده؛ بقیه‌ی فایل‌ها را بی‌خود نفرست
                unreachable = True
                break
            time.sleep(1)
        if unreachable:
            return
        failed = len(fls) - sent
        try:
            bot.send_message(chat_id, f"✅ {fa(sent)} فایل ارسال شد." + (f"\n❌ {fa(failed)} فایل ارسال نشد." if failed else ""))
        except Exception as e:
            log.warning("send_all summary failed: %s", e)
    finally:
        with _busy_lock:
            _busy_sendall.discard(uid)


def handle_callback(call) -> bool:
    """True اگر کال‌بک متعلق به بخش کاربر بود."""
    d = call.data or ""
    if not d.startswith("u:"):
        return False
    uid, chat_id = call.from_user.id, call.message.chat.id
    parts = d.split(":")
    act = parts[1]

    if act == "jc":
        miss = missing_channels(uid)
        if miss:
            bot.answer_callback_query(call.id, "هنوز عضو همه‌ی کانال‌ها نشده‌ای.", show_alert=True)
            return True
        bot.answer_callback_query(call.id, "✅ عضویت تایید شد")
        if gate(uid, chat_id):
            show(call, welcome_text(call.from_user), main_menu_kb(uid))
        return True

    if not gate(uid, chat_id):
        bot.answer_callback_query(call.id)
        return True

    if act == "h":
        db.clear_state(uid)
        show(call, welcome_text(call.from_user), main_menu_kb(uid))
    elif act == "o":
        db.clear_state(uid)
        nid, page = int(parts[2]), int(parts[3])
        if page == 0:
            db.log_event(uid, "open", nid)
        text, kb = folder_view(nid, page)
        show(call, text, kb)
    elif act == "d":
        f = db.file_row(int(parts[2]))
        if not f or not f["active"] or (f["node_id"] and not db.is_visible(f["node_id"])):
            bot.answer_callback_query(call.id, "این فایل دیگر موجود نیست.", show_alert=True)
            return True
        bot.answer_callback_query(call.id, "📤 در حال ارسال...")
        if not send_file(chat_id, f, uid):
            bot.send_message(chat_id, "❌ ارسال فایل ناموفق بود. کمی بعد دوباره تلاش کن.")
        return True
    elif act == "a":
        nid = int(parts[2])
        if not db.flag("allow_send_all") or (nid and not db.is_visible(nid)):
            bot.answer_callback_query(call.id, "این امکان فعال نیست.", show_alert=True)
            return True
        with _busy_lock:        # بررسی و ثبت باید اتمیک باشد؛ دو کلیک همزمان دو ارسال موازی می‌ساخت
            busy = uid in _busy_sendall
            if not busy:
                _busy_sendall.add(uid)
        if busy:
            bot.answer_callback_query(call.id, "⏳ ارسال قبلی هنوز تمام نشده.", show_alert=True)
            return True
        bot.answer_callback_query(call.id, "📥 ارسال شروع شد")
        threading.Thread(target=_send_all, args=(chat_id, uid, nid), daemon=True).start()
        return True
    elif act == "s":
        if not db.flag("allow_search"):
            bot.answer_callback_query(call.id, "جستجو غیرفعال است.", show_alert=True)
            return True
        db.set_state(uid, "search")
        bot.answer_callback_query(call.id)
        kb = types.InlineKeyboardMarkup()
        kb.add(types.InlineKeyboardButton("🏠 منوی اصلی", callback_data="u:h"))
        bot.send_message(chat_id, "🔎 بخشی از نام فایل یا پوشه را بنویس:", reply_markup=kb)
        return True
    elif act == "ab":
        kb = home_only_kb()
        show(call, f"ℹ️ <b>{esc(db.get('bot_name'))}</b>\n\n{db.get('about_text')}", kb)
    elif act == "sp":
        show(call, f"📞 <b>پشتیبانی</b>\n\n{db.get('support_text')}", home_only_kb())
    bot.answer_callback_query(call.id)
    return True


def handle_search_text(message):
    uid, chat_id = message.from_user.id, message.chat.id
    if not db.flag("allow_search"):          # حالت «جستجو» از قبل باز مانده بود؛ بعد از غیرفعال‌شدن نباید کار کند
        db.clear_state(uid)
        bot.send_message(chat_id, "🔎 جستجو غیرفعال است.")
        return
    term = (message.text or "").strip()
    if len(term) < 2:
        bot.send_message(chat_id, "❌ حداقل ۲ حرف بنویس.")
        return
    db.clear_state(uid)
    db.log_event(uid, "search")
    nl, fl = db.search(term)
    if not nl and not fl:
        kb = types.InlineKeyboardMarkup()
        kb.add(types.InlineKeyboardButton("🔎 جستجوی تازه", callback_data="u:s"),
               types.InlineKeyboardButton("🏠 منوی اصلی", callback_data="u:h"))
        bot.send_message(chat_id, f"😕 چیزی برای «{esc(term)}» پیدا نشد.", reply_markup=kb)
        return
    bot.send_message(chat_id, f"🔎 نتایج «{esc(term)}»: {fa(len(nl))} پوشه · {fa(len(fl))} فایل",
                     reply_markup=search_results_kb(nl, fl))
