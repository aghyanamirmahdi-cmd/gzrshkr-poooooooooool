# -*- coding: utf-8 -*-
import json
import sqlite3
import threading

from exam_center import build_service, site_export as se


def _db():
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.row_factory = sqlite3.Row
    lock = threading.Lock()
    build_service(conn, lock)
    for i in range(450):
        conn.execute("INSERT INTO questions (external_id, chapter_no, text, option_1, option_2, option_3, option_4, "
                     "correct_index) VALUES (?,?,?,?,?,?,?,0)", (f"T-{i}", i % 3, "متن " * 50, "a", "b", "c", "d"))
    conn.execute("INSERT INTO exam_settings VALUES ('coin_value','9')")
    conn.execute("INSERT INTO exam_settings VALUES ('hide_ch:1','1')")
    conn.commit()
    return conn, lock


def test_export_sends_everything_in_small_chunks_and_keeps_money_settings_home():
    conn, lock = _db()
    sent = []

    def send(p):
        sent.append(p)
        return {"counts": {}}

    want, _ = se.export(conn, lock, send=send)
    assert sent[0]["op"] == "begin" and sent[-1]["op"] == "finish"
    assert len({p["run"] for p in sent}) == 1
    rows = [p for p in sent if p["op"] == "rows"]
    assert all(len(json.dumps(p, ensure_ascii=False).encode()) < 600_000 and len(p["rows"]) <= 200 for p in rows)
    assert sum(len(p["rows"]) for p in rows if p["table"] == "questions") == want["questions"] == 450
    keys = {r["key"] for p in rows if p["table"] == "settings" for r in p["rows"]}
    assert "hide_ch:1" in keys and "coin_value" not in keys


def test_report_flags_a_mismatch():
    want = {k: 1 for k in se.LABELS}
    assert se.report(want, dict(want)).startswith("✅")
    assert se.report(want, dict(want, exams=0)).startswith("⚠️")
