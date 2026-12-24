# -*- coding: utf-8 -*-
from exam_center import site_access as sa


class Bot:
    def __init__(self):
        self.sent = []

    def send_message(self, chat, text, **kw):
        self.sent.append((chat, text, kw))


def _env(monkeypatch, mode=""):
    monkeypatch.setenv("SITE_URL", "https://example.test")
    monkeypatch.setenv("BOT_PAY_SECRET", "k" * 40)
    monkeypatch.setenv("EXAM_MODE", mode)


def test_default_mode_is_bot(monkeypatch):
    _env(monkeypatch)
    assert not sa.site_mode()
    _env(monkeypatch, "site")
    assert sa.site_mode()


def test_links_are_signed_and_never_repeat(monkeypatch):
    _env(monkeypatch)
    a, b = sa.login_url(5, now=1000), sa.login_url(5, now=1000)
    assert a != b and a.startswith("https://example.test/exam/login?d=5.1600.")


def test_denied_user_gets_no_link_and_nothing_is_sent_to_site(monkeypatch):
    _env(monkeypatch)
    monkeypatch.setattr(sa, "push", lambda *a, **k: (_ for _ in ()).throw(AssertionError("pushed")))
    bot = Bot()
    sa.send_link(bot, 1, 1, lambda uid: (False, "مسدود"))
    assert bot.sent[0][1] == "مسدود" and "reply_markup" not in bot.sent[0][2]


def test_no_link_when_site_is_down(monkeypatch):
    _env(monkeypatch)

    def down(*a, **k):
        raise sa.site_export.ExportError("down")

    monkeypatch.setattr(sa, "push", down)
    bot = Bot()
    sa.send_link(bot, 1, 1, lambda uid: (True, ""))
    assert "در دسترس نیست" in bot.sent[0][1] and "reply_markup" not in bot.sent[0][2]
