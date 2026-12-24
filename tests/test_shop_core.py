import hashlib
import hmac
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlencode

import pytest

from shop_bot.auth import AuthError, validate_init_data
from shop_bot.backup import export_bytes, parse, restore
from shop_bot.db import ShopDB
from shop_bot.service import ShopError, ShopService


def make_db(path):
    db = ShopDB(path)
    db.init()
    return db


def add_product(db, title="کیف پارچه‌ای", price=120000, stock=5):
    cat = db.execute("INSERT INTO categories(title) VALUES(?)", ("اکسسوری",))
    return db.execute(
        "INSERT INTO products(title,description,category_id,price,compare_price,stock) VALUES(?,?,?,?,?,?)",
        (title, "توضیح فارسی", cat, price, price + 20000, stock),
    )


def make_payload(uid, shipping_id, key):
    return {
        "receiver_name": "مینا رضایی", "phone": "09120000000", "address": "تهران، خیابان نمونه، پلاک ۱۰",
        "postal_code": "1234567890", "shipping_id": shipping_id, "idempotency_key": key,
    }


def test_shared_cart_server_totals_coupon_and_order_idempotency(tmp_path):
    db = make_db(tmp_path / "shop.db")
    svc = ShopService(db)
    pid = add_product(db, stock=4)
    svc.add_to_cart(1001, pid, 2)
    db.execute("INSERT INTO coupons(code,kind,amount,min_total,max_uses) VALUES(?,?,?,?,?)",
               ("OFF10", "percent", 10, 100000, 10))
    ship = db.one("SELECT id,cost FROM shipping_methods ORDER BY id LIMIT 1")
    payload = make_payload(1001, ship["id"], "request-key-00001")
    payload["coupon_code"] = "OFF10"
    order = svc.create_order(1001, payload)
    assert order["subtotal"] == 240000
    assert order["discount"] == 24000
    assert order["total"] == 240000 - 24000 + ship["cost"]
    same = svc.create_order(1001, payload)
    assert same["id"] == order["id"]
    assert db.one("SELECT stock FROM products WHERE id=?", (pid,))["stock"] == 2
    assert svc.cart(1001)["count"] == 0


def test_atomic_last_item_cannot_be_sold_twice(tmp_path):
    path = tmp_path / "concurrent.db"
    db1 = make_db(path)
    db2 = make_db(path)
    pid = add_product(db1, stock=1)
    s1, s2 = ShopService(db1), ShopService(db2)
    s1.add_to_cart(2001, pid, 1)
    s2.add_to_cart(2002, pid, 1)
    shipping_id = db1.one("SELECT id FROM shipping_methods LIMIT 1")["id"]

    def buy(svc, uid, key):
        try:
            svc.create_order(uid, make_payload(uid, shipping_id, key))
            return "ok"
        except ShopError as exc:
            return exc.code

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda x: buy(*x), [
            (s1, 2001, "concurrent-key-0001"), (s2, 2002, "concurrent-key-0002")
        ]))
    assert results.count("ok") == 1
    assert db1.one("SELECT stock FROM products WHERE id=?", (pid,))["stock"] == 0
    assert db1.one("SELECT COUNT(*) c FROM orders")["c"] == 1


def test_receipt_is_single_use_and_status_transitions_are_guarded(tmp_path):
    db = make_db(tmp_path / "receipt.db")
    svc = ShopService(db)
    pid = add_product(db)
    svc.add_to_cart(3001, pid, 1)
    shipping_id = db.one("SELECT id FROM shipping_methods LIMIT 1")["id"]
    order = svc.create_order(3001, make_payload(3001, shipping_id, "receipt-key-000001"))
    svc.submit_receipt(3001, order["id"], "file-1", "unique-1")
    with pytest.raises(ShopError):
        svc.submit_receipt(3001, order["id"], "file-2", "unique-2")
    receipt_id = db.one("SELECT id FROM receipts WHERE file_unique_id='unique-1'")["id"]
    reviewed = svc.review_receipt(9001, receipt_id, True)
    assert reviewed["payment_status"] == "approved"
    assert reviewed["status"] == "confirmed"
    with pytest.raises(ShopError):
        svc.review_receipt(9001, receipt_id, True)
    moved = svc.transition_order(9001, order["id"], "processing")
    assert moved["status"] == "processing"
    with pytest.raises(ShopError):
        svc.transition_order(9001, order["id"], "delivered")


def test_backup_round_trip_preserves_empty_zero_persian_and_equals(tmp_path):
    db = make_db(tmp_path / "backup.db")
    pid = add_product(db, title="=متن فارسی", price=0, stock=0)
    db.set_setting("backup_empty", "")
    db.set_setting("backup_zero", "0")
    db.set_setting("backup_persian", "متن فارسی؛ فروشگاه")
    db.set_setting("backup_formula", "=SUM(1,2)")
    image_id = db.execute("INSERT INTO product_images(product_id,file_id,file_unique_id) VALUES(?,?,?)",
                          (pid, "telegram-file-id", "unique-img"))
    backup_data = parse(export_bytes(db))
    db.execute("UPDATE settings SET value='changed' WHERE key='backup_persian'")
    db.execute("DELETE FROM products")
    restored = restore(db, backup_data, "replace")
    assert restored["products"] == 1
    assert db.setting("backup_empty") == ""
    assert db.setting("backup_zero") == "0"
    assert db.setting("backup_persian") == "متن فارسی؛ فروشگاه"
    assert db.setting("backup_formula") == "=SUM(1,2)"
    product = db.one("SELECT title,price,stock FROM products WHERE id=?", (pid,))
    assert tuple(product) == ("=متن فارسی", 0, 0)
    assert db.one("SELECT file_id FROM product_images WHERE id=?", (image_id,))["file_id"] == "telegram-file-id"


def test_telegram_init_data_hmac_and_age():
    token = "123456:example-token"
    user = {"id": 42001, "first_name": "سارا", "username": "sara"}
    data = {"auth_date": "1800000000", "user": json.dumps(user, ensure_ascii=False)}
    check = "\n".join(f"{k}={data[k]}" for k in sorted(data))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    data["hash"] = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    init_data = urlencode(data)
    parsed = validate_init_data(init_data, token, max_age=100, now=1800000050)
    assert parsed["id"] == 42001
    with pytest.raises(AuthError):
        validate_init_data(init_data, token, max_age=10, now=1800000050)


def test_buyer_cancellation_releases_stock_and_coupon_usage(tmp_path):
    db = make_db(tmp_path / "cancel.db")
    svc = ShopService(db)
    pid = add_product(db, stock=3)
    svc.add_to_cart(5101, pid, 2)
    db.execute("INSERT INTO coupons(code,kind,amount,min_total,max_uses) VALUES(?,?,?,?,?)",
               ("CANCEL10", "percent", 10, 0, 10))
    shipping_id = db.one("SELECT id FROM shipping_methods LIMIT 1")["id"]
    payload = make_payload(5101, shipping_id, "cancel-order-key01")
    payload["coupon_code"] = "CANCEL10"
    order = svc.create_order(5101, payload)
    assert db.one("SELECT stock FROM products WHERE id=?", (pid,))["stock"] == 1
    assert db.one("SELECT used_count FROM coupons WHERE code='CANCEL10'")["used_count"] == 1

    cancelled = svc.cancel_order(5101, order["id"])
    assert cancelled["status"] == "cancelled"
    assert cancelled["payment_status"] == "cancelled"
    assert db.one("SELECT stock FROM products WHERE id=?", (pid,))["stock"] == 3
    assert db.one("SELECT used_count FROM coupons WHERE code='CANCEL10'")["used_count"] == 0
    with pytest.raises(ShopError):
        svc.cancel_order(5101, order["id"])


def test_order_under_receipt_review_cannot_be_cancelled(tmp_path):
    db = make_db(tmp_path / "cancel-review.db")
    svc = ShopService(db)
    pid = add_product(db, stock=1)
    svc.add_to_cart(5102, pid, 1)
    shipping_id = db.one("SELECT id FROM shipping_methods LIMIT 1")["id"]
    order = svc.create_order(5102, make_payload(5102, shipping_id, "cancel-review-key01"))
    svc.submit_receipt(5102, order["id"], "receipt-file", "receipt-unique")
    with pytest.raises(ShopError):
        svc.cancel_order(5102, order["id"])
    with pytest.raises(ShopError):
        svc.transition_order(9001, order["id"], "cancelled")
    assert svc.order(5102, order["id"])["status"] == "awaiting_payment"
    assert db.one("SELECT stock FROM products WHERE id=?", (pid,))["stock"] == 0


def test_products_with_variants_cannot_be_purchased_without_an_active_variant(tmp_path):
    db = make_db(tmp_path / "variants.db")
    svc = ShopService(db)
    pid = add_product(db, stock=20)
    vid = db.execute(
        "INSERT INTO variants(product_id,title,color,size,price_delta,stock,active) VALUES(?,?,?,?,?,?,?)",
        (pid, "مشکی-L", "مشکی", "L", 15000, 2, 1),
    )
    with pytest.raises(ShopError):
        svc.add_to_cart(6101, pid, 1)
    svc.add_to_cart(6101, pid, 1, vid)
    order_price = int(db.one("SELECT price FROM products WHERE id=?", (pid,))["price"]) + 15000
    assert order_price == 135000
    db.execute("UPDATE variants SET active=0 WHERE id=?", (vid,))
    product = svc.product(pid)
    assert product["variants"] == []
    assert product["stock"] == 0
    assert svc.list_products()["items"][0]["stock"] == 0
    with pytest.raises(ShopError):
        svc.set_cart_quantity(6101, svc.cart(6101)["items"][0]["id"], 2)

    # Even a manually injected base-product cart row cannot bypass variant selection.
    svc.ensure_user(6102)
    cart_id = db.one("SELECT id FROM carts WHERE user_id=6102")["id"]
    db.execute("INSERT INTO cart_items(cart_id,product_id,variant_id,quantity) VALUES(?,?,NULL,1)", (cart_id, pid))
    shipping_id = db.one("SELECT id FROM shipping_methods LIMIT 1")["id"]
    with pytest.raises(ShopError):
        svc.create_order(6102, make_payload(6102, shipping_id, "variant-bypass-key01"))


def test_telegram_user_ids_above_32_bit_are_supported(tmp_path):
    db = make_db(tmp_path / "large-user.db")
    svc = ShopService(db)
    user_id = 4_000_000_123
    svc.ensure_user(user_id, "largeuser", "کاربر")
    assert db.one("SELECT user_id FROM users WHERE user_id=?", (user_id,))["user_id"] == user_id


def test_init_data_signature_field_is_part_of_hmac():
    token = "123:abc"
    data = {"auth_date": "1000", "signature": "sig", "user": json.dumps({"id": 5})}
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    check = "\n".join(f"{k}={data[k]}" for k in sorted(data))
    data["hash"] = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    assert validate_init_data(urlencode(data), token, now=1001)["id"] == 5


def test_old_pending_receipt_is_not_hidden_by_newer_orders(tmp_path):
    db = make_db(tmp_path / "shop.db")
    svc = ShopService(db)
    pid = add_product(db, stock=50)
    ship = db.one("SELECT id FROM shipping_methods ORDER BY id LIMIT 1")["id"]
    ids = []
    for n in range(32):  # one buyer each: a buyer may hold only a few unpaid orders
        uid = 700 + n
        svc.ensure_user(uid)
        svc.add_to_cart(uid, pid, 1)
        ids.append(svc.create_order(uid, make_payload(uid, ship, f"queue-key-{n:08d}"))["id"])
    svc.submit_receipt(700, ids[0], "file", "unique")
    assert [r["id"] for r in svc.pending_receipt_orders()] == [ids[0]]


def test_one_buyer_cannot_reserve_stock_with_endless_unpaid_orders(tmp_path):
    db = make_db(tmp_path / "shop.db")
    svc = ShopService(db)
    pid = add_product(db, stock=50)
    ship = db.one("SELECT id FROM shipping_methods ORDER BY id LIMIT 1")["id"]
    svc.ensure_user(7)

    def order(n):
        svc.add_to_cart(7, pid, 1)
        return svc.create_order(7, make_payload(7, ship, f"limit-key-{n:08d}"))["id"]

    first = [order(n) for n in range(3)]
    with pytest.raises(ShopError) as error:
        order(3)
    assert error.value.code == "too_many_unpaid"
    svc.cancel_order(7, first[0])
    assert order(4)
    for n, oid in enumerate(o["id"] for o in db.all("SELECT id FROM orders WHERE status='awaiting_payment'")):
        svc.submit_receipt(7, oid, f"file{n}", f"unique{n}")
    with pytest.raises(ShopError, match="در انتظار بررسی"):
        order(5)
