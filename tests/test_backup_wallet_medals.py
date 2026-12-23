import io
import os
import sqlite3
import tempfile

from openpyxl import Workbook, load_workbook

# wallet و medals هنگام import به bot_core نیاز دارند؛ توکن ساختگی و دیتابیس موقت
os.environ.setdefault("BOT_TOKEN", "1:test")
os.environ.setdefault("DB_PATH", os.path.join(tempfile.mkdtemp(), "test.db"))

import medals
import wallet

TABLES = list(wallet._TABLES) + list(medals._TABLES)
# مقدارهایی که در داده‌ی واقعی هیچ‌وقت خالی نیستند
FILLED = {"medal_key": "k", "ym": "2026-12", "status": "ok"}


def make(monkeypatch):
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row

    def run(sql, params=(), fetchone=False, fetchall=False, **_):
        cur = conn.execute(sql, params)
        conn.commit()
        if fetchone:
            return cur.fetchone()
        return cur.fetchall() if fetchall else cur.lastrowid

    for module in (wallet, medals):
        monkeypatch.setattr(module, "db_exec", run)
        module.init_tables()
    return conn


def dump(conn):
    return {t: [tuple(r) for r in conn.execute(f"SELECT * FROM {t}")] for t in TABLES}


def test_round_trip_keeps_empty_text(monkeypatch):
    source = make(monkeypatch)
    for table in TABLES:
        info = source.execute(f"PRAGMA table_info({table})").fetchall()
        values = [FILLED.get(r["name"], "") if r["type"] == "TEXT" and r["dflt_value"] != "NULL"
                  else None if r["dflt_value"] == "NULL" else 1 for r in info]
        source.execute(f"INSERT INTO {table} VALUES ({','.join('?' * len(info))})", values)
    book, buf = Workbook(), io.BytesIO()
    wallet.add_sheets(book)
    medals.add_sheets(book)
    book.save(buf)
    expected = dump(source)
    for merge in (True, False):
        target = make(monkeypatch)
        loaded = load_workbook(io.BytesIO(buf.getvalue()))
        wallet.restore_sheets(loaded, merge)
        medals.restore_sheets(loaded, merge)
        assert dump(target) == expected
