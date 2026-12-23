from exam_center.qbank import parse_text, validate


def test_same_stem_different_options_are_kept():
    base = {"question": "کدام گزینه صحیح است؟", "correct_option": 1, "chapter_no": 1}
    rows, errs = validate([{**base, "options": [f"{k}{i}" for i in range(4)]} for k in "abc"])
    assert not errs and len(rows) == 3


def test_unnumbered_question_after_answer_or_explanation():
    block = "الف) a\nب) b\nج) c\nد) d\nپاسخ: "
    for extra in ("", "\nتوضیح: شرح\n\nادامه‌ی شرح"):
        rows = parse_text(f"سوال اول؟\n{block}الف{extra}\n\nسوال دوم؟\n{block}د", {})
        assert [(r["question"], r["correct_option"]) for r in rows] == [("سوال اول؟", 1), ("سوال دوم؟", 4)]


def test_question_starting_with_number_is_not_cut():
    for stem in ("5-هیدروکسی‌تریپتامین کجا ترشح می‌شود؟", "2.5 لیتر سرم چه اثری دارد؟"):
        assert parse_text(stem, {})[0]["question"] == stem
    assert parse_text("1. متن سوال؟", {})[0]["question"] == "متن سوال؟"
