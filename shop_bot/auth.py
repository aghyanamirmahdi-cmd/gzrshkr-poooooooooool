# -*- coding: utf-8 -*-
"""Telegram Mini App initData verification (HMAC-SHA256)."""

import hashlib
import hmac
import json
import time
from urllib.parse import parse_qsl


class AuthError(Exception):
    pass


def validate_init_data(init_data, bot_token, max_age=86400, now=None):
    if not init_data or len(init_data) > 4096:
        raise AuthError("اطلاعات ورود مینی‌اپ خالی یا بیش‌ازحد بزرگ است")
    try:
        pairs = parse_qsl(init_data, keep_blank_values=True, strict_parsing=True)
    except ValueError:
        raise AuthError("اطلاعات ورود مینی‌اپ قابل‌خواندن نیست")
    data = {}
    for key, value in pairs:
        if key in data:
            raise AuthError("کلید تکراری در اطلاعات ورود")
        data[key] = value
    received = data.pop("hash", "")
    if len(received) != 64:
        raise AuthError("امضای ورود وجود ندارد")
    check = "\n".join(f"{k}={data[k]}" for k in sorted(data))
    secret = hmac.new(b"WebAppData", bot_token.encode("utf-8"), hashlib.sha256).digest()
    expected = hmac.new(secret, check.encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, received):
        raise AuthError("امضای اطلاعات ورود معتبر نیست")
    try:
        auth_date = int(data.get("auth_date", "0"))
        user = json.loads(data.get("user", ""))
        user_id = int(user["id"])
    except (ValueError, KeyError, TypeError):
        raise AuthError("اطلاعات کاربر معتبر نیست")
    current = time.time() if now is None else now
    if auth_date <= 0 or current - auth_date > max_age or auth_date - current > 300:
        raise AuthError("نشست منقضی شده است؛ مینی‌اپ را دوباره باز کن")
    if user_id <= 0:
        raise AuthError("شناسه‌ی کاربر معتبر نیست")
    user["id"] = user_id
    return user
