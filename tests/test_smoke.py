# -*- coding: utf-8 -*-
"""تست دودی کل بک‌اند بدون نیاز به توکن واقعی/ربات: python -m unittest tests.test_smoke -v"""
import hashlib, hmac, json, sqlite3, threading, time, unittest
from urllib.parse import urlencode

from flask import Flask

from exam_center import build_service
from exam_center import config as cfg
from exam_center.auth import AuthError, validate_init_data
from exam_center.import_questions import main as import_main, connect, sync_exams
from exam_center.ratelimit import RateLimiter
from exam_center.routes import create_blueprint

TOKEN = "123456:TEST_TOKEN"


def make_init_data(uid=111, token=TOKEN, auth_date=None, tamper=False):
    user = json.dumps({"id": uid, "first_name": "Ali"}, separators=(",", ":"))
    d = {"auth_date": str(int(auth_date or time.time())), "query_id": "AAH", "user": user}
    check = "\n".join(f"{k}={d[k]}" for k in sorted(d))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    d["hash"] = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    if tamper:
        d["user"] = json.dumps({"id": 999, "first_name": "Evil"})
    return urlencode(d)


class Clock:
    def __init__(self): self.t = time.time()
    def __call__(self): return self.t


class ExamTests(unittest.TestCase):
    def setUp(self):
        import tempfile, os
        self.tmp = tempfile.mkdtemp()
        self.dbfile = os.path.join(self.tmp, "t.db")
        rc = import_main(["data/questions_sample_30.json", "--db", self.dbfile, "--sync-exams"])
        self.assertEqual(rc, 0)
        self.conn = sqlite3.connect(self.dbfile, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("CREATE TABLE users (user_id INTEGER PRIMARY KEY, is_banned INTEGER DEFAULT 0)")
        self.conn.commit()
        self.clock = Clock()
        self.finished = []
        self.svc = build_service(self.conn, threading.Lock(), on_finished=self.finished.append, now_func=self.clock)
        self.rl = RateLimiter()
        self.banned = set()
        app = Flask(__name__)
        app.register_blueprint(create_blueprint(
            self.svc, TOKEN, lambda uid: (uid not in self.banned, "مسدود"), self.rl))
        self.c = app.test_client()

    def H(self, uid=111):
        return {"Authorization": "tma " + make_init_data(uid, auth_date=time.time())}

    def call(self, method, path, uid=111, **kw):
        return getattr(self.c, method)("/exam/api" + path, headers=self.H(uid), **kw)

    # ---------- احراز هویت ----------
    def test_hmac(self):
        u = validate_init_data(make_init_data(), TOKEN, 86400)
        self.assertEqual(u["id"], 111)
        with self.assertRaises(AuthError): validate_init_data(make_init_data(tamper=True), TOKEN, 86400)
        with self.assertRaises(AuthError): validate_init_data(make_init_data(token="9:OTHER"), TOKEN, 86400)
        with self.assertRaises(AuthError): validate_init_data(make_init_data(auth_date=time.time() - 90000), TOKEN, 86400)
        with self.assertRaises(AuthError): validate_init_data("", TOKEN, 86400)

    def test_unauthorized_and_authfail_throttle(self):
        self.assertEqual(self.c.get("/exam/api/meta").status_code, 401)
        for _ in range(cfg.RL_AUTHFAIL_PER_MIN + 2):
            r = self.c.get("/exam/api/meta", headers={"Authorization": "tma bad"})
        self.assertEqual(r.status_code, 429)

    def test_forbidden(self):
        self.banned.add(5)
        self.assertEqual(self.call("get", "/meta", uid=5).status_code, 403)

    # ---------- جریان کامل ----------
    def test_full_flow(self):
        meta = self.call("get", "/meta").get_json()
        self.assertEqual(sum(c["question_count"] for c in meta["chapters"]), 30)
        exams = self.call("get", "/exams?chapter=4").get_json()["exams"]
        self.assertTrue(exams and all(e["chapter_no"] == 4 for e in exams))

        r = self.call("post", "/attempts", json={"chapter_no": 4, "count": 10})
        st = r.get_json()
        self.assertEqual(r.status_code, 200, st)
        aid, qs = st["attempt"]["id"], st["questions"]
        self.assertEqual(len(qs), 10)
        self.assertNotIn("correct", json.dumps(st))           # کلید پاسخ نباید فاش شود
        self.assertNotIn("explanation", json.dumps(st))

        # شروع دوباره = ادامه‌ی همان آزمون
        again = self.call("post", "/attempts", json={"chapter_no": 4, "count": 10}).get_json()
        self.assertTrue(again["resumed"]); self.assertEqual(again["attempt"]["id"], aid)

        # دسترسی کاربر دیگر (IDOR)
        self.assertEqual(self.call("get", f"/attempts/{aid}", uid=222).status_code, 404)
        self.assertEqual(self.call("put", f"/attempts/{aid}/answers/{qs[0]['id']}", uid=222, json={"selected_index": 0}).status_code, 404)

        # پاسخ‌دادن به ۵ سوال: پاسخ درست را از DB پیدا می‌کنیم
        right = 0
        for i, q in enumerate(qs[:5]):
            row = self.conn.execute(
                "SELECT aa.option_order, qq.correct_index FROM attempt_answers aa JOIN questions qq ON qq.id=aa.question_id "
                "WHERE aa.attempt_id=? AND aa.question_id=?", (aid, q["id"])).fetchone()
            perm = json.loads(row["option_order"])
            good = perm.index(row["correct_index"])
            pick = good if i < 3 else (good + 1) % 4          # ۳ درست و ۲ غلط
            right += i < 3
            rr = self.call("put", f"/attempts/{aid}/answers/{q['id']}", json={"selected_index": pick, "marked": i == 0})
            self.assertEqual(rr.status_code, 200, rr.get_json())
        # ورودی نامعتبر
        self.assertEqual(self.call("put", f"/attempts/{aid}/answers/{qs[0]['id']}", json={"selected_index": 7}).status_code, 400)
        self.assertEqual(self.call("put", f"/attempts/{aid}/answers/{qs[0]['id']}", json={"selected_index": True}).status_code, 400)
        self.assertEqual(self.call("put", f"/attempts/{aid}/answers/999999", json={"selected_index": 1}).status_code, 404)
        # کارنامه قبل از پایان ممنوع
        self.assertEqual(self.call("get", f"/attempts/{aid}/result").status_code, 409)

        # بازیابی وضعیت (ذخیره‌ی خودکار)
        s2 = self.call("get", f"/attempts/{aid}").get_json()
        self.assertEqual(sum(1 for a in s2["answers"].values() if a["selected"] is not None), 5)
        self.clock.t += 120
        self.assertEqual(s2["attempt"]["remaining_sec"], st["attempt"]["duration_sec"])
        self.assertEqual(self.call("get", f"/attempts/{aid}").get_json()["attempt"]["remaining_sec"], st["attempt"]["duration_sec"] - 120)

        # پایان (دوبار → idempotent)
        f1 = self.call("post", f"/attempts/{aid}/finish", json={}).get_json()
        f2 = self.call("post", f"/attempts/{aid}/finish", json={}).get_json()
        a = f1["attempt"]
        self.assertEqual((a["correct_count"], a["wrong_count"], a["blank_count"]), (3, 2, 5))
        self.assertEqual(a["score_percent"], 30.0)
        self.assertEqual(a["time_spent_sec"], 120)
        self.assertEqual(f1["attempt"], f2["attempt"])
        self.assertEqual(len(self.finished), 1)               # اعلان فقط یک‌بار
        self.assertEqual(a["coins_awarded"], 3)               # ۳ درست × ۱ سکه (بدون پاداش)
        it = f1["items"][0]
        self.assertIn("explanation", it); self.assertIn("correct", it)
        # بعد از پایان ذخیره ممنوع
        self.assertEqual(self.call("put", f"/attempts/{aid}/answers/{qs[0]['id']}", json={"selected_index": 0}).status_code, 409)
        stats = self.call("get", "/meta").get_json()["stats"]
        self.assertEqual((stats["coins"], stats["total_attempts"], stats["total_correct"]), (3, 1, 3))

    # ---------- تایمر سمت سرور ----------
    def test_timeout_autograde(self):
        st = self.call("post", "/attempts", json={"count": 5}).get_json()
        aid, q = st["attempt"]["id"], st["questions"][0]
        self.clock.t += st["attempt"]["duration_sec"] + cfg.DEADLINE_GRACE_SEC + 1
        r = self.call("put", f"/attempts/{aid}/answers/{q['id']}", json={"selected_index": 0})
        self.assertEqual(r.status_code, 409); self.assertEqual(r.get_json()["error"]["code"], "time_over")
        res = self.call("get", f"/attempts/{aid}/result").get_json()
        self.assertEqual(res["attempt"]["status"], "expired")
        self.assertEqual(len(self.finished), 1)

    def test_sweeper_and_finish_with_answers_sync(self):
        st = self.call("post", "/attempts", json={"count": 5}, uid=333).get_json()
        aid = st["attempt"]["id"]
        # هم‌گام‌سازی نهایی پاسخ‌ها در درخواست finish
        ans = [{"question_id": st["questions"][0]["id"], "selected_index": 2, "marked": True}]
        res = self.call("post", f"/attempts/{aid}/finish", uid=333, json={"answers": ans}).get_json()
        self.assertEqual(res["attempt"]["correct_count"] + res["attempt"]["wrong_count"], 1)
        st2 = self.call("post", "/attempts", json={"count": 5}, uid=333).get_json()
        self.clock.t += 10_000
        self.assertEqual(self.svc.sweep_expired(), 1)
        self.assertEqual(len(self.finished), 2)

    def test_rate_limit_and_validation(self):
        codes = [self.call("post", "/attempts", json={"count": 3}).status_code for _ in range(cfg.RL_START_PER_MIN + 2)]
        self.assertIn(429, codes)
        self.assertEqual(self.call("post", "/attempts", uid=444, json={"count": 9999}).status_code, 400)
        self.assertEqual(self.call("post", "/attempts", uid=444, json={"count": "5"}).status_code, 400)
        self.assertEqual(self.call("post", "/attempts", uid=444, json={}).status_code, 400)
        big = self.c.post("/exam/api/attempts", headers=self.H(555), data="x" * 70000, content_type="application/json")
        self.assertEqual(big.status_code, 413)

    def test_practice_negative_unseen(self):
        st = self.call("post", "/attempts", json={"count": 5, "practice": True, "negative": True}).get_json()
        aid, qid = st["attempt"]["id"], st["questions"][0]["id"]
        self.assertTrue(st["attempt"]["is_practice"])
        self.assertFalse(st["attempt"]["negative_marking"])
        self.assertEqual(st["revealed"], {})
        r = self.call("post", f"/attempts/{aid}/check/{qid}", json={"selected_index": 0}).get_json()
        other = (r["correct"] + 1) % 4
        # پاسخ قفل است: نه با check دوباره عوض می‌شود، نه با ذخیره
        self.assertEqual(self.call("post", f"/attempts/{aid}/check/{qid}", json={"selected_index": other}).get_json(), r)
        self.call("put", f"/attempts/{aid}/answers/{qid}", json={"selected_index": other, "marked": True})
        state = self.call("get", f"/attempts/{aid}").get_json()
        self.assertEqual(state["revealed"][str(qid)]["selected"], 0)
        self.assertTrue(state["answers"][str(qid)]["marked"])
        a = self.call("post", f"/attempts/{aid}/finish", json={}).get_json()["attempt"]
        self.assertEqual(a["coins_awarded"], 0)
        stats = self.call("get", "/meta").get_json()
        self.assertEqual((stats["stats"]["total_questions"], stats["stats"]["best_percent"]), (1, 0))
        self.assertEqual(stats["unseen_count"], 29)

        # آزمون واقعی: check ممنوع، نمره‌ی منفی اعمال می‌شود
        st = self.call("post", "/attempts", json={"count": 5, "negative": True, "unseen": True}).get_json()
        aid = st["attempt"]["id"]
        self.assertNotIn(qid, [q["id"] for q in st["questions"]])
        self.assertEqual(st["revealed"], {})
        self.assertEqual(self.call("post", f"/attempts/{aid}/check/{st['questions'][0]['id']}",
                                   json={"selected_index": 0}).status_code, 403)
        picks = []
        for i, q in enumerate(st["questions"][:3]):
            row = self.conn.execute(
                "SELECT aa.option_order, qq.correct_index FROM attempt_answers aa JOIN questions qq "
                "ON qq.id=aa.question_id WHERE aa.attempt_id=? AND aa.question_id=?", (aid, q["id"])).fetchone()
            good = json.loads(row["option_order"]).index(row["correct_index"])
            picks.append({"question_id": q["id"], "selected_index": good if i < 2 else (good + 1) % 4})
        a = self.call("post", f"/attempts/{aid}/finish", json={"answers": picks}).get_json()["attempt"]
        self.assertEqual(a["score_percent"], 33.3)       # (۲ − ۱/۳) از ۵

    def test_cancel(self):
        st = self.call("post", "/attempts", json={"count": 5}).get_json()
        aid, qid = st["attempt"]["id"], st["questions"][0]["id"]
        self.call("put", f"/attempts/{aid}/answers/{qid}", json={"selected_index": 0})
        self.assertEqual(self.call("post", f"/attempts/{aid}/cancel", uid=222).status_code, 404)
        self.assertEqual(self.call("post", f"/attempts/{aid}/cancel").status_code, 200)
        self.assertEqual(self.call("get", f"/attempts/{aid}").status_code, 404)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM attempt_answers").fetchone()[0], 0)
        meta = self.call("get", "/meta").get_json()
        self.assertIsNone(meta["active_attempt"])
        self.assertEqual((meta["stats"]["total_attempts"], meta["unseen_count"], self.finished), (0, 30, []))

        # آزمون تازه ساخته می‌شود؛ بعد از پایان یا اتمام مهلت لغو ممکن نیست
        st = self.call("post", "/attempts", json={"count": 5}).get_json()
        self.assertFalse(st["resumed"])
        self.call("post", f"/attempts/{st['attempt']['id']}/finish", json={})
        self.assertEqual(self.call("post", f"/attempts/{st['attempt']['id']}/cancel").status_code, 409)
        st = self.call("post", "/attempts", json={"count": 5}).get_json()
        self.clock.t += 10_000
        self.assertEqual(self.call("post", f"/attempts/{st['attempt']['id']}/cancel").status_code, 409)
        self.assertEqual(self.call("get", f"/attempts/{st['attempt']['id']}/result").get_json()["attempt"]["status"], "expired")

    def test_cancel_daily_cap(self):
        self.rl.check = lambda *a, **k: (True, 0)
        def new(practice=False):
            return self.call("post", "/attempts", json={"count": 5, "practice": practice}).get_json()["attempt"]["id"]
        for i in range(cfg.CANCEL_DAILY_CAP):
            r = self.call("post", f"/attempts/{new()}/cancel").get_json()
            self.assertEqual(r["cancels_left"], cfg.CANCEL_DAILY_CAP - i - 1)
        aid = new()
        r = self.call("post", f"/attempts/{aid}/cancel")
        self.assertEqual((r.status_code, r.get_json()["error"]["code"]), (409, "cancel_limit"))
        self.assertFalse(self.call("get", f"/attempts/{aid}").get_json()["finished"])
        self.call("post", f"/attempts/{aid}/finish", json={})
        self.assertEqual(self.call("post", f"/attempts/{new(True)}/cancel").status_code, 200)   # تمرین آزاد است
        self.clock.t += 86400
        self.assertEqual(self.call("get", "/meta").get_json()["cancels_left"], cfg.CANCEL_DAILY_CAP)

    def test_weekly_leaderboard(self):
        def add(uid, coins, when):
            self.conn.execute(
                "INSERT INTO attempts (user_id, total_questions, duration_sec, started_at, deadline_at, finished_at, "
                "status, coins_awarded) VALUES (?,5,60,?,?,?,'submitted',?)", (uid, when, when, when, coins))
            self.conn.commit()
        day = 20813                                              # شنبه ۲۰۲۶-۱۲-۲۶
        start = day * 86400 - cfg.DAY_OFFSET_SEC                 # نیمه‌شب تهران
        self.clock.t = start + 3600
        add(1, 50, start - 1)                                    # هفته‌ی قبل
        for uid, coins in ((2, 9), (3, 9), (111, 4), (4, 0)):
            add(uid, coins, start + 10)
        d = self.svc.leaderboard(111)
        self.assertEqual([(x["rank"], x["coins"]) for x in d["top"]], [(1, 9), (1, 9), (3, 4)])
        self.assertEqual((d["me"]["rank"], d["players"], d["days_left"]), (3, 3, 7))
        self.assertEqual({k for x in d["top"] for k in x}, {"rank", "coins", "me"})    # بدون شناسه و نام
        self.clock.t = time.time()
        self.assertEqual(self.call("get", "/leaderboard").status_code, 200)

    def test_multi_chapter(self):
        meta = self.call("get", "/meta").get_json()
        nos = [c["chapter_no"] for c in meta["chapters"]]
        self.assertGreaterEqual(len(nos), 2)
        pick = nos[:2]
        total = sum(c["question_count"] for c in meta["chapters"] if c["chapter_no"] in pick)
        st = self.call("post", "/attempts", json={"count": 150, "chapter_nos": pick + pick}).get_json()
        self.assertEqual({q["chapter_no"] for q in st["questions"]}, set(pick))
        self.assertEqual(len(st["questions"]), total)
        self.assertIn("فصل‌های", st["attempt"]["title"])
        self.call("post", f"/attempts/{st['attempt']['id']}/cancel")
        st = self.call("post", "/attempts", json={"count": 3, "chapter_nos": [nos[0]]}).get_json()
        self.assertEqual({q["chapter_no"] for q in st["questions"]}, {nos[0]})
        for bad in ("1", [True], ["1"], [1] * 101):
            self.assertEqual(self.call("post", "/attempts", uid=444, json={"count": 3, "chapter_nos": bad}).status_code, 400)

    def test_old_database_gets_new_columns(self):
        for col in ("is_practice", "negative_marking"):
            self.conn.execute(f"ALTER TABLE attempts DROP COLUMN {col}")
        build_service(self.conn, threading.Lock())
        cols = {r[1] for r in self.conn.execute("PRAGMA table_info(attempts)")}
        self.assertTrue({"is_practice", "negative_marking"} <= cols)

    def test_security_headers_and_static(self):
        r = self.c.get("/exam/")
        self.assertEqual(r.status_code, 200)
        self.assertIn("frame-ancestors", r.headers["Content-Security-Policy"])
        self.assertEqual(self.c.get("/exam/static/app.js").status_code, 200)
        self.assertEqual(self.c.get("/exam/static/../schema.sql").status_code, 404)
        self.assertEqual(self.call("get", "/meta").headers["Cache-Control"], "no-store")


class ImportTests(unittest.TestCase):
    def test_idempotent_and_validation(self):
        import tempfile, os, io, contextlib
        d = tempfile.mkdtemp(); db = os.path.join(d, "x.db")
        self.assertEqual(import_main(["data/questions_sample_30.json", "--db", db]), 0)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(import_main(["data/questions_sample_30.json", "--db", db]), 0)
        self.assertIn("بدون تغییر: 30", buf.getvalue())
        bad = os.path.join(d, "bad.json")
        with open(bad, "w", encoding="utf-8") as fh:
            json.dump([{"id": "X-1", "question": "کوتاه", "options": ["a", "a", "b", "c"], "correct_option": 9, "chapter_no": 1}],
                      fh, ensure_ascii=False)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(import_main([bad, "--db", db]), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)


class BackupTests(unittest.TestCase):
    def test_roundtrip(self):
        import tempfile, os
        from openpyxl import Workbook
        from exam_center import backup
        d = tempfile.mkdtemp()
        a, b = os.path.join(d, "a.db"), os.path.join(d, "b.db")
        import_main(["data/questions_sample_30.json", "--db", a, "--sync-exams"])

        def mk(path):
            conn = sqlite3.connect(path, check_same_thread=False); conn.row_factory = sqlite3.Row
            def ex(sql, params=(), fetchone=False, fetchall=False):
                cur = conn.cursor(); cur.execute(sql, params)
                if fetchone: return cur.fetchone()
                if fetchall: return cur.fetchall()
                conn.commit()
            return conn, ex
        ca, ea = mk(a)
        clock = Clock()
        svc = build_service(ca, threading.Lock(), now_func=clock)
        uid = 7
        st = svc.start_attempt(uid, chapter_no=1, count=5)
        svc.finish(uid, st["attempt"]["id"], [{"question_id": st["questions"][0]["id"], "selected_index": 1}])
        for _ in range(2):                      # دو لغو در یک ثانیه؛ هر دو باید بمانند
            st = svc.start_attempt(uid, chapter_no=1, count=5)
            svc.cancel(uid, st["attempt"]["id"])
        wb = Workbook(); backup.add_sheets(wb, ea)
        cb, eb = mk(b)
        build_service(cb, threading.Lock())        # فقط ساخت جدول‌ها
        n = backup.restore_sheets(wb, merge=False, db_exec=eb)
        self.assertGreater(n, 30)
        for t in ("questions", "exams", "attempts", "attempt_answers", "exam_user_stats"):
            self.assertEqual(ca.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0],
                             cb.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0], t)
        self.assertEqual(backup.restore_sheets(wb, merge=True, db_exec=eb), 0)    # ادغامی: چیزی تکراری نمی‌نویسد
        for merge in (False, True):             # شمارنده‌ی لغو بعد از بازیابی (جایگزین و ادغام روی دیتابیس خالی)
            cb.execute("DELETE FROM exam_cancels")
            backup.restore_sheets(wb, merge=merge, db_exec=eb)
            restored = build_service(cb, threading.Lock(), now_func=clock)
            self.assertEqual(restored.cancels_left(uid), svc.cancels_left(uid))
            self.assertEqual(restored.cancels_left(uid), cfg.CANCEL_DAILY_CAP - 2)


class JameTests(ExamTests.__bases__[0]):
    def test_fixed_exam(self):
        import os, tempfile
        from exam_center.jame import create_exam, import_for_exam
        from exam_center.qbank import validate
        from exam_center.service import ServiceError
        conn = sqlite3.connect(os.path.join(tempfile.mkdtemp(), "j.db"), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        lock = threading.Lock()
        svc = build_service(conn, lock)
        rows, errs = validate([{"question": f"متن سوال شماره {i} برای آزمون", "options": ["a", "b", "c", "d"],
                                "correct_option": 1, "chapter_no": 99} for i in range(4)])
        self.assertEqual(errs, [])
        ids = import_for_exam(conn, lock, rows)
        eid = create_exam(conn, lock, "جامع", 10, ids)
        with self.assertRaises(ServiceError):            # منتشر نشده
            svc.start_attempt(1, exam_id=eid)
        conn.execute("UPDATE exams SET is_active=1 WHERE id=?", (eid,)); conn.commit()
        self.assertEqual(svc.meta(1)["chapters"], [])    # سوال‌ها بیرون از آزمون دیده نمی‌شوند
        with self.assertRaises(ServiceError):
            svc.start_attempt(1, exam_id=eid, practice=True)
        st = svc.start_attempt(1, exam_id=eid)
        aid = st["attempt"]["id"]
        self.assertEqual([x["id"] for x in st["questions"]], ids)
        with self.assertRaises(ServiceError):
            svc.cancel(1, aid)
        svc.finish(1, aid, [])
        with self.assertRaises(ServiceError):            # فقط یک بار
            svc.start_attempt(1, exam_id=eid)
