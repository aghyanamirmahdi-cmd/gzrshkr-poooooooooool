# -*- coding: utf-8 -*-
"""مرکز آزمون (Telegram Mini App) برای ربات SWMC.

استفاده در main.py (قبل از app.run):

    from exam_center import register_exam_center
    register_exam_center(app, bot)        # فقط در ربات مادر (IS_CHILD_BOT == False)
"""
import threading
import time
from typing import Callable, Optional, Tuple

from .db import Db
from .ratelimit import RateLimiter
from .routes import create_blueprint
from .service import ExamService

__all__ = ["register_exam_center", "build_service"]


def build_service(conn, lock, on_finished=None, now_func=time.time) -> ExamService:
    """ساخت سرویس + ایجاد جداول (برای تست و اسکریپت‌ها هم قابل استفاده است)."""
    db = Db(conn, lock)
    db.init_schema()
    return ExamService(db, now_func=now_func, on_finished=on_finished)


def register_exam_center(flask_app, bot, *, conn=None, lock=None, bot_token: Optional[str] = None,
                         access_check: Optional[Callable[[int], Tuple[bool, str]]] = None,
                         sweep_interval_sec: int = 120) -> ExamService:
    """بلوپرینت را روی Flask فعلی ربات سوار می‌کند و منو/هندلرهای ربات را ثبت می‌کند."""
    from . import botside

    if conn is None or lock is None:
        import bot_core
        conn, lock = bot_core.conn, bot_core.db_lock
    if bot_token is None:
        from config import BOT_TOKEN
        bot_token = BOT_TOKEN
    if access_check is None:
        access_check = botside.default_access_check

    hooks = botside.BotHooks(bot)
    service = build_service(conn, lock, on_finished=hooks.on_finished)
    service.on_report = hooks.on_report

    def _education(uid):
        import bot_core
        return bot_core.get_education(uid)
    service.get_education = _education
    flask_app.register_blueprint(create_blueprint(service, bot_token, access_check, RateLimiter()))
    botside.register_handlers(bot)
    from .site_export import register_export
    register_export(bot, conn, lock)
    from .site_access import register_site_access
    register_site_access(bot, access_check)
    from .site_results import register_site_results
    register_site_results(service, access_check)
    from .site_history import register_history
    register_history(bot, conn, lock)
    from .site_bank import register_site_bank   # قبل از هندلرهای مدیریت سؤال
    register_site_bank(bot, service.db)
    from .qbank import register_qbank
    register_qbank(bot, conn, lock)
    from .qmanage import register_qmanage
    register_qmanage(bot, conn, lock)
    from .admin_panel import register_admin_panel, run_auto_pay
    register_admin_panel(bot, conn, lock)
    from coins import register_coins
    register_coins(bot, conn, lock)
    from .jame import register_jame
    register_jame(bot, conn, lock)

    def _sweeper():
        # آزمون‌هایی که کاربر رها کرده را بعد از پایان زمان خودکار تصحیح و نتیجه را به چت می‌فرستد
        while True:
            time.sleep(sweep_interval_sec)
            try:
                service.sweep_expired()
            except Exception as e:
                print(f"[exam_center] sweeper error: {e!r}")
            try:                      # واریز خودکار جایزه‌ی هفتگی (اگر ادمین روشن کرده باشد)
                run_auto_pay(bot, conn, lock)
            except Exception as e:
                print(f"[exam_center] weekly auto pay error: {e!r}")

    threading.Thread(target=_sweeper, daemon=True, name="exam-sweeper").start()
    return service
