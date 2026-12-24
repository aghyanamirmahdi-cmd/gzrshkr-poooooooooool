# -*- coding: utf-8 -*-
"""
حامی مطالعاتی (والدین).

• دانش‌آموز از «👤 پروفایل من» یک لینک دعوتِ یک‌بارمصرف (۲۴ ساعته) می‌سازد و برای والدش می‌فرستد.
• والد لینک را با تلگرام خودش باز می‌کند و با دکمه‌ی «ارسال شماره» شماره‌ی همان حساب را می‌فرستد.
• اگر فرزند برای دیروز گزارشی ثبت نکرده باشد (یا همه‌چیز صفر باشد)، ساعت ۱۰ صبح برای والد پیام می‌رود.
• شماره رمزشده (PHONE_ENC_KEY) ذخیره می‌شود و همه‌جا فقط پوشیده (0912•••4567) نمایش داده می‌شود.
• پیامک هزینه دارد، پس فقط برای بی‌مطالعگیِ چندروزه می‌رود: پیش‌فرض روز ۳ و ۶، برای هر فرزند
  فقط به یک والد، با سقف ۳۰ روزه. با دوباره درس خواندن، شمارش از نو شروع می‌شود.
• هر دو طرف می‌توانند اتصال را قطع کنند.
• والد عضو ربات حساب نمی‌شود (در users ثبت نمی‌شود و یادآوری و سرزنش نمی‌گیرد).
"""
import html
import secrets
import time
from datetime import date, timedelta

from telebot import types

import bot_core as core
import sms_reminder as sms

PAYLOAD = "sup_"
MAX_SUPPORTERS = 2
INVITE_SECONDS = 24 * 3600
SEND_FROM, SEND_UNTIL = "10:00", "22:00"
BTN_CONTACT = "📲 ارسال شماره‌ی من و تأیید"
BTN_CANCEL = "❌ انصراف از حمایت"
BTN_PROFILE = "👨‍👩‍👧 حامی مطالعاتی (والدین)"
_STATE = "sup_contact"
_HEADERS = ["child_id", "parent_id", "parent_name", "phone_mask", "created_at", "last_sent",
            "phone_enc", "sms_ref", "sms_stage", "sms_log"]


def init_tables(db_exec):
    db_exec("""CREATE TABLE IF NOT EXISTS supporters (
        child_id INTEGER NOT NULL, parent_id INTEGER NOT NULL, parent_name TEXT DEFAULT '',
        phone_mask TEXT DEFAULT '', created_at TEXT DEFAULT '', last_sent TEXT DEFAULT '',
        PRIMARY KEY (child_id, parent_id))""")
    have = [r["name"] for r in db_exec("PRAGMA table_info(supporters)", fetchall=True)]
    for col, kind in (("phone_enc", "TEXT DEFAULT ''"), ("sms_ref", "TEXT DEFAULT ''"),
                      ("sms_stage", "INTEGER DEFAULT 0"), ("sms_log", "TEXT DEFAULT ''")):
        if col not in have:
            db_exec(f"ALTER TABLE supporters ADD COLUMN {col} {kind}")
    db_exec("""CREATE TABLE IF NOT EXISTS supporter_invites (
        child_id INTEGER PRIMARY KEY, token TEXT NOT NULL, expires_at REAL NOT NULL)""")


# ---------------- داده ----------------
def parents_of(child: int) -> list:
    return core.db_exec("SELECT * FROM supporters WHERE child_id=? ORDER BY created_at, parent_id",
                        (child,), fetchall=True) or []


def children_of(parent: int) -> list:
    return core.db_exec("SELECT * FROM supporters WHERE parent_id=? ORDER BY created_at, child_id",
                        (parent,), fetchall=True) or []


def remove_link(child: int, parent: int) -> bool:
    if not core.db_exec("SELECT 1 FROM supporters WHERE child_id=? AND parent_id=?", (child, parent), fetchone=True):
        return False
    core.db_exec("DELETE FROM supporters WHERE child_id=? AND parent_id=?", (child, parent))
    return True


def delete_user(uid: int):
    core.db_exec("DELETE FROM supporters WHERE child_id=? OR parent_id=?", (uid, uid))
    core.db_exec("DELETE FROM supporter_invites WHERE child_id=?", (uid,))


def new_invite(child: int) -> str:
    """هر بار لینک تازه؛ لینک قبلی باطل می‌شود."""
    token = secrets.token_urlsafe(16)
    core.db_exec("INSERT OR REPLACE INTO supporter_invites (child_id, token, expires_at) VALUES (?, ?, ?)",
                 (child, token, time.time() + INVITE_SECONDS))
    return token


def invite_child(token: str):
    row = core.db_exec("SELECT child_id FROM supporter_invites WHERE token=? AND expires_at>?",
                       (token, time.time()), fetchone=True)
    return int(row["child_id"]) if row else None


def mask_phone(raw: str) -> str:
    d = "".join(c for c in str(raw or "") if c.isdigit())
    if d.startswith("98") and len(d) == 12:
        d = "0" + d[2:]
    return f"{d[:4]}•••{d[-4:]}" if len(d) >= 9 else "•••"


def _encrypt(child: int, parent: int, raw: str) -> str:
    """خالی = پیامک ممکن نیست (کلید نیست یا شماره ایرانی نیست)."""
    f, phone = sms._fernet(), sms.normalize_phone(raw)
    if not f or not phone:
        return ""
    return sms.PREFIX + f.encrypt(f"{parent}:{child}:{phone}".encode()).decode()


def _phone(row):
    f, token = sms._fernet(), row["phone_enc"] or ""
    if not f or not token.startswith(sms.PREFIX):
        return None
    try:
        parent, child, phone = f.decrypt(token[len(sms.PREFIX):].encode()).decode().split(":", 2)
    except Exception:
        return None
    return phone if (parent, child) == (str(row["parent_id"]), str(row["child_id"])) else None


def _child_name(uid: int) -> str:
    u = core.get_user(uid)
    name = " ".join(filter(None, [u["first_name"], u["last_name"]])) if u else ""
    return html.escape(name.strip() or "فرزند شما", quote=False)


def _send(uid: int, text: str, **kwargs) -> bool:
    try:
        core.bot.send_message(uid, text, parse_mode="HTML", **kwargs)
        return True
    except Exception as e:                 # مثلاً ربات را بلاک کرده
        print(f"[supporter] send: {type(e).__name__}")
        return False


# ---------------- نماها ----------------
def child_view(uid: int):
    links = parents_of(uid)
    text = ("👨‍👩‍👧 <b>حامی مطالعاتی</b>\n\n"
            "والدینت می‌توانند حامی مطالعه‌ات باشند: اگر برای یک روز گزارشی ثبت نکنی (یا همه‌چیز صفر باشد)، "
            "فردای آن روز ساعت ۱۰ صبح به آن‌ها پیام تلگرامی می‌رود. اگر چند روز پشت‌سرهم مطالعه ثبت نکنی، "
            "ممکن است پیامک هم برود. متن گزارش‌هایت برایشان فرستاده نمی‌شود.\n\n")
    kb = types.InlineKeyboardMarkup(row_width=1)
    if links:
        text += "<b>حامی‌های متصل:</b>\n" + "\n".join(
            f"• {html.escape(r['parent_name'] or 'حامی', quote=False)} — <code>{r['phone_mask']}</code>"
            + (" 📱" if r["phone_enc"] else "") for r in links)
        for r in links:
            kb.add(types.InlineKeyboardButton(f"🗑 قطع اتصال {r['parent_name'] or r['phone_mask']}",
                                              callback_data=f"sp:del:{r['parent_id']}"))
    else:
        text += "هنوز کسی متصل نیست."
    if len(links) < MAX_SUPPORTERS:
        kb.add(types.InlineKeyboardButton("➕ ساخت لینک دعوت برای والد", callback_data="sp:new"))
    return text, kb


def parent_view(uid: int):
    links = children_of(uid)
    if not links:
        return "الان حامی مطالعاتیِ کسی نیستید.", None
    kb = types.InlineKeyboardMarkup(row_width=1)
    for r in links:
        kb.add(types.InlineKeyboardButton("🔕 قطع پیام‌های این فرزند", callback_data=f"sp:stop:{r['child_id']}"))
    names = "\n".join(f"• {_child_name(int(r['child_id']))}" for r in links)
    if len(links) > 1:
        for row, r in zip(kb.keyboard, links):
            u = core.get_user(int(r["child_id"]))
            _set_text(row[0], f"🔕 قطع پیام‌های {(u['first_name'] if u else '') or r['child_id']}")
    return (f"👨‍👩‍👧 <b>شما حامی مطالعاتی هستید</b>\n\n{names}\n\n"
            "اگر می‌خواهید خودتان هم از ربات استفاده کنید، /help را بزنید."), kb


def _set_text(button, text: str):
    if isinstance(button, dict):
        button["text"] = text
    else:
        button.text = text


# ---------------- پیام روزانه ----------------
def _missed(report_date: str) -> dict:
    """{child_id: متن وضعیت}؛ همان معافیت‌های سرزنش شبانه (محروم، مهلت، تازه‌وارد، بدون دسترسی)."""
    result = {int(u["user_id"]): (f"{core._fa_num(n)} روز پشت‌سرهم است که گزارش مطالعه ثبت نکرده"
                                  if n > 1 else "دیروز گزارش مطالعه‌ای ثبت نکرده")
              for u, n in core._scold_targets(report_date)
              if n > 1 or not _diligent(int(u["user_id"]), report_date)}
    rows = core.db_exec("""SELECT user_id FROM reports WHERE report_date=? AND COALESCE(study_hours,0)=0
        AND COALESCE(tests_count,0)=0 AND COALESCE(pages_count,0)=0
        AND COALESCE(hide_tests,0)=0 AND COALESCE(hide_pages,0)=0""", (report_date,), fetchall=True) or []
    for r in rows:
        uid = int(r["user_id"])
        if core.is_allowed(uid) and not core.is_banned(uid) and not core.is_staff(uid):
            result[uid] = "دیروز در گزارشش هیچ مطالعه‌ای ثبت نکرده"
    return result


def _diligent(uid: int, report_date: str) -> bool:
    """۵ روز یا بیشتر از ۷ روز قبلش درس خوانده؛ یک روز جا انداختن برای والدین خبر نیست."""
    since = (date.fromisoformat(report_date) - timedelta(days=7)).isoformat()
    row = core.db_exec("""SELECT COUNT(*) AS c FROM reports WHERE user_id=? AND report_date>=? AND report_date<?
        AND (study_hours>0 OR tests_count>0 OR pages_count>0)""", (uid, since, report_date), fetchone=True)
    return row["c"] >= 5


def send_parent_sms(links: list, today: date):
    """فقط موارد ضروری؛ برای هر فرزند حداکثر یک پیامک در روز و فقط به اولین والدِ دارای شماره."""
    if not sms.parent_sms_on() or not sms.ready("PARENT"):
        return
    yesterday, days_plan, done = today - timedelta(days=1), sms.parent_days(), set()
    month_ago = (today - timedelta(days=30)).isoformat()
    for r in links:
        child = int(r["child_id"])
        phone = _phone(r)
        if child in done or not phone:
            continue
        done.add(child)
        if not core.is_allowed(child) or core.is_banned(child) or core.is_staff(child):
            continue
        user = core.get_user(child)
        if not user or str(user["grace_until"] or "")[:10] >= yesterday.isoformat():
            continue
        since = str(r["created_at"])[:10]
        if sms.inactive_days(child, since, today) <= 0:          # امروز درس خوانده؛ پیامک لازم نیست
            continue
        missed = sms.inactive_days(child, since, yesterday)
        ref = (yesterday - timedelta(days=missed)).isoformat()      # آخرین روز مطالعه (یا روز اتصال)
        sent_stage = int(r["sms_stage"] or 0) if r["sms_ref"] == ref else 0
        stage = sum(1 for n in days_plan if n <= missed)
        log = [d for d in (r["sms_log"] or "").split(",") if d > month_ago]
        if stage <= sent_stage or len(log) >= sms.parent_month_cap():
            continue
        name = (user["first_name"] or "").strip() or "فرزند شما"
        if sms._post(phone, "PARENT", {"NAME": name, "DAYS": missed})[0]:      # ناموفق = فردا دوباره
            core.db_exec("UPDATE supporters SET sms_ref=?, sms_stage=?, sms_log=? WHERE child_id=? AND parent_id=?",
                         (ref, stage, ",".join(log + [today.isoformat()]), child, int(r["parent_id"])))


def send_daily(current=None):
    current = current or core.now()
    if not SEND_FROM <= current.strftime("%H:%M") < SEND_UNTIL:
        return
    today = current.date()
    if core.get_setting("supporter_sent_date") == today.isoformat():
        return
    core.set_setting("supporter_sent_date", today.isoformat())
    day = (today - timedelta(days=1)).isoformat()
    links = core.db_exec("SELECT * FROM supporters ORDER BY created_at, parent_id", fetchall=True) or []
    if not links:
        return
    send_parent_sms(links, today)
    missed = _missed(day)
    for r in links:
        child, parent = int(r["child_id"]), int(r["parent_id"])
        # کسی که بعد از آن روز وصل شده، درباره‌ی قبل از اتصال پیام نمی‌گیرد
        if child not in missed or r["last_sent"] == day or str(r["created_at"])[:10] > day:
            continue
        core.db_exec("UPDATE supporters SET last_sent=? WHERE child_id=? AND parent_id=?", (day, child, parent))
        kb = types.InlineKeyboardMarkup()
        kb.add(types.InlineKeyboardButton("🔕 قطع این پیام‌ها", callback_data=f"sp:stop:{child}"))
        _send(parent, f"📚 <b>خبر مطالعه</b>\n\n{_child_name(child)} {missed[child]}.\n\n"
                      "یک احوال‌پرسی مهربان و بدون سرزنش می‌تواند کمکش کند دوباره شروع کند 🌱", reply_markup=kb)
        time.sleep(0.05)


# ---------------- بک‌آپ ----------------
def add_sheets(wb):
    ws = wb.create_sheet("supporters")
    ws.append(_HEADERS)
    for r in core.db_exec("SELECT * FROM supporters", fetchall=True) or []:
        ws.append([r[h] for h in _HEADERS])


def restore_sheets(wb, merge: bool):
    if "supporters" not in wb.sheetnames:
        return
    ws = wb["supporters"]
    header = [c.value for c in ws[1]]
    if not merge:
        core.db_exec("DELETE FROM supporters")
    for row in ws.iter_rows(min_row=2, values_only=True):
        rec = dict(zip(header, row))
        try:
            ids = [int(rec["child_id"]), int(rec["parent_id"])]
        except (KeyError, TypeError, ValueError):
            continue
        vals = {h: str(rec.get(h) or "") for h in _HEADERS[2:]}
        if vals["phone_enc"] and not vals["phone_enc"].startswith(sms.PREFIX):
            vals["phone_enc"] = ""                  # متن ساده هرگز وارد دیتابیس نمی‌شود
        vals["sms_stage"] = core.safe_int(vals["sms_stage"], 0)
        core.db_exec(f"INSERT OR IGNORE INTO supporters ({','.join(_HEADERS)}) "
                     f"VALUES ({','.join('?' * len(_HEADERS))})", tuple(ids + list(vals.values())))


# ---------------- هندلرها ----------------
def register(bot):
    """باید قبل از /start عمومی و هندلرهای دیگرِ «ارسال مخاطب» ثبت شود."""
    def payload(m) -> str:
        parts = (m.text or "").split(maxsplit=1)
        return parts[1].strip() if len(parts) == 2 else ""

    def invite_start(m):
        return m.chat.type == "private" and payload(m).startswith(PAYLOAD)

    def parent_start(m):
        # والدی که کاربر ربات نیست و /start ساده می‌زند (مثلاً بعد از آپدیت)
        uid = m.from_user.id
        return (m.chat.type == "private" and not payload(m) and bool(children_of(uid))
                and not core.is_staff(uid) and not core.user_exists(uid))

    def waiting(m) -> bool:
        if m.chat.type != "private":
            return False
        st = core.get_state(m.from_user.id)
        return bool(st) and st["state"] == _STATE

    @bot.message_handler(commands=["start"], func=invite_start)
    def on_invite(message):
        uid = message.from_user.id
        child = invite_child(payload(message)[len(PAYLOAD):])
        if child is None:
            bot.send_message(uid, "⛔ این لینک دعوت معتبر نیست یا منقضی شده. از فرزندتان لینک تازه بگیرید.")
            return
        if child == uid:
            bot.send_message(uid, "این لینک باید با تلگرام خودِ والدت باز شود؛ آن را برایش بفرست.")
            return
        core.set_state(uid, _STATE, {"token": payload(message)[len(PAYLOAD):]})
        kb = types.ReplyKeyboardMarkup(resize_keyboard=True, one_time_keyboard=True)
        kb.row(types.KeyboardButton(BTN_CONTACT, request_contact=True))
        kb.row(BTN_CANCEL)
        _send(uid, f"👋 <b>{_child_name(child)}</b> از شما خواسته حامی مطالعاتی‌اش باشید.\n\n"
                   "اگر روزی گزارش مطالعه ثبت نکند، فردایش ساعت ۱۰ صبح به شما خبر می‌دهیم.\n"
                   "اگر چند روز پشت‌سرهم ثبت نکند، ممکن است به همین شماره پیامک هم بفرستیم.\n"
                   "برای تأیید، دکمه‌ی زیر را بزنید. شماره رمزشده ذخیره می‌شود "
                   "و هر وقت بخواهید می‌توانید اتصال را قطع کنید.", reply_markup=kb)

    @bot.message_handler(commands=["start"], func=parent_start)
    def on_parent_start(message):
        text, kb = parent_view(message.from_user.id)
        _send(message.from_user.id, text, reply_markup=kb)

    @bot.message_handler(func=waiting, content_types=["contact", "text"])
    def on_answer(message):
        uid = message.from_user.id
        remove = types.ReplyKeyboardRemove()
        if (message.text or "").strip() == BTN_CANCEL:
            core.clear_state(uid)
            bot.send_message(uid, "باشد؛ اتصالی ساخته نشد.", reply_markup=remove)
            return
        contact = getattr(message, "contact", None)
        if not contact:
            bot.send_message(uid, f"برای تأیید «{BTN_CONTACT}» را بزنید.")
            return
        if contact.user_id != uid or getattr(message, "forward_date", None):
            bot.send_message(uid, "⛔ فقط شماره‌ی همین حساب تلگرامِ خودتان پذیرفته می‌شود؛ از دکمه‌ی پایین استفاده کنید.")
            return
        st = core.get_state(uid)
        child = invite_child(st["data"].get("token", ""))
        core.clear_state(uid)
        if child is None or child == uid:
            bot.send_message(uid, "⛔ لینک دعوت منقضی شده. از فرزندتان لینک تازه بگیرید.", reply_markup=remove)
            return
        others = [r for r in parents_of(child) if int(r["parent_id"]) != uid]
        if len(others) >= MAX_SUPPORTERS:
            bot.send_message(uid, "⛔ ظرفیت حامی‌های این کاربر پر است.", reply_markup=remove)
            return
        name = (message.from_user.first_name or "حامی")[:40]
        mask = mask_phone(contact.phone_number)
        core.db_exec("""INSERT OR REPLACE INTO supporters
            (child_id, parent_id, parent_name, phone_mask, created_at, phone_enc) VALUES (?, ?, ?, ?, ?, ?)""",
                     (child, uid, name, mask, core.dt_str(), _encrypt(child, uid, contact.phone_number)))
        core.db_exec("DELETE FROM supporter_invites WHERE child_id=?", (child,))      # لینک یک‌بارمصرف است
        bot.send_message(uid, "✅ ثبت شد. از این به بعد حامی مطالعاتی هستید 🌱", reply_markup=remove)
        text, kb = parent_view(uid)
        _send(uid, text, reply_markup=kb)
        _send(child, f"✅ <b>{html.escape(name, quote=False)}</b> (<code>{mask}</code>) حامی مطالعاتی تو شد.\n"
                     f"اگر او را نمی‌شناسی، از «{core.SETTINGS_BUTTONS['profile']}» ← «{BTN_PROFILE}» اتصال را قطع کن.")

    @bot.callback_query_handler(func=lambda c: (c.data or "").startswith("sp:"))
    def on_callback(call):
        uid = call.from_user.id
        if call.message.chat.type != "private":
            bot.answer_callback_query(call.id)
            return
        _, action, *rest = call.data.split(":")
        other = int(rest[0]) if rest and rest[0].isdigit() else 0

        if action == "stop":                      # سمت والد
            if remove_link(other, uid):
                bot.answer_callback_query(call.id, "✅ قطع شد.")
                _send(uid, "✅ دیگر پیامی درباره‌ی این فرزند نمی‌گیرید.")
                _send(other, "ℹ️ یکی از حامی‌های مطالعاتی‌ات اتصالش را قطع کرد.")
            else:
                bot.answer_callback_query(call.id, "قبلاً قطع شده است.")
            return

        if not core.is_staff(uid) and (not core.is_allowed(uid) or core.is_banned(uid)):
            bot.answer_callback_query(call.id, "⛔ دسترسی ندارید.", show_alert=True)
            return
        bot.answer_callback_query(call.id)
        if action == "new":
            if len(parents_of(uid)) >= MAX_SUPPORTERS:
                bot.send_message(uid, f"حداکثر {MAX_SUPPORTERS} حامی می‌توانی داشته باشی.")
                return
            link = f"https://t.me/{bot.get_me().username}?start={PAYLOAD}{new_invite(uid)}"
            _send(uid, "📨 پیام زیر را برای پدر یا مادرت بفرست. لینک ۲۴ ساعت اعتبار دارد و فقط یک بار کار می‌کند.")
            _send(uid, f"سلام! لطفاً حامی مطالعاتی من شو. این لینک را با تلگرام خودت باز کن:\n{link}",
                  disable_web_page_preview=True)
            return
        if action == "del" and remove_link(uid, other):
            _send(other, f"ℹ️ {_child_name(uid)} اتصال حامی مطالعاتی را قطع کرد.")
        text, kb = child_view(uid)
        _send(uid, text, reply_markup=kb)
