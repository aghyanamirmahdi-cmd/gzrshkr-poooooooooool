# -*- coding: utf-8 -*-
"""بانک سوال برای مالک: آپلود تست از داخل ربات (متن، Word، Excel، CSV، JSON، کوییز تلگرام).

مالک = EXAM_OWNER_IDS (با کاما)؛ اگر خالی باشد همان ADMIN_IDS. فقط ربات مادر و فقط چت خصوصی.
هیچ سوالی بدون دیدن پیش‌نمایش و زدن «ثبت» وارد بانک نمی‌شود.
"""
import csv
import html
import io
import json
import os
import re
import tempfile
import threading
import zipfile
from pathlib import Path
from xml.etree import ElementTree

from .catalog import chapter_label
from .import_questions import load_rows, norm_text, sync_exams, text_hash, upsert_questions, validate_row

STATE = "exam_qbank"
MAX_FILE = 5 * 1024 * 1024

# نام ستون فارسی → نام اصلی
ALIASES = {
    "شناسه": "id", "سوال": "question", "متن سوال": "question",
    "گزینه 1": "option_1", "گزینه 2": "option_2", "گزینه 3": "option_3", "گزینه 4": "option_4",
    "گزینه ۱": "option_1", "گزینه ۲": "option_2", "گزینه ۳": "option_3", "گزینه ۴": "option_4",
    "پاسخ": "correct_option", "پاسخ صحیح": "correct_option", "توضیح": "explanation", "پاسخ تشریحی": "explanation",
    "فصل": "chapter_no", "عنوان فصل": "chapter_title", "مبحث": "topic", "سطح": "difficulty",
    "درس": "subject", "کتاب": "book", "برچسب": "tags",
}
TEMPLATE_HEADER = ["سوال", "گزینه 1", "گزینه 2", "گزینه 3", "گزینه 4", "پاسخ", "توضیح", "فصل", "عنوان فصل", "مبحث", "سطح"]

TEXT_SAMPLE = """درس: فیزیولوژی
فصل: 4
عنوان فصل: انتقال مواد از غشای سلول
سطح: متوسط

سوال: متن سوال اول را اینجا بنویس؟
الف) گزینه اول
ب) گزینه دوم
ج) گزینه سوم
د) گزینه چهارم
پاسخ: ب
توضیح: پاسخ تشریحی

سوال: متن سوال دوم را اینجا بنویس؟
الف) گزینه اول
ب) گزینه دوم
*ج) گزینه درست (با ستاره)
د) گزینه چهارم"""

_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_HEADER = re.compile(r"^(عنوان فصل|فصل|مبحث|سطح|درس|کتاب)\s*[:：]\s*(.*)$")
_QSTART = re.compile(r"^(?:(?:سوال|سؤال)\s*[0-9۰-۹]*\s*[:：.)\-]|[0-9۰-۹]+\s*(?:[.)](?![0-9۰-۹])|[\-ـ](?=\s)))\s*(.*)$")
_OPTION = re.compile(r"^(\*)?\s*(الف|ب|ج|د|[A-Da-d]|[1-4۱-۴])\s*[).\-:]\s*(.+?)\s*(\*)?$")
_ANSWER = re.compile(r"^(?:پاسخ صحیح|پاسخ|جواب|کلید)\s*[:：]\s*(.+)$")
_EXPL = re.compile(r"^(?:توضیح|پاسخ تشریحی|تشریح)\s*[:：]\s*(.*)$")
_OPT_NO = {"الف": 1, "ب": 2, "ج": 3, "د": 4, "a": 1, "b": 2, "c": 3, "d": 4, "1": 1, "2": 2, "3": 3, "4": 4}


def _opt_no(s: str):
    return _OPT_NO.get(s.strip().rstrip(").").translate(_DIGITS).lower())


def parse_text(text: str, defaults: dict) -> list:
    """متن آزاد → ردیف‌ها. سرتیترهای فصل/مبحث/سطح روی سوال‌های بعدی هم اعمال می‌شوند."""
    rows, meta, cur, field = [], dict(defaults), None, None

    def new(q):
        nonlocal cur, field
        cur = {**meta, "question": q, "options": [], "explanation": ""}
        rows.append(cur)
        field = "question"

    lines, blank = norm_text(text).split("\n"), False

    def starts_options(start):
        """آیا پیش از خط خالی بعدی، گزینه‌ی اول یک سوال تازه می‌آید؟"""
        for nxt in lines[start:]:
            if not nxt:
                return False
            o = _OPTION.match(nxt)
            if o and _opt_no(o.group(2)) == 1:
                return True
        return False

    for n, line in enumerate(lines):
        if not line:
            blank = True
            continue
        after_blank, blank = blank, False
        m = _HEADER.match(line)
        if m:
            key = ALIASES[m.group(1)]
            meta[key] = m.group(2).strip()
            if key == "chapter_no":            # فصل تازه → عنوان و مبحث فصل قبل پاک شود
                meta.pop("chapter_title", None)
                meta.pop("topic", None)
            cur, field = None, None
            continue
        m = _ANSWER.match(line)
        if m and cur:
            cur["correct_option"] = _opt_no(m.group(1)) or m.group(1)
            field = None
            continue
        m = _EXPL.match(line)
        if m and cur:
            cur["explanation"], field = m.group(1), "explanation"
            continue
        o = _OPTION.match(line)
        if o and cur and field != "explanation" and _opt_no(o.group(2)) == len(cur["options"]) + 1:
            cur["options"].append(o.group(3))
            if o.group(1) or o.group(4):
                cur["correct_option"] = len(cur["options"])
            field = "option"
            continue
        q = _QSTART.match(line)
        if q and (cur is None or len(cur["options"]) >= 4):
            new(q.group(1))
        elif cur is None:
            new(line)
        # سوال بعدیِ بدون شماره، بعد از «پاسخ» یا بعد از توضیح
        elif len(cur["options"]) >= 4 and (field is None or (
                field == "explanation" and after_blank and starts_options(n + 1))):
            new(line)
        elif field == "option" and len(cur["options"]) >= 4:
            new(line)                          # سوال بعدی بدون شماره
        elif field == "option":
            cur["options"][-1] += " " + line
        elif field in ("question", "explanation"):
            cur[field] = (cur[field] + "\n" + line).strip()
    return rows


def _rename(row: dict) -> dict:
    return {ALIASES.get(norm_text(k), norm_text(k).lower()): v for k, v in row.items() if k is not None and v not in (None, "")}


def parse_file(name: str, data: bytes, defaults: dict) -> list:
    ext = Path(name).suffix.lower()
    if ext == ".txt":
        return parse_text(data.decode("utf-8-sig"), defaults)
    if ext == ".docx":
        ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if z.getinfo("word/document.xml").file_size > 4 * MAX_FILE:
                raise ValueError("فایل Word خیلی بزرگ است")
            root = ElementTree.fromstring(z.read("word/document.xml"))
        lines = []
        for p in root.iter(ns + "p"):
            lines.append("".join((e.text or "") if e.tag == ns + "t" else "\n" if e.tag == ns + "br" else ""
                                 for e in p.iter()))
        return parse_text("\n".join(lines), defaults)
    if ext == ".xlsx":
        from openpyxl import load_workbook
        it = load_workbook(io.BytesIO(data), read_only=True, data_only=True).active.iter_rows(values_only=True)
        hdr = next(it, ())
        rows = [dict(zip(hdr, r)) for r in it if any(v not in (None, "") for v in r)]
    elif ext in (".json", ".csv"):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / ("upload" + ext)
            p.write_bytes(data)
            rows = load_rows(p)
    else:
        raise ValueError("فرمت‌های قابل قبول: txt ،docx ،xlsx ،csv ،json")
    return [{**defaults, **_rename(r)} if isinstance(r, dict) else r for r in rows]


def validate(rows: list):
    """(سوال‌های معتبر، خطاها). سوال بدون id شناسه‌ای از روی متنش می‌گیرد."""
    ok, errs = {}, []
    for i, raw in enumerate(rows, 1):
        if not isinstance(raw, dict):
            errs.append(f"ردیف {i}: ساختار نامعتبر")
            continue
        raw = dict(raw)
        if not raw.get("id"):
            opts = raw.get("options")
            if not isinstance(opts, list):
                opts = [raw.get(f"option_{n}") for n in range(1, 5)]
            raw["id"] = "U-" + text_hash(str(raw.get("question") or ""), opts)[:12]
        row, e, _ = validate_row(raw, i)
        errs += e
        if row:
            ok[row["external_id"]] = row
    return list(ok.values()), errs


def commit(conn, lock, rows: list, hidden: bool = False):
    """ثبت اتمیک در بانک؛ (آمار، شناسه‌های تازه) برمی‌گرداند.

    hidden=True (آزمون جامع): سوال‌های تازه غیرفعال می‌مانند و وضعیت سوال‌های قبلی تغییر نمی‌کند."""
    with lock:
        try:
            ids = [r["external_id"] for r in rows]
            old = {i for i in ids if conn.execute("SELECT 1 FROM questions WHERE external_id=?", (i,)).fetchone()}
            stats = upsert_questions(conn, rows)
            # آپلود دوباره‌ی سوالِ حذف‌شده آن را از «حذف‌شده‌ها» بیرون می‌آورد
            conn.executemany("DELETE FROM deleted_questions WHERE question_id="
                             "(SELECT id FROM questions WHERE external_id=?)", [(i,) for i in ids])
            new = [i for i in ids if i not in old
                   and conn.execute("SELECT 1 FROM questions WHERE external_id=?", (i,)).fetchone()]
            # وضعیت فعال/غیرفعال باید پیش از ساخت قالب آزمون‌ها نهایی شده باشد
            conn.executemany("UPDATE questions SET is_active=? WHERE external_id=?",
                             [(0 if hidden else 1, i) for i in (new if hidden else ids)])
            sync_exams(conn)
            conn.commit()
        except Exception:
            conn.rollback()
            raise
    return stats, new


def deactivate(conn, lock, ids: list) -> int:
    with lock:
        n = sum(conn.execute("UPDATE questions SET is_active=0 WHERE external_id=? AND is_active=1", (i,)).rowcount
                for i in ids)
        conn.commit()
    return n


def owner_ids() -> set:
    ids = {int(x) for x in os.getenv("EXAM_OWNER_IDS", "").replace(" ", "").split(",") if x.isdigit()}
    if not ids:
        from config import ADMIN_IDS
        ids = set(ADMIN_IDS)
    import staff          # ادمین کمکی با دسترسی مرکز آزمون، فقط در همین آپدیت
    uid = getattr(staff._ctx, "uid", None)
    if uid is not None and staff.allowed_now(uid) and "exam" in staff.perms_of(uid):
        ids = ids | {uid}
    return ids


def register_qbank(bot, conn, lock) -> None:
    from telebot import types
    import bot_core

    pending, last_batch = {}, {}       # در حافظه: سوال‌های منتظر تأیید و آخرین دسته‌ی ثبت‌شده

    def private_owner(m) -> bool:
        return m.chat.type == "private" and m.from_user.id in owner_ids()

    def state_of(uid):
        s = bot_core.get_state(uid)
        return s["data"] if s and s.get("state") == STATE else None

    def in_qbank(m) -> bool:
        if not private_owner(m) or state_of(m.from_user.id) is None:
            return False
        t = getattr(m, "text", None) or ""
        menu = set(bot_core.MENU_BUTTONS.values()) | set(bot_core.ADMIN_BUTTONS.values())
        if t.startswith("/") or t in menu:     # خروج از بخش و سپردن پیام به هندلر خودش
            bot_core.clear_state(m.from_user.id)
            pending.pop(m.from_user.id, None)
            return False
        return True

    def kb(*rows):
        k = types.InlineKeyboardMarkup()
        for r in rows:
            k.row(*[types.InlineKeyboardButton(t, callback_data="qb:" + d) for t, d in r])
        return k

    def menu_kb():
        return kb([("📄 قالب متنی", "text"), ("📊 قالب اکسل", "xlsx")],
                  [("📚 آمار بانک", "stats"), ("↩️ حذف آخرین دسته", "undo")],
                  [("✖️ خروج", "exit")],
                  [("✏️ ویرایش و حذف سوال‌ها", "edit")],
                  [("⚙️ مدیریت مرکز آزمون", "panel")],
                  [("🎓 آزمون جامع", "jame")])

    def say(chat_id, text, markup=None):
        bot.send_message(chat_id, text, reply_markup=markup)

    def preview(chat_id, uid, rows, errs):
        box = pending.setdefault(uid, {})
        box.update({r["external_id"]: r for r in rows})
        lines = [f"🔎 <b>پیش‌نمایش</b>\nمعتبر در این پیام: {len(rows)} | خطا: {len(errs)} | آماده‌ی ثبت: {len(box)}"]
        lines += ["❌ " + html.escape(e) for e in errs[:8]]
        if len(errs) > 8:
            lines.append(f"… و {len(errs) - 8} خطای دیگر")
        if rows:
            r = rows[0]
            lines.append(f"\nنمونه ({chapter_label(r['chapter_no'])}):\n{html.escape(r['text'][:400])}")
            lines += [("✅ " if i == r["correct_index"] else "▫️ ") + html.escape(r[f"option_{i + 1}"][:100])
                      for i in range(4)]
        say(chat_id, "\n".join(lines), kb([("✅ ثبت در بانک", "save"), ("❌ دور ریختن", "drop")]) if box else None)

    button = bot_core.ADMIN_BUTTONS.get("exam_qbank", "📝 بانک سوال")

    @bot.message_handler(func=lambda m: getattr(m, "text", None) in ("/qbank", button) and private_owner(m))
    def open_qbank(m):
        bot_core.set_state(m.from_user.id, STATE, {})
        say(m.chat.id,
            "📝 <b>بانک سوال</b>\nیکی از این‌ها را بفرست:\n"
            "• متن سوال‌ها (طبق قالب متنی)\n• فایل txt یا Word (docx) با همان قالب\n"
            "• فایل Excel، CSV یا JSON\n• کوییز تلگرام (اول «فصل: ۴» را بفرست)\n\n"
            "برای تعیین فصلِ پیش‌فرض، «فصل: ۴» را بفرست یا در کپشن فایل بنویس.", menu_kb())

    def defaults_from(text):
        out = {}
        for line in norm_text(text).split("\n"):
            h = _HEADER.match(line)
            if h:
                out[ALIASES[h.group(1)]] = h.group(2).strip()
        return out

    @bot.message_handler(content_types=["document"], func=in_qbank)
    def on_file(m):
        uid, d = m.from_user.id, m.document
        try:
            if (d.file_size or 0) > MAX_FILE:
                raise ValueError("حداکثر حجم فایل ۵ مگابایت است")
            data = bot.download_file(bot.get_file(d.file_id).file_path)
            rows = parse_file(d.file_name or "", data, {**state_of(uid), **defaults_from(m.caption or "")})
            preview(m.chat.id, uid, *validate(rows))
        except Exception as e:
            say(m.chat.id, "⚠️ خواندن فایل ناموفق: " + html.escape(str(e)[:300]))

    @bot.message_handler(content_types=["text"], func=in_qbank)
    def on_text(m):
        uid = m.from_user.id
        meta = defaults_from(m.text)
        if meta and all(_HEADER.match(x) for x in norm_text(m.text).split("\n") if x):
            bot_core.set_state(uid, STATE, {**state_of(uid), **meta})
            return say(m.chat.id, "✅ پیش‌فرض‌ها ذخیره شد. حالا سوال یا کوییز بفرست.")
        preview(m.chat.id, uid, *validate(parse_text(m.text, state_of(uid))))

    @bot.message_handler(content_types=["poll"], func=in_qbank)
    def on_poll(m):
        uid, p = m.from_user.id, m.poll
        correct = getattr(p, "correct_option_id", None)
        if correct is None:
            multi = getattr(p, "correct_option_ids", None)
            correct = multi[0] if multi and len(multi) == 1 else None
        opts = [o.text for o in p.options]
        if len(opts) != 4:
            return say(m.chat.id, "⚠️ کوییز باید دقیقاً ۴ گزینه داشته باشد.")
        row = {**state_of(uid), "question": p.question, "options": opts,
               "explanation": getattr(p, "explanation", None) or ""}
        if correct is None:        # تلگرام پاسخ کوییز فوروارد‌شده را همیشه نمی‌دهد
            bot_core.set_state(uid, STATE, {**state_of(uid), "_poll": row})
            return say(m.chat.id, "پاسخ درست کدام گزینه است؟\n" +
                       "\n".join(f"{i + 1}) {html.escape(o)}" for i, o in enumerate(opts)),
                       kb([(str(i), f"ans{i}") for i in range(1, 5)]))
        preview(m.chat.id, uid, *validate([{**row, "correct_option": correct + 1}]))

    @bot.callback_query_handler(func=lambda c: (c.data or "").startswith("qb:"))
    def on_button(c):
        uid, act, chat = c.from_user.id, c.data[3:], c.message.chat.id
        if uid not in owner_ids():
            return bot.answer_callback_query(c.id, "⛔ فقط مالک ربات", show_alert=True)
        bot.answer_callback_query(c.id)
        if act == "edit":
            bot_core.clear_state(uid)
            pending.pop(uid, None)
            say(chat, "✏️ <b>ویرایش و حذف سوال‌ها</b>", types.InlineKeyboardMarkup().row(
                types.InlineKeyboardButton("ورود", callback_data="qe:home")))
        elif act == "panel":
            bot_core.clear_state(uid)
            pending.pop(uid, None)
            say(chat, "⚙️ <b>مدیریت مرکز آزمون</b>", types.InlineKeyboardMarkup().row(
                types.InlineKeyboardButton("ورود", callback_data="xa:home")))
        elif act == "jame":
            bot_core.clear_state(uid)
            pending.pop(uid, None)
            say(chat, "🎓 <b>آزمون جامع</b>", types.InlineKeyboardMarkup().row(
                types.InlineKeyboardButton("➕ آزمون تازه", callback_data="jx:new"),
                types.InlineKeyboardButton("📋 آزمون‌ها", callback_data="jx:list")))
        elif act == "text":
            say(chat, "<pre>" + html.escape(TEXT_SAMPLE) + "</pre>")
        elif act == "xlsx":
            from openpyxl import Workbook
            wb, buf = Workbook(), io.BytesIO()
            wb.active.sheet_view.rightToLeft = True
            wb.active.append(TEMPLATE_HEADER)
            wb.save(buf)
            buf.seek(0)
            buf.name = "questions_template.xlsx"
            bot.send_document(chat, buf, caption="ستون «پاسخ» عدد ۱ تا ۴ است. هر ردیف یک سوال.")
        elif act == "stats":
            with lock:
                got = conn.execute("SELECT chapter_no, COUNT(*) FROM questions WHERE is_active=1 "
                                   "GROUP BY chapter_no ORDER BY chapter_no").fetchall()
            say(chat, f"📚 کل سوال‌های فعال: {sum(r[1] for r in got)}\n" +
                "\n".join(f"{chapter_label(r[0])}: {r[1]}" for r in got))
        elif act == "undo":
            ids = last_batch.pop(uid, [])
            say(chat, f"↩️ {deactivate(conn, lock, ids)} سوال تازه‌ی آخرین دسته غیرفعال شد." if ids
                else "دسته‌ای برای حذف نیست.")
            if ids:
                threading.Thread(target=bot_core.send_auto_backup, daemon=True).start()
        elif act == "drop":
            pending.pop(uid, None)
            say(chat, "دور ریخته شد.", menu_kb())
        elif act == "save":
            rows = list(pending.pop(uid, {}).values())
            if not rows:
                return say(chat, "چیزی در انتظار ثبت نیست؛ دوباره بفرست.")
            stats, new = commit(conn, lock, rows)
            if new:
                last_batch[uid] = new
            say(chat, f"💾 جدید: {stats['inserted']} | به‌روزشده: {stats['updated']} | "
                      f"بدون تغییر: {stats['unchanged']} | تکراری: {stats['duplicate_skipped']}", menu_kb())
            threading.Thread(target=bot_core.send_auto_backup, daemon=True).start()
        elif act.startswith("ans") and state_of(uid) and state_of(uid).get("_poll"):
            data = state_of(uid)
            row = {**data.pop("_poll"), "correct_option": int(act[3:])}
            bot_core.set_state(uid, STATE, data)
            preview(chat, uid, *validate([row]))
        elif act == "exit":
            bot_core.clear_state(uid)
            pending.pop(uid, None)
            say(chat, "از بانک سوال خارج شدی.")
