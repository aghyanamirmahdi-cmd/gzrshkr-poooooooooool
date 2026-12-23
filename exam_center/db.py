# -*- coding: utf-8 -*-
"""لایه‌ی دسترسی به دیتابیس.

ربات فعلی یک اتصال sqlite مشترک (check_same_thread=False) و یک db_lock دارد.
این کلاس همان اتصال و همان قفل را می‌گیرد تا با بقیه‌ی ربات تداخل (database is locked) پیش نیاید.
نکته: db_lock از نوع threading.Lock است (غیربازگشتی)؛ پس داخل tx() هرگز
توابع دیگر ربات (db_exec، wallet.add_balance و ...) را صدا نزنید.
"""
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable, List, Optional

SCHEMA_PATH = Path(__file__).with_name("schema.sql")


class Db:
    def __init__(self, conn: sqlite3.Connection, lock: threading.Lock):
        self.conn = conn
        self.lock = lock

    # ---------- ساخت جداول ----------
    def init_schema(self) -> None:
        sql = SCHEMA_PATH.read_text(encoding="utf-8")
        with self.lock:
            self.conn.executescript(sql)
            # دیتابیس‌های قبلی: CREATE IF NOT EXISTS ستون تازه اضافه نمی‌کند
            have = {r[1] for r in self.conn.execute("PRAGMA table_info(attempts)").fetchall()}
            for col in ("is_practice", "negative_marking"):
                if col not in have:
                    self.conn.execute(f"ALTER TABLE attempts ADD COLUMN {col} INTEGER NOT NULL DEFAULT 0")
            self.conn.commit()

    # ---------- خواندن ----------
    def one(self, sql: str, params: Iterable[Any] = ()) -> Optional[sqlite3.Row]:
        with self.lock:
            cur = self.conn.cursor()
            cur.row_factory = sqlite3.Row
            return cur.execute(sql, tuple(params)).fetchone()

    def all(self, sql: str, params: Iterable[Any] = ()) -> List[sqlite3.Row]:
        with self.lock:
            cur = self.conn.cursor()
            cur.row_factory = sqlite3.Row
            return cur.execute(sql, tuple(params)).fetchall()

    # ---------- نوشتن ----------
    def run(self, sql: str, params: Iterable[Any] = ()) -> int:
        """اجرای یک دستور نوشتن؛ تعداد ردیف تغییریافته را برمی‌گرداند."""
        with self.lock:
            cur = self.conn.cursor()
            try:
                cur.execute(sql, tuple(params))
                self.conn.commit()
                return cur.rowcount
            except Exception:
                self.conn.rollback()
                raise

    @contextmanager
    def tx(self):
        """تراکنش اتمیک؛ قفل تا پایان بلاک نگه داشته می‌شود."""
        with self.lock:
            cur = self.conn.cursor()
            cur.row_factory = sqlite3.Row
            try:
                cur.execute("BEGIN IMMEDIATE")
            except sqlite3.OperationalError:
                # اگر تراکنش دیگری از قبل باز است (اتصال مشترک)، همان را ادامه بده
                pass
            try:
                yield cur
                self.conn.commit()
            except Exception:
                self.conn.rollback()
                raise
