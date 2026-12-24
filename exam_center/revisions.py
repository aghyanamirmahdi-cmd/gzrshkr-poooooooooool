# -*- coding: utf-8 -*-
"""اعمال بازنویسی سوال‌ها (data/revisions/*.json) روی دیتابیس موجود.

فقط سوالی به‌روز می‌شود که هنوز همان متن اولیه را دارد (old_hash)؛ پس ویرایش‌های مالک
از داخل ربات دست‌نخورده می‌ماند و اجرای دوباره بی‌اثر است. سوالی که در یک آزمون
نیمه‌تمام است به روشن‌شدن بعدی موکول می‌شود.
"""
import json
import time
from pathlib import Path

from .catalog import CHAPTER_TITLES
from .import_questions import connect, sync_exams, validate_row

REVISIONS_DIR = Path(__file__).resolve().parent.parent / "data" / "revisions"


def apply_revisions(db_path, folder=REVISIONS_DIR) -> int:
    conn = connect(str(db_path))
    done = 0
    try:
        conn.execute("BEGIN IMMEDIATE")
        for f in sorted(Path(folder).glob("*.json")):
            for item in json.loads(f.read_text(encoding="utf-8")):
                row, errors, _ = validate_row(item["question"], 1)
                if errors:
                    print("⚠️", errors[0])
                    continue
                cur = conn.execute("SELECT id, text_hash FROM questions WHERE external_id=?",
                                   (row["external_id"],)).fetchone()
                if cur is None or cur["text_hash"] != item["old_hash"]:
                    continue
                if conn.execute("SELECT 1 FROM attempt_answers x JOIN attempts a ON a.id=x.attempt_id "
                                "WHERE x.question_id=? AND a.status='in_progress' LIMIT 1", (cur["id"],)).fetchone():
                    continue
                sets = ", ".join(f"{k}=:{k}" for k in row if k != "external_id")
                conn.execute(f"UPDATE questions SET {sets}, updated_at=:now WHERE external_id=:external_id",
                             {**row, "now": int(time.time())})
                done += 1
        # نام کوتاه فصل‌ها روی سوال‌هایی که از قبل در دیتابیس‌اند
        for no, title in CHAPTER_TITLES.items():
            if no < 1000:
                conn.execute("UPDATE questions SET chapter_title=? WHERE chapter_no=? AND chapter_title<>?",
                             (title, no, title))
        sync_exams(conn)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    if done:
        print(f"✏️ {done} سوال بازنویسی شد.")
    return done
