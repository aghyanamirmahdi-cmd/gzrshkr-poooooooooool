# -*- coding: utf-8 -*-
"""محدودیت نرخ ساده‌ی درون‌حافظه (پنجره‌ی لغزان).

مناسب برای ربات تک‌پردازه (مثل استقرار فعلی روی Render). اگر چند worker/سرور
اجرا می‌کنید، همین واسط را با Redis (INCR + EXPIRE) جایگزین کنید.
"""
import threading
import time
from collections import deque
from typing import Deque, Dict, Tuple


class RateLimiter:
    def __init__(self):
        self._hits: Dict[str, Deque[float]] = {}
        self._lock = threading.Lock()
        self._last_gc = time.monotonic()

    def check(self, key: str, limit: int, window: float = 60.0) -> Tuple[bool, int]:
        """(مجاز؟، ثانیه تا آزادشدن) را برمی‌گرداند و در صورت مجاز بودن یک ضربه ثبت می‌کند."""
        now = time.monotonic()
        with self._lock:
            if now - self._last_gc > 120:
                self._gc(now)
            dq = self._hits.setdefault(key, deque())
            while dq and now - dq[0] > window:
                dq.popleft()
            if len(dq) >= limit:
                retry = int(window - (now - dq[0])) + 1
                return False, max(retry, 1)
            dq.append(now)
            return True, 0

    def hit(self, key: str, window: float = 60.0) -> int:
        """فقط ثبت ضربه (برای شکست‌های احراز هویت) و برگرداندن تعداد در پنجره."""
        now = time.monotonic()
        with self._lock:
            dq = self._hits.setdefault(key, deque())
            while dq and now - dq[0] > window:
                dq.popleft()
            dq.append(now)
            return len(dq)

    def count(self, key: str, window: float = 60.0) -> int:
        now = time.monotonic()
        with self._lock:
            dq = self._hits.get(key)
            if not dq:
                return 0
            while dq and now - dq[0] > window:
                dq.popleft()
            return len(dq)

    def _gc(self, now: float) -> None:
        dead = [k for k, dq in self._hits.items() if not dq or now - dq[-1] > 300]
        for k in dead:
            self._hits.pop(k, None)
        self._last_gc = now
