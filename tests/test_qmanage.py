import sqlite3
import threading

from exam_center import build_service
from exam_center.jame import create_exam
from exam_center.qbank import commit, validate
from exam_center.qmanage import (delete_question, find_questions, get_question, restore_question, update_question)


def _setup():
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.row_factory = sqlite3.Row
    lock = threading.Lock()
    service = build_service(conn, lock)
    rows, errs = validate([{"id": f"T-{i}", "question": f"question number {i} text?", "options": list("abcd"),
                            "correct_option": 1, "chapter_no": 1} for i in range(4)])
    assert not errs
    commit(conn, lock, rows)
    return conn, lock, service, rows


def test_edit_and_validation():
    conn, lock, _, _ = _setup()
    assert update_question(conn, lock, 1, "text", "an edited question text?") == ""
    assert update_question(conn, lock, 1, "correct_index", 2) == ""
    assert update_question(conn, lock, 1, "chapter_no", "۴") == ""
    q = get_question(conn, lock, 1)
    assert (q["text"], q["correct_index"], q["chapter_no"]) == ("an edited question text?", 2, 4)
    assert update_question(conn, lock, 1, "option_1", "b")          # گزینه‌ی تکراری
    assert update_question(conn, lock, 1, "chapter_no", "999")
    assert update_question(conn, lock, 2, "external_id", "x")


def test_delete_survives_reimport_and_restores():
    conn, lock, service, rows = _setup()
    eid = create_exam(conn, lock, "j", 10, [1, 2])
    conn.execute("UPDATE exams SET is_active=1 WHERE id=?", (eid,))
    assert delete_question(conn, lock, 1)
    assert not delete_question(conn, lock, 1)
    # مثل autoload (only_new): سوال حذف‌شده برنمی‌گردد
    from exam_center.import_questions import upsert_questions
    upsert_questions(conn, rows, only_new=True)
    assert get_question(conn, lock, 1)["is_active"] == 0
    assert find_questions(conn, lock)[0] == 3
    assert find_questions(conn, lock, deleted=True)[0] == 1
    assert [e for e in service.list_exams(1) if e["id"] == eid][0]["pool"] == 1
    assert len(service.start_attempt(1, exam_id=eid)["questions"]) == 1
    assert restore_question(conn, lock, 1)
    assert get_question(conn, lock, 1)["is_active"] == 1


def test_owner_reupload_undeletes():
    conn, lock, _, rows = _setup()
    delete_question(conn, lock, 1)
    commit(conn, lock, rows)
    assert find_questions(conn, lock, deleted=True)[0] == 0
    assert get_question(conn, lock, 1)["is_active"] == 1


def test_bulk_filters_and_excel_roundtrip():
    from exam_center.qbank import parse_file
    from exam_center.qmanage import bank_summary, bulk, export_xlsx, matching_ids
    conn, lock, _, _ = _setup()
    assert bulk(conn, lock, [1, 2], "off") == 2
    assert matching_ids(conn, lock, status="off") == [1, 2]
    assert bulk(conn, lock, [1, 2, 3], "d3") == 3
    assert matching_ids(conn, lock, difficulty=3, status="on") == [3]
    assert bulk(conn, lock, [4], "del") == 1
    assert bulk(conn, lock, [4], "on") == 0                 # حذف‌شده فعال نمی‌شود
    x = bank_summary(conn, lock)
    assert (x["active"], x["inactive"], x["deleted"]) == (1, 2, 1)
    before = [dict(get_question(conn, lock, i)) for i in (1, 2, 3)]
    rows, errs = validate(parse_file("x.xlsx", export_xlsx(conn, lock, [1, 2, 3]), {}))
    assert not errs
    stats, new = commit(conn, lock, rows)
    assert not new and stats["inserted"] == 0
    for old in before:
        now = get_question(conn, lock, old["id"])
        for k in ("external_id", "text", "chapter_no", "difficulty", "correct_index", "option_4"):
            assert now[k] == old[k]
