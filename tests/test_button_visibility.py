from types import SimpleNamespace as NS

import pytest

pytest.importorskip("telebot")


def _msg(text, uid=5):
    return NS(text=text, from_user=NS(id=uid), chat=NS(type="private", id=uid))


def test_hidden_button_removed_and_blocked(monkeypatch):
    import bot_core as core
    import button_visibility as bv
    store = {}
    monkeypatch.setattr(core, "get_setting", lambda k, d="": store.get(k, d))
    monkeypatch.setattr(core, "set_setting", store.__setitem__)
    monkeypatch.setattr(core, "is_staff", lambda uid: uid == 1)
    label = core.MENU_BUTTONS["wallet"]
    bv._save({"wallet"})
    texts = lambda uid: [b["text"] for row in core.main_menu_kb(uid).keyboard for b in row]
    assert label not in texts(5) and label in texts(1)
    assert bv.is_blocked(_msg(label)) and bv.is_blocked(_msg("/wallet"))
    assert not bv.is_blocked(_msg(label, uid=1))
    bv._save(set())
    assert label in texts(5) and not bv.is_blocked(_msg("/wallet"))
