# -*- coding: utf-8 -*-
"""وقتی سایت مرجع سؤال است: بانک سؤال از سایت خوانده و در ربات اعمال می‌شود (برای PDF و سوابق).

چیزی پاک نمی‌شود؛ آزمونی که در سایت نیست فقط غیرفعال می‌شود. مدیریت سؤال در ربات به لینک پنل تبدیل می‌شود.
"""
import threading
import time

import online_pay

from . import errlog, site_export

INTERVAL = 60
FLAG = "site_authority"
STATES = ("exam_qbank", "exam_qedit", "exam_jame")
CALLBACKS = ("qb:", "qe:", "jx:")
_rev = None          # فقط در حافظه: بعد از هر ری‌استارت/بازیابی دوباره کامل خوانده می‌شود
_TABLES = ("questions", "exams", "exam_questions", "deleted", "settings")
_Q = ("external_id", "subject", "book", "chapter_no", "chapter_title", "topic", "difficulty", "text", "option_1",
      "option_2", "option_3", "option_4", "correct_index", "explanation", "tags", "text_hash", "is_active",
      "created_at", "updated_at")
_X = ("slug", "title", "description", "chapter_no", "question_count", "duration_sec", "difficulty", "is_active",
      "sort_order", "created_at")


class Changed(Exception):
    pass


def _set_flag(db, on: bool) -> None:
    if on:
        db.run("INSERT OR REPLACE INTO exam_settings (key, value) VALUES (?, '1')", (FLAG,))
    else:
        db.run("DELETE FROM exam_settings WHERE key=?", (FLAG,))


def is_site_authority(db) -> bool:
    return db.one("SELECT 1 FROM exam_settings WHERE key=?", (FLAG,)) is not None


def fetch(send, known):
    """None یعنی تغییری نیست یا سایت مرجع نیست؛ وگرنه (authority, rev, data)."""
    data, rev = {}, None
    for table in _TABLES:
        rows = data[table] = []
        while True:
            got = send({"op": "bank", "table": "" if rev is None else table, "offset": len(rows), "rev": known})
            if not got.get("authority"):
                return False, None, None
            if got.get("same"):
                return True, known, None
            if rev is not None and got["rev"] != rev:
                raise Changed()
            rev = got["rev"]
            rows += got["rows"]
            if not got.get("more"):
                break
    return True, rev, data


def apply(db, data: dict) -> None:
    if not data["questions"]:
        raise ValueError("بانک سؤال سایت خالی است؛ چیزی تغییر نکرد")
    with db.tx() as cur:
        def one(sql, p):
            return cur.execute(sql, p).fetchone()

        def upsert(table, key, cols, row):
            values = [row[c] for c in cols]
            if one(f"SELECT 1 FROM {table} WHERE {key}=?", (row[key],)):
                cur.execute(f"UPDATE {table} SET {','.join(c + '=?' for c in cols)} WHERE {key}=?", values + [row[key]])
            else:
                cur.execute(f"INSERT INTO {table} ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", values)

        for q in data["questions"]:
            upsert("questions", "external_id", _Q, q)
        for x in data["exams"]:
            upsert("exams", "slug", _X, x)
        slugs = {x["slug"] for x in data["exams"]}
        for row in cur.execute("SELECT id, slug FROM exams").fetchall():
            if row["slug"] not in slugs:
                cur.execute("UPDATE exams SET is_active=0 WHERE id=?", (row["id"],))
        qid = {r["external_id"]: r["id"] for r in cur.execute("SELECT id, external_id FROM questions").fetchall()}
        eid = {r["slug"]: r["id"] for r in cur.execute("SELECT id, slug FROM exams").fetchall()}
        for slug in slugs:
            cur.execute("DELETE FROM exam_questions WHERE exam_id=?", (eid[slug],))
        for link in data["exam_questions"]:
            cur.execute("INSERT OR IGNORE INTO exam_questions (exam_id, question_id, position) VALUES (?,?,?)",
                        (eid[link["slug"]], qid[link["external_id"]], link["position"]))
        for q in data["questions"]:
            cur.execute("DELETE FROM deleted_questions WHERE question_id=?", (qid[q["external_id"]],))
        for d in data["deleted"]:
            cur.execute("INSERT INTO deleted_questions (question_id, was_active, deleted_at) VALUES (?,?,?)",
                        (qid[d["external_id"]], d["was_active"], d["deleted_at"]))
        cur.execute("DELETE FROM exam_settings WHERE key='closed' OR key LIKE 'hide!_ch:%' ESCAPE '!'")
        for s in data["settings"]:
            cur.execute("INSERT INTO exam_settings (key, value) VALUES (?,?)", (s["name"], s["value"]))


def sync_once(db, send=None) -> bool:
    """True اگر بانک تازه اعمال شد."""
    global _rev
    send = send or site_export.call
    authority, rev, data = fetch(send, _rev)
    if not authority:
        _rev = None
        _set_flag(db, False)
        return False
    if data is not None:
        apply(db, data)
        _rev = rev
    _set_flag(db, True)          # فقط بعد از اعمال موفق
    return data is not None


def _loop(db):
    last = ""
    while True:
        time.sleep(INTERVAL)
        try:
            sync_once(db)
            last = ""
        except Changed:
            pass                  # وسط خواندن ویرایش شد؛ دور بعد
        except Exception as e:
            if str(e) != last:
                last = str(e)
                errlog.log("bank", e)


def register_site_bank(bot, db) -> None:
    """باید قبل از register_qbank/qmanage/jame صدا زده شود تا زودتر از آن‌ها پیام را بگیرد."""
    import bot_core
    from .qbank import owner_ids
    from .qmanage import editor_ids

    def panel() -> str:
        return f"{online_pay._site()}/exam/admin"

    def staff(uid) -> bool:
        return uid in owner_ids() or uid in editor_ids()

    def blocked(m) -> bool:
        if getattr(m.chat, "type", "") != "private" or not staff(m.from_user.id) or not is_site_authority(db):
            return False
        text = (getattr(m, "text", None) or "").strip()
        state = (bot_core.get_state(m.from_user.id) or {}).get("state")
        command = text.split()[0].split("@")[0] if text.startswith("/") else ""
        button = bot_core.ADMIN_BUTTONS.get("exam_qbank", "📝 بانک سوال")
        if command in ("/qedit", "/qbank", "/examexport") or text == button:
            return True
        return state in STATES and not text.startswith("/")

    def notice(chat, uid):
        bot_core.clear_state(uid)
        bot.send_message(chat, f"ℹ️ مدیریت سؤال و آزمون جامع به سایت منتقل شده است:\n{panel()}", parse_mode="")

    @bot.message_handler(content_types=["text", "document", "poll"], func=blocked)
    def on_message(m):
        notice(m.chat.id, m.from_user.id)

    @bot.callback_query_handler(func=lambda c: (c.data or "").startswith(CALLBACKS)
                                and staff(c.from_user.id) and is_site_authority(db))
    def on_callback(c):
        bot.answer_callback_query(c.id)
        notice(c.message.chat.id, c.from_user.id)

    if online_pay.enabled():
        threading.Thread(target=_loop, args=(db,), daemon=True, name="exam-bank").start()
