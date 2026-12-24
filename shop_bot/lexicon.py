# -*- coding: utf-8 -*-
"""What the assistant can be taught, one rule per line.

Rules come only from training.txt, shipped with the code. Nothing sent through
Telegram or stored in the shop database can teach the assistant.
"""
import logging
from pathlib import Path

from . import autoreply

log = logging.getLogger(__name__)
FILE = Path(__file__).with_name("training.txt")

MEANINGS = {"پشتیبان": "human", "لغو": "cancel", "پیگیری": "order", "خرید": "howto", "پرداخت": "payment",
            "ارسال": "shipping", "تخفیف": "discount", "هدیه": "gift", "پرفروش": "best", "جدید": "newest",
            "ارزان": "cheap", "محصولات": "catalog", "درباره": "about", "سلام": "greet", "تشکر": "thanks",
            "تحویل": "delivery", "مرجوعی": "return", "ضمانت": "warranty", "درمحل": "cod",
            "اقساط": "installment", "حضوری": "visit", "سایز": "size", "کادوپیچ": "giftwrap", "عمده": "wholesale"}
SYNONYM, SPELLING, ANSWER, REPLY = "هم معنی", "غلط", "جواب", "پاسخ "


def _split(text):
    return [w.strip() for w in text.replace("،", ",").split(",") if autoreply.normalize(w)]


def parse(line):
    """One rule as (kind, value); ValueError with a Persian reason."""
    head, sep, body = line.partition(":")
    head = autoreply.normalize(head)
    if not sep:
        raise ValueError("بعد از نوع دستور «:» بگذار")
    if head == SYNONYM:
        words = _split(body)
        if len(words) < 2:
            raise ValueError("حداقل دو اسم با ویرگول لازم است")
        return "syn", words
    if head == SPELLING:
        wrong, eq, right = body.partition("=")
        wrong, right = autoreply.normalize(wrong), autoreply.normalize(right)
        if not eq or len(wrong.split()) != 1 or not right:
            raise ValueError("قالب: غلط: کلمه‌ی غلط = کلمه‌ی درست")
        return "fix", (wrong, right)
    if head == ANSWER:
        keys, eq, answer = body.partition("=")
        keys, answer = _split(keys), answer.strip().replace("\\n", "\n")
        if not eq or not keys or not answer or len(answer) > 1000:
            raise ValueError("قالب: جواب: کلمه۱، کلمه۲ = پاسخ (حداکثر ۱۰۰۰ نویسه)")
        return "faq", {"k": keys, "a": answer}
    if head.startswith(REPLY):
        key = MEANINGS.get(head[len(REPLY):])
        answer = body.strip().replace("\\n", "\n")
        if key not in autoreply.TOPICS or not answer or len(answer) > 1000:
            raise ValueError("قالب: پاسخ تحویل: متن (فقط برای موضوع‌های فروشگاه)")
        return "reply", (key, answer)
    if head in MEANINGS:
        words = _split(body)
        if not words:
            raise ValueError("عبارتی نوشته نشده")
        return MEANINGS[head], words
    raise ValueError(f"نوع «{head}» را نمی‌شناسم")


def load():
    """All rules, ready for the engine."""
    out = {"fix": {}, "syn": [], "phrases": {}, "faq": [], "replies": {}}
    for line in FILE.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        try:
            kind, value = parse(line)
        except ValueError as exc:
            log.warning("training.txt: %s (%s)", line[:60], exc)
            continue  # one bad line must not silence the assistant
        if kind == "fix":
            out["fix"][value[0]] = value[1]
        elif kind == "reply":
            out["replies"][value[0]] = value[1]
        elif kind in ("syn", "faq"):
            out[kind].append(value)
        else:
            out["phrases"].setdefault(kind, []).extend(value)
    return out
