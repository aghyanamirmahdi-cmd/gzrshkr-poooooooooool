import sqlite3
import threading

import pytest

import coins
from exam_center import build_service
from exam_center.service import ServiceError
from exam_center.admin_panel import (blocked_users, export_coin_history, set_blocked, suspicious_attempts, auto_from, auto_pay, set_auto_pay, broadcast, daily_report, hardest_questions, idle_participants, last_week,
                                     participants, pay_week, week_paid, week_winners)
from exam_center.qbank import commit, validate


def make():
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.row_factory = sqlite3.Row
    lock = threading.Lock()
    service = build_service(conn, lock)
    rows, _ = validate([{"question": f"question number {i} text?", "options": list("abcd"),
                         "correct_option": 1, "chapter_no": 1} for i in range(10)])
    commit(conn, lock, rows)
    return conn, lock, service


def play(conn, service, uid):
    """یک آزمون با همه‌ی پاسخ‌های درست."""
    exam = [e for e in service.list_exams(uid) if e["chapter_no"] == 1][0]
    aid = service.start_attempt(uid, exam_id=exam["id"])["attempt"]["id"]
    for r in conn.execute("SELECT aa.question_id, aa.option_order, q.correct_index FROM attempt_answers aa "
                          "JOIN questions q ON q.id=aa.question_id WHERE aa.attempt_id=?", (aid,)).fetchall():
        import json
        picked = json.loads(r["option_order"]).index(r["correct_index"])
        service.save_answer(uid, aid, r["question_id"], picked)
    service.finish(uid, aid)
    return conn.execute("SELECT coins_awarded, correct_count FROM attempts WHERE id=?", (aid,)).fetchone()


def test_coin_rules_apply_to_new_attempts():
    conn, lock, service = make()
    for key, value in (("rule_per_correct", 3), ("rule_bonus_100", 7), ("rule_daily_cap", 500)):
        coins.set_rule(conn, lock, key, value)
    got = play(conn, service, 1)
    assert got["coins_awarded"] == got["correct_count"] * 3 + 7
    coins.set_rule(conn, lock, "rule_daily_cap", 0)
    assert play(conn, service, 2)["coins_awarded"] == 0
    with pytest.raises(coins.CoinError):
        coins.set_rule(conn, lock, "rule_per_correct", 1001)


def test_hardest_and_broadcast():
    conn, lock, service = make()
    for uid in (1, 2):
        play(conn, service, uid)
    assert hardest_questions(conn, lock, min_answers=1) == []      # همه درست
    qid = conn.execute("SELECT question_id FROM attempt_answers LIMIT 1").fetchone()[0]
    conn.execute("UPDATE attempt_answers SET is_correct=0 WHERE question_id=?", (qid,))
    assert [(r[0], r[3], r[4]) for r in hardest_questions(conn, lock, min_answers=2)] == [(qid, 2, 100)]
    assert hardest_questions(conn, lock, min_answers=3) == []

    class Bot:
        def send_message(self, uid, text, **_):
            if uid == 2:
                raise RuntimeError("blocked")
            assert "&lt;b&gt;" in text

    assert participants(conn, lock) == [1, 2]
    assert broadcast(Bot(), [1, 2], "<b>", pause=0) == (1, 1)


def add_attempt(conn, uid, coins_won, when):
    conn.execute("INSERT INTO attempts (user_id, total_questions, duration_sec, started_at, deadline_at, finished_at, "
                 "status, coins_awarded) VALUES (?,5,60,?,?,?,'submitted',?)", (uid, when, when, when, coins_won))


def test_weekly_prize_pays_once_with_ties():
    from exam_center import config as cfg
    conn, lock, _ = make()
    week = last_week()
    inside = week * 86400 - cfg.DAY_OFFSET_SEC + 100
    for uid, won in ((1, 9), (2, 9), (3, 4), (4, 1)):
        add_attempt(conn, uid, won, inside)
    add_attempt(conn, 5, 50, inside + 7 * 86400)            # هفته‌ی جاری حساب نمی‌شود
    assert week_winners(conn, lock, week) == []             # بدون جایزه
    for n, prize in ((1, 30), (2, 20), (3, 10)):
        coins.set_rule(conn, lock, f"rule_week_{n}", prize)
    assert [(r, u, p) for r, u, _, p in week_winners(conn, lock, week)] == [(1, 1, 30), (1, 2, 30), (3, 3, 10)]
    assert len(pay_week(conn, lock, week, by=9)) == 3
    assert pay_week(conn, lock, week, by=9) == [] and week_paid(conn, lock, week)
    assert [coins.balance(conn, lock, u) for u in (1, 2, 3, 4)] == [30, 30, 10, 0]


def test_report_and_idle():
    conn, lock, _ = make()
    now = 1_800_000_000
    add_attempt(conn, 1, 3, now)
    add_attempt(conn, 2, 0, now - 10 * 86400)
    rows = daily_report(conn, lock, now=now)
    assert len(rows) == 7 and rows[0][1:3] == (1, 1) and sum(r[1] for r in rows) == 1
    assert idle_participants(conn, lock, now=now) == [2]


def test_auto_pay_toggle_and_catch_up():
    from exam_center import config as cfg
    conn, lock, _ = make()
    now = 1_800_000_000
    week = last_week(now)
    start = lambda w: w * 86400 - cfg.DAY_OFFSET_SEC + 100
    coins.set_rule(conn, lock, "rule_week_1", 30)
    add_attempt(conn, 1, 9, start(week))                    # هفته‌ی قبل از روشن کردن
    add_attempt(conn, 2, 9, start(week + 7))
    add_attempt(conn, 3, 9, start(week + 14))
    assert auto_pay(conn, lock, now=now) == []              # خاموش
    set_auto_pay(conn, lock, True, now=now)
    assert auto_pay(conn, lock, now=now) == []              # هفته‌ی قبل خودکار داده نمی‌شود
    later = now + 14 * 86400                                # دو هفته خاموشیِ ربات جبران می‌شود
    set_auto_pay(conn, lock, True, now=later)               # روشن کردنِ دوباره چیزی را جا نمی‌اندازد
    assert [w for w, _ in auto_pay(conn, lock, now=later)] == [week + 7, week + 14]
    assert auto_pay(conn, lock, now=later) == []
    assert [coins.balance(conn, lock, u) for u in (1, 2, 3)] == [0, 30, 30]
    set_auto_pay(conn, lock, False)
    assert auto_from(conn, lock) is None


def test_block_suspicious_and_coin_export():
    conn, lock, service = make()
    play(conn, service, 1)                                   # همه درست و آنی
    now = int(service.now())
    assert [r[0] for r in suspicious_attempts(conn, lock, now=now)] == [1]
    coins.adjust(conn, lock, 1, 3, by=9)
    assert export_coin_history(conn, lock)[:2] == b"PK"

    set_blocked(conn, lock, 1, True)
    with pytest.raises(ServiceError):
        play(conn, service, 1)
    assert blocked_users(conn, lock) == [1] and participants(conn, lock) == []
    conn.execute("INSERT OR REPLACE INTO exam_settings VALUES ('coin_value','10'), ('coin_sell_on','1')")
    conn.execute("CREATE TABLE wallet_tx (user_id INTEGER, kind TEXT, ref TEXT, created_at TEXT)")
    with pytest.raises(coins.CoinError, match="مسدود"):
        coins.convert(conn, lock, None, "2026-12-23", 1, "sell", 1, 10)

    set_blocked(conn, lock, 1, False)
    assert play(conn, service, 1) and blocked_users(conn, lock) == []
