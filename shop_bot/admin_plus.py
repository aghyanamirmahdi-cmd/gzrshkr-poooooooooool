# -*- coding: utf-8 -*-
"""ابزارهای تکمیلی مدیر فروشگاه: گزارش دوره‌ای، جستجوی سفارش، تغییر گروهی قیمت و یادآوری پرداخت."""
import html
import math
import time
from datetime import datetime, timedelta, timezone

from . import post

PAID = "payment_status='approved' AND status!='cancelled'"
LOCAL = "datetime(created_at,'+210 minutes')"            # وقت ایران
TODAY = "date('now','+210 minutes')"
_REMINDS = "(SELECT COUNT(*) FROM audit_log a WHERE a.action='pay_reminder' AND a.object_id=orders.id)"
UNPAID = ("status='awaiting_payment' AND payment_status IN ('awaiting_receipt','rejected') "
          "AND created_at < datetime('now','-1 hour') "
          f"AND {_REMINDS}<2 AND NOT EXISTS(SELECT 1 FROM audit_log a WHERE a.action='pay_reminder' "
          "AND a.object_id=orders.id AND a.created_at > datetime('now','-24 hours'))")
_FA = str.maketrans("0123456789,", "۰۱۲۳۴۵۶۷۸۹٬")
_EN = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def fa(n):
    return f"{int(n):,}".translate(_FA)


def _trend(now, before):
    if not before:
        return "🆕" if now else "➖"
    pct = round((now - before) * 100 / before)
    return f"🔺 {fa(pct)}٪" if pct > 0 else f"🔻 {fa(-pct)}٪" if pct < 0 else "➖"


def report(db):
    """فروش هر دوره در برابر دوره‌ی هم‌طول قبل (تا همین ساعت)، پرفروش‌های هفته و کارهای معطل."""
    lines = ["📈 <b>گزارش فروش</b> (سفارش‌های تأییدشده، بر اساس تاریخ ثبت)"]
    query = f"SELECT COUNT(*) c, COALESCE(SUM(total),0) s, COUNT(DISTINCT user_id) u FROM orders WHERE {PAID} AND "
    for title, days in (("امروز", 0), ("۷ روز اخیر", 6), ("۳۰ روز اخیر", 29)):
        span = days + 1
        r = db.one(query + f"date({LOCAL}) >= date({TODAY},'-{days} days')")
        old = db.one(query + f"date({LOCAL}) >= date({TODAY},'-{days + span} days') "
                             f"AND {LOCAL} <= datetime('now','+210 minutes','-{span} days')")
        avg = r["s"] // r["c"] if r["c"] else 0
        lines.append(f"\n<b>{title}</b>\nفروش: {fa(r['s'])} تومان {_trend(r['s'], old['s'])}\n"
                     f"سفارش: {fa(r['c'])} | مشتری: {fa(r['u'])} | میانگین: {fa(avg)}")
    top = db.all("SELECT i.product_title title, SUM(i.quantity) n FROM order_items i JOIN orders ON orders.id=i.order_id "
                 f"WHERE {PAID.replace('status!', 'orders.status!')} "
                 f"AND date(datetime(orders.created_at,'+210 minutes')) >= date({TODAY},'-6 days') "
                 "GROUP BY i.product_id ORDER BY n DESC, i.product_id LIMIT 3")
    if top:
        lines.append("\n🏆 <b>پرفروش‌های هفته</b>\n" + "\n".join(
            f"• {html.escape(t['title'][:40])}: {fa(t['n'])} عدد" for t in top))
    waiting = db.one("SELECT COUNT(DISTINCT order_id) c FROM receipts WHERE status='pending'")["c"]
    if waiting:
        lines.append(f"\n⚠️ {fa(waiting)} سفارش منتظر بررسی فیش است.")
    lines.append("\n<i>درصدها نسبت به دوره‌ی هم‌طول قبل تا همین ساعت است.</i>")
    return "\n".join(lines)


def stock_forecast(db, products):
    """اقلامی که موجودی‌شان ۳ یا کمتر است یا با سرعت فروش ۳۰ روز اخیر تا دو هفته تمام می‌شوند."""
    sold = {(r["product_id"], r["variant_id"] or 0): r["n"] for r in db.all(
        "SELECT i.product_id, i.variant_id, SUM(i.quantity) n FROM order_items i JOIN orders o ON o.id=i.order_id "
        "WHERE o.payment_status='approved' AND o.status!='cancelled' "
        "AND o.created_at >= datetime('now','-30 days') GROUP BY i.product_id, i.variant_id")}
    out = []
    for p in products:
        age = db.one("SELECT julianday('now')-julianday(created_at) d FROM products WHERE id=?", (p["id"],))["d"]
        window = min(30, max(7, age or 0))           # محصول تازه با ۳۰ روز کامل سنجیده نشود
        for v in p["variants"] or [None]:
            stock = v["stock"] if v else p["stock"]
            n = sold.get((p["id"], v["id"] if v else 0), 0)
            left = max(1 if stock else 0, int(stock * window / n)) if n else None
            if stock > 3 and (left is None or left > 14):
                continue
            need = max(0, math.ceil(n * 30 / window) - stock)
            out.append({"id": p["id"], "title": p["title"], "variant": v["title"] if v else "",
                        "stock": stock, "sold": n, "days": left, "need": need})
    # اول پرفروش‌های رو به اتمام، بعد بقیه بر اساس موجودی
    return sorted(out, key=lambda x: (x["days"] is None, x["days"] or 0, x["stock"]))


_NORM = (("ي", "ی"), ("ى", "ی"), ("ك", "ک"), ("\u200c", " "))


def norm(text):
    """یکسان‌سازی ی/ک عربی، نیم‌فاصله، ارقام فارسی و حروف انگلیسی."""
    text = str(text).translate(_EN)
    for a, b in _NORM:
        text = text.replace(a, b)
    return " ".join(text.split()).lower()


def _sql_norm(column):
    for a, b in _NORM:
        column = f"REPLACE({column},'{a}','{b}')"
    return f"LOWER({column})"


def search_rows(db, text):
    """شماره‌ی سفارش، موبایل (هر قالبی)، نام، @یوزرنیم، آیدی، نام کالا یا کد رهگیری."""
    q = norm(text).lstrip("#@")
    if not q:
        return []
    digits = q.replace(" ", "").replace("-", "").lstrip("+")
    phone = digits[-10:] if digits.isdigit() and len(digits) >= 10 else q
    esc = lambda v: "%" + v.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    like = esc(q)
    match = lambda col: f"{_sql_norm(col)} LIKE ? ESCAPE '\\'"
    # عدد کوتاه یعنی شماره‌ی سفارش؛ تکه‌ی موبایل فقط از ۴ رقم به بالا
    phone_like = esc(phone) if len(phone) >= 4 else ""
    sql = ("SELECT o.* FROM orders o LEFT JOIN users u ON u.user_id=o.user_id WHERE CAST(o.id AS TEXT)=? "
           f"OR CAST(o.user_id AS TEXT)=? OR (?<>'' AND {match('o.phone')}) OR {match('o.receiver_name')} "
           f"OR {match('u.username')} "
           f"OR EXISTS(SELECT 1 FROM order_items i WHERE i.order_id=o.id AND {match('i.product_title')}) "
           f"OR EXISTS(SELECT 1 FROM settings t WHERE t.key='tracking_'||o.id AND {match('t.value')}) "
           "ORDER BY (CAST(o.id AS TEXT)=?) DESC, o.id DESC LIMIT 8")
    name = like if not q.isdigit() else ""           # عدد در نام کالا نتیجه‌ی بی‌ربط می‌دهد
    return db.all(sql, (q, q, phone_like, phone_like, name or "", name or "", name or "",
                        like if len(q) >= 8 else "", q))


def search(db, text, rows=None):
    if not text.strip():
        return "چیزی برای جستجو نفرستادی."
    rows = search_rows(db, text) if rows is None else rows
    if not rows:
        return "سفارشی پیدا نشد."
    out = []
    for o in rows:
        items = db.all("SELECT product_title,variant_title,quantity FROM order_items WHERE order_id=? LIMIT 10", (o["id"],))
        goods = "، ".join(f"{i['product_title']} {i['variant_title']} ×{fa(i['quantity'])}" for i in items)
        code = db.setting(f"tracking_{o['id']}")
        out.append(f"🧾 <b>سفارش {fa(o['id'])}</b> — {fa(o['total'])} تومان\n"
                   f"👤 {html.escape(o['receiver_name'][:60])} | {html.escape(o['phone'][:20])}\n"
                   f"🆔 <code>{o['user_id']}</code>\n"
                   f"📍 {html.escape(o['address'][:120])}\n"
                   f"📦 {html.escape(goods[:200])}\n"
                   f"وضعیت: {o['status']} / {o['payment_status']}"
                   + (f"\n🚛 <code>{html.escape(code)}</code>" if code else ""))
    text = ""
    for block in out:                      # سقف پیام تلگرام؛ سفارش نصفه بریده نشود
        if len(text) + len(block) > 3800:
            break
        text += block + "\n\n"
    return text


def new_price(price, percent):
    value = price * (100 + percent) // 100
    return (value + 500) // 1000 * 1000 if value >= 1000 else value


def parse_price(db, text):
    """«10»، «-15٪» یا «کیف 10» (نام دسته یا بخشی از نام محصول). خروجی: (درصد، عنوان دامنه، شناسه‌ها)."""
    words = norm(text).replace("−", "-").replace("٪", " ").replace("%", " ").split()
    numbers = [w for w in words if w.lstrip("+-").isdecimal()]
    if not numbers:
        return None
    number = numbers[-1]
    words.remove(number)
    percent, scope = int(number), " ".join(words)
    if not -90 <= percent <= 500 or percent == 0:
        return None
    if not scope:
        return percent, "همه‌ی محصولات", None
    for c in db.all("SELECT id,title FROM categories"):
        if norm(c["title"]) == scope:
            ids_ = [r["id"] for r in db.all("SELECT id FROM products WHERE category_id=?", (c["id"],))]
            return percent, f"دسته‌ی «{c['title']}»", ids_
    ids_ = [r["id"] for r in db.all("SELECT id,title FROM products") if scope in norm(r["title"])]
    return percent, f"محصولات دارای «{scope}» در نام", ids_


def apply_prices(db, uid, percent, only=None):
    """تغییر قیمت محصولات (همه یا فهرست only). تأیید داخل همان تراکنش مصرف می‌شود تا دو بار اعمال نشود."""
    with db.transaction() as con:
        if con.execute("DELETE FROM chat_state WHERE user_id=? AND state='ap_confirm'", (uid,)).rowcount != 1:
            return None
        rows = con.execute("SELECT id,price,compare_price FROM products").fetchall()
        if only is not None:
            rows = [p for p in rows if p["id"] in set(only)]
        for p in rows:
            con.execute("UPDATE products SET price=?,compare_price=?,updated_at=CURRENT_TIMESTAMP WHERE id=?",
                        (new_price(p["price"], percent), new_price(p["compare_price"], percent), p["id"]))
        con.execute("INSERT INTO audit_log(actor_id,action,details) VALUES(?,'bulk_price',?)", (uid, str(percent)))
    return len(rows)


def unpaid_summary(db):
    return db.one(f"SELECT COUNT(*) c, COALESCE(SUM(total),0) s, "
                  f"COALESCE(SUM(payment_status='rejected'),0) r, COALESCE(SUM({_REMINDS}>0),0) again "
                  f"FROM orders WHERE {UNPAID}")


def remind_unpaid(db, bot, uid):
    """حداکثر دو یادآوری با فاصله‌ی ۲۴ ساعت؛ متن بر اساس وضعیت هر سفارش."""
    card, holder = db.setting("card_number"), db.setting("card_holder")
    sent = 0
    for o in db.all(f"SELECT id,user_id,total,payment_status,{_REMINDS} n FROM orders "
                    f"WHERE {UNPAID} ORDER BY total DESC, id LIMIT 30"):
        head = f"⏳ سفارش {fa(o['id'])} به مبلغ {fa(o['total'])} تومان"
        if o["payment_status"] == "rejected":
            text = head + "\nفیش قبلی تأیید نشد؛ لطفاً عکس واضح فیش درست را همین‌جا بفرست."
        else:
            text = head + " هنوز منتظر پرداخت است.\nاگر واریز کرده‌ای، عکس فیش را همین‌جا بفرست."
        if card:
            text += f"\n\n💳 {card}" + (f" — {holder}" if holder else "")
        if o["n"]:
            text += "\n\nاین آخرین یادآوری است."
        try:
            bot.send_message(o["user_id"], text, parse_mode="")
            sent += 1
        except Exception:
            pass
        db.execute("INSERT INTO audit_log(actor_id,action,object_id) VALUES(?,'pay_reminder',?)", (uid, o["id"]))
    return sent


def ids(db, key):
    return {int(x) for x in db.setting(key).split(",") if x.isdigit()}


def is_staff(db, uid):
    return int(uid) in ids(db, "staff_ids")


def toggle_id(db, key, target):
    current = ids(db, key)
    current ^= {target}
    db.set_setting(key, ",".join(map(str, sorted(current))))
    return target in current


def copy_product(db, pid):
    """کپی محصول با تنوع‌ها، عکس‌ها و برچسب‌ها؛ نسخه‌ی تازه مخفی است تا بعد از ویرایش فعال شود."""
    def insert(con, table, row, **change):
        data = {k: row[k] for k in row.keys() if k not in ("id", "created_at", "updated_at")}
        data.update(change)
        return con.execute(f"INSERT INTO {table} ({','.join(data)}) VALUES ({','.join('?' * len(data))})",
                           tuple(data.values())).lastrowid

    with db.transaction() as con:
        p = con.execute("SELECT * FROM products WHERE id=?", (pid,)).fetchone()
        if not p:
            return None
        new = insert(con, "products", p, title=p["title"] + " (کپی)", active=0)
        for table in ("variants", "product_images", "product_gift_tags"):
            for row in con.execute(f"SELECT * FROM {table} WHERE product_id=?", (pid,)).fetchall():
                insert(con, table, row, product_id=new)
    return new


def stock_list(db):
    out = []
    for p in db.all("SELECT id,title,stock FROM products ORDER BY id DESC LIMIT 30"):
        variants = db.all("SELECT title,stock FROM variants WHERE product_id=? AND active=1 ORDER BY id", (p["id"],))
        detail = "، ".join(f"{v['title'][:15]}: {fa(v['stock'])}" for v in variants) if variants else fa(p["stock"])
        out.append(f"<code>{p['id']}</code> {html.escape(p['title'][:30])} — {html.escape(detail[:80])}")
    while len("\n".join(out)) > 3200:        # تگ HTML نصفه بریده نشود
        out.pop()
    return "\n".join(out)


def set_stock(db, uid, text):
    """هر خط: «شماره [نام تنوع] مقدار». مقدار ساده جایگزین می‌شود؛ +۵ یا -۲ کم و زیاد می‌کند."""
    done, bad = 0, []
    for line in text.translate(_EN).replace("−", "-").splitlines()[:100]:
        parts = line.replace("#", "").split()
        if not parts:
            continue
        ok = len(parts) >= 2 and parts[0].isdecimal() and len(parts[0]) <= 7
        value = parts[-1]
        ok = ok and value.lstrip("+-").isdecimal() and len(value.lstrip("+-")) <= 7 and value.count("+") + value.count("-") <= 1
        if ok:
            pid, name = int(parts[0]), norm(" ".join(parts[1:-1]))
            variants = db.all("SELECT id,title FROM variants WHERE product_id=?", (pid,))
            table, target = "products", pid
            if variants:
                found = [v for v in variants if norm(v["title"]) == name] or \
                    [v for v in variants if name and name in norm(v["title"])]
                ok = bool(name) and len(found) == 1
                if ok:
                    table, target = "variants", found[0]["id"]
            else:
                ok = not name
        if ok:
            relative = value[0] in "+-"
            expr = "stock+?" if relative else "?"
            with db.transaction() as con:
                ok = con.execute(f"UPDATE {table} SET stock={expr} WHERE id=? AND {expr}>=0",
                                 (int(value), target, int(value))).rowcount == 1
                if ok:
                    con.execute("UPDATE products SET updated_at=CURRENT_TIMESTAMP WHERE id=?", (pid,))
                    con.execute("INSERT INTO audit_log(actor_id,action,object_id,details) VALUES(?,'bulk_stock',?,?)",
                                (uid, pid, line.strip()[:60]))
        if ok:
            done += 1
        else:
            bad.append(line.strip()[:30])
    return done, bad


def daily_tick(db, bot, owners, now=None):
    """اگر گزارش شبانه روشن باشد، بعد از ساعت ۲۲ به وقت ایران روزی یک بار فرستاده می‌شود."""
    now = now or datetime.now(timezone(timedelta(hours=3, minutes=30)))
    day = now.strftime("%Y-%m-%d")
    if db.setting("daily_report") == "0" or now.hour < 22 or db.setting("daily_sent") == day:
        return False
    db.set_setting("daily_sent", day)
    text = "🌙 <b>گزارش شبانه</b>\n" + report(db)
    for owner in owners:
        try:
            bot.send_message(owner, text, parse_mode="HTML")
        except Exception:
            pass
    return True


def daily_worker(db, bot, owners):
    while True:
        try:
            daily_tick(db, bot, owners)
        except Exception as e:
            print(f"daily report failed: {type(e).__name__}")
        time.sleep(300)


TEMPLATES = (
    ("📦 آماده شد", "سفارشت آماده شده و به‌زودی ارسال می‌شود."),
    ("🚚 ارسال شد", "سفارشت ارسال شد."),
    ("📍 نشانی", "لطفاً نشانی و شماره‌ی تماست را دوباره بفرست."),
    ("🌷 تشکر", "ممنون از خریدت 🌷"),
)


def customers(db, text="", limit=8):
    """مشتری‌ها به ترتیب آخرین سفارش؛ با نام، موبایل، @یوزرنیم، آیدی یا شماره‌ی سفارش فیلتر می‌شود."""
    q = text.strip().translate(_EN).lstrip("@#")
    like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    fields = ("u.first_name", "u.username", "u.phone", "o.receiver_name", "o.phone")
    where = " OR ".join(f"{f} LIKE ? ESCAPE '\\'" for f in fields)
    rows = db.all("SELECT u.user_id, u.first_name, u.username, MAX(o.id) last, MAX(o.receiver_name) receiver "
                  "FROM users u LEFT JOIN orders o ON o.user_id=u.user_id "
                  f"WHERE {where.replace('u.first_name', 'COALESCE(u.first_name, \'\')', 1)} "
                  "OR CAST(u.user_id AS TEXT)=? OR CAST(o.id AS TEXT)=? "
                  "GROUP BY u.user_id ORDER BY last DESC LIMIT ?", (like,) * len(fields) + (q, q, limit))
    out = []
    for r in rows:
        label = r["receiver"] or r["first_name"] or str(r["user_id"])
        if r["username"]:
            label += f" @{r['username']}"
        if r["last"]:
            label += f" · سفارش {fa(r['last'])}"
        out.append((r["user_id"], label[:60]))
    return out


def save_tracking(bot, db, types, oid, code):
    """کد را ثبت و برای خریدار می‌فرستد؛ متن نتیجه برای مدیر برمی‌گردد."""
    code = post.clean(code)
    order = db.one("SELECT user_id,status FROM orders WHERE id=?", (oid,))
    if not code or not order or order["status"] not in ("confirmed", "processing", "shipped"):
        return "❌ کد خالی است یا سفارش آماده‌ی ارسال نیست."
    db.set_setting(f"tracking_{oid}", code)
    link, markup = post.url(code), None
    text = f"🚛 کد رهگیری سفارش {fa(oid)}:\n<code>{html.escape(code)}</code>"
    if link:
        markup = types.InlineKeyboardMarkup()
        markup.add(types.InlineKeyboardButton("📮 پیگیری در سایت پست", url=link))
        text += "\n\nدکمه را بزن؛ سایت پست کد امنیتی و شماره موبایل می‌خواهد."
    try:
        bot.send_message(order["user_id"], text, reply_markup=markup, parse_mode="HTML")
    except Exception:
        return "⚠️ کد ثبت شد، اما پیام به خریدار نرسید."
    note = "" if link else "\nشبیه کد پست نبود، پس لینک پست برایش گذاشته نشد."
    return "✅ کد ثبت و برای خریدار ارسال شد." + note


def register(bot, db, is_admin, types, svc, owners):
    def kb(*buttons):
        k = types.InlineKeyboardMarkup(row_width=1)
        for label, data in buttons:
            k.add(types.InlineKeyboardButton(label, callback_data=data))
        return k

    def say(chat_id, text, markup=None):
        bot.send_message(chat_id, text, reply_markup=markup, parse_mode="HTML")

    def deliver(chat_id, target, text, photo=None):
        try:
            body = ("✉️ پیام فروشگاه:\n\n" + text)[:1000 if photo else 4000]
            if photo:
                bot.send_photo(target, photo, caption=body, parse_mode="")
            else:
                bot.send_message(target, body, parse_mode="")
            say(chat_id, "✅ فرستاده شد.", kb(("✉️ پیام دیگر به همین مشتری", f"ap:to:{target}")))
        except Exception:
            say(chat_id, "❌ نرسید؛ احتمالاً مشتری ربات را بسته است.")

    @bot.callback_query_handler(func=lambda c: (c.data or "").startswith("ap:"))
    def on_button(call):
        uid, chat_id = call.from_user.id, call.message.chat.id
        act, _, arg = call.data[3:].partition(":")
        if not (is_admin(uid) or (act in ("pending", "search") and is_staff(db, uid))):
            bot.answer_callback_query(call.id, "⛔ دسترسی نداری.", show_alert=True)
            return
        bot.answer_callback_query(call.id)
        if act == "code":
            db.set_state(uid, "ap_code", {"oid": int(arg)})
            say(chat_id, f"🚛 کد رهگیری سفارش {fa(arg)} را بفرست. لغو: /cancel")
        elif act == "msg":
            found = customers(db)
            db.set_state(uid, "ap_find", {})
            say(chat_id, "✉️ مشتری را انتخاب کن، یا نام، موبایل، @یوزرنیم یا شماره‌ی سفارشش را بفرست. لغو: /cancel",
                kb(*[(label, f"ap:to:{i}") for i, label in found]) if found else None)
        elif act == "to":
            db.set_state(uid, "ap_msgto", {"id": int(arg)})
            preview = "\n".join(f"{label}: {body}" for label, body in TEMPLATES)
            say(chat_id, f"متن یا عکس را بفرست، یا یکی از پیام‌های آماده را بزن (فوراً فرستاده می‌شود):\n\n{preview}",
                kb(*[(label, f"ap:tpl:{n}:{arg}") for n, (label, _) in enumerate(TEMPLATES)],
                   ("❌ انصراف", "ap:cancel")))
        elif act == "tpl":
            n, target = map(int, arg.split(":"))
            db.clear_state(uid)
            deliver(chat_id, target, TEMPLATES[n][1])
        elif act == "stock":
            db.set_state(uid, "ap_stock", {})
            say(chat_id, "📥 هر خط: شماره [نام تنوع] مقدار\n<code>12 30</code> موجودی بشود ۳۰\n"
                         "<code>12 +10</code> ده تا اضافه\n<code>15 قرمز -2</code> از تنوع قرمز دو تا کم\n"
                         "لغو: /cancel\n\n" + stock_list(db))
        elif act == "daily":
            on = db.setting("daily_report") == "0"
            db.set_setting("daily_report", "1" if on else "0")
            say(chat_id, "✅ گزارش شبانه روشن شد؛ هر شب بعد از ساعت ۲۲ می‌رسد." if on else "⛔ گزارش شبانه خاموش شد.",
                kb(("↩️ برگشت", "sh:a:menu:reports")))
        elif act == "block":
            db.set_state(uid, "ap_block", {})
            listed = "، ".join(map(str, sorted(ids(db, "blocked_ids")))) or "هیچ‌کس"
            say(chat_id, f"🚫 مسدودها: {listed}\n\nآیدی عددی مشتری را بفرست تا مسدود یا آزاد شود "
                         "(آیدی در نتیجه‌ی جستجوی سفارش هست). لغو: /cancel")
        elif act == "staff":
            db.set_state(uid, "ap_staff", {})
            listed = "، ".join(map(str, sorted(ids(db, "staff_ids")))) or "هیچ‌کس"
            say(chat_id, f"👥 ادمین‌های کمکی: {listed}\n\nآیدی عددی را بفرست تا اضافه یا حذف شود. "
                         "فقط فیش‌ها و جستجوی سفارش را دارد و با /staff وارد می‌شود. لغو: /cancel")
        elif act == "copylist":
            rows = db.all("SELECT id,title FROM products ORDER BY id DESC LIMIT 30")
            say(chat_id, "📑 کدام محصول کپی شود؟" if rows else "هنوز محصولی نداری.",
                kb(*[(r["title"][:40], f"ap:copy:{r['id']}") for r in rows]))
        elif act == "copy":
            new = copy_product(db, int(arg))
            say(chat_id, "محصول پیدا نشد." if new is None else
                "✅ کپی ساخته شد و فعلاً مخفی است؛ ویرایشش کن و بعد فعالش کن.",
                None if new is None else kb(("✏️ باز کردن نسخه‌ی کپی", f"sh:a:product:{new}")))
        elif act == "pending":
            rows = svc.pending_receipt_orders(limit=10)
            if not rows:
                say(chat_id, "✅ فیشی در انتظار بررسی نیست.")
            for o in rows:
                r = db.one("SELECT id,file_id FROM receipts WHERE order_id=? AND status='pending' ORDER BY id DESC LIMIT 1",
                           (o["id"],))
                if not r:
                    continue
                cap = (f"🧾 سفارش {fa(o['id'])}\nمبلغ: {fa(o['total'])} تومان\n"
                       f"گیرنده: {o['receiver_name']}\nتلفن: {o['phone']}\nنشانی: {o['address'][:600]}")
                k = types.InlineKeyboardMarkup()
                k.row(types.InlineKeyboardButton("✅ تایید", callback_data=f"sh:a:approve:{r['id']}"),
                      types.InlineKeyboardButton("❌ رد", callback_data=f"sh:a:reject:{r['id']}"))
                try:
                    bot.send_photo(chat_id, r["file_id"], caption=cap, reply_markup=k, parse_mode="")
                except Exception:          # فیش PDF است
                    bot.send_document(chat_id, r["file_id"], caption=cap, reply_markup=k, parse_mode="")
        elif act == "report":
            say(chat_id, report(db), kb(("↩️ برگشت", "sh:a:menu:reports")))
        elif act == "search":
            db.set_state(uid, "ap_search", {})
            say(chat_id, "🔎 شماره‌ی سفارش، موبایل یا نام گیرنده را بفرست. لغو: /cancel")
        elif act == "price":
            db.set_state(uid, "ap_price", {})
            say(chat_id, "💲 درصد تغییر را بفرست:\n<code>10</code> همه‌ی محصولات\n<code>-15 کیف</code> دسته‌ی «کیف» یا محصولاتی که «کیف» در نامشان است\nلغو: /cancel")
        elif act == "apply":
            st = db.get_state(uid) or {}
            data = st.get("data") or {}
            count = apply_prices(db, uid, int(data.get("percent", 0)), data.get("only"))
            say(chat_id, "⌛ این درخواست منقضی شده." if count is None else f"✅ قیمت {fa(count)} محصول تغییر کرد.",
                kb(("↩️ برگشت", "sh:a:menu:products")))
        elif act == "cancel":
            db.clear_state(uid)
            say(chat_id, "لغو شد.", kb(("↩️ پنل مدیریت", "sh:a:home")))
        elif act == "unpaid":
            r = unpaid_summary(db)
            text = f"⏳ سفارش‌های آماده‌ی یادآوری: {fa(r['c'])}"
            if r["c"]:
                text += (f"\nمبلغ معطل: {fa(r['s'])} تومان\nفیش ردشده: {fa(r['r'])} | "
                         f"نوبت دوم: {fa(r['again'])}\nاول سفارش‌های گران‌تر فرستاده می‌شوند.")
            say(chat_id, text, kb(("🔔 ارسال یادآوری (تا ۳۰ مورد)", "ap:remind")) if r["c"] else None)
        elif act == "remind":
            say(chat_id, f"✅ برای {fa(remind_unpaid(db, bot, uid))} سفارش یادآوری فرستاده شد.")

    @bot.message_handler(commands=["staff"], chat_types=["private"])
    def on_staff(message):
        if is_staff(db, message.from_user.id):
            db.clear_state(message.from_user.id)
            say(message.chat.id, "👥 پنل ادمین کمکی", kb(("🧾 فیش‌های جدید", "ap:pending"), ("🔎 جستجوی سفارش", "ap:search")))

    def waiting(m):
        uid = m.from_user.id
        if (m.text or "").startswith("/"):
            return False
        state = (db.get_state(uid) or {}).get("state")
        if is_admin(uid):
            return state in ("ap_search", "ap_price", "ap_block", "ap_staff", "ap_find", "ap_msgto", "ap_stock", "ap_code")
        return state == "ap_search" and is_staff(db, uid)

    def sending_photo(m):
        return is_admin(m.from_user.id) and (db.get_state(m.from_user.id) or {}).get("state") == "ap_msgto"

    @bot.message_handler(content_types=["photo"], chat_types=["private"], func=sending_photo)
    def on_photo(message):
        uid = message.from_user.id
        target = db.get_state(uid)["data"]["id"]
        db.clear_state(uid)
        deliver(message.chat.id, target, message.caption or "", message.photo[-1].file_id)

    @bot.message_handler(content_types=["text"], chat_types=["private"], func=waiting)
    def on_text(message):
        uid, chat_id = message.from_user.id, message.chat.id
        state = db.get_state(uid)["state"]
        if state == "ap_code":
            oid = db.get_state(uid)["data"]["oid"]
            db.clear_state(uid)
            say(chat_id, save_tracking(bot, db, types, oid, message.text), kb(("↩️ برگشت", "sh:a:menu:orders")))
            return
        if state == "ap_stock":
            db.clear_state(uid)
            done, bad = set_stock(db, uid, message.text)
            say(chat_id, f"✅ موجودی {fa(done)} محصول تغییر کرد." +
                (f"\nانجام نشد (خط اشتباه، نام تنوع نامشخص یا موجودی منفی): {html.escape(' | '.join(bad[:15]))}" if bad else ""),
                kb(("↩️ برگشت", "sh:a:menu:products")))
            return
        if state == "ap_find":
            found = customers(db, message.text)
            say(chat_id, "کدام مشتری؟" if found else "کسی پیدا نشد؛ دوباره بفرست. لغو: /cancel",
                kb(*[(label, f"ap:to:{i}") for i, label in found]) if found else None)
            return
        if state == "ap_msgto":
            target = db.get_state(uid)["data"]["id"]
            db.clear_state(uid)
            deliver(chat_id, target, message.text.strip())
            return
        if state in ("ap_block", "ap_staff"):
            raw = message.text.strip().translate(_EN)
            if not raw.isdigit() or int(raw) in owners:
                say(chat_id, "آیدی عددی معتبر بفرست (آیدی مدیر اصلی قبول نیست). لغو: /cancel")
                return
            db.clear_state(uid)
            added = toggle_id(db, "blocked_ids" if state == "ap_block" else "staff_ids", int(raw))
            what = "مسدود" if state == "ap_block" else "ادمین کمکی"
            say(chat_id, f"✅ {raw} " + (f"{what} شد." if added else f"از فهرست {what} حذف شد."),
                kb(("↩️ برگشت", "sh:a:menu:customers" if state == "ap_block" else "sh:a:menu:settings")))
            return
        if state == "ap_search":
            db.clear_state(uid)
            found_orders = search_rows(db, message.text)
            result = search(db, message.text, found_orders)
            buttons = [("🔎 جستجوی دوباره", "ap:search")]
            if is_admin(uid):
                people = {o["user_id"]: o["receiver_name"] for o in found_orders}
                buttons = ([(f"📂 سفارش {fa(o['id'])}", f"sh:a:order:{o['id']}") for o in found_orders[:4]]
                           + [(f"✉️ پیام به {label[:40]}", f"ap:to:{i}") for i, label in list(people.items())[:4]]
                           + buttons)
            say(chat_id, result, kb(*buttons))
            return
        parsed = parse_price(db, message.text)
        if not parsed:
            say(chat_id, "یک درصد بین -90 و 500 (غیر از صفر) بفرست؛ مثلاً 10 یا «-15 کیف». لغو: /cancel")
            return
        percent, scope, only = parsed
        rows = [p for p in db.all("SELECT id,title,price FROM products ORDER BY id DESC")
                if only is None or p["id"] in only]
        if not rows:
            say(chat_id, "محصولی با این نام یا دسته پیدا نشد؛ دوباره بفرست. لغو: /cancel")
            return
        preview = "\n".join(f"• {html.escape(p['title'][:40])}: {fa(p['price'])} ← {fa(new_price(p['price'], percent))}"
                            for p in rows[:5])
        db.set_state(uid, "ap_confirm", {"percent": percent, "only": only})
        say(chat_id, f"تغییر <b>{percent}٪</b> روی {html.escape(scope)} ({fa(len(rows))} محصول):\n{preview}\n\n"
                     "قیمت‌ها به نزدیک‌ترین هزار تومان گرد می‌شوند. اختلاف قیمت تنوع‌ها تغییر نمی‌کند.",
            kb(("✅ اعمال شود", "ap:apply"), ("❌ انصراف", "ap:cancel")))
