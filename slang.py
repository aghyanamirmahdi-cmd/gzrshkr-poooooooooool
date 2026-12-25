# -*- coding: utf-8 -*-
"""اصطلاح‌های محاوره‌ای → موضوع. برای اضافه‌کردن، فقط data/slang.json را ویرایش کن («اصطلاح»: «موضوع»).

کلِ پیام باید همان اصطلاح باشد؛ اصطلاح‌های چندکلمه‌ای داخل جمله‌ی کوتاه هم پیدا می‌شوند.
"""
import json
import os
import re

PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "slang.json")
_table = None


def _load(clean):
    global _table
    if _table is None:
        try:
            with open(PATH, encoding="utf-8") as f:
                _table = {clean(p): k for p, k in json.load(f).items()}
        except Exception as e:
            print(f"[slang] {e!r}")
            _table = {}
    return _table


def exact(t: str, clean):
    return _load(clean).get(t)


def inside(t: str, clean):
    words = t.split()
    if len(words) > 8 or re.search(r"(?<!\w)(?:نیستم|نیست|نشدم|نکردم|نمیشم)(?!\w)", t):
        return None
    for phrase, kind in _load(clean).items():
        if " " in phrase and re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", t):
            return kind
    return None
