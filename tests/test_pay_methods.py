import pytest

pytest.importorskip("telebot")


def test_hidden_pay_methods(monkeypatch):
    import bot_factory as bf
    import online_pay
    import wallet
    store = {"bot_card_number": "6037991234567890"}
    monkeypatch.setattr(bf, "get_setting", lambda k, d="": store.get(k, d))
    monkeypatch.setattr(bf, "set_setting", store.__setitem__)
    monkeypatch.setattr(online_pay, "enabled", lambda: True)
    monkeypatch.setattr(wallet, "get_balance", lambda uid: 0)
    buttons = lambda: [b.callback_data for row in bf._pay_kb(5).keyboard for b in row]
    assert buttons() == ["mybot:opay", "mybot:wpay"] and "6037 9912" in bf._pay_text(1000)
    for m in bf.PAY_METHODS:
        bf.toggle_pay_method(m)
    assert buttons() == [] and "6037" not in bf._pay_text(1000) and not bf._can_pay(5)
    bf.toggle_pay_method("wallet")
    assert buttons() == ["mybot:wpay"] and bf._can_pay(5)
