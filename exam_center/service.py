# -*- coding: utf-8 -*-
"""منطق کسب‌وکار آزمون: ساخت آزمون، ذخیره‌ی پاسخ، تایمر سمت سرور، تصحیح، سکه و آمار."""
import json
import math
import random
import time
from typing import Any, Callable, Dict, List, Optional

import coins as coins_ledger

from . import config as cfg
from .catalog import CHAPTER_TITLES, chapter_label, public_catalog, KONKUR_COEF, track_for
from .db import Db

_UNSET = object()


class ServiceError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


def _round1(x: float) -> float:
    return round(float(x) + 1e-9, 1)


# عنوان آزمون مرور غلط‌ها (سمت سرور ساخته می‌شود؛ این آزمون سکه ندارد)
MISTAKES_TITLE = "مرور غلط‌های من"

# سوال‌های فعالی که آخرین پاسخِ (غیرخالیِ) کاربر به آن‌ها غلط بوده است
MISTAKES_SQL = (
    "FROM questions q WHERE q.is_active=1 AND "
    "(SELECT aa.is_correct FROM attempt_answers aa JOIN attempts a ON a.id=aa.attempt_id "
    "  WHERE a.user_id=? AND aa.question_id=q.id AND a.status!='in_progress' AND aa.is_correct IS NOT NULL "
    "  ORDER BY a.id DESC LIMIT 1)=0")

MARKED_TITLE = "مرور علامت‌دارهای من"

# سوال‌های فعالی که کاربر در آخرین آزمونِ دارای آن سوال، علامت‌دارشان گذاشته است
MARKED_SQL = (
    "FROM questions q WHERE q.is_active=1 AND "
    "(SELECT aa.is_marked FROM attempt_answers aa JOIN attempts a ON a.id=aa.attempt_id "
    "  WHERE a.user_id=? AND aa.question_id=q.id AND a.status!='in_progress' "
    "  ORDER BY a.id DESC LIMIT 1)=1")


# سوالی که کاربر در هیچ آزمون تمام‌شده‌ای ندیده (در تمرین، فقط سوال‌های پاسخ‌داده «دیده‌شده» حساب می‌شوند)
UNSEEN_COND = (
    " AND NOT EXISTS (SELECT 1 FROM attempt_answers aa JOIN attempts a ON a.id=aa.attempt_id"
    " WHERE a.user_id=? AND aa.question_id=q.id AND a.status!='in_progress'"
    " AND (a.is_practice=0 OR aa.selected_index IS NOT NULL))")

REPORT_REASONS = {"key": "پاسخ کلیدی اشتباه است", "text": "متن سوال یا گزینه‌ها ایراد دارد",
                  "expl": "توضیح پاسخ نادرست یا ناقص است", "other": "مشکل دیگر"}


class ExamService:
    def __init__(self, db: Db, now_func: Callable[[], float] = time.time,
                 on_finished: Optional[Callable[[dict], None]] = None):
        self.db = db
        self.now = now_func
        # هوک بعد از پایان آزمون (ثبت آمار ربات، کیف پول، پیام تلگرام)؛ فقط یک‌بار برای هر آزمون
        self.on_finished = on_finished
        self.on_report: Optional[Callable[[dict], None]] = None    # خبردادن گزارش سوال به ادمین

    # مقطع و رشته‌ی کاربر از پروفایل ربات (در register_exam_center وصل می‌شود)
    get_education: Optional[Callable[[int], dict]] = None

    def _education(self, uid: int) -> Optional[dict]:
        if not self.get_education:
            return None
        try:
            return self.get_education(uid)
        except Exception as e:
            print(f"[exam_center] get_education failed: {e!r}")
            return None

    def _track(self, uid: int) -> str:
        return track_for(self._education(uid))

    def report_question(self, uid: int, question_id: int, reason: str) -> dict:
        if not isinstance(reason, str) or reason not in REPORT_REASONS:
            raise ServiceError(400, "bad_reason", "دلیل گزارش نامعتبر است")
        # فقط سوالی که کاربر در کارنامه‌ی خودش دیده است
        q = self.db.one(
            "SELECT q.id, q.chapter_no, q.text FROM questions q JOIN attempt_answers aa ON aa.question_id=q.id "
            "JOIN attempts a ON a.id=aa.attempt_id "
            "WHERE q.id=? AND a.user_id=? AND a.status!='in_progress' LIMIT 1", (question_id, uid))
        if not q:
            raise ServiceError(404, "question_not_found", "سوال پیدا نشد")
        new = self.db.run(
            "INSERT OR IGNORE INTO question_reports (question_id, user_id, reason, created_at) VALUES (?,?,?,?)",
            (question_id, uid, reason, int(self.now()))) == 1
        if new and self.on_report:
            try:
                self.on_report({"user_id": uid, "question_id": q["id"], "chapter_no": q["chapter_no"],
                                "text": q["text"], "reason": REPORT_REASONS[reason]})
            except Exception as e:
                print(f"[exam_center] on_report failed: {e!r}")
        return {"ok": True, "duplicate": not new}

    # =====================================================================
    # لیست‌ها و متادیتا
    # =====================================================================
    def meta(self, uid: int) -> dict:
        self._expire_stale(uid)
        track = self._track(uid)
        in_track = "chapter_no>=1000" if track == "konkur" else "chapter_no<1000"
        chapters = [dict(r) for r in self.db.all(
            "SELECT chapter_no, MAX(chapter_title) AS chapter_title, COUNT(*) AS question_count "
            f"FROM questions WHERE is_active=1 AND {in_track} GROUP BY chapter_no ORDER BY chapter_no")]
        stats = self.db.one("SELECT * FROM exam_user_stats WHERE user_id=?", (uid,))
        active = self.db.one(
            "SELECT id, title, deadline_at, is_practice, "
            "EXISTS (SELECT 1 FROM exam_questions x WHERE x.exam_id=attempts.exam_id) AS fixed "
            "FROM attempts WHERE user_id=? AND status='in_progress' "
            "ORDER BY id DESC LIMIT 1", (uid,))
        for c in chapters:                               # عنوان رسمی، حتی برای سوال‌های قدیمی
            c["chapter_title"] = CHAPTER_TITLES.get(c["chapter_no"], c["chapter_title"])
        return {
            "catalog": public_catalog(track),
            "education": self._education(uid),
            "chapters": chapters,
            "count_options": cfg.COUNT_OPTIONS,
            "seconds_per_question": cfg.SECONDS_PER_QUESTION,
            "stats": dict(stats) if stats else {
                "coins": 0, "total_attempts": 0, "total_questions": 0,
                "total_correct": 0, "best_percent": 0},
            "active_attempt": dict(active) if active else None,
            "server_now": int(self.now()),
            "cancels_left": self.cancels_left(uid),
            "mistakes_count": self.db.one("SELECT COUNT(*) AS c " + MISTAKES_SQL, (uid,))["c"],
            "marked_count": self.db.one("SELECT COUNT(*) AS c " + MARKED_SQL, (uid,))["c"],
            "unseen_count": self.db.one(
                f"SELECT COUNT(*) AS c FROM questions q WHERE q.is_active=1 AND q.{in_track}" + UNSEEN_COND, (uid,))["c"],
            "chapter_stats": [dict(r) for r in self.db.all(
                "SELECT q.chapter_no, COUNT(*) AS answered, SUM(aa.is_correct) AS correct "
                "FROM attempt_answers aa JOIN attempts a ON a.id=aa.attempt_id "
                "JOIN questions q ON q.id=aa.question_id "
                "WHERE a.user_id=? AND a.status!='in_progress' AND aa.is_correct IS NOT NULL "
                "GROUP BY q.chapter_no ORDER BY q.chapter_no", (uid,))],
        }

    def analysis(self, uid: int) -> Optional[dict]:
        from .analytics import analyze_exams        # import دیرهنگام: analytics خودش از service می‌خواند
        self._expire_stale(uid)
        return analyze_exams(self.db.all, uid)

    def list_exams(self, uid: int, chapter_no: Optional[int] = None,
                   count: Optional[int] = None) -> List[dict]:
        rows = self.db.all(
            """
            SELECT e.id, e.title, e.description, e.chapter_no, e.question_count, e.duration_sec, e.difficulty,
                   EXISTS (SELECT 1 FROM exam_questions x WHERE x.exam_id=e.id) AS fixed,
                   CASE WHEN EXISTS (SELECT 1 FROM exam_questions x WHERE x.exam_id=e.id) THEN
                     (SELECT COUNT(*) FROM exam_questions x WHERE x.exam_id=e.id
                       AND x.question_id NOT IN (SELECT question_id FROM deleted_questions)) ELSE
                   (SELECT COUNT(*) FROM questions q
                     WHERE q.is_active=1 AND (e.chapter_no IS NOT NULL OR q.chapter_no<1000)
                       AND (e.chapter_no IS NULL OR q.chapter_no=e.chapter_no)
                       AND (e.difficulty IS NULL OR q.difficulty=e.difficulty)) END AS pool,
                   (SELECT MAX(a.score_percent) FROM attempts a
                     WHERE a.user_id=? AND a.exam_id=e.id AND a.status!='in_progress' AND a.is_practice=0) AS my_best,
                   (SELECT COUNT(*) FROM attempts a
                     WHERE a.user_id=? AND a.exam_id=e.id AND a.status!='in_progress') AS my_tries
              FROM exams e
             WHERE e.is_active=1
               AND (EXISTS (SELECT 1 FROM exam_questions x WHERE x.exam_id=e.id)
                    OR NOT EXISTS (SELECT 1 FROM exam_settings s
                                    WHERE s.key='hide_ch:' || COALESCE(e.chapter_no, 'all') AND s.value='1'))
               AND (? IS NULL OR e.chapter_no=?)
               AND (? IS NULL OR e.question_count=?)
               -- قالبی که هیچ سوال فعالی ندارد نشان داده نشود (آزمون جامعِ ثابت مستثناست)
               AND (EXISTS (SELECT 1 FROM exam_questions x WHERE x.exam_id=e.id)
                    OR EXISTS (SELECT 1 FROM questions q
                                WHERE q.is_active=1
                                  AND (e.chapter_no IS NULL OR q.chapter_no=e.chapter_no)
                                  AND (e.difficulty IS NULL OR q.difficulty=e.difficulty)))
             ORDER BY e.sort_order, e.id
            """, (uid, uid, chapter_no, chapter_no, count, count))
        # آزمون‌های بدون فصل (جامع) دانشگاهی‌اند؛ کنکور آزمون جامع ضریبی خودش را دارد
        konkur = self._track(uid) == "konkur"
        return [dict(r) for r in rows if (r["chapter_no"] is not None and r["chapter_no"] >= 1000) == konkur
                and not (konkur and r["chapter_no"] is None)]

    def history(self, uid: int, limit: int = 20) -> List[dict]:
        limit = max(1, min(int(limit), 50))
        rows = self.db.all(
            "SELECT id, title, status, total_questions, correct_count, wrong_count, blank_count, "
            "score_percent, time_spent_sec, coins_awarded, started_at, finished_at, is_practice, negative_marking "
            "FROM attempts WHERE user_id=? AND status!='in_progress' ORDER BY id DESC LIMIT ?",
            (uid, limit))
        return [dict(r) for r in rows]

    # =====================================================================
    # شروع آزمون
    # =====================================================================
    def start_attempt(self, uid: int, exam_id: Optional[int] = None,
                      chapter_no: Optional[int] = None, count: Optional[int] = None,
                      difficulty: Optional[int] = None, mistakes: bool = False,
                      marked: bool = False, practice: bool = False, negative: bool = False,
                      unseen: bool = False, chapter_nos: Optional[List[int]] = None,
                      mock: bool = False) -> dict:
        self._expire_stale(uid)
        if self.db.one("SELECT 1 FROM exam_settings WHERE key=?", (f"block:{uid}",)):
            raise ServiceError(403, "exam_blocked", "دسترسی شما به آزمون‌ها مسدود شده است.")
        if (self.db.one("SELECT 1 FROM exam_settings WHERE key='closed' AND value='1'")
                and not self.db.one("SELECT 1 FROM attempts WHERE user_id=? AND status='in_progress'", (uid,))):
            raise ServiceError(503, "center_closed", "مرکز آزمون فعلاً بسته است؛ کمی بعد دوباره سر بزن.")

        # اگر آزمون نیمه‌تمام معتبر دارد، همان را ادامه بده (جلوگیری از آزمون‌های موازی)
        active = self.db.one(
            "SELECT id FROM attempts WHERE user_id=? AND status='in_progress' ORDER BY id DESC LIMIT 1", (uid,))
        if active:
            st = self.get_state(uid, active["id"])
            st["resumed"] = True
            return st

        title: str
        duration: int
        fixed: List[int] = []                            # سوال‌های ثابت آزمون جامع
        review = (MISTAKES_TITLE, MISTAKES_SQL) if mistakes else (MARKED_TITLE, MARKED_SQL) if marked else None
        if review:
            exam_id = chapter_no = difficulty = chapter_nos = None
            count = 20
            title, duration = review[0], count * cfg.SECONDS_PER_QUESTION
        elif exam_id is not None:
            ex = self.db.one("SELECT * FROM exams WHERE id=? AND is_active=1", (exam_id,))
            if not ex:
                raise ServiceError(404, "exam_not_found", "آزمون پیدا نشد")
            chapter_no, count, difficulty = ex["chapter_no"], ex["question_count"], ex["difficulty"]
            title, duration = ex["title"], ex["duration_sec"]
            chapter_nos = None                           # آزمون آماده فصل خودش را دارد
            fixed = [r["question_id"] for r in self.db.all(
                "SELECT question_id FROM exam_questions WHERE exam_id=? "
                "AND question_id NOT IN (SELECT question_id FROM deleted_questions) ORDER BY position", (exam_id,))]
            if not fixed and self.db.one("SELECT 1 FROM exam_questions WHERE exam_id=?", (exam_id,)):
                raise ServiceError(404, "no_questions", "سوال‌های این آزمون حذف شده‌اند")
            key = "hide_ch:%s" % ("all" if chapter_no is None else chapter_no)
            if not fixed and self.db.one("SELECT 1 FROM exam_settings WHERE key=? AND value='1'", (key,)):
                raise ServiceError(404, "exam_not_found", "آزمون پیدا نشد")
            if fixed:
                if practice:
                    raise ServiceError(409, "no_practice", "آزمون جامع حالت تمرینی ندارد")
                if self.db.one("SELECT 1 FROM attempts WHERE user_id=? AND exam_id=?", (uid, exam_id)):
                    raise ServiceError(409, "already_taken", "در این آزمون فقط یک بار می‌توان شرکت کرد")
                negative = unseen = False
        else:
            if count is None or not (3 <= count <= 150):
                raise ServiceError(400, "bad_count", "تعداد سوال باید بین ۳ تا ۱۵۰ باشد")
            if difficulty is not None and difficulty not in (1, 2, 3):
                raise ServiceError(400, "bad_difficulty", "سطح دشواری نامعتبر است")
            title, duration = "", count * cfg.SECONDS_PER_QUESTION

        # آزمون دلخواه چندفصلی؛ اگر فقط یک فصل باشد همان مسیر تک‌فصلی
        chapters = sorted(set(chapter_nos or []))
        if len(chapters) == 1:
            chapter_no, chapters = chapters[0], []
        elif chapters:
            chapter_no = None

        pool_sql = "FROM questions q WHERE q.is_active=1"
        params: List[Any] = []
        if chapter_no is not None:
            pool_sql += " AND q.chapter_no=?"
            params.append(chapter_no)
        if chapters:
            pool_sql += f" AND q.chapter_no IN ({','.join('?' * len(chapters))})"
            params += chapters
        if difficulty is not None:
            pool_sql += " AND q.difficulty=?"
            params.append(difficulty)
        konkur = self._track(uid) == "konkur"
        if chapter_no is None and not chapters:           # فقط سوال‌های مسیر خود کاربر
            pool_sql += " AND q.chapter_no>=1000" if konkur else " AND q.chapter_no<1000"
        if review:
            pool_sql, params = review[1], [uid]
        unseen = unseen and not review
        if unseen:
            pool_sql += UNSEEN_COND
            params.append(uid)

        if fixed:
            pool_sql, params, count = "FROM questions q WHERE q.id IN (%s)" % ",".join("?" * len(fixed)), list(fixed), len(fixed)
        pool = self.db.one("SELECT COUNT(*) AS c " + pool_sql, params)["c"]
        if pool == 0 and review:
            raise ServiceError(404, "no_review", "فعلاً سوالی برای این مرور نداری")
        if pool == 0 and unseen:
            raise ServiceError(404, "no_unseen", "همه‌ی سوال‌های این انتخاب را دیده‌ای")
        if pool == 0:
            raise ServiceError(404, "no_questions", "برای این انتخاب هنوز سوالی ثبت نشده")

        actual = min(count, pool)
        if actual != count:                              # زمان را متناسب کن
            duration = max(60, int(math.ceil(duration * actual / count)))

        # سوال‌هایی که کاربر کمتر دیده‌اند اولویت دارند، بعد تصادفی
        # ترتیب پارامترها: (فیلترهای WHERE..., uid برای زیرپرس‌وجو، LIMIT)
        picked = self.db.all(
            "SELECT q.id " + pool_sql +
            " ORDER BY (SELECT COUNT(*) FROM attempt_answers aa JOIN attempts a ON a.id=aa.attempt_id"
            "            WHERE a.user_id=? AND aa.question_id=q.id AND a.status!='in_progress') ASC, RANDOM()"
            " LIMIT ?", params + [uid, actual])
        ids = [r["id"] for r in picked]
        random.shuffle(ids)                              # ترتیب نمایش تصادفی
        if mock and konkur and not review and exam_id is None:
            # جامع کنکور: ۱ سوال به ازای هر واحد ضریب، درس‌به‌درس
            ids = []
            for sid, coef in KONKUR_COEF.items():
                ids += [r["id"] for r in self.db.all(
                    "SELECT id FROM questions WHERE is_active=1 AND chapter_no>=1000 AND subject=? "
                    "ORDER BY RANDOM() LIMIT ?", (sid, coef))]
            if len(ids) != sum(KONKUR_COEF.values()):
                raise ServiceError(404, "no_questions", "سوال‌های همه‌ی درس‌ها برای آزمون جامع کافی نیست")
            actual, duration, title = len(ids), len(ids) * cfg.SECONDS_PER_QUESTION, "آزمون جامع کنکور (به نسبت ضرایب)"
        if fixed:
            ids = fixed                                  # ترتیب سوال‌ها همان ترتیب طراح

        if not title:
            ch = ""
            if chapter_no is not None:
                r = self.db.one("SELECT MAX(chapter_title) AS t FROM questions WHERE chapter_no=?", (chapter_no,))
                ch = chapter_label(chapter_no) + (": " + r["t"] if r and r["t"] and chapter_no != 99 else "")
            if chapters:
                fa_tr = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")
                labels = [chapter_label(n) for n in chapters]
                names = {x.rsplit(" ", 1)[0] for x in labels}
                if len(chapters) > 5:
                    ch = str(len(chapters)).translate(fa_tr) + " فصل منتخب"
                elif len(names) == 1:                     # همه از یک درس: نام درس یک بار
                    ch = f"فصل‌های {names.pop()} " + "، ".join(x.rsplit(" ", 1)[1] for x in labels)
                else:
                    ch = "فصل‌های " + "، ".join(labels)
            title = "آزمون دلخواه — " + (ch or "همه‌ی فصل‌ها")

        if practice:
            duration = cfg.PRACTICE_DURATION_SEC
        negative = not practice and (negative or cfg.NEGATIVE_MARKING)

        t0 = int(self.now())
        with self.db.tx() as cur:
            # بررسی دوباره داخل قفل: دو درخواست هم‌زمان (دوبار لمس) دو آزمون نسازند
            other = cur.execute("SELECT id FROM attempts WHERE user_id=? AND status='in_progress'", (uid,)).fetchone()
            if not other:
                cur.execute(
                  "INSERT INTO attempts (user_id, exam_id, title, chapter_no, total_questions, duration_sec, "
                  "started_at, deadline_at, status, is_practice, negative_marking) "
                  "VALUES (?,?,?,?,?,?,?,?, 'in_progress', ?,?)",
                  (uid, exam_id, title, chapter_no, len(ids), duration, t0, t0 + duration,
                   int(practice), int(negative)))
                attempt_id = cur.lastrowid
                for pos, qid in enumerate(ids):
                    perm = random.sample(range(4), 4)
                    cur.execute(
                        "INSERT INTO attempt_answers (attempt_id, question_id, position, option_order) VALUES (?,?,?,?)",
                        (attempt_id, qid, pos, json.dumps(perm)))
        if other:
            st = self.get_state(uid, other["id"])
            st["resumed"] = True
            return st
        st = self.get_state(uid, attempt_id)
        st["resumed"] = False
        st["count_adjusted"] = actual != count and not review
        return st

    # =====================================================================
    # وضعیت آزمون در جریان
    # =====================================================================
    def _own_attempt(self, uid: int, attempt_id: int):
        a = self.db.one("SELECT * FROM attempts WHERE id=? AND user_id=?", (attempt_id, uid))
        if not a:  # برای جلوگیری از IDOR، «وجود نداشتن» و «مال دیگری بودن» یکسان گزارش می‌شود
            raise ServiceError(404, "attempt_not_found", "آزمون پیدا نشد")
        return a

    def get_state(self, uid: int, attempt_id: int) -> dict:
        a = self._own_attempt(uid, attempt_id)
        now = self.now()
        if a["status"] == "in_progress" and now > a["deadline_at"] + cfg.DEADLINE_GRACE_SEC:
            self._finalize(attempt_id, "expired")
            a = self._own_attempt(uid, attempt_id)
        if a["status"] != "in_progress":
            return {"attempt": self._attempt_public(a, now), "finished": True}

        rows = self.db.all(
            "SELECT aa.question_id, aa.position, aa.option_order, aa.selected_index, aa.is_marked, "
            "q.text, q.option_1, q.option_2, q.option_3, q.option_4, q.chapter_no, "
            "aa.is_correct, q.correct_index, q.explanation "
            "FROM attempt_answers aa JOIN questions q ON q.id=aa.question_id "
            "WHERE aa.attempt_id=? ORDER BY aa.position", (attempt_id,))
        questions, answers, revealed = [], {}, {}
        for r in rows:
            perm = json.loads(r["option_order"])
            questions.append({
                "id": r["question_id"], "position": r["position"], "text": r["text"],
                "options": [r[f"option_{perm[i] + 1}"] for i in range(4)],
                "chapter_no": r["chapter_no"],
            })
            if r["selected_index"] is not None or r["is_marked"]:
                answers[str(r["question_id"])] = {
                    "selected": r["selected_index"], "marked": bool(r["is_marked"])}
            # کلید فقط برای تمرین و فقط برای سوالی که کاربر پاسخ قطعی داده
            if a["is_practice"] and r["is_correct"] is not None:
                revealed[str(r["question_id"])] = self._reveal(r)
        return {"attempt": self._attempt_public(a, now), "finished": False,
                "questions": questions, "answers": answers, "revealed": revealed}

    @staticmethod
    def _reveal(r) -> dict:
        return {"selected": r["selected_index"],
                "correct": json.loads(r["option_order"]).index(r["correct_index"]),
                "explanation": r["explanation"]}

    def check_answer(self, uid: int, attempt_id: int, question_id: int, selected: Any) -> dict:
        """حالت تمرینی: پاسخ را ثبت و قفل می‌کند و کلید و توضیح همان سوال را برمی‌گرداند."""
        a = self._own_attempt(uid, attempt_id)
        if not a["is_practice"]:
            raise ServiceError(403, "not_practice", "پاسخ فوری فقط در حالت تمرینی است")
        now = self.now()
        if a["status"] != "in_progress":
            raise ServiceError(409, "attempt_closed", "آزمون به پایان رسیده است")
        if now > a["deadline_at"] + cfg.DEADLINE_GRACE_SEC:
            self._finalize(attempt_id, "expired")
            raise ServiceError(409, "time_over", "زمان تمرین تمام شده است")
        if isinstance(selected, bool) or not isinstance(selected, int) or not 0 <= selected <= 3:
            raise ServiceError(400, "bad_option", "گزینه‌ی نامعتبر")
        with self.db.tx() as cur:
            sql = ("SELECT aa.id, aa.option_order, aa.selected_index, aa.is_correct, q.correct_index, "
                   "q.explanation FROM attempt_answers aa JOIN questions q ON q.id=aa.question_id "
                   "WHERE aa.attempt_id=? AND aa.question_id=?")
            if not cur.execute("SELECT 1 FROM attempts WHERE id=? AND status='in_progress'",
                               (attempt_id,)).fetchone():
                raise ServiceError(409, "attempt_closed", "آزمون به پایان رسیده است")
            r = cur.execute(sql, (attempt_id, question_id)).fetchone()
            if not r:
                raise ServiceError(404, "question_not_in_attempt", "این سوال در آزمون نیست")
            if r["is_correct"] is None:          # بار دوم همان پاسخ اول برمی‌گردد
                ok = json.loads(r["option_order"])[selected] == r["correct_index"]
                cur.execute("UPDATE attempt_answers SET selected_index=?, answered_at=?, is_correct=? WHERE id=?",
                            (selected, int(now), int(ok), r["id"]))
                r = cur.execute(sql, (attempt_id, question_id)).fetchone()
        return self._reveal(r)

    def _attempt_public(self, a, now: float) -> dict:
        d = {
            "id": a["id"], "title": a["title"], "status": a["status"], "exam_id": a["exam_id"],
            "fixed": self.db.one("SELECT 1 FROM exam_questions WHERE exam_id=?", (a["exam_id"],)) is not None,
            "is_practice": bool(a["is_practice"]), "negative_marking": bool(a["negative_marking"]),
            "total_questions": a["total_questions"], "duration_sec": a["duration_sec"],
            "started_at": a["started_at"], "deadline_at": a["deadline_at"],
            "server_now": int(now),
            "remaining_sec": max(0, int(math.ceil(a["deadline_at"] - now))) if a["status"] == "in_progress" else 0,
        }
        return d

    # =====================================================================
    # ذخیره‌ی خودکار پاسخ
    # =====================================================================
    def save_answer(self, uid: int, attempt_id: int, question_id: int,
                    selected: Any = _UNSET, marked: Any = _UNSET) -> dict:
        a = self._own_attempt(uid, attempt_id)
        now = self.now()
        if a["status"] != "in_progress":
            raise ServiceError(409, "attempt_closed", "آزمون به پایان رسیده است")
        if now > a["deadline_at"] + cfg.DEADLINE_GRACE_SEC:
            self._finalize(attempt_id, "expired")
            raise ServiceError(409, "time_over", "زمان آزمون تمام شده است")
        self._apply_answer(attempt_id, question_id, selected, marked, int(now))
        return {"ok": True, "remaining_sec": max(0, int(math.ceil(a["deadline_at"] - now))),
                "server_now": int(now)}

    def _apply_answer(self, attempt_id: int, question_id: int, selected: Any, marked: Any, now: int) -> None:
        sets, vals = [], []
        if selected is not _UNSET:
            if selected is not None and (isinstance(selected, bool) or not isinstance(selected, int)
                                         or not 0 <= selected <= 3):
                raise ServiceError(400, "bad_option", "گزینه‌ی نامعتبر")
            # پاسخ قفل‌شده‌ی تمرین (is_correct پر شده) دیگر عوض نمی‌شود
            sets += ["selected_index=CASE WHEN is_correct IS NULL THEN ? ELSE selected_index END",
                     "answered_at=CASE WHEN is_correct IS NULL THEN ? ELSE answered_at END"]
            vals += [selected, now if selected is not None else None]
        if marked is not _UNSET:
            if not isinstance(marked, bool):
                raise ServiceError(400, "bad_marked", "مقدار علامت‌گذاری نامعتبر")
            sets.append("is_marked=?")
            vals.append(1 if marked else 0)
        if not sets:
            raise ServiceError(400, "empty_update", "چیزی برای ذخیره نیست")
        n = self.db.run(
            f"UPDATE attempt_answers SET {', '.join(sets)} WHERE attempt_id=? AND question_id=? "
            "AND EXISTS (SELECT 1 FROM attempts WHERE id=attempt_id AND status='in_progress')",
            vals + [attempt_id, question_id])
        if n == 0:
            if self.db.one("SELECT 1 FROM attempts WHERE id=? AND status!='in_progress'", (attempt_id,)):
                raise ServiceError(409, "attempt_closed", "آزمون به پایان رسیده است")
            raise ServiceError(404, "question_not_in_attempt", "این سوال در آزمون نیست")

    # =====================================================================
    # لغو آزمون نیمه‌تمام
    # =====================================================================
    def cancel(self, uid: int, attempt_id: int) -> dict:
        """آزمون در جریان را کامل حذف می‌کند: بدون نمره، سکه، آمار و اعلان.
        بعد از پایان مهلت دیگر لغو ممکن نیست و آزمون طبق معمول تصحیح می‌شود."""
        a = self._own_attempt(uid, attempt_id)
        if a["status"] == "in_progress" and self.now() > a["deadline_at"] + cfg.DEADLINE_GRACE_SEC:
            self._finalize(attempt_id, "expired")
        with self.db.tx() as cur:
            row = cur.execute("SELECT status, is_practice, exam_id FROM attempts WHERE id=?", (attempt_id,)).fetchone()
            if not row or row["status"] != "in_progress":
                raise ServiceError(409, "attempt_closed", "این آزمون تمام شده و دیگر قابل لغو نیست")
            if cur.execute("SELECT 1 FROM exam_questions WHERE exam_id=?", (row["exam_id"],)).fetchone():
                raise ServiceError(409, "no_cancel", "آزمون جامع قابل لغو نیست")
            if not row["is_practice"]:
                now = int(self.now())
                day = (now + cfg.DAY_OFFSET_SEC) // 86400
                used = cur.execute(
                    "SELECT COUNT(*) AS c FROM exam_cancels WHERE user_id=? AND (created_at + ?)/86400 = ?",
                    (uid, cfg.DAY_OFFSET_SEC, day)).fetchone()["c"]
                if used >= cfg.CANCEL_DAILY_CAP:
                    raise ServiceError(409, "cancel_limit", "سقف لغو آزمون امروز پر شده است")
                cur.execute("INSERT INTO exam_cancels (user_id, created_at) VALUES (?,?)", (uid, now))
            cur.execute("DELETE FROM attempt_answers WHERE attempt_id=?", (attempt_id,))
            cur.execute("DELETE FROM attempts WHERE id=?", (attempt_id,))
        return {"ok": True, "cancels_left": self.cancels_left(uid)}

    def cancels_left(self, uid: int) -> int:
        day = (int(self.now()) + cfg.DAY_OFFSET_SEC) // 86400
        used = self.db.one(
            "SELECT COUNT(*) AS c FROM exam_cancels WHERE user_id=? AND (created_at + ?)/86400 = ?",
            (uid, cfg.DAY_OFFSET_SEC, day))["c"]
        return max(0, cfg.CANCEL_DAILY_CAP - used)

    # =====================================================================
    # رتبه‌بندی هفتگی (بدون نام)
    # =====================================================================
    def leaderboard(self, uid: int) -> dict:
        """سکه‌های این هفته (از شنبه). تمرین و مرور سکه ندارند و سقف روزانه هم اعمال شده است.
        هیچ شناسه یا نامی از کاربران دیگر برنمی‌گردد."""
        self._expire_stale(uid)
        day = (int(self.now()) + cfg.DAY_OFFSET_SEC) // 86400
        first_day = day - (day - 2) % 7                  # روز صفر epoch پنج‌شنبه بود؛ روز ۲ شنبه
        rows = self.db.all(
            "SELECT user_id, SUM(coins_awarded) AS coins FROM attempts "
            "WHERE status!='in_progress' AND (finished_at + ?)/86400 >= ? "
            "GROUP BY user_id HAVING SUM(coins_awarded) > 0 ORDER BY coins DESC, user_id",
            (cfg.DAY_OFFSET_SEC, first_day))
        ranked, rank, prev = [], 0, None
        for i, r in enumerate(rows):
            if r["coins"] != prev:                       # امتیاز برابر = رتبه‌ی برابر
                rank, prev = i + 1, r["coins"]
            ranked.append({"rank": rank, "coins": r["coins"], "me": r["user_id"] == uid})
        top = ranked[:cfg.LEADERBOARD_SIZE]
        return {"top": top, "me": next((x for x in ranked if x["me"]), None), "players": len(ranked),
                "days_left": first_day + 7 - day}

    # =====================================================================
    # پایان و تصحیح
    # =====================================================================
    def finish(self, uid: int, attempt_id: int, answers: Optional[List[dict]] = None) -> dict:
        a = self._own_attempt(uid, attempt_id)
        now = self.now()
        if a["status"] == "in_progress":
            within = now <= a["deadline_at"] + cfg.DEADLINE_GRACE_SEC
            if within and answers:
                # هم‌گام‌سازی نهایی پاسخ‌های سمت کلاینت (اگر ذخیره‌ی خودکار جا مانده باشد)
                for item in answers[:200]:
                    try:
                        qid = int(item["question_id"])
                    except (KeyError, TypeError, ValueError):
                        continue
                    sel = item.get("selected_index", _UNSET)
                    mk = item.get("marked", _UNSET)
                    try:
                        self._apply_answer(attempt_id, qid, sel, mk, int(now))
                    except ServiceError:
                        continue
            self._finalize(attempt_id, "submitted" if within else "expired")
        return self.result(uid, attempt_id)

    def _expire_stale(self, uid: int) -> None:
        now = self.now()
        rows = self.db.all(
            "SELECT id FROM attempts WHERE user_id=? AND status='in_progress' AND deadline_at + ? < ?",
            (uid, cfg.DEADLINE_GRACE_SEC, now))
        for r in rows:
            self._finalize(r["id"], "expired")

    def sweep_expired(self) -> int:
        """برای اجرای دوره‌ای (مثلاً هر چند دقیقه): آزمون‌های رهاشده را تصحیح و نتیجه را اعلام می‌کند."""
        now = self.now()
        rows = self.db.all(
            "SELECT id FROM attempts WHERE status='in_progress' AND deadline_at + ? < ?",
            (cfg.DEADLINE_GRACE_SEC, now))
        for r in rows:
            self._finalize(r["id"], "expired")
        return len(rows)

    def _finalize(self, attempt_id: int, status: str) -> None:
        """تصحیح اتمیک. فقط اولین فراخوانی اثر می‌گذارد؛ بقیه بی‌اثرند (idempotent)."""
        now = int(self.now())
        did_finalize = False
        with self.db.tx() as cur:
            a = cur.execute("SELECT * FROM attempts WHERE id=?", (attempt_id,)).fetchone()
            if not a or a["status"] != "in_progress":
                return
            rows = cur.execute(
                "SELECT aa.id, aa.option_order, aa.selected_index, q.correct_index "
                "FROM attempt_answers aa JOIN questions q ON q.id=aa.question_id WHERE aa.attempt_id=?",
                (attempt_id,)).fetchall()
            correct = wrong = blank = 0
            for r in rows:
                if r["selected_index"] is None:
                    blank += 1
                    cur.execute("UPDATE attempt_answers SET is_correct=NULL WHERE id=?", (r["id"],))
                    continue
                perm = json.loads(r["option_order"])
                ok = perm[r["selected_index"]] == r["correct_index"]
                correct += 1 if ok else 0
                wrong += 0 if ok else 1
                cur.execute("UPDATE attempt_answers SET is_correct=? WHERE id=?", (1 if ok else 0, r["id"]))
            total = max(1, a["total_questions"])
            raw = correct - (wrong / 3.0 if a["negative_marking"] else 0)
            percent = _round1(max(0.0, raw) / total * 100)
            end = min(now, a["deadline_at"])
            spent = a["duration_sec"] if status == "expired" else max(0, int(end - a["started_at"]))

            # سکه (با سقف روزانه)
            coins = 0
            is_review = a["exam_id"] is None and a["title"] in (MISTAKES_TITLE, MARKED_TITLE)
            if not is_review and not a["is_practice"] and correct + wrong >= cfg.COINS_MIN_ANSWERED:
                rule = coins_ledger.rules(cur)
                base = correct * rule["rule_per_correct"]
                if percent >= 100:
                    base += rule["rule_bonus_100"]
                elif percent >= 80:
                    base += rule["rule_bonus_80"]
                day = (now + cfg.DAY_OFFSET_SEC) // 86400
                earned = cur.execute(
                    "SELECT COALESCE(SUM(coins_awarded),0) AS s FROM attempts "
                    "WHERE user_id=? AND status!='in_progress' AND (finished_at + ?)/86400 = ?",
                    (a["user_id"], cfg.DAY_OFFSET_SEC, day)).fetchone()["s"]
                coins = max(0, min(base, rule["rule_daily_cap"] - earned))

            n = cur.execute(
                "UPDATE attempts SET status=?, finished_at=?, correct_count=?, wrong_count=?, blank_count=?, "
                "score_percent=?, time_spent_sec=?, coins_awarded=? WHERE id=? AND status='in_progress'",
                (status, now, correct, wrong, blank, percent, spent, coins, attempt_id)).rowcount
            if n == 1:
                did_finalize = True
                cur.execute(
                    "INSERT INTO exam_user_stats (user_id, coins, total_attempts, total_questions, total_correct, "
                    "best_percent, last_attempt_at) VALUES (?,?,?,?,?,?,?) "
                    "ON CONFLICT(user_id) DO UPDATE SET coins=coins+excluded.coins, "
                    "total_attempts=total_attempts+1, total_questions=total_questions+excluded.total_questions, "
                    "total_correct=total_correct+excluded.total_correct, "
                    "best_percent=MAX(best_percent, excluded.best_percent), last_attempt_at=excluded.last_attempt_at",
                    (a["user_id"], coins, 1, correct + wrong + (0 if a["is_practice"] else blank), correct,
                     0 if a["is_practice"] or is_review else percent, now))
                coins_ledger.log(cur, a["user_id"], coins, "exam", f"exam:{attempt_id}")
        if did_finalize:
            self._post_effects(attempt_id)

    def _post_effects(self, attempt_id: int) -> None:
        """اثرات خارج از تراکنش (آمار ربات، کیف پول، پیام تلگرام) — دقیقاً یک‌بار."""
        n = self.db.run("UPDATE attempts SET post_done=1 WHERE id=? AND post_done=0", (attempt_id,))
        if n != 1 or not self.on_finished:
            return
        a = self.db.one("SELECT * FROM attempts WHERE id=?", (attempt_id,))
        try:
            self.on_finished(dict(a))
        except Exception as e:                       # خطای اعلان نباید نتیجه‌ی آزمون را خراب کند
            print(f"[exam_center] on_finished failed for attempt {attempt_id}: {e!r}")

    # =====================================================================
    # کارنامه
    # =====================================================================
    def result(self, uid: int, attempt_id: int) -> dict:
        a = self._own_attempt(uid, attempt_id)
        if a["status"] == "in_progress":
            raise ServiceError(409, "attempt_open", "آزمون هنوز تمام نشده است")
        rows = self.db.all(
            "SELECT aa.question_id, aa.position, aa.option_order, aa.selected_index, aa.is_marked, aa.is_correct, "
            "q.text, q.option_1, q.option_2, q.option_3, q.option_4, q.correct_index, q.explanation, "
            "q.chapter_no, q.chapter_title, q.topic, q.difficulty "
            "FROM attempt_answers aa JOIN questions q ON q.id=aa.question_id "
            "WHERE aa.attempt_id=? ORDER BY aa.position", (attempt_id,))
        items = []
        for r in rows:
            perm = json.loads(r["option_order"])
            items.append({
                "question_id": r["question_id"], "position": r["position"], "text": r["text"],
                "options": [r[f"option_{perm[i] + 1}"] for i in range(4)],
                "selected": r["selected_index"],
                "correct": perm.index(r["correct_index"]),
                "is_correct": None if r["is_correct"] is None else bool(r["is_correct"]),
                "marked": bool(r["is_marked"]), "explanation": r["explanation"],
                "chapter_no": r["chapter_no"], "chapter_title": r["chapter_title"],
                "topic": r["topic"], "difficulty": r["difficulty"],
            })
        stats = self.db.one("SELECT * FROM exam_user_stats WHERE user_id=?", (uid,))
        d = self._attempt_public(a, self.now())
        d.update({
            "correct_count": a["correct_count"], "wrong_count": a["wrong_count"],
            "blank_count": a["blank_count"], "score_percent": a["score_percent"],
            "time_spent_sec": a["time_spent_sec"], "coins_awarded": a["coins_awarded"],
            "finished_at": a["finished_at"],
        })
        return {"attempt": d, "items": items, "stats": dict(stats) if stats else None}
