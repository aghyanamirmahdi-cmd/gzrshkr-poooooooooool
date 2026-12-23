# -*- coding: utf-8 -*-
"""
خبر دادن خطاهای ربات به ادمین‌ها در پیوی.

install(bot, admin_ids) این‌ها را زیر نظر می‌گیرد: printهای خطا، logging در سطح ERROR،
خطاهای داخل هندلرها (لاگر TeleBot) و کرش تردها/برنامه.
پیام تکراری حداکثر هر ۳۰ دقیقه، و در کل حداکثر ۱۰ پیام در ساعت فرستاده می‌شود.
خطای گذرای شبکه فقط وقتی خبر داده می‌شود که ۵ بار در ۱۰ دقیقه تکرار شود.
"""
import html
import logging
import os
import queue
import re
import sys
import threading
import time
import traceback
from redact import redact
from collections import deque

REPEAT_AFTER = 30 * 60
MAX_PER_HOUR = 10

_ERROR = re.compile(r"error|exception|خطا|ناموفق|crash", re.I)
# خطاهای عادی تلگرام که مشکل ربات نیستند
_IGNORE = re.compile(r"blocked by the user|user is deactivated|chat not found|message is not modified|"
                     r"query is too old|message to (edit|delete) not found|can't initiate conversation|"
                     r"خطا: ?[0۰](?![0-9۰-۹])", re.I)
_NETWORK = re.compile(r"timed? ?out|Connection(Error| aborted| reset| refused)|Max retries|Bad Gateway|"
                      r"Too Many Requests|RemoteDisconnected", re.I)
_TOKEN = re.compile(r"\d{5,}:[A-Za-z0-9_-]{20,}")

_bot = None
_admins = ()
_queue = queue.Queue(maxsize=100)
_lock = threading.Lock()
_last = {}
_sent = deque()
_network = deque()
_suppressed = 0


def _clean(text: str) -> str:
    text = _TOKEN.sub("<token>", text)
    for name, value in os.environ.items():
        if len(value) >= 8 and re.search(r"TOKEN|KEY|SECRET|PASSWORD", name):
            text = text.replace(value, "<secret>")
    return text.strip()[:600]


def _accept(text: str) -> bool:
    """محدودکننده‌ی تکرار؛ True یعنی باید فرستاده شود."""
    global _suppressed
    now = time.time()
    with _lock:
        if _NETWORK.search(text):
            _network.append(now)
            while _network and now - _network[0] > 600:
                _network.popleft()
            if len(_network) < 5:
                return False
            key = "network"
        else:
            key = re.sub(r"\d+", "#", text)[:200]
        while _sent and now - _sent[0] > 3600:
            _sent.popleft()
        if now - _last.get(key, 0) < REPEAT_AFTER or len(_sent) >= MAX_PER_HOUR:
            _suppressed += 1
            return False
        if len(_last) > 500:
            _last.clear()
        _last[key] = now
        _sent.append(now)
    return True


def report(text: str) -> None:
    """فقط در صف می‌گذارد (بدون انتظار)، تا زیر قفل دیتابیس هم امن باشد."""
    if _bot is None or threading.current_thread().name == "admin-alert":
        return
    text = _clean(text)
    if not text or _IGNORE.search(text) or not _accept(text):
        return
    try:
        _queue.put_nowait(text)
    except queue.Full:
        pass


def _send(text: str) -> None:
    global _suppressed
    extra, _suppressed = _suppressed, 0
    message = "⚠️ <b>مشکل در ربات</b>\n" + time.strftime("%Y-%m-%d %H:%M") + "\n\n<code>" + html.escape(redact(text)) + "</code>"
    if extra:
        message += f"\n\n({extra} خطای دیگر هم رخ داده که جداگانه فرستاده نشد؛ لاگ را ببین.)"
    for admin in _admins:
        try:
            _bot.send_message(admin, message)
        except Exception as e:
            sys.__stderr__.write(f"admin alert not delivered to {admin}: {type(e).__name__}\n")


def _worker() -> None:
    while True:
        _send(_queue.get())


def _scan(chunk: str) -> None:
    if chunk.startswith("[error]"):                 # خروجی user_error: خط آخر خودِ خطاست
        report(chunk.strip().splitlines()[-1])
        return
    for line in chunk.splitlines():
        if line[:1].isspace() or line.startswith("Traceback") or re.match(r"\d{4}-\d\d-\d\d ", line):
            continue
        if _ERROR.search(line):
            report(line)


class _Tee:
    def __init__(self, stream):
        self._stream = stream
        self._local = threading.local()

    def write(self, data):
        written = self._stream.write(data)
        buf = getattr(self._local, "buf", "") + data
        if buf.endswith("\n"):
            _scan(buf)
            buf = ""
        self._local.buf = buf[-8000:]
        return written

    def __getattr__(self, name):
        return getattr(self._stream, name)


class _Handler(logging.Handler):
    def emit(self, record):
        text = record.getMessage()
        if record.exc_info and record.exc_info[1]:
            text += f"\n{type(record.exc_info[1]).__name__}: {record.exc_info[1]}"
        report(text)


def install(bot, admin_ids) -> None:
    global _bot, _admins
    if _bot is not None or not admin_ids:
        return
    _bot, _admins = bot, tuple(admin_ids)
    threading.Thread(target=_worker, daemon=True, name="admin-alert").start()
    sys.stdout, sys.stderr = _Tee(sys.stdout), _Tee(sys.stderr)

    handler = _Handler(level=logging.ERROR)
    logging.getLogger().addHandler(handler)
    telebot_log = logging.getLogger("TeleBot")
    if not telebot_log.propagate:
        telebot_log.addHandler(handler)

    old_thread_hook = getattr(threading, "excepthook", None)

    def thread_hook(args):
        report(f"ترد متوقف شد: {args.exc_type.__name__}: {args.exc_value}")
        old_thread_hook(args)

    threading.excepthook = thread_hook

    def crash_hook(kind, value, tb):
        if not issubclass(kind, KeyboardInterrupt):
            _send(_clean(f"ربات متوقف شد: {kind.__name__}: {value}"))     # همین‌جا، چون برنامه دارد بسته می‌شود
        sys.__stderr__.write("".join(traceback.format_exception(kind, value, tb)))

    sys.excepthook = crash_hook
