# -*- coding: utf-8 -*-
"""
گزارش عملکرد کاربر (بخش «آمار من»)

- analyze(...)            : تحلیل کامل همه‌ی گزارش‌های ثبت‌شده‌ی یک کاربر
- summary_html(...)       : خلاصه‌ی کوتاه برای نمایش داخل چت تلگرام
- build_pdf_report(...)   : ساخت PDF کامل و طراحی‌شده (جدول همه‌ی گزارش‌ها + نمودارها + نقاط قوت/ضعف)

این ماژول مستقل است (به bot_core وابسته نیست) تا import دایره‌ای پیش نیاید.
کتابخانه‌های سنگین (matplotlib / reportlab) فقط هنگام ساخت PDF بارگذاری می‌شوند.
"""

import io
import os
import re
import threading
from collections import Counter, defaultdict
from datetime import date, timedelta
from typing import Any, Callable, Dict, List, Optional, Tuple

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FONT_REGULAR = os.path.join(BASE_DIR, "assets", "fonts", "Vazirmatn-Regular.ttf")
FONT_BOLD = os.path.join(BASE_DIR, "assets", "fonts", "Vazirmatn-Bold.ttf")

# =========================
# ابزارهای متن فارسی
# =========================
_FA_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")
WEEKDAYS_FA = ["شنبه", "یکشنبه", "دوشنبه", "سه‌شنبه", "چهارشنبه", "پنجشنبه", "جمعه"]
JALALI_MONTHS = [
    "فروردین", "اردیبهشت", "خرداد", "تیر", "مرداد", "شهریور",
    "مهر", "آبان", "آذر", "دی", "بهمن", "اسفند",
]


def fa(x: Any) -> str:
    """تبدیل ارقام به فارسی."""
    return str(x).translate(_FA_DIGITS)


def fnum(x: Any, nd: int = 1) -> str:
    """عدد با حداکثر یک رقم اعشار، با ارقام فارسی."""
    try:
        f = float(x)
    except Exception:
        return fa(x)
    if abs(f - round(f)) < 1e-9:
        return fa(int(round(f)))
    return fa(f"{f:.{nd}f}").replace(".", "٫")


def pct(a: float, b: float) -> int:
    return int(round(100.0 * a / b)) if b else 0


def persian_weekday_index(d: date) -> int:
    """شنبه=0 ... جمعه=6"""
    return (d.weekday() + 2) % 7


def _norm_fa(s: str) -> str:
    return (s or "").replace("ي", "ی").replace("ك", "ک").strip()


def split_subjects(s: str) -> List[str]:
    s = _norm_fa(s)
    if not s:
        return []
    parts = re.split(r"[،,;؛/\\|\n]+|\s[-–—]\s|\s+و\s+", s)
    out = []
    for p in parts:
        p = p.strip(" .-–—_*")
        if not p or p in {"ندارم", "هیچ", "هیچی", "ندارد"} or len(p) > 40:
            continue
        out.append(p)
    return out


# =========================
# تحلیل
# =========================
def _jparts(jalali_fn: Callable[[date], str], d: date) -> Tuple[int, int, int]:
    try:
        y, m, dd = jalali_fn(d).split("-")
        return int(y), int(m), int(dd)
    except Exception:
        return d.year, d.month, d.day


def jdate_str(jalali_fn: Callable[[date], str], d: date) -> str:
    y, m, dd = _jparts(jalali_fn, d)
    return fa(f"{y}/{m:02d}/{dd:02d}")


def jdate_long(jalali_fn: Callable[[date], str], d: date) -> str:
    y, m, dd = _jparts(jalali_fn, d)
    name = JALALI_MONTHS[m - 1] if 1 <= m <= 12 else str(m)
    return f"{fa(dd)} {name} {fa(y)}"


def analyze(rows: List[Dict[str, Any]], today_d: date, jalali_fn: Callable[[date], str]) -> Optional[Dict[str, Any]]:
    """rows: لیست دیکشنری با کلیدهای report_date, study_hours, tests_count, pages_count, subjects, notes"""
    by_day: Dict[date, Dict[str, Any]] = {}
    for r in rows:
        try:
            d = date.fromisoformat(str(r["report_date"]))
        except Exception:
            continue
        if d > today_d:      # گزارش‌های روزهای آینده (ثبت زودهنگام) در تحلیل نمی‌آیند
            continue
        by_day[d] = {
            "date": d,
            "hours": float(r.get("study_hours") or 0),
            "tests": int(r.get("tests_count") or 0),
            "pages": int(r.get("pages_count") or 0),
            "subjects": str(r.get("subjects") or ""),
            "notes": str(r.get("notes") or ""),
        }
    if not by_day:
        return None

    days_sorted = sorted(by_day)
    first, last = days_sorted[0], days_sorted[-1]
    # آخرین روزی که «غیبتش» حساب می‌شود: امروز اگر گزارش دارد، وگرنه دیروز (امروز هنوز فرصت دارد)
    end_eff = today_d if today_d in by_day else today_d - timedelta(days=1)
    if end_eff < last:
        end_eff = last
    span = (end_eff - first).days + 1

    all_days = [first + timedelta(days=i) for i in range(span)]
    reported = [d for d in all_days if d in by_day]
    missed = [d for d in all_days if d not in by_day]

    total_hours = sum(v["hours"] for v in by_day.values())
    total_tests = sum(v["tests"] for v in by_day.values())
    total_pages = sum(v["pages"] for v in by_day.values())
    n_rep = len(reported)
    avg_hours = total_hours / n_rep if n_rep else 0.0

    # استریک‌ها
    best_streak, cur = 0, 0
    prev = None
    for d in days_sorted:
        cur = cur + 1 if (prev and (d - prev).days == 1) else 1
        best_streak = max(best_streak, cur)
        prev = d
    cur_streak = 0
    dd = today_d if today_d in by_day else today_d - timedelta(days=1)
    while dd in by_day:
        cur_streak += 1
        dd -= timedelta(days=1)

    # کم‌کاری
    thr = max(1.0, 0.5 * avg_hours)
    low_days = sorted([by_day[d] for d in reported if by_day[d]["hours"] < thr], key=lambda x: x["hours"])
    good_days = [d for d in reported if by_day[d]["hours"] >= thr]

    # طولانی‌ترین وقفه + بازه‌های غیبت
    gaps: List[Tuple[date, date, int]] = []
    if missed:
        s = prev_m = missed[0]
        for d in missed[1:]:
            if (d - prev_m).days == 1:
                prev_m = d
                continue
            gaps.append((s, prev_m, (prev_m - s).days + 1))
            s = prev_m = d
        gaps.append((s, prev_m, (prev_m - s).days + 1))
    longest_gap = max(gaps, key=lambda g: g[2]) if gaps else None

    best_day = max(by_day.values(), key=lambda v: (v["hours"], v["tests"] + v["pages"]))
    best_tests_day = max(by_day.values(), key=lambda v: v["tests"])
    best_pages_day = max(by_day.values(), key=lambda v: v["pages"])

    # میانگین هر روز هفته (روزهای بدون گزارش = ۰)
    wk_sum = [0.0] * 7
    wk_cnt = [0] * 7
    for d in all_days:
        i = persian_weekday_index(d)
        wk_cnt[i] += 1
        wk_sum[i] += by_day[d]["hours"] if d in by_day else 0.0
    weekday_avg = [(wk_sum[i] / wk_cnt[i]) if wk_cnt[i] else 0.0 for i in range(7)]
    wk_valid = [i for i in range(7) if wk_cnt[i] >= 1]

    # ماهانه (شمسی)
    monthly: Dict[Tuple[int, int], Dict[str, float]] = defaultdict(lambda: {"hours": 0.0, "tests": 0, "pages": 0, "days": 0})
    for d, v in by_day.items():
        y, m, _ = _jparts(jalali_fn, d)
        mm = monthly[(y, m)]
        mm["hours"] += v["hours"]
        mm["tests"] += v["tests"]
        mm["pages"] += v["pages"]
        mm["days"] += 1
    monthly_list = [(k, monthly[k]) for k in sorted(monthly)]
    best_month = max(monthly_list, key=lambda kv: kv[1]["hours"]) if monthly_list else None

    # درس‌ها (ساعت هر روز بین درس‌های همان روز تقسیم می‌شود)
    subj_hours: Dict[str, float] = defaultdict(float)
    subj_days: Counter = Counter()
    for v in by_day.values():
        subs = split_subjects(v["subjects"])
        for sname in subs:
            subj_hours[sname] += v["hours"] / len(subs)
            subj_days[sname] += 1
    subjects_sorted = sorted(subj_hours.items(), key=lambda kv: (-kv[1], -subj_days[kv[0]]))

    # روند اخیر
    trend = None
    if span >= 28:
        last14 = [by_day[d]["hours"] if d in by_day else 0.0 for d in all_days[-14:]]
        prev14 = [by_day[d]["hours"] if d in by_day else 0.0 for d in all_days[-28:-14]]
        a, b = sum(last14) / 14.0, sum(prev14) / 14.0
        trend = {"recent": a, "previous": b}

    days_since_last = (today_d - last).days

    return {
        "by_day": by_day, "first": first, "last": last, "end_eff": end_eff, "span": span, "today": today_d,
        "reported": reported, "missed": missed, "n_rep": n_rep,
        "total_hours": total_hours, "total_tests": total_tests, "total_pages": total_pages,
        "avg_hours": avg_hours, "avg_per_span": total_hours / span if span else 0.0,
        "consistency": pct(n_rep, span),
        "best_streak": best_streak, "cur_streak": cur_streak,
        "thr": thr, "low_days": low_days, "good_days": good_days,
        "gaps": gaps, "longest_gap": longest_gap,
        "best_day": best_day, "best_tests_day": best_tests_day, "best_pages_day": best_pages_day,
        "weekday_avg": weekday_avg, "wk_valid": wk_valid,
        "monthly": monthly_list, "best_month": best_month,
        "subjects": subjects_sorted, "subj_days": subj_days,
        "trend": trend, "days_since_last": days_since_last,
        "jalali_fn": jalali_fn,
    }


def verdict(a: Dict[str, Any]) -> Tuple[str, str]:
    """(عنوان وضعیت، رنگ hex)"""
    c = a["consistency"]
    if c >= 85:
        return "عالی", "#16A34A"
    if c >= 65:
        return "خوب", "#0EA5A4"
    if c >= 40:
        return "متوسط", "#F59E0B"
    return "نیازمند تلاش بیشتر", "#DC2626"


def strengths(a: Dict[str, Any]) -> List[str]:
    jf = a["jalali_fn"]
    out: List[str] = []
    out.append(
        f"مجموع کارکرد ثبت‌شده: {fnum(a['total_hours'])} ساعت مطالعه، "
        f"{fa(a['total_tests'])} تست و {fa(a['total_pages'])} صفحه در {fa(a['n_rep'])} روز فعال."
    )
    if a["consistency"] >= 60:
        out.append(f"ثبات خوب: در {fa(a['consistency'])}٪ روزهای بازه گزارش ثبت کرده‌اید.")
    if a["best_streak"] >= 3:
        out.append(f"بهترین استریک شما {fa(a['best_streak'])} روز پشت‌سرهم بوده است.")
    bd = a["best_day"]
    if bd["hours"] > 0:
        out.append(f"رکورد مطالعه‌ی یک‌روزه: {fnum(bd['hours'])} ساعت در {jdate_long(jf, bd['date'])}.")
    bt = a["best_tests_day"]
    if bt["tests"] > 0:
        out.append(f"بیشترین تست در یک روز: {fa(bt['tests'])} تست ({jdate_long(jf, bt['date'])}).")
    bp = a["best_pages_day"]
    if bp["pages"] > 0:
        out.append(f"بیشترین مطالعه‌ی صفحه در یک روز: {fa(bp['pages'])} صفحه ({jdate_long(jf, bp['date'])}).")
    if a["best_month"] and len(a["monthly"]) > 1:
        (y, m), v = a["best_month"]
        out.append(f"پرکارترین ماه: {JALALI_MONTHS[m - 1]} {fa(y)} با {fnum(v['hours'])} ساعت.")
    if a["subjects"]:
        out.append(f"بیشترین زمان را به «{a['subjects'][0][0]}» اختصاص داده‌اید ({fnum(a['subjects'][0][1])} ساعت).")
    valid = a["wk_valid"]
    if len(valid) >= 5 and a["span"] >= 14:
        bi = max(valid, key=lambda i: a["weekday_avg"][i])
        if a["weekday_avg"][bi] > 0:
            out.append(f"قوی‌ترین روز هفته‌ی شما {WEEKDAYS_FA[bi]} است (میانگین {fnum(a['weekday_avg'][bi])} ساعت).")
    big = [d for d in a["reported"] if a["by_day"][d]["hours"] >= 6]
    if big:
        out.append(f"{fa(len(big))} روز با شش ساعت مطالعه یا بیشتر داشته‌اید.")
    t = a["trend"]
    if t and t["previous"] > 0 and t["recent"] >= t["previous"] * 1.1:
        out.append("روند دو هفته‌ی اخیر نسبت به دو هفته‌ی قبل صعودی بوده است.")
    if a["cur_streak"] >= 2:
        out.append(f"هم‌اکنون {fa(a['cur_streak'])} روز است که پیوسته گزارش می‌دهید.")
    return out


def weaknesses(a: Dict[str, Any]) -> List[str]:
    jf = a["jalali_fn"]
    out: List[str] = []
    if a["missed"]:
        out.append(f"{fa(len(a['missed']))} روز از بازه ({fa(100 - a['consistency'])}٪) بدون گزارش مانده است.")
    lg = a["longest_gap"]
    if lg and lg[2] >= 2:
        out.append(
            f"طولانی‌ترین وقفه: {fa(lg[2])} روز، از {jdate_long(jf, lg[0])} تا {jdate_long(jf, lg[1])}."
        )
    if a["low_days"]:
        out.append(
            f"{fa(len(a['low_days']))} روز مطالعه‌ی کم داشته‌اید (کمتر از {fnum(a['thr'])} ساعت؛ نصف میانگین خودتان)."
        )
    valid = a["wk_valid"]
    if len(valid) >= 5 and a["span"] >= 14:
        wi = min(valid, key=lambda i: a["weekday_avg"][i])
        out.append(f"ضعیف‌ترین روز هفته‌ی شما {WEEKDAYS_FA[wi]} است (میانگین {fnum(a['weekday_avg'][wi])} ساعت).")
    t = a["trend"]
    if t and t["previous"] > 0 and t["recent"] <= t["previous"] * 0.85:
        out.append("روند دو هفته‌ی اخیر نسبت به دو هفته‌ی قبل نزولی بوده است.")
    if a["days_since_last"] >= 2:
        out.append(f"آخرین گزارش شما {fa(a['days_since_last'])} روز پیش ثبت شده است.")
    return out


# =========================
# خلاصه‌ی متنی داخل چت (HTML تلگرام)
# =========================
def summary_html(a: Optional[Dict[str, Any]]) -> str:
    if not a:
        return "📈 <b>خلاصه‌ی کل عملکرد</b>\n\nهنوز گزارشی ثبت نکرده‌اید؛ با «📚 ثبت/ویرایش گزارش» شروع کنید."
    jf = a["jalali_fn"]
    title, _ = verdict(a)
    bd = a["best_day"]
    lines = [
        "📈 <b>خلاصه‌ی کل عملکرد شما</b>",
        f"🗓 از {jdate_long(jf, a['first'])} تا امروز ({fa(a['span'])} روز)",
        f"🏷 وضعیت کلی: <b>{title}</b>",
        "",
        f"✅ در <b>{fa(a['n_rep'])}</b> روز از {fa(a['span'])} روز گزارش ثبت کرده‌اید ({fa(a['consistency'])}٪)",
        f"📚 مجموع: <b>{fnum(a['total_hours'])}</b> ساعت | میانگین هر روز فعال: <b>{fnum(a['avg_hours'])}</b> ساعت",
        f"📝 <b>{fa(a['total_tests'])}</b> تست | 📖 <b>{fa(a['total_pages'])}</b> صفحه",
        f"🏅 بهترین استریک: <b>{fa(a['best_streak'])}</b> روز | استریک فعلی: <b>{fa(a['cur_streak'])}</b> روز",
        f"🌟 رکورد یک روز: <b>{fnum(bd['hours'])}</b> ساعت ({jdate_str(jf, bd['date'])})",
    ]
    st, wk = strengths(a), weaknesses(a)
    # st[0] مجموع کارکرد است و بالا آمده؛ نقطه‌ی قوت شاخص را از بقیه برمی‌داریم
    if len(st) > 1:
        lines += ["", "💪 <b>نقطه‌ی قوت:</b> " + st[1]]
    if wk:
        lines += ["⚠️ <b>نقطه‌ی ضعف:</b> " + wk[0]]
    return "\n".join(lines)


# =========================
# ساخت PDF
# =========================
_font_lock = threading.Lock()
_fonts_ready = False

# پالت رنگ
C_NAVY = "#1E2A5A"
C_INDIGO = "#4F46E5"
C_TEAL = "#0EA5A4"
C_GREEN = "#16A34A"
C_AMBER = "#F59E0B"
C_RED = "#DC2626"
C_TEXT = "#1F2937"
C_MUTED = "#6B7280"
C_LIGHT = "#F3F4F8"
C_BORDER = "#E5E7EB"


def _ensure_fonts():
    global _fonts_ready
    with _font_lock:
        if _fonts_ready:
            return
        if not (os.path.exists(FONT_REGULAR) and os.path.exists(FONT_BOLD)):
            raise RuntimeError("فونت فارسی در assets/fonts پیدا نشد (Vazirmatn-Regular.ttf / Vazirmatn-Bold.ttf).")
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        from matplotlib import font_manager

        pdfmetrics.registerFont(TTFont("Vz", FONT_REGULAR))
        pdfmetrics.registerFont(TTFont("Vz-B", FONT_BOLD))
        font_manager.fontManager.addfont(FONT_REGULAR)
        font_manager.fontManager.addfont(FONT_BOLD)
        _fonts_ready = True


_reshaper = None


def rtl(s: str) -> str:
    """شکل‌دهی حروف عربی/فارسی + ترتیب بصری راست‌به‌چپ."""
    global _reshaper
    import arabic_reshaper
    from bidi.algorithm import get_display

    if _reshaper is None:
        _reshaper = arabic_reshaper.ArabicReshaper(configuration={"delete_harakat": True, "support_ligatures": True})
    return get_display(_reshaper.reshape(s))


# ---------- نمودارها ----------
def _mpl_native_rtl() -> bool:
    """matplotlib از نسخه‌ی ۳٫۱۱ متن راست‌به‌چپ را خودش شکل می‌دهد؛ در این حالت نباید bidi دستی اعمال شود."""
    try:
        import matplotlib

        v = tuple(int(x) for x in matplotlib.__version__.split(".")[:2])
        return v >= (3, 11)
    except Exception:
        return False


def mt(s: str) -> str:
    """متن مناسب matplotlib (بسته به نسخه)."""
    return s if _mpl_native_rtl() else rtl(s)


def _fig(w_in: float, h_in: float):
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_agg import FigureCanvasAgg

    fig = Figure(figsize=(w_in, h_in), dpi=200, facecolor="white")
    FigureCanvasAgg(fig)
    return fig


def _style_ax(ax):
    for sp in ("top", "right"):
        ax.spines[sp].set_visible(False)
    for sp in ("left", "bottom"):
        ax.spines[sp].set_color("#D1D5DB")
    ax.tick_params(colors=C_MUTED, labelsize=7.5, length=2)
    ax.grid(axis="y", color="#EEF0F4", linewidth=0.8)
    ax.set_axisbelow(True)


def _fa_formatter():
    from matplotlib.ticker import FuncFormatter

    return FuncFormatter(lambda v, _p: fnum(v))


def _png(fig) -> bytes:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", bbox_inches="tight", pad_inches=0.08, facecolor="white")
    return buf.getvalue()


def chart_daily(a) -> bytes:
    jf = a["jalali_fn"]
    n = min(30, a["span"])
    days = [a["end_eff"] - timedelta(days=i) for i in range(n - 1, -1, -1)]
    vals, cols = [], []
    for d in days:
        v = a["by_day"].get(d)
        if v is None:
            vals.append(0.0)
            cols.append("#D1D5DB")
        elif v["hours"] < a["thr"]:
            vals.append(v["hours"])
            cols.append(C_RED)
        elif v["hours"] >= a["avg_hours"]:
            vals.append(v["hours"])
            cols.append(C_GREEN)
        else:
            vals.append(v["hours"])
            cols.append(C_AMBER)
    fig = _fig(7.2, 2.35)
    ax = fig.add_subplot(111)
    _style_ax(ax)
    ax.set_xlim(-0.8, n - 0.2)
    ax.bar(range(n), vals, color=cols, width=0.72, zorder=3)
    # روزهای بدون گزارش: نشانه‌ی کوچک روی محور
    for i, d in enumerate(days):
        if d not in a["by_day"]:
            ax.plot([i], [0], marker="x", color="#9CA3AF", markersize=3.5, zorder=4, clip_on=False)
    ax.axhline(a["avg_hours"], color=C_INDIGO, linestyle="--", linewidth=1.1, zorder=4)
    step = max(1, n // 10)
    idx = list(range(0, n, step))
    ax.set_xticks(idx)
    ax.set_xticklabels([jdate_str(jf, days[i])[5:] for i in idx], fontfamily="Vazirmatn")
    ax.yaxis.set_major_formatter(_fa_formatter())
    ax.set_ylabel(mt("ساعت"), color=C_MUTED, fontsize=8, fontfamily="Vazirmatn")
    # راهنما
    from matplotlib.patches import Patch

    from matplotlib.lines import Line2D

    handles = [
        Line2D([0], [0], color=C_INDIGO, linestyle="--", linewidth=1.2, label=mt(f"میانگین: {fnum(a['avg_hours'])} ساعت")),
        Patch(color=C_GREEN, label=mt("بالاتر از میانگین")),
        Patch(color=C_AMBER, label=mt("زیر میانگین")),
        Patch(color=C_RED, label=mt("کم‌کاری")),
        Patch(color="#D1D5DB", label=mt("بدون گزارش")),
    ]
    ax.legend(handles=handles, loc="upper center", bbox_to_anchor=(0.5, 1.2), ncol=5, frameon=False,
              fontsize=7.5, prop={"family": "Vazirmatn", "size": 7.5})
    return _png(fig)


def chart_weekday(a) -> bytes:
    vals = a["weekday_avg"]
    valid = a["wk_valid"]
    best = max(valid, key=lambda i: vals[i]) if valid else 0
    worst = min(valid, key=lambda i: vals[i]) if valid else 0
    cols = []
    for i in range(7):
        cols.append(C_TEAL if i == best else (C_RED if (i == worst and best != worst) else "#A5B4FC"))
    fig = _fig(3.9, 2.6)
    ax = fig.add_subplot(111)
    _style_ax(ax)
    bars = ax.bar(range(7), vals, color=cols, width=0.68, zorder=3)
    for i, b in enumerate(bars):
        ax.text(b.get_x() + b.get_width() / 2, b.get_height(), fnum(vals[i]), ha="center", va="bottom",
                fontsize=7, color=C_TEXT, fontfamily="Vazirmatn")
    ax.set_xticks(range(7))
    ax.set_xticklabels([mt(w) for w in WEEKDAYS_FA], fontsize=6.3, fontfamily="Vazirmatn", rotation=0)
    ax.yaxis.set_major_formatter(_fa_formatter())
    ax.invert_xaxis()  # شنبه سمت راست
    return _png(fig)


def chart_status(a) -> bytes:
    good, low, miss = len(a["good_days"]), len(a["low_days"]), len(a["missed"])
    parts = [(good, C_GREEN, "روز خوب"), (low, C_AMBER, "کم‌کاری"), (miss, "#CBD5E1", "بدون گزارش")]
    parts = [p for p in parts if p[0] > 0]
    fig = _fig(3.2, 2.6)
    ax = fig.add_subplot(111)
    ax.pie([p[0] for p in parts], colors=[p[1] for p in parts], startangle=90, counterclock=False,
           wedgeprops=dict(width=0.38, edgecolor="white", linewidth=2))
    ax.text(0, 0.07, fa(a["consistency"]) + "٪", ha="center", va="center", fontsize=17, fontweight="bold",
            color=C_NAVY, fontfamily="Vazirmatn")
    ax.text(0, -0.2, mt("ثبات گزارش‌دهی"), ha="center", va="center", fontsize=7.5, color=C_MUTED,
            fontfamily="Vazirmatn")
    from matplotlib.patches import Patch

    ax.legend(handles=[Patch(color=p[1], label=mt(f"{p[2]}: {fa(p[0])}")) for p in parts],
              loc="upper center", bbox_to_anchor=(0.5, 0.02), ncol=3, frameon=False, fontsize=7,
              prop={"family": "Vazirmatn", "size": 7}, handlelength=1, columnspacing=1)
    ax.set_aspect("equal")
    return _png(fig)


def chart_monthly(a) -> Optional[bytes]:
    data = a["monthly"][-12:]
    if len(data) < 1:
        return None
    labels = [mt(f"{JALALI_MONTHS[m - 1]} {fa(str(y)[-2:])}") for (y, m), _ in data]
    hours = [v["hours"] for _, v in data]
    fig = _fig(7.2, 2.5)
    ax = fig.add_subplot(111)
    _style_ax(ax)
    n = len(data)
    bars = ax.bar(range(n), hours, color=C_INDIGO, width=0.55 if n > 2 else 0.35, zorder=3)
    top = max(max(hours), 1.0) if hours else 1.0
    for i, b in enumerate(bars):
        ax.text(b.get_x() + b.get_width() / 2, b.get_height() + top * 0.02,
                fnum(hours[i]), ha="center", va="bottom", fontsize=7.5, color=C_TEXT, fontfamily="Vazirmatn")
        ax.text(b.get_x() + b.get_width() / 2, top * 0.03, mt(f"{fa(data[i][1]['days'])} روز"), ha="center",
                va="bottom", fontsize=6.5, color="white", fontfamily="Vazirmatn")
    ax.set_xticks(range(n))
    ax.set_xticklabels(labels, fontsize=7.5, fontfamily="Vazirmatn")
    ax.set_ylim(0, top * 1.18)
    ax.yaxis.set_major_formatter(_fa_formatter())
    ax.set_ylabel(mt("ساعت"), color=C_MUTED, fontsize=8, fontfamily="Vazirmatn")
    return _png(fig)


def chart_subjects(a) -> Optional[bytes]:
    subs = a["subjects"]
    if not subs:
        return None
    top = subs[:8]
    rest = sum(h for _, h in subs[8:])
    if rest > 0:
        top = top + [("سایر", rest)]
    names = [mt(n) for n, _ in top][::-1]
    vals = [h for _, h in top][::-1]
    palette = ["#4F46E5", "#0EA5A4", "#F59E0B", "#EC4899", "#16A34A", "#8B5CF6", "#06B6D4", "#EF4444", "#94A3B8"]
    cols = palette[: len(top)][::-1]
    fig = _fig(7.2, max(1.8, 0.36 * len(top) + 0.6))
    ax = fig.add_subplot(111)
    _style_ax(ax)
    ax.grid(axis="x", color="#EEF0F4", linewidth=0.8)
    ax.grid(axis="y", visible=False)
    bars = ax.barh(range(len(top)), vals, color=cols, height=0.62, zorder=3)
    mx = max(max(vals), 1.0) if vals else 1.0
    for i, b in enumerate(bars):
        ax.text(b.get_width() + mx * 0.012, b.get_y() + b.get_height() / 2, fnum(vals[i]) + " " + mt("ساعت"),
                va="center", ha="left", fontsize=7.5, color=C_TEXT, fontfamily="Vazirmatn")
    ax.set_yticks(range(len(top)))
    ax.set_yticklabels(names, fontsize=8, fontfamily="Vazirmatn")
    ax.set_xlim(0, mx * 1.22)
    ax.xaxis.set_major_formatter(_fa_formatter())
    return _png(fig)


def chart_exam_trend(ex) -> Optional[bytes]:
    scores = [r["score"] for r in ex["recent"]]
    if len(scores) < 2:
        return None
    n = len(scores)
    fig = _fig(7.2, 2.1)
    ax = fig.add_subplot(111)
    _style_ax(ax)
    ax.plot(range(n), scores, color=C_INDIGO, linewidth=2, marker="o", markersize=4.5, zorder=3)
    for i, v in enumerate(scores):
        ax.annotate(fnum(v, 0), (i, v), textcoords="offset points", xytext=(0, 6), ha="center",
                    fontsize=7, color=C_TEXT, fontfamily="Vazirmatn")
    ax.set_xlim(-0.5, n - 0.5)
    ax.set_ylim(0, 112)
    ax.set_yticks([0, 25, 50, 75, 100])
    ax.set_xticks(range(n))
    ax.set_xticklabels([fa(i + 1) for i in range(n)], fontfamily="Vazirmatn")
    ax.yaxis.set_major_formatter(_fa_formatter())
    return _png(fig)


def _chapter_label(c) -> str:
    from exam_center.catalog import chapter_label

    return chapter_label(c["chapter_no"])


def chart_exam_chapters(ex) -> Optional[bytes]:
    data = ex["chapters"]
    if not data:
        return None
    if len(data) > 12:       # جا محدود است: ضعیف‌ترین‌ها نشان داده می‌شوند
        data = sorted(sorted(data, key=lambda c: (c["pct"], -c["answered"]))[:12], key=lambda c: c["chapter_no"])
    data = data[::-1]
    cols = [C_GREEN if c["pct"] >= 80 else (C_AMBER if c["pct"] >= 60 else C_RED) for c in data]
    cols = [col if c["answered"] >= 5 else "#CBD5E1" for col, c in zip(cols, data)]
    fig = _fig(7.2, max(1.4, 0.3 * len(data) + 0.5))
    ax = fig.add_subplot(111)
    _style_ax(ax)
    ax.grid(axis="y", visible=False)
    ax.grid(axis="x", color="#EEF0F4", linewidth=0.8)
    ax.barh(range(len(data)), [c["pct"] for c in data], color=cols, height=0.6, zorder=3)
    for i, c in enumerate(data):
        ax.text(c["pct"] + 1.5, i, mt(f"{fa(c['pct'])}٪ ({fa(c['correct'])} از {fa(c['answered'])})"),
                va="center", ha="left", fontsize=7, color=C_TEXT, fontfamily="Vazirmatn")
    ax.set_yticks(range(len(data)))
    ax.set_yticklabels([mt(_chapter_label(c)) for c in data], fontsize=7.5, fontfamily="Vazirmatn")
    ax.set_xlim(0, 128)
    ax.set_xticks([0, 25, 50, 75, 100])
    ax.xaxis.set_major_formatter(_fa_formatter())
    return _png(fig)


# ---------- رسم PDF ----------
class _Doc:
    W, H = 595.27, 841.89
    M = 34  # حاشیه

    def __init__(self, path: str, title: str, total_pages: Optional[int] = None):
        from reportlab.pdfgen import canvas
        from reportlab.lib.colors import HexColor

        self.hex = HexColor
        self.c = canvas.Canvas(path, pagesize=(self.W, self.H))
        self.c.setTitle(title)
        self.c.setAuthor("Study Report Bot")
        self.page = 1
        self.total = total_pages
        self.title = title
        self.y = self.H - self.M
        self.right = self.W - self.M
        self.left = self.M
        self.cw = self.W - 2 * self.M

    # --- متن ---
    def sw(self, s: str, font="Vz", size=10) -> float:
        from reportlab.pdfbase import pdfmetrics

        return pdfmetrics.stringWidth(rtl(s), font, size)

    def text(self, x, y, s, font="Vz", size=10, color=C_TEXT, align="right"):
        c = self.c
        c.setFont(font, size)
        c.setFillColor(self.hex(color))
        v = rtl(s)
        if align == "right":
            c.drawRightString(x, y, v)
        elif align == "center":
            c.drawCentredString(x, y, v)
        else:
            c.drawString(x, y, v)

    def wrap(self, s: str, width: float, font="Vz", size=10, max_lines: Optional[int] = None) -> List[str]:
        words = s.replace("\n", " \n ").split(" ")
        lines: List[str] = []
        cur = ""
        for w in words:
            if w == "\n":
                lines.append(cur)
                cur = ""
                continue
            if not w:
                continue
            cand = (cur + " " + w).strip()
            if cur and self.sw(cand, font, size) > width:
                lines.append(cur)
                cur = w
            else:
                cur = cand
            # کلمه‌ی خیلی بلند
            while self.sw(cur, font, size) > width and len(cur) > 1:
                k = len(cur)
                while k > 1 and self.sw(cur[:k], font, size) > width:
                    k -= 1
                lines.append(cur[:k])
                cur = cur[k:]
        if cur:
            lines.append(cur)
        if max_lines and len(lines) > max_lines:
            lines = lines[:max_lines]
            lines[-1] = lines[-1].rstrip() + " …"
        return lines or [""]

    def para(self, s, x_right, y, width, font="Vz", size=10, color=C_TEXT, leading=None, max_lines=None) -> float:
        leading = leading or size * 1.75
        for ln in self.wrap(s, width, font, size, max_lines):
            self.text(x_right, y, ln, font, size, color)
            y -= leading
        return y

    # --- شکل‌ها ---
    def rect(self, x, y, w, h, fill=None, stroke=None, r=0, lw=0.8):
        c = self.c
        if fill:
            c.setFillColor(self.hex(fill))
        if stroke:
            c.setStrokeColor(self.hex(stroke))
            c.setLineWidth(lw)
        if r:
            c.roundRect(x, y, w, h, r, stroke=1 if stroke else 0, fill=1 if fill else 0)
        else:
            c.rect(x, y, w, h, stroke=1 if stroke else 0, fill=1 if fill else 0)

    def gradient_band(self, x, y, w, h, c1, c2, steps=48):
        r1, g1, b1 = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
        r2, g2, b2 = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
        sw_ = w / steps
        for i in range(steps):
            t = i / (steps - 1)
            col = "#%02X%02X%02X" % (int(r1 + (r2 - r1) * t), int(g1 + (g2 - g1) * t), int(b1 + (b2 - b1) * t))
            self.rect(x + i * sw_, y, sw_ + 0.6, h, fill=col)

    def image(self, png: bytes, x, y_top, max_w, max_h=None) -> float:
        """تصویر را در عرض max_w می‌گذارد و ارتفاع واقعی را برمی‌گرداند."""
        from reportlab.lib.utils import ImageReader

        ir = ImageReader(io.BytesIO(png))
        iw, ih = ir.getSize()
        w = max_w
        h = w * ih / iw
        if max_h and h > max_h:
            h = max_h
            w = h * iw / ih
        self.c.drawImage(ir, x + (max_w - w) / 2, y_top - h, width=w, height=h, mask="auto")
        return h

    # --- صفحه ---
    def footer(self):
        c = self.c
        c.setStrokeColor(self.hex(C_BORDER))
        c.setLineWidth(0.6)
        c.line(self.left, 30, self.right, 30)
        tot = fa(self.total) if self.total else "؟"
        self.text(self.left, 18, f"صفحه {fa(self.page)} از {tot}", "Vz", 8, C_MUTED, "left")
        self.text(self.right, 18, self.title, "Vz", 8, C_MUTED, "right")

    def mini_header(self):
        self.gradient_band(0, self.H - 30, self.W, 30, C_NAVY, C_INDIGO)
        self.text(self.right, self.H - 20, "گزارش عملکرد مطالعاتی", "Vz-B", 10.5, "#FFFFFF")
        self.y = self.H - 30 - 26

    def new_page(self):
        self.footer()
        self.c.showPage()
        self.page += 1
        self.mini_header()

    def ensure(self, h: float):
        if self.y - h < 44:
            self.new_page()

    def section(self, title: str, color: str = C_INDIGO):
        self.ensure(46)
        self.rect(self.right - 5, self.y - 4, 5, 20, fill=color)
        self.text(self.right - 14, self.y, title, "Vz-B", 13, C_NAVY)
        self.y -= 28

    def finish(self) -> int:
        self.footer()
        self.c.save()
        return self.page


def _kpi_card(d: _Doc, x_right, y_top, w, h, value: str, label: str, color: str, sub: Optional[str] = None):
    d.rect(x_right - w, y_top - h, w, h, fill="#FFFFFF", stroke=C_BORDER, r=9)
    d.rect(x_right - 5, y_top - h + 9, 5, h - 18, fill=color)
    d.text(x_right - 18, y_top - 31, value, "Vz-B", 20, color)
    d.text(x_right - 18, y_top - 49, label, "Vz", 9, C_MUTED)
    if sub:
        d.text(x_right - w + 10, y_top - 49, sub, "Vz", 7.5, C_MUTED, "left")


def _page1_header(d: _Doc, user_name: str, group_name: str, a, jf, gen_date: date):
    H, W = d.H, d.W
    band_h = 134
    d.gradient_band(0, H - band_h, W, band_h, C_NAVY, "#4338CA")
    # دایره‌های تزئینی
    c = d.c
    c.saveState()
    c.setFillColor(d.hex("#FFFFFF"))
    c.setFillAlpha(0.07)
    c.circle(70, H - 30, 95, stroke=0, fill=1)
    c.circle(W - 40, H - 150, 70, stroke=0, fill=1)
    c.circle(210, H - 160, 40, stroke=0, fill=1)
    c.restoreState()
    d.text(d.right, H - 48, "گزارش عملکرد مطالعاتی", "Vz-B", 25, "#FFFFFF")
    d.text(d.right, H - 71, "تحلیل کامل فعالیت‌های ثبت‌شده در ربات", "Vz", 11, "#C7D2FE")
    # نام کاربر
    d.text(d.right, H - 101, user_name, "Vz-B", 15, "#FFFFFF")
    sub = []
    if group_name:
        sub.append(f"گروه: {group_name}")
    sub.append(f"تاریخ تهیه: {jdate_long(jf, gen_date)}")
    d.text(d.right, H - 120, "  |  ".join(sub), "Vz", 9.5, "#C7D2FE")
    # نشان وضعیت
    title, col = verdict(a)
    bw = max(110, d.sw(f"وضعیت: {title}", "Vz-B", 11) + 28)
    d.rect(d.left, H - 104, bw, 28, fill=col, r=14)
    d.text(d.left + bw / 2, H - 94, f"وضعیت: {title}", "Vz-B", 11, "#FFFFFF", "center")
    d.y = H - band_h - 22


def _overview_text(a, jf) -> str:
    return (
        f"بازه‌ی گزارش از {jdate_long(jf, a['first'])} تا {jdate_long(jf, a['end_eff'])} ({fa(a['span'])} روز) است. "
        f"در این مدت در {fa(a['n_rep'])} روز گزارش ثبت شده ({fa(a['consistency'])}٪ بازه) و "
        f"در مجموع {fnum(a['total_hours'])} ساعت مطالعه، {fa(a['total_tests'])} تست و {fa(a['total_pages'])} صفحه "
        f"به ثبت رسیده است. میانگین مطالعه در روزهای فعال {fnum(a['avg_hours'])} ساعت است."
    )


def _exam_bullets(ex) -> List[Tuple[str, str]]:
    """جمله‌های تحلیلی (متن، نوع: good / bad / info)."""
    out: List[Tuple[str, str]] = []
    if ex["strong"]:
        names = "، ".join(f"{_chapter_label(c)} ({fa(c['pct'])}٪)" for c in ex["strong"][:3])
        out.append((f"فصل‌های مسلط: {names}.", "good"))
    if ex["weak"]:
        names = "، ".join(f"{_chapter_label(c)} ({fa(c['pct'])}٪)" for c in ex["weak"][:3])
        out.append((f"فصل‌های نیازمند مرور: {names}.", "bad"))
    for t in ex["weak_topics"][:3]:
        out.append((f"مبحث ضعیف: {t['topic']} از {_chapter_label(t)}؛ "
                    f"{fa(t['correct'])} پاسخ درست از {fa(t['answered'])}.", "bad"))
    tr = ex["trend"]
    if tr:
        diff = tr["recent"] - tr["previous"]
        head = f"میانگین {fa(tr['size'])} آزمون اخیر {fa(tr['recent'])}٪ و {fa(tr['size'])} آزمون قبل از آن {fa(tr['previous'])}٪ است"
        if diff >= 5:
            out.append((head + "؛ روند صعودی.", "good"))
        elif diff <= -5:
            out.append((head + "؛ روند نزولی.", "bad"))
        else:
            out.append((head + "؛ تقریباً ثابت.", "info"))
    if ex["blank_pct"] is not None and ex["blank_pct"] >= 20:
        out.append((f"{fa(ex['blank_pct'])}٪ سؤال‌های آزمون بی‌پاسخ مانده است.", "bad"))
    if not out:
        out.append(("برای تشخیص نقاط قوت و ضعف، حداقل پنج سؤال از یک فصل پاسخ دهید.", "info"))
    return out


def _render_exam(d: "_Doc", ex, charts, jf):
    d.ensure(190)
    d.section("عملکرد در مرکز آزمون", C_INDIGO)
    dash = "—"
    kpis = [
        (fa(ex["exams"]), "آزمون نمره‌دار", C_INDIGO, f"تمرین: {fa(ex['practices'])}" if ex["practices"] else None),
        (fnum(ex["avg_score"]) + "٪" if ex["avg_score"] is not None else dash, "میانگین نمره", C_TEAL, None),
        (fnum(ex["best_score"]) + "٪" if ex["best_score"] is not None else dash, "بهترین نمره", C_GREEN, None),
        (fa(ex["answered"]), "سؤال پاسخ‌داده", C_AMBER, None),
        (fa(ex["accuracy"]) + "٪" if ex["accuracy"] is not None else dash, "درصد پاسخ درست", "#EC4899", None),
        (fa(ex["sec_per_question"]) if ex["sec_per_question"] is not None else dash, "ثانیه برای هر سؤال", C_NAVY, None),
    ]
    gap, ch = 10, 58
    cw = (d.cw - 2 * gap) / 3
    top = d.y + 12
    for i, (val, lab, col, sub) in enumerate(kpis):
        row, colx = divmod(i, 3)
        _kpi_card(d, d.right - colx * (cw + gap), top - row * (ch + gap), cw, ch, val, lab, col, sub)
    d.y = top - (2 * ch + gap) - 24

    for text, kind in _exam_bullets(ex):
        col, bg = {"good": (C_GREEN, "#ECFDF5"), "bad": (C_RED, "#FEF2F2"), "info": (C_MUTED, C_LIGHT)}[kind]
        lines = d.wrap(text, d.cw - 40, "Vz", 10)
        need = len(lines) * 17 + 10
        d.ensure(need)
        d.rect(d.left, d.y - need + 14, d.cw, need, fill=bg, r=7)
        d.rect(d.right - 4, d.y - need + 14, 4, need, fill=col)
        for k, ln in enumerate(lines):
            d.text(d.right - 14, d.y - 17 * k, ln, "Vz", 10, C_TEXT)
        d.y -= need + 5
    d.y -= 12

    def chart(key, title, max_h, note):
        png = charts.get(key)
        if not png:
            return
        d.ensure(max_h + 56)
        d.section(title, C_INDIGO)
        h = d.image(png, d.left, d.y + 8, d.cw, max_h)
        d.y -= h + 6
        d.text(d.right, d.y, note, "Vz", 8, C_MUTED)
        d.y -= 26

    chart("exam_trend", "روند نمره‌ی آزمون‌ها", 140, "از قدیم (۱) به جدید؛ حداکثر ۱۵ آزمون اخیر، بر حسب درصد.")
    chart("exam_chapters", "درصد پاسخ درست در هر فصل", 250,
          "خاکستری: کمتر از پنج پاسخ. اگر بیش از ۱۲ فصل باشد، ضعیف‌ترین‌ها آمده‌اند.")

    if ex.get("units"):
        d.ensure(100)
        d.section("عملکرد به تفکیک بخش‌های هر درس", C_INDIGO)
        cols = _fit(d, [("بخش", 230, "r"), ("پاسخ‌داده", 60, "c"), ("درست", 50, "c"), ("درصد", 50, "c")])
        _simple_table_header(d, cols)
        for i, u in enumerate(ex["units"]):
            if d.y < 66:
                d.new_page()
                _simple_table_header(d, cols)
            _simple_table_row(d, cols, [f"{u['course']}: {u['title']}", fa(u["answered"]), fa(u["correct"]),
                                        fa(u["pct"]) + "٪"], i)
        d.y -= 14

    if ex["difficulty"]:
        d.ensure(100)
        d.section("عملکرد بر اساس سطح دشواری", C_TEAL)
        cols = _fit(d, [("سطح", 120, "r"), ("پاسخ‌داده", 80, "c"), ("درست", 80, "c"), ("درصد", 80, "c")])
        _simple_table_header(d, cols)
        names = {1: "آسان", 2: "متوسط", 3: "سخت"}
        for i, r in enumerate(ex["difficulty"]):
            _simple_table_row(d, cols, [names.get(r["level"], fa(r["level"])), fa(r["answered"]),
                                        fa(r["correct"]), fa(r["pct"]) + "٪"], i)
        d.y -= 14

    if ex["recent"]:
        d.ensure(100)
        d.section("آخرین آزمون‌ها", C_NAVY)
        cols = _fit(d, [("تاریخ", 62, "c"), ("آزمون", 220, "r"), ("درست", 34, "c"), ("غلط", 34, "c"),
                        ("نزده", 34, "c"), ("نمره", 46, "c")])
        _simple_table_header(d, cols)
        for i, r in enumerate(ex["recent"][::-1]):
            if d.y < 66:
                d.new_page()
                _simple_table_header(d, cols)
            title = r["title"] + (" (نمره‌ی منفی)" if r["negative"] else "")
            title = d.wrap(title, cols[1][1] - 10, "Vz", 9, max_lines=1)[0]
            _simple_table_row(d, cols, [jdate_str(jf, date.fromisoformat(r["date"])), title, fa(r["correct"]),
                                        fa(r["wrong"]), fa(r["blank"]), fnum(r["score"]) + "٪"], i)
        d.y -= 14


def _exam_only_header(d: "_Doc", user_name: str, group_name: str, jf, gen_date: date):
    """سرصفحه برای کاربری که آزمون داده ولی هنوز گزارش مطالعه ثبت نکرده."""
    H = d.H
    d.gradient_band(0, H - 134, d.W, 134, C_NAVY, "#4338CA")
    d.text(d.right, H - 48, "گزارش عملکرد مطالعاتی", "Vz-B", 25, "#FFFFFF")
    d.text(d.right, H - 71, "تحلیل آزمون‌ها؛ هنوز گزارش مطالعه‌ای ثبت نشده است", "Vz", 11, "#C7D2FE")
    d.text(d.right, H - 101, user_name, "Vz-B", 15, "#FFFFFF")
    sub = [f"گروه: {group_name}"] if group_name else []
    sub.append(f"تاریخ تهیه: {jdate_long(jf, gen_date)}")
    d.text(d.right, H - 120, "  |  ".join(sub), "Vz", 9.5, "#C7D2FE")
    d.y = H - 134 - 34


def _render(path: str, user: Dict[str, Any], a, charts: Dict[str, Optional[bytes]], test_rows, quiz, jf,
            gen_date: date, total_pages: Optional[int], exam: Optional[Dict[str, Any]] = None) -> int:
    user_name = user.get("name") or "کاربر"
    d = _Doc(path, f"گزارش عملکرد {user_name}", total_pages)

    if not a:
        _exam_only_header(d, user_name, user.get("group") or "", jf, gen_date)
        _render_exam(d, exam, charts, jf)
        _render_extras(d, test_rows, quiz)
        return d.finish()

    # ---------- صفحه‌ی ۱ ----------
    _page1_header(d, user_name, user.get("group") or "", a, jf, gen_date)

    # کارت‌های شاخص (۳×۲)
    gap = 10
    cw = (d.cw - 2 * gap) / 3
    ch = 58
    kpis = [
        (fnum(a["total_hours"]), "مجموع ساعت مطالعه", C_INDIGO, None),
        (fnum(a["avg_hours"]), "میانگین ساعت در روز فعال", C_TEAL, None),
        (fa(a["total_tests"]), "مجموع تست", C_AMBER, None),
        (fa(a["total_pages"]), "مجموع صفحه", "#EC4899", None),
        (fa(a["n_rep"]), "روز فعال", C_GREEN, f"از {fa(a['span'])}"),
        (fa(a["best_streak"]), "بهترین استریک (روز)", C_RED, f"فعلی: {fa(a['cur_streak'])}"),
    ]
    for i, (val, lab, col, sub) in enumerate(kpis):
        row, colx = divmod(i, 3)
        xr = d.right - colx * (cw + gap)
        yt = d.y - row * (ch + gap)
        _kpi_card(d, xr, yt, cw, ch, val, lab, col, sub)
    d.y -= 2 * ch + gap + 22

    # ارزیابی کلی
    d.section("ارزیابی کلی")
    lines = d.wrap(_overview_text(a, jf), d.cw - 28, "Vz", 10)
    box_h = len(lines) * 18 + 18
    d.rect(d.left, d.y - box_h + 12, d.cw, box_h, fill=C_LIGHT, r=9)
    yy = d.y - 6
    for ln in lines:
        d.text(d.right - 14, yy, ln, "Vz", 10, C_TEXT)
        yy -= 18
    d.y -= box_h + 14

    # نمودار روزانه
    d.section("مطالعه‌ی روزانه در ۳۰ روز اخیر")
    h = d.image(charts["daily"], d.left, d.y + 8, d.cw, 148)
    d.y -= h + 22

    # ---------- تحلیل‌ها ----------
    d.ensure(190)
    d.section("الگوی هفتگی و وضعیت روزها", C_TEAL)
    half = (d.cw - 12) / 2
    y_top = d.y + 6
    h1 = d.image(charts["weekday"], d.right - half, y_top, half, 135)
    d.text(d.right - half / 2, y_top - h1 - 12, "میانگین ساعت مطالعه در هر روز هفته", "Vz", 8.5, C_MUTED, "center")
    h2 = d.image(charts["status"], d.left, y_top, half, 135)
    d.text(d.left + half / 2, y_top - h2 - 12, "نسبت روزهای خوب، کم‌کاری و بدون گزارش", "Vz", 8.5, C_MUTED, "center")
    d.y -= max(h1, h2) + 34

    if charts.get("monthly"):
        d.ensure(210)
        d.section("مجموع ساعت مطالعه در هر ماه", C_INDIGO)
        h = d.image(charts["monthly"], d.left, d.y + 6, d.cw, 170)
        d.y -= h + 22

    if charts.get("subjects"):
        sh_est = 150
        d.ensure(sh_est + 30)
        d.section("سهم هر درس از زمان مطالعه", "#EC4899")
        h = d.image(charts["subjects"], d.left, d.y + 6, d.cw, 230)
        d.y -= h + 10
        d.text(d.right, d.y, "ساعت هر روز بین درس‌های همان روز به‌طور مساوی تقسیم شده است.", "Vz", 8, C_MUTED)
        d.y -= 24

    # ---------- نقاط قوت ----------
    def bullets(items: List[str], color: str, bg: str):
        for it in items:
            lines_ = d.wrap(it, d.cw - 40, "Vz", 10)
            need = len(lines_) * 17 + 10
            d.ensure(need)
            d.rect(d.left, d.y - need + 14, d.cw, need, fill=bg, r=7)
            d.rect(d.right - 4, d.y - need + 14, 4, need, fill=color)
            yy_ = d.y
            for k, ln in enumerate(lines_):
                d.text(d.right - 14, yy_, ln, "Vz", 10, C_TEXT)
                yy_ -= 17
            d.y -= need + 5

    st = strengths(a)
    d.ensure(80)
    d.section("نقاط قوت و دستاوردها", C_GREEN)
    bullets(st, C_GREEN, "#ECFDF5")
    d.y -= 8

    wk = weaknesses(a)
    d.ensure(80)
    d.section("نقاط ضعف و کم‌کاری‌ها", C_RED)
    if wk:
        bullets(wk, C_RED, "#FEF2F2")
    else:
        bullets(["مورد قابل‌توجهی برای کم‌کاری ثبت نشده است. عالی ادامه دهید!"], C_GREEN, "#ECFDF5")
    d.y -= 8

    # بازه‌های بدون گزارش
    if a["gaps"]:
        d.ensure(70)
        d.section("روزهای بدون گزارش", "#9CA3AF")
        gaps = sorted(a["gaps"], key=lambda g: g[0])
        shown = gaps[:40]
        # چیپ‌ها
        x_cursor = d.right
        row_h = 24
        d.ensure(row_h + 6)
        for g_start, g_end, n_ in shown:
            label = jdate_str(jf, g_start) if n_ == 1 else f"{jdate_str(jf, g_start)} تا {jdate_str(jf, g_end)}"
            label += f"  ({fa(n_)} روز)" if n_ > 1 else ""
            w = d.sw(label, "Vz", 8.5) + 18
            if x_cursor - w < d.left:
                x_cursor = d.right
                d.y -= row_h
                d.ensure(row_h + 6)
            fill = "#FEE2E2" if n_ >= 3 else "#F3F4F6"
            d.rect(x_cursor - w, d.y - 7, w, 18, fill=fill, r=9)
            d.text(x_cursor - w / 2, d.y - 1, label, "Vz", 8.5, "#991B1B" if n_ >= 3 else C_TEXT, "center")
            x_cursor -= w + 6
        d.y -= row_h + 4
        if len(gaps) > len(shown):
            d.text(d.right, d.y, f"و {fa(len(gaps) - len(shown))} بازه‌ی دیگر…", "Vz", 8.5, C_MUTED)
            d.y -= 18
        d.y -= 6

    # روزهای مطالعه‌ی کم
    if a["low_days"]:
        d.ensure(90)
        d.section(f"روزهای مطالعه‌ی کم (کمتر از {fnum(a['thr'])} ساعت)", C_AMBER)
        cols = _fit(d, [("تاریخ", 90, "r"), ("روز هفته", 70, "r"), ("ساعت", 50, "c"), ("تست", 45, "c"), ("صفحه", 45, "c")])
        _simple_table_header(d, cols)
        for i, v in enumerate(a["low_days"][:15]):
            vals = [jdate_str(jf, v["date"]), WEEKDAYS_FA[persian_weekday_index(v["date"])],
                    fnum(v["hours"]), fa(v["tests"]), fa(v["pages"])]
            _simple_table_row(d, cols, vals, i)
        if len(a["low_days"]) > 15:
            d.text(d.right, d.y - 4, f"و {fa(len(a['low_days']) - 15)} روز دیگر (در جدول کامل پایین‌تر موجود است)", "Vz", 8.5, C_MUTED)
            d.y -= 20
        d.y -= 10

    _render_extras(d, test_rows, quiz)
    if exam:
        _render_exam(d, exam, charts, jf)

    # ---------- جدول کامل ----------
    d.ensure(120)
    d.section("جدول کامل گزارش‌های ثبت‌شده (به ترتیب تاریخ)", C_NAVY)
    cols = [("ردیف", 26, "c"), ("تاریخ", 58, "c"), ("روز", 46, "c"), ("ساعت", 34, "c"),
            ("تست", 30, "c"), ("صفحه", 32, "c"), ("درس‌ها", 118, "r"), ("توضیحات", 0, "r")]
    used = sum(c_[1] for c_ in cols)
    cols[-1] = ("توضیحات", d.cw - used, "r")

    def header_row():
        _simple_table_header(d, cols)

    header_row()
    for i, day in enumerate(sorted(a["by_day"])):
        v = a["by_day"][day]
        subj_lines = d.wrap(v["subjects"] or "—", cols[6][1] - 10, "Vz", 8.5, max_lines=4)
        note_lines = d.wrap(v["notes"] or "—", cols[7][1] - 10, "Vz", 8.5, max_lines=8)
        nl = max(len(subj_lines), len(note_lines), 1)
        row_h = nl * 12.5 + 9
        if d.y - row_h < 44:
            d.new_page()
            header_row()
        # ردیف
        if i % 2 == 0:
            d.rect(d.left, d.y - row_h + 12, d.cw, row_h, fill="#F8F9FC")
        low = v["hours"] < a["thr"]
        xr = d.right
        cells = [fa(i + 1), jdate_str(jf, day), WEEKDAYS_FA[persian_weekday_index(day)],
                 fnum(v["hours"]), fa(v["tests"]), fa(v["pages"])]
        for (name, w, al), val in zip(cols[:6], cells):
            color = C_RED if (name == "ساعت" and low) else C_TEXT
            font = "Vz-B" if name == "ساعت" else "Vz"
            d.text(xr - w / 2, d.y - 1, val, font, 8.5, color, "center")
            xr -= w
        # درس‌ها
        yy_ = d.y - 1
        for ln in subj_lines:
            d.text(xr - 5, yy_, ln, "Vz", 8.5, C_TEXT)
            yy_ -= 12.5
        xr -= cols[6][1]
        yy_ = d.y - 1
        for ln in note_lines:
            d.text(xr - 5, yy_, ln, "Vz", 8.5, C_MUTED)
            yy_ -= 12.5
        d.y -= row_h
    d.c.setStrokeColor(d.hex(C_BORDER))
    d.c.line(d.left, d.y + 12, d.right, d.y + 12)
    d.y -= 16
    d.text(d.right, d.y, "ساعت‌های قرمز، روزهای مطالعه‌ی کم هستند.", "Vz", 8, C_MUTED)

    return d.finish()


def _render_extras(d: _Doc, test_rows, quiz):
    # ---------- رکورد تست / کوییز ----------
    if test_rows:
        d.ensure(100)
        d.section("رکوردهای تست به تفکیک درس", C_AMBER)
        cols = _fit(d, [("درس", 200, "r"), ("مجموع تست", 90, "c"), ("تعداد ثبت", 80, "c")])
        _simple_table_header(d, cols)
        for i, tr in enumerate(test_rows[:25]):
            _simple_table_row(d, cols, [tr["subject"] or "عمومی", fa(tr["total"]), fa(tr["records"])], i)
        d.y -= 12
    if quiz and quiz.get("total", 0) > 0:
        d.ensure(70)
        d.section("عملکرد در کوییزها", C_TEAL)
        acc = pct(quiz["correct"], quiz["total"])
        txt = (f"در مجموع {fa(quiz['total'])} سؤال کوییز پاسخ داده‌اید؛ {fa(quiz['correct'])} پاسخ درست و "
               f"{fa(quiz['wrong'])} پاسخ نادرست (دقت {fa(acc)}٪).")
        d.rect(d.left, d.y - 30, d.cw, 40, fill=C_LIGHT, r=9)
        d.text(d.right - 14, d.y - 14, txt, "Vz", 10, C_TEXT)
        d.y -= 56


def _fit(d: _Doc, cols):
    """عرض ستون‌ها را به عرض کامل صفحه می‌رساند."""
    tot = sum(c_[1] for c_ in cols)
    k = d.cw / tot if tot else 1
    return [(n_, w_ * k, a_) for n_, w_, a_ in cols]


def _simple_table_header(d: _Doc, cols):
    d.rect(d.left, d.y - 8, d.cw, 24, fill=C_NAVY, r=5)
    xr = d.right
    for name, w, al in cols:
        if al == "c":
            d.text(xr - w / 2, d.y - 1, name, "Vz-B", 8.5, "#FFFFFF", "center")
        else:
            d.text(xr - 5, d.y - 1, name, "Vz-B", 8.5, "#FFFFFF")
        xr -= w
    d.y -= 24


def _simple_table_row(d: _Doc, cols, vals, i):
    d.ensure(22)
    if i % 2 == 0:
        d.rect(d.left, d.y - 8, d.cw, 20, fill="#F8F9FC")
    xr = d.right
    for (name, w, al), val in zip(cols, vals):
        if al == "c":
            d.text(xr - w / 2, d.y - 1, val, "Vz", 9, C_TEXT, "center")
        else:
            d.text(xr - 5, d.y - 1, val, "Vz", 9, C_TEXT)
        xr -= w
    d.y -= 20


def build_pdf_report(
    out_path: str,
    user: Dict[str, Any],
    rows: List[Dict[str, Any]],
    test_rows: List[Dict[str, Any]],
    quiz: Optional[Dict[str, int]],
    today_d: date,
    jalali_fn: Callable[[date], str],
    exam: Optional[Dict[str, Any]] = None,
) -> str:
    """
    user: {"name": str, "group": str}
    rows: گزارش‌های کاربر (کلیدهای ستون جدول reports)
    test_rows: [{"subject","total","records"}]
    quiz: {"total","correct","wrong"} یا None
    exam: خروجی exam_center.analytics.analyze_exams یا None
    """
    a = analyze(rows, today_d, jalali_fn)
    if not a and not exam:
        raise ValueError("no reports")
    _ensure_fonts()
    charts: Dict[str, Optional[bytes]] = {}
    if a:
        charts.update({
            "daily": chart_daily(a),
            "weekday": chart_weekday(a),
            "status": chart_status(a),
            "monthly": chart_monthly(a),
            "subjects": chart_subjects(a),
        })
    if exam:
        charts["exam_trend"] = chart_exam_trend(exam)
        charts["exam_chapters"] = chart_exam_chapters(exam)
    # پاس اول برای شمارش صفحه‌ها، پاس دوم برای چاپ «صفحه X از N»
    tmp = out_path + ".tmp"
    try:
        n = _render(tmp, user, a, charts, test_rows, quiz, jalali_fn, today_d, None, exam)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    _render(out_path, user, a, charts, test_rows, quiz, jalali_fn, today_d, n, exam)
    return out_path
