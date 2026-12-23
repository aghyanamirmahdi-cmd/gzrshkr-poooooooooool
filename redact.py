# -*- coding: utf-8 -*-
"""توکن ربات از متن خطا پاک شود (خطاهای شبکه آدرس api.telegram.org/bot<TOKEN> را دارند)."""
import re

_TOKEN = re.compile(r"\d{5,}:[A-Za-z0-9_-]{30,}")


def redact(value) -> str:
    return _TOKEN.sub("[توکن پنهان شد]", str(value))
