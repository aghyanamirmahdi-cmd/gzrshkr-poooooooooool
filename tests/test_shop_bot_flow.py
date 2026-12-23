"""Chat bot end to end: variant product, checkout, receipt, admin review, /setbackup."""
from test_shop_bot_admin import ADMIN, message, press, shop, types  # noqa: F401

BUYER = 50
PHOTO = [{"file_id": "rf", "file_unique_id": "ru", "width": 1, "height": 1}]


def say(shop, uid, **content):
    shop.bot.process_new_messages([message(uid, **content)])


def sent(shop, chat):
    return [c for c in shop.api.send_message.call_args_list if c.args[0] == chat]


def buttons(call):
    return [b.callback_data for row in call.kwargs["reply_markup"].keyboard for b in row]


def checkout(shop):
    press(shop, BUYER, "sh:add:1:1")
    press(shop, BUYER, "sh:checkout")
    for text in ("مینا رضایی", "09120000000", "تهران، خیابان نمونه، پلاک ۱۰", "ندارم"):
        say(shop, BUYER, text=text)
    ship = shop.db.one("SELECT id FROM shipping_methods ORDER BY id")["id"]
    press(shop, BUYER, f"sh:ship:{ship}")
    return shop.db.one("SELECT id FROM orders")["id"]


def order(shop):
    return shop.db.one("SELECT * FROM orders")


def test_variant_card_has_variant_button(shop):
    press(shop, BUYER, "sh:product:1:1:0")
    call = shop.api.edit_message_text.call_args
    assert "sh:add:1:1" in buttons(call)


def test_receipt_approve_once(shop):
    oid = checkout(shop)
    assert shop.db.one("SELECT stock FROM variants WHERE id=1")["stock"] == 2
    say(shop, BUYER, photo=PHOTO)
    assert order(shop)["payment_status"] == "pending_review"
    assert shop.api.send_photo.call_args.args[0] == ADMIN
    approve = [d for d in buttons(shop.api.send_photo.call_args) if ":approve:" in d][0]
    press(shop, ADMIN, approve)
    state = dict(order(shop))
    assert state["status"] == "confirmed"
    press(shop, ADMIN, approve)
    assert dict(order(shop))["status"] == "confirmed"
    assert shop.db.one("SELECT stock FROM variants WHERE id=1")["stock"] == 2
    assert oid


def test_rejected_buyer_gets_a_resend_button(shop):
    oid = checkout(shop)
    say(shop, BUYER, photo=PHOTO)
    rid = shop.db.one("SELECT id FROM receipts")["id"]
    press(shop, ADMIN, f"sh:a:reject:{rid}")
    note = sent(shop, BUYER)[-1]
    assert f"sh:receipt:{oid}" in buttons(note)
    press(shop, BUYER, f"sh:receipt:{oid}")
    say(shop, BUYER, photo=[{**PHOTO[0], "file_id": "rf2", "file_unique_id": "ru2"}])
    assert order(shop)["payment_status"] == "pending_review"


def test_wrong_file_type_keeps_waiting(shop):
    checkout(shop)
    say(shop, BUYER, document={"file_id": "x", "file_unique_id": "x", "mime_type": "application/zip"})
    assert shop.db.one("SELECT COUNT(*) c FROM receipts")["c"] == 0
    assert shop.db.get_state(BUYER)["state"] == "receipt"


def test_setbackup_only_for_admin(shop):
    def group(uid):
        m = message(uid, text="/setbackup")
        m.chat = types.Chat.de_json({"id": -100, "type": "group"})
        shop.bot.process_new_messages([m])
    group(999)
    assert shop.db.setting("backup_chat_id") != "-100"
    group(ADMIN)
    assert shop.db.setting("backup_chat_id") == "-100"
