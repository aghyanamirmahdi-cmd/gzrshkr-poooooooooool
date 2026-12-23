"""پیام «ربات آپدیت شده» تا وقتی کاربر استارت بزند."""
from types import SimpleNamespace as N
from unittest.mock import MagicMock

import pytest

pytest.importorskip("telebot")
import update_gate

install = update_gate.install          # پیش از آنکه conftest آن را خنثی کند


def test_blocks_until_start(tmp_path):
    found = {}
    bot = MagicMock()
    bot.message_handler.side_effect = lambda func, **k: found.setdefault("m", func) and (lambda f: f)
    bot.callback_query_handler.side_effect = lambda func: found.setdefault("c", func) and (lambda f: f)
    install(bot, str(tmp_path / "a.db"))

    def msg(text, kind="private"):
        return N(text=text, chat=N(type=kind, id=5), from_user=N(id=5))

    call = N(message=msg("x"), from_user=N(id=5))
    assert found["m"](msg("سلام")) and found["m"](msg(None)) and found["c"](call)
    assert not found["m"](msg("سلام", "group"))
    assert not found["m"](msg("/start p_exam"))
    assert not found["m"](msg("سلام")) and not found["c"](call)
