# -*- coding: utf-8 -*-
"""انتقال بانک سؤال از دیتابیس زنده‌ی ربات به سایت (مرحله‌ی ۱). دستور مالک: /examexport

تکه‌تکه و امضاشده به POST /api/exam/sync؛ اجرای دوباره داده‌ی تکراری نمی‌سازد.
چیزی در دیتابیس ربات تغییر نمی‌کند.
"""
import hashlib
import hmac
import json
import secrets
import sqlite3
import threading
import time
import urllib.error
import urllib.request

import online_pay

from .catalog import CHAPTER_TITLES, KONKUR_COEF, chapter_label, public_catalog

CHUNK_BYTES = 200_000
CHUNK_ROWS = 200
TIMEOUT = 60
_running = threading.Lock()


class ExportError(Exception):
    pass


def _mac(msg: bytes) -> str:
    key = hmac.new(online_pay._secret().encode(), b"exam-v1", hashlib.sha256).hexdigest().encode()
    return hmac.new(key, msg, hashlib.sha256).hexdigest()


def call(payload: dict) -> dict:
    body = json.dumps(payload, ensure_ascii=False).encode()
    stamp, nonce = str(int(time.time())), secrets.token_hex(16)
    req = urllib.request.Request(
        online_pay._site() + "/api/exam/sync", data=body, method="POST",
        headers={"Content-Type": "application/json", "User-Agent": "SWMC-Bot/1.0",
                 "X-Bot-Time": stamp, "X-Bot-Nonce": nonce,
                 "X-Bot-Sign": _mac(f"req.{stamp}.{nonce}.".encode() + body)})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as res:
            raw, sign = res.read(1_000_000), res.headers.get("X-Site-Sign", "")
    except urllib.error.HTTPError as e:
        hint = {401: "کلید BOT_PAY_SECRET یا ساعت دو طرف یکی نیست", 404: "فایل‌های جدید سایت آپلود نشده‌اند",
                409: "سایت ورود را نپذیرفت (مرجع شده یا انتقال دیگری شروع شده)", 413: "درخواست بزرگ است",
                500: "خطای سایت؛ لاگ EXAMSYNC را ببین"}.get(e.code, "")
        raise ExportError(f"خطای HTTP {e.code} {hint}".strip())
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        reason = getattr(e, "reason", e)      # علت واقعی: مهلت، رد اتصال، DNS، گواهی …
        raise ExportError(f"سایت در دسترس نیست ({type(e).__name__}: {str(reason)[:120]})")
    if not hmac.compare_digest(sign.encode(), _mac(f"res.{nonce}.".encode() + raw).encode()):
        raise ExportError("امضای پاسخ سایت معتبر نیست (آیا فایل‌های جدید سایت آپلود شده‌اند؟)")
    return json.loads(raw)


def snapshot(conn, lock) -> dict:
    """همه‌ی داده‌ها در یک قفل خوانده می‌شوند تا تصویر یک‌دست باشد."""
    def rows(sql):
        cur = conn.cursor()
        cur.row_factory = sqlite3.Row
        return [dict(r) for r in cur.execute(sql).fetchall()]

    with lock:
        questions = rows("SELECT external_id, subject, book, chapter_no, chapter_title, topic, difficulty, text, "
                         "option_1, option_2, option_3, option_4, correct_index, explanation, tags, text_hash, "
                         "is_active, created_at, updated_at FROM questions ORDER BY id")
        exams = rows("SELECT slug, title, description, chapter_no, question_count, duration_sec, difficulty, "
                     "is_active, sort_order, created_at FROM exams ORDER BY id")
        links = rows("SELECT e.slug, q.external_id, x.position FROM exam_questions x JOIN exams e ON e.id=x.exam_id "
                     "JOIN questions q ON q.id=x.question_id ORDER BY x.exam_id, x.position")
        deleted = rows("SELECT q.external_id, d.was_active, d.deleted_at FROM deleted_questions d "
                       "JOIN questions q ON q.id=d.question_id")
        settings = rows("SELECT key, value FROM exam_settings WHERE key='closed' "
                        "OR key LIKE 'hide!_ch:%' ESCAPE '!' OR key LIKE 'block:%'")

    def dump(v):
        return json.dumps(v, ensure_ascii=False)

    nos = set(CHAPTER_TITLES) | {q["chapter_no"] for q in questions}
    settings += [{"key": "catalog:university", "value": dump(public_catalog("university"))},
                 {"key": "catalog:konkur", "value": dump(public_catalog("konkur"))},
                 {"key": "konkur_coef", "value": dump(KONKUR_COEF)},
                 {"key": "chapter_labels", "value": dump({str(n): chapter_label(n) for n in sorted(nos)})}]
    # ترتیب مهم است: پیوندها بعد از سؤال و آزمون
    return {"questions": questions, "exams": exams, "exam_questions": links, "deleted": deleted, "settings": settings}


def expected_counts(data: dict) -> dict:
    q = data["questions"]
    return {"questions": len(q), "active": sum(1 for r in q if r["is_active"]),
            "chapters": len({r["chapter_no"] for r in q}), "exams": len(data["exams"]),
            "exam_questions": len(data["exam_questions"]), "deleted": len(data["deleted"])}


def chunks(rows: list):
    part, size = [], 0
    for r in rows:
        n = len(json.dumps(r, ensure_ascii=False).encode())
        if part and (size + n > CHUNK_BYTES or len(part) >= CHUNK_ROWS):
            yield part
            part, size = [], 0
        part.append(r)
        size += n
    if part:
        yield part


def export(conn, lock, send=None):
    """(انتظار، دریافت‌شده) را برمی‌گرداند."""
    send = send or call
    data, run = snapshot(conn, lock), secrets.token_hex(16)
    send({"op": "begin", "run": run})
    for table, rows in data.items():
        for part in chunks(rows):
            send({"op": "rows", "run": run, "table": table, "rows": part})
    return expected_counts(data), send({"op": "finish", "run": run})["counts"]


LABELS = {"questions": "سؤال", "active": "سؤال فعال", "chapters": "فصل", "exams": "آزمون",
          "exam_questions": "سؤالِ آزمون‌های جامع", "deleted": "سؤال حذف‌شده"}


def report(want: dict, got: dict) -> str:
    ok = want == got
    lines = ["✅ انتقال کامل شد و همه‌ی تعدادها برابرند." if ok else "⚠️ تعدادها برابر نیستند:", "", "ربات ← سایت"]
    lines += [f"{'✅' if want[k] == got.get(k) else '❌'} {label}: {want[k]} ← {got.get(k)}" for k, label in LABELS.items()]
    return "\n".join(lines)


def register_export(bot, conn, lock) -> None:
    from .qbank import owner_ids

    def run(chat):
        try:
            bot.send_message(chat, report(*export(conn, lock)))
        except ExportError as e:
            bot.send_message(chat, f"❌ انتقال ناتمام ماند: {e}\nدوباره /examexport بزن.", parse_mode="")
        except Exception as e:
            print(f"[exam_center] export failed: {type(e).__name__}: {e}")
            bot.send_message(chat, f"❌ انتقال ناتمام ماند ({type(e).__name__}).", parse_mode="")
        finally:
            _running.release()

    @bot.message_handler(commands=["examexport"], chat_types=["private"],
                         func=lambda m: m.from_user.id in owner_ids())
    def cmd_export(m):
        if not online_pay.enabled():
            bot.send_message(m.chat.id, "⚠️ اول SITE_URL (با https) و BOT_PAY_SECRET را تنظیم کن.")
            return
        if not _running.acquire(blocking=False):
            bot.send_message(m.chat.id, "⏳ انتقال قبلی هنوز در جریان است.")
            return
        bot.send_message(m.chat.id, "⏳ انتقال بانک سؤال به سایت شروع شد…")
        threading.Thread(target=run, args=(m.chat.id,), daemon=True).start()
