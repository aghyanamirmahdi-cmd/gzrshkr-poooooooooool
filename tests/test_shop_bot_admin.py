"""Chat bot: a non-admin must not reach any admin command, callback or state."""
import importlib
import inspect
import re
import sys
from unittest.mock import MagicMock

import pytest

pytest.importorskip("telebot")
from telebot import types

ADMIN, INTRUDER = 1, 999


@pytest.fixture
def shop(tmp_path, monkeypatch):
    monkeypatch.setenv("BOT_TOKEN", "123:test")
    monkeypatch.setenv("DB_PATH", str(tmp_path / "shop.db"))
    monkeypatch.setenv("ADMIN_IDS", str(ADMIN))
    sys.modules.pop("shop_bot.main", None)
    m = importlib.import_module("shop_bot.main")
    m.bot.threaded = False
    api = MagicMock()
    for name in ("send_message", "send_photo", "send_document", "answer_callback_query", "edit_message_text",
                 "edit_message_reply_markup", "delete_message", "get_file", "download_file", "copy_message"):
        monkeypatch.setattr(m.bot, name, getattr(api, name))
    m.api = api
    pid = m.db.execute("INSERT INTO products(title,description,price,stock) VALUES('p','d',1000,5)")
    m.db.execute("INSERT INTO variants(product_id,title,stock) VALUES(?,?,?)", (pid, "v", 3))
    m.db.execute("INSERT INTO products(title,description,price,stock) VALUES('no-variants','d',1000,5)")
    monkeypatch.setattr(m.svc, "transition_order", api.transition_order)
    yield m
    sys.modules.pop("shop_bot.main", None)


def message(uid, **content):
    base = {"message_id": 1, "date": 0, "chat": {"id": uid, "type": "private"},
            "from": {"id": uid, "is_bot": False, "first_name": "t"}}
    text = content.get("text", "")
    if text.startswith("/"):
        content["entities"] = [{"type": "bot_command", "offset": 0, "length": len(text.split()[0])}]
    return types.Message.de_json({**base, **content})


def press(shop, uid, data):
    call = types.CallbackQuery.de_json({"id": "c", "chat_instance": "x", "data": data,
                                        "from": {"id": uid, "is_bot": False, "first_name": "t"},
                                        "message": {"message_id": 1, "date": 0, "chat": {"id": uid, "type": "private"}}})
    shop.bot.process_new_callback_query([call])


def snapshot(shop):
    names = [r["name"] for r in shop.db.all("SELECT name FROM sqlite_master WHERE type='table'")]
    return {n: [tuple(r) for r in shop.db.all(f"SELECT * FROM {n}")] for n in names if n not in ("users", "states")}


def admin_actions(shop):
    src = inspect.getsource(shop._admin_callback)
    found = set(re.findall(r'act == "(\w+)"', src))
    for group in re.findall(r"act in [\(\{\[]([^\)\}\]]+)", src):
        found.update(re.findall(r'"(\w+)"', group))
    return sorted(found)


def test_admin_callbacks_are_refused(shop):
    actions, before = admin_actions(shop), snapshot(shop)
    assert len(actions) > 10
    for act in actions:
        for data in (f"sh:a:{act}", f"sh:a:{act}:1", f"sh:a:{act}:1:1"):
            press(shop, INTRUDER, data)
    assert snapshot(shop) == before
    assert not shop.db.get_state(INTRUDER)
    assert not shop.api.send_message.called and not shop.api.send_document.called


@pytest.mark.parametrize("command", ["/panel", "/admin", "/coupon X percent 100 0 9",
                                     "/variant 1 red 4 0", "/orderstatus 1 shipped"])
def test_admin_commands_change_nothing(shop, command):
    before = snapshot(shop)
    shop.bot.process_new_messages([message(INTRUDER, text=command)])
    assert snapshot(shop) == before
    assert not shop.api.transition_order.called
    # the only reply allowed is a refusal
    assert all("⛔" in c.args[1] or "دسترسی" in c.args[1] for c in shop.api.send_message.call_args_list)


@pytest.mark.parametrize("state", ["add_title", "add_category", "setting", "edit_stock", "edit_price",
                                   "edit_variant_stock", "shipcost", "coupon_max", "broadcast",
                                   "setting_logo", "add_photos", "backup_restore", "gift_keyword"])
def test_forged_admin_state_is_useless(shop, state):
    shop.db.set_state(INTRUDER, state, {"product_id": 2, "variant_id": 1, "shipping_id": 1, "key": "about_text",
                                        "code": "X", "value": "home", "kind": "percent", "amount": 1, "min_total": 0})
    before = snapshot(shop)
    photo = [{"file_id": "f", "file_unique_id": "u", "width": 1, "height": 1}]
    doc = {"file_id": "f", "file_unique_id": "u", "mime_type": "application/json"}
    shop.bot.process_new_messages([message(INTRUDER, text="7"), message(INTRUDER, photo=photo),
                                   message(INTRUDER, document=doc)])
    assert snapshot(shop) == before
    assert not shop.api.get_file.called


def test_positive_control_admin_is_accepted(shop):
    press(shop, ADMIN, "sh:a:add")
    assert shop.db.get_state(ADMIN)["state"] == "add_title"
    shop.bot.process_new_messages([message(ADMIN, text="/panel")])
    assert shop.api.send_message.call_count >= 2
