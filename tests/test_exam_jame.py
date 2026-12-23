import sqlite3
import threading

from exam_center import build_service
from exam_center.jame import import_for_exam
from exam_center.qbank import commit, validate


def test_jame_reupload_stays_hidden():
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.row_factory = sqlite3.Row
    lock = threading.Lock()
    service = build_service(conn, lock)
    rows, _ = validate([{"question": f"question number {i} text?", "options": list("abcd"),
                         "correct_option": 1, "chapter_no": 99} for i in range(12)])
    for _ in range(2):
        import_for_exam(conn, lock, rows)
        assert conn.execute("SELECT COUNT(*) FROM questions WHERE is_active=1").fetchone()[0] == 0
        assert service.list_exams(1) == []


def test_review_does_not_change_best_percent():
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.row_factory = sqlite3.Row
    lock = threading.Lock()
    service = build_service(conn, lock)
    rows, _ = validate([{"question": f"question number {i} text?", "options": list("abcd"),
                         "correct_option": 1, "chapter_no": 1} for i in range(3)])
    commit(conn, lock, rows)

    def run(all_correct, **kw):
        state = service.start_attempt(1, **kw)
        aid = state["attempt"]["id"]
        for n, q in enumerate(state["questions"]):
            ok = q["options"].index("a")
            service.save_answer(1, aid, q["id"], ok if all_correct or n == 0 else (ok + 1) % 4)
        service.finish(1, aid)
        return service.meta(1)["stats"]["best_percent"]

    assert run(False, count=3) == 33.3
    assert run(True, mistakes=True) == 33.3


def test_chapter_exam_title_follows_chapter_name():
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.row_factory = sqlite3.Row
    lock = threading.Lock()
    service = build_service(conn, lock)
    for start, title in ((0, ""), (10, "غشای سلول")):
        rows, _ = validate([{"question": f"question number {i} text?", "options": list("abcd"), "correct_option": 1,
                             "chapter_no": 4, "chapter_title": title} for i in range(start, start + 10)])
        commit(conn, lock, rows)
    assert all("غشای سلول" in e["title"] for e in service.list_exams(1, chapter_no=4))


def test_manage_comprehensive_exam():
    from exam_center.jame import (copy_exam, create_exam, exam_question_ids, rename_exam, set_duration,
                                  set_questions)
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.row_factory = sqlite3.Row
    lock = threading.Lock()
    service = build_service(conn, lock)
    rows, _ = validate([{"question": f"question number {i} text?", "options": list("abcd"),
                         "correct_option": 1, "chapter_no": 1} for i in range(3)])
    commit(conn, lock, rows)
    eid = create_exam(conn, lock, "old", 10, [1, 2])
    assert rename_exam(conn, lock, eid, "new") and not rename_exam(conn, lock, eid, "  ")
    assert set_duration(conn, lock, eid, "۴۵") and not set_duration(conn, lock, eid, "999")
    assert set_questions(conn, lock, eid, []) and set_questions(conn, lock, eid, [3, 1]) == ""
    assert exam_question_ids(conn, lock, eid) == [3, 1]
    conn.execute("UPDATE exams SET is_active=1 WHERE id=?", (eid,))
    service.start_attempt(1, exam_id=eid)
    assert set_questions(conn, lock, eid, [1])                # قفل بعد از شرکت
    assert exam_question_ids(conn, lock, eid) == [3, 1]
    new = copy_exam(conn, lock, eid)
    assert exam_question_ids(conn, lock, new) == [3, 1]
    assert set_questions(conn, lock, new, [2]) == ""
    got = conn.execute("SELECT title, duration_sec, question_count, is_active FROM exams WHERE id=?", (new,)).fetchone()
    assert tuple(got) == ("new (کپی)", 2700, 1, 0)
