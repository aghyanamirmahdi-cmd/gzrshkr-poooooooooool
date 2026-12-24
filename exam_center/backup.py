# -*- coding: utf-8 -*-
"""اتصال مرکز آزمون به بک‌آپ/بازیابی اکسلیِ ربات (همان الگوی wallet.py / gifts.py).

چرا لازم است؟ ربات روی دیسک موقت (مثل Render) اجرا می‌شود و بازیابی را از بک‌آپ پین‌شده در گروه انجام می‌دهد.
بدون این ماژول، با هر دیپلوی جدید سکه‌ها، آمار و کارنامه‌ی کاربران پاک می‌شد.
نکته: questions هم با id اصلی بک‌آپ می‌شود تا attempt_answers.question_id بعد از بازیابی سالم بماند.
"""
import time
from typing import Callable, Optional

# نام شیت → (نام جدول، ستون کلید؛ برای کلید ترکیبی: تاپل)
SHEETS = {
    "ex_questions": ("questions", "id"),
    "ex_deleted": ("deleted_questions", "question_id"),
    "ex_settings": ("exam_settings", "key"),
    "ex_exams": ("exams", "id"),
    "ex_exam_questions": ("exam_questions", ("exam_id", "question_id")),
    "ex_attempts": ("attempts", "id"),
    "ex_attempt_answers": ("attempt_answers", "id"),
    "ex_site_results": ("site_attempts", "uuid"),
    "ex_user_stats": ("exam_user_stats", "user_id"),
    "ex_coin_tx": ("coin_tx", "id"),
    "ex_reports": ("question_reports", "id"),
    "ex_cancels": ("exam_cancels", ("user_id", "created_at")),   # سقف لغو روزانه
}


def _default_exec() -> Callable:
    import bot_core
    return bot_core.db_exec


def _columns(table: str, db_exec: Callable):
    return [r["name"] for r in (db_exec(f"PRAGMA table_info({table})", fetchall=True) or [])]


def add_sheets(wb, db_exec: Optional[Callable] = None) -> None:
    db_exec = db_exec or _default_exec()
    for sheet, (table, _key) in SHEETS.items():
        cols = _columns(table, db_exec)
        if not cols:
            continue
        ws = wb.create_sheet(sheet)
        ws.append(cols)
        sql, params = f"SELECT * FROM {table}", ()
        if table == "exam_cancels":            # فقط لغوهای اخیر در سقف روزانه اثر دارند؛ فایل بی‌دلیل بزرگ نشود
            sql, params = sql + " WHERE created_at >= ?", (int(time.time()) - 2 * 86400,)
        for r in db_exec(sql, params, fetchall=True) or []:
            ws.append([r[c] for c in cols])
            # متنی که با «=» شروع می‌شود فرمول نیست؛ وگرنه در بازیابی خراب/گم می‌شود
            for cell in ws[ws.max_row]:
                if cell.data_type == "f":
                    cell.data_type = "s"


def restore_sheets(wb, merge: bool, db_exec: Optional[Callable] = None) -> int:
    """merge=True: ردیف‌های موجود دست‌نخورده می‌مانند. merge=False: جدول‌ها پاک و از نو پر می‌شوند."""
    db_exec = db_exec or _default_exec()
    restored = 0
    present = [s for s in SHEETS if s in wb.sheetnames]
    if not merge:
        for sheet in reversed(list(SHEETS)):
            if sheet in present:
                db_exec(f"DELETE FROM {SHEETS[sheet][0]}")
    for sheet in SHEETS:                       # ترتیب مهم است: questions → exams → attempts → answers → stats
        if sheet not in present:
            continue
        table, key = SHEETS[sheet]
        keys = key if isinstance(key, tuple) else (key,)
        # کلیدهای موجود پیش از درج خوانده می‌شوند تا دو لغو در یک ثانیه یکی حساب نشود
        existing = set()
        if merge:
            rows = db_exec(f"SELECT {','.join(keys)} FROM {table}", fetchall=True) or []
            existing = {tuple(r[k] for k in keys) for r in rows}
        info = db_exec(f"PRAGMA table_info({table})", fetchall=True) or []
        known = {r["name"] for r in info}
        # اکسل رشته‌ی خالی را «خانه‌ی خالی» برمی‌گرداند؛ در ستون متنیِ NOT NULL باید دوباره '' شود
        text_required = {r["name"] for r in info if r["notnull"] and r["type"].upper() == "TEXT"}
        ws = wb[sheet]
        hdr = [c.value for c in ws[1]]
        cols = [h for h in hdr if h in known]
        for row in ws.iter_rows(min_row=2, values_only=True):
            if not row or all(v is None for v in row):
                continue
            rec = dict(zip(hdr, row))
            ident = tuple(rec.get(k) for k in keys)
            if None in ident:
                continue
            if ident in existing:
                continue
            vals = tuple("" if rec.get(c) is None and c in text_required else rec.get(c) for c in cols)
            db_exec(f"INSERT OR IGNORE INTO {table} ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", vals)
            restored += 1
    return restored
