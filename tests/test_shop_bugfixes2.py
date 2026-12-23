"""Second round of shop regression tests."""
from test_shop_bot_admin import ADMIN, message, press, shop  # noqa: F401
from test_shop_bot_flow import BUYER, PHOTO, buttons, checkout, say


def test_coupon_preview_matches_order_total(shop):
    shop.db.execute("UPDATE products SET price=5 WHERE id=1")
    shop.db.execute("INSERT INTO coupons(code,kind,amount) VALUES('TEN','percent',10)")
    shop.db.set_setting(f"user_coupon_{BUYER}", "TEN")
    preview = shop.svc.validate_coupon("TEN", 5)["discount"]
    checkout(shop)
    assert shop.db.one("SELECT discount FROM orders")["discount"] == preview


def test_cancelled_payment_label_is_persian(shop):
    label = shop._order_status_label({"status": "cancelled", "payment_status": "cancelled"})
    assert "cancelled" not in label


def test_long_address_keeps_receipt_caption_within_limit(shop):
    checkout(shop)
    shop.db.execute("UPDATE orders SET address=?", ("نشانی " * 160,))
    say(shop, BUYER, photo=PHOTO)
    shop.api.send_photo.reset_mock()
    shop.api.get_file.return_value.file_path = "a.jpg"
    press(shop, ADMIN, "sh:a:pending")
    assert len(shop.api.send_photo.call_args.kwargs["caption"]) <= 1024


def test_orderstatus_succeeds_when_buyer_blocked_bot(shop):
    shop.api.transition_order.return_value = {"id": 1, "user_id": BUYER, "status": "shipped"}

    def send(chat, *a, **k):
        if chat == BUYER:
            raise RuntimeError("blocked")
    shop.api.send_message.side_effect = send
    say(shop, ADMIN, text="/orderstatus 1 shipped")
    assert "✅" in shop.api.send_message.call_args.args[1]


def test_bot_cart_shows_and_removes_coupon(shop):
    shop.db.execute("INSERT INTO coupons(code,kind,amount) VALUES('TEN','percent',10)")
    press(shop, BUYER, "sh:add:1:1")
    shop.db.set_setting(f"user_coupon_{BUYER}", "TEN")
    text, kb = shop._cart_text(BUYER)
    assert "TEN" in text and "۹۰۰" in text
    assert "sh:uncoupon" in [b.callback_data for r in kb.keyboard for b in r]
    press(shop, BUYER, "sh:uncoupon")
    assert shop.db.setting(f"user_coupon_{BUYER}") == ""
