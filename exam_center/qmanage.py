# -*- coding: utf-8 -*-
"""مدیریت سوال‌ها از داخل ربات: مرور، جست‌وجو، ویرایش، حذف و بازگردانی (ادمین و مالک، چت خصوصی).

همه‌ی سوال‌ها را پوشش می‌دهد، چه از data/ آمده باشند چه از داخل ربات.
حذف «نرم» است: ردیف می‌ماند (تا کارنامه‌ها خراب نشوند و با روشن شدن دوباره‌ی ربات از data/ برنگردد)
و در جدول deleted_questions علامت می‌خورد.
"""
import html
import io
import threading
import time

from .catalog import CHAPTER_TITLES, chapter_label, resolve_chapter
from .import_questions import norm_text, sync_exams, text_hash
from .qbank import owner_ids
from .service import REPORT_REASONS

STATE = "exam_qedit"
PAGE = 5
BACKUP_DELAY = 30

# فیلد → (نام فارسی، حداقل طول، حداکثر طول)
TEXT_FIELDS = {
    "text": ("متن سوال", 10, 1500),
    "option_1": ("گزینه ۱", 1, 500), "option_2": ("گزینه ۲", 1, 500),
    "option_3": ("گزینه ۳", 1, 500), "option_4": ("گزینه ۴", 1, 500),
    "explanation": ("پاسخ تشریحی", 0, 4000),
    "topic": ("مبحث", 0, 120),
}
LEVELS = {1: "آسان", 2: "متوسط", 3: "سخت"}
STATUS = {"on": "🟢 فعال", "off": "⚪️ غیرفعال"}
# ستون‌های خروجی اکسل؛ همان فایل از «بانک سوال» دوباره قابل آپلود است
EXPORT_HEADER = ["id", "subject", "book", "chapter_no", "chapter_title", "topic", "difficulty", "question",
                 "option_1", "option_2", "option_3", "option_4", "correct_option", "explanation", "tags"]
# نام عملِ گروهی → توضیح
BULK = {"off": "غیرفعال شدن", "on": "فعال شدن", "del": "حذف", "res": "بازگردانی",
        "d1": "تغییر سطح به آسان", "d2": "تغییر سطح به متوسط", "d3": "تغییر سطح به سخت"}


def editor_ids() -> set:
    from config import ADMIN_IDS
    return owner_ids() | set(ADMIN_IDS)


def _rows(conn, lock, sql, params=()):
    with lock:
        cur = conn.execute(sql, params)
        names = [d[0] for d in cur.description]
        return [dict(zip(names, r)) for r in cur.fetchall()]


def get_question(conn, lock, qid: int):
    got = _rows(conn, lock, "SELECT q.*, d.question_id IS NOT NULL AS deleted FROM questions q "
                            "LEFT JOIN deleted_questions d ON d.question_id=q.id WHERE q.id=?", (qid,))
    return got[0] if got else None


def _filter(chapter_no=None, search=None, deleted=False, difficulty=None, status=None, reported=False):
    where = ["q.id %s (SELECT question_id FROM deleted_questions)" % ("IN" if deleted else "NOT IN")]
    params = []
    if chapter_no is not None:
        where.append("q.chapter_no=?")
        params.append(chapter_no)
    if search:
        cols = ("external_id", "text", "option_1", "option_2", "option_3", "option_4", "topic")
        where.append("(" + " OR ".join(f"instr(lower(q.{c}), lower(?))>0" for c in cols) + ")")
        params += [norm_text(search)] * len(cols)
    if difficulty:
        where.append("q.difficulty=?")
        params.append(difficulty)
    if status:
        where.append("q.is_active=?")
        params.append(int(status == "on"))
    if reported:
        where.append("q.id IN (SELECT question_id FROM question_reports)")
    return "FROM questions q WHERE " + " AND ".join(where), params


def find_questions(conn, lock, chapter_no=None, search=None, deleted=False, page=0, **more):
    """(تعداد کل، ردیف‌های همین صفحه)."""
    base, params = _filter(chapter_no, search, deleted, **more)
    total = _rows(conn, lock, "SELECT COUNT(*) AS n " + base, params)[0]["n"]
    rows = _rows(conn, lock, "SELECT q.id, q.text, q.is_active " + base + " ORDER BY q.id LIMIT ? OFFSET ?",
                 params + [PAGE, page * PAGE])
    return total, rows


def matching_ids(conn, lock, **filters) -> list:
    base, params = _filter(**filters)
    return [r["id"] for r in _rows(conn, lock, "SELECT q.id " + base + " ORDER BY q.id", params)]


def set_active(conn, lock, ids: list, active: bool) -> int:
    """فعال/غیرفعال کردن؛ سوال‌های حذف‌شده دست نمی‌خورند."""
    with lock:
        try:
            n = conn.executemany(
                "UPDATE questions SET is_active=?, updated_at=? WHERE id=? AND is_active<>? "
                "AND id NOT IN (SELECT question_id FROM deleted_questions)",
                [(int(active), int(time.time()), i, int(active)) for i in ids]).rowcount
            sync_exams(conn)
            conn.commit()
        except Exception:
            conn.rollback()
            raise
    return n


def bulk(conn, lock, ids: list, action: str) -> int:
    """عمل گروهی؛ تعداد سوال‌های تغییرکرده."""
    if action in ("on", "off"):
        return set_active(conn, lock, ids, action == "on")
    if action == "del":
        return sum(delete_question(conn, lock, i) for i in ids)
    if action == "res":
        return sum(restore_question(conn, lock, i) for i in ids)
    level = int(action[1:])
    return sum(not update_question(conn, lock, i, "difficulty", level) for i in ids)


def question_stats(conn, lock, qid: int) -> dict:
    a = _rows(conn, lock, "SELECT COUNT(*) AS n, COALESCE(SUM(is_correct), 0) AS ok FROM attempt_answers "
                          "WHERE question_id=? AND is_correct IS NOT NULL", (qid,))[0]
    reports = _rows(conn, lock, "SELECT reason, COUNT(*) AS n FROM question_reports WHERE question_id=? "
                                "GROUP BY reason", (qid,))
    return {"answered": a["n"], "correct": a["ok"], "reports": {r["reason"]: r["n"] for r in reports}}


def clear_reports(conn, lock, qid: int) -> int:
    with lock:
        n = conn.execute("DELETE FROM question_reports WHERE question_id=?", (qid,)).rowcount
        conn.commit()
    return n


def bank_summary(conn, lock) -> dict:
    live = "id NOT IN (SELECT question_id FROM deleted_questions)"
    return _rows(conn, lock, f"""SELECT
        SUM({live} AND is_active=1) AS active, SUM({live} AND is_active=0) AS inactive,
        SUM({live} AND difficulty=1) AS d1, SUM({live} AND difficulty=2) AS d2, SUM({live} AND difficulty=3) AS d3,
        SUM({live} AND explanation='') AS no_expl, SUM(NOT ({live})) AS deleted,
        SUM({live} AND id IN (SELECT question_id FROM question_reports)) AS reported
        FROM questions""")[0]


def export_xlsx(conn, lock, ids: list) -> bytes:
    from openpyxl import Workbook
    from excel_safety import neutralize
    wb = Workbook()
    ws = wb.active
    ws.sheet_view.rightToLeft = True
    ws.append(EXPORT_HEADER)
    wanted = set(ids)
    for q in _rows(conn, lock, "SELECT * FROM questions ORDER BY id"):
        if q["id"] in wanted:
            q.update(id=q["external_id"], question=q["text"], correct_option=q["correct_index"] + 1)
            ws.append([q[c] for c in EXPORT_HEADER])
    neutralize(wb)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def update_question(conn, lock, qid: int, field: str, value) -> str:
    """یک فیلد را عوض می‌کند؛ متن خطا برمی‌گرداند (خالی = موفق)."""
    q = get_question(conn, lock, qid)
    if not q or q["deleted"]:
        return "سوال پیدا نشد."
    changes = {}
    if field in TEXT_FIELDS:
        label, low, high = TEXT_FIELDS[field]
        value = norm_text(value)
        if not low <= len(value) <= high:
            return f"طول {label} باید بین {low} و {high} نویسه باشد."
        changes[field] = value
    elif field in ("correct_index", "difficulty"):
        allowed = range(4) if field == "correct_index" else LEVELS
        if value not in allowed:
            return "مقدار نامعتبر است."
        changes[field] = value
    elif field == "chapter_no":
        raw = str(value).strip()
        _, key = resolve_chapter(q["subject"], int(raw)) if raw.isdecimal() else (None, None)
        if key is None:
            return "این شماره‌ی فصل برای درسِ این سوال وجود ندارد."
        changes = {"chapter_no": key, "chapter_title": CHAPTER_TITLES.get(key, "")}
    else:
        return "این فیلد قابل ویرایش نیست."

    new = {**q, **changes}
    options = [new[f"option_{i}"] for i in range(1, 5)]
    if len({o.lower() for o in options}) != 4:
        return "گزینه‌ها باید با هم متفاوت باشند."
    if field == "text" or field.startswith("option_"):
        changes["text_hash"] = text_hash(new["text"], options)
        if _rows(conn, lock, "SELECT 1 FROM questions WHERE text_hash=? AND id<>?", (changes["text_hash"], qid)):
            return "سوالی با همین متن و گزینه‌ها از قبل در بانک هست."
    with lock:
        try:
            sets = ", ".join(f"{k}=?" for k in changes)
            conn.execute(f"UPDATE questions SET {sets}, updated_at=? WHERE id=?",
                         [*changes.values(), int(time.time()), qid])
            if field == "chapter_no":
                sync_exams(conn)
            conn.commit()
        except Exception:
            conn.rollback()
            raise
    return ""


def delete_question(conn, lock, qid: int) -> bool:
    with lock:
        try:
            n = conn.execute("INSERT OR IGNORE INTO deleted_questions (question_id, was_active, deleted_at) "
                             "SELECT id, is_active, ? FROM questions WHERE id=?", (int(time.time()), qid)).rowcount
            if n:
                conn.execute("UPDATE questions SET is_active=0 WHERE id=?", (qid,))
            conn.commit()
        except Exception:
            conn.rollback()
            raise
    return bool(n)


def restore_question(conn, lock, qid: int) -> bool:
    with lock:
        try:
            got = conn.execute("SELECT was_active FROM deleted_questions WHERE question_id=?", (qid,)).fetchone()
            if got:
                conn.execute("UPDATE questions SET is_active=? WHERE id=?", (got[0], qid))
                conn.execute("DELETE FROM deleted_questions WHERE question_id=?", (qid,))
                sync_exams(conn)
            conn.commit()
        except Exception:
            conn.rollback()
            raise
    return bool(got)


def register_qmanage(bot, conn, lock) -> None:
    from telebot import types
    import bot_core

    sessions = {}              # در حافظه: uid → {chapter, search, deleted, page, qid, field}
    timer = [None]

    def schedule_backup():
        # چند ویرایش پشت سر هم فقط یک بک‌آپ بسازند
        if timer[0]:
            timer[0].cancel()
        timer[0] = threading.Timer(BACKUP_DELAY, bot_core.send_auto_backup)
        timer[0].daemon = True
        timer[0].start()

    def kb(rows):
        k = types.InlineKeyboardMarkup()
        for r in rows:
            k.row(*[types.InlineKeyboardButton(t, callback_data="qe:" + d) for t, d in r])
        return k

    def say(chat, text, rows=None):
        bot.send_message(chat, text, reply_markup=kb(rows) if rows else None, parse_mode="HTML")

    def session(uid):
        s = sessions.setdefault(uid, {"page": 0})
        s.setdefault("filters", {})
        return s

    def browse(chat, uid, **filters):
        """فهرست تازه با فیلترهای داده‌شده."""
        session(uid).update(filters=filters, page=0)
        show_list(chat, uid)

    def home(chat, uid):
        bot_core.set_state(uid, STATE, {})
        sessions.pop(uid, None)
        say(chat, "✏️ <b>ویرایش و حذف سوال‌ها</b>\nیک فصل را انتخاب کن، یا بخشی از متن سوال یا شناسه‌اش را بفرست.",
            [[("📚 فصل‌ها", "chs"), ("🗂 همه‌ی سوال‌ها", "all")],
             [("⚠️ گزارش‌شده‌ها", "rep"), ("⚪️ غیرفعال‌ها", "off")],
             [("📊 آمار", "sum"), ("🗑 حذف‌شده‌ها", "bin")], [("✖️ خروج", "exit")]])

    def describe(f):
        parts = []
        if f.get("deleted"):
            parts.append("🗑 حذف‌شده‌ها")
        if f.get("reported"):
            parts.append("⚠️ گزارش‌شده‌ها")
        if f.get("chapter_no") is not None:
            parts.append(chapter_label(f["chapter_no"]))
        if f.get("difficulty"):
            parts.append(LEVELS[f["difficulty"]])
        if f.get("status"):
            parts.append(STATUS[f["status"]])
        if f.get("search"):
            parts.append("جست‌وجو: " + html.escape(f["search"][:60]))
        return " • ".join(parts) or "همه‌ی سوال‌ها"

    def show_list(chat, uid):
        s = session(uid)
        f = s["filters"]
        total, rows = find_questions(conn, lock, page=s["page"], **f)
        if not rows and s["page"]:
            s["page"] = max(0, (total - 1) // PAGE)
            total, rows = find_questions(conn, lock, page=s["page"], **f)
        lines = [f"<b>{describe(f)}</b> • {total} سوال • صفحه‌ی {s['page'] + 1}"]
        buttons = []
        for n, r in enumerate(rows, s["page"] * PAGE + 1):
            mark = "" if r["is_active"] or f.get("deleted") else "⚪️ "
            lines.append(f"\n<b>{n})</b> {mark}{html.escape(r['text'][:200])}")
            buttons.append((str(n), f"v:{r['id']}"))
        nav = ([("◀️ قبلی", "pg:-1")] if s["page"] else []) + (
            [("بعدی ▶️", "pg:1")] if (s["page"] + 1) * PAGE < total else [])
        extra = []
        if total:
            extra.append([("🧰 عملیات گروهی", "bulk"), ("📤 خروجی اکسل", "xls")])
        if not f.get("deleted"):
            extra.append([("🔎 فیلتر", "flt")])
        say(chat, "\n".join(lines), [x for x in (buttons, nav) if x] + extra + [[("🏠 منوی ویرایش", "home")]])

    def show_question(chat, uid, qid):
        q = get_question(conn, lock, qid)
        if not q:
            return say(chat, "سوال پیدا نشد.")
        status = "🗑 حذف‌شده" if q["deleted"] else ("🟢 فعال" if q["is_active"] else "⚪️ غیرفعال")
        lines = [f"<code>{html.escape(q['external_id'])}</code> • {status}",
                 f"{chapter_label(q['chapter_no'])} • {LEVELS[q['difficulty']]} • {html.escape(q['topic'])}",
                 "", html.escape(q["text"]), ""]
        lines += [("✅ " if i == q["correct_index"] else "▫️ ") + f"{i + 1}) " + html.escape(q[f"option_{i + 1}"])
                  for i in range(4)]
        stats = question_stats(conn, lock, qid)
        if stats["answered"]:
            lines.append(f"\n📊 {stats['answered']} پاسخ • {round(100 * stats['correct'] / stats['answered'])}٪ درست")
        if stats["reports"]:
            lines.append("⚠️ " + " • ".join(f"{REPORT_REASONS.get(k, k)}: {n}" for k, n in stats["reports"].items()))
        say(chat, "\n".join(lines))
        if q["deleted"]:
            rows = [[("♻️ بازگردانی", f"res:{qid}")]]
        else:
            rows = [[("📝 متن سوال", f"e:{qid}:text"), ("🎯 پاسخ درست", f"cor:{qid}")],
                    [(f"گزینه {i}", f"e:{qid}:option_{i}") for i in range(1, 5)],
                    [("💬 تشریحی", f"e:{qid}:explanation"), ("🏷 مبحث", f"e:{qid}:topic")],
                    [("📚 فصل", f"e:{qid}:chapter_no"), ("📶 سطح", f"lvl:{qid}")],
                    [("⚪️ غیرفعال کن" if q["is_active"] else "🟢 فعال کن",
                      f"act:{qid}:{0 if q['is_active'] else 1}"), ("🗑 حذف", f"del:{qid}")]]
            if stats["reports"]:
                rows.append([("✅ رسیدگی شد (پاک کردن گزارش‌ها)", f"clr:{qid}")])
        say(chat, "💬 " + html.escape(q["explanation"][:3500] or "بدون پاسخ تشریحی"),
            rows + [[("↩️ فهرست", "list"), ("🏠 منوی ویرایش", "home")]])

    def apply(chat, uid, qid, field, value):
        error = update_question(conn, lock, qid, field, value)
        if error:
            return say(chat, "⚠️ " + error, [[("✖️ انصراف", f"v:{qid}")]])
        session(uid).pop("field", None)
        schedule_backup()
        say(chat, "✅ ذخیره شد.")
        show_question(chat, uid, qid)

    def private_editor(m) -> bool:
        return m.chat.type == "private" and m.from_user.id in editor_ids()

    def in_qedit(m) -> bool:
        if not private_editor(m):
            return False
        s = bot_core.get_state(m.from_user.id)
        if not s or s.get("state") != STATE:
            return False
        t = m.text or ""
        menu = set(bot_core.MENU_BUTTONS.values()) | set(bot_core.ADMIN_BUTTONS.values())
        if t.startswith("/") or t in menu:     # خروج از بخش و سپردن پیام به هندلر خودش
            bot_core.clear_state(m.from_user.id)
            sessions.pop(m.from_user.id, None)
            return False
        return True

    @bot.message_handler(commands=["qedit"], func=private_editor)
    def cmd_qedit(m):
        home(m.chat.id, m.from_user.id)

    @bot.message_handler(content_types=["text"], func=in_qedit)
    def on_text(m):
        uid, s = m.from_user.id, session(m.from_user.id)
        if s.get("field"):
            value = "" if s["field"] in ("explanation", "topic") and m.text.strip() == "-" else m.text
            return apply(m.chat.id, uid, s["qid"], s["field"], value)
        browse(m.chat.id, uid, search=m.text.strip())

    @bot.callback_query_handler(func=lambda c: (c.data or "").startswith("qe:"))
    def on_button(c):
        uid, chat = c.from_user.id, c.message.chat.id
        if uid not in editor_ids() or c.message.chat.type != "private":
            return bot.answer_callback_query(c.id, "⛔ فقط ادمین، در چت خصوصی", show_alert=True)
        bot.answer_callback_query(c.id)
        act, *args = c.data[3:].split(":")
        if act == "home":
            return home(chat, uid)
        if act == "exit":
            bot_core.clear_state(uid)
            sessions.pop(uid, None)
            return say(chat, "از ویرایش سوال‌ها خارج شدی.")
        # دکمه‌ی پیام‌های قدیمی (یا گزارش اشکال) هم باید کار کند
        bot_core.set_state(uid, STATE, {})
        s = session(uid)
        s.pop("field", None)
        if act == "chs":
            got = _rows(conn, lock, "SELECT chapter_no AS ch, COUNT(*) AS n FROM questions WHERE id NOT IN "
                                    "(SELECT question_id FROM deleted_questions) GROUP BY chapter_no ORDER BY chapter_no")
            buttons = [(f"{chapter_label(r['ch'])} ({r['n']})", f"ch:{r['ch']}") for r in got]
            # تلگرام بیش از ۱۰۰ دکمه در یک پیام نمی‌پذیرد
            for i in range(0, len(buttons), 90):
                part = buttons[i:i + 90]
                say(chat, "کدام فصل؟", [part[j:j + 3] for j in range(0, len(part), 3)])
            if not buttons:
                say(chat, "بانک سوال خالی است.")
        elif act == "ch":
            browse(chat, uid, chapter_no=int(args[0]))
        elif act == "all":
            browse(chat, uid)
        elif act == "bin":
            browse(chat, uid, deleted=True)
        elif act == "rep":
            browse(chat, uid, reported=True)
        elif act == "off":
            browse(chat, uid, status="off")
        elif act == "sum":
            x = {k: v or 0 for k, v in bank_summary(conn, lock).items()}
            say(chat, f"📊 <b>آمار بانک</b>\n🟢 فعال: {x['active']}\n⚪️ غیرفعال: {x['inactive']}\n"
                      f"🗑 حذف‌شده: {x['deleted']}\n⚠️ دارای گزارش: {x['reported']}\n"
                      f"💬 بدون پاسخ تشریحی: {x['no_expl']}\n"
                      f"📶 آسان {x['d1']} • متوسط {x['d2']} • سخت {x['d3']}", [[("🏠 منوی ویرایش", "home")]])
        elif act == "flt":
            say(chat, "فیلتر روی فهرست فعلی:",
                [[(v, f"f:difficulty:{k}") for k, v in LEVELS.items()],
                 [(v, f"f:status:{k}") for k, v in STATUS.items()],
                 [("♻️ حذف فیلتر سطح و وضعیت", "f:clear:0"), ("↩️ فهرست", "list")]])
        elif act == "f":
            key, value = args
            if key == "clear":
                s["filters"].pop("difficulty", None)
                s["filters"].pop("status", None)
            else:
                s["filters"][key] = int(value) if key == "difficulty" else value
            s["page"] = 0
            show_list(chat, uid)
        elif act == "bulk":
            if s["filters"].get("deleted"):
                rows = [[("♻️ بازگردانی همه", "ask:res")]]
            else:
                rows = [[("🟢 فعال کردن", "ask:on"), ("⚪️ غیرفعال کردن", "ask:off")],
                        [(f"سطح: {v}", f"ask:d{k}") for k, v in LEVELS.items()]]
                if s["filters"]:           # حذف کل بانک با یک دکمه ممکن نباشد
                    rows.append([("🗑 حذف همه‌ی این فهرست", "ask:del")])
            say(chat, f"🧰 عملیات روی کل فهرست <b>{describe(s['filters'])}</b>:", rows + [[("↩️ فهرست", "list")]])
        elif act == "ask":
            ids = matching_ids(conn, lock, **s["filters"])
            if args[0] == "del" and not s["filters"]:
                return say(chat, "برای حذف گروهی اول یک فصل، فیلتر یا جست‌وجو انتخاب کن.")
            s["bulk"] = (args[0], ids)         # همین سوال‌ها تغییر می‌کنند، نه هرچه بعداً اضافه شد
            warn = "\n⚠️ سوال‌های منتشرنشده‌ی آزمون جامع هم در تمرین‌ها دیده می‌شوند." if args[0] == "on" else ""
            say(chat, f"{BULK[args[0]]} <b>{len(ids)}</b> سوال؟\n{describe(s['filters'])}{warn}",
                [[("✅ بله", "do"), ("✖️ نه", "list")]])
        elif act == "do":
            action, ids = s.pop("bulk", (None, []))
            if not action:
                return say(chat, "چیزی در انتظار تأیید نیست.")
            n = bulk(conn, lock, ids, action)
            schedule_backup()
            say(chat, f"✅ {n} سوال تغییر کرد.")
            show_list(chat, uid)
        elif act == "xls":
            data = io.BytesIO(export_xlsx(conn, lock, matching_ids(conn, lock, **s["filters"])))
            data.name = "questions_export.xlsx"
            bot.send_document(chat, data, caption="برای ویرایش گروهی: فایل را تغییر بده و در «📝 بانک سوال» آپلود کن. "
                                                  "ستون id را عوض نکن. سوال‌های آپلودشده فعال می‌شوند.")
        elif act == "act":
            set_active(conn, lock, [int(args[0])], args[1] == "1")
            schedule_backup()
            show_question(chat, uid, int(args[0]))
        elif act == "clr":
            clear_reports(conn, lock, int(args[0]))
            schedule_backup()
            show_question(chat, uid, int(args[0]))
        elif act in ("list", "pg"):
            s["page"] = max(0, s["page"] + (int(args[0]) if args else 0))
            show_list(chat, uid)
        elif act == "v":
            show_question(chat, uid, int(args[0]))
        elif act == "e":
            qid, field = int(args[0]), args[1]
            s.update(qid=qid, field=field)
            label = "شماره‌ی فصل (داخل همین درس)" if field == "chapter_no" else TEXT_FIELDS[field][0]
            hint = "\nبرای خالی کردن، «-» بفرست." if field in ("explanation", "topic") else ""
            say(chat, f"مقدار تازه‌ی <b>{label}</b> را بفرست.{hint}", [[("✖️ انصراف", f"v:{qid}")]])
        elif act == "cor":
            say(chat, "پاسخ درست کدام گزینه است؟",
                [[(str(i + 1), f"set:{args[0]}:correct_index:{i}") for i in range(4)]])
        elif act == "lvl":
            say(chat, "سطح سوال:", [[(v, f"set:{args[0]}:difficulty:{k}") for k, v in LEVELS.items()]])
        elif act == "set":
            apply(chat, uid, int(args[0]), args[1], int(args[2]))
        elif act == "del":
            say(chat, "این سوال حذف شود؟",
                [[("🗑 بله، حذف شود", f"delok:{args[0]}"), ("✖️ نه", f"v:{args[0]}")]])
        elif act == "delok":
            if delete_question(conn, lock, int(args[0])):
                schedule_backup()
                say(chat, "🗑 حذف شد. از «حذف‌شده‌ها» قابل بازگردانی است.")
            show_list(chat, uid)
        elif act == "res":
            if restore_question(conn, lock, int(args[0])):
                schedule_backup()
                say(chat, "♻️ بازگردانده شد.")
            show_question(chat, uid, int(args[0]))
