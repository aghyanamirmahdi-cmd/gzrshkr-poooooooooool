import io
import sqlite3
import threading

from openpyxl import Workbook, load_workbook

from exam_center import backup, build_service
from exam_center.qbank import commit, validate


def make():
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.row_factory = sqlite3.Row
    lock = threading.Lock()
    build_service(conn, lock)

    def run(sql, params=(), fetchall=False):
        cur = conn.execute(sql, params)
        conn.commit()
        return cur.fetchall() if fetchall else None

    return conn, lock, run


def test_text_starting_with_equals_survives_backup():
    conn, lock, run = make()
    rows, _ = validate([{"question": "which expression is right?", "options": ["=PV/nT", "b", "c", "d"],
                         "correct_option": 1, "chapter_no": 1}])
    commit(conn, lock, rows)
    wb, buf = Workbook(), io.BytesIO()
    backup.add_sheets(wb, run)
    wb.save(buf)
    conn2, _, run2 = make()
    backup.restore_sheets(load_workbook(buf), True, run2)
    assert conn2.execute("SELECT option_1 FROM questions").fetchone()[0] == "=PV/nT"
