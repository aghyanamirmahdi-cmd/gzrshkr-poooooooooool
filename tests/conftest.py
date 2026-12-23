import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


@pytest.fixture(autouse=True)
def _no_update_gate(monkeypatch):
    """تست‌های دیگر بدون /start پیام می‌فرستند؛ خودِ گیت در test_update_gate آزمایش می‌شود."""
    try:
        import update_gate
    except ImportError:          # telebot نصب نیست
        return
    monkeypatch.setattr(update_gate, "install", lambda *a, **k: None)
