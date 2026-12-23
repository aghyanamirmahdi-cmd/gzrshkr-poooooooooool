# -*- coding: utf-8 -*-
"""جلوگیری از تزریق فرمول: متنی که با «=» شروع می‌شود در اکسل فقط متن بماند (بدون تغییر مقدار)."""


def neutralize(wb):
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for cell in row:
                if cell.data_type == "f":
                    cell.data_type = "s"
