# -*- coding: utf-8 -*-
"""لاگ خطای مرکز آزمون؛ در دیتابیس ربات می‌ماند و مالک با /examlog می‌بیند."""
import time

KEEP = 300


def log(tag: str, message) -> None:
    text = f"{type(message).__name__}: {message}" if isinstance(message, BaseException) else str(message)
    print(f"[exam_center] {tag}: {text}")
    try:
        import bot_core
        with bot_core.db_lock:
            c = bot_core.conn
            c.execute("INSERT INTO exam_error_log (created_at, tag, message) VALUES (?,?,?)",
                      (int(time.time()), tag, text[:500]))
            c.execute("DELETE FROM exam_error_log WHERE id <= (SELECT MAX(id) FROM exam_error_log) - ?", (KEEP,))
            c.commit()
    except Exception as e:           # خود لاگ نباید کار اصلی را خراب کند
        print(f"[exam_center] errlog failed: {e!r}")


def report(conn, lock, limit: int = 20) -> str:
    with lock:
        rows = conn.execute("SELECT created_at, tag, message FROM exam_error_log ORDER BY id DESC LIMIT ?",
                            (limit,)).fetchall()
    if not rows:
        return "✅ خطایی ثبت نشده است."
    lines = [f"{time.strftime('%m-%d %H:%M', time.gmtime(r[0] + 12600))} {r[1]}: {r[2]}" for r in rows]
    return "\n\n".join(lines)[:4000]
