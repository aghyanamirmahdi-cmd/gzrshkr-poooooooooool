# -*- coding: utf-8 -*-
import logging
import sys
import time

import admin_alert


class Bot:
    def __init__(self):
        self.sent = []

    def send_message(self, chat_id, text, **kw):
        self.sent.append((chat_id, text))


def test_admin_is_told_once_and_secrets_are_hidden():
    bot, token = Bot(), "123456789:" + "A" * 35
    old = sys.stdout, sys.stderr, sys.excepthook
    try:
        admin_alert.install(bot, {1})
        print("handler error:", token)
        print("handler error:", token)
        print("send error: Forbidden: bot was blocked by the user")
        print("polling error: Read timed out")
        print("[error] Traceback (most recent call last):\n  File x\nValueError: bad <value>")
        logging.getLogger("shop").error("stock worker failed")
        time.sleep(0.3)
    finally:
        sys.stdout, sys.stderr, sys.excepthook = old
    texts = [t for _, t in bot.sent]
    assert len(texts) == 3
    assert token not in "".join(texts) and "&lt;value&gt;" in texts[1]
