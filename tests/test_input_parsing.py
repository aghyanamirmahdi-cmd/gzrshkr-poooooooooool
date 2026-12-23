# -*- coding: utf-8 -*-
import pytest

import report_input


@pytest.mark.parametrize("text,hours", [
    ("۲ ساعت و نیم", 2.5), ("2 و نیم ساعت", 2.5), ("۳ ساعت و ربع", 3.25), ("دو ساعت و نیم", 2.5),
    ("دو ساعت و ربع", 2.25), ("یک ساعت و نیم", 1.5), ("۱ ساعت و ۳۰ دقیقه", 1.5), ("نیم ساعت", 0.5),
    ("۲ ساعت", 2.0), ("3:30", 3.5),
])
def test_parse_hours(text, hours):
    assert report_input.parse_hours(text) == hours


@pytest.mark.parametrize("text,hours", [
    ("یک ساعت و سی دقیقه", 1.5), ("دو ساعت و چهل و پنج دقیقه", 2.75), ("یه ساعت", 1.0),
    ("ربع ساعت", 0.25), ("سه ربع ساعت", 0.75), ("۲ ساعت و ربع", 2.25),
])
def test_parse_hours_words(text, hours):
    assert report_input.parse_hours(text) == hours


@pytest.mark.parametrize("text,expected", [
    ("امروز ۴ ساعت خوندم ۵۰ تا تست زدم", (4, 50, None, None)),
    ("۴ساعت۵۰تست", (4, 50, None, None)),
    ("ساعت ۵ تست ۴۰", (5, 40, None, None)),
    ("تست ۵۰ صفحه ۲۰ ساعت ۳", (3, 50, 20, None)),
    ("۳ ساعت ۵۰ تا زدم", (3, 50, None, None)),
    ("بیست و پنج صفحه و سه ساعت", (3, None, 25, None)),
    ("صد و بیست تست", (None, 120, None, None)),
    ("۲ ساعت فیزیو ۳ ساعت آناتومی", (5, None, None, "فیزیو، آناتومی")),
    ("کلا ۵ ساعت، ۲ ساعت فیزیو", (5, None, None, "فیزیو")),
    ("از ۸ تا ۱۲:۳۰ خوندم", (4.5, None, None, None)),
    ("از ساعت ۱۰ شب تا ۱ خوندم", (3, None, None, None)),
    ("از صفحه ۱۰ تا ۳۰ و ۲ ساعت", (2, None, 21, None)),
    ("تست نزدم، ۳ ساعت خوندم", (3, 0, None, None)),
    ("امروز هیچی نخوندم", (0, None, None, None)),
    ("4h 30", (4.5, None, None, None)),
    ("3 saat 40 test", (3, 40, None, None)),
    ("۴ و نیم", (4.5, None, None, None)),
    ("۱۲ ص فارما ۲ ساعت", (2, None, 12, "فارما")),
    ("مطالعه ۵۰ تست", (None, 50, None, None)),
])
def test_parse_free_text(text, expected):
    r = report_input.parse_report_text(text)
    got = tuple(r.get(k) for k in ("study_hours", "tests_count", "pages_count", "subjects"))
    assert got == expected


def test_parse_vague_range_asks_instead_of_guessing():
    r = report_input.parse_report_text("۳ تا ۴ ساعت، ۲۰ تست")
    assert "study_hours" not in r and r["tests_count"] == 20 and r["_errors"]


def test_parse_free_note():
    r = report_input.parse_report_text("۳ ساعت آناتومی ولی خیلی خسته بودم")
    assert r["subjects"] == "آناتومی" and r["notes"] == "ولی خیلی خسته بودم"


@pytest.mark.parametrize("text,count", [("۵۰ تا", 50), ("پنجاه تا تست", 50), ("نزدم", 0), ("چند تا", None)])
def test_parse_count(text, count):
    assert report_input.parse_count(text) == count


def test_parse_two_or_three_hours_is_vague():
    r = report_input.parse_report_text("دو سه ساعت")
    assert "study_hours" not in r and r["_errors"]


@pytest.mark.parametrize("text,hours,tests", [
    ("ساعت و نیم خوندم", 1.5, None), ("نصف ساعت", 0.5, None), ("۵ ساعت ربع کم", 4.75, None),
    ("یه ربع کم ۳ ساعت", 2.75, None), ("۳ تا ۵۰ تایی تست، ۲ ساعت", 2, 150), ("تایم مطالعه ۵", 5, None),
    ("۴ تا پومودورو", 1.67, None), ("۲ پومودورو ۵۰ دقیقه ای", 1.67, None), ("۲ ساعت و خورده‌ای", 2, None),
])
def test_parse_more_phrases(text, hours, tests):
    r = report_input.parse_report_text(text)
    assert (r.get("study_hours"), r.get("tests_count"), r.get("subjects")) == (hours, tests, None)


@pytest.mark.parametrize("text,hours,tests", [
    ("۳ ساعن ۴۰ تسا", 3, 40), ("سه سعات", 3, None), ("۹۰ دقیفه", 1.5, None),
    ("۳ پارت ۹۰ دقیقه ای", 4.5, None), ("۲ تا جلسه ۲ ساعته", 4, None),
])
def test_parse_typos_and_sessions(text, hours, tests):
    r = report_input.parse_report_text(text)
    assert (r.get("study_hours"), r.get("tests_count")) == (hours, tests)


def test_parse_warns_about_unused_numbers():
    r = report_input.parse_report_text("۳ ساعت فیزیو ۱۷")
    assert r["study_hours"] == 3 and "17" in r["_errors"][0]


def test_parse_keeps_forearm():
    assert report_input.parse_report_text("۲ ساعت ساعد")["subjects"] == "ساعد"


def test_add_to_existing_report():
    assert report_input.wants_add("۲ ساعت دیگه خوندم") and report_input.wants_add("+۲۰ تست")
    assert not report_input.wants_add("۲ ساعت خوندم")
    old = {"study_hours": 3, "tests_count": 10, "subjects": "زیست"}
    r = report_input.add_to(old, report_input.parse_report_text("۲ ساعت دیگه خوندم، شیمی"))
    assert r["study_hours"] == 5 and r["subjects"] == "زیست، شیمی" and "tests_count" not in r
    assert report_input.mentions_yesterday("دیشب ۳ ساعت")
