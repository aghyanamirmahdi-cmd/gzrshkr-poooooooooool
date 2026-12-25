# -*- coding: utf-8 -*-
"""«سرور»، خاموش/روشن گروه و لحن با دستور — سرتاسری روی همان هندلرهای واقعی ربات."""
import itertools
import os
import tempfile
import time

os.environ.setdefault("BOT_TOKEN", "123456:TEST_TOKEN")
os.environ.setdefault("ADMIN_IDS", "1001")
os.environ.setdefault("DB_PATH", os.path.join(tempfile.mkdtemp(), "t.db"))

import pytest

import admin_nlu as n
import smart_chat as sc


def test_call_names_and_power():
    for text in ["سرور خاموش", "سرور خاموش شو", "ربات ساکت شو", "خاموش شو سرور", "سرور جان فعلا خاموش"]:
        assert n.power(text) == "off", text
    for text in ["سرور روشن", "سرور روشن شو", "ربات بیدار شو", "سرور دوباره جواب بده"]:
        assert n.power(text) == "on", text
    for text in ["خاموش", "سرور خاموش نشو", "محرومیت خودکار رو خاموش کن", "سرور بازی خاموش شده",
                 "سرور محرومیت خودکار رو خاموش کن", "چراغ رو خاموش کن"]:
        assert n.power(text) is None, text
    assert n.power("خاموش شو", addressed=True) == "off"
    assert n.parse("سرور علی رو محروم کن").name == "علی"
    assert n.parse("آمار سرور").intent == "stats"


def test_tone_parse():
    for text, value, body in [
        ("سرور بی‌ادب شو", "rude", ""), ("باادب شو", "polite", ""), ("سرور مؤدب باش", "polite", ""),
        ("لحن گروه رو بی ادب کن", "rude", "group"), ("با همه مودب باش", "polite", "group"),
        ("با علی رضایی بی‌ادب باش", "rude", "person"), ("علی رو بی ادب کن", "rude", "person"),
        ("سرور با این مودب باش", "polite", "person"), ("با من بی ادب حرف بزن", "rude", "me"),
        ("بی ادب نباش", "polite", ""), ("لحن علی رو آزاد کن", "free", "person"),
    ]:
        c = n.parse(text)
        assert c and (c.intent, c.value, c.body) == ("tone", value, body), (text, c)
    assert n.parse("با علی رضایی بی‌ادب باش").name == "علی رضایی"
    for text in ["خیلی بی ادبی", "چرا بی ادب شدی", "علی آدم مودبیه", "مودب نباش"]:
        c = n.parse(text)
        assert not c or c.intent != "tone", (text, c)
    assert n.parse("علی رو آزاد کن").intent == "unban"


def test_rude_replies_stay_kind_on_sensitive_topics():
    assert sc.private_reply("سلام", rude=True) in sc._R_RUDE["greet"]
    assert sc.private_reply("خسته شدم", rude=True) in sc._R["tired"]


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    import main  # noqa: F401  ثبت همه‌ی هندلرها با ترتیب واقعی
    import bot_core as core
    return core


def test_group_end_to_end(app, monkeypatch):
    from types import SimpleNamespace as NS
    from telebot import types
    core = app
    core.init_db()
    monkeypatch.setattr(core.bot, "threaded", False)
    owner, member, chat = 1001, 5550001, -100777
    monkeypatch.setattr(core, "ADMIN_IDS", {owner})
    sent = []
    ids = itertools.count(1)

    def fake_send(chat_id, text, *a, **k):
        sent.append(text)
        return NS(message_id=next(ids), chat=NS(id=chat_id))

    monkeypatch.setattr(core.bot, "send_message", fake_send)
    monkeypatch.setattr(core.bot, "reply_to", lambda m, text, *a, **k: fake_send(m.chat.id, text))
    monkeypatch.setattr(core.bot, "get_me", lambda: NS(id=999, username="studybot"))
    monkeypatch.setattr(core.bot, "get_chat_member", lambda *a: NS(status="member"))
    core.add_study_group(chat, "گروه آزمایشی", owner)
    core.set_group_tone(chat, "polite")
    core.set_setting(f"muted_chat:{chat}", "0")

    def say(uid, text, reply_to=None):
        sc._last_user.clear()
        data = {"message_id": next(ids), "date": int(time.time()), "text": text,
                "chat": {"id": chat, "type": "supergroup", "title": "گروه آزمایشی"},
                "from": {"id": uid, "is_bot": False, "first_name": "علی" if uid == member else "مدیر"}}
        if reply_to:
            data["reply_to_message"] = {"message_id": 1, "date": 1, "text": "x", "chat": data["chat"],
                                        "from": {"id": reply_to, "is_bot": False, "first_name": "علی"}}
        if text.startswith("/"):
            data["entities"] = [{"type": "bot_command", "offset": 0, "length": len(text)}]
        before = len(sent)
        core.bot.process_new_messages([types.Message.de_json(data)])
        return sent[before:]

    assert say(member, "سرور سلام")                               # «سرور» فهمیده می‌شود
    assert "ادمین" in say(member, "سرور خاموش")[0]               # عضو عادی نمی‌تواند خاموش کند
    assert not core.get_setting(f"muted_chat:{chat}", "0") == "1"
    assert "خاموش" in say(owner, "سرور خاموش")[0]
    for uid, text in [(member, "سرور سلام"), (owner, "سرور آمار ربات"), (owner, "/groupstats"), (member, "سرور روشن")]:
        assert say(uid, text) == [], text
    assert "روشنم" in say(owner, "سرور روشن")[0]
    assert say(member, "سرور سلام")

    assert "بی‌ادب" in say(owner, "سرور بی‌ادب شو")[0] and core.group_tone(chat) == "rude"
    assert say(member, "سرور سلام")[0] in sc._R_RUDE["greet"]
    assert "مودب" in say(member, "سرور با من مودب باش")[0] and core.base_tone(member, chat) == "polite"
    assert say(member, "سرور سلام")[0] in sc._R["greet"]
    say(owner, "سرور باادب شو")
    assert core.group_tone(chat) == "polite"
    say(owner, "سرور با این بی‌ادب باش", reply_to=member)
    assert core.locked_tone(member) == "rude" and core.group_tone(chat) == "polite"
    assert "قفل" in say(member, "سرور با من مودب باش")[0]
    assert "ادمین" in say(member, "سرور بی‌ادب شو")[0] and core.group_tone(chat) == "polite"   # لحن گروه فقط با ادمین
    say(owner, "سرور لحن این رو آزاد کن", reply_to=member)
    assert core.locked_tone(member) == ""
    # گپ خودمونی با ادمین و عضو
    assert say(owner, "سرور یه جوک بگو")[0] in sc.chatter.R["joke"][0]
    assert say(member, "سرور چطوری")[0] in sc._R["how"]
    assert say(member, "خوبم")[0] in sc.chatter._FOLLOW_R["glad"][0]
    assert say(owner, "سرور حالم خیلی بده")[0] in sc.chatter.R["sad"][0]
    assert say(owner, "دیشب نتونستم بخوابم")[0] in sc.chatter._FOLLOW_R["vent"][0]
    assert "متوجه نشدم" not in say(owner, "سرور آمار ربات")[0]
