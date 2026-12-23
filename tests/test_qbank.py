import io, json, sqlite3, threading, unittest, zipfile

from openpyxl import Workbook

from exam_center import build_service, qbank

T = qbank.TEXT_SAMPLE


class QBankTest(unittest.TestCase):
    def check(self, rows, n=2):
        ok, errs = qbank.validate(rows)
        self.assertEqual((len(ok), errs), (n, []))
        return ok

    def test_text(self):
        a, b = self.check(qbank.parse_text(T, {}))
        self.assertEqual((a["correct_index"], b["correct_index"], a["chapter_no"]), (1, 2, 4))

    def test_numbered(self):
        t = "فصل: ۲\n1. متن سوال شماره یک؟\n1) یک\n2) دو\n3) سه\n4) چهار\nپاسخ: ۳"
        self.assertEqual(self.check(qbank.parse_text(t, {}), 1)[0]["correct_index"], 2)

    def test_docx(self):
        ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
        body = "".join(f"<w:p><w:r><w:t>{x}</w:t></w:r></w:p>" for x in T.split("\n"))
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("word/document.xml", f'<w:document xmlns:w="{ns}"><w:body>{body}</w:body></w:document>')
        self.check(qbank.parse_file("a.docx", buf.getvalue(), {}))

    def test_xlsx_json_commit(self):
        wb, buf = Workbook(), io.BytesIO()
        wb.active.append(qbank.TEMPLATE_HEADER)
        wb.active.append(["متن سوال اکسل برای تست؟", "a1", "b1", "c1", "d1", 2, "", 5])
        wb.save(buf)
        rows = self.check(qbank.parse_file("a.xlsx", buf.getvalue(), {}), 1)
        js = [{"id": "X-001", "question": "متن سوال جیسون برای تست؟", "options": list("abcd"),
               "correct_option": 1, "chapter_no": 5}]
        rows += self.check(qbank.parse_file("a.json", json.dumps(js).encode(), {}), 1)
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        lock = threading.Lock()
        build_service(conn, lock)
        stats, new = qbank.commit(conn, lock, rows)
        self.assertEqual((stats["inserted"], len(new)), (2, 2))
        self.assertEqual(qbank.commit(conn, lock, rows)[1], [])
        self.assertEqual(qbank.deactivate(conn, lock, new), 2)
