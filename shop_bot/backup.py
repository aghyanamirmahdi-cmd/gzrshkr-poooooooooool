# -*- coding: utf-8 -*-
"""Full, typed JSON+gzip backup/restore for all shop data (including image file IDs)."""

import gzip
import io
import json
from datetime import datetime

from . import db as db_module

FORMAT_VERSION = 1
PRODUCT = "shop"
TABLES = [
    "settings", "categories", "products", "product_gift_tags", "gift_keywords", "product_images", "variants", "users", "carts", "cart_items",
    "favorites", "coupons", "shipping_methods", "orders", "order_items", "receipts", "idempotency", "audit_log",
    "stock_alerts", "reviews", "gift_reminders",
]
DELETE_ORDER = list(reversed(TABLES))
MAX_COMPRESSED = 30 * 1024 * 1024
MAX_UNCOMPRESSED = 200 * 1024 * 1024


def snapshot(db):
    with db.transaction(immediate=False) as con:  # one consistent read snapshot
        tables = {table: [dict(row) for row in con.execute(f"SELECT * FROM {table}").fetchall()] for table in TABLES}
    return {
        "format_version": FORMAT_VERSION,
        "product": PRODUCT,
        "exported_at": datetime.now().astimezone().isoformat(),
        "tables": tables,
    }


def export_bytes(db):
    raw = json.dumps(snapshot(db), ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    out = io.BytesIO()
    with gzip.GzipFile(fileobj=out, mode="wb", compresslevel=6) as gz:
        gz.write(raw)
    return out.getvalue()


def parse(blob):
    if not isinstance(blob, (bytes, bytearray)) or len(blob) > MAX_COMPRESSED:
        raise ValueError("حجم فایل بک‌آپ نامعتبر است")
    try:
        if bytes(blob[:2]) == b"\x1f\x8b":
            with gzip.GzipFile(fileobj=io.BytesIO(blob)) as gz:
                raw = gz.read(MAX_UNCOMPRESSED + 1)
            if len(raw) > MAX_UNCOMPRESSED:
                raise ValueError("فایل بازشده بیش‌ازحد بزرگ است")
        else:
            raw = bytes(blob)
        data = json.loads(raw.decode("utf-8"))
    except Exception as exc:
        raise ValueError("فایل بک‌آپ خراب یا نامعتبر است") from exc
    if not isinstance(data, dict) or data.get("product") != PRODUCT or data.get("format_version") != FORMAT_VERSION:
        raise ValueError("این فایل، بک‌آپ معتبر فروشگاه نیست")
    tables = data.get("tables")
    if isinstance(tables, dict):  # backups made before these tables existed
        tables.setdefault("stock_alerts", [])
        tables.setdefault("reviews", [])
        tables.setdefault("gift_reminders", [])
        tables.setdefault("product_gift_tags", [])
        tables.setdefault("gift_keywords", [])
    if not isinstance(tables, dict) or any(t not in tables or not isinstance(tables[t], list) for t in TABLES):
        raise ValueError("ساختار جدول‌های بک‌آپ کامل نیست")
    # Validate that every row is a mapping; preserve None, 0, Persian and leading '=' as-is.
    if any(not isinstance(row, dict) for table in TABLES for row in tables[table]):
        raise ValueError("ساختار ردیف‌های بک‌آپ نامعتبر است")
    return data


def restore(db, data, mode="replace"):
    if mode not in ("replace", "merge"):
        raise ValueError("حالت بازیابی نامعتبر است")
    with db.transaction() as con:
        con.execute("PRAGMA defer_foreign_keys=ON")
        if mode == "replace":
            # Chat workflows are transient and are intentionally not part of
            # the portable backup; do not retain stale wizard states on restore.
            con.execute("DELETE FROM chat_state")
            for table in DELETE_ORDER:
                con.execute(f"DELETE FROM {table}")
        restored = {t: 0 for t in TABLES}
        for table in TABLES:
            for row in data["tables"][table]:
                allowed = {r[1] for r in con.execute(f"PRAGMA table_info({table})").fetchall()}
                cols = [c for c in row if c in allowed]
                if not cols:
                    continue
                if mode == "merge":
                    verb = "INSERT OR IGNORE"
                else:
                    verb = "INSERT OR REPLACE"
                sql = f"{verb} INTO {table} ({','.join(cols)}) VALUES ({','.join('?' for _ in cols)})"
                cur = con.execute(sql, [row[c] for c in cols])
                restored[table] += max(cur.rowcount, 0)
    return restored


def is_fresh(db):
    # کاربر به‌تنهایی «داده‌ی فروشگاه» نیست: مینی‌اپ روی ربات مادر ممکن است قبل از بازیابی کاربر ثبت کند.
    checks = ("categories", "products", "orders")
    return all(db.one(f"SELECT COUNT(*) c FROM {t}")["c"] == 0 for t in checks)
