# -*- coding: utf-8 -*-
"""
تحلیل هوشمند متنِ گزارش مطالعه (بدون وابستگی به تلگرام؛ قابل تست مستقل).

نمونه‌هایی که فهمیده می‌شوند:
  «۴.۵ ساعت، ۶۰ تست، ۳۰ صفحه، زیست و فیزیولوژی»
  «امروز چهار ساعت و نیم خوندم و پنجاه تا تست زدم»
  «۲ ساعت فیزیو، ۳ ساعت آناتومی»          (جمع می‌شود)
  «از ۸ تا ۱۲:۳۰ خوندم»                    (بازه‌ی ساعت)
  «از صفحه ۱۰ تا ۳۰»   «تست نزدم»   «4h30»   «3 saat 40 test»
  «4.5 60 30 زیست»   (ترتیب: ساعت، تست، صفحه، بقیه = درس)

خط لوله: normalize → برچسب‌ها → بازه‌ها → نفی → مدت‌زمان → تست/صفحه → درس و توضیح.
هر چیزی که مصرف شود با «|» جایگزین می‌شود تا درس‌ها به هم نچسبند.
"""
import re

_DIG = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")

_ONES = {"یه": 1, "یک": 1, "دو": 2, "سه": 3, "چهار": 4, "چار": 4, "پنج": 5, "شش": 6, "شیش": 6,
         "هفت": 7, "هشت": 8, "نه": 9}
_TEENS = {"ده": 10, "یازده": 11, "دوازده": 12, "سیزده": 13, "چهارده": 14, "پانزده": 15, "پونزده": 15,
          "شانزده": 16, "شونزده": 16, "هفده": 17, "هیفده": 17, "هجده": 18, "هیجده": 18, "نوزده": 19}
_TENS = {"بیست": 20, "سی": 30, "چهل": 40, "پنجاه": 50, "شصت": 60, "هفتاد": 70, "هشتاد": 80, "نود": 90}
_HUNDREDS = {"صد": 100, "یکصد": 100, "دویست": 200, "سیصد": 300, "چهارصد": 400, "پانصد": 500, "پونصد": 500,
             "ششصد": 600, "هفتصد": 700, "هشتصد": 800, "نهصد": 900}
_NUMW = {**_ONES, **_TEENS, **_TENS, **_HUNDREDS}
_NW = "|".join(sorted(_NUMW, key=len, reverse=True))

_TEST = r"(?:تست(?:\s*(?:ی|ها|هام|هایی|هایم|زنی))?|سوال(?:\s*(?:ها|هام))?|سؤال)"
_PAGE = r"(?:صفحه(?:\s*(?:ای|ها|هام))?|صفحات|صفه|ص)"
_HOUR = r"(?:ساعت(?:\s*(?:ه|ها|ای))?)"
_MIN = r"(?:دقیقه(?:\s*(?:ای|ها))?|دقیقا(?=\s*(?:\||$))|مین)"
_E = r"(?![^\W\d_])"                                    # پایان کلمه
_B = r"(?<![^\W\d_])"                                   # شروع کلمه
N = r"(\d+(?:\.\d+)?)"
T = r"(\d{1,2}(?::\d{2})?)"                             # ساعتِ روز

# غلط‌های رایج، محاوره و فینگلیش
_ALIASES = [
    (r"ساعات|سعات|ساعتی|ساعتو(?=\s*(?:نیم|ربع))|سعت|ساغت", "ساعت"),
    (r"ساعتونیم", "ساعت و نیم"), (r"ساعتوربع", "ساعت و ربع"), (r"(?:یه|یک)ساعت", "1 ساعت"),
    (r"دیقه|دقه|دقیقع|دقیقیه", "دقیقه"),
    (r"تس|تسط|تیست|mcqs?|tests?|soal", "تست"),
    (r"صحفه|صفه|صغحه|pages?|safhe|safe", "صفحه"),
    (r"saat|sa'at|saet|hours?|hrs?|h", "ساعت"),
    (r"minutes?|mins?|daghighe|dqiqe|m", "دقیقه"),
    (r"nim", "نیم"),
    (r"نصف(?=\s*ساعت)|(?<=و )نصف", "نیم"), (r"تایم(?:\s*(?:مطالعه|درسی))?", "مطالعه"),
    (r"پومو(?:دورو|دوروی|دور)?|pomodoros?", "پومودورو"),
]
_ALIAS_RE = [(re.compile(r"(?<![^\W\d_])(?:%s)(?![^\W\d_])" % p, re.I), r) for p, r in _ALIASES]


def _words_to_num(t: str) -> str:
    """«صد و بیست و پنج» → 125. عدد حروفی فقط کنار واحد تبدیل می‌شود (تا «نه»ی منفی خراب نشود)."""
    seq = rf"{_B}(?:{_NW}){_E}(?:\s+و\s+(?:{_NW}){_E})*"

    def repl(m):
        words = re.split(r"\s+و\s+", m.group(0))
        vals = [_NUMW[w] for w in words]
        if any(a <= b or a < 20 for a, b in zip(vals, vals[1:])):   # «دو و سه» جمع نیست
            return m.group(0)
        before, after = m.string[:m.start()], m.string[m.end():]
        unit_after = re.match(rf"\s*(?:و\s*)?(?:(?:تا|عدد)\s*)?(?:{_HOUR}|{_MIN}|{_TEST}|{_PAGE}|ربع){_E}"
                              rf"|\s*(?:تا|عدد){_E}|\s*و\s*(?:نیم|ربع){_E}", after)
        unit_before = re.search(rf"(?:{_HOUR}|{_TEST}|{_PAGE}|مطالعه)\s*[:=]?\s*$", before)
        alone = not before.strip() and not after.strip()
        return str(sum(vals)) if (unit_after or unit_before or alone) else m.group(0)

    return re.sub(seq, repl, t)


def _one_typo(a: str, b: str) -> bool:
    """فقط یک حرف کم/زیاد/اشتباه، یا دو حرفِ کناری جابه‌جا."""
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    i = 0
    while i < min(len(a), len(b)) and a[i] == b[i]:
        i += 1
    if len(a) == len(b):
        return a[i+1:] == b[i+1:] or (a[i:i+2] == b[i:i+2][::-1] and a[i+2:] == b[i+2:])
    long, short = (a, b) if len(a) > len(b) else (b, a)
    return long[i+1:] == short[i:]


_REAL_WORDS = {"ساعد", "صفحه", "ساعت", "دقیقه", "دقیق"}      # کلمه‌ی درست را دست نزن (ساعد = آناتومی)


def _fix_typos(t: str) -> str:
    """غلط تایپیِ واحدها، فقط وقتی بلافاصله بعد از عدد آمده: «3 ساعن»، «40 تسا»."""
    def repl(m):
        w = m.group(2)
        if w not in _REAL_WORDS:
            for unit in ("ساعت", "دقیقه", "صفحه"):
                if len(w) >= 3 and _one_typo(w, unit):
                    return m.group(1) + unit
            if w in ("تسا", "تسن", "تستت", "تسست", "ستت", "تتس"):
                return m.group(1) + "تست"
        return m.group(0)
    return re.sub(r"(\d\s*(?:تا\s*)?)([^\W\d_]+)", repl, t)


def normalize(t: str) -> str:
    t = (t or "").translate(_DIG).replace("٫", ".").replace("٬", "")
    t = t.replace("ي", "ی").replace("ك", "ک").replace("\u200c", " ").replace("\u200f", "").replace("ـ", "")
    t = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", t)          # 1,500 → 1500
    t = re.sub(r"(?<=\d)[,،/](?=\d(?!\d))", ".", t)        # 4,5 و 4/5 → 4.5
    t = re.sub(r"(?<=\d)(?=[^\W\d_])|(?<=[^\W\d_])(?=\d)", " ", t)   # 4ساعت50تست
    for rx, rep in _ALIAS_RE:
        t = rx.sub(rep, t)
    t = _words_to_num(_fix_typos(t))
    t = _fix_typos(t)          # بعد از تبدیل عدد حروفی: «سه ساعن»
    t = re.sub(r"(?<![\d.] )(?<![\d.])(?<!و )(?<![^\W\d_])ساعت و (?=(?:نیم|ربع)(?![^\W\d_]))", "1 ساعت و ", t)   # «ساعت و نیم خوندم»
    return t


def _to_h(v: str) -> float:
    h, _, m = v.partition(":")
    return int(h) + (int(m) / 60 if m else 0)


class _Text:
    """متن در حال مصرف."""

    def __init__(self, s):
        self.s = s
        self.packs = []        # تست‌های بسته‌ای («3 تا 50 تایی»)

    def take(self, pattern, fn, flags=0):
        """هر تطبیق را به fn می‌دهد؛ اگر fn چیزی غیر از False برگرداند، آن تکه مصرف می‌شود."""
        def repl(m):
            return m.group(0) if fn(m) is False else " | "
        self.s = re.sub(pattern, repl, self.s, flags=flags)


def _durations(x: _Text, vague: list = None):
    """همه‌ی مدت‌زمان‌ها را بیرون می‌کشد؛ خروجی: لیست (ساعت, آیا «کلاً/مجموع» بوده)."""
    found = []

    def add(m, v):
        total = bool(m and re.search(r"(?:کلا|کلاً|مجموعا|مجموعاً|مجموع|جمعا|جمعاً|در کل)\s*\|?\s*$", m.string[:m.start()]))
        found.append((v, total))

    # بازه: «از 8 تا 12» / «ساعت 8:30 تا 11» (نه بازه‌ی تست/صفحه)
    def rng(m):
        a, b = _to_h(m.group(1)), _to_h(m.group(2))
        if a > 24 or b > 24:
            return False
        if b <= a:
            b += 12 if (a < 12 and b + 12 > a) else 24
        add(m, b - a)
    x.take(rf"(?:{_B}از\s+(?:ساعت\s*)?|{_B}ساعت\s+){T}\s*(?:صبح|ظهر|عصر|شب)?\s*(?:تا|الی)\s*(?:ساعت\s*)?{T}"
           rf"(?!\s*(?:{_TEST}|{_PAGE}|ساعت){_E})(?![\d.])", rng)
    x.take(rf"(?<![\d:])(\d{{1,2}}:\d{{2}})\s*(?:تا|الی|-)\s*(\d{{1,2}}:\d{{2}})(?![\d:])", rng)

    # «3 تا 4 ساعت» / «2-3 ساعت»: مقدار دقیق معلوم نیست؛ حدس نمی‌زنیم، از کاربر می‌پرسیم
    x.take(rf"{N}\s*(?:تا|الی|-|یا)\s*{N}\s*{_HOUR}{_E}",
           lambda m: vague.append(m.group(0)) if vague is not None else None)

    x.take(rf"{_B}(?:دو\s+3|سه\s+4|چهار\s+5|پنج\s+6)\s*{_HOUR}{_E}",
           lambda m: vague.append(m.group(0)) if vague is not None else None)

    def hm(m):
        # «صفحه 20 ساعت 3»: این 20 مالِ صفحه است، نه ساعت
        if (re.search(rf"(?:{_TEST}|{_PAGE})\s*[:=]?\s*$", m.string[:m.start()])
                and re.match(r"\s*[:=]?\s*\d", m.string[m.end():])):
            return False
        v = float(m.group(1))
        frac = m.group(2) or m.group(3)
        v += {"نیم": 0.5, "ربع": 0.25}.get(frac, 0)
        mins = m.group(4) or m.group(5) or m.group(6)
        v += float(mins) / 60 if mins else 0
        add(m, v)
    # «5 ساعت ربع کم» / «یه ربع کم 5 ساعت»
    less = lambda n, f: add(None, float(n) - {"ربع": 0.25, "نیم": 0.5}[f]) if float(n) >= 1 else False
    x.take(rf"(?<![\d.]){N}\s*{_HOUR}\s*(?:یه|1)?\s*(ربع|نیم)\s*کم{_E}", lambda m: less(m.group(1), m.group(2)))
    x.take(rf"(?:{_B}(?:یه|1)\s*)?{_B}(ربع|نیم)\s*(?:ساعت\s*)?کم(?:تر از)?\s*{N}\s*{_HOUR}{_E}",
           lambda m: less(m.group(2), m.group(1)))
    x.take(rf"{_B}3\s*ربع(?:\s*ساعت)?{_E}", lambda m: add(m, 0.75))
    x.take(rf"(?<![\d.:]){N}(?:\s*و\s*(نیم|ربع))?\s*{_HOUR}{_E}"          # 2 (و نیم) ساعت
           rf"(?:\s*(?:و\s*)?(نیم|ربع){_E})?"
           rf"(?:\s*(?:و\s*|and\s*)?{N}\s*{_MIN}{_E}"                      # و 30 دقیقه
           rf"|(?:\s*و\s*([1-5]?\d)|\s+([0-5]\d))(?![\d.:])(?!\s*(?:تا|عدد|{_TEST}|{_PAGE}){_E}))?", hm)
    x.take(rf"{_B}نیم\s*ساعت{_E}", lambda m: add(m, 0.5))
    x.take(rf"{_B}ربع\s*ساعت{_E}", lambda m: add(m, 0.25))
    x.take(rf"(?<![\d.:]){N}\s*{_MIN}{_E}", lambda m: add(m, float(m.group(1)) / 60))

    # برچسب قبل از عدد: «ساعت: 4:30»، «مطالعه 5»
    x.take(rf"(?:{_HOUR}(?:\s*مطالعه)?|{_B}مطالعه(?:\s*ام|م)?){_E}\s*[:=]?\s*(\d{{1,2}}:\d{{2}}|\d+(?:\.\d+)?)"
           rf"(?:\s*و\s*(نیم|ربع){_E})?(?![\d:])"
           rf"(?!\s*(?:تا\s*)?(?:{_TEST}|{_PAGE}){_E}(?!\s*[:=]?\s*\d))",        # «مطالعه 50 تست» ساعت نیست
           lambda m: add(m, _to_h(m.group(1)) if ":" in m.group(1)
                         else float(m.group(1)) + {"نیم": 0.5, "ربع": 0.25}.get(m.group(2), 0)))
    # 4:30 تنها
    x.take(r"(?<![\d:])(\d{1,2}):([0-5]\d)(?![\d:])", lambda m: add(m, int(m.group(1)) + int(m.group(2)) / 60))
    # «4 و نیم» بدون کلمه‌ی ساعت
    x.take(rf"(?<![\d.:]){N}\s*و\s*(نیم|ربع){_E}(?!\s*(?:{_TEST}|{_PAGE}){_E})",
           lambda m: add(m, float(m.group(1)) + {"نیم": 0.5, "ربع": 0.25}[m.group(2)]))
    return found


_TOK = re.compile(rf"(?P<num>(?<![\d.])\d+(?:\.\d+)?)|(?P<test>{_B}{_TEST}{_E})|(?P<page>{_B}{_PAGE}{_E})"
                  r"|(?P<sep>[|,،;؛\n+])|(?P<word>[^\s\d|,،;؛+:=\-]+)")
# کلماتی که می‌توانند بین عدد و واحد بیایند
_GLUE = {"تا", "عدد", "دونه", "تعداد", "تعدادش", "هم", "کلا", "حدود", "حدودا", "زدم", "زده", "خوندم", "شد", "بود", "از"}


def _counts(x: _Text):
    """جفت‌کردن عدد و واحدِ تست/صفحه (هم «50 تست» هم «تست 50»). خروجی: (tests, pages) به شکل لیست."""
    toks = [(m.lastgroup, m.group(0), m.span()) for m in _TOK.finditer(x.s)]
    used, res, spans = set(), {"test": [], "page": []}, []

    def neighbour(i, step):
        j, hops = i + step, 0
        while 0 <= j < len(toks) and hops < 3:
            kind, val, _ = toks[j]
            if kind == "num":
                return None if j in used else j
            if kind != "word" or val not in _GLUE:
                return None
            j, hops = j + step, hops + 1
        return None

    for i, (kind, _, span) in enumerate(toks):
        if kind not in res:
            continue
        j = neighbour(i, -1)
        if j is None:
            j = neighbour(i, 1)
        if j is None:
            continue
        used.add(j)
        res[kind].append(int(float(toks[j][1])))
        a, b = sorted((i, j))
        spans.append((toks[a][2][0], toks[b][2][1]))
    # «50 تا زدم» → تست
    for i, (kind, val, span) in enumerate(toks):
        if kind == "num" and i not in used and i + 2 < len(toks) and toks[i + 1][1] == "تا" and toks[i + 2][1] == "زدم":
            used.add(i)
            res["test"].append(int(float(val)))
            spans.append((span[0], toks[i + 2][2][1]))
    for a, b in sorted(spans, reverse=True):
        x.s = x.s[:a] + " | " + x.s[b:]
    return res["test"], res["page"]


def parse_hours(text: str):
    """متن ساعت را به عدد (ساعت اعشاری) تبدیل می‌کند؛ نشد None. (برای مرحله‌ی ساعت)"""
    t = normalize(text).strip()
    if not t:
        return None
    if re.fullmatch(N, t):
        return float(t)
    found = _durations(_Text(t))
    return _total(found)[0] if found else None


def parse_count(text: str):
    """عدد تست/صفحه در حالت مرحله‌ای: «50»، «50 تا»، «پنجاه تا تست»، «نزدم». نشد None."""
    t = normalize(text).strip()
    if re.fullmatch(r"(?:هیچی|هیچ|صفر|نزدم|نخوندم|ندارم)", t):
        return 0
    m = re.fullmatch(rf"(?:حدود(?:ا|اً)?\s*)?(\d+)\s*(?:تا|عدد)?\s*(?:{_TEST}|{_PAGE})?\s*(?:زدم|خوندم)?", t)
    return int(m.group(1)) if m else None


def _total(found):
    """(جمع, توضیحِ جمع یا None). اگر «کلاً X ساعت» آمده باشد همان ملاک است."""
    totals = [v for v, is_total in found if is_total]
    if totals:
        return totals[-1], None
    vals = [v for v, _ in found]
    note = " + ".join(f"{round(v, 2):g}" for v in vals) if len(vals) > 1 else None
    return sum(vals), note


def parse_report_text(text: str) -> dict:
    """
    خروجی: دیکشنری با کلیدهای study_hours / tests_count / pages_count / subjects / notes (فقط آنچه پیدا شد)
    و "_errors" (پیام‌های خطا) و "_info" (چیزهایی که جمع زده شده). اگر چیزی فهمیده نشود، دیکشنری خالی.
    """
    raw = text or ""
    out: dict = {}
    errors, info = [], []

    # توضیح و درس با برچسب (قبل از نرمال‌سازیِ عددها؛ تا متن کاربر دست‌نخورده بماند)
    m = re.search(r"(?:توضیح(?:ات)?|نکته|یادداشت|نوت)\s*[:：]\s*(.+)$", raw, re.S)
    if m:
        v = m.group(1).strip()
        if v and v != "-":
            out["notes"] = v[:1500]
        raw = raw[:m.start()]
    m = re.search(r"(?:درس(?:\s*|\u200c)?(?:ها)?|دروس|موضوع(?:ات)?)\s*[:：]\s*(.+)$", raw, re.S)
    if m:
        v = m.group(1).strip()
        if v and v != "-":
            out["subjects"] = _clean_subjects(v)
        raw = raw[:m.start()]

    t = normalize(raw).strip()
    if not t:
        return {}
    x = _Text(t)

    # نفی: «تست نزدم»، «بدون تست»، «صفحه نخوندم»، «امروز هیچی نخوندم»
    def zero(key):
        return lambda m: out.__setitem__(key, 0)
    x.take(rf"{_B}(?:بدون\s+{_TEST}|{_TEST}\s*(?:هم\s*)?(?:(?:اصلا|هیچی)\s*)?(?:نزدم|نداشتم|0(?![\d.]))){_E}",
           zero("tests_count"))
    x.take(rf"{_B}(?:بدون\s+{_PAGE}|{_PAGE}\s*(?:هم\s*)?(?:نخوندم|نداشتم)){_E}", zero("pages_count"))
    x.take(rf"{_B}(?:هیچی|اصلا|اصلاً)\s*(?:درس\s*)?(?:نخوندم|نخواندم|مطالعه نکردم|مطالعه نداشتم){_E}", zero("study_hours"))

    # بازه‌ی صفحه: «از صفحه 10 تا 30»
    ranged_pages = []
    def page_range(m):
        a, b = int(m.group(1)), int(m.group(2))
        if b < a:
            return False
        ranged_pages.append(b - a + 1)
    x.take(rf"(?:از\s+)?{_PAGE}\s*(\d+)\s*(?:تا|الی|-)\s*(?:{_PAGE}\s*)?(\d+)(?![\d.])", page_range)

    # «3 تا 50 تایی تست» = 150
    x.take(rf"(?<![\d.])(\d+)\s*تا\s*(\d+)\s*تایی\s*{_TEST}{_E}|{_TEST}\s*(\d+)\s*تا\s*(\d+)\s*تایی{_E}",
           lambda m: x.packs.append(int(m.group(1) or m.group(3)) * int(m.group(2) or m.group(4))))

    # پومودورو: هر کدام ۲۵ دقیقه، مگر خودش طولش را گفته باشد («4 پومودورو 50 دقیقه ای»)
    pomo = []

    def pomodoro(m):
        length = int(m.group(2) or 25)
        pomo.append((int(m.group(1)) * length / 60, f"{m.group(1)} پومودورو × {length} دقیقه"))
    x.take(rf"(?<![\d.])(\d+)\s*(?:تا\s*)?پومودورو(?:\s*ی?\s*(\d+)\s*{_MIN}(?:\s*ای)?)?{_E}", pomodoro)

    # «3 پارت 90 دقیقه‌ای» / «2 تا جلسه 2 ساعته»
    parts = []

    def session(m):
        count, length = int(m.group(1)), float(m.group(2))
        hours = count * length / (60 if m.group(3).startswith("دقیقه") else 1)
        parts.append((hours, f"{count} × {length:g} {'دقیقه' if m.group(3).startswith('دقیقه') else 'ساعت'}"))
    x.take(rf"(?<![\d.])(\d+)\s*(?:تا\s*)?(?:پارت|جلسه|سشن)(?:\s*ی)?\s*{N}\s*({_MIN}|{_HOUR}){_E}", session)

    vague = []
    found = _durations(x, vague)
    for hours, label in parts + pomo:
        found.append((hours, False))
        info.append(label)
    if vague and not found:
        errors.append("ساعت را به‌صورت بازه‌ی تقریبی نوشتی؛ مقدار دقیقش را بفرست (مثلاً 3.5).")
    if found:
        out["study_hours"], note = _total(found)
        if note:
            info.append(f"ساعت‌ها جمع شد: {note}")
    tests, pages = _counts(x)
    pages = ranged_pages + pages
    tests = x.packs + tests
    for key, label, vals in (("tests_count", "تست‌ها", tests), ("pages_count", "صفحه‌ها", pages)):
        if vals:
            out[key] = sum(vals)
            if len(vals) > 1:
                info.append(f"{label} جمع شد: " + " + ".join(map(str, vals)))

    # ترتیبی: «4.5 60 30 زیست» وقتی هیچ برچسب/واحدی نبود
    if not any(k in out for k in ("study_hours", "tests_count", "pages_count")) and not found:
        m = re.match(rf"\s*(?:امروز\s+)?{N}(?:[\s,،\-/|]+{N})?(?:[\s,،\-/|]+{N})?(?![\d.])", x.s)
        if m and not re.match(r"\s*\d", x.s[m.end():]):
            nums = [g for g in m.groups() if g is not None]
            for k, v in zip(("study_hours", "tests_count", "pages_count"), nums):
                out[k] = float(v) if k == "study_hours" else int(float(v))
            x.s = x.s[m.end():]

    subjects, notes = _split_leftover(x.s)
    if "subjects" not in out and subjects:
        out["subjects"] = subjects
    if notes and "notes" not in out:
        out["notes"] = notes

    # اعتبارسنجی
    if "study_hours" in out:
        out["study_hours"] = round(out["study_hours"], 2)
        if not (0 <= out["study_hours"] <= 24):
            errors.append("ساعت مطالعه باید بین ۰ تا ۲۴ باشد.")
            out.pop("study_hours")
    for k, label in (("tests_count", "تست"), ("pages_count", "صفحه")):
        if k in out and not (0 <= out[k] <= 100000):
            errors.append(f"تعداد {label} معتبر نیست.")
            out.pop(k)
    if not any(k in out for k in ("study_hours", "tests_count", "pages_count")) and not errors:
        return {}
    # عددی که جایی استفاده نشد را بی‌صدا دور نریز
    unused = re.findall(r"(?<![\d.])\d+(?:\.\d+)?", _NOTE_START.split(x.s)[0])
    if unused and not errors:
        errors.append("این عددها را نفهمیدم و حساب نکردم: " + "، ".join(unused[:5]))
    if info:
        out["_info"] = info
    if errors:
        out["_errors"] = errors
    return out


# کلمات پرکننده‌ی جمله که اسم درس نیستند
_STOP = set("""
امروز دیروز امشب دیشب صبح ظهر عصر شب بعدازظهر روز کل کلا کلاً مجموع مجموعا مجموعاً جمعا جمعاً در
من ما هم رو را از تا با به برای واسه و که یه یک این اون ای
ساعت ساعته دقیقه تست صفحه عدد دونه تعداد تعدادش مطالعه درس
اضافه قبلی خورده خورده‌ای ای خرده تایی پومودورو حدود حدودا حدوداً تقریبا تقریباً فقط دیگه دیگر بعد بعدش قبل بقیه نزدیک
خوندم خواندم خوندیم زدم زدیم کردم کردیم داشتم داشتیم شد شدم بود بوده است خوندن خواندن زدن کار مرور
سلام لطفا لطفاً ثبت کن کنید میکنم کنم گزارش بزن تقریب شده شده‌ست هست هستش کرده خونده زده
""".split())
_NOTE_START = re.compile(rf"(?:^|(?<=[\s|،,.]))(?:ولی|اما|چون|متاسفانه|متأسفانه|خداروشکر|خدا رو شکر|حالم|خسته)(?=[\s|،,.]|$)")


def _split_leftover(rest: str):
    """باقی‌مانده‌ی متن → (درس‌ها, توضیح)."""
    notes = ""
    m = _NOTE_START.search(rest)
    if m:
        notes = re.sub(r"\s*\|\s*", " ", rest[m.start():]).strip(" ،,.")
        rest = rest[:m.start()]
    parts, seen = [], set()
    for chunk in re.split(r"[|,،;؛\n+()\[\]!?؟]|\.(?!\d)|(?<!\S)و(?!\S)", rest):
        words = [w for w in (w.strip(" .:=-–—/*•\"'«»") for w in chunk.split())
                 if w and w not in _STOP and re.search(r"[^\W\d_]", w)]
        p = " ".join(words)
        if p and p not in seen:
            seen.add(p)
            parts.append(p)
    subjects = "، ".join(parts)
    return (subjects if len(subjects) <= 200 else ""), notes[:1500]


_ADD_RE = re.compile(r"اضافه\s*(?:کن|کنید|بشه|شود|شد)|(?:به|با) قبلی|هم اضافه|دیگه\s+(?:هم\s+)?(?:خوندم|زدم)|^\s*\+")


def wants_add(text: str) -> bool:
    """«۲ ساعت دیگه خوندم» / «+۲۰ تست»: یعنی به گزارشِ قبلی اضافه شود، نه جایگزین."""
    return bool(_ADD_RE.search((text or "").replace("\u200c", " ")))


def mentions_yesterday(text: str) -> bool:
    return bool(re.search(r"(?<![^\W\d_])(?:دیروز|دیشب|پریروز)(?![^\W\d_])", text or ""))


def add_to(current: dict, parsed: dict) -> dict:
    """مقادیر جدید را روی گزارش فعلی جمع می‌زند (خروجی: نسخه‌ی تازه‌ی parsed)."""
    out = dict(parsed)
    for k in ("study_hours", "tests_count", "pages_count"):
        if k in out:
            out[k] = round((current.get(k) or 0) + out[k], 2)
    for k, sep in (("subjects", "، "), ("notes", "\n")):
        old = str(current.get(k) or "")
        if old and k in out:
            new = out[k] if out[k] not in old.split(sep) else ""
            out[k] = sep.join(v for v in (old, new) if v)[:300 if k == "subjects" else 1500]
    return out


def _clean_subjects(v: str) -> str:
    v = re.sub(r"\s*\n\s*", "، ", v.strip())
    v = re.sub(r"^و\s+|\s+و$", "", v)
    v = re.sub(r"\s+و\s+", "، ", v)
    v = re.sub(r"[\s,،:;\-–—|/]+$", "", re.sub(r"^[\s,،:;\-–—|/]+", "", v))
    v = re.sub(r"\s*[,،]\s*", "، ", v)
    v = re.sub(r"\s{2,}", " ", v)
    return v[:300]
