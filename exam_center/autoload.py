# -*- coding: utf-8 -*-
"""واردکردن خودکار سوال‌ها هنگام روشن شدن ربات (روی Render رایگان به ترمینال نیاز نیست).

همه‌ی فایل‌های data/*.json و data/*.csv (به‌جز قالب) Import می‌شوند. فقط سوال‌های تازه اضافه می‌شوند تا ویرایش‌های مالک از داخل ربات برنگردد.
"""
from pathlib import Path

from .import_questions import main as import_main
from .revisions import apply_revisions

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
# فایل‌های داخل data/ که بانک سوال نیستند
NOT_QUESTIONS = {"questions_template.csv", "combos.json", "slang.json"}


def load_question_files(db_path=None) -> None:
    if db_path is None:
        from config import DB_PATH as db_path
    for f in sorted(DATA_DIR.glob("*")):
        if f.suffix.lower() not in (".json", ".csv") or f.name in NOT_QUESTIONS:
            continue
        code = import_main([str(f), "--db", str(db_path), "--sync-exams", "--only-new"])
        if code:
            print(f"⚠️ فایل سوال {f.name} وارد نشد (کد {code}).")
    try:
        apply_revisions(db_path)
    except Exception as e:  # خطای بازنویسی نباید جلوی روشن‌شدن ربات را بگیرد
        print(f"⚠️ بازنویسی سوال‌ها اعمال نشد: {e}")
