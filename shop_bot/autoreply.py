# -*- coding: utf-8 -*-
"""Rule based auto reply helpers (no Telegram calls, no external service).

It only reads data and talks. Approving receipts stays with the admin.
"""
import hashlib
import json
import re
import threading
import time
from difflib import get_close_matches

from .service import VISIBLE

_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_CHARS = str.maketrans({"ي": "ی", "ك": "ک", "\u200c": " ", "أ": "ا", "إ": "ا"})

# Policy questions: the bot never invents an answer. The developer writes it in
# training.txt; until then the question goes to the admin.
TOPICS = {
    "delivery": ("زمان تحویل", ("کی میاد دستم", "کی میرسه دستم", "چند روزه", "چند روز طول", "کی ارسال", "کی میفرستید", "زمان ارسال", "زمان تحویل", "چقدر طول", "کی به دستم")),
    "return": ("مرجوعی و تعویض", ("مرجوع", "مرجوعی", "تعویض", "برگردونم", "برگردونمش", "برگردانم", "عوض کنم", "پس بدم", "پس بدهم", "پس گرفتن")),
    "warranty": ("ضمانت و اصالت", ("ضمانت", "گارانتی", "اصل", "اورجینال", "اصله", "اصلی هست", "اصالت", "تقلبی")),
    "cod": ("پرداخت در محل", ("پرداخت در محل", "درب منزل", "حضوری پرداخت")),
    "installment": ("خرید اقساطی", ("اقساط", "اقساطی", "قسطی", "قسط", "چکی")),
    "visit": ("مراجعه حضوری", ("آدرس بدید", "کدوم شهر", "کدوم شهرید", "کجا هستین", "حضوری", "شعبه", "مغازه", "آدرس فروشگاه", "آدرستون", "کجا هستید", "کجایین")),
    "size": ("راهنمای سایز", ("راهنمای سایز", "جدول سایز", "سایزبندی", "سایز بندی", "چه سایزی")),
    "giftwrap": ("بسته بندی هدیه", ("کادو پیچ", "کادوپیچ", "بسته بندی هدیه", "بسته بندی کادو")),
    "wholesale": ("خرید عمده", ("عمده", "همکاری", "نمایندگی", "تعداد بالا")),
}

INTENTS = (
    ("human", ("شکسته بود", "اشتباهی", "ناراضی", "ناراضیم", "کلاه بردار", "کلاه برداری", "کلاه بردارید", "بزرگ بود", "کوچیک بود", "کوچک بود", "فرق داره", "فرق دارد", "خرابه", "پولم رو پس", "پول من رو پس", "با یه آدم", "با آدم حرف", "یکی جواب بده", "جواب بدید", "پشتیبان", "پشتیبانی", "اپراتور", "مدیر", "ادمین", "شکایت", "خراب", "اشتباه فرستادید", "نرسیده", "کلاهبرداری")),
    ("cancel", ("کنسلش", "نمیخوام سفارشم", "نمیخوام دیگه", "لغو سفارش", "کنسل", "کنسلی", "منصرف", "لغوش")),
    ("order", ("پستچی", "رسید رو فرستادم", "فیش فرستادم", "فیش رو فرستادم", "بسته من", "هنوز نیومده", "هنوز نرسیده", "به دستم نرسیده", "sefaresh", "سفارشم", "سفارش من", "سفارشام", "پیگیری", "رهگیری", "مرسوله", "بسته ام", "بستم", "کی میرسه", "فیشم", "وضعیت سفارش")),
    ("howto", ("میخوام خرید کنم", "ثبت سفارش کنم", "چطور ثبت سفارش", "چطوری ثبت سفارش", "چطور خرید کنم", "چطوری خرید کنم", "چطور سفارش", "چجوری سفارش", "چطوری سفارش", "چگونه سفارش", "چطور بخرم", "چجوری بخرم", "چطوری بخرم", "نحوه خرید", "نحوه سفارش", "میخوام سفارش بدم")),
    ("cart", ("سبد خرید", "سبدم")),
    ("payment", ("درگاه", "مبلغ رو زدم", "پول رو ریختم", "پول ریختم", "پول رو کجا", "پول رو به کجا", "شماره کارت", "کارت به کارت", "واریز", "پرداخت", "فیش", "حساب")),
    ("shipping", ("تیپاکس", "باربری", "ارسال", "پست", "پیک", "کرایه", "هزینه حمل", "شهرستان")),
    ("coupon", ("کد تخفیف", "کوپن")),
    ("discount", ("آفر", "گرونه", "تخفیف", "حراج", "آف")),
    ("gift", ("برای مامانم چی", "برای بابام چی", "واسه مامانم چی", "واسه بابام چی", "روز مادر", "روز پدر", "برای تولد", "واسه تولد", "سالگرد", "هدیه", "کادو", "سوغاتی")),
    ("best", ("پرفروش", "پرفروشترین", "محبوب", "پیشنهاد", "چی بخرم")),
    ("newest", ("جدید", "جدیدترین", "تازه")),
    ("cheap", ("ارزان", "ارزون", "ارزانترین", "ارزونترین", "اقتصادی")),
    ("catalog", ("محصولات", "محصولاتتون", "لیست", "کاتالوگ", "دسته بندی", "چی دارید", "چی دارین", "چیا دارید", "چیا دارین", "چی میفروشید", "منو")),
    ("about", ("تلفن دارید", "ساعت کاریتون", "کی باز", "ساعت چند باز", "شماره تلفن", "درباره", "تماس", "ساعت کاری")),
    ("howareyou", ("خوبی", "خوبین", "خوبید", "چطوری", "حالت چطوره")),
    ("bot", ("ربات نیستی", "ربات هستی", "آدمی", "تو کی هستی", "شما کی هستید")),
    ("greet", ("خسته نباشید", "صبحتون بخیر", "روز بخیر", "عصر بخیر", "سلام", "درود", "وقت بخیر", "صبح بخیر", "شب بخیر", "های", "hi", "hello")),
    ("thanks", ("دستتون درد نکنه", "دستت درد نکنه", "بای", "فعلا خدافظ", "خدافظ", "ممنون", "مرسی", "تشکر", "دمت گرم", "سپاس", "خداحافظ", "خدانگهدار")),
)
_STOP = {"سلام", "قیمت", "چند", "چنده", "دارید", "دارین", "هست", "موجود", "موجوده", "میخوام",
         "میخواستم", "لطفا", "از", "به", "با", "تا", "من", "ما", "که", "چه", "چی", "دارم", "کنم", "است", "برای", "این", "اون", "شما", "یک", "رو", "آیا", "چقدر", "چقدره", "ممنون"}


def normalize(text):
    text = str(text or "").translate(_CHARS).translate(_DIGITS).lower()
    # keep the decimal point of «۱.۵» / «۱/۵» / «۱٫۵»; all other punctuation is a space
    text = re.sub(r"(?<=\d)[./٫](?=\d)", ".", text)
    text = " ".join(re.sub(r"(?<!\d)\.|\.(?!\d)|[^\w\s.]", " ", text).split())
    text = re.sub(r"([^\W\d_])\1{2,}", r"\1", text)  # «سلاااام»
    text = re.sub(r"(?<!\S)(ن?می) (?=\S)", r"\1", text)  # «می فرستید»
    # «کفش‌ها» must stay one word, or its «ها/های» reads as the greeting «های»
    return re.sub(r"(?<=\S\S) (هاتون|هاشون|هایی|های|ها|تون|شون)(?!\S)", r"\1", text)


# Spoken and Latin-letter spellings. Only the customer's message goes through this,
# never a product title.
_SPOKEN = {"میخام": "میخوام", "میخاستم": "میخواستم", "چقد": "چقدر", "چقده": "چقدره", "قیمتاش": "قیمتش",
           "قیمتا": "قیمت", "قیمتشو": "قیمتش", "رنگاش": "رنگش", "رنگاشو": "رنگش",
           "سایزاش": "سایزش", "سایزشو": "سایزش", "رنگشو": "رنگش", "مدلاش": "مدلش", "موجودیش": "موجودی", "چنده اش": "چنده", "تخفیفی": "تخفیف", "دارن": "دارید", "داری": "دارید",
           "بفرستین": "بفرستید", "میفرستین": "میفرستید", "هزینش": "هزینه", "ارسالش": "ارسال",
           "موجوده": "موجود", "مرجوعش": "مرجوع", "ادمینتون": "ادمین",
           "سلم": "سلام", "سلاام": "سلام", "قمیت": "قیمت", "قیمیت": "قیمت", "ارسل": "ارسال",
           "تخفبف": "تخفیف", "تخیف": "تخفیف", "موجده": "موجود", "رسیدو": "رسید رو",
           "چن": "چند", "پستش": "پست", "چجوری": "چطوری", "واسم": "برام", "نمیخام": "نمیخوام",
           "سفارشمو": "سفارشم رو", "سفارشمون": "سفارشم", "پولمو": "پولم رو", "پولو": "پول رو",
           "کارتتونو": "کارت رو", "کارتتون": "کارت", "کارتو": "کارت رو", 
           "تخفیفم": "تخفیف", "میدین": "میدید", "بدین": "بدید"}
_FINGLISH = {"salam": "سلام", "slm": "سلام", "gheymat": "قیمت", "ghimat": "قیمت", "gheymatesh": "قیمتش",
             "chande": "چنده", "chand": "چند", "mojood": "موجود", "mojod": "موجود", "darid": "دارید",
             "darin": "دارین", "ersal": "ارسال", "takhfif": "تخفیف", "sefaresh": "سفارش",
             "sefareshe": "سفارش", "sefaresham": "سفارشم", "peygiri": "پیگیری", "shomare": "شماره",
             "kart": "کارت", "mamnon": "ممنون", "mamnoon": "ممنون", "merci": "مرسی", "mersi": "مرسی",
             "mikham": "میخوام", "hazine": "هزینه", "rang": "رنگ", "size": "سایز", "poshtiban": "پشتیبان",
             "gheimat": "قیمت", "geymat": "قیمت", "man": "من", "koja": "کجا", "ast": "است",
             "nadarid": "ندارید", "daram": "دارم", "laghv": "لغو", "cancel": "کنسل", "adres": "آدرس"}


def understand(message, fixes=None):
    """normalize() plus the customer's own way of writing."""
    words = [_FINGLISH.get(w, w) for w in normalize(message).split()]
    words = [_SPOKEN.get(w, w) for w in words]
    return " ".join((fixes or {}).get(w, w) for w in words)


def taught(text, phrases, keys):
    """Keys whose taught phrases appear in the message."""
    return [k for k, items in (phrases or {}).items()
            if k in keys and any(has(text, understand(w)) or has(text, w) for w in items)]


def has(text, phrase):
    """Whole-word match, so «پست» does not fire inside «پوست» or «پستانک»."""
    return f" {normalize(phrase)} " in f" {text} "


_ACKS = ("باشه", "اوکی", "اوکیه", "ok", "حله", "چشم")


def intents(text, phrases=None):
    """Every intent in the message, most important first; small typos are forgiven."""
    if text in _ACKS:  # only as the whole message
        return ["thanks"]
    own = taught(text, phrases, [name for name, _ in INTENTS])  # the admin's word wins
    found = own + [name for name, words in INTENTS if name not in own and any(has(text, w) for w in words)]
    if found or topics(text, phrases):
        return found
    tokens = [w for w in text.split() if len(w) >= 5 and w not in _STOP and w not in ("سفارش", "ایران", "ایرانی")]  # «سفارش» alone is not «سفارشم»
    return [name for name, words in INTENTS
            if any(get_close_matches(t, [w for w in words if " " not in w and len(w) >= 5], 1, 0.8)
                   for t in tokens)]


def intent(text):
    return next(iter(intents(text)), "")


def topics(text, phrases=None):
    own = taught(text, phrases, TOPICS)
    return own + [key for key, (_, words) in TOPICS.items() if key not in own and any(has(text, w) for w in words)]


def topic(text):
    return next(iter(topics(text)), "")


def price_limit(text):
    """«زیر ۵۰۰ هزار» / «تا 2 میلیون» -> amount in toman, else None."""
    m = re.search(r"(?:^| )(?:زیر|تا|کمتر از|حداکثر) (\d[\d .]*) ?(هزار|میلیون|تومان|تومن)", text)
    if not m:
        return None
    number = m.group(1).replace(" ", "").rstrip(".")
    if re.fullmatch(r"\d{1,3}(\.\d{3})+", number) and m.group(2) in ("تومان", "تومن"):
        number = number.replace(".", "")  # 500.000 تومان
    try:
        value = float(number)
    except ValueError:
        return None
    return int(round(value * {"هزار": 1000, "میلیون": 1000000}.get(m.group(2), 1)))


def stem(word):
    for suffix in ("هاتون", "هاشون", "هایی", "های", "ها", "تون", "تان", "شون"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 2:
            return word[:-len(suffix)]
    return word


def parse_hours(raw):
    """'9-13, 16:30-22' -> '09:00-13:00,16:30-22:00'. '24' means always."""
    raw = str(raw or "").translate(_DIGITS).replace("تا", "-").replace("،", ",").strip()
    if raw == "24":
        return "00:00-24:00"
    ranges = []
    for part in raw.split(","):
        m = re.fullmatch(r"\s*(\d{1,2})(?::(\d{2}))?\s*-\s*(\d{1,2})(?::(\d{2}))?\s*", part)
        if not m:
            raise ValueError("bad hours")
        h1, m1, h2, m2 = (int(x or 0) for x in m.groups())
        start, end = h1 * 60 + m1, h2 * 60 + m2
        if m1 > 59 or m2 > 59 or start >= 1440 or end > 1440 or start == end:
            raise ValueError("bad hours")
        ranges.append(f"{h1:02d}:{m1:02d}-{h2:02d}:{m2:02d}")
    return ",".join(ranges)


def in_hours(hours, now):
    minute = now.hour * 60 + now.minute
    for part in filter(None, str(hours).split(",")):
        start, end = (int(x[:2]) * 60 + int(x[3:]) for x in part.split("-"))
        # end < start: the window passes midnight, e.g. 22:00-02:00
        if (start <= minute < end) if start < end else (minute >= start or minute < end):
            return True
    return False


# -------------------------------------------------------------- follow ups
_ASPECTS = {"قیمت", "قیمتش", "قیمتشون", "چنده", "موجود", "موجوده", "موجودی", "داره", "دارین", "دارید",
            "تومنه", "تومن ه", "رنگ", "رنگش", "رنگی", "رنگبندی", "سایز", "سایزش", "مدل", "مدلش"}
_FILLER = {"چند", "چقدر", "چقدره", "هست", "هستش", "نیست", "اون", "این", "همون", "همین", "یکی", "چه",
           "چی", "میشه", "رو", "را", "آیا", "لطفا", "سلام", "و", "هم", "دیگه", "تومن", "تومان", "است"}
CONTEXT_SECONDS = 30 * 60
_context = {}  # user_id -> (time, product ids); memory only, gone after a restart
_lock = threading.Lock()


def remember(uid, ids):
    with _lock:
        if len(_context) > 2000:
            _context.clear()
        if ids:
            _context[uid] = (time.time(), list(ids))


def recall(uid):
    stamp, ids = _context.get(uid, (0, []))
    return ids if time.time() - stamp < CONTEXT_SECONDS else []


def asks_detail(text):
    return any(w in _ASPECTS for w in text.split())


def mentioned(text, variants):
    """Colours, sizes and option names of these variants that the customer wrote."""
    values = {str(v[k]).strip() for v in variants for k in ("color", "size", "title") if v.get(k)}
    out = []
    for value in sorted(values):
        n = normalize(value)
        # a bare number is a budget or a quantity unless «سایز» is written
        if n and (has(text, f"سایز {n}") if n.isdigit() else any(has(text, n + end) for end in ("", "ش", "شو", "شم"))):
            out.append(value)
    return out


def is_follow_up(text, variants=()):
    """«قیمتش چنده؟» / «قرمزش هست؟»: nothing in it names another product."""
    known = set()
    for value in mentioned(text, variants):
        for w in normalize(value).split():
            known |= {w, w + "ش", w + "شو", w + "شم"}
    words = text.split()
    return (0 < len(words) <= 6 and (asks_detail(text) or bool(known))
            and all(w in _ASPECTS or w in _FILLER or w in known for w in words))


def order_number(text):
    """«سفارش ۱۲ کجاست» -> 12; «سفارش ۲ تا کیف» is a quantity, not a number."""
    m = re.search(r"(?:^| )(?:سفارش|فاکتور)(?: شماره)? (\d{1,9})(?! ?(?:تا|عدد|دونه|دانه)(?: |$)|[\d.])(?= |$)", text)
    return int(m.group(1)) if m else None


_CHEAPER = re.compile(r"(?:^| )(?:ارزان|ارزون) ?تر(?:ش)?(?= |$)")


def wants_cheaper(text):
    """«ارزون‌ترش رو ندارید؟» about the product just shown (not «ارزون‌ترین»)."""
    if not _CHEAPER.search(text):
        return False
    rest = _CHEAPER.sub(" ", text).split()
    return all(w in _ASPECTS or w in _FILLER or w in ("ندارید", "ندارین", "نداری", "ازش", "از") for w in rest)


# ------------------------------------------------------ unanswered questions
def question_key(question):
    """Short stable id for a button: the list may change before it is tapped."""
    return hashlib.sha1(question.encode("utf-8")).hexdigest()[:10]


def drop_missed(db, question):
    with _lock:
        rows = [x for x in load_missed(db) if x["q"] != question]
        db.set_setting("auto_missed", json.dumps(rows, ensure_ascii=False))


def load_missed(db):
    try:
        return [x for x in json.loads(db.setting("auto_missed") or "[]") if x.get("q")]
    except (ValueError, AttributeError, TypeError):
        return []


def log_missed(db, text):
    """Keep what the bot could not answer, so the admin can teach it."""
    text = re.sub(r"\d{5,}", "…", text)[:80]  # no phone or card numbers
    if not text or len(text.split()) > 15:
        return
    with _lock:
        rows = load_missed(db)
        old = next((x for x in rows if x["q"] == text), None)
        if old:
            rows.remove(old)
        rows.append({"q": text, "n": (old["n"] if old else 0) + 1})
        db.set_setting("auto_missed", json.dumps(rows[-25:], ensure_ascii=False))


def _same_word(a, b):
    if a == b:
        return True
    if a.lstrip("ن") == b.lstrip("ن"):  # «دارد» and «ندارد» ask opposite things
        return False
    return min(len(a), len(b)) >= 4 and bool(get_close_matches(a, [b], 1, 0.8))


def similarity(text, question):
    """How close a message is to a whole taught question, 0 to 1."""
    mine = [w for w in text.split() if w not in _STOP and w not in _FILLER]
    theirs = [w for w in understand(question).split() if w not in _STOP and w not in _FILLER]
    if len(theirs) < 2:
        return 0
    missing = [t for t in theirs if not any(_same_word(t, m) for m in mine)]
    extra = [m for m in mine if not any(_same_word(t, m) for t in theirs)]
    if missing and extra:  # «ارسال به تبریز» is not «ارسال به کرج»
        return 0
    score = 1 - (len(missing) + len(extra)) / max(len(mine), len(theirs))
    return score if score >= 0.75 else 0


def faq_answer(items, text):
    for item in items:
        if any(understand(k) and (has(text, understand(k)) or has(text, k)) for k in item["k"]):
            return item["a"]
    best = max(((similarity(text, k), item["a"]) for item in items for k in item["k"]),
               key=lambda x: x[0], default=(0, None))
    return best[1] if best[0] else None


def _synonyms(text, groups):
    """Other names for the things named in the text, as single title words."""
    out = []
    for group in groups:
        if any(has(text, name) for name in group):
            out += [stem(normalize(name)) for name in group if " " not in normalize(name)]
    return out


def find_products(db, text, limit=5, synonyms=()):
    """Match by product or category title; tolerates plurals and small typos."""
    words = [stem(w) for w in text.split() if w not in _STOP]
    words = [w for w in words if len(w) >= 2]
    others = [w for w in _synonyms(text, synonyms) if w not in words]
    scored = []
    for row in db.all("SELECT p.id,p.title,c.title category FROM products p "
                      "LEFT JOIN categories c ON c.id=p.category_id "
                      f"WHERE {VISIBLE} ORDER BY p.id DESC"):
        title = [stem(w) for w in normalize(row["title"]).split()]
        category = [stem(w) for w in normalize(row["category"] or "").split()]
        score = 0
        if not any(w in title for w in words) and any(w in title for w in others):
            score += 3
        for w in words:
            if w in title:
                score += 3
            elif w in category:
                score += 2
            elif len(w) >= 4 and get_close_matches(w, title, 1, 0.8):
                score += 1
        if score:
            scored.append((score, row["id"]))
    scored.sort(key=lambda x: -x[0])
    return [pid for _, pid in scored[:limit]]
