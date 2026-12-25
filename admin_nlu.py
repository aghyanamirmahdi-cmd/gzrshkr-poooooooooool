# -*- coding: utf-8 -*-
"""فهم دستورهای کلامی ادمین (قانون‌محور، بدون سرویس بیرونی). به تلگرام و دیتابیس وابسته نیست.

قاعده: فقط وقتی دستور است که فعلِ دستوری داشته باشد؛ جمله‌ی منفی («محرومش نکن») هیچ‌وقت اجرا نمی‌شود.
"""
import re
from dataclasses import dataclass, field

import smart_chat


@dataclass
class Cmd:
    intent: str
    ids: list = field(default_factory=list)
    username: str = ""
    name: str = ""
    pronoun: bool = False          # «محرومش کن»، «همین کاربر»
    days: int = None
    number2: int = None
    minutes: int = None
    value: str = ""                # on / off / group / pv
    body: str = ""                 # متن پیام (همگانی یا خصوصی)


_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "0123456789" * 2)
_NUM_WORDS = {"یک": 1, "یه": 1, "دو": 2, "سه": 3, "چهار": 4, "پنج": 5, "شش": 6, "شیش": 6, "هفت": 7,
              "هشت": 8, "نه": 9, "ده": 10, "پانزده": 15, "پونزده": 15, "بیست": 20, "سی": 30,
              "چهل": 40, "شصت": 60, "نود": 90}


def normalize(text: str) -> str:
    t = (text or "").translate(_DIGITS).replace("ي", "ی").replace("ك", "ک").replace("\u200c", " ")
    t = re.sub(r"[\u064b-\u065f\u0640]", "", t)
    t = re.sub(r"[^\w\s@]", " ", t)
    t = " ".join(t.split()).lower()
    words = "|".join(_NUM_WORDS)
    return re.sub(rf"(?<!\w)({words}) (?=(?:روز|هفته|ماه|سال|ساعت|دقیقه)(?:ه)?(?!\w))",
                  lambda m: f"{_NUM_WORDS[m.group(1)]} ", t)


def has(t: str, pattern: str) -> bool:
    return re.search(rf"(?<!\w)(?:{pattern})(?!\w)", t) is not None


DO = r"کن|کنید|کنین|بکن|بکنید|کنش|کنیش|کنی|کنم|کنیم|بشه|شود|بذار|بزار"
GIVE = r"بده|بدید|بدین|بدی|بگو|بگید|نشون بده|نشان بده|ببینم|بیار|میخوام|می خوام|بفرست|بفرستید"
SEND = r"بفرست|بفرستید|بفرستی|بده|بدید|بزن|بزنید|ارسال کن|اعلام کن"
_NEGATED = (r"نکن|نکنید|نکنین|نکنی|نکنیم|نکنش|نده|ندید|ندین|نزن|نزنید|نفرست|نفرستید|نشه|نشود|"
            r"نگیر|برندار|برنداری|نمیخوام|نمی خوام|لازم نیست")
_ACTIONISH = (r"محروم(?:ش)?|مسدود(?:ش)?|بن(?:ش)?|بلاک(?:ش)?|آزاد(?:ش)?|حذف(?:ش)?|پاک(?:ش)?|پیام|مجاز|ویژه|vip|"
              r"گزارش|خاموش|روشن|تگ|ریست|اکسل|دسترسی|محرومیت|گروه")

_BAN = r"(?:محروم|مسدود|بلاک|تعلیق|بن)(?:ش|شون)?"
_STOP = set((
    "ربات روبات سرور جان جون عزیز عزیزم لطفا بی زحمت میشه می شه حالا الان فعلا هم دیگه برام برامون واسم واسه برای "
    "کاربر کاربره اکانت حساب آقای اقای خانم خانوم این اون آن همین همون اینو اونو همینو همونو یکی یه نفر "
    "محروم محرومش محرومیت مسدود مسدودش بلاک بلاکش بن بنش تعلیق آزاد ازاد آزادش ازادش حذف حذفش پاک پاکش "
    "مجاز مجازش ویژه vip وی ای پی اشتراک دسترسی لیست اضافه خارج رفع فعال رایگان "
    "کن کنید کنین بکن بکنید کنش کنیش کنی کنم کنیم بده بدید بدین بگو بگید بگیر بردار بفرست "
    "میخوام می خوام نشون نشان ببینم بیار در دربیار از به رو را و تا مدت روز روزه هفته ماه سال نامحدود دائم دائمی همیشه "
    "اطلاعات مشخصات پروفایل کارت آمار امار وضعیت پیدا جستجو سرچ چیه چطوره چقدر چند خونده خوانده زده امروز دیروز "
    "پیام مورد نظر"
).split())
# اگر «هدفِ» جمله یکی از این‌ها باشد، منظور یک کاربر نیست («پیام رو پاک کن»)
_NOT_PEOPLE = re.compile(r"(?:پیام|گزارش|فایل|کانال|گروه|تاریخچه|آمار|امار|ربات|عکس|متن|دکمه|منو|بک|آپ|بکاپ|همه|پنل|کیف|سکه)"
                         r"(?:ها|های|هام|هامو|هارو|م|مو|ت|تو|ش|شو|و)?")


def _clean_name(chunk: str) -> str:
    words = [w for w in chunk.split() if w not in _STOP and not w.isdigit() and not w.startswith("@")]
    if not words or len(words) > 3 or _NOT_PEOPLE.fullmatch(words[0]):
        return ""
    return " ".join(words)


def _target(c: Cmd, t: str) -> Cmd:
    c.ids = [int(x) for x in re.findall(r"(?<!\w)\d{5,18}(?!\w)", t)]
    m = re.search(r"@(\w{4,32})", t)
    c.username = m.group(1) if m and not m.group(1).endswith("bot") else ""
    c.pronoun = has(t, r"(?:محروم|مسدود|بن|بلاک|آزاد|ازاد|حذف|پاک|مجاز|ویژه)(?:ش|شو)|این(?:و)?|همین(?:و)?|همون(?:و)?|اونو")
    if not (c.ids or c.username):
        for pattern in (r"^(.*?)(?<!\w)(?:رو|را)(?!\w)", r"(?<!\w)به (.+)$",
                        r"(?<!\w)(?:اطلاعات|مشخصات|پروفایل|کارت|آمار|امار|وضعیت) (.+)$",
                        r"^(.+?) (?:امروز|دیروز|این هفته|این ماه)(?!\w)", r"^(.+)$"):
            m = re.search(pattern, t)
            if m:
                c.name = _clean_name(m.group(1))
                if c.name:
                    break
    return c


def _days(t: str):
    m = re.search(r"(?<!\w)(\d{1,4}) ?(روز|روزه|هفته|ماه|ماهه|سال|ساله)(?!\w)", t)
    if m:
        return int(m.group(1)) * {"ر": 1, "ه": 7, "م": 30, "س": 365}[m.group(2)[0]]
    if has(t, r"نامحدود|دائم|دائمی|همیشه"):
        return 0
    return None


def _body(raw: str) -> str:
    """متن بعد از «:» یا خط جدید، یا بعد از «بگو که»."""
    m = re.search(r"^[^:\n]{0,80}[:\n]\s*(.+)$", raw.strip(), re.S)
    if m:
        return m.group(1).strip()
    m = re.search(r"(?:بگو|بگید|اطلاع بده|اعلام کن)\s+(?:که\s+)?(.{4,})$", raw.strip(), re.S)
    return m.group(1).strip() if m else ""


# ---------- صدا زدن ربات: «ربات» یا «سرور» ----------
NAMES = r"(?:ربات|روبات|سرور)"
_HEY = r"(?:(?:سلام|هی|خب|آقا|اقا|ای)(?: |$))*"
_CALL_START = rf"^{_HEY}{NAMES}(?: (?:جان|جون|عزیز|عزیزم))?(?: |$)"
# «آمار ربات» و «وضعیت سرور» صدا زدن نیست
_CALL_END = rf"(?<!آمار)(?<!امار)(?<!وضعیت) {NAMES}(?: (?:جان|جون))?$"


def called(t: str) -> bool:
    """ورودی: خروجی normalize. آیا ربات را (اول یا آخر جمله) صدا زده‌اند؟"""
    return bool(re.search(_CALL_START, t) or re.search(_CALL_END, t))


def strip_call(t: str) -> str:
    return re.sub(_CALL_END, "", re.sub(_CALL_START, "", t)).strip()


# ---------- خاموش/روشن کردن ربات در یک گروه ----------
# کلمه‌هایی که کنار «خاموش/روشن» معنی را عوض نمی‌کنند
_FILLER = set("لطفا حالا دیگه فعلا یه لحظه دقیقه کم یکم تو این گروه اینجا رو برو بی زحمت میشه می شه و هم پس خب".split())
_OFF_WORDS = {"خاموش", "ساکت", "سکوت"}
_ON_WORDS = {"روشن", "بیدار"}
_VERBS = {"شو", "باش", "بشو", "کن", "بشی", "شی", "باشی", "شید", "باشید"}


def _power_words(t: str):
    """«سرور یه کم ساکت باش لطفا»: فقط اگر جز خاموش/روشن و کلمه‌های بی‌اثر چیزی نباشد."""
    words = [w for w in t.split() if w not in _FILLER and w not in _VERBS]
    if words and all(w in _OFF_WORDS for w in words):
        return "off"
    if words and all(w in _ON_WORDS for w in words):
        return "on"
    if re.fullmatch(r"(?:(?:هیچی|چیزی|حرف) )?(?:نگو|نزن)|(?:جواب )?(?:هیچکس|کسی)(?: رو)? (?:جواب )?نده", " ".join(words)):
        return "off"
    return None


_OFF = (r"خاموش(?: (?:شو|باش|بشو|شید|باشید))?|ساکت(?: (?:شو|باش|بشو))?|سکوت(?: کن)?|خفه شو|"
        r"(?:دیگه )?(?:جواب|حرف) (?:نده|نزن)")
_ON = (r"روشن(?: (?:شو|باش|بشو|شید|باشید))?|بیدار شو|فعال شو|برگرد|"
       r"(?:می ?تونی )?(?:دوباره )?(?:جواب بده|حرف بزن)")


def power(text: str, addressed: bool = False):
    """'off' / 'on' / None. فقط کل جمله؛ «محرومیت خودکار رو خاموش کن» به این‌جا ربطی ندارد.

    addressed: روی پیام ربات ریپلای شده یا منشن شده (پس گفتن اسمش لازم نیست).
    """
    t = normalize(re.sub(r"@\w*bot(?!\w)", " ", text or "", flags=re.I))
    named = called(t)
    if not (named or addressed):
        return None
    t = strip_call(t)
    t = re.sub(r"^(?:لطفا |حالا |دیگه |فعلا |رو )+|(?: (?:لطفا|دیگه|فعلا))+$", "", t).strip()
    if re.fullmatch(_OFF, t):
        return "off"
    if re.fullmatch(_ON, t):
        return "on"
    return _power_words(t)


# ---------- لحن باادب / بی‌ادب ----------
_RUDE = r"(?:بی ?ادب|بی ?تربیت|گستاخ|پررو)(?:انه)?(?: ?تر)?"
_POLITE = r"(?:با ?ادب|مودب|مؤدب|محترم|با ?تربیت)(?:انه)?(?: ?تر)?"
_TONE_VERB = r"شو|بشو|باشی|بشی|حرف بزنی|صحبت کنی|کنی|باش|باشید|بشه|کن|کنید|بکن|حرف بزن|صحبت کن|رفتار کن|جواب بده|بذار|بزار"
_TONE_NEG = r"نشو|نباش|نباشید|نکن|حرف نزن|صحبت نکن|رفتار نکن"


def parse_tone(t: str):
    """Cmd(tone) یا None. value: rude/polite/free — body: me/group/person."""
    value = None
    if has(t, r"لحن") and has(t, rf"(?:آزاد|ازاد|عادی|پیش ?فرض)(?: (?:{_TONE_VERB}))?|مثل گروه\w*"):
        value = "free"
    else:
        for tone, words in (("rude", _RUDE), ("polite", _POLITE)):
            if not has(t, words):
                continue
            if has(t, _TONE_NEG):                    # «بی‌ادب نباش» یعنی مودب باش
                value = "polite" if tone == "rude" else None
            elif has(t, _TONE_VERB) or (has(t, r"لحن") and len(t.split()) <= 8) \
                    or re.fullmatch(rf"(?:(?:یکم|یه کم|کمی|لطفا|حالا) )+{words}", t) \
                    or re.fullmatch(rf"{words}(?<=تر)", t):
                value = tone
            break
    if not value or has(t, r"چرا|آیا"):
        return None
    c = Cmd("tone", value=value)
    c.ids = [int(x) for x in re.findall(r"(?<!\w)\d{5,18}(?!\w)", t)]
    m = re.search(r"@(\w{4,32})", t)
    c.username = m.group(1) if m and not m.group(1).endswith("bot") else ""
    c.pronoun = has(t, r"(?:با |لحن )?(?:این|اون|همین|همون)(?:و| یکی| کاربر)?(?! گروه)|باهاش")
    if c.ids or c.username or c.pronoun:
        c.body = "person"
    elif has(t, r"گروه\w*|همه|همگی|بچه ?ها"):
        c.body = "group"
    elif has(t, r"با من|باهام|لحن من|منو|من رو"):
        c.body = "me"
    else:
        for pattern in (rf"(?<!\w)با (.+?) (?=(?:خیلی )?(?:{_RUDE}|{_POLITE}|حرف|صحبت|رفتار))",
                        r"(?<!\w)لحن (.+?) (?:رو|را)(?!\w)", r"^(.+?) (?:رو|را)(?!\w)"):
            m = re.search(pattern, t)
            if m and m.group(1) not in ("لحن", "لحنت", "خودت", "لحن خودت"):
                name = _clean_name(re.sub(r"^لحن ", "", m.group(1)))
                if name and name not in ("لحن", "لحنت", "خودت", "خیلی", "یکم", "کمی"):
                    c.name, c.body = name, "person"
                    break
    return c


def parse(text: str):
    """Cmd یا None. ترتیب شرط‌ها مهم است: خاص‌تر اول."""
    raw = (text or "").strip()
    if not raw or raw.startswith("/") or len(raw) > 4000:
        return None
    body = _body(raw)
    head = re.split(r"[:\n]", raw, maxsplit=1)[0] if body else raw
    t = normalize(head)
    t = " ".join(re.sub(r"(?<!\w)(?:لطفا|لطفاً)(?!\w)|@\w*bot(?!\w)", " ", t).split())
    # «ربات/سرور»ِ صدا زدن حذف می‌شود، ولی «آمار ربات» و «وضعیت ربات» نه
    t = strip_call(t)
    if not t or len(t.split()) > 25 or smart_chat.data_query(raw):
        return None
    tone = parse_tone(t)                       # قبل از «آزاد کن»ِ محرومیت
    if tone:
        return tone

    if has(t, _NEGATED) and has(t, _ACTIONISH):
        return Cmd("negated")
    why = has(t, r"چرا|آیا")

    # ---------- پیام‌ها ----------
    if has(t, r"(?:یادآوری|یاداوری|یادآور|تذکر)") and has(t, r"گزارش|کسایی|کسانی|اونایی") and has(t, f"{DO}|{SEND}"):
        return Cmd("remind_missing")
    if has(t, r"(?:کسایی|کسانی|اونایی) که .*(?:گزارش).*") and has(t, rf"{SEND}|بگو|یادآوری"):
        return Cmd("remind_missing")
    if has(t, r"پیام همگانی|همگانی") and has(t, f"{SEND}|{DO}|{GIVE}") \
            or has(t, r"به (?:همه|کاربرا|کاربران)(?: ی)?(?: (?:کاربرا|کاربران))?") and has(t, rf"پیام|{SEND}|بگو|اطلاع"):
        return Cmd("broadcast", body=body)
    if has(t, r"پیام") and has(t, r"به") and has(t, SEND):
        c = _target(Cmd("message_user", body=body), t)
        return c if (c.ids or c.username or c.name or c.pronoun or has(t, r"بهش")) else None
    if has(t, r"بهش") and has(t, r"پیام|بگو"):
        return Cmd("message_user", body=body, pronoun=True)

    if why:
        return None

    # ---------- تنظیمات (قبل از محروم‌کردن، چون همان کلمه‌ها را دارند) ----------
    if has(t, r"محرومیت خودکار|اتو ?بن|بن خودکار"):
        if has(t, rf"(?:خاموش|غیر ?فعال|قطع)(?:ش)? (?:{DO})"):
            return Cmd("autoban", value="off")
        if has(t, rf"(?:روشن|فعال)(?:ش)? (?:{DO})"):
            return Cmd("autoban", value="on")
        if not has(t, DO):
            return Cmd("autoban_status")
    if has(t, r"بدون گزارش") and has(t, r"محروم(?:یت)?|بن|مسدود") and re.search(r"\d", t):
        return Cmd("set_ban_after", days=_days(t) or int(re.search(r"\d+", t).group()))
    if has(t, r"مدت (?:زمان )?محرومیت") and has(t, DO):
        m = re.search(r"(?<!\w)\d{1,4}(?!\w)", t)
        return Cmd("set_ban_days", days=_days(t) or (int(m.group()) if m else None))
    if has(t, r"بازه(?: ی)?(?: ثبت)?(?: گزارش)?") and has(t, f"{DO}|بزار|باشه"):
        nums = [int(x) for x in re.findall(r"\d+", t)]
        return Cmd("set_window", days=nums[0] if len(nums) == 2 else None, number2=nums[1] if len(nums) == 2 else None)
    if has(t, r"بک ?آپ|بکاپ|پشتیبان"):
        m = re.search(r"(?:هر|روی) (\d+) (دقیقه|ساعت|روز)", t)
        if m and has(t, f"{DO}|بگیر"):
            return Cmd("set_backup", minutes=int(m.group(1)) * {"د": 1, "س": 60, "ر": 1440}[m.group(2)[0]])
        if has(t, rf"خاموش(?:ش)? (?:{DO})"):
            return Cmd("set_backup", minutes=0)
        if has(t, rf"بگیر|{SEND}"):
            return Cmd("use_button", value="backup")
    if has(t, r"پاسخ ?گو(?:ی)?(?: هوشمند)?|(?:جواب|چت|پاسخ) هوشمند") and has(t, r"خاموش|روشن|فعال|غیر ?فعال"):
        value = "off" if has(t, r"خاموش|غیر ?فعال") else "on"
        return Cmd("smart_toggle", value=value, body="pv" if has(t, r"پیوی|خصوصی") else "group")
    if has(t, r"ریست|بازیابی|ریستور") and has(t, DO):
        return Cmd("use_button", value="dangerous")

    # ---------- گروه ----------
    if has(t, r"گروه(?: رو| را)?"):
        if has(t, rf"(?:حذف|لغو ثبت|بردار)(?:ش)? ?(?:{DO})?") and has(t, rf"{DO}|بردار") and has(t, r"(?:این )?گروه (?:رو|را)? ?.*(?:حذف|لغو|بردار)|(?:حذف|لغو) (?:این )?گروه"):
            return Cmd("remove_group")
        if has(t, rf"(?:ثبت|اضافه)(?:ش)? (?:{DO})"):
            return Cmd("add_group")
        if has(t, r"آمار|امار|رتبه ?بندی|برترین"):
            return Cmd("group_stats")
    # ---------- گزارش‌ها و آمار ----------
    if has(t, r"کی|کیا|کیان|چه کسایی|چه کسانی|کدوم(?:ا|شون)?|لیست|اسم") and has(t, r"گزارش.*(?:ندادن|نداده|ندادند|نفرستادن|نفرستاده|نزدن|ثبت نکردن|نکرده)|(?:نخوندن|غایب(?:ا|ها|ین)?)") \
            or has(t, r"غایب(?:ا|ها|ین)(?: ی)?(?: امروز)?"):
        return Cmd("who_missing")
    if has(t, r"چند ?(?:تا |نفر )?.*گزارش (?:دادن|داده|فرستادن|ثبت کردن)|خلاصه(?: ی)? امروز") and not has(t, SEND):
        return Cmd("today_summary")
    if has(t, r"گزارش ?کار|گزارش (?:امروز|شبانه|روزانه)|خلاصه(?: ی)? امروز") and has(t, SEND):
        return Cmd("report_now")
    if has(t, r"اکسل|خروجی") and has(t, rf"{SEND}|بگیر|{GIVE}"):
        return Cmd("export")

    # ---------- محرومیت ----------
    if has(t, r"(?:همه|همگی|تمام)(?: ی)?(?: (?:محروم(?:ا|ها|ین|ان)?|مسدود(?:ا|ها)?))?") and has(t, rf"(?:آزاد|ازاد)(?:شون)? (?:{DO})|محرومیت.*بردار"):
        return Cmd("unban_all")
    if has(t, rf"(?:آزاد|ازاد)(?:ش|شو)? (?:{DO})|رفع (?:محرومیت|مسدودیت|بن)|(?:محرومیت|مسدودیت|بن).*(?:بردار|برداشته|لغو (?:{DO}))|"
              rf"(?:آنبن|انبن|آن ?بلاک)(?:ش)? (?:{DO})|از (?:محرومیت|مسدودی|بلاک).*(?:دربیار|در بیار|خارج (?:{DO}))"):
        return _target(Cmd("unban"), t)
    if has(t, r"محروم(?:ا|ها|ین|ان)|مسدود(?:ا|ها|ین|ان)|لیست محروم\w*|کیا محروم\w*") and has(t, rf"{GIVE}|کیا|کیان|کی|لیست|چند|کدوم\w*"):
        return Cmd("list_banned")
    if has(t, rf"{_BAN}(?: \w+){{0,3}}? (?:{DO})"):
        if has(t, r"همه|همگی"):
            return Cmd("use_button", value="ban_all")
        return _target(Cmd("ban", days=_days(t)), t)

    # ---------- دسترسی ----------
    if has(t, r"از (?:لیست )?مجاز(?:ها)?.*(?:حذف|خارج|بردار)\w*|دسترسی.*(?:(?:قطع|حذف|لغو)(?:ش)? (?:کن|کنید)|بگیر|بردار)"):
        return _target(Cmd("disallow"), t)
    if has(t, rf"(?:vip|وی ای پی|ویژه)(?:ش)?") and has(t, rf"بده|بدید|{DO}|فعال (?:{DO})"):
        return _target(Cmd("vip", days=_days(t)), t)
    if has(t, rf"مجاز(?:ش)? (?:{DO})|(?:به )?(?:لیست )?مجاز(?:ها)? (?:اضافه (?:{DO}))"):
        return _target(Cmd("allow"), t)

    # ---------- کاربران ----------
    if has(t, rf"(?:حذف|پاک)(?:ش|شو)? (?:{DO})"):
        if has(t, r"همه|همگی"):
            return Cmd("use_button", value="dangerous")
        c = _target(Cmd("delete"), t)
        explicit = c.ids or c.username or c.name or has(t, r"کاربر|اکانت|(?:حذف|پاک)ش")
        return c if explicit else None
    if has(t, r"لیست (?:همه )?(?:کاربرا|کاربران|اعضا)") and not has(t, r"گزارش"):
        return Cmd("users_list")
    if has(t, r"آمار (?:کل|ربات|سرور)|وضعیت (?:ربات|سرور)|(?:(?:ربات|سرور) )?چند ?(?:تا )?(?:کاربر|عضو)|تعداد کاربر\w*") or re.fullmatch(r"(?:آمار|امار)(?: (?:رو )?(?:بده|بگو|امروز))?", t):
        return Cmd("today_summary" if has(t, r"امروز") else "stats")
    if has(t, r"اطلاعات|مشخصات|پروفایل|کارت|آمار|امار|وضعیت") and has(t, rf"{GIVE}|چیه|چطوره") \
            or has(t, rf"(?:پیدا|جستجو|سرچ) (?:{DO})") \
            or has(t, r"(?:امروز|دیروز|این هفته|این ماه) (?:\w+ )?(?:چقدر|چند) .*(?:خونده|خوانده|زده)"):
        c = _target(Cmd("user_info"), t)
        return c if (c.ids or c.username or c.name or has(t, r"کاربر")) else None

    # ---------- خود ربات ----------
    if has(t, r"(?:چه (?:کار|کارایی|کارهایی|دستور\w*)|چی(?: ?کار(?:ا|هایی)?)?) (?:بلدی|میتونی|می تونی)|راهنمای دستور\w*"):
        return Cmd("help")
    if has(t, r"پنل(?: ادمین| مدیریت)?") and (len(t.split()) <= 2 or has(t, rf"باز (?:{DO})|{GIVE}")):
        return Cmd("panel")
    return _by_words(t)


def _by_words(t: str):
    """حدس از روی کلمه‌ها، فقط برای کارهایی که چیزی را تغییر نمی‌دهند. تغییرها فعلِ صریح می‌خواهند."""
    if len(t.split()) > 8 or has(t, _NEGATED) or has(t, r"من|خودم|دیروز"):
        return None
    ask = has(t, r"کی|کیا|کیان|کدوما|لیست|اسامی|اسم")
    if has(t, r"غایبا(?:ی)?|غایبین|غایب ها(?: ی)?") or (ask and has(t, r"گزارش\w*") and has(t, r"ن(?:داد|فرستاد|زد|نوشت)\w*|ثبت نکرد\w*|مونده\w*")):
        return Cmd("who_missing")
    if ask and has(t, r"محروم\w*|مسدود\w*|بن شده\w*"):
        return Cmd("list_banned")
    if has(t, r"(?:فایل )?اکسل"):
        return Cmd("export")
    if has(t, r"امار|آمار") and has(t, r"ربات|سرور|کلی|کاربرا|کاربران"):
        return Cmd("stats")
    return None


def small_talk(text: str):
    """hello / how / thanks / who / None — فقط جمله‌ی کوتاه."""
    t = normalize(text)
    t = " ".join(re.sub(r"(?<!\w)(?:ربات|روبات|سرور|جان|جون|عزیزم)(?!\w)|@\w*bot(?!\w)", " ", t).split())
    if not t:
        return "hello"
    if len(t.split()) > 6:
        return None
    for kind, pattern in (("who", r"کی هستی|اسمت چیه"), ("how", r"چطوری|خوبی|چه خبر|اوضاع چطوره|خسته نباشی|چی ?کار میکنی"), ("thanks", r"مرسی|ممنون|دمت گرم|تشکر|آفرین|عالی بود"),
                          ("hello", r"سلام|درود|صبح بخیر|عصر بخیر|شب بخیر|هستی|کجایی|بیداری|زنده ای|اونجایی")):
        if has(t, pattern):
            return kind
    return None


def yes_no(text: str):
    t = normalize(text)
    t = " ".join(re.sub(r"(?<!\w)(?:ربات|سرور|جان)(?!\w)", " ", t).split())
    if re.fullmatch(r"(?:آره|اره|بله|بلی|تایید|تأیید|تاییده|انجامش بده|انجام بده|اوکی|ok|حتما)(?: (?:کن|انجام بده|بزن))?", t):
        return True
    if re.fullmatch(r"(?:نه|خیر|لغو|بیخیال|بی خیال|ولش کن|کنسل|نمیخوام|منصرف شدم)(?: (?:کن|ممنون|مرسی))?", t):
        return False
    return None
