# -*- coding: utf-8 -*-
"""پاسخ‌گوی مهربان (قانون‌محور، بدون سرویس بیرونی). فقط متن تولید می‌کند؛ به تلگرام وابسته نیست.

قاعده: هیچ‌وقت جلوی دکمه، دستور یا مقدار درستِ یک مرحله را نمی‌گیرد.
"""
import random
import re
import time

import chatter
import combos
import kb
import slang
import words

GROUP_COOLDOWN = 30 * 60      # پیامی که ربات را صدا نزده: هر گروه حداکثر نیم‌ساعت یک جواب
USER_COOLDOWN = 4             # کسی که ربات را صدا زده: فقط جلوی رگبار پیام را می‌گیرد
_last_group, _last_user = {}, {}


def norm(t: str) -> str:
    t = (t or "").replace("ي", "ی").replace("ك", "ک").replace("\u200c", " ")
    t = re.sub(r"[^\w\s]|_|ـ", " ", t)                 # نقطه‌گذاری و ایموجی
    t = re.sub(r"([^\W\d])\1{2,}", r"\1", t)           # سلاااام → سلام
    return " ".join(t.split()).lower()


# ---------- محاوره، غلط تایپی و فینگلیش (فقط برای فهمیدن منظور؛ متنِ کاربر عوض نمی‌شود) ----------
_WORDS = {
    "salam": "سلام", "slm": "سلام", "merci": "مرسی", "mersi": "مرسی", "mamnoon": "ممنون", "mamnon": "ممنون",
    "khobi": "خوبی", "khoobi": "خوبی", "chetori": "چطوری", "khaste": "خسته", "shodam": "شدم",
    "komak": "کمک", "robot": "ربات", "bye": "خداحافظ", "server": "سرور", "chetor": "چطور", "khubi": "خوبی",
    "halet": "حالت", "chetore": "چطوره", "che": "چه", "khabar": "خبر", "sobh": "صبح", "shab": "شب", "bekheir": "بخیر",
    "bekheyr": "بخیر", "joke": "جوک", "jok": "جوک", "damet": "دمت", "garm": "گرم", "halam": "حالم", "bade": "بده",
    # فینگلیش
    "khastam": "خستم", "kheili": "خیلی", "kheyli": "خیلی", "emtehan": "امتحان", "daram": "دارم", "nadaram": "ندارم",
    "esteres": "استرس", "estres": "استرس", "hoseleh": "حوصله", "hosele": "حوصله", "gozaresh": "گزارش",
    "chejoori": "چجوری", "chejori": "چجوری", "sabt": "ثبت", "konam": "کنم", "dars": "درس", "bekhoonam": "بخونم",
    "nakhoondam": "نخوندم", "farda": "فردا", "emrooz": "امروز", "khoob": "خوب", "khoobam": "خوبم", "khubam": "خوبم",
    "nistam": "نیستم", "nist": "نیست", "mikham": "میخوام", "bemiram": "بمیرم", "khodkoshi": "خودکشی",
    "چطوریایی": "چطوری", "چطورایی": "چطوری", "خوفی": "خوبی", "مخسی": "مرسی", "درود": "سلام",
    "سلم": "سلام", "صلام": "سلام", "مرثی": "مرسی", "خسه": "خسته", "گذارش": "گزارش", "گزراش": "گزارش",
    "گزارشم": "گزارش", "امتحانم": "امتحان", "امتحانمو": "امتحان", "امتحانو": "امتحان",
    "چجور": "چطور", "چطو": "چطور", "چقد": "چقدر", "چنقدر": "چقدر", "استریکمو": "استریک",
}
_VOCAB = ("امتحان", "استریک", "انگیزه", "استرس", "گزارش", "خداحافظ", "ویرایش", "مطالعه", "یادآوری", "رتبه بندی")


def _one_edit(a: str, b: str) -> bool:
    import report_input
    return report_input._one_typo(a, b)


def canon(t: str) -> str:
    """ورودی: خروجی norm. غلط تایپی فقط در کلمه‌های بلند و مشخص اصلاح می‌شود."""
    out = []
    for w in t.split():
        w = _WORDS.get(w, w)
        if len(w) >= 5 and w not in _VOCAB:
            w = next((v for v in _VOCAB if _one_edit(w, v)), w)
        out.append(w)
    return " ".join(out)


# ---------- سؤال درباره‌ی آمار خود کاربر ----------
def data_query(text: str):
    """today / week / month / streak / None"""
    t = canon(norm(text))
    if not t or len(t.split()) > 9:
        return None
    if _has(t, r"استریک(?:م)?") and _has(t, r"چند|چنده|چقدر|چقدره|استریکم"):
        return "streak"
    # «ساعت مطالعه امروزم»، «تستای این هفتم»: پیام کوتاه، اسمِ آمار + زمان + مالِ من
    if len(t.split()) <= 5 and _has(t, r"امروز(?:م)?|هفته(?: ?ام|م)?|ماه(?: ?ام|م)?") \
            and _has(t, r"(?:ساعت )?مطالعم|مطالعه ام|مطالعه (?:من|امروزم|هفتم|ماهم)|تستام|تست هام|صفحه هام|کارکردم|عملکردم|آمارم"):
        return "month" if _has(t, r"ماه(?: ?ام|م)?") else "week" if _has(t, r"هفته(?: ?ام|م)?") else "today"
    asks = _has(t, r"چقدر|چند ساعت|چند تا تست|چندتا تست|چند تست|آمار(?:م)?")
    mine = _has(t, r"خوندم|خواندم|زدم|داشتم|من|آمارم|مطالعه ام|مطالعم")
    if not (asks and mine):
        return None
    if _has(t, r"ماه"):
        return "month"
    if _has(t, r"هفته"):
        return "week"
    return "today"


def _has(t, pattern):
    return re.search(rf"(?<!\w)(?:{pattern})(?!\w)", t) is not None


def _full(t, pattern):
    return re.fullmatch(rf"(?:ای وای |وای |ای بابا |ببخشید )?(?:{pattern})(?: (?:ربات|سرور|جان|جون|عزیزم))*", t) is not None


# ---------- خطر جدی: همیشه جواب داده می‌شود ----------
_CRISIS = (r"خودکشی (?:کنم|میکنم|می کنم)|(?:میخوام|می خوام) خودکشی|خود(?:مو| مو|م رو) (?:بکشم|میکشم|می کشم)|"
           r"(?:میخوام|می خوام|دلم میخواد|دلم می خواد) بمیرم|(?:نمیخوام|نمی خوام) (?:دیگه )?زنده (?:باشم|بمونم)|"
           r"کاش (?:میمردم|می مردم|بمیرم)|از زندگی(?: کردن)? (?:خسته|سیر) شدم|"
           r"(?:میخوام|می خوام) (?:خودمو|خودم رو) خلاص کنم|دیگه (?:نمیخوام|نمی خوام) زندگی کنم|"
           r"(?:از )?زندگی (?:دیگه )?(?:خسته(?: ا)?م|سیرم|بسمه)|(?:میخوام|می خوام) (?:به )?زندگی ?(?:مو|م رو)? تموم کنم")
CRISIS_TEXT = ("💛 ناراحتم که این‌قدر بهت سخت می‌گذره. تو مهمی و لازم نیست تنهایی تحملش کنی.\n\n"
               "همین حالا با یک آدم مورد اعتماد حرف بزن، یا تماس بگیر:\n"
               "📞 <b>۱۲۳</b> اورژانس اجتماعی\n📞 <b>۱۴۸۰</b> مشاوره‌ی بهزیستی\n📞 <b>۱۱۵</b> اگر در خطر فوری هستی\n\n"
               "اگر خارج از ایرانی، با اورژانس محل خودت تماس بگیر.")


def crisis_reply(text: str):
    t = norm(text)
    return CRISIS_TEXT if _has(t, _CRISIS) or _has(canon(t), _CRISIS) else None


# ---------- سوتی‌های حین ثبت گزارش ----------
_MISTAKE = (r"(?:اشتباه|اشتباهی|غلط)(?: (?:شد|کردم|زدم|نوشتم|فرستادم|وارد کردم))?|سوتی دادم|"
            r"(?:عدد|ساعت|تست) (?:رو |را )?(?:اشتباه|غلط) (?:زدم|نوشتم|وارد کردم|فرستادم)")
_BACK = r"برگرد|برگشت|قبلی|(?:چطور|چجوری|چطوری) برگردم|(?:میخوام|می خوام) برگردم"
_CONFUSED = (r"چی کار کنم|چیکار کنم|چه کنم|چی بنویسم|چی بزنم|نمیدونم|نمی دونم|نفهمیدم|متوجه نشدم|"
             r"کمک|راهنمایی|راهنماییم کن|یعنی چی|چجوری|چطوری")
_GREET = r"سلام|درود|hi|hello|سلام علیکم|صبح بخیر|عصر بخیر|شب بخیر"
_THANKS = r"ممنون|مرسی|متشکرم|تشکر|دمت گرم|سپاس|دستت درد نکنه|مرسی ازت|ممنونم"

_QUIT = r"کنسل|بیخیال|بی خیال|ولش کن|منصرف شدم|نمیخوام ثبت کنم|نمی خوام ثبت کنم"
_DATE = r"(?:تاریخ|روز) (?:رو |را )?(?:اشتباه|غلط)(?: (?:شد|زدم|انتخاب کردم))?|(?:تاریخ|روز) (?:اشتباه|غلط) (?:شد|زدم)"
_RESTART = r"از اول|دوباره|از اول (?:بزنم|شروع کنم)"
_WAIT = r"صبر کن|وایسا|یه لحظه|یک لحظه|یه دقیقه"
_FORGOT = r"یادم نیست|یادم نمیاد|نمیدونم چند ساعت(?: شد)?|نمی دونم چند ساعت(?: شد)?"
_NOTHING = r"هیچی|هیچی نخوندم|نخوندم|امروز نخوندم|هیچی نزدم"
_STEP_HINT = {
    "study_hours": "الان ساعت <b>مطالعه‌ت</b> رو بفرست؛ مثلاً <code>3.5</code> یا <code>3:30</code> یا <code>۹۰ دقیقه</code>.",
    "tests_count": "الان <b>تعداد تست</b> رو بفرست؛ مثلاً <code>60</code>. اگه تست نزدی <code>0</code> بفرست.",
    "pages_count": "الان <b>تعداد صفحه</b> رو بفرست؛ مثلاً <code>30</code>. اگه نخوندی <code>0</code> بفرست.",
    "subjects": "الان <b>اسم درس‌ها</b> رو بنویس؛ مثلاً «زیست، فیزیولوژی»، یا «⏭ بدون درس».",
    "notes": "اگه <b>توضیحی</b> داری بنویس، اگه نه «⏭ ندارم» رو بزن.",
    "start": "می‌تونی یک‌جا بنویسی: <code>4 ساعت، 60 تست، 30 صفحه، زیست</code> یا «📝 قدم‌به‌قدم» رو بزنی.",
    "confirm": "اگه درسته «✅ ثبت گزارش» رو بزن، اگه نه «✏️ اصلاح مرحله‌ای».",
}


def report_slip(text: str, where: str):
    """where: کلید مرحله یا start/confirm. None یعنی پیام عادی است و باید مثل قبل پردازش شود."""
    t = norm(text)
    t = " ".join(_WORDS.get(w, w) for w in t.split()) if where != "subjects" else t
    hint = _STEP_HINT.get(where, "")
    if not t:
        return f"جانم؟ {hint}" if (text or "").strip() in ("?", "؟", "??", "؟؟") else None
    if _full(t, _QUIT):
        return "باشه، اگه می‌خوای لغوش کنی /cancel رو بزن. هر وقت خواستی برگرد 🌱"
    if _full(t, _DATE):
        return "اشکال نداره. /cancel رو بزن، بعد دوباره «📚 ثبت/ویرایش گزارش» و روز درست رو انتخاب کن."
    if _full(t, _RESTART):
        return "باشه. /cancel رو بزن و دوباره «📚 ثبت/ویرایش گزارش» رو انتخاب کن."
    if _full(t, _WAIT):
        return f"باشه، عجله‌ای نیست ☕️\n{hint}"
    if _full(t, _FORGOT):
        return f"اشکال نداره، حدودی هم بگی خوبه.\n{hint}"
    if _full(t, _NOTHING):
        if where == "study_hours":
            return "فدای سرت، بعضی روزا این‌جوری می‌شه. اگه می‌خوای ثبتش کنی <code>0</code> بفرست."
        if where == "subjects":
            return "باشه، دکمه‌ی «⏭ بدون درس» رو بزن."
        if where == "start":
            return "فدای سرت، فردا جبران می‌کنی. اگه می‌خوای ثبتش کنی <code>0</code> بفرست."
    if _full(t, _MISTAKE):
        fix = ("«✏️ اصلاح مرحله‌ای» رو بزن." if where == "confirm" else
               "«↩️ مرحله قبل» رو بزن و درستش کن." if where != "start" else "درستشو دوباره بنویس.")
        return f"اشکال نداره، پیش میاد.\n{fix} اگه می‌خوای از اول شروع کنی /cancel رو بزن."
    if _full(t, _BACK):
        return "دکمه‌ی «↩️ مرحله قبل» پایین صفحه‌ست." if where not in ("start", "confirm") else f"جانم؟ {hint}"
    if _full(t, _CONFUSED):
        return f"سخت نیست.\n{hint}"
    if _full(t, _GREET):
        return f"سلام! وسط ثبت گزارشیم.\n{hint}"
    if _full(t, _THANKS):
        return f"خواهش، فقط هنوز ثبت نشده.\n{hint}"
    return None


def number_hint(key: str, value) -> str:
    if key == "study_hours":
        if value is not None and value > 24:
            return "یه روز که بیشتر از ۲۴ ساعت نیست 🙂 اگه منظورت دقیقه‌ست بنویس مثلاً <code>۹۰ دقیقه</code>."
        return "اینو نتونستم بخونم. مثلاً <code>3.5</code> یا <code>3:30</code> یا <code>۹۰ دقیقه</code> بفرست."
    return "فقط عددش رو بفرست، مثلاً <code>120</code>. اگه نداشتی <code>0</code>."


# ---------- گفت‌وگوی آزاد ----------
_HOWTO = (r"(?:چطور|چطوری|چجوری|چگونه|کجا) .{0,20}(?:گزارش|مطالعه).{0,20}(?:ثبت|بفرستم|بزنم|بدم|کنم)|"
          r"گزارش .{0,12}(?:چطور|چطوری|چجوری|کجا).{0,15}|(?:چطور|چطوری|چجوری) ثبت کنم")
_TIRED = (r"خسته شدم|خیلی خستم|خیلی خسته ام|حوصله(?: ی)? (?:درس )?ندارم|انگیزه ندارم|بی انگیزه|"
          r"(?:نمیتونم|نمی تونم) (?:درس )?بخونم|نا امید شدم|ناامید شدم")
_TIRED_GROUP = (r"خسته شدم از درس|از درس خسته شدم|حوصله(?: ی)? درس ندارم|انگیزه(?: ی)? (?:درس|خوندن) ندارم|"
                r"(?:نمیتونم|نمی تونم) درس بخونم")

_R = {
    "hardsub": ["اولش طبیعیه سخت باشه. یه تیکه‌ی کوچیک رو انتخاب کن، ساده برای خودت توضیح بده و همون‌جا که گیر کردی رو دوباره بخون 🌱"],
    "toomuch": ["تیکه‌تیکه‌اش کن. امروز فقط یه بخش کوچیک رو تموم کن و بقیه رو بذار تو برنامه‌ی روزای بعد."],
    "forgetful": ["طبیعیه. کتاب رو ببند و از حفظ بگو، بعد فردا و چند روز بعد دوباره مرورش کن 🧠"],
    "memorize": ["با داستان، شکل یا رمز بسازش و با فاصله از خودت بپرس. یک‌جا حفظ کردن زود می‌پره."],
    "notime": ["مهم‌ترین مبحث رو اول بذار و یه بازه‌ی ۲۵ دقیقه‌ای همین امروز براش خالی کن ⏳"],
    "compare": ["خودتو با دیروزِ خودت مقایسه کن، نه بقیه. همین که ادامه می‌دی ارزش داره 💛"],
    "testwrong": ["غلط‌ها بهترین معلمن. علت هر کدوم رو یه خط بنویس و چند روز بعد دوباره همونا رو بزن."],
    "noprogress": ["نتیجه معمولاً دیرتر دیده می‌شه. به‌جای دوباره‌خوانی، از خودت امتحان بگیر و آمار هفته‌ات رو ببین 📈"],
    "nomotive": ["منتظر انگیزه نمون. فقط ۱۰ دقیقه شروع کن، بعد تصمیم بگیر ادامه بدی یا نه 🌱"],
    "nostart": ["خیلی کوچیکش کن: فقط کتاب رو باز کن و یه صفحه بخون. شروع سخت‌ترین قسمته."],
    "noisy": ["اگه می‌شه برو کتابخونه، یا با هندزفری یه صدای یکنواخت بذار 🎧"],
    "ache": ["یه استراحت بده، آب بخور و به دور نگاه کن. اگه درد ادامه داشت به دکتر نشون بده."],
    "pressure": ["سخته وقتی حس می‌کنی زیر فشاری. شاید یه گفت‌وگوی آروم درباره‌ی برنامه‌ات کمک کنه 💛"],
    "homesick": ["دلتنگی طبیعیه. اگه می‌شه همین امروز یه زنگ بهشون بزن 💛"],
    "review": ["مرور رو کوتاه و با فاصله انجام بده: فردا، سه روز بعد، یه هفته بعد. از حفظ، نه از روی کتاب."],
    "cram": ["هنوز وقت هست. سرفصلای پرتکرار رو جدا کن، ۲۵ دقیقه‌ای بخون و آخرش چند تا تست بزن. خوابم حذف نکن 💪"],
    "behind": ["همه‌شو با هم نبین. سه تا مبحث مهم‌تر رو بنویس و امروز فقط اولی رو شروع کن 🌱"],
    "pay": ["رسید یا کد پیگیری رو نگه دار و برای {support} بفرست تا بررسی کنه. فعلاً دوباره پرداخت نکن."],
    "bug": ["یه بار /start رو بزن. اگه درست نشد، بگو کدوم دکمه و چه پیامی دیدی و برای {support} بفرست 🛠"],
    "support": ["برای پشتیبانی به {support} پیام بده 💬"],
    "nickname": ["از «⚙️ تنظیمات» دکمه‌ی «🎭 اسم مستعار در رتبه‌بندی» رو بزن."],
    "happy": ["ایول! خیلی خوشحال شدم 🎉", "دمت گرم، حقت بود 👏"],
    "bad_exam": ["ای بابا، حیف شد 😔 خودتو اذیت نکن، با یه امتحان چیزی تموم نمی‌شه."],
    "sick": ["ای وای، خدا بد نده 🤒 امروز استراحت کن. اگه بهتر نشدی حتماً برو دکتر."],
    "late": ["اشکال نداره. «📚 ثبت/ویرایش گزارش» رو بزن و همون روزی که جا مونده رو انتخاب کن 🌱"],
    "motivate": ["فقط ۲۵ دقیقه شروع کن. سختیش همون اولشه 💪",
                 "لازم نیست امروز همه‌شو بخونی، یه مبحث کوچیک رو تموم کن 🌱"],
    "exam": ["می‌خوای تست بزنی؟ /exam رو بزن 🧪 کارنامه و جواب تشریحی هم داره."],
    "league": ["با /league می‌ری تو لیگ 🏟 ساختن مسابقه مال VIPهاست، ولی همه می‌تونن از دکمه‌ی زیر پیام مسابقه شرکت کنن."],
    "coins": ["سکه‌هات و تاریخچه‌شون رو تو /coins می‌بینی 🪙"],
    "wallet": ["موجودی و شارژ کیف پولت تو /wallet هست 💰"],
    "medals": ["مدال‌هات رو تو /medals ببین 🏅 با مطالعه و استریک خودشون اضافه می‌شن."],
    "rank": ["دکمه‌ی «🏆 رتبه‌بندی» رو بزن تا رتبه‌تو ببینی."],
    "fine": ["خداروشکر 🌱"],
    "busy": ["پیش میاد. هر وقت فرصت کردی، حتی نیم ساعت، بخون و ثبتش کن."],
    "greet": ["سلام! خوبی؟", "سلام 👋 چه خبر؟", "سلام، حالت چطوره؟"],
    "how": ["خوبم، مرسی. تو چطوری؟", "بد نیستم، ممنون. تو خوبی؟"],
    "thanks": ["خواهش می‌کنم 🌷", "قابلی نداشت.", "خواهش، کاری داشتی بگو."],
    "tired": ["حق داری خسته بشی. یه ربع استراحت کن، بعد دوباره شروع کن 🌱",
              "بعضی روزا واقعاً سخته. امروز کمتر بخون، ولی کلاً ولش نکن."],
    "stress": ["استرس قبل امتحان طبیعیه. یه نفس عمیق بکش و فقط به همین مبحثی که جلوته فکر کن 💛"],
    "bye": ["فعلاً، مواظب خودت باش 👋", "خدافظ 👋"],
    "howto": ["تو پیوی من «📚 ثبت/ویرایش گزارش» رو بزن و روز رو انتخاب کن. بعد یا همه رو یه‌جا بنویس "
              "(<code>4 ساعت، 60 تست، زیست</code>) یا قدم‌به‌قدم جلو برو."],
    "outside": ["دمت گرم! ولی این هنوز ثبت نشده. اول «📚 ثبت/ویرایش گزارش» رو بزن و روز رو انتخاب کن، "
                "بعد همینو دوباره بفرست."],
    "fix": ["اشکال نداره. «📚 ثبت/ویرایش گزارش» رو بزن و همون تاریخ رو انتخاب کن تا درستش کنی."],
    "streak": ["استریک یعنی چند روز پشت سر هم گزارش دادی 🔥 از دکمه‌ی «استریک» می‌تونی ببینیش."],
    "reminder": ["ساعت یادآوری رو از «⚙️ تنظیمات» می‌تونی عوض یا خاموش کنی."],
    "vip": ["برای عضویت ویژه یا تمدیدش به {support} پیام بده 💎"],
    "who": ["من ربات مطالعه‌ام. گزارشاتو ثبت می‌کنم و اگه بخوای گپ هم می‌زنیم 🙂"],
    "name": ["جانم؟", "بله؟", "بگو، گوش می‌دم."],
}


_TOPICS = (("exam", r"آزمون|تست بزنم|مرکز آزمون"), ("league", r"لیگ|مسابقه"), ("coins", r"سکه(?: ها)?(?:م|مو)?"),
           ("wallet", r"کیف پول(?:م)?"), ("medals", r"مدال(?: ها)?(?:م|مو)?"), ("rank", r"رتبه(?: ام| بندی|م)?"))


# سؤال علمی یا معنای یک اصطلاح: عبارت محاوره‌ایِ داخلش حرفِ دلِ کاربر نیست.
# فقط نشانه‌های صریح؛ «چرا دستم به درس نمیره» همچنان حرفِ خودِ کاربر است.
_SCIENCE = (r"(?<!\w)(?:(?:از )?(?:نظر|لحاظ|دید) (?:علمی|پزشکی|فیزیولوژیک(?:ی)?)|"
            r"(?:علت|دلیل) (?:علمی|پزشکی|فیزیولوژیک(?:ی)?)|مکانیسم|مکانیزم)(?!\w)|"
            r"^(?:معنی|معنای) .+ (?:چیه|چیست|چی میشه)")
_STUDY_ASK = r"(?<!\w)(?:چطور|چجوری|چطوری)(?!\w).*(?<!\w)(?:بخونم|(?:حفظ|مرور|مطالعه) کنم|تست بزنم)(?!\w)"


def _intent(t: str, raw: str):
    """اول الگوهای دقیق، بعد فهم کلمه‌ای."""
    c = canon(t)
    if re.search(_SCIENCE, c) and not re.search(_STUDY_ASK, c):
        return words.first(c) or slang.exact(c, _clean)
    return (words.first(c) or slang.exact(c, _clean)
            or combos.match(c, _clean) or _pattern_intent(t, raw) or words.guess(c)
            or slang.inside(c, _clean))


def _clean(phrase: str) -> str:
    return canon(norm(phrase))


def _pattern_intent(t: str, raw: str):
    t = canon(t)
    short = len(t.split()) <= 5
    if _has(t, _HOWTO):
        return "howto"
    if short and _has(t, r"(?:اشتباه|غلط) (?:شد|ثبت شد|ثبت کردم|زدم|کردم)|(?:ویرایش|اصلاح|درستش) کنم"):
        return "fix"
    if len(t.split()) <= 12 and _has(t, r"استرس (?:دارم|امتحان)|استرس گرفتم|می ?ترسم از امتحان|از امتحان می ?ترسم"):
        return "stress"
    if len(t.split()) <= 12 and _has(t, _TIRED):
        return "tired"
    if len(t.split()) <= 10:
        if re.fullmatch(r"(?:من )?(?:خوبم|بد نیستم|عالیم|عالی ام)(?: (?:مرسی|ممنون|خداروشکر))?", t):
            return "fine"
        if _has(t, r"وقت نکردم|وقت نداشتم|سرم شلوغ(?: بود| بوده| است|ه)?|درگیر بودم"):
            return "busy"
        if _has(t, r"امتحان(?:م|مو| رو)? (?:خیلی )?(?:خوب|عالی) (?:دادم|شد)|قبول شدم"):
            return "happy"
        if _has(t, r"امتحان(?:م|مو| رو)? (?:خیلی )?(?:بد|خراب) (?:دادم|شد)|امتحانمو خراب کردم|رد شدم"):
            return "bad_exam"
        if _has(t, r"مریضم|مریض شدم|سرما خوردم|سرماخوردم"):
            return "sick"
        if _has(t, r"یادم رفت (?:گزارش|ثبت)(?: (?:بدم|بفرستم|کنم|بزنم))?|گزارش دیروز(?: (?:رو|را))? (?:نزدم|ندادم|یادم رفت)"):
            return "late"
        if _has(t, r"انگیزه بده|بهم انگیزه بده|یه چیزی بگو انگیزه بگیرم"):
            return "motivate"
    if re.search(r"\d\s*(?:ساعت|تست|صفحه|دقیقه)", norm(raw.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789")))) \
            and "?" not in raw and "؟" not in raw:
        return "outside"
    if len(t.split()) <= 9 and _has(t, r"کجا|کجاست|کجان|چطور|چطوره|چطوری|چجوری|چیه|کو"):
        for kind, words in _TOPICS:
            if _has(t, words):
                return kind
    topic = chatter.match(t)
    if topic:
        return topic
    if not short:
        return None
    if _has(t, r"چطوری|خوبی|حالت چطوره|حالت خوبه"):
        return "how"
    if _has(t, _THANKS):
        return "thanks"
    if _has(t, r"شب بخیر|خداحافظ|فعلا"):
        return "bye"
    if _has(t, _GREET):
        return "greet"
    if _has(t, r"استریک (?:چیه|چیست|یعنی چی)"):
        return "streak"
    if _has(t, r"یاد ?آور(?:ی)?"):
        return "reminder"
    if _has(t, r"vip|وی ?ای ?پی|اشتراک|تمدید|عضویت ویژه"):
        return "vip"
    if _has(t, r"تو کی هستی|کی هستی|اسمت چیه"):
        return "who"
    return None


# لحن بی‌ادب: تیکه و شوخی، بدون فحش. موضوع‌های حساس (خستگی، استرس، مریضی، امتحان بد) همیشه مهربان می‌مانند.
_R_RUDE = {
    "greet": ["علیک سلام. گزارشت کو؟", "سلام. اومدی درس بخونی یا گپ بزنی؟ 😏"],
    "how": ["من خوبم. تو نگران درسات باش 😏", "از آمار مطالعه‌ی تو که بهترم."],
    "thanks": ["خب حالا، برو سر درست.", "تشکر نمی‌خواد، یه گزارش بده."],
    "bye": ["داری می‌ری؟ گزارشتو دادی؟ 😏", "برو، ولی فردا بهونه نیاری."],
    "who": ["همونی‌ام که آمار تنبلیاتو داره 😈"],
    "name": ["چیه؟ 😒", "بگو، ولی زود. درس داری.", "باز چی شده؟"],
    "busy": ["سرت شلوغ بود؟ با گوشی لابد 😏"],
    "late": ["یادت رفت؟ عجب! «📚 ثبت/ویرایش گزارش» رو بزن و همون روز رو انتخاب کن."],
    "motivate": ["رقیبت الان داره تست می‌زنه. پاشو 😤"],
    "fine": ["خب خوبه، پس بهونه‌ای نداری 😏"],
    "exam": ["/exam رو بزن، ببینیم چند مرده حلاجی 😏"],
    "howto": ["هنوز بلد نیستی؟ 😒 تو پیوی «📚 ثبت/ویرایش گزارش» رو بزن، روز رو انتخاب کن و بنویس "
              "<code>4 ساعت، 60 تست، زیست</code>."],
}


def _hello(t: str, kind: str, answer: str) -> str:
    """«سلام خوبی؟» جوابِ سلام هم می‌خواهد."""
    if kind not in ("greet", "morning", "night", "bye") and re.match(r"(?:سلام|درود)(?!\w)", canon(t)):
        return "سلام! " + answer
    return answer


def _say(kind, support, rude=False):
    if kind not in _R:
        return chatter.say(kind, rude)
    pool = _R_RUDE.get(kind) if rude else None
    return random.choice(pool or _R[kind]).format(support=support)


# ---------- پیامِ دوقسمتی: «امتحانم خوب بود ولی خستم» ----------
_SPLIT = r"[،,.!?؟؛\n]+|(?<!\w)(?:ولی|اما|ولیکن|هرچند|در ضمن|تازه|از طرفی|و)(?!\w)"
_ALONE = {"greet", "bye", "thanks", "name", "outside", "ok", "yes", "no", "dunno", "nothing"}   # ترکیب نمی‌شوند


def parts(text: str):
    """حداکثر دو قسمتِ متفاوت: [(موضوع, جواب دانشنامه یا None)]؛ اگر پیام یک‌قسمتی است، []."""
    found = []
    for piece in re.split(_SPLIT, text or ""):
        t = norm(piece)
        if not t:
            continue
        known = kb.answer(piece.strip())
        kind = "kb:" + known if known else _intent(t, piece)
        if kind and kind not in _ALONE and all(kind != k for k, _ in found):
            found.append((kind, known))
    if {k for k, _ in found} & {"stress", "cram"}:      # «موفق باشی» کنارشان تکراری است
        found = [f for f in found if f[0] != "luck"]
    return found[:2] if len(found) >= 2 else []


def _both(found, support, rude, key):
    answers = [known or _say(kind, support, rude) for kind, known in found]
    if not found[-1][1]:
        chatter.remember(key, found[-1][0])
    return "\n\n".join(answers)


def can_reply(text: str, key=None) -> bool:
    """بدون مصرف‌کردن حافظه‌ی گفت‌وگو: آیا جواب مشخصی داریم؟"""
    saved = chatter._follow.get(key)
    found = chatter.follow_up(key, canon(norm(text))) is not None
    if saved:
        chatter._follow[key] = saved
    return found or kb.answer(text) is not None or understood(text) or bool(parts(text))


def understood(text: str) -> bool:
    return _intent(norm(text), text or "") is not None


def private_reply(text: str, support: str = "پشتیبانی", rude: bool = False, key=None) -> str:
    """برای پیامی که هیچ دکمه، دستور یا مرحله‌ای آن را نگرفته است؛ همیشه جواب دارد."""
    t = norm(text)
    follow = chatter.follow_up(key, canon(t), rude)
    if follow:
        return follow
    known = kb.answer(text)
    if known:
        return known
    found = parts(text)
    if found:
        return _hello(t, found[0][0], _both(found, support, rude, key))
    kind = _intent(t, text or "")
    if kind:
        chatter.remember(key, kind)
        return _hello(t, kind, _say(kind, support, rude))
    close = kb.suggest(text)
    if close:
        return close
    if rude:
        return "نفهمیدم چی گفتی 😒 درست بگو."
    return "متوجه منظورت نشدم. می‌شه یه جور دیگه بگی؟ برای کارای ربات هم /help هست."


def group_reply(text: str, *, chat_id: int, user_id: int, replied_to_bot: bool = False,
                bot_username: str = "", support: str = "پشتیبانی", now: float = None, rude: bool = False):
    """در گروه فقط وقتی مطمئنیم جواب می‌دهد؛ وگرنه None."""
    now = time.time() if now is None else now
    raw = text or ""
    mentioned = bool(bot_username) and f"@{bot_username}".lower() in raw.lower()
    if mentioned:
        raw = re.sub(f"@{re.escape(bot_username)}", " ", raw, flags=re.I)
    t = norm(raw)
    named = _has(t, "ربات|روبات|سرور")
    if named:
        t = " ".join(re.sub(r"(?<!\w)(?:ربات|روبات|سرور|جان|جون)(?!\w)", " ", t).split())
    key = (chat_id, user_id)
    spaced = now - _last_user.get(user_id, 0) >= USER_COOLDOWN
    follow = chatter.follow_up(key, canon(t), rude) if spaced else None      # «خوبم» بدون گفتن اسم
    if follow:
        _last_user[user_id] = now
        return follow
    if mentioned or named or replied_to_bot:
        kind = _intent(t, raw) if t else "name"
        if kind == "outside":          # عدد ساعت و تست در گپ گروه عادی است
            kind = None
        if not spaced:
            return None
        asked = re.sub(r"(?<!\w)(?:ربات|روبات|سرور|جان|جون)(?!\w)", " ", raw).strip(" ،,")
        known = kb.answer(asked) if t else None
        if known:
            _last_user[user_id] = now
            return known
        found = parts(re.sub(r"(?<!\w)(?:ربات|روبات|سرور|جان|جون)(?!\w)", " ", raw))
        if found and not any(k == "outside" for k, _ in found):
            _last_user[user_id] = now
            return _both(found, support, rude, key)
        if not kind:
            # فقط وقتی واقعاً مخاطب ماست (منشن، یا اسم اول/آخر جمله) بگوییم نفهمیدیم
            import admin_nlu
            if not (mentioned or admin_nlu.called(admin_nlu.normalize(raw if mentioned else text))):
                return None
            _last_user[user_id] = now
            if admin_nlu.power(text):
                return "خاموش و روشن کردنم دست ادمینه 😄"
            cmd = admin_nlu.parse(text)
            if cmd and cmd.intent == "tone":
                return "لحن کل گروه دست ادمینه 😄 واسه خودت بگو «سرور با من مودب باش» یا «بی‌ادب باش»."
            if data_query(t):
                return "آمارت رو تو پیوی ازم بپرس 🤫"
            return "نفهمیدم چی گفتی 😒" if rude else "متوجه نشدم، می‌شه یه جور دیگه بگی؟"
        _last_user[user_id] = now
        chatter.remember(key, kind)
        return _hello(t, kind, _say(kind, support, rude))
    kind = "howto" if _has(t, _HOWTO) else "tired" if _has(t, _TIRED_GROUP) else None
    if not kind or now - _last_group.get(chat_id, 0) < GROUP_COOLDOWN:
        return None
    _last_group[chat_id] = now
    return _say(kind, support, rude)
