"""Third round: mother-bot <-> shop connection and checkout regressions."""
import logging
import sqlite3

import requests

from shop_bot import backup, web
from shop_bot.db import ShopDB
from test_shop_bot_admin import ADMIN, message, press, shop  # noqa: F401
from test_shop_bot_flow import BUYER, say
from test_shop_web_isolation import BUYER as WEB_BUYER, TOKENS, env  # noqa: F401


def test_visitor_does_not_block_restore(tmp_path):
    db = ShopDB(tmp_path / "s.db")
    db.init()
    db.execute("INSERT INTO users(user_id) VALUES(5)")
    assert backup.is_fresh(db)


def test_forced_restore_reports_to_owner(shop, monkeypatch):
    monkeypatch.setenv("FORCE_RESTORE", "merge")
    shop._startup_restore()  # the fixture has products, so nothing is overwritten
    assert shop.api.send_message.call_args.args[0] == ADMIN
    assert shop.db.one("SELECT COUNT(*) c FROM products")["c"] == 2


def test_auto_backup_records_time_for_mother_bot(shop):
    assert shop._backup_once()
    assert shop.db.setting("last_backup_time")


def test_bot_token_is_not_logged(env, monkeypatch, caplog):
    def boom(*a, **k):
        raise requests.ConnectionError(f"failed: /bot{TOKENS[1]}/getFile")
    monkeypatch.setattr(web.requests, "get", boom)
    image = env.dbs[1].execute("INSERT INTO product_images(product_id,file_id) VALUES(?,?)", (1, "f1"))
    with caplog.at_level(logging.ERROR):
        assert env.client.get(f"/shop/1/media/{image}").status_code == 502
    assert "image proxy failed" in caplog.text
    assert TOKENS[1] not in caplog.text


def test_text_while_waiting_for_receipt(shop):
    from test_shop_bot_flow import checkout
    shop.db.set_state(BUYER, "receipt", {"order_id": checkout(shop)})
    say(shop, BUYER, text="واریز کردم")
    assert "فیش" in shop.api.send_message.call_args.args[1]
    assert "شناخته نشد" not in shop.api.send_message.call_args.args[1]
    assert shop.db.get_state(BUYER)["state"] == "receipt"


def test_saved_order_is_not_reported_as_failed(shop):
    press(shop, BUYER, "sh:add:1:1")
    press(shop, BUYER, "sh:checkout")
    for t in ("مینا رضایی", "09120000000", "تهران، خیابان نمونه، پلاک ۱۰", "ندارم"):
        say(shop, BUYER, text=t)
    shop.api.answer_callback_query.side_effect = RuntimeError("query is too old")
    ship = shop.db.one("SELECT id FROM shipping_methods ORDER BY id")["id"]
    press(shop, BUYER, f"sh:ship:{ship}")
    texts = [c.args[1] for c in shop.api.send_message.call_args_list]
    assert shop.db.one("SELECT COUNT(*) c FROM orders")["c"] == 1
    assert any("ثبت شد" in t for t in texts)
    assert not any(t.startswith("❌") for t in texts)
