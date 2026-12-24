# -*- coding: utf-8 -*-
"""واردکردن سوال‌ها از JSON یا CSV به دیتابیس مرکز آزمون.

اجرا (از ریشه‌ی پروژه، کنار main.py):
    python -m exam_center.import_questions data/questions_sample_30.json --dry-run
    python -m exam_center.import_questions data/questions_sample_30.json --sync-exams
    python -m exam_center.import_questions data/batch02.csv --db /data/study_reports.db

ویژگی‌ها:
  • اعتبارسنجی کامل (۴ گزینه‌ی غیرتکراری، پاسخ ۱ تا ۴، سطح ۱ تا ۳، طول‌ها و ...)
  • Upsert بر اساس id ثابت هر سوال؛ اجرای دوباره، سوال تکراری نمی‌سازد
  • تشخیص سوال هم‌متن با id متفاوت (تکراری) و رد آن
  • همه‌چیز در یک تراکنش: اگر خطا باشد (و --skip-invalid نباشد) هیچ‌چیز نوشته نمی‌شود
  • --sync-exams: برای هر فصل و برای آزمون جامع، قالب آزمون‌های آماده را می‌سازد
"""
import argparse
import csv
import hashlib
import json
import os
import re
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    from . import config as cfg
    from .db import SCHEMA_PATH
    from .catalog import CHAPTER_TITLES, chapter_label, resolve_chapter
except ImportError:                      # اجرای مستقیم فایل
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from exam_center import config as cfg
    from exam_center.db import SCHEMA_PATH
    from exam_center.catalog import CHAPTER_TITLES, chapter_label, resolve_chapter

_FA = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")
_ZW = re.compile("[\u200b\u200e\u200f\u202a-\u202e\ufeff]")      # کاراکترهای نامرئی جهت‌دار
_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

DIFF_MAP = {"1": 1, "2": 2, "3": 3, "easy": 1, "medium": 2, "hard": 3,
            "آسان": 1, "متوسط": 2, "سخت": 3, "ساده": 1}
LETTER_MAP = {"a": 1, "b": 2, "c": 3, "d": 4, "الف": 1, "ب": 2, "ج": 3, "د": 4}
SIZES = [10, 20, 30, 50, 100, 150]


# ---------------------------------------------------------------------
# نرمال‌سازی و اعتبارسنجی
# ---------------------------------------------------------------------
def norm_text(s: Any) -> str:
    """یکسان‌سازی ی/ک عربی، حذف کاراکترهای نامرئی/کنترلی، تمیزکردن فاصله‌ها (خط جدید حفظ می‌شود)."""
    if s is None:
        return ""
    s = str(s).replace("ي", "ی").replace("ك", "ک").replace("ۀ", "هٔ")
    s = _ZW.sub("", s)
    s = _CTRL.sub("", s)
    s = "\n".join(re.sub(r"[ \t]+", " ", line).strip() for line in s.replace("\r", "").split("\n"))
    return s.strip()


def text_hash(q: str, options=()) -> str:
    """اثر سوال = متن + گزینه‌ها (بدون توجه به ترتیب)؛ صورت‌سوال‌های تکراری مثل «کدام صحیح است؟» زیادند."""
    key = re.sub(r"[\s\W_]+", "", norm_text(q).lower())
    # در گزینه‌ها علامت‌ها معنا دارند (+ و −، < و >)؛ فقط فاصله حذف می‌شود
    key += "".join(sorted("|" + re.sub(r"\s+", "", norm_text(o).lower()) for o in options))
    return hashlib.sha1(key.encode("utf-8")).hexdigest()


def _to_int(v: Any) -> Optional[int]:
    try:
        if isinstance(v, bool):
            return None
        s = str(v).strip().translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"))
        return int(s)
    except (TypeError, ValueError):
        return None


def validate_row(raw: Dict[str, Any], idx: int) -> Tuple[Optional[dict], List[str], List[str]]:
    """(ردیف پاک‌شده، خطاها، هشدارها) را برمی‌گرداند."""
    errs: List[str] = []
    warns: List[str] = []
    g = lambda k: raw.get(k)

    ext = norm_text(g("id"))
    if not ext or not re.fullmatch(r"[A-Za-z0-9._\-]{3,64}", ext):
        errs.append("id لازم است (۳ تا ۶۴ نویسه: حروف لاتین، عدد، . _ -)")

    q = norm_text(g("question"))
    if len(q) < 10:
        errs.append("متن سوال خالی یا خیلی کوتاه است")
    if len(q) > 1500:
        errs.append("متن سوال بیش از ۱۵۰۰ نویسه است")

    opts_raw = g("options")
    if opts_raw is None:
        opts_raw = [g(f"option_{i}") for i in range(1, 5)]
    if not isinstance(opts_raw, list) or len(opts_raw) != 4:
        errs.append("دقیقاً ۴ گزینه لازم است")
        opts = []
    else:
        opts = [norm_text(o) for o in opts_raw]
        if any(not o for o in opts):
            errs.append("گزینه‌ی خالی وجود دارد")
        if any(len(o) > 500 for o in opts):
            errs.append("طول یک گزینه بیش از ۵۰۰ نویسه است")
        if len({o.lower() for o in opts}) != 4 and all(opts):
            errs.append("گزینه‌ها باید با هم متفاوت باشند")

    corr_raw = g("correct_option")
    corr = _to_int(corr_raw)
    if corr is None and corr_raw is not None:
        corr = LETTER_MAP.get(str(corr_raw).strip().lower())
    if corr is None or not 1 <= corr <= 4:
        errs.append("correct_option باید ۱ تا ۴ (یا A تا D) باشد")

    subject, ch = resolve_chapter(norm_text(g("subject")), _to_int(g("chapter_no")))
    if subject is None:
        errs.append("فعلاً فقط درس‌های فیزیولوژی، آناتومی، بیوشیمی، باکتری‌شناسی، ویروس‌شناسی، قارچ‌شناسی انگل‌شناسی، بافت‌شناسی و جنین‌شناسی سوال می‌پذیرند")
    elif ch is None:
        errs.append("chapter_no نامعتبر است (فیزیولوژی ۱ تا ۸۵، آناتومی ۱ تا ۵۱، بیوشیمی ۱ تا ۵۸، باکتری ۱۱ تا ۳۴، ویروس ۳۵ تا ۵۶، قارچ ۵۷ تا ۶۶، انگل ۶۷ تا ۷۷، بافت ۱ تا ۲۳، جنین ۱ تا ۲۱)")

    dv = g("difficulty")
    diff = DIFF_MAP.get(str(dv).strip().lower()) if dv not in (None, "") else 2
    if diff is None:
        errs.append("difficulty باید ۱ تا ۳ (یا آسان/متوسط/سخت) باشد")

    expl = norm_text(g("explanation"))
    if not expl:
        warns.append("پاسخ تشریحی خالی است")
    if len(expl) > 4000:
        errs.append("پاسخ تشریحی بیش از ۴۰۰۰ نویسه است")

    tags = g("tags") or []
    if isinstance(tags, str):
        tags = [t for t in re.split(r"[;,،]", tags)]
    tags_s = ",".join(t for t in (norm_text(t) for t in tags) if t)[:300]

    if errs:
        return None, [f"ردیف {idx} ({ext or '?'}): {e}" for e in errs], warns
    clean = {
        "external_id": ext, "subject": subject,
        "book": norm_text(g("book"))[:200], "chapter_no": ch,
        "chapter_title": CHAPTER_TITLES.get(ch) or norm_text(g("chapter_title"))[:200], "topic": norm_text(g("topic"))[:120],
        "difficulty": diff, "text": q, "option_1": opts[0], "option_2": opts[1],
        "option_3": opts[2], "option_4": opts[3], "correct_index": corr - 1,
        "explanation": expl, "tags": tags_s, "text_hash": text_hash(q, opts),
    }
    return clean, [], [f"ردیف {idx} ({ext}): {w}" for w in warns]


# ---------------------------------------------------------------------
# خواندن فایل
# ---------------------------------------------------------------------
def load_rows(path: Path) -> List[Dict[str, Any]]:
    ext = path.suffix.lower()
    if ext == ".json":
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        if isinstance(data, dict):
            data = data.get("questions")
        if not isinstance(data, list):
            raise ValueError("JSON باید آرایه‌ای از سوال‌ها (یا {\"questions\": [...]}) باشد")
        return data
    if ext == ".csv":
        with path.open("r", encoding="utf-8-sig", newline="") as f:
            sample = f.read(4096)
            f.seek(0)
            try:
                dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
            except csv.Error:
                dialect = csv.excel
            return [dict(r) for r in csv.DictReader(f, dialect=dialect)]
    raise ValueError("فقط فایل .json یا .csv پشتیبانی می‌شود")


# ---------------------------------------------------------------------
# نوشتن در دیتابیس
# ---------------------------------------------------------------------
def connect(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=30000")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    return conn


def upsert_questions(conn: sqlite3.Connection, rows: List[dict], only_new: bool = False) -> Dict[str, int]:
    stats = {"inserted": 0, "updated": 0, "unchanged": 0, "duplicate_skipped": 0}
    now = int(time.time())
    for r in rows:
        cur = conn.execute("SELECT * FROM questions WHERE external_id=?", (r["external_id"],)).fetchone()
        if cur is None:
            dup = conn.execute("SELECT external_id FROM questions WHERE text_hash=? AND external_id<>?",
                               (r["text_hash"], r["external_id"])).fetchone()
            if dup:
                print(f"  ⚠ تکراری: {r['external_id']} هم‌متن با {dup['external_id']} است؛ رد شد")
                stats["duplicate_skipped"] += 1
                continue
            conn.execute(
                "INSERT INTO questions (external_id, subject, book, chapter_no, chapter_title, topic, difficulty, "
                "text, option_1, option_2, option_3, option_4, correct_index, explanation, tags, text_hash, "
                "is_active, created_at, updated_at) VALUES "
                "(:external_id,:subject,:book,:chapter_no,:chapter_title,:topic,:difficulty,:text,:option_1,"
                ":option_2,:option_3,:option_4,:correct_index,:explanation,:tags,:text_hash,1,:now,:now)",
                {**r, "now": now})
            stats["inserted"] += 1
        elif only_new:
            stats["unchanged"] += 1
        else:
            fields = [k for k in r if k != "external_id"]
            if all(cur[k] == r[k] for k in fields):
                stats["unchanged"] += 1
                continue
            sets = ", ".join(f"{k}=:{k}" for k in fields)
            conn.execute(f"UPDATE questions SET {sets}, updated_at=:now WHERE external_id=:external_id",
                         {**r, "now": now})
            stats["updated"] += 1
    return stats


def sync_exams(conn: sqlite3.Connection) -> int:
    """قالب‌های آزمون آماده: برای هر فصل (اندازه‌های ممکن) + آزمون جامع. idempotent."""
    created = 0
    now = int(time.time())

    def ensure(slug: str, title: str, desc: str, chapter_no: Optional[int], size: int, order: int):
        nonlocal created
        n = conn.execute(
            "INSERT OR IGNORE INTO exams (slug, title, description, chapter_no, question_count, duration_sec, "
            "is_active, sort_order, created_at) VALUES (?,?,?,?,?,?,1,?,?)",
            (slug, title, desc, chapter_no, size, size * cfg.SECONDS_PER_QUESTION, order, now)).rowcount
        created += n

    chapters = conn.execute(
        "SELECT chapter_no, MAX(chapter_title) AS t, COUNT(*) AS n FROM questions WHERE is_active=1 "
        "GROUP BY chapter_no ORDER BY chapter_no").fetchall()
    total = sum(c["n"] for c in chapters if c["chapter_no"] < 1000)

    for c in chapters:
        sizes = [s for s in SIZES if s <= c["n"]] or ([c["n"]] if c["n"] >= 3 else [])
        if c["chapter_no"] >= 1000:                     # کنکور: همه‌ی تست‌ها ۱۰ سوالی
            sizes = [10] if c["n"] >= 10 else []
        label = chapter_label(c["chapter_no"]) + (f": {c['t']}" if c["t"] else "")
        for s in sizes:
            # قالبی که قبلاً بدون نام (یا با نام قدیمی) ساخته شده، نام فعلی فصل را بگیرد
            conn.execute("UPDATE exams SET title=? WHERE slug=?",
                         (f"{label} — {str(s).translate(_FA)} سوال", f"ch{c['chapter_no']:02d}-{s}"))
            ensure(f"ch{c['chapter_no']:02d}-{s}", f"{label} — {str(s).translate(_FA)} سوال",
                   f"آزمون {chapter_label(c['chapter_no'])} با {s} سوال تصادفی", c["chapter_no"], s, c["chapter_no"] * 10)
    for s in [s for s in SIZES if s <= total]:
        ensure(f"all-{s}", f"آزمون جامع — {str(s).translate(_FA)} سوال",
               f"ترکیب همه‌ی فصل‌ها با {s} سوال تصادفی", None, s, 1000 + s)
    return created


# ---------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------
def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="واردکردن سوال‌ها به مرکز آزمون")
    ap.add_argument("file", help="مسیر فایل .json یا .csv")
    ap.add_argument("--db", default=os.getenv("DB_PATH", "study_reports.db"), help="مسیر دیتابیس SQLite")
    ap.add_argument("--dry-run", action="store_true", help="فقط اعتبارسنجی؛ چیزی نوشته نمی‌شود")
    ap.add_argument("--skip-invalid", action="store_true", help="ردیف‌های نامعتبر را رد کن و بقیه را وارد کن")
    ap.add_argument("--sync-exams", action="store_true", help="قالب آزمون‌های آماده را بساز/به‌روز کن")
    ap.add_argument("--only-new", action="store_true", help="سوال‌های موجود را به‌روز نکن")
    args = ap.parse_args(argv)

    path = Path(args.file)
    try:
        raw_rows = load_rows(path)
    except Exception as e:
        print(f"❌ خواندن فایل ناموفق: {e}")
        return 2

    clean, all_errs, all_warns, seen_ids = [], [], [], set()
    for i, raw in enumerate(raw_rows, start=1):
        if not isinstance(raw, dict):
            all_errs.append(f"ردیف {i}: ساختار نامعتبر")
            continue
        row, errs, warns = validate_row(raw, i)
        all_warns += warns
        if row and row["external_id"] in seen_ids:
            errs.append(f"ردیف {i}: id تکراری داخل همین فایل ({row['external_id']})")
            row = None
        if row:
            seen_ids.add(row["external_id"])
            clean.append(row)
        all_errs += errs

    print(f"📄 {len(raw_rows)} ردیف خوانده شد | ✅ معتبر: {len(clean)} | ❌ خطا: {len(all_errs)} | ⚠ هشدار: {len(all_warns)}")
    for w in all_warns[:30]:
        print("  ⚠", w)
    for e in all_errs[:50]:
        print("  ❌", e)

    if all_errs and not args.skip_invalid:
        print("⛔ به‌خاطر خطاها هیچ‌چیز نوشته نشد (برای رد ردیف‌های بد: --skip-invalid).")
        return 1
    if args.dry_run:
        print("🧪 حالت dry-run: چیزی نوشته نشد.")
        return 0
    if not clean:
        print("چیزی برای وارد کردن نیست.")
        return 1

    conn = connect(args.db)
    try:
        conn.execute("BEGIN IMMEDIATE")
        stats = upsert_questions(conn, clean, args.only_new)
        made = sync_exams(conn) if args.sync_exams else 0
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        total = conn.execute("SELECT COUNT(*) FROM questions WHERE is_active=1").fetchone()[0]
        conn.close()
    print(f"💾 جدید: {stats['inserted']} | به‌روزشده: {stats['updated']} | بدون تغییر: {stats['unchanged']} "
          f"| تکراری‌رد‌شده: {stats['duplicate_skipped']}")
    if args.sync_exams:
        print(f"🧩 قالب آزمون جدید: {made}")
    print(f"📚 کل سوال‌های فعال در بانک: {total}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
