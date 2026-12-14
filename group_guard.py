# -*- coding: utf-8 -*-
"""
جلوگیری سراسری از ظاهر شدن «کیبورد پایین صفحه» (ReplyKeyboard) ربات در گروه‌ها.

هر درخواستی که به تلگرام می‌رود از apihelper._make_request رد می‌شود؛ اگر مقصد گروه/سوپرگروه/کانال باشد
(chat_id منفی یا @username) و reply_markup از نوع ReplyKeyboardMarkup / ReplyKeyboardRemove باشد،
همان reply_markup حذف می‌شود و پیام بدون کیبورد ارسال می‌شود.
دکمه‌های شیشه‌ای (Inline) دست‌نخورده می‌مانند. در چت خصوصی هم هیچ تغییری ایجاد نمی‌شود.
"""
import json

_PATCHED = False


def _is_group_target(chat_id) -> bool:
    if chat_id is None:
        return False
    s = str(chat_id).strip()
    return s.startswith("-") or s.startswith("@")


def _strip(params):
    if not params or "reply_markup" not in params:
        return params
    if not _is_group_target(params.get("chat_id")):
        return params
    rm = params.get("reply_markup")
    try:
        data = json.loads(rm) if isinstance(rm, (str, bytes)) else rm
    except Exception:
        return params
    if isinstance(data, dict) and ("keyboard" in data or "remove_keyboard" in data):
        params = dict(params)
        params.pop("reply_markup", None)
    return params


def install():
    """یک بار فراخوانی شود (قبل یا بعد از ساخت ربات فرقی ندارد)."""
    global _PATCHED
    if _PATCHED:
        return
    from telebot import apihelper
    orig = apihelper._make_request

    def _make_request(token, method_name, method="get", params=None, files=None):
        return orig(token, method_name, method=method, params=_strip(params), files=files)

    apihelper._make_request = _make_request
    _PATCHED = True
