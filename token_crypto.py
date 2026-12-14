# -*- coding: utf-8 -*-
"""
رمزگذاری قابل‌بازگشت توکن ربات‌های مشتری (Fernet).

• کلید فقط در متغیر محیطی TOKEN_ENC_KEY است (نه در دیتابیس، نه در بک‌آپ).
• مقدار رمزشده با پیشوند «enc:v1:» ذخیره می‌شود؛ مقدار بدون پیشوند = متن ساده (سازگاری با داده‌ی قدیمی).
• بدون کلید: هیچ چیز عوض نمی‌شود (توکن‌ها مثل قبل متن ساده می‌مانند).
• تولید کلید:  python -c "from cryptography.fernet import Fernet;print(Fernet.generate_key().decode())"
"""
import os
from functools import lru_cache

PREFIX = "enc:v1:"


class TokenCryptoError(Exception):
    """کلید نیست یا کلید اشتباه است؛ توکن خوانده نمی‌شود."""


@lru_cache(maxsize=1)
def _fernet():
    key = os.getenv("TOKEN_ENC_KEY", "").strip()
    if not key:
        return None
    try:
        from cryptography.fernet import Fernet
        return Fernet(key.encode())
    except Exception as e:      # کلید نامعتبر یا cryptography نصب نیست
        print(f"⚠️ TOKEN_ENC_KEY قابل استفاده نیست ({type(e).__name__}); رمزگذاری توکن غیرفعال است.")
        return None


def key_configured() -> bool:
    return bool(os.getenv("TOKEN_ENC_KEY", "").strip())


def enabled() -> bool:
    return _fernet() is not None


def is_enc(v) -> bool:
    return isinstance(v, str) and v.startswith(PREFIX)


def enc(v):
    """رمز می‌کند (اگر کلید هست و مقدار هنوز رمز نیست)؛ وگرنه همان مقدار."""
    f = _fernet()
    if not v or f is None or is_enc(v):
        return v
    return PREFIX + f.encrypt(str(v).encode()).decode()


def dec(v):
    """متن ساده را برمی‌گرداند؛ مقدار بدون پیشوند همان‌طور برمی‌گردد. کلید مفقود/اشتباه ← TokenCryptoError."""
    if not is_enc(v):
        return v
    f = _fernet()
    if f is None:
        raise TokenCryptoError("TOKEN_ENC_KEY تنظیم نشده یا نامعتبر است")
    try:
        return f.decrypt(v[len(PREFIX):].encode()).decode()
    except Exception:
        raise TokenCryptoError("TOKEN_ENC_KEY اشتباه است")


def mask(v) -> str:
    """نمایش امن (برای خروجی‌های ادمین): فقط ۶ نویسه‌ی آخر."""
    try:
        p = dec(v) or ""
    except TokenCryptoError:
        return "enc:…"
    return ("…" + p[-6:]) if p else ""
