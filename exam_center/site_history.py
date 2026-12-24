# -*- coding: utf-8 -*-
"""انتقال سوابق آزمون ربات به سایت (مرحله‌ی ۷). دستور مالک: /examhistory

اجرای دوباره بی‌خطر است (uuid ثابت). سکه و پاداش دوباره حساب نمی‌شود. آزمون‌های آمده از سایت فرستاده نمی‌شوند.
"""
import hashlib
import json
import sqlite3
import threading

import online_pay

from . import errlog, site_export

BATCH_ROWS = 20
BATCH_BYTES = 200_000
_running = threading.Lock()

_COLS = ("user_id", "title", "chapter_no", "total_questions", "duration_sec", "started_at", "deadline_at",
         "finished_at", "status", "correct_count", "wrong_count", "blank_count", "score_percent",
         "time_spent_sec", "coins_awarded", "is_practice", "negative_marking")


def attempts(conn, lock):
    """آزمون‌های تمام‌شده‌ی خود ربات، یکی‌یکی (قفل بین ردیف‌ها آزاد می‌شود)."""
    def rows(sql, p=()):
        with lock:
            cur = conn.cursor()
            cur.row_factory = sqlite3.Row
            return [dict(r) for r in cur.execute(sql, p).fetchall()]

    ids = rows("SELECT id FROM attempts WHERE status!='in_progress' "
               "AND id NOT IN (SELECT attempt_id FROM site_attempts) ORDER BY id")
    for i in ids:
        got = rows("SELECT a.*, e.slug AS exam_slug FROM attempts a LEFT JOIN exams e ON e.id=a.exam_id "
                   "WHERE a.id=?", (i["id"],))
        if not got:
            continue
        a = got[0]
        item = {c: a[c] for c in _COLS}
        item["uuid"] = hashlib.md5(f"bot:{a['user_id']}:{a['id']}:{a['started_at']}".encode()).hexdigest()
        item["exam_slug"] = a["exam_slug"]
        item["answers"] = rows(
            "SELECT q.external_id, x.position, x.option_order, x.selected_index, x.is_marked, x.is_correct, "
            "x.answered_at FROM attempt_answers x JOIN questions q ON q.id=x.question_id "
            "WHERE x.attempt_id=? ORDER BY x.position", (a["id"],))
        yield item


def export(conn, lock, send=None) -> dict:
    send = send or site_export.call
    total = {"saved": 0, "existing": 0, "failed": 0}
    part, size = [], 0

    def flush():
        got = send({"op": "history", "rows": part})
        for k in total:
            total[k] += int(got.get(k, 0))

    for item in attempts(conn, lock):
        n = len(json.dumps(item, ensure_ascii=False).encode())
        if part and (len(part) >= BATCH_ROWS or size + n > BATCH_BYTES):
            flush()
            part, size = [], 0
        part.append(item)
        size += n
    if part:
        flush()
    return total


def register_history(bot, conn, lock) -> None:
    from .qbank import owner_ids

    def run(chat):
        try:
            r = export(conn, lock)
            text = (f"✅ انتقال سوابق تمام شد.\nتازه: {r['saved']}\nاز قبل موجود: {r['existing']}\n"
                    f"ناموفق: {r['failed']}")
            if r["failed"]:
                errlog.log("history", f"{r['failed']} attempts rejected by site")
                text += "\nاول /examexport و بعد دوباره /examhistory را بزن؛ علت در لاگ پنل سایت است."
            bot.send_message(chat, text, parse_mode="")
        except Exception as e:
            errlog.log("history", e)
            bot.send_message(chat, f"❌ انتقال ناتمام ماند: {e}\nدوباره /examhistory بزن.", parse_mode="")
        finally:
            _running.release()

    @bot.message_handler(commands=["examhistory"], chat_types=["private"],
                         func=lambda m: m.from_user.id in owner_ids())
    def cmd_history(m):
        if not online_pay.enabled():
            bot.send_message(m.chat.id, "⚠️ اول SITE_URL (با https) و BOT_PAY_SECRET را تنظیم کن.")
            return
        if not _running.acquire(blocking=False):
            bot.send_message(m.chat.id, "⏳ انتقال قبلی هنوز در جریان است.")
            return
        bot.send_message(m.chat.id, "⏳ انتقال سوابق به سایت شروع شد…")
        threading.Thread(target=run, args=(m.chat.id,), daemon=True).start()

    @bot.message_handler(commands=["examlog"], chat_types=["private"],
                         func=lambda m: m.from_user.id in owner_ids())
    def cmd_log(m):
        bot.send_message(m.chat.id, errlog.report(conn, lock), parse_mode="")
