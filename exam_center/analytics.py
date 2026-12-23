# -*- coding: utf-8 -*-
"""تحلیل عملکرد کاربر در مرکز آزمون — مشترک بین مینی‌اپ و گزارش PDF.

قواعد:
- نمره (میانگین/بهترین/روند) فقط از آزمون‌های واقعی: نه تمرین، نه مرور غلط‌ها/علامت‌دارها.
- درصد درستیِ فصل/مبحث/سختی از همه‌ی پاسخ‌های داده‌شده در آزمون‌های تمام‌شده (نزده‌ها حساب نمی‌شوند).
- متن سوال و پاسخ کلیدی هرگز در خروجی نیست (بانک سوال لو نرود).
"""
from datetime import date, timedelta
from typing import Callable, Optional

from . import config as cfg
from .catalog import CHAPTER_TITLES, COURSES
from .service import MARKED_TITLE, MISTAKES_TITLE

MIN_CHAPTER = 5       # کمتر از این تعداد پاسخ، برای قضاوت درباره‌ی فصل کافی نیست
MIN_TOPIC = 3
WEAK_PCT = 60
STRONG_PCT = 80
TREND_STEP = 5        # حداکثر اندازه‌ی هر پنجره‌ی روند (حداقل ۳)

_ANSWERED = (
    "FROM attempt_answers aa JOIN attempts a ON a.id=aa.attempt_id "
    "JOIN questions q ON q.id=aa.question_id "
    "WHERE a.user_id=? AND a.status!='in_progress' AND aa.is_correct IS NOT NULL ")


def _pct(a, b) -> int:
    return int(100.0 * a / b + 0.5) if b else 0


def _day(ts) -> date:
    return date(1970, 1, 1) + timedelta(days=(int(ts or 0) + cfg.DAY_OFFSET_SEC) // 86400)


def analyze_exams(query: Callable, uid: int) -> Optional[dict]:
    """query(sql, params) -> لیست ردیف‌ها با دسترسی نام ستون. اگر آزمون تمام‌شده‌ای نباشد None."""
    attempts = query(
        "SELECT exam_id, title, total_questions, correct_count, wrong_count, blank_count, score_percent, "
        "time_spent_sec, coins_awarded, finished_at, is_practice, negative_marking "
        "FROM attempts WHERE user_id=? AND status!='in_progress' ORDER BY finished_at, id", (uid,))
    if not attempts:
        return None

    scored = [a for a in attempts if not a["is_practice"]
              and not (a["exam_id"] is None and a["title"] in (MISTAKES_TITLE, MARKED_TITLE))]
    scores = [float(a["score_percent"]) for a in scored]

    def group(cols: str):
        return query(f"SELECT {cols}, COUNT(*) AS answered, SUM(aa.is_correct) AS correct "
                     + _ANSWERED + f"GROUP BY {cols}", (uid,))

    def row(r, **extra):
        return {**extra, "answered": r["answered"], "correct": r["correct"], "pct": _pct(r["correct"], r["answered"])}

    titles = {r["chapter_no"]: r["t"] for r in query(
        "SELECT chapter_no, MAX(chapter_title) AS t FROM questions GROUP BY chapter_no", ())}
    chapters = sorted((row(r, chapter_no=r["chapter_no"], title=CHAPTER_TITLES.get(r["chapter_no"]) or titles.get(r["chapter_no"]) or "")
                       for r in group("q.chapter_no")), key=lambda c: c["chapter_no"])
    topics = [row(r, chapter_no=r["chapter_no"], topic=r["topic"])
              for r in group("q.chapter_no, q.topic") if r["topic"]]
    difficulty = sorted((row(r, level=r["difficulty"]) for r in group("q.difficulty")), key=lambda d: d["level"])

    units = []
    for course in COURSES:
        for u in course["units"]:
            nos = {c["no"] for c in u["chapters"]}
            mine = [c for c in chapters if c["chapter_no"] in nos]
            if mine:
                n, ok = sum(c["answered"] for c in mine), sum(c["correct"] for c in mine)
                units.append({"course": course["name"], "title": u["title"], "answered": n, "correct": ok,
                              "pct": _pct(ok, n)})

    judged = [c for c in chapters if c["answered"] >= MIN_CHAPTER]
    weak = sorted((c for c in judged if c["pct"] < WEAK_PCT), key=lambda c: (c["pct"], -c["answered"]))
    strong = sorted((c for c in judged if c["pct"] >= STRONG_PCT), key=lambda c: (-c["pct"], -c["answered"]))
    weak_topics = sorted((t for t in topics if t["answered"] >= MIN_TOPIC and t["pct"] < WEAK_PCT),
                         key=lambda t: (t["pct"], -t["answered"]))[:5]

    trend = None
    step = min(TREND_STEP, len(scores) // 2)
    if step >= 3:
        trend = {"recent": round(sum(scores[-step:]) / step), "previous": round(sum(scores[-2 * step:-step]) / step),
                 "size": step}

    answered = sum(c["answered"] for c in chapters)
    correct = sum(c["correct"] for c in chapters)
    seen = sum(a["total_questions"] for a in scored)
    return {
        "exams": len(scored),
        "practices": sum(1 for a in attempts if a["is_practice"]),
        "answered": answered,
        "correct": correct,
        "accuracy": _pct(correct, answered) if answered else None,
        "blank_pct": _pct(sum(a["blank_count"] for a in scored), seen) if seen else None,
        "avg_score": round(sum(scores) / len(scores), 1) if scores else None,
        "best_score": max(scores) if scores else None,
        "sec_per_question": round(sum(a["time_spent_sec"] for a in scored) / seen) if seen else None,
        "coins": sum(a["coins_awarded"] for a in attempts),
        "trend": trend,
        "chapters": chapters,
        "units": units,
        "weak": weak,
        "strong": strong,
        "weak_topics": weak_topics,
        "difficulty": difficulty,
        "recent": [{"date": _day(a["finished_at"]).isoformat(), "title": a["title"],
                    "total": a["total_questions"], "correct": a["correct_count"], "wrong": a["wrong_count"],
                    "blank": a["blank_count"], "score": float(a["score_percent"]),
                    "negative": bool(a["negative_marking"])} for a in scored[-15:]],
    }
