import kb
import smart_chat as s


def test_exact_forms():
    for text in ["هموستاز", "هموستاز چیه؟", "هم ایستایی یعنی چی", "تعریف Homeostasis", "منظور از هموستاز چیست"]:
        assert "محیط داخلی" in (kb.answer(text) or ""), text
    assert "محیط داخلی" in s.private_reply("هموستاز چیه")
    assert s.group_reply("ربات سیناپس چیه", chat_id=-5, user_id=501, now=99_999.0)


def test_never_guesses_similar_words():
    kb.set_source(lambda: [(["هیپرکالمی"], "پتاسیم خون بالا")])
    try:
        assert kb.answer("هیپوکالمی چیه") is None
        assert "هیپرکالمی" in kb.suggest("هیپوکالمی چیه")
        assert kb.answer("امروز درباره هیپرکالمی خوندم") is None
    finally:
        kb.set_source(lambda: [])


def test_lesson():
    assert kb.parse_lesson("الف | ب = توضیح") == (["الف", "ب"], "توضیح")
    assert kb.parse_lesson("بدون مساوی") is None
