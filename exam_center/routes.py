# -*- coding: utf-8 -*-
"""API و صفحه‌ی مینی‌اپ (Flask Blueprint) — همه‌ی مسیرها زیر /exam/"""
import functools
import time
import urllib.request
from pathlib import Path
from typing import Callable, Optional, Tuple

from flask import Blueprint, g, jsonify, request, send_from_directory

from . import config as cfg
from .auth import AuthError, validate_init_data
from .ratelimit import RateLimiter
from .service import ExamService, ServiceError, _UNSET

STATIC_DIR = Path(__file__).with_name("static")

# telegram.org برای بعضی کاربران داخل WebView باز نمی‌شود؛ سرور اسکریپت را می‌گیرد و از دامنه‌ی خودمان می‌دهد
_TG_JS_URL = "https://telegram.org/js/telegram-web-app.js"
_tg_js = {"body": b"", "at": 0.0}


def _telegram_js() -> bytes:
    now = time.time()
    if not _tg_js["body"] or now - _tg_js["at"] > 86400:
        try:
            with urllib.request.urlopen(_TG_JS_URL, timeout=10) as res:
                body = res.read(1_000_000)
            if b"WebApp" in body:
                _tg_js.update(body=body, at=now)
        except Exception as e:                      # نسخه‌ی قبلی (اگر هست) استفاده می‌شود
            print(f"[exam_center] telegram js fetch failed: {type(e).__name__}")
    return _tg_js["body"]

CSP = (
    "default-src 'self'; "
    "script-src 'self' https://telegram.org; "
    "style-src 'self' 'unsafe-inline'; "
    "font-src 'self'; img-src 'self' data:; connect-src 'self'; "
    "base-uri 'none'; form-action 'none'; object-src 'none'; "
    "frame-ancestors https://web.telegram.org https://*.telegram.org https://t.me"
)


def _json_error(status: int, code: str, message: str, headers: Optional[dict] = None):
    resp = jsonify({"error": {"code": code, "message": message}})
    resp.status_code = status
    for k, v in (headers or {}).items():
        resp.headers[k] = v
    return resp


def create_blueprint(service: ExamService, bot_token: str,
                     access_check: Callable[[int], Tuple[bool, str]],
                     limiter: Optional[RateLimiter] = None) -> Blueprint:
    bp = Blueprint("exam_center", __name__, url_prefix="/exam")
    rl = limiter or RateLimiter()

    # ---------------- ابزارهای مشترک ----------------
    def client_ip() -> str:
        """IP کلاینت: فقط اگر پراکسی معتبر داریم از X-Forwarded-For (از سمت راست) استفاده می‌شود."""
        hops = cfg.TRUST_PROXY_HOPS
        xff = request.headers.get("X-Forwarded-For", "")
        if hops > 0 and xff:
            parts = [p.strip() for p in xff.split(",") if p.strip()]
            if len(parts) >= hops:
                return parts[-hops]
        return request.remote_addr or "unknown"

    def protected(bucket: str, limit: int):
        """دکوراتور: احراز هویت initData + دسترسی ربات + محدودیت نرخ هر کاربر."""
        def deco(fn):
            @functools.wraps(fn)
            def wrapper(*args, **kwargs):
                ip = client_ip()
                if rl.count(f"authfail:{ip}") >= cfg.RL_AUTHFAIL_PER_MIN:
                    return _json_error(429, "too_many_requests", "درخواست‌های ناموفق زیاد؛ کمی بعد تلاش کن",
                                       {"Retry-After": "60"})
                header = request.headers.get("Authorization", "")
                init_data = header[4:] if header.lower().startswith("tma ") else ""
                try:
                    user = validate_init_data(init_data, bot_token, cfg.INITDATA_MAX_AGE)
                except AuthError as e:
                    rl.hit(f"authfail:{ip}")
                    return _json_error(401, e.code, e.message)

                uid = user["id"]
                ok, msg = access_check(uid)
                if not ok:
                    return _json_error(403, "forbidden", msg)

                allowed, retry = rl.check(f"{bucket}:{uid}", limit)
                if not allowed:
                    return _json_error(429, "rate_limited", "سرعت درخواست‌ها زیاد است",
                                       {"Retry-After": str(retry)})
                g.uid = uid
                g.tg_user = user
                return fn(*args, **kwargs)
            return wrapper
        return deco

    def body() -> dict:
        data = request.get_json(silent=True)
        return data if isinstance(data, dict) else {}

    def int_or_none(v, name: str):
        if v is None:
            return None
        if isinstance(v, bool) or not isinstance(v, int):
            raise ServiceError(400, "bad_param", f"پارامتر {name} نامعتبر است")
        return v

    # ---------------- هوک‌ها ----------------
    @bp.before_request
    def _limit_body():
        request.max_content_length = cfg.MAX_BODY_BYTES

    @bp.after_request
    def _headers(resp):
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["Referrer-Policy"] = "no-referrer"
        if request.path.startswith("/exam/api/"):
            resp.headers["Cache-Control"] = "no-store"
        else:
            resp.headers["Content-Security-Policy"] = CSP
            if request.path.endswith(".ttf"):
                resp.headers["Cache-Control"] = "public, max-age=2592000"
            else:
                resp.headers["Cache-Control"] = "no-cache"
        return resp

    @bp.errorhandler(ServiceError)
    def _svc_err(e: ServiceError):
        return _json_error(e.status, e.code, e.message)

    @bp.errorhandler(413)
    def _too_big(_e):
        return _json_error(413, "payload_too_large", "حجم درخواست زیاد است")

    @bp.errorhandler(Exception)
    def _unexpected(e):
        from werkzeug.exceptions import HTTPException
        if isinstance(e, HTTPException):
            return _json_error(e.code or 500, "http_error", e.description or "خطا")
        print(f"[exam_center] unexpected error: {e!r}")          # جزئیات فقط در لاگ سرور
        return _json_error(500, "server_error", "خطای داخلی سرور")

    # ---------------- صفحه و فایل‌های استاتیک ----------------
    @bp.route("/")
    def index():
        return send_from_directory(STATIC_DIR, "index.html")

    @bp.route("/tg.js")
    def telegram_js():
        body = _telegram_js()
        return body, (200 if body else 502), {"Content-Type": "application/javascript; charset=utf-8"}

    @bp.route("/static/<path:filename>")
    def static_files(filename):
        return send_from_directory(STATIC_DIR, filename)

    # ---------------- API ----------------
    @bp.route("/api/meta")
    @protected("read", cfg.RL_READ_PER_MIN)
    def api_meta():
        return jsonify(service.meta(g.uid))

    @bp.route("/api/exams")
    @protected("read", cfg.RL_READ_PER_MIN)
    def api_exams():
        ch = request.args.get("chapter", type=int)
        cnt = request.args.get("count", type=int)
        return jsonify({"exams": service.list_exams(g.uid, ch, cnt)})

    @bp.route("/api/attempts", methods=["GET"])
    @protected("read", cfg.RL_READ_PER_MIN)
    def api_history():
        return jsonify({"attempts": service.history(g.uid, request.args.get("limit", 20, type=int))})

    @bp.route("/api/attempts", methods=["POST"])
    @protected("start", cfg.RL_START_PER_MIN)
    def api_start():
        b = body()
        exam_id = int_or_none(b.get("exam_id"), "exam_id")
        chapter = int_or_none(b.get("chapter_no"), "chapter_no")
        count = int_or_none(b.get("count"), "count")
        diff = int_or_none(b.get("difficulty"), "difficulty")
        chapters = b.get("chapter_nos")
        if chapters is not None:
            if not isinstance(chapters, list) or len(chapters) > 100 or any(
                    type(n) is not int or not 0 <= n <= 100000 for n in chapters):
                raise ServiceError(400, "bad_param", "پارامتر chapter_nos نامعتبر است")
        mistakes = b.get("mistakes") is True
        marked = b.get("marked") is True
        if exam_id is None and count is None and not (mistakes or marked):
            raise ServiceError(400, "bad_param", "exam_id یا count لازم است")
        return jsonify(service.start_attempt(
            g.uid, exam_id, chapter, count, diff, mistakes, marked, practice=b.get("practice") is True,
            negative=b.get("negative") is True, unseen=b.get("unseen") is True,
            chapter_nos=chapters, mock=b.get("mock") is True))

    @bp.route("/api/attempts/<int:attempt_id>")
    @protected("read", cfg.RL_READ_PER_MIN)
    def api_state(attempt_id: int):
        return jsonify(service.get_state(g.uid, attempt_id))

    @bp.route("/api/attempts/<int:attempt_id>/answers/<int:question_id>", methods=["PUT"])
    @protected("save", cfg.RL_SAVE_PER_MIN)
    def api_save(attempt_id: int, question_id: int):
        b = body()
        sel = b["selected_index"] if "selected_index" in b else _UNSET
        mk = b["marked"] if "marked" in b else _UNSET
        return jsonify(service.save_answer(g.uid, attempt_id, question_id, sel, mk))

    @bp.route("/api/attempts/<int:attempt_id>/check/<int:question_id>", methods=["POST"])
    @protected("save", cfg.RL_SAVE_PER_MIN)
    def api_check(attempt_id: int, question_id: int):
        return jsonify(service.check_answer(g.uid, attempt_id, question_id, body().get("selected_index")))

    @bp.route("/api/attempts/<int:attempt_id>/finish", methods=["POST"])
    @protected("finish", cfg.RL_FINISH_PER_MIN)
    def api_finish(attempt_id: int):
        answers = body().get("answers")
        if answers is not None and not isinstance(answers, list):
            raise ServiceError(400, "bad_param", "answers باید آرایه باشد")
        return jsonify(service.finish(g.uid, attempt_id, answers))

    @bp.route("/api/attempts/<int:attempt_id>/cancel", methods=["POST"])
    @protected("finish", cfg.RL_FINISH_PER_MIN)
    def api_cancel(attempt_id: int):
        return jsonify(service.cancel(g.uid, attempt_id))

    @bp.route("/api/analysis")
    @protected("read", cfg.RL_READ_PER_MIN)
    def api_analysis():
        return jsonify({"analysis": service.analysis(g.uid)})

    @bp.route("/api/leaderboard")
    @protected("read", cfg.RL_READ_PER_MIN)
    def api_leaderboard():
        return jsonify(service.leaderboard(g.uid))

    @bp.route("/api/questions/<int:question_id>/report", methods=["POST"])
    @protected("report", 10)
    def api_report(question_id: int):
        return jsonify(service.report_question(g.uid, question_id, body().get("reason")))

    @bp.route("/api/attempts/<int:attempt_id>/result")
    @protected("read", cfg.RL_READ_PER_MIN)
    def api_result(attempt_id: int):
        return jsonify(service.result(g.uid, attempt_id))

    return bp
