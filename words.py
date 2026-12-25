# -*- coding: utf-8 -*-
"""فهم کلمه‌ای: منظور از روی «کلمه‌های کلیدی» حدس زده می‌شود، با هر ترتیب و جمله‌بندی.

فقط وقتی الگوهای دقیق چیزی پیدا نکنند استفاده می‌شود. هر کلمه با پسوندهای محاوره‌ای
(«امتحانامو») و یک غلط تایپی («امتهان») هم شناخته می‌شود.
"""
import re

from report_input import _one_typo

# مفهوم → کلمه‌ها (شکلِ ساده؛ پسوندها خودکار برداشته می‌شوند)
CONCEPTS = {
    "report": "گزارش گزارشکار ریپورت",
    "study": "درس مطالعه خوندن بخونم میخونم درسی",
    "test": "تست",
    "exam": "امتحان میانترم پایانترم علومپایه کنکور کوییز",
    "how": "چطور چطوری چجوری چگونه روش راه بلد",
    "where": "کجا کجاست کو کدوم",
    "see": "ببینم نشون نشان بده میخوام بگو چنده چقدره دارم",
    "send": "ثبت بفرستم ارسال بزنم وارد بنویسم",
    "wrong": "اشتباه اشتباهی غلط اصلاح ویرایش درستش عوض",
    "forgot": "یادم فراموش جاموند جامونده عقبافتاده",
    "plan": "برنامه برنامهریزی مشاوره پیشنهاد",
    "good": "خوب عالی قبول ترکوندم بیست",
    "bad": "بد خراب افتادم رد گند",
    "stress": "استرس اضطراب نگران میترسم ترس دلشوره",
    "tired": "خسته خستگی کوفته داغون له",
    "nomood": "حوصله انگیزه حال",
    "sad": "ناراحت غمگین دلگیر گریه دعوا دعوام اعصاب عصبی عصبانی کلافه افسرده بغض دلشکسته",
    "lonely": "تنها تنهایی",
    "sick": "مریض سرماخوردگی تب سردرد دلدرد آنفولانزا",
    "sleep": "خواب خوابم بخوابم خوابالو",
    "hungry": "گشنه گرسنه ناهار شام صبحونه",
    "bored": "بیکار بیکارم",
    "focus": "تمرکز حواس حواسم گوشی اینستا اینستاگرام",
    "joke": "جوک لطیفه بخندون خنده بامزه",
    "fact": "دانستنی فکت",
    "coins": "سکه",
    "wallet": "کیفپول موجودی شارژ",
    "medals": "مدال",
    "rank": "رتبه رتبم رتبت رتبهبندی رنکینگ جدول",
    "league": "لیگ مسابقه رقابت",
    "center": "آزمون",
    "streak": "استریک زنجیره",
    "reminder": "یادآور یادآوری آلارم نوتیف",
    "vip": "vip اشتراک تمدید",
    "thanks": "ممنون مرسی تشکر سپاس متشکرم",
    "praise": "آفرین باحال عالیه ایول دمت بهترین",
    "insult": "خنگ احمق بیشعور مزخرف چرت داغان بیخود",
    "love": "دوستت عاشقتم",
    "motivate": "انگیزشی روحیه امید",
}
_LEXICON = {w: c for c, words in CONCEPTS.items() for w in words.split()}
_SUFFIXES = ("هاشونو", "هامونو", "هاتونو", "هاشون", "هامون", "هاتون", "هامو", "هاتو", "هاشو", "های", "هام", "هات", "هاش",
             "ها", "ایی", "ای", "تم", "یه", "امو", "اتو", "اشو", "مون", "تون", "شون", "ام", "ات", "اش", "مو", "تو", "شو", "یم", "ید",
             "م", "ت", "ش", "ی", "ه", "و", "ا")
# کلمه‌هایی که با یک غلط به کلمه‌ی کلیدی نزدیک‌اند ولی معنی دیگری دارند
_NOT_TYPO = set("درست دست درد ترم تمام تموم همراه کدام بهتر دختر دعوت دعوتم چیکار خانه خونه شام نام کار بار راه ماه".split())
_NEG = r"نیستم|نیست|نشدم|نشده|نمیشم|نه اینکه|نکن|نمیخوام|نمی خوام"


def stem(word: str) -> str:
    """کلمه‌ی کلیدیِ هم‌ریشه، یا خود کلمه."""
    if word in _LEXICON:
        return word
    for s in _SUFFIXES:
        if word.endswith(s) and len(word) - len(s) >= 2 and word[:-len(s)] in _LEXICON:
            return word[:-len(s)]
    if len(word) >= 5 and word not in _NOT_TYPO:
        for key in _LEXICON:
            if len(key) >= 5 and _one_typo(word, key):
                return key
    return word


def concepts(t: str) -> set:
    t = re.sub(r"(?<!\w)کیف پول", "کیفپول", t)
    t = re.sub(r"(?<!\w)(علوم|میان|پایان) (پایه|ترم)", r"\1\2", t)
    return {_LEXICON[s] for s in map(stem, t.split()) if s in _LEXICON}


# اصطلاح‌هایی که از تک‌تک کلمه‌ها فهمیده نمی‌شوند
_IDIOMS = (
    ("tired", r"مغزم (?:دیگه )?(?:نمی ?کشه|هنگ کرده|قفل کرده|سوت کشید)|پدرم در ?اومد|پدرم درومد|از پا (?:افتادم|در اومدم)|"
              r"جون ندارم|کشش ندارم|(?:درس(?: خوندن)?(?:م)?) نمیاد"),
    ("sick", r"(?:سرم|دلم|کمرم|چشمام|گلوم|معدم|دندونم) (?:خیلی )?درد (?:میکنه|می کنه|گرفته|دارم)"),
    ("sad", r"دلم .{0,20}تنگ (?:شده|ه)|دلم تنگ|دلم شکست(?:ه)?"),
    ("late", r"(?:دیشب|دیروز) .{0,10}یادم رفت|یادم رفت .{0,10}(?:بزنم|بفرستم|ثبت کنم)\w*"),
)


# جمله‌هایی که باید قبل از الگوهای کلی بررسی شوند (وگرنه «نمره خوبی نگرفتم» احوال‌پرسی حساب می‌شود)
_FIRST = (
    ("tired", r"^(?:من )?(?:خیلی )?(?:خستم|خسته ام|خسته م)$"),
    ("fine", r"(?:استرس|نگرانی) (?:\w+ )?ندارم|(?:اصلا )?(?:نگران|مضطرب) نیستم"),
    ("bad_exam", r"(?:امتحان\w* )?قبول نشدم|نمره (?:ی )?(?:خوبی )?(?:نگرفتم|نیاوردم|نیوردم)|نمرم (?:خیلی )?(?:بد|کم) شد"),
    ("unwell", r"حالم (?:اصلا |اصلن |زیاد |خیلی )?(?:خوب|خوش) نیست|حال خوبی ندارم|رو ?به ?راه نیستم|^(?:من )?(?:اصلا )?خوب نیستم$"),
    ("cram", r"امتحان .{0,25}(?:هیچی )?نخوندم|(?:هیچی )?نخوندم .{0,25}امتحان"),
    ("behind", r"عقبم از درس\w*|از درس\w* عقب(?:م| افتادم| موندم)|(?:کلی|خیلی) درس (?:مونده|تلنبار)\w*|وقت کم (?:دارم|اوردم|آوردم)"),
    ("pay", r"(?:پول\w*|مبلغ) .{0,25}(?:کم شد|کسر شد|واریز (?:کردم|شد)).{0,30}(?:نشد|نیومد|نیامد)|(?:پرداخت|واریز) کردم .{0,30}(?:نشد|نیومد|نیامد)"),
    ("bug", r"(?:ربات|دکمه\w*(?: ها)?|برنامه ربات) (?:\w+ )?(?:کار نمی ?کنه|کار نمی ?کنن|خرابه|هنگ کرده)"),
    ("support", r"پشتیبانی (?:کجاست|کیه|میخوام|رو میخوام)|(?:با )?(?:ادمین|پشتیبانی|مدیر) .{0,10}(?:حرف بزنم|صحبت کنم|پیام بدم)|^پشتیبانی$"),
    ("nickname", r"(?:اسمم\w*|اسم مستعار\w*) .{0,20}(?:عوض|تغییر|ویرایش)|(?:عوض کردن|تغییر) (?:اسم|نام)\w*"),
    ("reminder", r"(?:دیگه )?(?:پیام|نوتیف) (?:نده|نفرست)"),
    ("happy", r"^(?:من )?(?:امروز )?(?:خیلی )?خوشحالم$"),
    ("can", r"(?:چی ?کار|چه کار\w*) (?:می ?تونی|میتونی) (?:بکنی|کنی|انجام بدی)|^راهنما$"),
)


def first(t: str):
    """t: متن نرمال‌شده. موضوع‌های دقیقِ مقدم، یا None."""
    if len(t.split()) > 16:
        return None
    return next((k for k, p in _FIRST if re.search(rf"(?<!\w)(?:{p})(?!\w)", t)), None)


def guess(t: str):
    """t: متن نرمال‌شده. نام موضوع (همان‌هایی که smart_chat جواب دارد) یا None."""
    words = t.split()
    if not words or len(words) > 16:
        return None
    for kind, pattern in _IDIOMS:
        if re.search(rf"(?<!\w)(?:{pattern})", t):
            return kind
    c = concepts(t)
    if not c:
        return None
    has = c.__contains__
    negated = bool(re.search(rf"(?<!\w)(?:{_NEG}|چیه|چیست|یعنی چی)(?!\w)", t))
    short = len(words) <= 6

    # --- گزارش ---
    if has("report") or (has("test") and has("send")):
        if has("forgot"):
            return "late"
        if has("wrong"):
            return "fix"
        if has("how") or has("where") or (has("send") and short):
            return "howto"
    # --- امتحان ---
    if has("exam"):
        if has("stress"):
            return "stress"
        if not negated and has("bad"):
            return "bad_exam"
        if not negated and has("good") and short:
            return "happy"
    # --- حال‌وهوا (جمله‌ی منفی را حدس نمی‌زنیم) ---
    if not negated:
        for concept, kind in (("sick", "sick"), ("lonely", "lonely"), ("stress", "stress"), ("sad", "sad"),
                              ("tired", "tired")):
            if has(concept):
                return kind
    if has("nomood") and re.search(r"ندارم|ندارن|نیست|سر رفت|بده|گرفته|خرابه", t):
        return "tired" if has("study") or "انگیزه" in t else ("sad" if re.search(r"بده|گرفته|خرابه", t) else "bored")
    # --- درس ---
    if has("plan") and (has("study") or has("exam") or has("how") or has("see")):
        return "plan"
    if has("how") and (has("study") or has("exam")):
        return "plan"
    if has("focus") and (re.search(r"ندارم|پرت|نمیشه|نمی شه|نمیذاره|معتاد|همش", t)):
        return "phone"
    if has("exam") and short and not negated:
        return "luck"
    # --- بخش‌های ربات: باید نشانه‌ی پرسیدن باشد یا پیام خیلی کوتاه ---
    asking = has("where") or has("see") or has("how") or len(words) <= 3 or bool(re.search(r"(?<!\w)(?:کی|چند|چنده)(?!\w)", t))
    if asking:
        for concept, kind in (("coins", "coins"), ("wallet", "wallet"), ("medals", "medals"), ("rank", "rank"),
                              ("league", "league"), ("center", "exam"), ("streak", "streak"),
                              ("reminder", "reminder"), ("vip", "vip")):
            if has(concept):
                return kind
        if has("test") and short:
            return "exam"
    # --- گپ ---
    if short and not negated:
        if has("sleep"):
            return "sleepy"
        for concept, kind in (("hungry", "hungry"), ("bored", "bored"), ("joke", "joke"), ("fact", "fact"),
                              ("motivate", "motivate"), ("insult", "insult"), ("love", "love"),
                              ("thanks", "thanks"), ("praise", "praise")):
            if has(concept):
                return kind
    return None
