import sqlite3
import threading

import pytest

from exam_center import build_service
from exam_center.admin_panel import adjust_coins, center_stats, export_results, remove_attempt, set_flag
from exam_center.jame import create_exam
from exam_center.qbank import commit, validate
from exam_center.service import ServiceError


def test_panel_actions():
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.row_factory = sqlite3.Row
    lock = threading.Lock()
    service = build_service(conn, lock)
    rows, _ = validate([{"question": f"question number {i} text?", "options": list("abcd"),
                         "correct_option": 1, "chapter_no": 1} for i in range(12)])
    commit(conn, lock, rows)
    ready = [e for e in service.list_exams(1) if e["chapter_no"] == 1][0]
    set_flag(conn, lock, "hide_ch:1", True)
    assert not [e for e in service.list_exams(1) if e["chapter_no"] == 1]
    with pytest.raises(ServiceError):
        service.start_attempt(1, exam_id=ready["id"])
    set_flag(conn, lock, "hide_ch:1", False)

    eid = create_exam(conn, lock, "j", 10, [1, 2])
    conn.execute("UPDATE exams SET is_active=1 WHERE id=?", (eid,))
    set_flag(conn, lock, "closed", True)
    with pytest.raises(ServiceError):
        service.start_attempt(1, exam_id=eid)
    set_flag(conn, lock, "closed", False)
    aid = service.start_attempt(1, exam_id=eid)["attempt"]["id"]
    set_flag(conn, lock, "closed", True)
    assert service.start_attempt(1, exam_id=eid)["resumed"]          # آزمون در جریان ادامه دارد
    set_flag(conn, lock, "closed", False)
    service.finish(1, aid)
    assert center_stats(conn, lock)["total"] == 1
    assert export_results(conn, lock, eid)[:2] == b"PK"
    assert adjust_coins(conn, lock, 1, 7) == 7 and adjust_coins(conn, lock, 1, -99) == 0
    assert remove_attempt(conn, lock, aid) and not remove_attempt(conn, lock, aid)
    assert conn.execute("SELECT total_attempts FROM exam_user_stats").fetchone()[0] == 0
    assert service.start_attempt(1, exam_id=eid)["resumed"] is False
