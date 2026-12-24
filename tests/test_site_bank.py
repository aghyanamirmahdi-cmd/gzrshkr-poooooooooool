# -*- coding: utf-8 -*-
"""اعمال بانک سؤالِ سایت در ربات (سایتِ ساختگی مطابق op=bank)."""
import sqlite3
import threading
import unittest

import pytest_free_stubs  # noqa: F401

from exam_center import build_service, site_bank as sb


def question(ext, text, active=1):
    q = {c: "" for c in sb._Q}
    q.update(external_id=ext, text=text, option_1="a", option_2="b", option_3="c", option_4="d", chapter_no=1,
             difficulty=2, correct_index=0, is_active=active, created_at=1, updated_at=1, subject="physiology")
    return q


def site(tables, authority=True, rev="r1"):
    def send(p):
        if not authority:
            return {"authority": False}
        if not p["table"] and p["rev"] == rev:
            return {"authority": True, "rev": rev, "same": True}
        rows = tables.get(p["table"] or "questions", [])[p["offset"]:]
        return {"authority": True, "rev": rev, "rows": rows[:1], "more": len(rows) > 1}
    return send


class Bank(unittest.TestCase):
    def setUp(self):
        sb._rev = None
        self.s = build_service(sqlite3.connect(":memory:", check_same_thread=False), threading.Lock())
        self.db = self.s.db
        exam = dict(slug="jame-web-1", title="J", description="", chapter_no=None, question_count=2,
                    duration_sec=600, difficulty=None, is_active=1, sort_order=1, created_at=1)
        self.tables = {"questions": [question("A", "one"), question("B", "two", 0)], "exams": [exam],
                       "exam_questions": [{"slug": "jame-web-1", "external_id": e, "position": i}
                                          for i, e in enumerate("BA")],
                       "deleted": [{"external_id": "B", "was_active": 1, "deleted_at": 5}],
                       "settings": [{"name": "closed", "value": "1"}]}

    def count(self, table):
        return self.db.one(f"SELECT COUNT(*) FROM {table}")[0]

    def test_apply_twice_then_return_to_bot(self):
        self.assertTrue(sb.sync_once(self.db, site(self.tables)))
        self.assertTrue(sb.is_site_authority(self.db))
        sb._rev = None
        sb.sync_once(self.db, site(self.tables))
        self.assertEqual([self.count(t) for t in ("questions", "exams", "exam_questions", "deleted_questions")],
                         [2, 1, 2, 1])
        self.assertFalse(sb.sync_once(self.db, site(self.tables)))     # بدون تغییر
        sb.sync_once(self.db, site(self.tables, authority=False))
        self.assertFalse(sb.is_site_authority(self.db))

    def test_broken_snapshot_changes_nothing(self):
        self.tables["exam_questions"].append({"slug": "jame-web-1", "external_id": "MISSING", "position": 9})
        with self.assertRaises(KeyError):
            sb.sync_once(self.db, site(self.tables))
        self.assertEqual((self.count("questions"), sb.is_site_authority(self.db)), (0, False))


if __name__ == "__main__":
    unittest.main()
