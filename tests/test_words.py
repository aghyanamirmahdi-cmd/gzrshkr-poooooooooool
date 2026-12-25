# -*- coding: utf-8 -*-
"""جمله‌هایی که عیناً در هیچ الگویی نیستند باید از روی کلمه‌ها فهمیده شوند."""
import admin_nlu as n
import smart_chat as s


def kind(text):
    return s._intent(s.norm(text), text)


CASES = [
    ("گزارشمو از کجا باید وارد کنم", "howto"), ("راه ثبت کردن گزارش چیه", "howto"),
    ("گزارش دیشبم اشتباهی رفت چیکارش کنم", "fix"), ("واسه امتحانام خیلی اضطراب دارم", "stress"),
    ("امتهان آناتومی رو گند زدم", "bad_exam"), ("واقعا دیگه کشش ندارم خیلی خستم", "tired"),
    ("امروز اصلا حوصله ی خوندن ندارم", "tired"), ("با دوستم دعوا کردم اعصابم ریخته بهم", "sad"),
    ("فکر کنم تب دارم", "sick"), ("یه برنامه واسه درسام میخوام", "plan"),
    ("نمیدونم چجوری واسه علوم پایه بخونم", "plan"), ("این اینستا نمیذاره تمرکز کنم", "phone"),
    ("سکه هامو از کجا ببینم", "coins"), ("مدالای من کجان", "medals"), ("کیف پولمو میخوام شارژ کنم", "wallet"),
    ("میخوام رتبمو ببینم", "rank"), ("مسابقه چجوریه", "league"), ("یه چیز بامزه تعریف کن بخندیم", "joke"),
    ("مغزم دیگه نمیکشه", "tired"), ("سرم خیلی درد میکنه", "sick"), ("دلم واسه خونه تنگ شده", "sad"),
    ("دیشب یادم رفت بزنمش", "late"), ("اشتراکم کی تموم میشه", "vip"), ("درس خوندنم نمیاد", "tired"),
    ("خیلی گشنمه الان", "hungry"), ("ممنونتم واقعا", "thanks"), ("عجب ربات خنگیه", "insult"),
]


def test_understands_free_wording():
    wrong = [(t, k, kind(t)) for t, k in CASES if kind(t) != k]
    assert not wrong, wrong


def test_does_not_guess_wildly():
    for text in ["اصلا خسته نیستم", "درست شد", "فیلم دیشب رو دیدی", "قیمت دلار", "پدربزرگم رفت خونه", "qwerty"]:
        assert kind(text) is None, (text, kind(text))


def test_crisis_wording():
    for text in ["از زندگی خسته ام", "زندگی دیگه بسمه", "میخوام زندگیمو تموم کنم"]:
        assert s.crisis_reply(text), text


def test_own_stats_free_wording():
    assert s.data_query("ساعت مطالعه امروزم") == "today"
    assert s.data_query("تستام تو این هفته") == "week"
    assert s.data_query("امروز مطالعه ام خیلی خوب بود واقعا دمم گرم") is None


def test_commands_free_wording():
    assert n.power("سرور یه کم ساکت باش لطفا") == "off"
    assert n.power("سرور دیگه چیزی نگو") == "off"
    assert n.power("سرور حالا روشن شو دیگه") == "on"
    assert n.power("سرور چراغ خاموش شد") is None
    assert n.parse("سرور یکم بی ادب تر").value == "rude"
    assert n.parse("میشه مودبانه حرف بزنی").value == "polite"
    for text, intent in [("کیا هنوز گزارششون مونده", "who_missing"), ("غایبای امروز", "who_missing"),
                         ("اسم محرومای ربات", "list_banned"), ("فایل اکسل", "export")]:
        c = n.parse(text)
        assert c and c.intent == intent, (text, c)


def test_v178_new_topics_and_fixed_mistakes():
    cases = [
        ("حالم اصلا خوب نیست", "unwell"), ("خوب نیستم", "unwell"), ("نمره خوبی نگرفتم", "bad_exam"),
        ("قبول نشدم", "bad_exam"), ("فردا امتحان دارم هیچی نخوندم", "cram"), ("عقبم از درسا", "behind"),
        ("کلی درس مونده رو هم", "behind"), ("پولم کم شد ولی شارژ نشد", "pay"), ("ربات کار نمیکنه", "bug"),
        ("دکمه ها کار نمیکنن", "bug"), ("پشتیبانی کجاست", "support"), ("میخوام با ادمین حرف بزنم", "support"),
        ("اسممو چجوری عوض کنم", "nickname"), ("دیگه پیام نده", "reminder"), ("چیکار میتونی بکنی", "can"),
        ("خیلی خوشحالم", "happy"), ("kheili khastam", "tired"), ("emtehan daram esteres daram", "stress"),
        ("gozaresh chejoori sabt konam", "howto"),
    ]
    wrong = [(t, k, kind(t)) for t, k in cases if kind(t) != k]
    assert not wrong, wrong
    assert kind("لینک دعوتم کو") != "sad"
    for text in cases:
        assert s.private_reply(text[0])
    assert s.crisis_reply("mikham bemiram")


def test_every_slang_phrase_is_understood():
    import json
    import slang
    with open(slang.PATH, encoding="utf-8") as f:
        table = json.load(f)
    wrong = [(p, k, kind(p)) for p, k in table.items() if kind(p) != k]
    assert not wrong, wrong
    assert all(s.private_reply(p) for p in table)
    assert kind("چشمم ضعیف شده") != "ok"
