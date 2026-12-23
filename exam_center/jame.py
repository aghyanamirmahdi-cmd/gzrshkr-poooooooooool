# -*- coding: utf-8 -*-
"""آزمون جامع با سوال‌های ثابت؛ ساخت از داخل ربات (فقط مالک، چت خصوصی).

سوال‌ها یا از بانک انتخاب می‌شوند یا از فایل آپلود می‌شوند. سوال‌های تازه‌ی فایل غیرفعال
ثبت می‌شوند تا قبل از آزمون در تمرین و آزمون‌های تصادفی دیده نشوند.
"""
import html
import threading
import time

from . import config as cfg
from .catalog import chapter_label
from .qbank import MAX_FILE, commit, owner_ids, parse_file, validate

STATE = "exam_jame"
MAX_Q = 150
PAGE = 5


def import_for_exam(conn, lock, rows: list) -> list:
    """سوال‌ها را ثبت می‌کند و idهای عددی را به ترتیب فایل برمی‌گرداند."""
    commit(conn, lock, rows, hidden=True)
    ids = []
    with lock:
        for r in rows:
            got = (conn.execute("SELECT id FROM questions WHERE external_id=?", (r["external_id"],)).fetchone()
                   or conn.execute("SELECT id FROM questions WHERE text_hash=?",
                                   (r["text_hash"],)).fetchone())      # سوال تکراری با شناسه‌ی دیگر
            if got and got[0] not in ids:
                ids.append(got[0])
        conn.commit()
    return ids


def create_exam(conn, lock, title: str, minutes: int, ids: list) -> int:
    """آزمون منتشرنشده می‌سازد."""
    now = int(time.time())
    with lock:
        try:
            eid = conn.execute(
                "INSERT INTO exams (slug, title, description, question_count, duration_sec, is_active, "
                "sort_order, created_at) VALUES (?,?,?,?,?,0,1,?)",
                (f"jame-{time.time_ns()}", title, "آزمون جامع • فقط یک بار", len(ids), minutes * 60, now)).lastrowid
            conn.executemany("INSERT INTO exam_questions (exam_id, question_id, position) VALUES (?,?,?)",
                             [(eid, q, i) for i, q in enumerate(ids)])
            conn.commit()
        except Exception:
            conn.rollback()
            raise
    return eid


def has_attempts(conn, lock, eid: int) -> bool:
    with lock:
        return conn.execute("SELECT 1 FROM attempts WHERE exam_id=? LIMIT 1", (eid,)).fetchone() is not None


def exam_question_ids(conn, lock, eid: int) -> list:
    """سوال‌های آزمون به ترتیب؛ بدون سوال‌های حذف‌شده."""
    with lock:
        return [r[0] for r in conn.execute(
            "SELECT question_id FROM exam_questions WHERE exam_id=? AND question_id NOT IN "
            "(SELECT question_id FROM deleted_questions) ORDER BY position", (eid,)).fetchall()]


def rename_exam(conn, lock, eid: int, title: str) -> bool:
    title = title.strip()[:80]
    if not title:
        return False
    with lock:
        conn.execute("UPDATE exams SET title=? WHERE id=?", (title, eid))
        conn.commit()
    return True


def set_duration(conn, lock, eid: int, minutes: str) -> bool:
    minutes = minutes.strip()
    if not minutes.isdecimal() or not 1 <= int(minutes) <= 240:
        return False
    with lock:
        conn.execute("UPDATE exams SET duration_sec=? WHERE id=?", (int(minutes) * 60, eid))
        conn.commit()
    return True


def set_questions(conn, lock, eid: int, ids: list) -> str:
    """سوال‌های آزمون را جایگزین می‌کند؛ متن خطا برمی‌گرداند (خالی = موفق)."""
    if not 1 <= len(ids) <= MAX_Q:
        return f"آزمون باید بین ۱ تا {MAX_Q} سوال داشته باشد."
    with lock:
        try:
            # بررسی داخل همان قفل تا هم‌زمان کسی آزمون را شروع نکند
            if conn.execute("SELECT 1 FROM attempts WHERE exam_id=? LIMIT 1", (eid,)).fetchone():
                return "کسی در این آزمون شرکت کرده؛ برای تغییر سوال‌ها یک «کپی» از آن بساز."
            conn.execute("DELETE FROM exam_questions WHERE exam_id=?", (eid,))
            conn.executemany("INSERT INTO exam_questions (exam_id, question_id, position) VALUES (?,?,?)",
                             [(eid, q, i) for i, q in enumerate(ids)])
            conn.execute("UPDATE exams SET question_count=? WHERE id=?", (len(ids), eid))
            conn.commit()
        except Exception:
            conn.rollback()
            raise
    return ""


def copy_exam(conn, lock, eid: int):
    """کپی منتشرنشده با همان سوال‌ها و زمان؛ اگر سوالی نمانده باشد None."""
    with lock:
        got = conn.execute("SELECT title, duration_sec FROM exams WHERE id=?", (eid,)).fetchone()
    ids = exam_question_ids(conn, lock, eid)
    if not got or not ids:
        return None
    return create_exam(conn, lock, f"{got[0][:70]} (کپی)", got[1] // 60, ids)


def register_jame(bot, conn, lock) -> None:
    from telebot import types
    import bot_core

    drafts = {}            # در حافظه: uid → {title, minutes, ids, eid (هنگام ویرایش آزمون)}
    asked = {}             # uid → (eid, "name" | "time")

    def backup():
        threading.Thread(target=bot_core.send_auto_backup, daemon=True).start()

    def q(sql, params=()):
        with lock:
            return conn.execute(sql, params).fetchall()

    def run(*statements):
        with lock:
            for sql, params in statements:
                conn.execute(sql, params)
            conn.commit()
        threading.Thread(target=bot_core.send_auto_backup, daemon=True).start()

    def kb(rows):
        k = types.InlineKeyboardMarkup()
        for r in rows:
            k.row(*[types.InlineKeyboardButton(t, callback_data="jx:" + d) for t, d in r])
        return k

    def say(chat, text, rows=None):
        bot.send_message(chat, text, reply_markup=kb(rows) if rows else None, parse_mode="HTML")

    def draft_menu(chat, uid):
        d = drafts[uid]
        say(chat, f"🎓 <b>{html.escape(d['title'])}</b>\n⏱ {d['minutes']} دقیقه • 📝 {len(d['ids'])} سوال\n\n"
                  "فایل سوال‌ها را بفرست (txt، docx، xlsx، csv، json؛ همان قالب بانک سوال) "
                  "یا از بانک انتخاب کن.",
            [[("☑️ انتخاب از بانک", "chs")],
             [("💾 ذخیره‌ی سوال‌ها" if d.get("eid") else "✅ ساخت آزمون", "make"), ("✖️ انصراف", "drop")]])

    def show_page(chat, uid, ch, page, message_id=None):
        total = q("SELECT COUNT(*) FROM questions WHERE is_active=1 AND chapter_no=?", (ch,))[0][0]
        rows = q("SELECT id, text FROM questions WHERE is_active=1 AND chapter_no=? ORDER BY id LIMIT ? OFFSET ?",
                 (ch, PAGE, page * PAGE))
        ids = drafts[uid]["ids"]
        lines = [f"{chapter_label(ch)} • صفحه‌ی {page + 1} • انتخاب‌شده: {len(ids)}"]
        buttons = []
        for n, (qid, text) in enumerate(rows, page * PAGE + 1):
            mark = "✅" if qid in ids else "▫️"
            lines.append(f"\n{mark} <b>{n})</b> {html.escape(text[:250])}")
            buttons.append((f"{mark} {n}", f"t:{qid}:{ch}:{page}"))
        nav = ([("◀️ قبلی", f"p:{ch}:{page - 1}")] if page else []) + (
            [("بعدی ▶️", f"p:{ch}:{page + 1}")] if (page + 1) * PAGE < total else [])
        markup = kb([buttons] + ([nav] if nav else []) + [[("📚 فصل‌ها", "chs"), ("↩️ برگشت", "draft")]])
        if message_id:
            bot.edit_message_text("\n".join(lines), chat, message_id, reply_markup=markup, parse_mode="HTML")
        else:
            bot.send_message(chat, "\n".join(lines), reply_markup=markup, parse_mode="HTML")

    def show_exam(chat, eid):
        got = q("SELECT title, question_count, duration_sec, is_active FROM exams WHERE id=?", (eid,))
        if not got:
            return say(chat, "آزمون پیدا نشد.")
        title, n, sec, active = got[0]
        say(chat, f"🎓 <b>{html.escape(title)}</b>\n📝 {n} سوال • ⏱ {sec // 60} دقیقه\n"
                  f"وضعیت: {'🟢 منتشرشده' if active else '🔴 منتشرنشده'}",
            [[("⏸ توقف انتشار" if active else "🚀 انتشار", f"{'off' if active else 'on'}:{eid}")],
             [("✏️ نام", f"name:{eid}"), ("⏱ زمان", f"time:{eid}")],
             [("📝 سوال‌ها", f"qs:{eid}:0"), ("➕ افزودن سوال", f"add:{eid}")],
             [("📄 کپی آزمون", f"copy:{eid}"), ("📊 نتایج", f"res:{eid}")],
             [("📤 اکسل نتایج", f"xls:{eid}")],
             [("🗑 حذف", f"del:{eid}"), ("📋 همه‌ی آزمون‌ها", "list")]])

    def show_questions(chat, eid, page):
        ids = exam_question_ids(conn, lock, eid)
        page = max(0, min(page, (len(ids) - 1) // PAGE))
        lines = [f"📝 سوال‌های آزمون • {len(ids)} سوال • صفحه‌ی {page + 1}"]
        removes, views = [], []
        for n, qid in enumerate(ids[page * PAGE:(page + 1) * PAGE], page * PAGE + 1):
            text = q("SELECT text FROM questions WHERE id=?", (qid,))[0][0]
            lines.append(f"\n<b>{n})</b> {html.escape(text[:200])}")
            views.append((f"✏️ {n}", f"v:{qid}"))
            removes.append((f"➖ {n}", f"rm:{eid}:{qid}:{page}"))
        nav = ([("◀️ قبلی", f"qs:{eid}:{page - 1}")] if page else []) + (
            [("بعدی ▶️", f"qs:{eid}:{page + 1}")] if (page + 1) * PAGE < len(ids) else [])
        rows = [r for r in (removes, nav) if r] + [[("↩️ برگشت به آزمون", f"show:{eid}")]]
        markup = kb(rows)
        if views:       # ویرایش خود سوال با بخش «ویرایش و حذف سوال‌ها»
            markup.row(*[types.InlineKeyboardButton(t, callback_data="qe:" + d) for t, d in views])
        bot.send_message(chat, "\n".join(lines), reply_markup=markup, parse_mode="HTML")

    def state_of(uid):
        s = bot_core.get_state(uid)
        return s["data"] if s and s.get("state") == STATE else None

    def in_jame(m) -> bool:
        uid = m.from_user.id
        if m.chat.type != "private" or uid not in owner_ids() or state_of(uid) is None:
            return False
        t = getattr(m, "text", None) or ""
        menu = set(bot_core.MENU_BUTTONS.values()) | set(bot_core.ADMIN_BUTTONS.values())
        if t.startswith("/") or t in menu:
            bot_core.clear_state(uid)
            drafts.pop(uid, None)
            asked.pop(uid, None)
            return False
        return True

    @bot.message_handler(content_types=["text"], func=in_jame)
    def on_text(m):
        uid = m.from_user.id
        if uid in asked:
            eid, field = asked[uid]
            if not (rename_exam if field == "name" else set_duration)(conn, lock, eid, m.text):
                return say(m.chat.id, "⚠️ مقدار نامعتبر است (نام خالی نباشد؛ مدت ۱ تا ۲۴۰ دقیقه).",
                           [[("✖️ انصراف", f"show:{eid}")]])
            asked.pop(uid)
            bot_core.clear_state(uid)
            backup()
            return show_exam(m.chat.id, eid)
        if uid in drafts:
            return draft_menu(m.chat.id, uid)
        title, _, minutes = m.text.rpartition("|")
        title, minutes = title.strip(), minutes.strip()
        if not title or not minutes.isdecimal() or not 1 <= int(minutes) <= 240:
            return say(m.chat.id, "مثل این بفرست (مدت ۱ تا ۲۴۰ دقیقه):\n<code>آزمون جامع دی | 90</code>")
        drafts[uid] = {"title": title[:80], "minutes": int(minutes), "ids": []}
        draft_menu(m.chat.id, uid)

    @bot.message_handler(content_types=["document"], func=in_jame)
    def on_file(m):
        uid, doc = m.from_user.id, m.document
        if uid not in drafts:
            return say(m.chat.id, "اول عنوان و مدت را بفرست.")
        try:
            if (doc.file_size or 0) > MAX_FILE:
                raise ValueError("حداکثر حجم فایل ۵ مگابایت است")
            data = bot.download_file(bot.get_file(doc.file_id).file_path)
            rows, errs = validate(parse_file(doc.file_name or "", data,
                                             {"chapter_no": 99, "chapter_title": "آزمون جامع"}))
            if errs or not rows:        # آزمون ناقص ساخته نشود
                return say(m.chat.id, "⚠️ چیزی ثبت نشد. فایل را اصلاح کن و دوباره بفرست:\n"
                           + html.escape("\n".join(errs[:10]) or "سوالی پیدا نشد"))
            ids = drafts[uid]["ids"]
            if len(set(ids)) + len(rows) > MAX_Q:
                raise ValueError(f"هر آزمون حداکثر {MAX_Q} سوال دارد")
            ids += [i for i in import_for_exam(conn, lock, rows) if i not in ids]
            draft_menu(m.chat.id, uid)
        except Exception as e:
            say(m.chat.id, "⚠️ خواندن فایل ناموفق: " + html.escape(str(e)[:300]))

    @bot.callback_query_handler(func=lambda c: (c.data or "").startswith("jx:"))
    def on_button(c):
        uid, chat = c.from_user.id, c.message.chat.id
        if uid not in owner_ids():
            return bot.answer_callback_query(c.id, "⛔ فقط مالک ربات", show_alert=True)
        act, *args = c.data[3:].split(":")
        if act in ("chs", "p", "t", "draft", "make") and uid not in drafts:
            return bot.answer_callback_query(c.id, "پیش‌نویس پیدا نشد؛ از «آزمون تازه» شروع کن.", show_alert=True)
        if act == "t":
            qid, ch, page = map(int, args)
            ids = drafts[uid]["ids"]
            if qid in ids:
                ids.remove(qid)
            elif len(ids) < MAX_Q:
                ids.append(qid)
            else:
                return bot.answer_callback_query(c.id, f"حداکثر {MAX_Q} سوال", show_alert=True)
            bot.answer_callback_query(c.id)
            return show_page(chat, uid, ch, page, c.message.message_id)
        bot.answer_callback_query(c.id)
        asked.pop(uid, None)
        if act in ("name", "time"):
            drafts.pop(uid, None)
            asked[uid] = (int(args[0]), act)
            bot_core.set_state(uid, STATE, {})
            say(chat, "نام تازه‌ی آزمون را بفرست:" if act == "name" else "مدت تازه را به دقیقه بفرست (۱ تا ۲۴۰):",
                [[("✖️ انصراف", f"show:{args[0]}")]])
        elif act == "qs":
            show_questions(chat, int(args[0]), int(args[1]))
        elif act == "rm":
            eid, qid, page = map(int, args)
            ids = exam_question_ids(conn, lock, eid)
            if qid in ids:
                error = set_questions(conn, lock, eid, [i for i in ids if i != qid])
                if error:
                    return say(chat, "⚠️ " + error, [[("📄 کپی آزمون", f"copy:{eid}")]])
                backup()
            show_questions(chat, eid, page)
        elif act == "add":
            eid = int(args[0])
            got = q("SELECT title, duration_sec FROM exams WHERE id=?", (eid,))
            if not got:
                return say(chat, "آزمون پیدا نشد.")
            if has_attempts(conn, lock, eid):
                return say(chat, "کسی در این آزمون شرکت کرده؛ برای تغییر سوال‌ها یک «کپی» از آن بساز.",
                           [[("📄 کپی آزمون", f"copy:{eid}")]])
            drafts[uid] = {"title": got[0][0], "minutes": got[0][1] // 60, "eid": eid,
                           "ids": exam_question_ids(conn, lock, eid)}
            bot_core.set_state(uid, STATE, {})
            draft_menu(chat, uid)
        elif act == "copy":
            new = copy_exam(conn, lock, int(args[0]))
            if not new:
                return say(chat, "سوالی برای کپی کردن نیست.")
            backup()
            show_exam(chat, new)
        elif act == "new":
            drafts.pop(uid, None)
            bot_core.set_state(uid, STATE, {})
            say(chat, "عنوان و مدت (دقیقه) را بفرست:\n<code>آزمون جامع دی | 90</code>")
        elif act == "draft":
            draft_menu(chat, uid)
        elif act == "drop":
            drafts.pop(uid, None)
            bot_core.clear_state(uid)
            say(chat, "لغو شد.")
        elif act == "chs":
            got = q("SELECT chapter_no, COUNT(*) FROM questions WHERE is_active=1 GROUP BY chapter_no "
                    "ORDER BY chapter_no")
            buttons = [(f"{chapter_label(ch)} ({n})", f"p:{ch}:0") for ch, n in got]
            say(chat, "کدام فصل؟" if got else "بانک سوال خالی است؛ فایل بفرست.",
                [buttons[i:i + 3] for i in range(0, len(buttons), 3)] + [[("↩️ برگشت", "draft")]])
        elif act == "p":
            show_page(chat, uid, int(args[0]), int(args[1]), c.message.message_id)
        elif act == "make":
            d = drafts[uid]
            if not d["ids"]:
                return say(chat, "هنوز سوالی اضافه نکرده‌ای.")
            if d.get("eid"):
                eid = d["eid"]
                error = set_questions(conn, lock, eid, d["ids"])
                if error:
                    return say(chat, "⚠️ " + error)
            else:
                eid = create_exam(conn, lock, d["title"], d["minutes"], d["ids"])
            backup()
            drafts.pop(uid, None)
            bot_core.clear_state(uid)
            run()
            show_exam(chat, eid)
        elif act == "list":
            got = q("SELECT id, title, is_active FROM exams WHERE slug LIKE 'jame-%' ORDER BY id DESC LIMIT 20")
            say(chat, "آزمون‌ها:" if got else "هنوز آزمونی نساخته‌ای.",
                [[(("🟢 " if a else "🔴 ") + t, f"show:{i}")] for i, t, a in got] or None)
        elif act in ("on", "off"):
            run(("UPDATE exams SET is_active=? WHERE id=?", (int(act == "on"), int(args[0]))))
            backup()
            show_exam(chat, int(args[0]))
        elif act == "xls":
            from .admin_panel import send_results
            send_results(bot, conn, lock, chat, int(args[0]))
        elif act == "show":
            show_exam(chat, int(args[0]))
        elif act == "res":
            got = q("SELECT a.user_id, u.first_name, u.last_name, a.score_percent, a.correct_count, a.wrong_count "
                    "FROM attempts a LEFT JOIN users u ON u.user_id=a.user_id "
                    "WHERE a.exam_id=? AND a.status!='in_progress' "
                    "ORDER BY a.score_percent DESC, a.time_spent_sec", (int(args[0]),))
            lines = [f"{i}) {html.escape(' '.join(x for x in (f, l) if x) or str(u))}: {p}٪ (✅{ok} ❌{bad})"
                     for i, (u, f, l, p, ok, bad) in enumerate(got, 1)]
            for i in range(0, len(lines), 40):
                say(chat, "\n".join(lines[i:i + 40]))
            if not lines:
                say(chat, "هنوز کسی آزمون را تمام نکرده.")
        elif act == "del":
            eid = int(args[0])
            if q("SELECT 1 FROM attempts WHERE exam_id=? LIMIT 1", (eid,)):
                return say(chat, "کسی در این آزمون شرکت کرده؛ برای حفظ کارنامه‌ها فقط «توقف انتشار» ممکن است.")
            run(("DELETE FROM exam_questions WHERE exam_id=?", (eid,)), ("DELETE FROM exams WHERE id=?", (eid,)))
            backup()
            say(chat, "🗑 حذف شد.")
