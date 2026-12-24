# -*- coding: utf-8 -*-
"""دریافت نتیجه‌ی آزمون‌ها و گزارش اشکال از سایت (مرحله‌ی ۵).

سایت به ربات وصل نمی‌شود؛ ربات صف ec_outbox را با op=outbox می‌خواند و فقط بعد از ذخیره‌ی موفق ack می‌فرستد.
هر نتیجه با uuid یک‌بار ثبت می‌شود (جدول site_attempts). آزمون‌های تأییدشده‌ی چند روز اخیر هم دوباره
خوانده می‌شوند تا اگر ربات از بک‌آپ قدیمی بازیابی شد، چیزی گم نشود (بدون پیام دوباره).
"""
import json
import sqlite3
import threading
import time

import coins as coins_ledger
import online_pay

from . import config as cfg
from . import errlog, site_access, site_export
from .service import MARKED_TITLE, MISTAKES_TITLE, REPORT_REASONS

INTERVAL = 20
MAX_BACKOFF = 300
ALERT_AFTER = 5           # قطعی کوتاه خبر داده نمی‌شود؛ با فاصله‌ی افزایشی، پنجمین خطا حدود ۱۰ دقیقه بعد است
RECOVER_EVERY = 1800
RECOVER_WINDOW = 3 * 86400
FIRST_RECOVER_WINDOW = 14 * 86400
_lock = threading.Lock()
_service = None

_Q_COLS = ("external_id", "subject", "book", "chapter_no", "chapter_title", "topic", "difficulty", "text",
           "option_1", "option_2", "option_3", "option_4", "correct_index", "explanation", "tags", "text_hash")


def _question_id(cur, q: dict) -> int:
    """شناسه‌ی داخلی سؤال؛ اگر در ربات نبود، غیرفعال اضافه می‌شود تا PDF ناقص نشود."""
    row = cur.execute("SELECT id FROM questions WHERE external_id=?", (q["external_id"],)).fetchone()
    if row:
        return row["id"]
    now = int(time.time())
    cur.execute(f"INSERT INTO questions ({','.join(_Q_COLS)}, is_active, created_at, updated_at) "
                f"VALUES ({','.join('?' * len(_Q_COLS))}, 0, ?, ?)",
                tuple(q[c] for c in _Q_COLS) + (now, now))
    return cur.lastrowid


def _daily_coins(cur, d: dict) -> int:
    """همان قاعده‌ی سکه‌ی ExamService._finalize."""
    is_review = not d["exam_slug"] and d["title"] in (MISTAKES_TITLE, MARKED_TITLE)
    if is_review or d["is_practice"] or d["correct_count"] + d["wrong_count"] < cfg.COINS_MIN_ANSWERED:
        return 0
    rule = coins_ledger.rules(cur)
    base = d["correct_count"] * rule["rule_per_correct"]
    if d["score_percent"] >= 100:
        base += rule["rule_bonus_100"]
    elif d["score_percent"] >= 80:
        base += rule["rule_bonus_80"]
    day = (d["finished_at"] + cfg.DAY_OFFSET_SEC) // 86400
    earned = cur.execute(
        "SELECT COALESCE(SUM(coins_awarded),0) AS s FROM attempts "
        "WHERE user_id=? AND status!='in_progress' AND (finished_at + ?)/86400 = ?",
        (d["user_id"], cfg.DAY_OFFSET_SEC, day)).fetchone()["s"]
    return max(0, min(base, rule["rule_daily_cap"] - earned))


def save_attempt(db, d: dict, acked: bool):
    """(attempt_id, coins) یا None اگر کاربر هنوز در دیتابیس ربات نیست. کل ثبت اتمیک است."""
    with db.tx() as cur:
        seen = cur.execute("SELECT attempt_id FROM site_attempts WHERE uuid=?", (d["uuid"],)).fetchone()
        if seen:
            row = cur.execute("SELECT coins_awarded FROM attempts WHERE id=?", (seen["attempt_id"],)).fetchone()
            return seen["attempt_id"], (row["coins_awarded"] if row else int(d["coins_awarded"] or 0))
        # دیتابیس تازه و هنوز بازیابی‌نشده: ثبت نمی‌شود تا بعداً دوباره بیاید
        if not cur.execute("SELECT 1 FROM users WHERE user_id=?", (d["user_id"],)).fetchone():
            return None
        coins = int(d["coins_awarded"] or 0) if acked else _daily_coins(cur, d)
        exam = (cur.execute("SELECT id FROM exams WHERE slug=?", (d["exam_slug"],)).fetchone()
                if d["exam_slug"] else None)
        cur.execute(
            "INSERT INTO attempts (user_id, exam_id, title, chapter_no, total_questions, duration_sec, started_at, "
            "deadline_at, finished_at, status, correct_count, wrong_count, blank_count, score_percent, "
            "time_spent_sec, coins_awarded, post_done, is_practice, negative_marking) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,0,?,?)",
            (d["user_id"], exam["id"] if exam else None, d["title"], d["chapter_no"], d["total_questions"],
             d["duration_sec"], d["started_at"], d["deadline_at"], d["finished_at"], d["status"],
             d["correct_count"], d["wrong_count"], d["blank_count"], d["score_percent"], d["time_spent_sec"],
             coins, d["is_practice"], d["negative_marking"]))
        aid = cur.lastrowid
        for x in d["answers"]:
            cur.execute(
                "INSERT INTO attempt_answers (attempt_id, question_id, position, option_order, selected_index, "
                "is_marked, is_correct, answered_at) VALUES (?,?,?,?,?,?,?,?)",
                (aid, _question_id(cur, x["q"]), x["position"], json.dumps(x["option_order"]),
                 x["selected_index"], x["is_marked"], x["is_correct"], x["answered_at"]))
        is_review = exam is None and d["title"] in (MISTAKES_TITLE, MARKED_TITLE)
        total = d["correct_count"] + d["wrong_count"] + (0 if d["is_practice"] else d["blank_count"])
        cur.execute(
            "INSERT INTO exam_user_stats (user_id, coins, total_attempts, total_questions, total_correct, "
            "best_percent, last_attempt_at) VALUES (?,?,1,?,?,?,?) "
            "ON CONFLICT(user_id) DO UPDATE SET coins=coins+excluded.coins, total_attempts=total_attempts+1, "
            "total_questions=total_questions+excluded.total_questions, "
            "total_correct=total_correct+excluded.total_correct, "
            "best_percent=MAX(best_percent, excluded.best_percent), "
            "last_attempt_at=MAX(COALESCE(last_attempt_at,0), excluded.last_attempt_at)",
            (d["user_id"], coins, total, d["correct_count"],
             0 if d["is_practice"] or is_review else d["score_percent"], d["finished_at"]))
        coins_ledger.log(cur, d["user_id"], coins, "exam", f"exam:{aid}")
        cur.execute("INSERT INTO site_attempts (uuid, attempt_id, created_at) VALUES (?,?,?)",
                    (d["uuid"], aid, int(time.time())))
    return aid, coins


def _effects(service, aid: int, d: dict, acked: bool) -> None:
    """رکورد تست، کیف پول و پیام کارنامه؛ مثل آزمون داخل ربات، فقط یک‌بار."""
    if service.db.run("UPDATE attempts SET post_done=1 WHERE id=? AND post_done=0", (aid,)) != 1:
        return
    if not service.on_finished:
        return
    a = dict(service.db.one("SELECT * FROM attempts WHERE id=?", (aid,)))
    a["silent"] = acked
    a["result_url"] = f"{online_pay._site()}/exam?result={int(d['id'])}"
    try:
        service.on_finished(a)
    except Exception as e:
        errlog.log("results", f"effects failed for {aid}: {e!r}")


def save_report(service, d: dict) -> bool:
    with service.db.tx() as cur:
        if not cur.execute("SELECT 1 FROM users WHERE user_id=?", (d["user_id"],)).fetchone():
            return False
        qid = _question_id(cur, d["q"])
        cur.execute("INSERT OR IGNORE INTO question_reports (question_id, user_id, reason, created_at) "
                    "VALUES (?,?,?,?)", (qid, d["user_id"], d["reason"], d["created_at"]))
        new = cur.rowcount == 1
    if new and service.on_report:
        service.on_report({"user_id": d["user_id"], "question_id": qid, "chapter_no": d["q"]["chapter_no"],
                           "text": d["q"]["text"], "reason": REPORT_REASONS.get(d["reason"], d["reason"])})
    return True


def sync_once(service, since: int = 0, send=None) -> set:
    """همه‌ی صفحه‌های صف را می‌خواند؛ آیدی کاربرانی که نتیجه‌ی تازه داشتند را برمی‌گرداند."""
    send = send or site_export.call
    users, after = set(), 0
    with _lock:
        while True:
            page = send({"op": "outbox", "after": after, "since": since})
            done = []
            for item in page.get("items", []):
                kind, d, acked = item["kind"], item.get("data"), bool(item.get("acked"))
                ack = {"id": item["id"]}
                try:
                    if kind == "attempt":
                        saved = save_attempt(service.db, d, acked)
                        if saved is None:
                            continue
                        _effects(service, saved[0], d, acked)
                        ack["coins"] = int(saved[1])
                        if not acked:
                            users.add(int(d["user_id"]))
                    elif kind == "report":
                        if not save_report(service, d):
                            continue
                    elif kind != "gone":
                        continue          # نوع ناشناخته: تأیید نمی‌شود
                except (sqlite3.Error, KeyError, TypeError, ValueError) as e:
                    errlog.log("results", f"item {item.get('id')} not saved: {type(e).__name__}: {e}")
                    continue
                if not acked:
                    done.append(ack)
            if done:
                send({"op": "ack", "items": done})
            nxt = int(page.get("next", after))
            if not page.get("more") or nxt <= after:
                return users
            after = nxt


def _run(service, since: int = 0) -> None:
    users = sync_once(service, since)
    if users:       # موجودی سکه‌ی تازه به سایت برگردد
        site_access.push(users, _access_check)


def sync_before_report(timeout: float = 15) -> None:
    """همگام‌سازی فوری پیش از ساخت PDF؛ اگر سایت کند بود، گزارش منتظر نمی‌ماند."""
    if _service is None:
        return

    def work():
        try:
            _run(_service)
        except Exception as e:
            errlog.log("pdf-sync", e)

    t = threading.Thread(target=work, daemon=True)
    t.start()
    t.join(timeout)


def _loop(service):
    delay, fails, recovered, window = INTERVAL, 0, 0.0, FIRST_RECOVER_WINDOW
    while True:
        time.sleep(delay)
        try:
            now = time.time()
            if now - recovered >= RECOVER_EVERY:
                _run(service, since=int(now) - window)
                recovered, window = now, RECOVER_WINDOW
            else:
                _run(service)
            delay, fails = INTERVAL, 0
        except Exception as e:
            delay = min(MAX_BACKOFF, delay * 2)
            fails += 1
            if fails == ALERT_AFTER:      # هر قطعی فقط یک بار
                errlog.log("results", e)


_access_check = None


def register_site_results(service, access_check) -> None:
    global _service, _access_check
    if not online_pay.enabled():
        return
    _service, _access_check = service, access_check
    threading.Thread(target=_loop, args=(service,), daemon=True, name="exam-results").start()
