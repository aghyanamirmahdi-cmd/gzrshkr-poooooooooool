"""جایگزین‌های سبک برای اجرای test_site_results بدون telebot."""
import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

try:
    import online_pay  # noqa: F401  (اگر telebot نصب باشد، ماژول واقعی)
except ImportError:
    fake = types.ModuleType("online_pay")
    fake.enabled = lambda: True
    fake._site = lambda: "https://site.test"
    fake._secret = lambda: "x" * 40
    sys.modules["online_pay"] = fake
