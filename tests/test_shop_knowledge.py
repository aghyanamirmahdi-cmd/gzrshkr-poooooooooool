from shop_bot import autoreply, knowledge, lexicon


def ask(q, available=()):
    return knowledge.answer(autoreply.understand(q), available)


def test_how_to_questions_are_answered():
    assert "لغو سفارش" in ask("چجوری سفارشم رو لغو کنم؟")[0]
    assert "فیش سفارش" in ask("فیش رو کجا بفرستم")[0]
    assert "ارسال فیش جدید" in ask("فیشم رد شده")[0]


def test_product_and_order_questions_are_left_alone():
    for q in ("کیف چنده", "سفارشم کجاست", "سلام", "ارسال دارید"):
        assert ask(q, ("web", "wheel")) is None


def test_features_that_are_off_are_not_promised():
    assert ask("گردونه") is None
    assert ask("گردونه", ("wheel",))
    assert ask("کی موجود میشه") is None


def test_spoken_messages_are_understood():
    cases = {"پولمو پس بدین": "human", "کنسلش کن": "cancel", "بسته من کجاست": "order",
             "پولو ریختم": "payment", "با تیپاکس هم میفرستید": "shipping", "آفر دارید": "discount",
             "چجوری ثبت سفارش کنم": "howto", "دستتون درد نکنه": "thanks", "sefaresh man koja ast": "order"}
    for q, kind in cases.items():
        assert autoreply.intent(autoreply.understand(q)) == kind, q
    assert autoreply.topic(autoreply.understand("اصله؟")) == "warranty"
    # product names must not start the gift finder or a payment answer
    for q in ("شمع تولد", "کیف پول"):
        assert not autoreply.intents(autoreply.understand(q)), q


def test_typos_and_complaints():
    cases = {"قمیت": None, "بسته شکسته بود": "human", "درگاه ندارید": "payment", "پستچی نیاورده": "order",
             "باشه": "thanks", "برای مامانم چی بگیرم": "gift"}
    for q, kind in cases.items():
        if kind:
            assert autoreply.intent(autoreply.understand(q)) == kind, q
    assert autoreply.understand("قمیت") == "قیمت"
    for q in ("کرم ضد آفتاب", "آینه جیبی", "برای مامانم کیف دارید"):
        assert "gift" not in autoreply.intents(autoreply.understand(q)), q


class _Products:
    def __init__(self, *titles):
        self.rows = [{"id": i, "title": t, "category": ""} for i, t in enumerate(titles, 1)]

    def setting(self, key, default=""):
        return default

    def all(self, sql):
        return self.rows


def test_synonyms_find_the_product():
    db = _Products("هدفون بلوتوثی", "ادکلن مردانه", "کیف چرم")
    for q, pid in (("هندزفری دارید", 1), ("عطر چنده", 2), ("ایرپاد میخوام", 1)):
        assert autoreply.find_products(db, autoreply.understand(q), synonyms=lexicon.load()["syn"]) == [pid], q
    assert autoreply.find_products(db, "ساعت") == []


def test_colour_follow_ups():
    variants = [{"color": "مشکی", "size": "", "title": ""}]
    for q in ("مشکیشو دارید", "قیمتشو", "رنگاشو"):
        assert autoreply.is_follow_up(autoreply.understand(q), variants), q


def test_training_file_teaches_everything(tmp_path, monkeypatch):
    path = tmp_path / "training.txt"
    path.write_text("غلط: قیمط = قیمت\nپرداخت: پوز دارید\nضمانت: فیک نیست\nهم‌معنی: فلاسک، ترموس\n"
                    "جواب: نمایشگاه = بله\nپاسخ تحویل: سه روز\nبی‌ربط\n", encoding="utf-8")
    monkeypatch.setattr(lexicon, "FILE", path)
    lex = lexicon.load()
    assert autoreply.understand("قیمط", lex["fix"]) == "قیمت"
    assert autoreply.intents(autoreply.understand("پوز دارید؟"), lex["phrases"])[0] == "payment"
    assert autoreply.topics(autoreply.understand("فیک نیست؟"), lex["phrases"]) == ["warranty"]
    assert autoreply.faq_answer(lex["faq"], "نمایشگاه") == "بله"
    assert lex["replies"] == {"delivery": "سه روز"} and ["فلاسک", "ترموس"] in lex["syn"]


def test_shipped_training_file_has_no_bad_lines():
    for line in lexicon.FILE.read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            lexicon.parse(line)
