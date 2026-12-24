# -*- coding: utf-8 -*-
"""
اتصال ربات به سایت (فقط ربات مادر): ربات هر چند ثانیه پرداخت‌های تأییدشده را می‌پرسد و تحویل می‌دهد.

فقط ربات درخواست می‌فرستد (HTTPS امضاشده به دامنه‌ی خود سایت)؛ سایت به ربات و تلگرام وصل نمی‌شود.
اگر ارتباط قطع شود چیزی خراب نمی‌شود: دکمه‌ی «بازگشت به ربات» در سایت همچنان کار می‌کند.
"""
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
import urllib.error
import urllib.request

import bot_core as bc
import bot_factory as bf
import online_pay

INTERVAL = 15          # ثانیه
MAX_BACKOFF = 300
RETRY_AFTER = 600      # تحویلِ ناموفقِ موقت زودتر از این دوباره تلاش نمی‌شود (پیام تکراری نرود)
_tried = {}
_ack = set()
_links = {}             # order_id -> لینکی که هنوز سایت ذخیره‌اش را تأیید نکرده
_warned_at = 0.0


def group_problem() -> str:
    """متن مشکل تنظیمات گروه؛ خالی یعنی همه‌چیز آماده است."""
    chat = os.getenv("STUDY_GROUP_CHAT_ID", "").strip()
    if not chat:
        return "STUDY_GROUP_CHAT_ID تنظیم نشده."
    try:
        me = bc.bot.get_chat_member(int(chat), bc.bot.get_me().id)
    except Exception as e:
        return f"دسترسی به گروه ممکن نیست: {bf.redact(e)}"
    if me.status != "administrator" or not me.can_invite_users:
        return "ربات باید ادمین گروه با دسترسی «دعوت کاربر با لینک» باشد."
    return ""


def warn_owner(reason: str):
    """حداکثر ساعتی یک‌بار، تا خریدارِ منتظر بی‌خبر نماند."""
    global _warned_at
    if time.time() - _warned_at >= 3600:
        _warned_at = time.time()
        for a in bc.ADMIN_IDS:
            bf._tell_owner(a, "⚠️ لینک گروه برای خریدار ساخته نشد: " + bf._esc(reason))


def _key() -> bytes:
    """کلید جدا برای API، مشتق از کلید مشترک."""
    return hmac.new(online_pay._secret().encode(), b"api-v1", hashlib.sha256).hexdigest().encode()


def _mac(msg: bytes) -> str:
    return hmac.new(_key(), msg, hashlib.sha256).hexdigest()


def call(payload: dict) -> dict:
    """یک درخواست امضاشده؛ امضای پاسخ هم بررسی می‌شود."""
    body = json.dumps(payload).encode()
    stamp, nonce = str(int(time.time())), secrets.token_hex(16)
    req = urllib.request.Request(
        online_pay._site() + "/api/bot/sync", data=body, method="POST",
        headers={"Content-Type": "application/json", "User-Agent": "SWMC-Bot/1.0",
                 "X-Bot-Time": stamp, "X-Bot-Nonce": nonce,
                 "X-Bot-Sign": _mac(f"req.{stamp}.{nonce}.".encode() + body)})
    with urllib.request.urlopen(req, timeout=20) as res:
        raw, sign = res.read(1_000_000), res.headers.get("X-Site-Sign", "")
    if not hmac.compare_digest(sign.encode(), _mac(f"res.{nonce}.".encode() + raw).encode()):
        raise ValueError("امضای پاسخ سایت معتبر نیست")
    return json.loads(raw)


def handle(item: dict):
    """یک پرداخت گزارش‌شده؛ بعد از تحویل، شماره‌اش در درخواست بعدی تأیید می‌شود."""
    pid, oid, uid, code = int(item["id"]), int(item["oid"]), int(item["uid"]), str(item["code"])
    order = bf._get_order(oid)
    if (not order or order["user_id"] != uid or order["pay_method"] != "online" or not order["pay_nonce"]
            or not online_pay._verify(online_pay._paid_msg(order), code)):
        return
    if order["status"] == "awaiting_online" and time.time() - _tried.get(oid, 0) >= RETRY_AFTER:
        _tried[oid] = time.time()
        online_pay.confirm(uid, uid, oid, code)
        order = bf._get_order(oid)
    if order["status"] in ("approved", "credited"):
        _ack.add(pid)


def make_invites(invites: dict):
    """لینک یک‌بارمصرف: تلگرام بعد از اولین عضویت (member_limit=1) خودش باطلش می‌کند."""
    for oid in invites.get("saved", []):
        _links.pop(oid, None)
    chat = os.getenv("STUDY_GROUP_CHAT_ID", "").strip()
    wanted = [oid for oid in invites.get("wanted", []) if oid not in _links]
    if wanted and not chat:
        warn_owner("STUDY_GROUP_CHAT_ID تنظیم نشده.")
        return
    for oid in wanted:
        try:
            link = bc.bot.create_chat_invite_link(int(chat), name=f"site-{oid}", member_limit=1)
            _links[oid] = link.invite_link
        except Exception as e:
            warn_owner(f"سفارش {oid}: {bf.redact(e)}")


def sync_once():
    sent = sorted(_ack)[:50]
    data = call({"ack": sent, "links": [{"order_id": k, "link": v} for k, v in list(_links.items())[:20]]})
    _ack.difference_update(sent)
    for item in data.get("paid", []):
        try:
            handle(item)
        except Exception as e:
            print(f"❌ تحویل خودکار: {bf.redact(e)}")
    make_invites(data.get("invites") or {})


def _describe(e: Exception) -> str:
    if isinstance(e, urllib.error.HTTPError):
        return f"HTTP {e.code}"
    return f"{type(e).__name__}: {bf.redact(e)}"


def _worker():
    fails = 0
    while True:
        try:
            sync_once()
            fails = 0
        except Exception as e:
            fails += 1
            print(f"⚠️ اتصال به سایت ({fails}): {_describe(e)}")
            if fails == 10:
                for a in bc.ADMIN_IDS:
                    bf._tell_owner(a, "⚠️ ربات به سایت وصل نمی‌شود. تحویل با دکمه‌ی سایت همچنان کار می‌کند. /sitetest")
        time.sleep(min(MAX_BACKOFF, INTERVAL * (2 ** min(fails, 5))))


def start():
    if not bc.IS_CHILD_BOT and online_pay.enabled():
        threading.Thread(target=_worker, daemon=True).start()


def register(bot_instance):
    @bot_instance.message_handler(commands=["sitetest"], chat_types=["private"],
                                  func=lambda m: bc.is_admin(m.from_user.id))
    def on_test(message):
        if not online_pay.enabled():
            bot_instance.send_message(message.chat.id, "❌ SITE_URL یا BOT_PAY_SECRET تنظیم نشده.")
            return
        began = time.time()
        try:
            data = call({"ack": []})
            text = (f"✅ اتصال به سایت برقرار است ({time.time() - began:.1f} ثانیه).\n"
                    f"پرداخت در صف تحویل: {len(data.get('paid', []))}")
            problem = group_problem()
            text += "\n" + (f"❌ گروه: {bf._esc(problem)}" if problem else "✅ لینک گروه آماده است.")
            if "invites" not in data:
                text += "\n❌ فایل‌های جدید سایت آپلود نشده."
        except Exception as e:
            code = getattr(e, "code", 0)
            hint = {401: "کلید ربات و سایت یکی نیست یا ساعت سرور اشتباه است.",
                    403: "هاست سایت درخواست را مسدود کرده (IP خارجی یا فایروال).",
                    404: "فایل‌های جدید سایت آپلود نشده."}.get(code, "احتمالاً هاست سایت از IP خارج در دسترس نیست.")
            text = f"❌ اتصال برقرار نشد: {bf._esc(_describe(e))}\n{hint}"
        bot_instance.send_message(message.chat.id, text)
