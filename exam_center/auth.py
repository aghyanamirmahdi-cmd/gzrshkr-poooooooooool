# -*- coding: utf-8 -*-
"""اعتبارسنجی Telegram.WebApp.initData با HMAC-SHA256.

الگوریتم مستند تلگرام:
  secret_key = HMAC_SHA256(key="WebAppData", msg=BOT_TOKEN)
  data_check_string = همه‌ی جفت‌های key=value (به‌جز hash) به ترتیب الفبایی، جداشده با \\n
  hash معتبر = hex(HMAC_SHA256(key=secret_key, msg=data_check_string))
"""
import hashlib
import hmac
import json
import time
from typing import Optional
from urllib.parse import parse_qsl


class AuthError(Exception):
    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code
        self.message = message or code


def validate_init_data(init_data: str, bot_token: str, max_age: int,
                       now: Optional[float] = None) -> dict:
    """initData را اعتبارسنجی می‌کند و دیکشنری کاربر را برمی‌گرداند؛ در خطا AuthError."""
    if not init_data or len(init_data) > 4096:
        raise AuthError("missing_init_data", "initData خالی یا بیش‌ازحد بزرگ است")

    try:
        pairs = parse_qsl(init_data, keep_blank_values=True, strict_parsing=True)
    except ValueError:
        raise AuthError("bad_init_data", "initData قابل‌خواندن نیست")

    data = {}
    for k, v in pairs:
        if k in data:                      # کلید تکراری = مشکوک
            raise AuthError("bad_init_data", "کلید تکراری")
        data[k] = v

    received_hash = data.pop("hash", "")
    data.pop("signature", None)            # امضای Ed25519 (روش third-party) در HMAC شرکت نمی‌کند
    if not received_hash or len(received_hash) != 64:
        raise AuthError("bad_hash", "hash موجود نیست")

    check_string = "\n".join(f"{k}={data[k]}" for k in sorted(data))
    secret_key = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    expected = hmac.new(secret_key, check_string.encode(), hashlib.sha256).hexdigest()

    # مقایسه‌ی زمان‌ثابت (جلوگیری از timing attack)
    if not hmac.compare_digest(expected, received_hash):
        raise AuthError("bad_hash", "امضای initData نامعتبر است")

    try:
        auth_date = int(data.get("auth_date", "0"))
    except ValueError:
        raise AuthError("bad_auth_date", "auth_date نامعتبر")
    t = now if now is not None else time.time()
    if auth_date <= 0 or t - auth_date > max_age:
        raise AuthError("expired", "نشست منقضی شده؛ مینی‌اپ را دوباره باز کن")
    if auth_date - t > 300:                # تاریخ از آینده
        raise AuthError("bad_auth_date", "auth_date از آینده است")

    try:
        user = json.loads(data.get("user", ""))
        uid = int(user["id"])
    except (ValueError, KeyError, TypeError):
        raise AuthError("no_user", "اطلاعات کاربر در initData نیست")
    if uid <= 0:
        raise AuthError("no_user", "شناسه‌ی کاربر نامعتبر")
    user["id"] = uid
    return user
