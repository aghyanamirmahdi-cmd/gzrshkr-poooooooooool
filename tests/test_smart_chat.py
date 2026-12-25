import smart_chat as s


def test_step_values_pass_through():
    for text, where in [("3.5", "study_hours"), ("60", "tests_count"), ("زیست", "subjects"),
                        ("امروز اشتباه زیاد داشتم ولی خوب بود", "notes"), ("✅ ثبت گزارش", "confirm"),
                        ("↩️ مرحله قبل", "notes"), ("⏭ ندارم", "notes"), ("-", "notes"),
                        ("📝 قدم‌به‌قدم", "start"), ("4 ساعت، 60 تست", "start")]:
        assert s.report_slip(text, where) is None, text


def test_slips_are_guided():
    for text in ["اشتباه شد", "ای وای اشتباه زدم 😅", "چی بنویسم؟", "سلاااام", "؟", "نمی‌دونم"]:
        assert s.report_slip(text, "subjects"), text


def test_crisis():
    assert s.crisis_reply("دیگه می‌خوام بمیرم")
    assert not s.crisis_reply("خودکشی سلولی یا آپوپتوز")


def test_group_is_quiet_unless_needed():
    kw = dict(chat_id=-1, now=10_000.0)
    assert s.group_reply("سلام بچه‌ها", user_id=1, **kw) is None
    assert s.group_reply("این ربات دیروز قطع بود", user_id=2, **kw) is None
    assert s.group_reply("من ۴ ساعت خوندم", user_id=3, **kw) is None
    assert s.group_reply("سلام ربات", user_id=4, **kw)
    assert s.group_reply("چطوری گزارش ثبت کنم؟", user_id=5, **kw)
    assert s.group_reply("حوصله درس ندارم", user_id=6, **kw) is None       # فاصله‌ی زمانی


def test_private():
    assert "ثبت نشده" in s.private_reply("امروز ۴ ساعت خوندم")
    assert "@x" in s.private_reply("تمدید vip", "@x")
    assert s.private_reply("qwerty")


def test_more_slips_and_intents():
    for text in ["بیخیال", "تاریخ رو اشتباه زدم", "از اول", "صبر کن", "یادم نیست"]:
        assert s.report_slip(text, "subjects"), text
    assert "بدون درس" in s.report_slip("هیچی", "subjects")
    assert s.report_slip("هیچی", "notes") is None
    for text in ["امتحانمو خوب دادم", "سرما خوردم", "یادم رفت گزارش بدم"]:
        assert s.understood(text), text
    assert not s.understood("qwerty")


def test_typos_finglish_and_topics():
    for text in ["salam", "slm", "مرثی", "گذارش چطوری ثبت کنم", "استرس امتحان دارم", "کیف پولم کجاست", "مدال‌هام کو"]:
        assert s.understood(text), text


def test_data_query():
    assert s.data_query("امروز چقدر خوندم؟") == "today"
    assert s.data_query("این هفته چند ساعت خوندم") == "week"
    assert s.data_query("آمار ماه من") == "month"
    assert s.data_query("استریکم چنده") == "streak"
    assert s.data_query("چقدر هوا سرده") is None
    assert s.data_query("امروز ۴ ساعت خوندم") is None
