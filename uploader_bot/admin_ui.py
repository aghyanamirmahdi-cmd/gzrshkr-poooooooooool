# -*- coding: utf-8 -*-
"""پنل مدیریت: پوشه‌ها و فایل‌ها، آپلود، تنظیمات، عضویت اجباری، ادمین‌ها، آمار، پیام همگانی، بکاپ، راهنما."""

import csv
import io
import os
import sqlite3
import tempfile
import threading
import time
from redact import redact
from datetime import datetime, timedelta

from telebot import types

from . import db
from jalali import jalali_datetime_str
from .core import (bot, esc, fa, en, clip, human_size, paginate, nav_row, show, send_file, html_ok,
                   is_owner, is_staff, is_global, can_node, can_manage_folder, can_write_root, visible_roots,
                   subscription_line, KIND_ICON, safe_html, retry_after, OWNER_IDS, log, is_num)
from . import guide, backup, admins_ui

B = types.InlineKeyboardButton
_upload_lock = threading.Lock()
_bc_running = threading.Event()
_bc_lock = threading.Lock()


# ============================================================ تنظیمات قابل ویرایش
# (key, برچسب، نوع)  نوع: text | toggle | int
SETTINGS_TEXT = [
    ("welcome_text", "👋 متن خوش‌آمد", "text"),
    ("bot_name", "🏷 نام ربات", "text"),
    ("about_text", "ℹ️ متن «درباره»", "text"),
    ("support_text", "📞 متن پشتیبانی", "text"),
    ("caption_tpl", "🧾 قالب کپشن فایل", "text"),
    ("join_text", "🔐 متن عضویت اجباری", "text"),
    ("maintenance_text", "🛠 متن حالت تعمیر", "text"),
    ("btn_browse", "🔘 دکمه‌ی کتابخانه", "text"),
    ("btn_search", "🔘 دکمه‌ی جستجو", "text"),
    ("btn_about", "🔘 دکمه‌ی درباره", "text"),
    ("btn_support", "🔘 دکمه‌ی پشتیبانی", "text"),
]
SETTINGS_OPT = [
    ("bot_on", "🟢 ربات روشن (خاموش = حالت تعمیر)", "toggle"),
    ("protect_content", "🔒 محافظت از فایل (بدون فوروارد/ذخیره)", "toggle"),
    ("autodelete_sec", "⏱ حذف خودکار فایل ارسالی (ثانیه)", "int"),
    ("allow_search", "🔎 جستجو برای کاربران", "toggle"),
    ("allow_send_all", "📥 دکمه‌ی «دریافت همه»", "toggle"),
    ("show_size", "📏 نمایش حجم کنار فایل", "toggle"),
    ("show_counts", "📈 نمایش تعداد دانلود کنار فایل", "toggle"),
    ("page_size", "📄 تعداد آیتم در هر صفحه", "int"),
    ("join_enabled", "🔐 قفل عضویت اجباری (کلی)", "toggle"),
    ("notify_admins_new_user", "🔔 اعلان کاربر جدید به ادمین‌ها", "toggle"),
]
INT_RANGE = {"autodelete_sec": (0, 86400), "page_size": (3, 20)}
ALL_SETTINGS = SETTINGS_TEXT + SETTINGS_OPT
S_INDEX = {k: i for i, (k, _, _) in enumerate(ALL_SETTINGS)}


def cancel_kb(back="a:home"):
    kb = types.InlineKeyboardMarkup()
    kb.add(B("❌ انصراف", callback_data=f"a:x:{back}"))
    return kb


def ask(chat_id, uid, state, data, text, back="a:home"):
    db.set_state(uid, state, data)
    bot.send_message(chat_id, text, reply_markup=cancel_kb(back), disable_web_page_preview=True)


# ============================================================ صفحه‌ی اصلی پنل
def panel_text(uid) -> str:
    s = db.stats()
    sub = subscription_line()
    role = "👑 مالک" if is_owner(uid) else ("🛡 مدیر کامل محتوا" if is_global(uid) else "🗂 مدیر بخش‌های اختصاصی")
    t = (f"⚙️ <b>پنل مدیریت — {esc(db.get('bot_name'))}</b>\n{role}\n\n"
         f"👥 کاربران: <b>{fa(s['users'])}</b>   📄 فایل‌ها: <b>{fa(s['files'])}</b>   📁 پوشه‌ها: <b>{fa(s['folders'])}</b>\n"
         f"⬇️ دانلود امروز: <b>{fa(s['dl_today'])}</b>   کل: <b>{fa(s['dl_total'])}</b>")
    if not db.flag("bot_on"):
        t += "\n\n🛠 <b>ربات در حالت تعمیر است</b> (فقط ادمین‌ها دسترسی دارند)"
    if sub:
        t += f"\n\n{sub}"
    return t


def panel_kb(uid):
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.add(B("🗂 مدیریت پوشه‌ها و فایل‌ها", callback_data="a:t:0:0"))
    if is_owner(uid):
        kb.add(B("⚙️ تنظیمات ربات", callback_data="a:s"), B("📊 آمار", callback_data="a:st"))
        kb.add(B("📢 پیام همگانی", callback_data="a:bc"), B("🔐 عضویت اجباری", callback_data="a:j"))
        kb.add(B("👥 ادمین‌ها", callback_data="a:ad"), B("👤 کاربران", callback_data="a:us"))
        kb.add(B("💾 بک‌آپ و بازیابی", callback_data="a:bk"), B("📖 راهنمای کامل", callback_data="a:gd"))
        kb.add(B("📢 پیام تبلیغاتی", callback_data="ad:menu"))
    else:
        kb.add(B("📖 راهنما", callback_data="a:gd"))
    kb.add(B("🏠 منوی کاربر", callback_data="u:h"))
    return kb


# ============================================================ مدیریت درخت
def tree_view(uid, nid, page=0):
    size = db.get_int("page_size", 3, 20)
    if nid:
        n = db.node(nid)
        if not n:
            return "❌ پوشه پیدا نشد.", back_panel_kb()
        if not can_node(uid, nid):          # فقط callback «t» چک می‌کرد؛ مثلاً a:upd:<id> محتوای پوشه‌ی دیگران را نشان می‌داد
            return "⛔ به این پوشه دسترسی نداری.", back_panel_kb()
        head = f"🗂 <b>{esc(db.path_title(nid))}</b>" + ("" if n["active"] else "  🔴 <i>مخفی</i>")
        subs = db.children(nid, only_active=False)
        parent = n["parent_id"]
        if parent and not can_node(uid, parent):
            parent = 0
    else:
        head = "🗂 <b>صفحه‌ی اصلی کتابخانه</b>"
        subs = visible_roots(uid)
        parent = None
    fls = db.files_in(nid, only_active=False) if (nid or is_global(uid)) else []
    items = [("n", r) for r in subs] + [("f", r) for r in fls]
    chunk, page, total = paginate(items, page, size)

    kb = types.InlineKeyboardMarkup(row_width=1)
    for kind, r in chunk:
        if kind == "n":
            kb.add(B(f"{'📁' if r['active'] else '🔴'} {clip(r['title'], 38)}", callback_data=f"a:t:{r['id']}:0"))
        else:
            kb.add(B(f"{'' if r['active'] else '🔴 '}{KIND_ICON.get(r['kind'], '📄')} {clip(r['name'], 38)}",
                     callback_data=f"a:fl:{r['id']}"))
    nr = nav_row(page, total, lambda p: f"a:t:{nid}:{p}")
    if nr:
        kb.row(*nr)
    can_add = (nid and can_node(uid, nid)) or (not nid and can_write_root(uid))
    if can_add:
        kb.row(B("➕ زیرپوشه", callback_data=f"a:nf:{nid}"), B("📤 آپلود فایل", callback_data=f"a:up:{nid}"))
    if nid and can_manage_folder(uid, nid):
        kb.add(B("⚙️ تنظیمات این پوشه", callback_data=f"a:fo:{nid}"))
    nav = []
    if parent is not None:
        nav.append(B("🔙 بالاتر", callback_data=f"a:t:{parent}:0"))
    nav.append(B("⚙️ پنل", callback_data="a:home"))
    kb.row(*nav)
    body = f"\n\n📁 {fa(len(subs))} پوشه · 📄 {fa(len(fls))} فایل" if items else "\n\nاینجا هنوز چیزی نیست. با «➕ زیرپوشه» یا «📤 آپلود فایل» شروع کن."
    return head + body, kb


def back_panel_kb():
    kb = types.InlineKeyboardMarkup()
    kb.add(B("⚙️ پنل", callback_data="a:home"))
    return kb


def folder_detail(nid):
    n = db.node(nid)
    subs = len(db.children(nid, only_active=False))
    fl = len(db.files_in(nid, only_active=False))
    text = (f"📁 <b>{esc(n['title'])}</b>\n"
            f"مسیر: {esc(db.path_title(nid))}\n"
            f"وضعیت: {'🟢 نمایان' if n['active'] else '🔴 مخفی'}\n"
            f"زیرپوشه: {fa(subs)} · فایل: {fa(fl)}\n"
            f"توضیح: {esc(n['description']) or '—'}")
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.add(B("✏️ تغییر نام", callback_data=f"a:fn:{nid}"), B("📝 توضیح", callback_data=f"a:fd:{nid}"))
    kb.add(B("🙈 مخفی کردن" if n["active"] else "👁 نمایان کردن", callback_data=f"a:fv:{nid}"),
           B("🚚 انتقال", callback_data=f"a:mv:f:{nid}"))
    kb.add(B("⬆️ بالا", callback_data=f"a:fm:{nid}:u"), B("⬇️ پایین", callback_data=f"a:fm:{nid}:d"))
    kb.add(B("🗑 حذف پوشه و محتوا", callback_data=f"a:fx:{nid}"))
    kb.add(B("🔙 برگشت به پوشه", callback_data=f"a:t:{nid}:0"))
    return text, kb


def file_detail(fid):
    f = db.file_row(fid)
    text = (f"{KIND_ICON.get(f['kind'], '📄')} <b>{esc(f['name'])}</b>\n"
            f"پوشه: {esc(db.path_title(f['node_id']))}\n"
            f"نوع: {esc(f['kind'])} · حجم: {esc(human_size(f['size'])) or '—'}\n"
            f"دانلود: {fa(f['downloads'])} · وضعیت: {'🟢 نمایان' if f['active'] else '🔴 مخفی'}\n"
            f"کپشن اختصاصی: {esc(f['caption']) or '—'}\n"
            f"آپلود: {esc(jalali_datetime_str(f['created_at']))}")
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.add(B("✏️ تغییر نام", callback_data=f"a:xn:{fid}"), B("📝 کپشن", callback_data=f"a:xc:{fid}"))
    kb.add(B("🙈 مخفی کردن" if f["active"] else "👁 نمایان کردن", callback_data=f"a:xv:{fid}"),
           B("🚚 انتقال", callback_data=f"a:mv:x:{fid}"))
    kb.add(B("⬆️ بالا", callback_data=f"a:xm:{fid}:u"), B("⬇️ پایین", callback_data=f"a:xm:{fid}:d"))
    kb.add(B("👁 پیش‌نمایش", callback_data=f"a:xp:{fid}"), B("🗑 حذف", callback_data=f"a:xx:{fid}"))
    kb.add(B("🔙 برگشت به پوشه", callback_data=f"a:t:{f['node_id']}:0"))
    return text, kb


def confirm_kb(yes, no):
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.add(B("✅ بله، انجام شود", callback_data=yes), B("❌ نه", callback_data=no))
    return kb


# ============================================================ انتقال
def move_src_ok(uid, kind, rid) -> bool:
    """آیا این ادمین اجازه‌ی جابه‌جایی این پوشه (f) یا فایل (x) را دارد؟"""
    if kind == "f":
        return bool(db.node(rid)) and can_manage_folder(uid, rid)
    if kind == "x":
        fr = db.file_row(rid)
        return bool(fr) and can_node(uid, fr["node_id"])
    return False


def move_picker(uid, kind, rid, dest, page=0):
    if dest and not db.node(dest):
        dest = 0
    banned_ids = ({rid} | set(db.descendants(rid))) if kind == "f" else set()
    subs = [s for s in db.children(dest, only_active=False) if s["id"] not in banned_ids]
    if not dest and not is_global(uid):
        subs = [s for s in visible_roots(uid) if s["id"] not in banned_ids]
    chunk, page, total = paginate(subs, page, 8)
    kb = types.InlineKeyboardMarkup(row_width=1)
    for s in chunk:
        kb.add(B(f"📁 {clip(s['title'], 40)}", callback_data=f"a:mp:{kind}:{rid}:{s['id']}:0"))
    nr = nav_row(page, total, lambda p: f"a:mp:{kind}:{rid}:{dest}:{p}")
    if nr:
        kb.row(*nr)
    allowed_here = can_node(uid, dest)
    if allowed_here:
        kb.add(B(f"✅ انتقال به همین‌جا", callback_data=f"a:mg:{kind}:{rid}:{dest}"))
    up = db.node(dest)["parent_id"] if dest else None
    if up and not can_node(uid, up):
        up = 0
    row = []
    if up is not None:
        row.append(B("🔙 بالاتر", callback_data=f"a:mp:{kind}:{rid}:{up}:0"))
    row.append(B("❌ انصراف", callback_data="a:x:a:home"))
    kb.row(*row)
    return f"🚚 مقصد را انتخاب کن:\n📍 <b>{esc(db.path_title(dest))}</b>", kb


# ============================================================ تنظیمات
def settings_home():
    kb = types.InlineKeyboardMarkup(row_width=1)
    kb.add(B("📝 متن‌ها و دکمه‌ها", callback_data="a:sg:t"))
    kb.add(B("🔧 رفتار ربات", callback_data="a:sg:o"))
    kb.add(B("🔙 پنل", callback_data="a:home"))
    return ("⚙️ <b>تنظیمات ربات</b>\n\nهر بخش از ربات را می‌توانی از اینجا شخصی‌سازی کنی؛ "
            "تغییرات همان لحظه روی ربات اعمال می‌شود."), kb


def settings_group(group):
    items = SETTINGS_TEXT if group == "t" else SETTINGS_OPT
    kb = types.InlineKeyboardMarkup(row_width=1)
    for key, label, kind in items:
        if kind == "toggle":
            mark = "✅" if db.flag(key) else "⛔"
            kb.add(B(f"{mark} {label}", callback_data=f"a:se:{S_INDEX[key]}"))
        elif kind == "int":
            kb.add(B(f"{label}: {fa(db.get(key))}", callback_data=f"a:se:{S_INDEX[key]}"))
        else:
            kb.add(B(f"{label}", callback_data=f"a:se:{S_INDEX[key]}"))
    kb.add(B("🔙 تنظیمات", callback_data="a:s"))
    title = "📝 <b>متن‌ها و دکمه‌ها</b>\nروی هر مورد بزن تا مقدار فعلی را ببینی و عوض کنی." if group == "t" else \
        "🔧 <b>رفتار ربات</b>\nروشن/خاموش کردن امکانات و عددها."
    return title, kb


TEXT_HELP = {
    "welcome_text": "متغیرها: <code>{name}</code> نام کاربر، <code>{bot}</code> نام ربات",
    "caption_tpl": ("متغیرها: <code>{name}</code> نام فایل، <code>{folder}</code> مسیر پوشه، <code>{size}</code> حجم، "
                    "<code>{downloads}</code> تعداد دانلود، <code>{caption}</code> کپشن اختصاصی، <code>{bot}</code> نام ربات"),
}


# ============================================================ عضویت اجباری
def join_view():
    kb = types.InlineKeyboardMarkup(row_width=1)
    chs = db.all_channels()
    lines = ["🔐 <b>عضویت اجباری</b>",
             f"قفل کلی: {'✅ روشن' if db.flag('join_enabled') else '⛔ خاموش'}", ""]
    for c in chs:
        name = c["title"] or c["username"] or c["chat_id"]
        lines.append(f"{'🟢' if c['active'] else '🔴'} {esc(name)}")
        kb.row(B(f"{'⏸ غیرفعال' if c['active'] else '▶️ فعال'}: {clip(name, 18)}", callback_data=f"a:jt:{c['id']}"),
               B("🗑", callback_data=f"a:jx:{c['id']}"))
    if not chs:
        lines.append("هنوز کانالی اضافه نشده.")
    kb.add(B("➕ افزودن کانال/گروه", callback_data="a:ja"))
    kb.add(B("🔄 روشن/خاموش کردن قفل کلی", callback_data="a:jg"))
    kb.add(B("🔙 پنل", callback_data="a:home"))
    return "\n".join(lines), kb


def _resolve_chat(message):
    """از پیام فوروارد، @username، لینک t.me یا آیدی عددی، چت را پیدا می‌کند."""
    fc = getattr(message, "forward_from_chat", None)
    if fc is None:
        fo = getattr(message, "forward_origin", None)
        fc = getattr(fo, "chat", None) if fo else None
    if fc is not None:
        return bot.get_chat(fc.id)
    t = en((message.text or "").strip())
    t = t.replace("https://t.me/", "").replace("http://t.me/", "").replace("t.me/", "").strip("/ ")
    if is_num(t, neg=True):
        return bot.get_chat(int(t))
    if t and not t.startswith("@") and not t.startswith("+") and "/" not in t:
        t = "@" + t
    return bot.get_chat(t)


# ============================================================ آمار
def stats_text():
    s = db.stats()
    tf = "\n".join(f"  {fa(i)}. {esc(clip(r['name'], 30))} — {fa(r['downloads'])}" for i, r in enumerate(s["top_files"], 1)) or "  —"
    tn = "\n".join(f"  {fa(i)}. {esc(clip(r['title'], 30))} — {fa(r['c'])}" for i, r in enumerate(s["top_nodes"], 1)) or "  —"
    return (f"📊 <b>آمار ربات</b>\n\n"
            f"👥 کاربران: <b>{fa(s['users'])}</b> (🚫 مسدود: {fa(s['banned'])})\n"
            f"🆕 امروز: <b>{fa(s['new_today'])}</b> · 🔥 فعال ۷ روز اخیر: <b>{fa(s['active_7d'])}</b>\n\n"
            f"📁 پوشه‌ها: <b>{fa(s['folders'])}</b> · 📄 فایل‌ها: <b>{fa(s['files'])}</b>\n"
            f"⬇️ دانلود امروز: <b>{fa(s['dl_today'])}</b> · کل: <b>{fa(s['dl_total'])}</b>\n"
            f"🔎 جستجوها: <b>{fa(s['searches'])}</b>\n\n"
            f"🏆 <b>پردانلودترین فایل‌ها</b>\n{tf}\n\n"
            f"📂 <b>پربازدیدترین پوشه‌ها</b>\n{tn}")


# ============================================================ پیام همگانی
def _run_broadcast(admin_chat, src_chat, mids, target):
    try:
        if target == "active":
            week = (datetime.now(db.TZ) - timedelta(days=7)).strftime("%Y-%m-%d")    # last_seen به وقت تهران ذخیره می‌شود
            rows = db.q("SELECT user_id FROM users WHERE banned=0 AND substr(last_seen,1,10)>=?", (week,), all_=True)
        else:
            rows = db.q("SELECT user_id FROM users WHERE banned=0", all_=True)
        ids = [r["user_id"] for r in rows]
        sent = failed = 0
        prog = bot.send_message(admin_chat, f"📢 ارسال شروع شد… (0/{fa(len(ids))})")
        for i, uid in enumerate(ids, 1):
            for attempt in range(3):
                try:
                    if len(mids) > 1:
                        bot.copy_messages(uid, src_chat, sorted(mids))
                    else:
                        bot.copy_message(uid, src_chat, mids[0])
                    sent += 1
                    break
                except Exception as e:
                    wait = retry_after(e)
                    if not wait or attempt == 2:
                        failed += 1
                        break
                    time.sleep(min(wait, 60) + 1)
            time.sleep(0.06)
            if i % 40 == 0:
                try:
                    bot.edit_message_text(f"📢 در حال ارسال… ({fa(i)}/{fa(len(ids))})", admin_chat, prog.message_id)
                except Exception:
                    pass
        bot.send_message(admin_chat, f"✅ <b>پیام همگانی تمام شد</b>\n\nموفق: {fa(sent)}\nناموفق (ربات را بلاک کرده‌اند و ...): {fa(failed)}")
    except Exception as e:
        log.error("broadcast failed: %s", e)
        bot.send_message(admin_chat, f"❌ خطا در ارسال همگانی: <code>{esc(redact(e))}</code>")
    finally:
        _bc_running.clear()


# ============================================================ بکاپ / CSV
def backup_view():
    cid = backup.chat_id()
    title = ""
    if cid:
        try:
            title = bot.get_chat(cid).title or ""
        except Exception:
            title = "(دسترسی ربات به گروه بررسی نشد)"
    last = db.get("last_backup_time") or "—"
    st = {"ok": "✅ از بک‌آپ بازیابی شد", "failed": "⚠️ ناموفق بود", "none": "—"}[backup.status]
    text = ("💾 <b>بک‌آپ و بازیابی</b>\n\n"
            f"📍 مقصد بک‌آپ: {('گروه <code>' + str(cid) + '</code> ' + esc(title)) if cid else '<b>پیوی مالک</b> (گروه تنظیم نشده)'}\n"
            f"⏱ زمان‌بندی: <b>{backup.fmt_interval(backup.interval_min())}</b>\n"
            f"🕘 آخرین بک‌آپ: {esc(last)}\n"
            f"♻️ بازیابی هنگام روشن‌شدن: {st}\n\n"
            "بک‌آپ خودکار در گروه (اگر تنظیم نشده باشد، در پیوی مالک) ارسال و <b>پین</b> می‌شود؛ اگر اطلاعات پاک شود، "
            "از همان پیام پین‌شده خودکار بازیابی می‌شود.")
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.add(B("📍 تنظیم گروه", callback_data="a:bkg"), B("⏱ تنظیم زمان", callback_data="a:bki"))
    kb.add(B("🔄 بک‌آپ همین الان", callback_data="a:bkn"), B("📤 دریافت فایل بک‌آپ", callback_data="a:bkf"))
    kb.add(B("🔁 بازیابی دستی (ادغام)", callback_data="a:bkm"), B("♻️ بازیابی (جایگزینی)", callback_data="a:bkr"))
    row = [B("🗑 ریست کامل", callback_data="a:bkx")]
    if cid:
        row.insert(0, B("❌ حذف گروه", callback_data="a:bkd"))
    kb.row(*row)
    kb.add(B("🔙 پنل", callback_data="a:home"))
    return text, kb


def send_backup_file(chat_id):
    f = io.BytesIO(backup.export_bytes())
    f.name = backup.file_name()
    bot.send_document(chat_id, f, visible_file_name=f.name, caption=backup.caption())


def send_users_csv(chat_id):
    rows = db.q("SELECT user_id, username, first_name, created_at, last_seen, banned FROM users ORDER BY created_at", all_=True)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["user_id", "username", "first_name", "created_at", "last_seen", "banned"])
    for r in rows:
        name = r["first_name"] or ""
        if name.startswith(("=", "+", "-", "@")):        # جلوگیری از اجرای فرمول در اکسل
            name = "'" + name
        w.writerow([r["user_id"], r["username"], name, r["created_at"], r["last_seen"], r["banned"]])
    data = io.BytesIO(("﻿" + buf.getvalue()).encode("utf-8"))
    data.name = "users.csv"
    bot.send_document(chat_id, data, caption=f"📄 {fa(len(rows))} کاربر")


# ============================================================ آپلود
def extract_media(m):
    """(kind, file_id, unique_id, name, mime, size) یا None"""
    ct = m.content_type
    cap = (m.caption or "").strip()
    first = cap.split("\n")[0][:80] if cap else ""
    if ct == "document":
        x = m.document
        return "document", x.file_id, x.file_unique_id, x.file_name or first or f"file-{x.file_unique_id[:6]}", x.mime_type or "", x.file_size or 0
    if ct == "video":
        x = m.video
        return "video", x.file_id, x.file_unique_id, x.file_name or first or f"video-{x.file_unique_id[:6]}.mp4", x.mime_type or "", x.file_size or 0
    if ct == "audio":
        x = m.audio
        nm = x.file_name or " - ".join(p for p in (x.performer, x.title) if p) or first or f"audio-{x.file_unique_id[:6]}"
        return "audio", x.file_id, x.file_unique_id, nm, x.mime_type or "", x.file_size or 0
    if ct == "photo":
        x = m.photo[-1]
        return "photo", x.file_id, x.file_unique_id, first or f"photo-{x.file_unique_id[:6]}", "image/jpeg", x.file_size or 0
    if ct == "voice":
        x = m.voice
        return "voice", x.file_id, x.file_unique_id, first or f"voice-{x.file_unique_id[:6]}", x.mime_type or "", x.file_size or 0
    if ct == "animation":
        x = m.animation
        return "animation", x.file_id, x.file_unique_id, x.file_name or first or f"gif-{x.file_unique_id[:6]}", x.mime_type or "", x.file_size or 0
    if ct == "video_note":
        x = m.video_note
        return "video_note", x.file_id, x.file_unique_id, f"video-note-{x.file_unique_id[:6]}", "", x.file_size or 0
    return None


def handle_upload(message, st):
    uid, chat_id = message.from_user.id, message.chat.id
    nid = int(st["data"].get("node", 0))
    if (nid and not can_node(uid, nid)) or (not nid and not can_write_root(uid)):
        db.clear_state(uid)
        bot.send_message(chat_id, "⛔ به این پوشه دسترسی نداری.")
        return
    if nid and not db.node(nid):
        db.clear_state(uid)
        bot.send_message(chat_id, "❌ این پوشه دیگر وجود ندارد.")
        return
    info = extract_media(message)
    if not info:
        bot.send_message(chat_id, "❌ این نوع پیام فایل نیست. سند، ویدیو، موزیک، عکس یا ویس بفرست.")
        return
    kind, fid, uniq, name, mime, size = info
    custom_cap = ""
    if kind != "video_note" and message.caption:
        custom_cap = safe_html(message.html_caption or esc(message.caption), 600)
    with _upload_lock:
        dup = db.q("SELECT id FROM files WHERE node_id=? AND unique_id=? AND unique_id<>''", (nid, uniq), one=True)
        if dup:
            bot.send_message(chat_id, f"↩️ «{esc(clip(name, 40))}» قبلاً در همین پوشه هست؛ رد شد.", reply_to_message_id=message.message_id)
            return
        new_id = db.add_file(nid, fid, uniq, kind, name, mime, size, uid, caption=custom_cap)
        cur = db.get_state(uid)
        # اگر ادمین همین الان آپلود را تمام کرده، حالت آپلود دوباره زنده نشود
        if not cur or cur["state"] != "upload" or int(cur["data"].get("node", 0)) != nid:
            return
        data = cur["data"]
        data["count"] = int(data.get("count", 0)) + 1
        mid = data.get("status_mid")
        data["files"] = data.get("files", []) + [[message.message_id, new_id]]
        db.order_files(data["files"])
        kb = types.InlineKeyboardMarkup()
        kb.add(B("✅ پایان آپلود", callback_data=f"a:upd:{nid}"))
        text = (f"📤 <b>حالت آپلود فعال است</b>\n📍 {esc(db.path_title(nid))}\n\n"
                f"✅ تا الان <b>{fa(data['count'])}</b> فایل ذخیره شد.\nآخرین: {esc(clip(name, 50))}\n\n"
                "فایل‌های بعدی را بفرست؛ وقتی تمام شد «پایان آپلود» را بزن.")
        try:
            if not mid:
                raise ValueError("no status message")
            bot.edit_message_text(text, chat_id, mid, reply_markup=kb)
        except Exception as e:
            # محدودیت سرعت ویرایش (آلبوم‌های بزرگ): پیام وضعیت تازه نساز؛ دور بعد خودش به‌روز می‌شود
            if "not modified" not in str(e) and not retry_after(e):
                data["status_mid"] = bot.send_message(chat_id, text, reply_markup=kb).message_id
        db.set_state(uid, "upload", data)


def data_mode(st):
    return (st.get("data") or {}).get("mode", "merge")


def summary_of(data):
    return backup.summary(data)


def set_backup_group(cid: int):
    """گروه بک‌آپ را بعد از بررسی دسترسی ربات ثبت می‌کند و بک‌آپ اول را می‌فرستد."""
    try:
        me = bot.get_me()
        m = bot.get_chat_member(cid, me.id)
        if m.status not in ("administrator", "creator"):
            return False, "ربات در این گروه ادمین نیست. ربات را ادمین کن و دسترسی «Pin messages» بده."
    except Exception as e:
        return False, f"دسترسی به گروه ممکن نشد: {esc(redact(e))}"
    keep_pin = not backup.has_content() and backup.pinned_backup(cid)
    db.put("backup_chat_id", cid)
    db.put("backup_pin_mid", "")
    db.put("backup_pin_chat", "")
    backup.status = "none"
    db.put("last_backup_ts", int(time.time()))
    if keep_pin:
        for o in OWNER_IDS:
            try:
                bot.send_message(o, "ℹ️ در این گروه از قبل بک‌آپ پین‌شده هست و کتابخانه خالی است؛ رویش چیزی نوشته نشد. "
                                    "فایل پین‌شده را از «💾 بک‌آپ و بازیابی» بازیابی کن.")
            except Exception:
                pass
    else:
        threading.Thread(target=backup.send_to_group, daemon=True).start()
    return True, ""


# ============================================================ ورودی‌های متنی (حالت‌ها)
def handle_state_message(message, st) -> bool:
    uid, chat_id = message.from_user.id, message.chat.id
    state, data = st["state"], st["data"]
    text = (message.text or "").strip()

    if state == "upload":
        handle_upload(message, st)
        return True

    if state == "nf":                       # پوشه‌ی جدید (چند خط = چند پوشه)
        nid = int(data["parent"])
        if (nid and not can_node(uid, nid)) or (not nid and not can_write_root(uid)):
            db.clear_state(uid)
            return True
        if nid and not db.node(nid):
            db.clear_state(uid)
            bot.send_message(chat_id, "❌ این پوشه دیگر وجود ندارد.")
            return True
        if nid and db.depth(nid) >= db.MAX_DEPTH:
            bot.send_message(chat_id, f"❌ حداکثر عمق پوشه‌ها {fa(db.MAX_DEPTH)} است.")
            return True
        titles = [clip(t.strip(), 80).strip() for t in text.split("\n") if t.strip()]
        if not titles:
            bot.send_message(chat_id, "❌ نام پوشه را بنویس.")
            return True
        for t in titles[:30]:
            db.add_node(nid, t)
        db.clear_state(uid)
        body, kb = tree_view(uid, nid)
        bot.send_message(chat_id, f"✅ {fa(len(titles[:30]))} پوشه ساخته شد." + (f"\n⚠️ {fa(len(titles) - 30)} خط اضافه ساخته نشد (هر بار حداکثر ۳۰)." if len(titles) > 30 else "") + f"\n\n{body}", reply_markup=kb)
        return True

    if state in ("fn", "fd"):
        nid = int(data["id"])
        if not db.node(nid) or not can_manage_folder(uid, nid):
            db.clear_state(uid)
            return True
        if state == "fn":
            if not text:
                bot.send_message(chat_id, "❌ نام را بنویس.")
                return True
            db.q("UPDATE nodes SET title=? WHERE id=?", (clip(text, 80).strip(), nid))
        else:
            db.q("UPDATE nodes SET description=? WHERE id=?", ("" if text == "-" else text[:500], nid))
        db.clear_state(uid)
        t, kb = folder_detail(nid)
        bot.send_message(chat_id, "✅ ذخیره شد.\n\n" + t, reply_markup=kb)
        return True

    if state in ("xn", "xc"):
        fid = int(data["id"])
        f = db.file_row(fid)
        if not f or not can_node(uid, f["node_id"]):
            db.clear_state(uid)
            return True
        if state == "xn":
            if not text:
                bot.send_message(chat_id, "❌ نام را بنویس.")
                return True
            db.q("UPDATE files SET name=? WHERE id=?", (clip(text, 120).strip(), fid))
        else:
            db.q("UPDATE files SET caption=? WHERE id=?", ("" if text == "-" else safe_html(message.html_text or esc(text), 600), fid))
        db.clear_state(uid)
        t, kb = file_detail(fid)
        bot.send_message(chat_id, "✅ ذخیره شد.\n\n" + t, reply_markup=kb)
        return True

    if not is_owner(uid):
        return False

    if state == "set":
        key = data["key"]
        kind = dict((k, t) for k, _, t in ALL_SETTINGS)[key]
        if kind == "int":
            v = en(text)
            lo, hi = INT_RANGE.get(key, (0, 10**6))
            if not is_num(v) or not (lo <= int(v) <= hi):
                bot.send_message(chat_id, f"❌ یک عدد بین {fa(lo)} تا {fa(hi)} بفرست.")
                return True
            db.put(key, int(v))
        else:
            val = (message.html_text or text).strip()
            if not val:
                bot.send_message(chat_id, "❌ متن خالی است.")
                return True
            if len(val) > 3500:
                bot.send_message(chat_id, "❌ متن خیلی بلند است (حداکثر حدود ۳۵۰۰ نویسه).")
                return True
            plain = key.startswith("btn_") or key == "bot_name"     # این‌ها جای دیگر esc می‌شوند؛ تگ HTML نباید ذخیره شود
            if key.startswith("btn_"):
                val = clip(text, 30)
            elif key == "bot_name":
                val = clip(text, 60)
            if not plain and not html_ok(chat_id, val):
                bot.send_message(chat_id, "❌ قالب‌بندی HTML متن درست نیست (تگ باز/بسته). دوباره بفرست.")
                return True
            db.put(key, val)
        db.clear_state(uid)
        title, kb = settings_group("t" if kind == "text" else "o")
        bot.send_message(chat_id, "✅ ذخیره شد.\n\n" + title, reply_markup=kb)
        return True

    if state == "ada":                      # افزودن ادمین
        admins_ui.handle_pick_message(message)
        return True

    if state == "ja":                       # افزودن کانال اجباری
        try:
            chat = _resolve_chat(message)
        except Exception as e:
            bot.send_message(chat_id, f"❌ کانال پیدا نشد: <code>{esc(redact(e))}</code>\n"
                                      "یک پیام از کانال فوروارد کن، یا @username / آیدی عددی بفرست.")
            return True
        try:
            me = bot.get_me()
            m = bot.get_chat_member(chat.id, me.id)
            if m.status not in ("administrator", "creator"):
                raise RuntimeError("not admin")
        except Exception:
            bot.send_message(chat_id, "❌ ربات باید در آن کانال/گروه <b>ادمین</b> باشد تا بتواند عضویت را بررسی کند. "
                                      "اول ربات را ادمین کن، بعد دوباره بفرست.")
            return True
        link = ""
        if not chat.username:
            try:
                link = bot.export_chat_invite_link(chat.id)
            except Exception:
                link = ""
            if not link:
                bot.send_message(chat_id, "❌ لینک دعوت ساخته نشد. به ربات دسترسی «دعوت کاربران» بده و دوباره بفرست.")
                return True
        db.q("INSERT INTO channels(chat_id,username,title,link,active) VALUES(?,?,?,?,1) "
             "ON CONFLICT(chat_id) DO UPDATE SET username=excluded.username,title=excluded.title,link=excluded.link,active=1",
             (chat.id, chat.username or "", chat.title or "", link))
        db.clear_state(uid)
        t, kb = join_view()
        bot.send_message(chat_id, f"✅ «{esc(chat.title)}» اضافه شد.\n\n" + t, reply_markup=kb)
        return True

    if state in ("ban", "unban"):
        v = en(text).lstrip("@")
        row = db.q("SELECT user_id FROM users WHERE user_id=?" if is_num(v) else "SELECT user_id FROM users WHERE lower(username)=lower(?)",
                   (int(v) if is_num(v) else v,), one=True)
        if not row:
            bot.send_message(chat_id, "❌ این کاربر در ربات ثبت نشده. آیدی عددی یا یوزرنیم درست بفرست.")
            return True
        if row["user_id"] in OWNER_IDS:
            bot.send_message(chat_id, "❌ مالک را نمی‌شود مسدود کرد.")
            return True
        db.q("UPDATE users SET banned=? WHERE user_id=?", (1 if state == "ban" else 0, row["user_id"]))
        db.clear_state(uid)
        bot.send_message(chat_id, f"✅ کاربر <code>{row['user_id']}</code> {'مسدود شد' if state == 'ban' else 'آزاد شد'}.", reply_markup=back_panel_kb())
        return True

    if state == "bkg":                      # تنظیم گروه بک‌آپ با آیدی
        v = en(text)
        if not is_num(v, neg=True):
            bot.send_message(chat_id, "❌ آیدی عددی گروه را بفرست (مثل -1001234567890) یا در خود گروه /setbackup بزن.")
            return True
        ok_, err = set_backup_group(int(v))
        if not ok_:
            bot.send_message(chat_id, f"❌ {err}")
            return True
        db.clear_state(uid)
        t, kb = backup_view()
        bot.send_message(chat_id, "✅ گروه بک‌آپ تنظیم شد؛ اولین بک‌آپ در حال ارسال است.\n\n" + t, reply_markup=kb)
        return True

    if state == "bki":
        mins = backup.parse_interval(text)
        if mins is None:
            bot.send_message(chat_id, "❌ نامعتبر. مثال: <code>30m</code> (دقیقه) ، <code>6h</code> (ساعت) ، <code>1d</code> (روز) ، <code>off</code>\nحداقل ۵ دقیقه و حداکثر ۳۰ روز.")
            return True
        db.put("backup_interval_min", mins)
        db.put("last_backup_ts", int(time.time()))
        db.clear_state(uid)
        t, kb = backup_view()
        bot.send_message(chat_id, f"✅ زمان بک‌آپ: <b>{backup.fmt_interval(mins)}</b>\n\n" + t, reply_markup=kb)
        return True

    if state == "bk_up":                    # دریافت فایل بک‌آپ برای بازیابی دستی
        doc = getattr(message, "document", None)
        if not doc:
            bot.send_message(chat_id, "❌ فایل بک‌آپ (library_backup_….json.gz) را به‌صورت فایل بفرست.")
            return True
        if (doc.file_size or 0) > backup.MAX_BACKUP_BYTES:
            bot.send_message(chat_id, "❌ حجم فایل بک‌آپ بیش از حد مجاز است.")
            return True
        try:
            data = backup.parse(bot.download_file(bot.get_file(doc.file_id).file_path))
        except Exception as e:
            bot.send_message(chat_id, f"❌ {esc(redact(e))}")
            return True
        db.set_state(uid, "bk_conf", {"file_id": doc.file_id, "mode": data_mode(st)})
        mode = data_mode(st)
        kb = types.InlineKeyboardMarkup(row_width=1)
        kb.add(B("✅ انجام شود", callback_data="a:bkc"), B("❌ انصراف", callback_data="a:x:a:bk"))
        warn = ("⚠️ <b>جایگزینی کامل:</b> همه‌ی اطلاعات فعلی پاک و با محتوای این بک‌آپ جایگزین می‌شود "
                "(قبلش یک نسخه از وضعیت فعلی برایت ارسال می‌شود)." if mode == "replace" else
                "🔁 <b>ادغام:</b> اطلاعات فعلی پاک نمی‌شود؛ فقط پوشه/فایل/کاربر/ادمین‌های جاافتاده اضافه می‌شود.")
        bot.send_message(chat_id, f"📦 <b>بک‌آپ دریافت شد</b>\n\n{summary_of(data)}\n\n{warn}", reply_markup=kb)
        return True

    if state in ("bc", "bc_ok"):            # هر نوع پیام؛ آلبوم چند پیام با یک گروه است
        group = getattr(message, "media_group_id", None)
        with _bc_lock:
            cur = db.get_state(uid)
            if not cur or cur["state"] not in ("bc", "bc_ok"):
                return False
            if cur["state"] == "bc_ok":
                d_ = cur["data"]
                if not group or d_.get("group") != group:
                    return False
                d_["mids"].append(message.message_id)
                db.set_state(uid, "bc_ok", d_)
                return True
            db.set_state(uid, "bc_ok", {"chat": chat_id, "mids": [message.message_id], "group": group})
        all_n = db.q("SELECT COUNT(*) FROM users WHERE banned=0", one=True)[0]
        kb = types.InlineKeyboardMarkup(row_width=1)
        kb.add(B(f"🌐 ارسال به همه ({fa(all_n)} نفر)", callback_data="a:bcs:all"))
        kb.add(B("🔥 فقط کاربران فعال ۷ روز اخیر", callback_data="a:bcs:active"))
        kb.add(B("❌ انصراف", callback_data="a:x:a:home"))
        bot.send_message(chat_id, "☝️ این پیام (دقیقاً با همین قالب) ارسال می‌شود. مخاطب را انتخاب کن:",
                         reply_to_message_id=message.message_id, reply_markup=kb)
        return True
    return False


# ============================================================ کال‌بک‌ها
def handle_callback(call) -> bool:
    d = call.data or ""
    if not d.startswith("a:"):
        return False
    uid, chat_id = call.from_user.id, call.message.chat.id
    if not is_staff(uid):
        bot.answer_callback_query(call.id, "⛔ فقط ادمین‌ها", show_alert=True)
        return True
    p = d.split(":")
    act = p[1]
    owner_only = {"s", "sg", "se", "sr", "st", "bc", "bcs", "j", "ja", "jt", "jx", "jg", "ad", "ada", "adx", "adc",
                  "ae", "ab", "at", "adxc", "us", "usb", "usu", "usc", "bk", "bkg", "bki", "bkn", "bkf", "bkm", "bkr", "bkc", "bkx", "bkxc", "bkd"}
    if act in owner_only and not is_owner(uid):
        bot.answer_callback_query(call.id, "⛔ این بخش مخصوص مالک ربات است.", show_alert=True)
        return True
    ans = None
    # با رفتن به صفحه‌ی دیگر، ورودی نیمه‌کاره (آپلود، تغییر نام و ...) بسته می‌شود
    if act in {"t", "fo", "fl", "s", "sg", "st", "j", "ad", "ae", "us", "bk", "gd"}:
        db.clear_state(uid)

    if act == "home":
        db.clear_state(uid)
        show(call, panel_text(uid), panel_kb(uid))
    elif act == "x":                        # انصراف از ورودی؛ همان پیام به صفحه‌ی قبل تبدیل می‌شود
        db.clear_state(uid)
        call.data = ":".join(p[2:]) or "a:home"
        if call.data.startswith("a:"):
            return handle_callback(call)
        bot.answer_callback_query(call.id)
        return True

    # ---------- درخت
    elif act == "t":
        nid, page = int(p[2]), int(p[3])
        if nid and not can_node(uid, nid):
            bot.answer_callback_query(call.id, "⛔ دسترسی نداری.", show_alert=True)
            return True
        t, kb = tree_view(uid, nid, page)
        show(call, t, kb)
    elif act == "nf":
        nid = int(p[2])
        if nid and not db.node(nid):
            return _deny(call)
        if (nid and not can_node(uid, nid)) or (not nid and not can_write_root(uid)):
            bot.answer_callback_query(call.id, "⛔ دسترسی نداری.", show_alert=True)
            return True
        bot.answer_callback_query(call.id)
        ask(chat_id, uid, "nf", {"parent": nid},
            "📁 نام زیرپوشه را بنویس.\n💡 چند خط بنویسی، چند پوشه با هم ساخته می‌شود.", f"a:t:{nid}:0")
        return True
    elif act == "up":
        nid = int(p[2])
        if nid and not db.node(nid):
            return _deny(call)
        if (nid and not can_node(uid, nid)) or (not nid and not can_write_root(uid)):
            bot.answer_callback_query(call.id, "⛔ دسترسی نداری.", show_alert=True)
            return True
        bot.answer_callback_query(call.id)
        kb = types.InlineKeyboardMarkup()
        kb.add(B("✅ پایان آپلود", callback_data=f"a:upd:{nid}"))
        m = bot.send_message(chat_id, f"📤 <b>حالت آپلود فعال شد</b>\n📍 {esc(db.path_title(nid))}\n\n"
                                      "فایل‌ها را یکی‌یکی یا چندتا با هم بفرست (سند، ویدیو، موزیک، عکس، ویس). "
                                      "نام فایل همان نام اصلی‌اش می‌شود و بعداً قابل ویرایش است.", reply_markup=kb)
        db.set_state(uid, "upload", {"node": nid, "count": 0, "status_mid": m.message_id})
        return True
    elif act == "upd":
        st = db.get_state(uid)
        n = int(st["data"].get("count", 0)) if st and st["state"] == "upload" else 0
        db.clear_state(uid)
        t, kb = tree_view(uid, int(p[2]))
        show(call, f"✅ آپلود تمام شد؛ <b>{fa(n)}</b> فایل اضافه شد.\n\n{t}", kb)
    elif act == "fo":
        nid = int(p[2])
        if not can_manage_folder(uid, nid) or not db.node(nid):
            return _deny(call)
        t, kb = folder_detail(nid)
        show(call, t, kb)
    elif act in ("fn", "fd"):
        nid = int(p[2])
        if not can_manage_folder(uid, nid):
            return _deny(call)
        bot.answer_callback_query(call.id)
        ask(chat_id, uid, act, {"id": nid},
            "✏️ نام جدید پوشه را بنویس." if act == "fn" else "📝 توضیح پوشه را بنویس (برای حذف توضیح، یک <code>-</code> بفرست).",
            f"a:fo:{nid}")
        return True
    elif act == "fv":
        nid = int(p[2])
        if not db.node(nid) or not can_manage_folder(uid, nid):
            return _deny(call)
        db.q("UPDATE nodes SET active=1-active WHERE id=?", (nid,))
        t, kb = folder_detail(nid)
        show(call, t, kb)
    elif act == "fm":
        nid = int(p[2])
        if not db.node(nid) or not can_manage_folder(uid, nid):
            return _deny(call)
        ok = db.swap_order("nodes", nid, p[3])
        ans = None if ok else "بیشتر از این جابه‌جا نمی‌شود."
        t, kb = folder_detail(nid)
        show(call, t, kb)
    elif act == "fx":
        nid = int(p[2])
        if not db.node(nid) or not can_manage_folder(uid, nid):
            return _deny(call)
        cnt = len(db.descendants(nid)) + 1
        files = db.q("SELECT COUNT(*) FROM files WHERE node_id IN (%s)" % ",".join(str(i) for i in [nid] + db.descendants(nid)), one=True)[0]
        show(call, f"⚠️ پوشه‌ی «{esc(db.node(nid)['title'])}» با <b>{fa(cnt - 1)}</b> زیرپوشه و <b>{fa(files)}</b> فایل برای همیشه حذف شود؟\n"
                   "(خودِ فایل‌ها از تلگرام پاک نمی‌شوند؛ فقط از کتابخانه برداشته می‌شوند.)",
             confirm_kb(f"a:fxc:{nid}", f"a:fo:{nid}"))
    elif act == "fxc":
        nid = int(p[2])
        if not db.node(nid) or not can_manage_folder(uid, nid):
            return _deny(call)
        parent = db.node(nid)["parent_id"]
        if not can_node(uid, parent):
            parent = 0
        db.delete_node(nid)
        t, kb = tree_view(uid, parent)
        show(call, "🗑 حذف شد.\n\n" + t, kb)
        ans = "حذف شد"

    # ---------- فایل
    elif act == "fl":
        f = db.file_row(int(p[2]))
        if not f or not can_node(uid, f["node_id"]):
            return _deny(call)
        t, kb = file_detail(f["id"])
        show(call, t, kb)
    elif act in ("xn", "xc"):
        f = db.file_row(int(p[2]))
        if not f or not can_node(uid, f["node_id"]):
            return _deny(call)
        bot.answer_callback_query(call.id)
        ask(chat_id, uid, act, {"id": f["id"]},
            "✏️ نام جدید فایل را بنویس." if act == "xn" else
            "📝 کپشن اختصاصی فایل را بنویس (در قالب کپشن با <code>{caption}</code> نمایش داده می‌شود؛ برای حذف، <code>-</code> بفرست).",
            f"a:fl:{f['id']}")
        return True
    elif act == "xv":
        f = db.file_row(int(p[2]))
        if not f or not can_node(uid, f["node_id"]):
            return _deny(call)
        db.q("UPDATE files SET active=1-active WHERE id=?", (f["id"],))
        t, kb = file_detail(f["id"])
        show(call, t, kb)
    elif act == "xm":
        f = db.file_row(int(p[2]))
        if not f or not can_node(uid, f["node_id"]):
            return _deny(call)
        ok = db.swap_order("files", f["id"], p[3])
        ans = None if ok else "بیشتر از این جابه‌جا نمی‌شود."
        t, kb = file_detail(f["id"])
        show(call, t, kb)
    elif act == "xp":
        f = db.file_row(int(p[2]))
        if not f or not can_node(uid, f["node_id"]):
            return _deny(call)
        bot.answer_callback_query(call.id, "📤 ارسال پیش‌نمایش...")
        send_file(chat_id, f, uid, count=False)
        return True
    elif act == "xx":
        f = db.file_row(int(p[2]))
        if not f or not can_node(uid, f["node_id"]):
            return _deny(call)
        show(call, f"⚠️ فایل «{esc(f['name'])}» از کتابخانه حذف شود؟", confirm_kb(f"a:xxc:{f['id']}", f"a:fl:{f['id']}"))
    elif act == "xxc":
        f = db.file_row(int(p[2]))
        if not f or not can_node(uid, f["node_id"]):
            return _deny(call)
        db.q("DELETE FROM files WHERE id=?", (f["id"],))
        t, kb = tree_view(uid, f["node_id"])
        show(call, "🗑 فایل حذف شد.\n\n" + t, kb)
        ans = "حذف شد"

    # ---------- انتقال
    elif act == "mv":
        kind, rid = p[2], int(p[3])
        if kind == "f":
            src_node = rid if db.node(rid) else None
        else:
            fr = db.file_row(rid)
            src_node = fr["node_id"] if fr else None
        check = can_manage_folder if kind == "f" else can_node
        if src_node is None or not check(uid, src_node):
            return _deny(call)
        start = 0
        t, kb = move_picker(uid, kind, rid, start)
        show(call, t, kb)
    elif act == "mp":
        kind, rid, dest = p[2], int(p[3]), int(p[4])
        # بدون این چک، ادمین محدود با دست‌کاری callback کل درخت پوشه‌ها را مرور می‌کرد
        if not move_src_ok(uid, kind, rid) or (dest and not can_node(uid, dest)):
            return _deny(call)
        t, kb = move_picker(uid, kind, rid, dest, int(p[5]))
        show(call, t, kb)
    elif act == "mg":
        kind, rid, dest = p[2], int(p[3]), int(p[4])
        if (dest and not can_node(uid, dest)) or (not dest and not is_global(uid)):
            return _deny(call)
        if dest and not db.node(dest):
            return _deny(call)
        height = 0
        if kind == "f" and db.node(rid):
            height = max(db.depth(i) for i in [rid] + db.descendants(rid)) - db.depth(rid) + 1
        if db.depth(dest) + height > db.MAX_DEPTH:
            bot.answer_callback_query(call.id, "عمق پوشه‌ها از حد مجاز بیشتر می‌شود.", show_alert=True)
            return True
        if kind == "f":
            if not db.node(rid) or not can_manage_folder(uid, rid) or dest == rid or dest in db.descendants(rid):
                bot.answer_callback_query(call.id, "نمی‌شود پوشه را داخل خودش برد.", show_alert=True)
                return True
            nxt = db.q("SELECT COALESCE(MAX(sort_order),0)+1 FROM nodes WHERE parent_id=?", (dest,), one=True)[0]
            db.q("UPDATE nodes SET parent_id=?, sort_order=? WHERE id=?", (dest, nxt, rid))
        else:
            f = db.file_row(rid)
            if not f or not can_node(uid, f["node_id"]):
                return _deny(call)
            nxt = db.q("SELECT COALESCE(MAX(sort_order),0)+1 FROM files WHERE node_id=?", (dest,), one=True)[0]
            db.q("UPDATE files SET node_id=?, sort_order=? WHERE id=?", (dest, nxt, rid))
        t, kb = tree_view(uid, dest)
        show(call, "🚚 انتقال انجام شد.\n\n" + t, kb)

    # ---------- تنظیمات
    elif act == "s":
        t, kb = settings_home()
        show(call, t, kb)
    elif act == "sg":
        t, kb = settings_group(p[2])
        show(call, t, kb)
    elif act == "se":
        key, label, kind = ALL_SETTINGS[int(p[2])]
        if kind == "toggle":
            now_on = db.toggle(key)
            t, kb = settings_group("o")
            show(call, t, kb)
            ans = f"{label.split(' ', 1)[-1]}: {'روشن' if now_on else 'خاموش'}"
        else:
            bot.answer_callback_query(call.id)
            cur = db.get(key)
            help_ = TEXT_HELP.get(key, "")
            if kind == "int":
                lo, hi = INT_RANGE[key]
                msg = f"{label}\n\nمقدار فعلی: <b>{fa(cur)}</b>\nعدد جدید ({fa(lo)} تا {fa(hi)}) را بفرست."
                if key == "autodelete_sec":
                    msg += "\n۰ یعنی فایل‌ها پاک نشوند. مثلاً ۶۰۰ = بعد از ۱۰ دقیقه پاک شوند."
            else:
                msg = (f"{label}\n\n<b>مقدار فعلی:</b>\n<pre>{esc(cur)}</pre>\n"
                       f"متن جدید را بفرست (می‌توانی با قالب‌بندی تلگرام بولد/ایتالیک کنی)."
                       + (f"\n\n{help_}" if help_ else ""))
            kb = types.InlineKeyboardMarkup(row_width=1)
            if kind == "text":
                kb.add(B("↩️ بازگشت به پیش‌فرض", callback_data=f"a:sr:{p[2]}"))
            kb.add(B("❌ انصراف", callback_data=f"a:x:a:sg:{'t' if kind == 'text' else 'o'}"))
            db.set_state(uid, "set", {"key": key})
            bot.send_message(chat_id, msg, reply_markup=kb)
            return True
    elif act == "sr":
        key, label, kind = ALL_SETTINGS[int(p[2])]
        db.reset(key)
        db.clear_state(uid)
        t, kb = settings_group("t" if kind == "text" else "o")
        show(call, "↩️ به مقدار پیش‌فرض برگشت.\n\n" + t, kb)

    # ---------- آمار
    elif act == "st":
        kb = types.InlineKeyboardMarkup()
        kb.add(B("🔄 تازه‌سازی", callback_data="a:st"), B("🔙 پنل", callback_data="a:home"))
        show(call, stats_text(), kb)

    # ---------- عضویت اجباری
    elif act == "j":
        t, kb = join_view()
        show(call, t, kb)
    elif act == "ja":
        bot.answer_callback_query(call.id)
        ask(chat_id, uid, "ja", {}, "📢 یک پیام از کانال/گروه <b>فوروارد کن</b> یا @username یا آیدی عددی آن را بفرست.\n"
                                    "⚠️ ربات باید در آن کانال <b>ادمین</b> باشد.", "a:j")
        return True
    elif act == "jt":
        db.q("UPDATE channels SET active=1-active WHERE id=?", (int(p[2]),))
        t, kb = join_view()
        show(call, t, kb)
    elif act == "jx":
        db.q("DELETE FROM channels WHERE id=?", (int(p[2]),))
        t, kb = join_view()
        show(call, t, kb)
    elif act == "jg":
        db.toggle("join_enabled")
        t, kb = join_view()
        show(call, t, kb)

    # ---------- ادمین‌ها
    elif act in admins_ui.ACTIONS:
        return admins_ui.handle_callback(call, p)

    # ---------- کاربران
    elif act == "us":
        s = db.stats()
        kb = types.InlineKeyboardMarkup(row_width=2)
        kb.add(B("🚫 مسدود کردن", callback_data="a:usb"), B("✅ رفع مسدودی", callback_data="a:usu"))
        kb.add(B("📄 خروجی CSV کاربران", callback_data="a:usc"))
        kb.add(B("🔙 پنل", callback_data="a:home"))
        show(call, f"👤 <b>کاربران</b>\n\nکل: <b>{fa(s['users'])}</b> · مسدود: <b>{fa(s['banned'])}</b>\n"
                   f"امروز جدید: <b>{fa(s['new_today'])}</b> · فعال ۷ روز: <b>{fa(s['active_7d'])}</b>", kb)
    elif act in ("usb", "usu"):
        bot.answer_callback_query(call.id)
        ask(chat_id, uid, "ban" if act == "usb" else "unban", {}, "آیدی عددی یا @یوزرنیم کاربر را بفرست.", "a:us")
        return True
    elif act == "usc":
        bot.answer_callback_query(call.id, "در حال ساخت فایل...")
        send_users_csv(chat_id)
        return True

    # ---------- پیام همگانی
    elif act == "bc":
        if _bc_running.is_set():
            bot.answer_callback_query(call.id, "یک ارسال همگانی در حال انجام است.", show_alert=True)
            return True
        bot.answer_callback_query(call.id)
        ask(chat_id, uid, "bc", {}, "📢 <b>پیام همگانی</b>\n\nپیام را همین‌جا بفرست (متن، عکس، ویدیو، فایل…؛ با همان قالب برای همه ارسال می‌شود).", "a:home")
        return True
    elif act == "bcs":
        with _bc_lock:      # خواندن وضعیت و شروع ارسال باید یکجا باشد
            return _start_broadcast(call, uid, chat_id, p[2])

    # ---------- بک‌آپ و بازیابی
    elif act == "bk":
        t, kb = backup_view()
        show(call, t, kb)
    elif act == "bkg":
        bot.answer_callback_query(call.id)
        ask(chat_id, uid, "bkg", {},
            "📍 <b>تنظیم گروه بک‌آپ</b>\n\n"
            "۱) یک گروه (ترجیحاً خصوصی) بساز و ربات را <b>ادمین</b> کن (دسترسی Pin messages لازم است).\n"
            "۲) داخل همان گروه دستور <code>/setbackup</code> را بزن (فقط مالک)،\n"
            "یا آیدی عددی گروه را اینجا بفرست (مثل <code>-1001234567890</code>).", "a:bk")
        return True
    elif act == "bki":
        bot.answer_callback_query(call.id)
        ask(chat_id, uid, "bki", {},
            f"⏱ زمان بک‌آپ خودکار (الان: <b>{backup.fmt_interval(backup.interval_min())}</b>)\n\n"
            "بفرست: <code>30m</code> (دقیقه) · <code>6h</code> (ساعت) · <code>1d</code> (روز) · <code>off</code> (خاموش)\n"
            "حداقل ۵ دقیقه، حداکثر ۳۰ روز.", "a:bk")
        return True
    elif act == "bkn":
        threading.Thread(target=backup.send_to_group, daemon=True).start()
        ans = "⏳ بک‌آپ در حال ارسال است" if backup.chat_id() else "گروه تنظیم نشده؛ بک‌آپ در پیوی‌ات ارسال و پین می‌شود."
    elif act == "bkf":
        bot.answer_callback_query(call.id, "در حال ساخت فایل...")
        send_backup_file(chat_id)
        return True
    elif act in ("bkm", "bkr"):
        mode = "merge" if act == "bkm" else "replace"
        bot.answer_callback_query(call.id)
        ask(chat_id, uid, "bk_up", {"mode": mode},
            ("🔁 <b>بازیابی با ادغام</b>" if mode == "merge" else "♻️ <b>بازیابی با جایگزینی کامل</b>") +
            "\n\nفایل بک‌آپ (<code>library_backup_….json.gz</code>) را بفرست.\n"
            "فایل را از گروه بک‌آپ یا از «📤 دریافت فایل بک‌آپ» می‌توانی برداری.", "a:bk")
        return True
    elif act == "bkc":
        st = db.get_state(uid)
        if not st or st["state"] != "bk_conf":
            bot.answer_callback_query(call.id, "منقضی شد؛ دوباره فایل را بفرست.", show_alert=True)
            return True
        d_ = st["data"]
        db.clear_state(uid)
        bot.answer_callback_query(call.id, "⏳ در حال بازیابی...")      # عملیات طولانی است؛ آخرِ کار جواب‌دادن callback منقضی می‌شد
        try:
            data = backup.parse(bot.download_file(bot.get_file(d_["file_id"]).file_path))
            if d_["mode"] == "replace":
                send_backup_file(chat_id)                      # نسخه‌ی ایمنی از وضعیت فعلی
            res = backup.restore(data, d_["mode"])
        except Exception as e:
            show(call, f"❌ بازیابی ناموفق: <code>{esc(redact(e))}</code>", back_panel_kb())
            return True
        show(call, "✅ <b>بازیابی انجام شد</b>\n\n" + "\n".join(f"• {k}: {fa(v)}" for k, v in res.items()), back_panel_kb())
        return True
    elif act == "bkx":
        show(call, "⚠️ <b>ریست کامل</b>\n\nتمام پوشه‌ها، فایل‌ها، کاربران، ادمین‌ها، کانال‌ها و تنظیمات پاک می‌شود "
                   "(گروه بک‌آپ و زمان‌بندی می‌ماند). قبل از پاک شدن یک نسخه‌ی بک‌آپ برایت ارسال می‌شود.\n\nمطمئنی؟",
             confirm_kb("a:bkxc", "a:bk"))
    elif act == "bkxc":
        bot.answer_callback_query(call.id, "⏳ در حال ریست...")
        send_backup_file(chat_id)
        backup.wipe_all()
        show(call, "🗑 ربات ریست شد. نسخه‌ی قبلی در فایل بالا برایت ارسال شده است؛ از «🔁 بازیابی دستی» می‌توانی برش گردانی.", back_panel_kb())
        return True
    elif act == "bkd":
        db.put("backup_chat_id", "")
        t, kb = backup_view()
        show(call, t, kb)
        ans = "گروه بک‌آپ حذف شد"

    # ---------- راهنما
    elif act == "gd":
        t, kb = guide.index_view(is_owner(uid))
        show(call, t, kb)
    elif act == "gp":
        t, kb = guide.page_view(int(p[2]), is_owner(uid))
        show(call, t, kb)
    elif act == "gf":
        bot.answer_callback_query(call.id)
        guide.send_html(chat_id)
        return True

    bot.answer_callback_query(call.id, ans) if ans else bot.answer_callback_query(call.id)
    return True


def _start_broadcast(call, uid, chat_id, target) -> bool:
    st = db.get_state(uid)
    if _bc_running.is_set():
        bot.answer_callback_query(call.id, "یک ارسال همگانی در حال انجام است.", show_alert=True)
        return True
    if not st or st["state"] != "bc_ok":
        bot.answer_callback_query(call.id, "پیام پیدا نشد؛ از اول شروع کن.", show_alert=True)
        return True
    _bc_running.set()
    data = st["data"]
    db.clear_state(uid)
    try:
        bot.edit_message_reply_markup(chat_id, call.message.message_id, reply_markup=None)
    except Exception:
        pass
    threading.Thread(target=_run_broadcast, args=(chat_id, data["chat"], data["mids"], target), daemon=True).start()
    bot.answer_callback_query(call.id, "ارسال شروع شد")
    return True


def _deny(call):
    bot.answer_callback_query(call.id, "⛔ دسترسی نداری یا مورد پیدا نشد.", show_alert=True)
    return True
