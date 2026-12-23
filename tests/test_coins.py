import sqlite3
import threading

import pytest

import coins
from exam_center import build_service


def make():
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.row_factory = sqlite3.Row
    lock = threading.Lock()
    build_service(conn, lock)
    conn.execute("CREATE TABLE wallet_tx (user_id INTEGER, amount INTEGER, kind TEXT, ref TEXT, created_at TEXT)")
    conn.execute("CREATE TABLE w (user_id INTEGER PRIMARY KEY, balance INTEGER)")
    conn.execute("INSERT INTO w VALUES (1, 10000)")
    return conn, lock


def apply_locked(cur, uid, delta, kind, ref, note, by):
    bal = cur.execute("SELECT balance FROM w WHERE user_id=?", (uid,)).fetchone()[0]
    if bal + delta < 0:
        raise ValueError("insufficient")
    cur.execute("UPDATE w SET balance=? WHERE user_id=?", (bal + delta, uid))
    cur.execute("INSERT INTO wallet_tx VALUES (?,?,?,?,?)", (uid, delta, kind, ref, "2026-12-23 10:00:00"))


def money_of(conn):
    return conn.execute("SELECT balance FROM w").fetchone()[0]


def put(conn, **values):
    conn.executemany("INSERT OR REPLACE INTO exam_settings VALUES (?,?)", [(k, str(v)) for k, v in values.items()])


def test_off_by_default():
    conn, lock = make()
    cfg = coins.load(conn, lock)
    assert (cfg.value, cfg.buy_price, cfg.sell_price) == (0, 0, 0)
    with pytest.raises(coins.CoinError):
        coins.save(conn, lock, "coin_sell_on", 1)          # بدون ارزش روشن نمی‌شود


def test_value_and_fee():
    conn, lock = make()
    coins.save(conn, lock, "coin_value", 500)
    coins.save(conn, lock, "coin_sell_fee", 10)
    coins.save(conn, lock, "coin_buy_on", 1)
    cfg = coins.save(conn, lock, "coin_sell_on", 1)
    assert (cfg.buy_price, cfg.sell_price) == (500, 450)
    for key, bad in (("coin_sell_fee", 101), ("coin_value", -1), ("nope", 1)):
        with pytest.raises(coins.CoinError):
            coins.save(conn, lock, key, bad)


@pytest.mark.parametrize("buy,sell,expected", [
    (500, 400, (500, 400)), (1000, 333, (1000, 330)), (500, 0, (500, 0)),
    (0, 300, (0, 300)), (200, 200, (200, 200)),
])
def test_v107_rates_carry_over(buy, sell, expected):
    conn, lock = make()
    put(conn, coin_buy=buy, coin_sell=sell)
    cfg = coins.load(conn, lock)
    assert (cfg.buy_price, cfg.sell_price) == expected
    cfg = coins.save(conn, lock, "coin_daily_sell", 7)     # بعد از اولین ذخیره هم همان می‌ماند
    assert (cfg.buy_price, cfg.sell_price, cfg.daily_sell) == expected + (7,)


def test_convert_and_history():
    conn, lock = make()
    put(conn, coin_value=100, coin_sell_fee=20, coin_buy_on=1, coin_sell_on=1, coin_daily_sell=5)
    today = "2026-12-23"
    assert coins.convert(conn, lock, apply_locked, today, 1, "buy", 10, 100) == 1000
    assert coins.convert(conn, lock, apply_locked, today, 1, "sell", 4, 80) == 320
    assert (coins.balance(conn, lock, 1), money_of(conn)) == (6, 9320)
    for direction, n, rate in (("sell", 2, 80), ("sell", 1, 90), ("buy", 1000, 100)):
        with pytest.raises(coins.CoinError):               # سقف روزانه، نرخ قدیمی، موجودی ناکافی
            coins.convert(conn, lock, apply_locked, today, 1, direction, n, rate)
    assert (coins.balance(conn, lock, 1), money_of(conn)) == (6, 9320)
    assert [(r[0], r[1], r[2]) for r in coins.history(conn, lock, 1)] == [(-4, 6, "sell"), (10, 10, "buy")]


def test_admin_adjust_is_logged_and_clamped():
    conn, lock = make()
    assert coins.adjust(conn, lock, 1, 5, by=9) == 5
    assert coins.adjust(conn, lock, 1, -99, by=9) == 0
    assert coins.adjust(conn, lock, 1, -1, by=9) == 0      # تغییر صفر ثبت نمی‌شود
    assert [r[0] for r in coins.history(conn, lock, 1)] == [-5, 5]
