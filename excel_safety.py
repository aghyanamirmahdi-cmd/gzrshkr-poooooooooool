# -*- coding: utf-8 -*-
"""جلوگیری از تزریق فرمول: متنی که با «=» شروع می‌شود در اکسل فقط متن بماند (بدون تغییر مقدار)."""
import re


_ILLEGAL = re.compile(r"[\000-\010\013\014\016-\037]")
_CELL_MAX = 32767


def _clean(value):
    return _ILLEGAL.sub("", value)[:_CELL_MAX] if isinstance(value, str) else value


def _guard_sheet(ws):
    append = ws.append
    ws.append = lambda row: append([_clean(v) for v in row] if isinstance(row, (list, tuple)) else row)
    return ws


def guard(wb):
    """یک نویسه‌ی کنترلی در اسم یا متن کاربر نباید کل بک‌آپ را از کار بیندازد (IllegalCharacterError)."""
    create = wb.create_sheet
    wb.create_sheet = lambda *a, **k: _guard_sheet(create(*a, **k))
    for ws in wb.worksheets:
        _guard_sheet(ws)
    return wb


def neutralize(wb):
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for cell in row:
                if cell.data_type == "f":
                    cell.data_type = "s"
