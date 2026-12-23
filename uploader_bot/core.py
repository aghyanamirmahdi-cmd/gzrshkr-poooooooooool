# -*- coding: utf-8 -*-
"""اشیای مشترک: ربات، دسترسی‌ها، کمکی‌های نمایش و ارسال."""

import html
import logging
import os
import re
import threading
import time
from datetime import datetime, timedelta

import telebot
from telebot import types

from . import db
from jalali import to_jalali

log = logging.getLogger("uploader")

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
if not BOT_TOKEN:
    raise RuntimeError("BOT_TOKEN is not set")

# فقط ارقام ASCII؛ str.isdigit() ارقامی مثل «²» را هم می‌پذیرد و int() موقع import کل ربات را می‌اندازد
OWNER_IDS = {int(x) for x in re.split(r"[,\s]+", os.getenv("ADMIN_IDS", os.getenv("OWNER_ID", ""))) if re.fullmatch(r"[0-9]+", x)}
MAIN_BOT = os.getenv("MAIN_BOT_USERNAME", "").strip().lstrip("@")

try:
    import group_guard          # ربات مادر کنار این پکیج است
except ImportError:
    group_guard = None
if group_guard:
    group_guard.install()       # بدون کیبورد پایین‌صفحه در گروه
bot = telebot.TeleBot(BOT_TOKEN, parse_mode="HTML", threaded=True, num_threads=8)
import update_gate                                   # noqa: E402
from .db import DB_PATH                              # noqa: E402
update_gate.install(bot, DB_PATH)                    # باید قبل از همه‌ی هندلرها باشد

_FA = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")
_EN = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
KIND_ICON = {"document": "📄", "video": "🎬", "audio": "🎵", "photo": "🖼", "voice": "🎙",
             "animation": "🎞", "video_note": "⚪️"}


def fa(n) -> str:
    return str(n).translate(_FA)


def en(s) -> str:
    return (s or "").translate(_EN)


def esc(s) -> str:
    return html.escape(str(s if s is not None else ""), quote=False)


def clip(s, n=40) -> str:
    s = str(s or "").replace("\n", " ").strip()
    return s if len(s) <= n else s[: n - 1] + "…"


def human_size(n) -> str:
    n = int(n or 0)
    if n <= 0:
        return ""
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return (f"{n:.0f}" if unit == "B" else f"{n:.1f}") + " " + unit
        n /= 1024.0


class SafeDict(dict):
    def __missing__(self, key):
        return "{" + key + "}"


def fill(template: str, **kw) -> str:
    try:
        return template.format_map(SafeDict(**kw))
    except Exception:
        # آکولاد اضافی/ناقص در متن (مثلاً «{ »)؛ به‌جای رها کردن کل قالب، متغیرهای شناخته‌شده جایگزین می‌شوند
        out = template
        for k, v in kw.items():
            out = out.replace("{" + k + "}", str(v))
        return out


def is_num(s, neg: bool = False) -> bool:
    """فقط ارقام ASCII؛ str.isdigit() ارقامی مثل «²» را هم می‌پذیرد و int() بعدش خطا می‌دهد."""
    return bool(re.fullmatch(r"-?[0-9]+" if neg else r"[0-9]+", s or ""))


# ------------------------------------------------------------------ دسترسی‌ها
def is_owner(uid) -> bool:
    return uid in OWNER_IDS


def is_staff(uid) -> bool:
    return is_owner(uid) or bool(db.admin_scopes(uid))


def is_global(uid) -> bool:
    return is_owner(uid) or 0 in db.admin_scopes(uid)


def can_node(uid, nid) -> bool:
    """اجازه‌ی مدیریت محتوای این پوشه (۰ = ریشه؛ فقط دسترسی کامل).

    دسترسی روی هر پوشه، همه‌ی زیرپوشه‌های آن را هم شامل می‌شود."""
    if is_global(uid):
        return True
    if not nid:
        return False
    return bool(set(db.admin_scopes(uid)) & set(db.path_ids(nid)))


def can_manage_folder(uid, nid) -> bool:
    """تغییر نام/مخفی/انتقال/حذف خود پوشه. ادمین محدود، پوشه‌ای را که
    به او سپرده شده نمی‌تواند دست بزند؛ فقط زیرمجموعه‌ی آن را."""
    if is_global(uid):
        return True
    return bool(set(db.admin_scopes(uid)) & set(db.path_ids(nid)[:-1]))


def can_write_root(uid) -> bool:
    return is_global(uid)


def visible_roots(uid):
    if is_global(uid):
        return db.children(0, only_active=False)
    scopes = set(db.admin_scopes(uid))
    # بالاترین پوشه‌های مجاز (حتی اگر خودشان زیرپوشه باشند)
    return [db.node(i) for i in sorted(scopes)
            if db.node(i) and not scopes & set(db.path_ids(i)[:-1])]


# ------------------------------------------------------------------ اشتراک
def subscription_line() -> str:
    end_s = os.getenv("SUBSCRIPTION_END", "").strip()
    if not end_s:
        return ""
    try:
        end = datetime.strptime(end_s, "%Y-%m-%d %H:%M:%S").replace(tzinfo=db.TZ)
    except Exception:
        try:
            end = datetime.fromisoformat(end_s)
            if end.tzinfo is None:
                end = end.replace(tzinfo=db.TZ)
        except Exception:
            return ""
    left = end - datetime.now(db.TZ)
    d = to_jalali(end.date()).replace("-", "/")
    if left.total_seconds() <= 0:
        return f"⛔ اشتراک تمام شده ({fa(d)})"
    days = left.days
    renew = f" — تمدید: در @{MAIN_BOT} دستور /mybot" if MAIN_BOT else " — تمدید: دستور /mybot در ربات سازنده"
    return f"📅 اشتراک: {fa(days)} روز مانده (تا {fa(d)}){renew if days <= 30 else ''}"


# ------------------------------------------------------------------ پیام‌رسانی
def show(call, text, kb=None):
    """ویرایش پیام فعلی؛ اگر نشد (مثلاً پیام فایل بود) پیام جدید می‌فرستد."""
    try:
        bot.edit_message_text(text, call.message.chat.id, call.message.message_id,
                              reply_markup=kb, disable_web_page_preview=True)
    except Exception as e:
        if "message is not modified" in str(e):
            return
        try:
            bot.send_message(call.message.chat.id, text, reply_markup=kb, disable_web_page_preview=True)
        except Exception as e2:
            log.warning("show failed: %s", e2)


def html_ok(chat_id, text) -> bool:
    """متن HTML را برای ادمین پیش‌نمایش می‌کند؛ اگر تلگرام نپذیرفت False."""
    try:
        m = bot.send_message(chat_id, text, disable_web_page_preview=True)
        try:
            bot.delete_message(chat_id, m.message_id)
        except Exception:
            pass
        return True
    except Exception as e:
        if "parse entities" in str(e) or "can't parse" in str(e):
            return False
        return True


def paginate(items, page, size):
    total = max(1, (len(items) + size - 1) // size)
    page = max(0, min(page, total - 1))
    return items[page * size:(page + 1) * size], page, total


def nav_row(page, total, cb):
    row = []
    if total > 1:
        if page > 0:
            row.append(types.InlineKeyboardButton("⬅️", callback_data=cb(page - 1)))
        row.append(types.InlineKeyboardButton(f"{fa(page + 1)}/{fa(total)}", callback_data="noop"))
        if page < total - 1:
            row.append(types.InlineKeyboardButton("➡️", callback_data=cb(page + 1)))
    return row


# ------------------------------------------------------------------ ارسال فایل به کاربر
def safe_html(text, limit) -> str:
    """کوتاه‌کردن بدون شکستن تگ‌های HTML."""
    if len(text) <= limit:
        return text
    plain = html.unescape(re.sub(r"<[^>]+>", "", text))
    return esc(plain[: limit - 1]) + "…"


def retry_after(e) -> int:
    m = re.search(r"retry after (\d+)", str(e))
    return int(m.group(1)) if m else 0


_tl = threading.local()
_UNREACHABLE = ("bot was blocked", "user is deactivated", "chat not found", "bot can't initiate", "peer_id_invalid")


def last_send_unreachable() -> bool:
    """آیا آخرین send_file همین ترد به‌خاطر بلاک‌شدن ربات / حذف حساب مخاطب شکست خورد؟"""
    return bool(getattr(_tl, "unreachable", False))


def render_caption(f) -> str:
    n = db.node(f["node_id"])
    folder = db.path_title(f["node_id"], " ‹ ") if n else "—"
    cap = fill(
        db.get("caption_tpl"),
        name=esc(f["name"]), folder=esc(folder), size=esc(human_size(f["size"])),
        downloads=fa(f["downloads"]), bot=esc(db.get("bot_name")), caption=f["caption"] or "",
    )
    return safe_html(cap, 1000)


def send_file(chat_id, f, uid=0, count=True, retries=2) -> bool:
    kind = f["kind"]
    _tl.unreachable = False
    cap = render_caption(f)
    protect = db.flag("protect_content")
    fn = {
        "document": bot.send_document, "video": bot.send_video, "audio": bot.send_audio,
        "photo": bot.send_photo, "voice": bot.send_voice, "animation": bot.send_animation,
    }.get(kind)
    msg = None
    try:
        if kind == "video_note":
            msg = bot.send_video_note(chat_id, f["file_id"], protect_content=protect)
        elif fn:
            try:
                msg = fn(chat_id, f["file_id"], caption=cap, protect_content=protect)
            except Exception as e:
                if "parse entities" in str(e):          # قالب کپشن HTML نامعتبر دارد
                    msg = fn(chat_id, f["file_id"], caption=esc(f["name"]), protect_content=protect, parse_mode=None)
                else:
                    raise
        else:
            msg = bot.send_document(chat_id, f["file_id"], caption=cap, protect_content=protect)
    except Exception as e:
        wait = retry_after(e)
        if wait and retries:
            time.sleep(min(wait, 60) + 1)
            return send_file(chat_id, f, uid, count, retries - 1)
        log.error("send_file %s failed: %s", f["id"], e)
        _tl.unreachable = any(x in str(e).lower() for x in _UNREACHABLE)
        return False
    if count:
        db.q("UPDATE files SET downloads=downloads+1 WHERE id=?", (f["id"],))
        db.log_event(uid, "download", f["node_id"], f["id"])
    secs = db.get_int("autodelete_sec", 0, 86400)
    if secs and msg:
        db.q("INSERT OR REPLACE INTO pending_delete(chat_id,message_id,delete_at) VALUES(?,?,?)",
             (chat_id, msg.message_id, time.time() + secs))
    return True


_DEL_PERMANENT = ("message to delete not found", "message can't be deleted", "chat not found", "forbidden",
                  "bot was blocked", "user is deactivated", "message identifier is not specified")


def delete_due():
    """پیام‌هایی که زمان حذفشان رسیده (در دیتابیس می‌ماند، پس با ری‌استارت گم نمی‌شود).
    خطای موقت (قطعی شبکه، تایم‌اوت) ردیف را پاک نمی‌کند؛ بعداً دوباره تلاش می‌شود."""
    rows = db.q("SELECT * FROM pending_delete WHERE delete_at<=? ORDER BY delete_at LIMIT 100", (time.time(),), all_=True) or []
    for r in rows:
        try:
            bot.delete_message(r["chat_id"], r["message_id"])
        except Exception as e:
            if retry_after(e):          # محدودیت سرعت؛ دور بعد دوباره
                return
            tries = int(r["tries"] or 0) + 1
            if tries < 20 and not any(x in str(e).lower() for x in _DEL_PERMANENT):
                db.q("UPDATE pending_delete SET delete_at=?, tries=? WHERE chat_id=? AND message_id=?",
                     (time.time() + 30 * tries, tries, r["chat_id"], r["message_id"]))
                continue
        db.q("DELETE FROM pending_delete WHERE chat_id=? AND message_id=?", (r["chat_id"], r["message_id"]))


def _cleaner_loop():
    while True:
        try:
            delete_due()
        except Exception as e:
            log.error("autodelete: %s", e)
        time.sleep(5)


def start_cleaner():
    threading.Thread(target=_cleaner_loop, daemon=True).start()


# ------------------------------------------------------------------ عضویت اجباری
_member_ok = {}                 # (chat_id, uid) -> زمان انقضای نتیجه‌ی «عضو است»
_MEMBER_TTL = 60                # ثانیه؛ فقط نتیجه‌ی مثبت کش می‌شود تا «✅ عضو شدم» فوری کار کند


def missing_channels(uid):
    if not db.flag("join_enabled") or is_staff(uid):
        return []
    out, t = [], time.time()
    if len(_member_ok) > 20000:
        _member_ok.clear()
    for ch in db.active_channels():
        key = (ch["chat_id"], uid)
        if _member_ok.get(key, 0) > t:      # با هر کلیک برای هر کانال یک درخواست API نزنیم (کند + خطر flood)
            continue
        try:
            m = bot.get_chat_member(ch["chat_id"], uid)
            if m.status in ("left", "kicked") or (m.status == "restricted" and not getattr(m, "is_member", True)):
                out.append(ch)
            else:
                _member_ok[key] = t + _MEMBER_TTL
        except Exception as e:      # ربات در کانال ادمین نیست؛ کاربر را قفل نمی‌کنیم
            log.warning("join check failed for %s: %s", ch["chat_id"], e)
    return out


def join_markup(channels):
    kb = types.InlineKeyboardMarkup(row_width=1)
    for ch in channels:
        url = ch["link"] or (f"https://t.me/{ch['username']}" if ch["username"] else "")
        label = f"📢 عضویت در {clip(ch['title'] or ch['username'] or 'کانال', 28)}"
        if url:
            kb.add(types.InlineKeyboardButton(label, url=url))
    kb.add(types.InlineKeyboardButton("✅ عضو شدم", callback_data="u:jc"))
    return kb
