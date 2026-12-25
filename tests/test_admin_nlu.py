import admin_nlu as n


def p(text):
    c = n.parse(text)
    return c and c.intent


def test_commands():
    for text, intent in [
        ("علی رضایی رو محروم کن", "ban"), ("ربات محرومش کن", "ban"), ("۱۲۳۴۵۶ رو سه روز مسدود کن", "ban"),
        ("123456 رو آزاد کن", "unban"), ("محرومیت علی رو بردار", "unban"), ("همه محروما رو آزاد کن", "unban_all"),
        ("لیست محروم ها رو بده", "list_banned"), ("کاربر علی رو حذف کن", "delete"),
        ("به همه بگو: فردا کلاس نیست", "broadcast"), ("پیام همگانی بفرست", "broadcast"),
        ("به علی پیام بده: سلام", "message_user"), ("به علی ۳۰ روز vip بده", "vip"),
        ("123456 رو مجاز کن", "allow"), ("دسترسی علی رو قطع کن", "disallow"),
        ("اطلاعات علی رو بده", "user_info"), ("آمار ربات", "stats"), ("وضعیت ربات", "stats"),
        ("کیا امروز گزارش ندادن؟", "who_missing"), ("امروز چند نفر گزارش دادن", "today_summary"),
        ("به کسایی که گزارش ندادن یادآوری کن", "remind_missing"), ("گزارش امروز رو بفرست", "report_now"),
        ("مدت محرومیت رو ۵ روز کن", "set_ban_days"), ("محرومیت خودکار رو خاموش کن", "autoban"),
        ("اکسل بده", "export"), ("این گروه رو ثبت کن", "add_group"), ("این گروه رو حذف کن", "remove_group"),
        ("چی بلدی؟", "help"), ("ربات رو ریست کن", "use_button"), ("همه رو محروم کن", "use_button"),
    ]:
        assert p(text) == intent, (text, p(text))


def test_never_acts_on_negation_or_chat():
    for text in ["علی رو محروم نکن", "نمیخوام حذفش کنی", "به همه پیام نده"]:
        assert p(text) == "negated", text
    for text in ["سلام", "چرا علی محروم شد؟", "امروز چقدر خوندم", "دیروز محرومش کردم", "این پیام رو پاک کن",
                 "گزارشم رو پاک کن", "علی دیروز حذف شد", "امتحان خیلی سخت بود", "4 ساعت، 60 تست"]:
        assert p(text) is None, (text, p(text))


def test_details():
    c = n.parse("علی رضایی رو یک هفته محروم کن")
    assert (c.name, c.days) == ("علی رضایی", 7)
    assert n.parse("ربات محرومش کن").pronoun
    assert n.parse("به همه بگو: ساعت ۸:۳۰ جلسه داریم").body == "ساعت ۸:۳۰ جلسه داریم"
    assert n.yes_no("آره") is True and n.yes_no("نه") is False and n.yes_no("نه بابا چه خبر") is None
