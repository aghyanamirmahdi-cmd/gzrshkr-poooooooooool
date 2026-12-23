# -*- coding: utf-8 -*-
"""SQLite storage for one independent shop bot."""

import json
import os
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path


DEFAULTS = {
    "shop_name": "فروشگاه من",
    "welcome_text": "به فروشگاه ما خوش آمدید 🌿",
    "about_text": "برای راهنمایی بیشتر با پشتیبانی در ارتباط باشید.",
    "support_text": "",
    "logo_file_id": "",
    "banner_file_id": "",
    "brand_color": "#C66B4E",
    "currency": "تومان",
    "page_size": "12",
    "shipping_default": "پست پیشتاز",
    "backup_interval_min": "180",
    "last_backup_ts": "0",
    "maintenance": "0",
    "card_number": "",
    "card_holder": "",
    "payment_instructions": "بعد از واریز، تصویر واضح فیش را در همین گفت‌وگو ارسال کنید.",
    "backup_chat_id": "",
    "gift_wrap_price": "",     # خالی = غیرفعال، ۰ = رایگان
    "first_order_percent": "0",
    "loyalty_percent": "0",    # مشتری با حداقل ۳ سفارش تأییدشده
    "wheel_max_percent": "0",  # سقف جایزه‌ی گردونه؛ ۰ = خاموش
    "free_shipping_min": "0",  # ۰ = غیرفعال
}


class ShopDB:
    def __init__(self, path=None):
        self.path = str(path or os.getenv("DB_PATH", "shop.db"))
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path, check_same_thread=False, timeout=30)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.execute("PRAGMA busy_timeout=30000")
        self.lock = threading.RLock()

    def init(self):
        with self.lock:
            self.conn.executescript("""
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY, value TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS categories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL UNIQUE,
                sort_order INTEGER NOT NULL DEFAULT 0,
                active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS products (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                category_id INTEGER REFERENCES categories(id) ON DELETE SET NULL,
                price INTEGER NOT NULL CHECK(price >= 0),
                compare_price INTEGER NOT NULL DEFAULT 0 CHECK(compare_price >= 0),
                stock INTEGER NOT NULL DEFAULT 0 CHECK(stock >= 0),
                active INTEGER NOT NULL DEFAULT 1,
                featured INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS ix_products_category_active ON products(category_id, active, id DESC);
            CREATE INDEX IF NOT EXISTS ix_products_featured ON products(featured, active, id DESC);
            CREATE TABLE IF NOT EXISTS product_gift_tags (
                product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
                kind TEXT NOT NULL,
                value TEXT NOT NULL,
                PRIMARY KEY(product_id,kind,value)
            );
            CREATE INDEX IF NOT EXISTS ix_product_gift_tags_lookup ON product_gift_tags(kind,value,product_id);
            CREATE TABLE IF NOT EXISTS gift_keywords (
                kind TEXT NOT NULL,
                value TEXT NOT NULL,
                phrase TEXT NOT NULL,
                disabled INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY(kind,value,phrase)
            );
            CREATE TABLE IF NOT EXISTS product_images (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
                file_id TEXT NOT NULL,
                file_unique_id TEXT NOT NULL DEFAULT '',
                sort_order INTEGER NOT NULL DEFAULT 0,
                UNIQUE(product_id, file_unique_id)
            );
            CREATE INDEX IF NOT EXISTS ix_product_images_product ON product_images(product_id, sort_order, id);
            CREATE TABLE IF NOT EXISTS variants (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
                title TEXT NOT NULL,
                color TEXT NOT NULL DEFAULT '',
                size TEXT NOT NULL DEFAULT '',
                sku TEXT NOT NULL DEFAULT '',
                price_delta INTEGER NOT NULL DEFAULT 0,
                stock INTEGER NOT NULL DEFAULT 0 CHECK(stock >= 0),
                active INTEGER NOT NULL DEFAULT 1
            );
            CREATE INDEX IF NOT EXISTS ix_variants_product ON variants(product_id, active, id);
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                username TEXT NOT NULL DEFAULT '',
                first_name TEXT NOT NULL DEFAULT '',
                phone TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                last_seen TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS carts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL UNIQUE REFERENCES users(user_id) ON DELETE CASCADE,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS cart_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                cart_id INTEGER NOT NULL REFERENCES carts(id) ON DELETE CASCADE,
                product_id INTEGER NOT NULL REFERENCES products(id),
                variant_id INTEGER REFERENCES variants(id) ON DELETE SET NULL,
                quantity INTEGER NOT NULL CHECK(quantity > 0),
                UNIQUE(cart_id, product_id, variant_id)
            );
            CREATE TABLE IF NOT EXISTS stock_alerts (
                user_id INTEGER NOT NULL,
                product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
                PRIMARY KEY (user_id, product_id)
            );
            CREATE TABLE IF NOT EXISTS reviews (
                user_id INTEGER NOT NULL,
                product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
                rating INTEGER NOT NULL CHECK(rating BETWEEN 1 AND 5),
                comment TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (user_id, product_id)
            );
            CREATE TABLE IF NOT EXISTS favorites (
                user_id INTEGER NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
                product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY(user_id, product_id)
            );
            CREATE TABLE IF NOT EXISTS coupons (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                code TEXT NOT NULL UNIQUE,
                kind TEXT NOT NULL CHECK(kind IN ('percent','fixed')),
                amount INTEGER NOT NULL CHECK(amount > 0),
                min_total INTEGER NOT NULL DEFAULT 0,
                max_uses INTEGER NOT NULL DEFAULT 0,
                used_count INTEGER NOT NULL DEFAULT 0,
                starts_at TEXT NOT NULL DEFAULT '',
                ends_at TEXT NOT NULL DEFAULT '',
                active INTEGER NOT NULL DEFAULT 1
            );
            CREATE TABLE IF NOT EXISTS shipping_methods (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL UNIQUE,
                cost INTEGER NOT NULL DEFAULT 0 CHECK(cost >= 0),
                active INTEGER NOT NULL DEFAULT 1,
                sort_order INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL REFERENCES users(user_id),
                status TEXT NOT NULL DEFAULT 'awaiting_payment',
                payment_status TEXT NOT NULL DEFAULT 'awaiting_receipt',
                subtotal INTEGER NOT NULL DEFAULT 0,
                discount INTEGER NOT NULL DEFAULT 0,
                shipping_cost INTEGER NOT NULL DEFAULT 0,
                total INTEGER NOT NULL DEFAULT 0,
                coupon_code TEXT NOT NULL DEFAULT '',
                receiver_name TEXT NOT NULL DEFAULT '',
                phone TEXT NOT NULL DEFAULT '',
                address TEXT NOT NULL DEFAULT '',
                postal_code TEXT NOT NULL DEFAULT '',
                shipping_title TEXT NOT NULL DEFAULT '',
                idempotency_key TEXT NOT NULL,
                note TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(user_id, idempotency_key)
            );
            CREATE INDEX IF NOT EXISTS ix_orders_user_created ON orders(user_id, created_at DESC);
            CREATE INDEX IF NOT EXISTS ix_orders_admin_status ON orders(status, payment_status, id DESC);
            CREATE TABLE IF NOT EXISTS order_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
                product_id INTEGER NOT NULL,
                variant_id INTEGER,
                product_title TEXT NOT NULL,
                variant_title TEXT NOT NULL DEFAULT '',
                unit_price INTEGER NOT NULL,
                quantity INTEGER NOT NULL,
                line_total INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS receipts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
                user_id INTEGER NOT NULL,
                file_id TEXT NOT NULL,
                file_unique_id TEXT NOT NULL UNIQUE,
                status TEXT NOT NULL DEFAULT 'pending',
                reviewed_by INTEGER,
                reviewed_at TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS idempotency (
                user_id INTEGER NOT NULL,
                request_key TEXT NOT NULL,
                order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY(user_id, request_key)
            );
            CREATE TABLE IF NOT EXISTS audit_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                actor_id INTEGER NOT NULL,
                action TEXT NOT NULL,
                object_type TEXT NOT NULL DEFAULT '',
                object_id INTEGER NOT NULL DEFAULT 0,
                details TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS gift_reminders (
                id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, name TEXT NOT NULL,
                month INTEGER NOT NULL, day INTEGER NOT NULL, answers TEXT NOT NULL, sent_year INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS abuse_reports (
                id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,
                text TEXT NOT NULL, created_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS chat_state (
                user_id INTEGER PRIMARY KEY,
                state TEXT NOT NULL DEFAULT '',
                data TEXT NOT NULL DEFAULT '{}',
                updated_at REAL NOT NULL DEFAULT 0
            );
            """)
            cols = {r[1] for r in self.conn.execute("PRAGMA table_info(orders)")}
            if "gift_wrap_cost" not in cols:
                self.conn.execute("ALTER TABLE orders ADD COLUMN gift_wrap_cost INTEGER NOT NULL DEFAULT 0")
            if "gift_wrap" not in cols:
                self.conn.execute("ALTER TABLE orders ADD COLUMN gift_wrap INTEGER NOT NULL DEFAULT 0")
            if "gift_message" not in cols:
                self.conn.execute("ALTER TABLE orders ADD COLUMN gift_message TEXT NOT NULL DEFAULT ''")
            for k, v in DEFAULTS.items():
                self.conn.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)", (k, v))
            self.conn.execute("INSERT OR IGNORE INTO shipping_methods(title,cost,sort_order) VALUES('پست پیشتاز',45000,1)")
            self.conn.execute("INSERT OR IGNORE INTO shipping_methods(title,cost,sort_order) VALUES('پیک شهری',65000,2)")
            self.conn.commit()

    def one(self, sql, params=()):
        with self.lock:
            return self.conn.execute(sql, params).fetchone()

    def all(self, sql, params=()):
        with self.lock:
            return self.conn.execute(sql, params).fetchall()

    def execute(self, sql, params=()):
        with self.lock:
            cur = self.conn.execute(sql, params)
            self.conn.commit()
            return cur.lastrowid

    @contextmanager
    def transaction(self, immediate=True):
        with self.lock:
            self.conn.execute("BEGIN IMMEDIATE" if immediate else "BEGIN")
            try:
                yield self.conn
                self.conn.commit()
            except Exception:
                self.conn.rollback()
                raise

    def setting(self, key, default=""):
        row = self.one("SELECT value FROM settings WHERE key=?", (key,))
        return row["value"] if row else default

    def set_setting(self, key, value):
        self.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                     (str(key), "" if value is None else str(value)))

    def set_state(self, user_id, state, data=None):
        payload = json.dumps(data or {}, ensure_ascii=False)
        self.execute(
            "INSERT INTO chat_state(user_id,state,data,updated_at) VALUES(?,?,?,?) "
            "ON CONFLICT(user_id) DO UPDATE SET state=excluded.state,data=excluded.data,updated_at=excluded.updated_at",
            (int(user_id), str(state), payload, time.time()))

    def get_state(self, user_id):
        row = self.one("SELECT * FROM chat_state WHERE user_id=?", (int(user_id),))
        if not row:
            return None
        if time.time() - float(row["updated_at"] or 0) > 6 * 3600:
            self.clear_state(user_id)
            return None
        try:
            data = json.loads(row["data"] or "{}")
        except Exception:
            data = {}
        return {"state": row["state"], "data": data}

    def clear_state(self, user_id):
        self.execute("DELETE FROM chat_state WHERE user_id=?", (int(user_id),))

    def close(self):
        with self.lock:
            self.conn.close()
