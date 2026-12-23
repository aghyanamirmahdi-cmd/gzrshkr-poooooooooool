# -*- coding: utf-8 -*-
import os
import sqlite3
import tempfile
import threading
import unittest
from datetime import date

import profile_report
from exam_center import build_service
from exam_center.analytics import analyze_exams


def _jalali(d):
    return "1405-10-02"


class AnalyticsTest(unittest.TestCase):
    def setUp(self):
        conn = sqlite3.connect(":memory:", check_same_thread=False)
        conn.row_factory = sqlite3.Row
        self.svc = build_service(conn, threading.Lock())
        for i in range(30):
            self.svc.db.run(
                "INSERT INTO questions (external_id, chapter_no, chapter_title, topic, text, option_1, option_2, "
                "option_3, option_4, correct_index) VALUES (?,?,?,?,?,?,?,?,?,0)",
                (f"q{i}", 1 + i % 2, "فصل", "مبحث", f"سوال {i}", "a", "b", "c", "d"))

    def take(self, uid, chapter, right, **kw):
        st = self.svc.start_attempt(uid, chapter_no=chapter, count=10, **kw)
        aid = st["attempt"]["id"]
        for n, q in enumerate(st["questions"]):
            good = q["options"].index("a")
            self.svc.save_answer(uid, aid, q["id"], good if n < right else (good + 1) % 4)
        self.svc.finish(uid, aid)

    def test_empty(self):
        self.assertIsNone(self.svc.analysis(1))

    def test_numbers_and_isolation(self):
        self.take(1, 1, 3)
        self.take(1, 2, 9)
        self.take(2, 1, 10)
        a = self.svc.analysis(1)
        self.assertEqual((a["exams"], a["answered"], a["correct"], a["accuracy"]), (2, 20, 12, 60))
        self.assertEqual(a["avg_score"], 60.0)
        self.assertEqual([c["chapter_no"] for c in a["weak"]], [1])
        self.assertEqual([c["chapter_no"] for c in a["strong"]], [2])

    def test_practice_not_scored(self):
        self.take(1, 1, 5, practice=True)
        a = self.svc.analysis(1)
        self.assertEqual((a["exams"], a["practices"], a["avg_score"]), (0, 1, None))

    def test_pdf_with_and_without_study_reports(self):
        for n in range(8):
            self.take(1, 1 + n % 2, n)
        ex = analyze_exams(self.svc.db.all, 1)
        reports = [{"report_date": "2026-12-20", "study_hours": 4, "tests_count": 20, "pages_count": 10,
                    "subjects": "فیزیولوژی", "notes": ""}]
        with tempfile.TemporaryDirectory() as tmp:
            for name, rows, exam in (("both", reports, ex), ("exam", [], ex), ("study", reports, None)):
                path = os.path.join(tmp, name + ".pdf")
                profile_report.build_pdf_report(path, {"name": "کاربر"}, rows, [], None,
                                                date(2026, 12, 23), _jalali, exam=exam)
                self.assertGreater(os.path.getsize(path), 1000)


if __name__ == "__main__":
    unittest.main()


class CatalogTest(unittest.TestCase):
    def test_courses_are_complete_and_do_not_overlap(self):
        from exam_center.catalog import COURSES
        keys = [[c["no"] for u in x["units"] for c in u["chapters"]] for x in COURSES]
        self.assertEqual(keys[0], list(range(1, 86)))
        self.assertEqual(keys[1], list(range(101, 152)))
        self.assertEqual(keys[2], list(range(201, 259)))
        self.assertTrue(all(99 not in k for k in keys))

    def test_import_validation(self):
        from exam_center.import_questions import validate_row
        base = {"id": "X-001", "question": "متن آزمایشی سوال اول", "options": ["a", "b", "c", "d"],
                "correct_option": 1, "chapter_no": 3}
        phys = validate_row(base, 1)[0]
        anat = validate_row({**base, "subject": "آناتومی"}, 1)[0]
        self.assertEqual((phys["chapter_no"], phys["subject"]), (3, "physiology"))
        self.assertEqual((anat["chapter_no"], anat["subject"]), (103, "anatomy"))
        self.assertEqual(validate_row({**base, "subject": "anatomy", "chapter_no": 103}, 1)[0]["chapter_no"], 103)
        self.assertIsNone(validate_row({**base, "chapter_no": 86}, 1)[0])
        self.assertIsNone(validate_row({**base, "subject": "anatomy", "chapter_no": 52}, 1)[0])
        bio = validate_row({**base, "subject": "بیوشیمی", "chapter_no": 17}, 1)[0]
        self.assertEqual((bio["chapter_no"], bio["subject"]), (217, "biochemistry"))
        self.assertIsNone(validate_row({**base, "subject": "ژنتیک"}, 1)[0])
