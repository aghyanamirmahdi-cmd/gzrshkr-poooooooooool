# -*- coding: utf-8 -*-
"""رهگیری مرسوله‌ی پست ایران.
پست API عمومی ندارد و سامانه‌اش کد امنیتی می‌خواهد؛ پس لینک سامانه با کد ازپیش‌پرشده ساخته می‌شود."""
import re

_EN = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
# ۱۳، ۱۴ یا ۲۴ رقم، یا بارکد بین‌المللی مثل RR123456789IR
_POST = re.compile(r"(\d{13,14}|\d{24}|[A-Z]{2}\d{9}[A-Z]{2})")


def clean(code):
    """کد پستی بدون فاصله و خط تیره؛ کد پیک‌های دیگر دست‌نخورده می‌ماند."""
    text = str(code or "").strip().translate(_EN)
    compact = re.sub(r"[\s\-]", "", text).upper()
    return compact if _POST.fullmatch(compact) else text[:60]


def url(code):
    code = clean(code)
    return f"https://tracking.post.ir/?id={code}" if _POST.fullmatch(code) else ""
