# -*- coding: utf-8 -*-
"""مرحله‌ی ۵: دریافت نتیجه از سایت (سایتِ ساختگی مطابق پروتکل ec_api.php)."""
import sqlite3
import sys
import threading
import types

import pytest_free_stubs  # noqa: F401  (جایگزین telebot / bot_core / online_pay)

from exam_center import build_service, site_results as sr

import unittest


def payload(uuid="a" * 32, correct=8, wrong=2, **extra):
    answers = [{"position": i, "option_order": [0, 1, 2, 3], "selected_index": 0 if i < correct else 1,
                "is_marked": 0, "is_correct": int(i < correct), "answered_at": 1000,
                "q": {"external_id": f"Q-{i}", "subject": "physiology", "book": "", "chapter_no": 3,
                      "chapter_title": "t", "topic": "x", "difficulty": 2, "text": f"q{i}", "option_1": "a",
                      "option_2": "b", "option_3": "c", "option_4": "d", "correct_index": 0, "explanation": "",
                      "tags": "", "text_hash": f"h{i}"}} for i in range(correct + wrong)]
    d = {"uuid": uuid, "id": 7, "user_id": 5, "title": "t", "status": "submitted", "exam_slug": None,
         "chapter_no": 3, "score_percent": correct * 100 / (correct + wrong), "coins_awarded": None,
         "total_questions": correct + wrong, "duration_sec": 600, "started_at": 1_700_000_000,
         "deadline_at": 1_700_000_600, "finished_at": 1_700_000_300, "correct_count": correct,
         "wrong_count": wrong, "blank_count": 0, "time_spent_sec": 300, "is_practice": 0,
         "negative_marking": 0, "answers": answers}
    d.update(extra)
    return d


class Site:
    def __init__(self, items):
        self.items, self.acks, self.fail_ack = items, [], False

    def __call__(self, p):
        if p["op"] == "outbox":
            rows = [i for i in self.items if i["id"] > p["after"]]
            page = rows[:2]
            return {"items": page, "next": page[-1]["id"] if page else p["after"], "more": len(rows) > 2}
        if self.fail_ack:
            raise RuntimeError("network")
        self.acks += p["items"]
        return {"ok": True}


class SiteResults(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:", check_same_thread=False)
        self.done = []
        self.s = build_service(self.conn, threading.Lock(), on_finished=self.done.append)
        self.conn.execute("CREATE TABLE users (user_id INTEGER PRIMARY KEY)")
        self.conn.execute("INSERT INTO users VALUES (5)")
        self.conn.commit()

    def count(self, table):
        return self.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]

    def item(self, n, d, **kw):
        return dict({"id": n, "kind": "attempt", "acked": False, "data": d}, **kw)

    def test_saved_once_even_if_ack_lost(self):
        site = Site([self.item(1, payload())])
        site.fail_ack = True
        with self.assertRaises(RuntimeError):
            sr.sync_once(self.s, send=site)
        site.fail_ack = False
        sr.sync_once(self.s, send=site)
        self.assertEqual((self.count("attempts"), self.count("attempt_answers"), len(self.done)), (1, 10, 1))
        self.assertGreater(site.acks[0]["coins"], 0)
        self.assertEqual(self.conn.execute("SELECT coins FROM exam_user_stats").fetchone()[0], site.acks[0]["coins"])
        self.assertIn("/exam?result=7", self.done[0]["result_url"])

    def test_paging_and_recovery_is_silent(self):
        items = [self.item(n, payload(uuid=str(n) * 32, coins_awarded=4), acked=True) for n in (1, 2, 3)]
        site = Site(items)
        sr.sync_once(self.s, send=site)
        self.assertEqual(self.count("attempts"), 3)
        self.assertEqual(site.acks, [])
        self.assertTrue(all(a["silent"] and a["coins_awarded"] == 4 for a in self.done))

    def test_unknown_user_and_bad_item_stay_unacked(self):
        bad = payload(uuid="c" * 32)
        bad["answers"][5]["q"] = {"external_id": "NEW"}
        site = Site([self.item(1, payload(uuid="b" * 32, user_id=99)), self.item(2, bad)])
        sr.sync_once(self.s, send=site)
        self.assertEqual((self.count("attempts"), self.count("attempt_answers"), site.acks), (0, 0, []))

    def test_report_and_gone(self):
        q = payload()["answers"][0]["q"]
        rep = {"user_id": 5, "reason": "typo", "created_at": 1, "q": q}
        site = Site([self.item(1, rep, kind="report"), self.item(2, None, kind="gone")])
        sr.sync_once(self.s, send=site)
        self.assertEqual((self.count("question_reports"), [a["id"] for a in site.acks]), (1, [1, 2]))


if __name__ == "__main__":
    unittest.main()
