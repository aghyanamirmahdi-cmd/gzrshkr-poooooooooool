# -*- coding: utf-8 -*-
"""تشخیص کالای مشکوک با واژه‌نامه (فقط متن؛ عکس‌ها بررسی نمی‌شوند)."""
import json
import os
import re
from functools import lru_cache

_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "suspicious_words.json")
_SAFE_BEFORE = ("بدون", "غیر", "ضد")
_SAFE_PHRASES = ("تفنگ اب پاش", "تفنگ چسب", "تفنگ حرارتی", "تفنگ حباب ساز",
                 "تفنگ ماساژ", "ماساژور تفنگی", "عطر شراب", "رنگ شرابی",
                 "فیلم دوربین", "فیلم عکاسی", "استرچ فیلم", "پوستر فیلم", "فیلم محافظ")


def normalize(text):
    text = str(text or "").lower().replace("ي", "ی").replace("ك", "ک").replace("آ", "ا").replace("ـ", "")
    text = re.sub(r"[\u064b-\u065f\u00ad\u200b\u200d-\u200f\u2060\ufeff]", "", text)
    return " ".join(re.sub(r"[^\w]+", " ", text).split())


@lru_cache(maxsize=1)
def _words():
    with open(_PATH, encoding="utf-8") as f:
        return {cat: [normalize(w) for w in words] for cat, words in json.load(f).items()}


def detect(title, description="", extra=()):
    """[(دسته, کلمه), ...]؛ کلمه باید کامل باشد (با پسوند جمع یا «ی»)."""
    raw = f"{title} {description}"
    # نیم‌فاصله یک بار فاصله و یک بار «هیچ» حساب می‌شود («تر‌یاک»)
    text = normalize(raw)
    if "\u200c" in raw:
        text += " | " + normalize(raw.replace("\u200c", ""))
    for phrase in _SAFE_PHRASES:
        text = text.replace(phrase, " ")
    groups = dict(_words())
    if "اسباب بازی" in text:   # تفنگِ اسباب‌بازی سلاح نیست
        groups.pop("سلاح و مهمات", None)
    groups["واژه‌های تو"] = [normalize(w) for w in extra]
    hits = []
    for category, words in groups.items():
        for word in filter(None, words):
            for m in re.finditer(rf"(?<!\w){re.escape(word)}(?: ?ها)?(?:ی|یی)?(?!\w)", text):
                before = text[:m.start()].split()
                if not before or before[-1] not in _SAFE_BEFORE:
                    hits.append((category, word))
                    break
    return hits
