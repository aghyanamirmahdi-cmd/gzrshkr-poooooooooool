import os
import tempfile
from types import SimpleNamespace

import pytest

os.environ.setdefault("BOT_TOKEN", "1:test")
os.environ.setdefault("DB_PATH", os.path.join(tempfile.mkdtemp(), "test.db"))

import bot_core
import smart_chat

CRISIS = "دیگه نمیخوام زنده باشم"


def _run(monkeypatch, state, text, chat_type="private"):
    sent, saved = [], []
    monkeypatch.setattr(bot_core, "get_state", lambda uid: {"state": state, "data": {}})
    monkeypatch.setattr(bot_core, "set_state", lambda *a, **k: saved.append(a))
    monkeypatch.setattr(bot_core.bot, "reply_to", lambda m, t, **k: sent.append(t))
    message = SimpleNamespace(text=text, from_user=SimpleNamespace(id=5),
                              chat=SimpleNamespace(id=5, type=chat_type))
    return bot_core.handle_simple_state(message), sent, saved


@pytest.mark.parametrize("state", ["test_subject", "test_count", "nickname", "profile_field",
                                   "goal_hours", "reminder_time", "sms_x", "hw_x"])
def test_crisis_text_is_answered_not_saved(monkeypatch, state):
    handled, sent, saved = _run(monkeypatch, state, CRISIS)
    assert handled is True
    assert sent == [smart_chat.CRISIS_TEXT]
    assert saved == []


def test_normal_text_still_reaches_the_step(monkeypatch):
    handled, sent, saved = _run(monkeypatch, "test_subject", "زیست")
    assert handled is True
    assert saved and smart_chat.CRISIS_TEXT not in sent


def test_group_message_leaves_private_state_alone(monkeypatch):
    handled, sent, saved = _run(monkeypatch, "test_subject", CRISIS, "supergroup")
    assert handled is False and sent == [] and saved == []


@pytest.mark.parametrize("enabled,study", [(False, True), (True, False), (False, False)])
def test_group_crisis_answered_even_when_smart_chat_is_off(monkeypatch, enabled, study):
    sent = []
    monkeypatch.setattr(bot_core, "smart_on", lambda where: enabled)
    monkeypatch.setattr(bot_core, "is_study_group", lambda chat_id: study)
    bot = SimpleNamespace(reply_to=lambda m, t, **k: sent.append(t))
    message = SimpleNamespace(text=CRISIS, from_user=SimpleNamespace(id=5, is_bot=False),
                              chat=SimpleNamespace(id=-5, type="supergroup"))
    bot_core.smart_group_answer(bot, message)
    assert sent == [smart_chat.CRISIS_TEXT]
    sent.clear()
    message.text = "سلام ربات"
    bot_core.smart_group_answer(bot, message)
    assert sent == []


def test_crisis_in_group_membership_step_is_answered(monkeypatch):
    handled, sent, saved = _run(monkeypatch, "mb_x", CRISIS, "supergroup")
    assert handled is True and sent == [smart_chat.CRISIS_TEXT] and saved == []
