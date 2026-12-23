"""Flask tests: two shops on one mother app must stay isolated (design doc 8.2)."""
import hashlib
import hmac
import json
import sys
import time
import types
from urllib.parse import urlencode

import pytest
from flask import Flask

from shop_bot import web
from shop_bot.db import ShopDB

TOKENS = {1: "111:shop-one-token", 2: "222:shop-two-token"}
BUYER, OTHER = 1001, 2002


def auth(shop_id, uid):
    data = {"auth_date": str(int(time.time())), "user": json.dumps({"id": uid, "first_name": "t"})}
    check = "\n".join(f"{k}={data[k]}" for k in sorted(data))
    secret = hmac.new(b"WebAppData", TOKENS[shop_id].encode(), hashlib.sha256).digest()
    data["hash"] = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    return {"Authorization": "tma " + urlencode(data)}


@pytest.fixture
def env(tmp_path, monkeypatch):
    rows = {i: {"id": i, "token": t, "bot_username": f"shop{i}_bot"} for i, t in TOKENS.items()}
    fake = types.ModuleType("bot_factory")
    fake.CHILD_ROOT = str(tmp_path)
    fake.PRODUCTS = {"shop": {"db_name": "shop.db"}}
    fake.db_exec = lambda sql, params=(), fetchone=False: rows.get(params[0])
    monkeypatch.setitem(sys.modules, "bot_factory", fake)
    web._RATE.clear()
    dbs = {}
    for i in TOKENS:
        (tmp_path / str(i)).mkdir()
        dbs[i] = ShopDB(tmp_path / str(i) / "shop.db")
        dbs[i].init()
        cat = dbs[i].execute("INSERT INTO categories(title) VALUES(?)", ("c",))
        dbs[i].execute("INSERT INTO products(title,description,category_id,price,stock) VALUES(?,?,?,?,?)",
                       (f"product-of-shop-{i}", "d", cat, 1000 * i, 9))
    app = Flask(__name__)
    web.register_shop_web(app)
    return types.SimpleNamespace(client=app.test_client(), dbs=dbs, rows=rows)


def place_order(env, shop_id=1, uid=BUYER):
    head = auth(shop_id, uid)
    assert env.client.post(f"/shop/{shop_id}/api/cart", json={"product_id": 1}, headers=head).status_code == 200
    ship = env.client.get(f"/shop/{shop_id}/api/shipping", headers=head).get_json()["methods"][0]["id"]
    res = env.client.post(f"/shop/{shop_id}/api/checkout", headers=head, json={
        "receiver_name": "مینا رضایی", "phone": "09120000000", "address": "تهران، خیابان نمونه، پلاک ۱۰",
        "postal_code": "1234567890", "shipping_id": ship, "idempotency_key": "request-key-00001"})
    assert res.status_code == 200, res.get_json()
    return res.get_json()


@pytest.mark.parametrize("path", ["meta", "products", "cart", "orders", "favorites"])
def test_init_data_of_one_shop_is_rejected_by_the_other(env, path):
    assert env.client.get(f"/shop/1/api/{path}", headers=auth(1, BUYER)).status_code == 200
    assert env.client.get(f"/shop/2/api/{path}", headers=auth(1, BUYER)).status_code == 401
    assert env.client.get(f"/shop/1/api/{path}").status_code == 401


def test_same_user_sees_separate_data_in_each_shop(env):
    place_order(env, 1)
    env.client.post("/shop/1/api/favorites/1", headers=auth(1, BUYER))
    head = auth(2, BUYER)
    assert env.client.get("/shop/2/api/orders", headers=head).get_json()["orders"] == []
    assert env.client.get("/shop/2/api/favorites", headers=head).get_json()["items"] == []
    assert env.client.get("/shop/2/api/cart", headers=head).get_json()["count"] == 0
    assert env.client.get("/shop/2/api/products/1", headers=head).get_json()["title"] == "product-of-shop-2"
    assert env.dbs[2].one("SELECT stock FROM products WHERE id=1")["stock"] == 9


def test_another_buyer_cannot_read_or_change_orders_and_cart(env):
    order = place_order(env)
    env.client.post("/shop/1/api/cart", json={"product_id": 1}, headers=auth(1, BUYER))
    item = env.dbs[1].one("SELECT id FROM cart_items")["id"]
    head = auth(1, OTHER)
    assert env.client.get("/shop/1/api/orders", headers=head).get_json()["orders"] == []
    assert env.client.post(f"/shop/1/api/orders/{order['id']}/cancel", headers=head).status_code == 404
    env.client.patch(f"/shop/1/api/cart/{item}", json={"quantity": 5}, headers=head)
    env.client.delete(f"/shop/1/api/cart/{item}", headers=head)
    assert env.dbs[1].one("SELECT quantity FROM cart_items WHERE id=?", (item,))["quantity"] == 1


def test_user_id_in_body_is_ignored(env):
    env.client.post("/shop/1/api/cart", json={"product_id": 1, "user_id": OTHER}, headers=auth(1, BUYER))
    assert env.client.get("/shop/1/api/cart", headers=auth(1, OTHER)).get_json()["count"] == 0
    assert env.client.get("/shop/1/api/cart", headers=auth(1, BUYER)).get_json()["count"] == 1


def test_unknown_or_inactive_shop_is_404(env):
    del env.rows[2]
    for url in ("/shop/2/", "/shop/2/api/meta", "/shop/99/api/meta", "/shop/2/asset/logo", "/shop/2/media/1"):
        assert env.client.get(url, headers=auth(2, BUYER)).status_code == 404, url


def test_product_image_is_served_only_by_its_own_shop(env, tmp_path, monkeypatch):
    monkeypatch.setattr(web.requests, "get", lambda *a, **k: pytest.fail("no network expected"))
    image = env.dbs[1].execute("INSERT INTO product_images(product_id,file_id) VALUES(?,?)", (1, "f1"))
    cache = tmp_path / "1" / "media-cache"
    cache.mkdir()
    (cache / f"product-{image}.bin").write_bytes(b"img")
    with env.client.get(f"/shop/1/media/{image}") as res:
        assert res.data == b"img"
    assert env.client.get(f"/shop/2/media/{image}").status_code == 404
