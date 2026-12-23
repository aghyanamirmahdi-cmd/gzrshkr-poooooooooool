"""Fourth round of shop regression tests."""
from pathlib import Path

from test_shop_bot_admin import ADMIN, message, press, shop  # noqa: F401
from test_shop_bot_flow import BUYER, PHOTO, buttons, checkout, say, sent

JS = (Path(__file__).parents[1] / "shop_bot/static/app.js").read_text(encoding="utf-8")


def test_duplicate_coupon_code_is_reported(shop):
    shop.db.execute("INSERT INTO coupons(code,kind,amount) VALUES('TEN','percent',10)")
    shop.db.set_state(ADMIN, "coupon_code")
    say(shop, ADMIN, text="ten")
    assert "قبلاً" in shop.api.send_message.call_args.args[1]
    assert shop.db.get_state(ADMIN)["state"] == "coupon_code"
    # the code can also be taken while the wizard is already past that step
    shop.db.set_state(ADMIN, "coupon_max", {"code": "TEN", "kind": "percent", "amount": 5, "min_total": 0})
    say(shop, ADMIN, text="0")
    assert "قبلاً" in shop.api.send_message.call_args.args[1]
    assert not shop.db.get_state(ADMIN)


def test_admin_sees_receipt_image_sent_as_file(shop):
    checkout(shop)
    say(shop, BUYER, document={"file_id": "d", "file_unique_id": "d", "mime_type": "image/png"})
    shop.api.send_document.reset_mock()
    shop.api.get_file.return_value.file_path = "documents/a.png"
    shop.api.send_photo.side_effect = RuntimeError("can't use file of type Document as Photo")
    press(shop, ADMIN, "sh:a:pending")
    assert shop.api.send_document.call_args.args[:2] == (ADMIN, "d")


def test_receipt_without_state_is_not_silently_dropped(shop):
    oid = checkout(shop)
    shop.db.clear_state(BUYER)  # expired after 6 hours, or /start was pressed
    shop.api.send_message.reset_mock()
    say(shop, BUYER, photo=PHOTO)
    assert f"sh:receipt:{oid}" in buttons(sent(shop, BUYER)[-1])


def test_miniapp_back_from_product_returns_to_origin():
    assert "setScreen(state.productFrom" in JS


def test_miniapp_refreshes_cart_badge_after_order():
    body = JS.split("function showCreatedOrder(order){")[1].split("async function renderOrders")[0]
    assert "updateCartCount()" in body
