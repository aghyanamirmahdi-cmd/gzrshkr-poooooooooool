"""Regression tests for five shop bugs."""
from pathlib import Path

from test_shop_bot_admin import ADMIN, message, press, shop  # noqa: F401
from test_shop_bot_flow import BUYER, buttons, say


def test_home_button_opens_home(shop):
    press(shop, BUYER, "sh:home")
    text = shop.api.send_message.call_args.args[1]
    assert "خطایی" not in text
    assert "sh:cart" in buttons(shop.api.send_message.call_args)


def test_dead_coupon_does_not_block_checkout_forever(shop):
    press(shop, BUYER, "sh:add:1:1")
    press(shop, BUYER, "sh:checkout")
    for t in ("مینا رضایی", "09120000000", "تهران، خیابان نمونه، پلاک ۱۰", "ندارم"):
        say(shop, BUYER, text=t)
    shop.db.set_setting(f"user_coupon_{BUYER}", "GONE")
    ship = shop.db.one("SELECT id FROM shipping_methods ORDER BY id")["id"]
    press(shop, BUYER, f"sh:ship:{ship}")
    assert shop.db.setting(f"user_coupon_{BUYER}") == ""
    assert shop.db.one("SELECT COUNT(*) c FROM orders")["c"] == 0
    press(shop, BUYER, f"sh:ship:{ship}")
    assert shop.db.one("SELECT COUNT(*) c FROM orders")["c"] == 1


def test_price_cannot_make_a_variant_negative(shop):
    shop.db.execute("UPDATE variants SET price_delta=-500 WHERE id=1")
    shop.db.set_state(ADMIN, "edit_price", {"product_id": 1})
    say(shop, ADMIN, text="100")
    assert shop.db.one("SELECT price FROM products WHERE id=1")["price"] == 1000
    say(shop, ADMIN, text="600")
    assert shop.db.one("SELECT price FROM products WHERE id=1")["price"] == 600


def test_variant_button_shows_real_price(shop):
    shop.db.execute("UPDATE variants SET price_delta=250 WHERE id=1")
    labels = [b.text for row in shop._product_keyboard(1).keyboard for b in row]
    assert any("۱,۲۵۰" in t for t in labels)


def test_miniapp_rechecks_saved_coupon_in_cart():
    js = (Path(__file__).parents[1] / "shop_bot/static/app.js").read_text(encoding="utf-8")
    assert "if(state.coupon&&cart.items.length)" in js
