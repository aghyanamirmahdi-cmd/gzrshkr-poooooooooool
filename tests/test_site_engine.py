# -*- coding: utf-8 -*-
"""موتور آزمون سایت (PHP) در برابر موتور ربات (پایتون) — مرحله‌ی ۳.

اجرا:  SITE_DIR=/path/to/public_html python -m pytest tests/test_site_engine.py
بدون SITE_DIR یا php رد می‌شود. PHP روی SQLite اجرا می‌شود (نه MySQL).
"""
import hashlib
import hmac
import json
import os
import random
import secrets
import shutil
import socket
import sqlite3
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

SITE = os.getenv("SITE_DIR", "")
pytestmark = pytest.mark.skipif(not SITE or not shutil.which("php"), reason="SITE_DIR یا php نیست")

from exam_center import build_service, site_access as sa, site_export as se  # noqa: E402
from exam_center.catalog import COURSES, KONKUR_COEF  # noqa: E402
from exam_center.service import ServiceError, _UNSET  # noqa: E402

PHP_DIR = Path(__file__).with_name("php")
T0 = 1_780_000_000
UNI, KON, OTHER = 101, 102, 103
EDU = {UNI: {"level": "university", "major": "medicine", "title": "پزشکی"},
       OTHER: {"level": "university", "major": "medicine", "title": "پزشکی"},
       KON: {"level": "school", "major": "experimental", "title": "علوم تجربی"}}


class Php:
    def __init__(self, path):
        self.p = subprocess.Popen(["php", str(PHP_DIR / "driver.php")], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  text=True, env={**os.environ, "TEST_DB": str(path), "SITE_DIR": SITE})

    def send(self, **cmd):
        self.p.stdin.write(json.dumps(cmd, ensure_ascii=False) + "\n")
        self.p.stdin.flush()
        out = json.loads(self.p.stdout.readline())
        assert "fatal" not in out, out["fatal"]
        return out

    def engine(self, now, method, *args):
        return self.send(cmd="engine", now=now, method=method, args=list(args))

    def sql(self, sql, *params):
        return self.send(cmd="sql", sql=sql, params=list(params))["ok"]

    def sync(self, payload):
        """همان امضای site_export.call، بدون HTTP"""
        raw = json.dumps(payload, ensure_ascii=False)
        stamp, nonce = str(int(time.time())), secrets.token_hex(16)
        status, body, _ = self.send(cmd="sync", raw=raw, time=stamp, nonce=nonce,
                                    sign=se._mac(f"req.{stamp}.{nonce}.".encode() + raw.encode()))["ok"]
        assert status == 200, body
        return json.loads(body)


def seed(conn):
    rnd = random.Random(1)
    nos = [1, 2, 4, 101, 201]
    rows = []
    for ch in nos:
        for i in range(14):
            rows.append((f"Q{ch}-{i}", "physiology", ch, "عنوان", f"مبحث {i % 3}", 1 + i % 3))
    for sid, coef in KONKUR_COEF.items():
        first = next(c for c in COURSES if c["subject"] == sid)["units"][0]["chapters"][0]["no"]
        for i in range(coef + 2):
            rows.append((f"K-{sid}-{i}", sid, first, "کنکور", "م", 2))
    for ext, subject, ch, title, topic, diff in rows:
        conn.execute(
            "INSERT INTO questions (external_id, subject, chapter_no, chapter_title, topic, difficulty, text, option_1,"
            " option_2, option_3, option_4, correct_index, explanation) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (ext, subject, ch, title, topic, diff, "متن " + ext, "الف" + ext, "ب" + ext, "ج" + ext, "د" + ext,
             rnd.randrange(4), "SECRET-EXPL-" + ext))
    for slug, title, ch, n, dur in [("c1", "فصل یک", 1, 10, 700), ("all", "جامع", None, 30, 2000),
                                    ("fixed", "آزمون جامع ثابت", None, 8, 600), ("big", "بزرگ", 2, 50, 3000)]:
        conn.execute("INSERT INTO exams (slug, title, chapter_no, question_count, duration_sec) VALUES (?,?,?,?,?)",
                     (slug, title, ch, n, dur))
    fixed = conn.execute("SELECT id FROM exams WHERE slug='fixed'").fetchone()[0]
    for pos, (qid,) in enumerate(conn.execute("SELECT id FROM questions WHERE chapter_no<1000 LIMIT 8").fetchall()):
        conn.execute("INSERT INTO exam_questions VALUES (?,?,?)", (fixed, qid, pos))
    conn.commit()


class World:
    def __init__(self, tmp_path):
        os.environ.update(BOT_PAY_SECRET="k" * 40, SITE_URL="https://example.test")
        self.clock = [T0]
        self.conn = sqlite3.connect(":memory:", check_same_thread=False)
        lock = threading.Lock()
        self.svc = build_service(self.conn, lock, now_func=lambda: self.clock[0])
        self.svc.get_education = EDU.get
        seed(self.conn)
        self.db_path = tmp_path / "site.db"
        self.php = Php(self.db_path)
        self.php.sync({"op": "poll"})
        expected, got = se.export(self.conn, lock, send=self.php.sync)
        assert expected == got
        self.users()
        self.ext = {r[0]: r[1] for r in self.conn.execute("SELECT id, external_id FROM questions")}
        self.site_id = {r["external_id"]: int(r["id"]) for r in self.php.sql("SELECT id, external_id FROM ec_questions")}
        self.bot_exam = dict(self.conn.execute("SELECT slug, id FROM exams").fetchall())
        self.site_exam = {r["slug"]: int(r["id"]) for r in self.php.sql("SELECT id, slug FROM ec_exams")}

    def users(self, **over):
        self.php.sync({"op": "users", "users": [
            {"tg_id": u, "allowed": 1, "edu_level": e["level"], "major_key": e["major"], "edu_title": e["title"],
             **over.get(str(u), {})}
            for u, e in EDU.items()]})

    def q_site(self, bot_qid):
        return self.site_id[self.ext[bot_qid]]

    def mirror(self, attempt_id):
        """همان آزمونِ ربات (سؤال‌ها و ترتیب گزینه‌ها) را در سایت می‌سازد تا پاسخ‌ها یکسان تصحیح شوند."""
        a = dict(zip(("uid", "exam", "title", "ch", "n", "dur", "start", "end", "practice", "neg"), self.conn.execute(
            "SELECT user_id, exam_id, title, chapter_no, total_questions, duration_sec, started_at, deadline_at,"
            " is_practice, negative_marking FROM attempts WHERE id=?", (attempt_id,)).fetchone()))
        slug = {v: k for k, v in self.bot_exam.items()}.get(a["exam"])
        new = self.php.sql(
            "INSERT INTO ec_attempts (uuid, user_id, exam_id, title, chapter_no, total_questions, duration_sec,"
            " started_at, deadline_at, is_practice, negative_marking) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            secrets.token_hex(16), a["uid"], self.site_exam.get(slug), a["title"], a["ch"], a["n"], a["dur"],
            a["start"], a["end"], a["practice"], a["neg"])
        for qid, pos, order in self.conn.execute(
                "SELECT question_id, position, option_order FROM attempt_answers WHERE attempt_id=?", (attempt_id,)):
            self.php.sql("INSERT INTO ec_attempt_answers (attempt_id, question_id, position, option_order)"
                         " VALUES (?,?,?,?)", new, self.q_site(qid), pos, order)
        return new


@pytest.fixture()
def world(tmp_path):
    w = World(tmp_path)
    yield w
    w.php.p.stdin.close()
    w.php.p.wait(5)


def norm(value, drop=("id", "exam_id", "question_id", "coins_awarded", "coins_pending", "coins",
                     "user_id", "last_attempt_at")):
    """شناسه‌ها در دو طرف فرق دارند و سکه در ربات حساب می‌شود؛ بقیه باید دقیقاً یکی باشد."""
    if isinstance(value, dict):
        return {str(k): norm(v, drop) for k, v in value.items() if k not in drop}
    if isinstance(value, list):
        return [norm(v, drop) for v in value]
    if isinstance(value, (bool, type(None), str)):
        return value
    return float(value)


def run_attempt(w, rnd, uid, **params):
    w.clock[0] += rnd.randrange(50, 4000)
    try:
        st = w.svc.start_attempt(uid, **params)
    except ServiceError:
        return None
    a = st["attempt"]
    site = w.mirror(a["id"])
    for q in st["questions"]:
        roll = rnd.random()
        sel = None if roll < 0.25 else rnd.randrange(4)
        mark = rnd.random() < 0.2
        w.clock[0] += rnd.randrange(0, 20)
        if a["is_practice"] and sel is not None and rnd.random() < 0.7:
            mine = w.svc.check_answer(uid, a["id"], q["id"], sel)
            assert norm(w.php.engine(w.clock[0], "check", uid, site, w.q_site(q["id"]), sel)["ok"]) == norm(mine)
            sel = _UNSET                       # قفل شده؛ فقط علامت
        patch = {"marked": mark}
        if sel is not _UNSET:
            patch["selected_index"] = sel
        try:
            w.svc.save_answer(uid, a["id"], q["id"], sel, mark)
            code = None
        except ServiceError as e:
            code = e.code
        assert w.php.engine(w.clock[0], "save", uid, site, w.q_site(q["id"]), patch).get("error") == code
        if code:
            break
    if rnd.random() < 0.2 and not a["is_practice"]:
        w.clock[0] = a["deadline_at"] + 6      # رهاشده و منقضی
    mine = w.svc.finish(uid, a["id"])
    theirs = w.php.engine(w.clock[0], "finish", uid, site)["ok"]
    assert norm(theirs) == norm(mine)
    return mine


def test_percent_is_identical_for_every_possible_score(world):
    from exam_center.service import _round1
    cases, want = [], []
    for total in range(1, 151):
        for correct in range(total + 1):
            for wrong in range(total - correct + 1):
                for neg in (False, True):
                    if not neg and wrong:
                        continue
                    cases.append([correct, wrong, total, neg])
                    want.append(_round1(max(0.0, correct - (wrong / 3.0 if neg else 0)) / total * 100))
    got = []
    for i in range(0, len(cases), 20000):
        got += world.php.send(cmd="percents", cases=cases[i:i + 20000])["ok"]
    assert [c for c, x, y in zip(cases, want, got) if x != y] == []
    assert len(cases) > 500_000


@pytest.mark.parametrize("seed_no", [1, 2, 3])
def test_same_answers_give_same_results_history_and_analysis(world, seed_no):
    w, rnd = world, random.Random(seed_no)
    done = 0
    for i in range(30):
        uid = KON if i % 6 == 5 else UNI
        kind = rnd.choice(["count", "count", "chapters", "negative", "practice", "c1", "all", "mistakes", "marked",
                           "unseen", "fixed"])
        p = {"count": {"count": rnd.choice([5, 10, 20])}, "chapters": {"count": 10, "chapter_nos": [1, 2, 101]},
             "negative": {"count": 10, "negative": True}, "practice": {"count": 8, "practice": True},
             "c1": {"exam_id": w.bot_exam["c1"]}, "all": {"exam_id": w.bot_exam["all"]},
             "mistakes": {"mistakes": True}, "marked": {"marked": True}, "unseen": {"count": 10, "unseen": True},
             "fixed": {"exam_id": w.bot_exam["fixed"]}}[kind]
        done += run_attempt(w, rnd, uid, **p) is not None
    assert done >= 20
    for uid in (UNI, KON):
        now = w.clock[0]
        assert norm(w.php.engine(now, "history", uid, 50)["ok"]) == norm(w.svc.history(uid, 50))
        assert norm(w.php.engine(now, "analysis", uid)["ok"]) == norm(w.svc.analysis(uid))
        mine, theirs = w.svc.meta(uid), w.php.engine(now, "meta", uid)["ok"]
        for key in ("education", "stats", "chapter_stats", "chapters", "catalog", "mistakes_count", "marked_count",
                    "unseen_count", "cancels_left"):
            assert norm(theirs[key]) == norm(mine[key]), key
        assert norm(w.php.engine(now, "listExams", uid)["ok"]) == norm(w.svc.list_exams(uid))


def test_start_rules_match(world):
    w = world
    fa, fx = w.bot_exam, w.site_exam
    cases = [(UNI, {"count": 10}), (UNI, {"count": 2}), (UNI, {"count": 151}), (UNI, {"count": 10, "difficulty": 4}),
             (UNI, {"count": 100, "chapter_no": 1}), (UNI, {"count": 10, "chapter_no": 77}),
             (UNI, {"count": 10, "chapter_nos": [1, 2]}), (UNI, {"count": 10, "chapter_nos": [101, 201, 1]}),
             (UNI, {"count": 10, "chapter_nos": [4]}), (UNI, {"count": 60, "chapter_nos": [1, 2, 4, 101, 201, 99]}),
             (UNI, {"count": 20, "difficulty": 3}), (UNI, {"count": 30, "practice": True}), (UNI, {"exam_id": "c1"}),
             (UNI, {"exam_id": "big"}), (UNI, {"exam_id": "fixed", "practice": True}), (UNI, {"exam_id": "fixed"}),
             (UNI, {"mistakes": True}), (UNI, {"marked": True}), (KON, {"count": 10}), (KON, {"count": 150, "mock": True}),
             (UNI, {"exam_id": "nope"})]
    for uid, params in cases:
        mine_p, site_p = dict(params), dict(params)
        if "exam_id" in params:
            mine_p["exam_id"], site_p["exam_id"] = fa.get(params["exam_id"], 999), fx.get(params["exam_id"], 999)
        try:
            a = w.svc.start_attempt(uid, **mine_p)
        except ServiceError as e:
            assert w.php.engine(T0, "start", uid, site_p).get("error") == e.code, params
            continue
        b = w.php.engine(T0, "start", uid, site_p)["ok"]
        for key in ("title", "total_questions", "duration_sec", "is_practice", "negative_marking", "fixed"):
            assert b["attempt"][key] == a["attempt"][key], (params, key)
        assert b["count_adjusted"] == a["count_adjusted"], params
        if a["attempt"]["fixed"]:
            assert [q["id"] for q in b["questions"]] == [w.q_site(q["id"]) for q in a["questions"]]
        for side, table in ((w.conn.execute, "attempts"), (w.php.sql, "ec_attempts")):
            side(f"DELETE FROM {table} WHERE user_id={uid}")


# ---------------------------------------------------------------- API و امنیت
def login(w, uid):
    token = secrets.token_hex(32)
    w.php.sql("INSERT INTO ec_sessions (token_hash, tg_id, expires_at, last_seen) VALUES (?,?,?,?)",
              hashlib.sha256(token.encode()).hexdigest(), uid, int(time.time()) + 900, int(time.time()))
    csrf = hmac.new(token.encode(), b"csrf", hashlib.sha256).hexdigest()

    def call(method, path, body=None, **over):
        req = {"method": method, "path": path, "query": {}, "body": json.dumps(body or {}), "token": token,
               "csrf": csrf, "fetch_site": "same-origin", "ip": "1.2.3.4", **over}
        return w.php.send(cmd="api", req=req)["ok"]
    return call


def code(reply):
    return reply[0], reply[1].get("error", {}).get("code")


def test_api_security_and_lifecycle(world):
    w = world
    me, other = login(w, UNI), login(w, OTHER)
    assert code(me("GET", "/meta", token="")) == (401, "no_session")
    assert code(me("POST", "/attempts", {"count": 10}, csrf="x")) == (403, "bad_csrf")
    assert code(me("POST", "/attempts", {"count": 10}, fetch_site="cross-site")) == (403, "bad_csrf")
    assert code(me("POST", "/attempts", {"count": "10"})) == (400, "bad_param")
    assert code(me("GET", "/nothing")) == (404, "not_found")

    status, st = me("POST", "/attempts", {"count": 10})
    aid = st["attempt"]["id"]
    qid = st["questions"][0]["id"]
    # کلید و توضیح تا پایان آزمون به مرورگر نمی‌رود
    for reply in (st, me("GET", f"/attempts/{aid}")[1], me("GET", "/meta")[1], me("GET", "/exams")[1]):
        text = json.dumps(reply, ensure_ascii=False)
        assert "SECRET-EXPL" not in text and '"correct":' not in text and "correct_index" not in text
    assert st["answers"] == {} and st["revealed"] == {}
    assert me("POST", "/attempts", {"count": 20})[1]["attempt"]["id"] == aid      # آزمون موازی نمی‌سازد
    for method, path in [("GET", f"/attempts/{aid}"), ("PUT", f"/attempts/{aid}/answers/{qid}"),
                         ("POST", f"/attempts/{aid}/finish"), ("POST", f"/attempts/{aid}/cancel")]:
        assert code(other(method, path, {"selected_index": 1})) == (404, "attempt_not_found")
    assert code(me("POST", f"/attempts/{aid}/check/{qid}", {"selected_index": 1})) == (403, "not_practice")
    assert code(me("GET", f"/attempts/{aid}/result")) == (409, "attempt_open")
    assert code(me("PUT", f"/attempts/{aid}/answers/{qid}", {"selected_index": True})) == (400, "bad_option")
    assert code(me("POST", f"/questions/{qid}/report", {"reason": "key"})) == (404, "question_not_found")

    done = me("POST", f"/attempts/{aid}/finish", {"answers": [{"question_id": qid, "selected_index": 0}]})[1]
    assert done["attempt"]["blank_count"] == 9 and done["attempt"]["coins_pending"] is True
    me("POST", f"/attempts/{aid}/finish")                                           # دوباره: بی‌اثر
    assert me("POST", f"/questions/{qid}/report", {"reason": "key"})[1] == {"ok": True, "duplicate": False}
    assert me("POST", f"/questions/{qid}/report", {"reason": "key"})[1]["duplicate"] is True
    assert sorted(r["kind"] for r in w.php.sql("SELECT kind FROM ec_outbox")) == ["attempt", "report"]
    assert code(me("PUT", f"/attempts/{aid}/answers/{qid}", {"marked": True})) == (409, "attempt_closed")

    assert [code(me("POST", "/attempts", {"count": 10}))[0] for _ in range(8)][-1] == 429


def test_cancel_cap_and_fixed_exam(world):
    w = world
    for i in range(3):
        aid = w.php.engine(T0, "start", UNI, {"count": 10})["ok"]["attempt"]["id"]
        assert w.php.engine(T0, "cancel", UNI, aid)["ok"]["cancels_left"] == 2 - i
    aid = w.php.engine(T0, "start", UNI, {"count": 10})["ok"]["attempt"]["id"]
    assert w.php.engine(T0, "cancel", UNI, aid)["error"] == "cancel_limit"
    assert w.php.engine(T0 + 86400, "start", UNI, {"count": 10})["ok"]["attempt"]["id"] != aid    # قبلی منقضی شد
    aid = w.php.engine(T0, "start", OTHER, {"exam_id": w.site_exam["fixed"]})["ok"]["attempt"]["id"]
    assert w.php.engine(T0, "cancel", OTHER, aid)["error"] == "no_cancel"
    w.php.engine(T0, "finish", OTHER, aid)
    assert w.php.engine(T0, "start", OTHER, {"exam_id": w.site_exam["fixed"]})["error"] == "already_taken"


def test_block_closed_denied_and_sweep(world):
    w = world
    me = login(w, UNI)
    w.users(**{str(UNI): {"exam_blocked": 1}})
    assert code(me("POST", "/attempts", {"count": 10})) == (403, "exam_blocked")
    w.users(**{str(UNI): {"allowed": 0, "reason": "مسدود"}})
    time.sleep(0)
    assert code(me("GET", "/meta")) == (403, "forbidden")
    w.users()
    w.php.sql("INSERT INTO ec_settings (name, value) VALUES ('closed','1')")
    assert code(me("POST", "/attempts", {"count": 10})) == (503, "center_closed")
    w.php.sql("DELETE FROM ec_settings WHERE name='closed'")
    aid = me("POST", "/attempts", {"count": 10})[1]["attempt"]["id"]
    w.php.sql("UPDATE ec_attempts SET deadline_at=? WHERE id=?", int(time.time()) - 60, aid)
    w.php.sync({"op": "poll"})                               # ربات می‌پرسد ← آزمون رهاشده تصحیح می‌شود
    assert w.php.sql("SELECT status FROM ec_attempts WHERE id=?", aid)[0]["status"] == "expired"
    assert len(w.php.sql("SELECT id FROM ec_outbox")) == 1


def test_leaderboard_matches_once_coins_arrive(world):
    w = world
    for uid, coins in [(UNI, 7), (OTHER, 7), (KON, 3)]:
        w.clock[0] = T0
        a = w.svc.start_attempt(uid, count=10)["attempt"]
        site = w.mirror(a["id"])
        w.svc.finish(uid, a["id"])
        w.php.engine(T0, "finish", uid, site)
        w.conn.execute("UPDATE attempts SET coins_awarded=? WHERE id=?", (coins, a["id"]))
        w.php.sql("UPDATE ec_attempts SET coins_awarded=? WHERE id=?", coins, site)
    for uid in (UNI, KON):
        assert w.php.engine(T0 + 10, "leaderboard", uid)["ok"] == w.svc.leaderboard(uid)


def test_real_http_login_and_exam(world):
    w = world
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    server = subprocess.Popen(["php", "-S", f"127.0.0.1:{port}", str(PHP_DIR / "router.php")],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              env={**os.environ, "TEST_DB": str(w.db_path), "SITE_DIR": SITE, "TEST_BASE_URL": base})

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a):
            return None

    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())

    def http(method, path, body=None, headers=None):
        req = urllib.request.Request(base + path, method=method, headers=headers or {},
                                     data=None if body is None else json.dumps(body).encode())
        try:
            with opener.open(req, timeout=10) as r:
                return r.status, r.headers, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.headers, e.read()

    try:
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", port), 0.1).close()
                break
            except OSError:
                time.sleep(0.05)
        url = sa.login_url(UNI)
        status, headers, _ = http("POST", url.replace("https://example.test", ""))
        assert status == 303
        cookie = headers["Set-Cookie"].split(";")[0]
        status, headers, raw = http("GET", "/exam/api/meta", headers={"Cookie": cookie})
        meta = json.loads(raw)
        assert status == 200 and headers["Cache-Control"] == "no-store"
        h = {"Cookie": cookie, "X-CSRF-Token": meta["csrf"], "Content-Type": "application/json"}
        status, _, raw = http("POST", "/exam/api/attempts", {"count": 10}, h)
        st = json.loads(raw)
        assert status == 200 and len(st["questions"]) == 10
        aid, qid = st["attempt"]["id"], st["questions"][0]["id"]
        assert http("PUT", f"/exam/api/attempts/{aid}/answers/{qid}", {"selected_index": 2}, h)[0] == 200
        status, _, raw = http("POST", f"/exam/api/attempts/{aid}/finish", {}, h)
        assert status == 200 and json.loads(raw)["attempt"]["blank_count"] == 9
    finally:
        server.terminate()
        server.wait(5)
