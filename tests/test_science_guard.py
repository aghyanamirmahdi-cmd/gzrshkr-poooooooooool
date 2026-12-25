import json
import os

import pytest

import smart_chat

PATH = os.path.join(os.path.dirname(__file__), "..", "data", "slang.json")
WRAPS = ["چرا {} از نظر علمی؟", "مکانیسم {} چیه", "علت پزشکی {} چیست", "معنی {} چیه"]


def _kind(text):
    return smart_chat._intent(smart_chat.norm(text), text)


def test_phrase_inside_science_question_is_not_chat():
    with open(PATH, encoding="utf-8") as f:
        phrases = json.load(f)
    wrong = [w.format(p) for p in phrases for w in WRAPS if _kind(w.format(p))]
    assert wrong == []


@pytest.mark.parametrize("text,kind", [("شکمم داره غر میزنه", "hungry"), ("چرا دستم به درس نمیره", "nostart"),
                                       ("از نظر علمی چطور درس بخونم", "plan")])
def test_personal_messages_still_understood(text, kind):
    assert _kind(text) == kind
