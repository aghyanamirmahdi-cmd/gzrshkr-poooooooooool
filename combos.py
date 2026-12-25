# -*- coding: utf-8 -*-
"""ترکیب کلمه‌ها در جمله: هر قاعده چند گروه کلمه دارد و همه باید نزدیک هم باشند (با هر ترتیبی).

قاعده‌ها و گروه‌ها در data/combos.json هستند؛ برای توسعه فقط همان فایل را ویرایش کن.
قاعده‌ای که گروه‌های بیشتری دارد (دقیق‌تر است) برنده می‌شود.
"""
import json
import os
import re

from words import _SUFFIXES

PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "combos.json")
WINDOW = 8              # بیشترین فاصله‌ی کلمه‌های یک قاعده
_NEG = {"نیستم", "نیست", "نشدم", "نه", "نمیشم", "ندارم", "نداره"}
_ENDINGS = set(_SUFFIXES) | {"ن", "ه", "یه", "ست", "ش", "مو", "امو", "ای", "ا", "ام"}
_data = None


def _load(clean):
    global _data
    if _data is None:
        try:
            with open(PATH, encoding="utf-8") as f:
                raw = json.load(f)
            groups = {n: {clean(w) for w in ws.split()} for n, ws in raw["groups"].items()}
            rules = [(r["kind"], [groups[g] for g in r["need"]]) for r in raw["rules"]]
            _data = sorted(rules, key=lambda r: -len(r[1]))
        except Exception as e:
            print(f"[combos] {e!r}")
            _data = []
    return _data


def _is(token: str, word: str) -> bool:
    return token == word or (len(word) >= 2 and token.startswith(word) and token[len(word):] in _ENDINGS)


def match(t: str, clean):
    """t: متن نرمال‌شده. نام موضوع یا None."""
    tokens = t.split()
    if not 2 <= len(tokens) <= 18 or re.search(r"\d", t):
        return None
    for kind, groups in _load(clean):
        used, spots = set(), []
        for group in groups:
            i = next((i for i, tok in enumerate(tokens) if i not in used and any(_is(tok, w) for w in group)), None)
            if i is None:
                break
            used.add(i)
            spots.append(i)
        else:
            # «استرس ندارم» را برعکس نفهمیم: نفیِ بیرون از قاعده یعنی حدس نزن
            negated = any(tok in _NEG for i, tok in enumerate(tokens) if i not in used)
            if max(spots) - min(spots) <= WINDOW and not negated:
                return kind
    return None
