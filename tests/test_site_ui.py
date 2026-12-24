# -*- coding: utf-8 -*-
"""رابط مرکز آزمون سایت در مرورگر واقعی — مرحله‌ی ۴: صفحه‌ی ۳۶۰ پیکسلی و قطع و وصل اینترنت.

اجرا:  SITE_DIR=/path/to/public_html python -m pytest tests/test_site_ui.py
بدون SITE_DIR، php یا playwright رد می‌شود. SHOTS=<پوشه> عکس صفحه‌ها را ذخیره می‌کند.
"""
import os
import re
import socket
import subprocess
import time

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from test_site_engine import PHP_DIR, SITE, UNI, World, pytestmark, sa  # noqa: E402,F401


@pytest.fixture()
def site(tmp_path):
    w = World(tmp_path)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    w.base = f"http://127.0.0.1:{port}"
    server = subprocess.Popen(["php", "-S", f"127.0.0.1:{port}", str(PHP_DIR / "router.php")],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              env={**os.environ, "TEST_DB": str(w.db_path), "SITE_DIR": SITE, "TEST_BASE_URL": w.base})
    for _ in range(100):
        try:
            socket.create_connection(("127.0.0.1", port), 0.1).close()
            break
        except OSError:
            time.sleep(0.05)
    yield w
    server.terminate()
    server.wait(5)
    w.php.p.stdin.close()
    w.php.p.wait(5)


@pytest.fixture(params=["light", "dark"])
def scheme(request):
    return request.param


@pytest.fixture()
def phone(scheme):
    with sync_api.sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": 360, "height": 740}, has_touch=True, color_scheme=scheme,
                                  device_scale_factor=2 if os.getenv("SHOTS") else 1)
        ctx.set_default_timeout(15000)
        yield ctx
        browser.close()


expect = None if not SITE else sync_api.expect


def shot(page, name):
    if os.getenv("SHOTS"):
        page.screenshot(path=f"{os.environ['SHOTS']}/{name}.png")


def fits(page):
    """هیچ چیزی از عرض ۳۶۰ پیکسل بیرون نمی‌زند"""
    assert page.evaluate("document.documentElement.scrollWidth") <= 360


def enter(ctx, w, errors):
    page = ctx.new_page()
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: errors.append(m.text) if "Content Security Policy" in m.text else None)
    page.goto(sa.login_url(UNI).replace("https://example.test", w.base))
    page.get_by_role("button", name="ورود").click()
    expect(page.get_by_role("heading", name="ساخت آزمون دلخواه")).to_be_visible()
    return page


def start_exam(page):
    page.get_by_role("button", name="۱۰", exact=True).click()
    page.get_by_role("button", name="شروع آزمون دلخواه").click()
    expect(page.locator("#timer")).to_be_visible()


def pick(page, number):
    """سؤال شماره‌ی number (از ۱) را باز و گزینه‌ی اول را انتخاب می‌کند"""
    while page.get_by_text(re.compile(r"^سوال .+ از ۱۰$")).inner_text().split()[1] != str(number).translate(FA):
        page.get_by_role("button", name="بعدی").click()
    page.locator(".optrow .opt").first.click()


FA = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")


def answered(w):
    return w.php.sql("SELECT COUNT(*) AS n FROM ec_attempt_answers aa JOIN ec_attempts a ON a.id=aa.attempt_id"
                     " WHERE a.status='in_progress' AND aa.selected_index IS NOT NULL")[0]["n"]


def stored(page):
    return page.evaluate("Object.keys(localStorage).filter(k => k.startsWith('ecq:'))"
                         ".flatMap(k => JSON.parse(localStorage.getItem(k))).length")


def saved(page):
    expect(page.locator("#save")).to_have_text("ذخیره شد ✓")


def test_screens_fit_360px_and_whole_flow_works(site, phone, scheme):
    errors = []
    page = enter(phone, site, errors)
    fits(page)
    shot(page, f"home-{scheme}")
    page.get_by_role("button", name="منو").click()
    expect(page.get_by_role("link", name="محصولات")).to_be_visible()
    fits(page)
    shot(page, f"menu-{scheme}")
    page.get_by_role("button", name="منو").click()
    page.locator(".picker").click()
    fits(page)
    page.get_by_role("button", name="تأیید").click()
    start_exam(page)
    expect(page.locator(".site-header")).to_be_hidden()
    pick(page, 1)
    saved(page)
    fits(page)
    shot(page, f"exam-{scheme}")
    page.go_back()                                             # دکمه‌ی برگشت وسط آزمون
    expect(page.get_by_text("خروج موقت از آزمون؟")).to_be_visible()
    page.get_by_role("button", name="ماندن").click()
    page.get_by_role("button", name=re.compile("▦")).click()
    fits(page)
    page.get_by_role("button", name="پایان آزمون").click()
    page.get_by_role("button", name="پایان و ثبت").click()
    expect(page.get_by_text("🪙 در انتظار")).to_be_visible()
    expect(page.locator(".review")).to_have_count(10)
    fits(page)
    shot(page, f"result-{scheme}")
    page.go_back()
    expect(page.get_by_role("heading", name="آزمون‌های اخیر")).to_be_visible()
    fits(page)
    for name in ("رتبه‌بندی هفتگی", "تحلیل عملکرد من", "درس‌ها و سرفصل‌ها"):
        page.locator(".card", has_text=name).get_by_role("button", name="دیدن").click()
        expect(page.locator("#sheet")).to_be_visible()
        fits(page)
        page.locator("#sheet").click(position={"x": 5, "y": 5})
    assert errors == []


@pytest.mark.parametrize("scheme", ["light"])
def test_no_answer_is_lost_when_the_connection_drops(site, phone, scheme):
    errors = []
    page = enter(phone, site, errors)
    start_exam(page)
    pick(page, 1)
    saved(page)

    # ۱) قطع و وصل وسط آزمون
    phone.set_offline(True)
    pick(page, 2)
    pick(page, 3)
    expect(page.locator("#save")).to_contain_text("اینترنت قطع است")
    assert stored(page) == 2 and answered(site) == 1
    shot(page, "offline")
    phone.set_offline(False)
    saved(page)
    assert answered(site) == 3 and stored(page) == 0

    # ۲) بستن صفحه وقتی پاسخ هنوز نرسیده؛ باز کردن دوباره خودش می‌فرستد
    phone.set_offline(True)
    pick(page, 4)
    expect(page.locator("#save")).to_contain_text("اینترنت قطع است")
    page.close()
    phone.set_offline(False)
    page = phone.new_page()
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(site.base + "/exam")
    saved(page)
    assert answered(site) == 4 and stored(page) == 0

    # ۳) نشست از بین رفته؛ بعد از ورود دوباره پاسخ می‌رسد
    site.php.sql("DELETE FROM ec_sessions")
    pick(page, 5)
    expect(page.locator("#save")).to_contain_text("دسترسی تو فعال نیست")
    assert stored(page) == 1
    other = enter_again = phone.new_page()
    enter_again.goto(sa.login_url(UNI).replace("https://example.test", site.base))
    other.get_by_role("button", name="ورود").click()
    page.bring_to_front()
    expect(page.locator("#save")).to_have_text("ذخیره شد ✓", timeout=30000)
    assert answered(site) == 5 and stored(page) == 0
    other.close()

    # ۴) «پایان» بدون اینترنت: منتظر می‌ماند، می‌شود برگشت، و با وصل‌شدن ثبت می‌شود
    pick(page, 6)
    saved(page)
    phone.set_offline(True)
    pick(page, 7)
    page.get_by_role("button", name=re.compile("▦")).click()
    page.get_by_role("button", name="پایان آزمون").click()
    page.get_by_role("button", name="پایان و ثبت").click()
    expect(page.get_by_text("خودکار دوباره تلاش می‌شود")).to_be_visible()
    shot(page, "finish-offline")
    page.get_by_role("button", name="بازگشت به آزمون").click()
    expect(page.locator("#timer")).to_be_visible()
    page.get_by_role("button", name=re.compile("▦")).click()
    page.get_by_role("button", name="پایان آزمون").click()
    page.get_by_role("button", name="پایان و ثبت").click()
    phone.set_offline(False)
    expect(page.locator(".review")).to_have_count(10)
    row = site.php.sql("SELECT blank_count, status FROM ec_attempts ORDER BY id DESC LIMIT 1")[0]
    assert (int(row["blank_count"]), row["status"]) == (3, "submitted") and stored(page) == 0
    assert errors == []


@pytest.mark.parametrize("scheme", ["light"])
def test_answers_after_the_deadline_are_reported_not_silently_dropped(site, phone, scheme):
    errors = []
    page = enter(phone, site, errors)
    start_exam(page)
    pick(page, 1)
    saved(page)
    phone.set_offline(True)
    pick(page, 2)
    site.php.sql("UPDATE ec_attempts SET deadline_at=? WHERE status='in_progress'", int(time.time()) - 60)
    phone.set_offline(False)
    expect(page.locator("#toast")).to_contain_text("به سرور نرسید")
    expect(page.locator(".review")).to_have_count(10)
    assert stored(page) == 0 and errors == []
