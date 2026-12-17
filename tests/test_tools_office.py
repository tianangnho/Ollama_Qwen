# -*- coding: utf-8 -*-
"""
Test cho agent/tools_office.py (T4). Chạy từ thư mục app:
    python -m unittest tests.test_tools_office -v
Cần thư viện trong thu_vien/ (pip install --target thu_vien python-docx openpyxl reportlab pypdf).
Thiếu thư viện nào thì các test dùng nó được bỏ qua (skip), test 'thieu_thu_vien' vẫn chạy.
"""
import os
import shutil
import struct
import sys
import tempfile
import threading
import types
import unicodedata
import unittest
import zlib
from unittest import mock

THU_MUC_APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if THU_MUC_APP not in sys.path:
    sys.path.insert(0, THU_MUC_APP)
_TV = os.path.join(THU_MUC_APP, "thu_vien")
if os.path.isdir(_TV) and _TV not in sys.path:
    sys.path.insert(0, _TV)

from agent.kieu import Ctx, LoiTool  # noqa: E402

# safety.py do T2 viết; nếu chưa có thì dùng bản giả cục bộ (chỉ trong test).
try:
    from agent import safety  # noqa: F401
    SAFETY_THAT = True
except ImportError:
    SAFETY_THAT = False
    import agent

    def _duong_dan_an_toan(goc, p, *, ghi=False):
        goc = os.path.realpath(goc)
        tuyet = os.path.realpath(os.path.join(goc, p))
        try:
            trong = os.path.commonpath([goc, tuyet]) == goc
        except ValueError:
            trong = False
        if not trong:
            raise LoiTool("Đường dẫn ra ngoài thư mục làm việc: " + p, ma="bi_cam")
        return tuyet

    _gia = types.ModuleType("agent.safety")
    _gia.duong_dan_an_toan = _duong_dan_an_toan
    sys.modules["agent.safety"] = _gia
    agent.safety = _gia

from agent import tools_office  # noqa: E402


def _co(module):
    try:
        __import__(module)
        return True
    except ImportError:
        return False


CO_DOCX, CO_XLSX, CO_PDF, CO_PYPDF = _co("docx"), _co("openpyxl"), _co("reportlab"), _co("pypdf")
FONTS = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")

CHU_VIET = "Báo cáo tháng 12: Nguyễn Văn Ánh, Đặng Thị Hường — ưu tiên, kỹ thuật, Ở ặ ỵ Ỹ ữ ừ ộ ẫ"
CHU_VIET_2 = "Công ty Dệt nhuộm Phú Long đề nghị điều chỉnh sản lượng quý IV."


def _tao_png(duong_dan, rong=40, cao=20):
    """PNG RGB nhỏ bằng stdlib."""
    def chunk(loai, du_lieu):
        return struct.pack(">I", len(du_lieu)) + loai + du_lieu + struct.pack(">I", zlib.crc32(loai + du_lieu) & 0xFFFFFFFF)
    tho = b"".join(b"\x00" + bytes([200, 30, 30]) * rong for _ in range(cao))
    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", rong, cao, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(tho)) + chunk(b"IEND", b""))
    with open(duong_dan, "wb") as f:
        f.write(png)


def _nfc(s):
    return unicodedata.normalize("NFC", s or "")


class CoSo(unittest.TestCase):
    def setUp(self):
        self.ngoai = tempfile.mkdtemp(prefix="t4_")
        self.goc = os.path.realpath(os.path.join(self.ngoai, "ws"))
        os.makedirs(self.goc)
        self.ctx = Ctx(run_id="test", goc=self.goc, dung=threading.Event())
        self.tools = {t.ten: t for t in tools_office.lay_tools()}

    def tearDown(self):
        shutil.rmtree(self.ngoai, ignore_errors=True)

    def chay(self, ten, args):
        return self.tools[ten].ham(args, self.ctx)

    def p(self, ten):
        return os.path.join(self.goc, ten)


class TestDangKy(CoSo):
    def test_danh_sach_tool(self):
        import json
        tools = tools_office.lay_tools()
        ten = [t.ten for t in tools]
        self.assertEqual(sorted(ten), sorted(["tao_docx", "doc_docx", "tao_xlsx", "doc_xlsx", "sua_xlsx",
                                              "tao_pdf", "doc_pdf"]))
        nhom = {t.ten: t.nhom for t in tools}
        for t in ("tao_docx", "tao_xlsx", "sua_xlsx", "tao_pdf"):
            self.assertEqual(nhom[t], "ghi")
        for t in ("doc_docx", "doc_xlsx", "doc_pdf"):
            self.assertEqual(nhom[t], "doc")
        tv = {t.ten: t.thu_vien for t in tools}
        self.assertEqual(tv["tao_docx"], ["docx"])
        self.assertEqual(tv["doc_docx"], ["docx"])
        self.assertEqual(tv["sua_xlsx"], ["openpyxl"])
        self.assertEqual(tv["tao_pdf"], ["reportlab"])
        self.assertEqual(tv["doc_pdf"], ["pypdf"])
        for t in tools:
            s = t.schema_ollama()
            json.dumps(s, ensure_ascii=False)
            self.assertEqual(s["function"]["parameters"]["type"], "object")
            if t.ten in ("tao_docx", "tao_xlsx", "tao_pdf"):  # được phép bỏ trống: tool tự đặt tên file
                self.assertNotIn("duong_dan", s["function"]["parameters"]["required"])
            else:
                self.assertIn("duong_dan", s["function"]["parameters"]["required"])
            self.assertTrue(t.mo_ta)

    def test_thieu_thu_vien(self):
        with mock.patch.dict(sys.modules, {"docx": None, "openpyxl": None, "reportlab": None, "pypdf": None}):
            for ten, args in (("tao_docx", {"duong_dan": "a.docx", "noi_dung": ["x"]}),
                              ("doc_docx", {"duong_dan": "a.docx"}),
                              ("tao_xlsx", {"duong_dan": "a.xlsx", "sheets": [{"ten": "S", "hang": [[1]]}]}),
                              ("tao_pdf", {"duong_dan": "a.pdf", "noi_dung": ["x"]}),
                              ("doc_pdf", {"duong_dan": "a.pdf"})):
                kq = self.chay(ten, args)
                self.assertFalse(kq["ok"], ten)
                self.assertEqual(kq["ma"], "thieu_thu_vien", ten)
                self.assertIn("Cài thư viện", kq["loi"])

    def test_chuan_hoa_khoi(self):
        cb = []
        k = tools_office._chuan_hoa_khoi("Xin chào bạn.", cb)
        self.assertEqual(k, [{"loai": "doan", "chu": "Xin chào bạn."}])
        k = tools_office._chuan_hoa_khoi({"chu": "Một đoạn"}, cb)
        self.assertEqual(k[0]["loai"], "doan")
        k = tools_office._chuan_hoa_khoi([{"chu": "Tiêu đề", "cap": 2}, {"type": "paragraph", "text": "abc"},
                                          {"items": ["a", "b"]}, {"rows": [["x", "y"], ["1"]]},
                                          {"loai": "page_break"}, "đoạn chuỗi"], cb)
        self.assertEqual([x["loai"] for x in k], ["tieu_de", "doan", "danh_sach", "bang", "ngat_trang", "doan"])
        self.assertEqual(k[0]["cap"], 2)
        self.assertEqual(k[3]["hang"], [["x", "y"], ["1", ""]])  # đệm đủ cột
        md = "# Tiêu đề\n\nĐoạn một\ndòng hai\n\n- a\n- b\n\n1. x\n2. y\n\n| A | B |\n|---|---|\n| 1 | 2 |"
        k = tools_office._chuan_hoa_khoi(md, cb)
        self.assertEqual([x["loai"] for x in k], ["tieu_de", "doan", "danh_sach", "danh_sach", "bang"])
        self.assertEqual(k[1]["chu"], "Đoạn một\ndòng hai")
        self.assertFalse(k[2]["co_so"])
        self.assertTrue(k[3]["co_so"])
        self.assertEqual(k[4]["hang"], [["A", "B"], ["1", "2"]])
        # chuỗi JSON (model gửi list dạng chuỗi)
        k = tools_office._chuan_hoa_khoi('[{"loai":"doan","chu":"j"}]', cb)
        self.assertEqual(k, [{"loai": "doan", "chu": "j", "dam": False, "nghieng": False, "can_le": "trai"}])

    def test_phan_trang(self):
        f = tools_office._phan_trang
        self.assertEqual(f(None, 10), [1, 2, 3])
        self.assertEqual(f("2", 10), [2])
        self.assertEqual(f("1,4-6", 10), [1, 4, 5, 6])
        self.assertEqual(f("tat_ca", 3), [1, 2, 3])
        self.assertEqual(f("8-", 9), [8, 9])
        self.assertEqual(f("1-3", 2), [1, 2])
        self.assertEqual(f(2, 5), [2])


@unittest.skipUnless(CO_DOCX, "chưa cài python-docx")
class TestDocx(CoSo):
    def test_tao_va_doc_lai(self):
        import docx
        from docx.oxml.ns import qn
        _tao_png(self.p("hinh.png"))
        kq = self.chay("tao_docx", {
            "duong_dan": "bao_cao.docx", "tieu_de": "Báo cáo tổng hợp",
            "noi_dung": [
                {"loai": "tieu_de", "cap": 1, "chu": "Phần 1: Tổng quan"},
                {"loai": "doan", "chu": CHU_VIET, "can_le": "deu"},
                {"loai": "doan", "chu": "Chữ **đậm giữa câu** và thường", "nghieng": True},
                {"loai": "danh_sach", "muc": ["Mục một", "Mục hai"]},
                {"loai": "danh_sach", "muc": ["Bước một", "Bước hai"], "co_so": True},
                {"loai": "bang", "hang": [["Tên", "Số lượng"], ["Áo sơ mi", "30"], ["Quần âu", "12"]]},
                {"loai": "anh", "duong_dan": "hinh.png", "rong_cm": 5},
                {"loai": "ngat_trang"},
                {"loai": "doan", "chu": "日本語のテスト " + CHU_VIET_2},
            ]})
        self.assertTrue(kq["ok"], kq)
        self.assertEqual(kq["files"], ["bao_cao.docx"])
        self.assertIn("bao_cao.docx", kq["ketqua"])

        d = docx.Document(self.p("bao_cao.docx"))
        cac_doan = [p.text for p in d.paragraphs]
        self.assertEqual(d.paragraphs[0].text, "Báo cáo tổng hợp")
        self.assertEqual(d.paragraphs[0].style.name, "Title")
        self.assertIn("Phần 1: Tổng quan", cac_doan)
        self.assertIn(CHU_VIET, cac_doan)
        self.assertIn("日本語のテスト " + CHU_VIET_2, cac_doan)
        self.assertIn("Chữ đậm giữa câu và thường", cac_doan)
        p_dam = [p for p in d.paragraphs if p.text.startswith("Chữ ")][0]
        self.assertTrue(any(r.bold and r.text == "đậm giữa câu" for r in p_dam.runs))
        self.assertTrue(all(r.italic for r in p_dam.runs))
        self.assertEqual(d.styles["Normal"].font.name, "Calibri")
        self.assertEqual(d.styles["Normal"].font.size.pt, 11)
        # danh sách
        kieu = {p.text: p.style.name for p in d.paragraphs}
        self.assertEqual(kieu["Mục một"], "List Bullet")
        self.assertEqual(kieu["Bước hai"], "List Number")
        # bảng
        self.assertEqual(len(d.tables), 1)
        self.assertEqual(d.tables[0].cell(1, 0).text, "Áo sơ mi")
        self.assertTrue(d.tables[0].cell(0, 0).paragraphs[0].runs[0].bold)
        # ảnh + ngắt trang
        self.assertEqual(len(d.inline_shapes), 1)
        self.assertAlmostEqual(d.inline_shapes[0].width.cm, 5, places=1)
        ngat = d.element.body.findall(".//" + qn("w:br"))
        self.assertTrue(any(b.get(qn("w:type")) == "page" for b in ngat))

        # doc_docx
        kq = self.chay("doc_docx", {"duong_dan": "bao_cao.docx"})
        self.assertTrue(kq["ok"], kq)
        t = kq["ketqua"]
        self.assertIn("# Báo cáo tổng hợp", t)
        self.assertIn("# Phần 1: Tổng quan", t)
        self.assertIn(CHU_VIET, t)
        self.assertIn("Tên | Số lượng", t)
        self.assertIn("Áo sơ mi | 30", t)
        self.assertIn("- Mục một", t)
        self.assertIn("[ảnh]", t)
        # thứ tự: bảng nằm sau danh sách, trước chữ Nhật
        self.assertLess(t.index("Bước hai"), t.index("Áo sơ mi"))
        self.assertLess(t.index("Áo sơ mi"), t.index("日本語"))

    def test_danh_sach_so_bat_dau_lai(self):
        import docx
        from docx.oxml.ns import qn
        kq = self.chay("tao_docx", {"duong_dan": "ds.docx", "noi_dung": [
            {"loai": "danh_sach", "muc": ["a1", "a2"], "co_so": True},
            {"loai": "doan", "chu": "giữa"},
            {"loai": "danh_sach", "muc": ["b1"], "co_so": True}]})
        self.assertTrue(kq["ok"], kq)
        d = docx.Document(self.p("ds.docx"))
        num = {}
        for p in d.paragraphs:
            n = p._p.find(".//" + qn("w:numId"))
            if n is not None:
                num[p.text] = n.get(qn("w:val"))
        self.assertEqual(num["a1"], num["a2"])
        self.assertNotEqual(num["a1"], num["b1"])

    def test_dung_thu_tham_so(self):
        import docx
        # noi_dung là chuỗi, thiếu đuôi .docx
        kq = self.chay("tao_docx", {"duong_dan": "don_xin_nghi", "noi_dung": "Kính gửi: Ban Giám đốc\n\nTôi xin nghỉ 2 ngày."})
        self.assertTrue(kq["ok"], kq)
        self.assertEqual(kq["files"], ["don_xin_nghi.docx"])
        t = [p.text for p in docx.Document(self.p("don_xin_nghi.docx")).paragraphs]
        self.assertEqual(t, ["Kính gửi: Ban Giám đốc", "Tôi xin nghỉ 2 ngày."])
        # dict thiếu 'loai'; đuôi sai; tham số dạng chuỗi JSON; thư mục con
        kq = self.chay("tao_docx", '{"duong_dan": "thu_muc_con/thu.doc", "noi_dung": [{"chu": "Đoạn không có loai"}, "chuỗi lẻ"]}')
        self.assertTrue(kq["ok"], kq)
        self.assertEqual(kq["files"], ["thu_muc_con/thu.docx"])
        self.assertIn("đổi đuôi", kq["ketqua"])
        t = [p.text for p in docx.Document(self.p("thu_muc_con/thu.docx")).paragraphs]
        self.assertEqual(t, ["Đoạn không có loai", "chuỗi lẻ"])
        # ảnh không tồn tại -> bỏ qua, có lưu ý, vẫn tạo file
        kq = self.chay("tao_docx", {"duong_dan": "a.docx", "noi_dung": [{"loai": "anh", "duong_dan": "khong_co.png"}, "x"]})
        self.assertTrue(kq["ok"], kq)
        self.assertIn("không thấy ảnh", kq["ketqua"])
        # rỗng -> lỗi tham số
        kq = self.chay("tao_docx", {"duong_dan": "rong.docx", "noi_dung": []})
        self.assertFalse(kq["ok"])
        self.assertEqual(kq["ma"], "tham_so")
        # thiếu duong_dan -> tự đặt tên theo tiêu đề (model nhỏ hay bỏ trống)
        kq = self.chay("tao_docx", {"tieu_de": "Đơn xin nghỉ phép", "noi_dung": ["x"]})
        self.assertTrue(kq["ok"], kq)
        self.assertRegex(kq["files"][0], r"^don_xin_nghi_phep_\d{6}\.docx$")

    def test_ghi_de_va_khong_tim_thay(self):
        self.assertTrue(self.chay("tao_docx", {"duong_dan": "x.docx", "noi_dung": ["một"]})["ok"])
        kq = self.chay("tao_docx", {"duong_dan": "x.docx", "noi_dung": ["hai"]})
        self.assertIn("ghi đè", kq["ketqua"])
        self.assertIn("hai", self.chay("doc_docx", {"duong_dan": "x.docx"})["ketqua"])
        self.assertEqual([f for f in os.listdir(self.goc) if f.startswith("~tam")], [])
        kq = self.chay("doc_docx", {"duong_dan": "khong_co.docx"})
        self.assertFalse(kq["ok"])
        self.assertEqual(kq["ma"], "khong_tim_thay")


@unittest.skipUnless(CO_XLSX, "chưa cài openpyxl")
class TestXlsx(CoSo):
    def tao_mau(self):
        return self.chay("tao_xlsx", {"duong_dan": "luong.xlsx", "sheets": [
            {"ten": "Lương tháng 12", "hang": [["Họ tên", "Lương", "Ghi chú"],
                                              ["Nguyễn Văn Ánh", 12000000, "Trưởng phòng"],
                                              ["Đặng Thị Hường", "9500000", "0123"],
                                              ["Tổng", "=SUM(B2:B3)", None]],
             "do_rong_cot": {"A": 25}},
            {"ten": "Tên/sheet:quá*dài[có ký tự cấm] vượt ba mươi mốt", "hang": [["x"], [1.5]]}]})

    def test_tao_va_doc_lai(self):
        import openpyxl
        kq = self.tao_mau()
        self.assertTrue(kq["ok"], kq)
        self.assertEqual(kq["files"], ["luong.xlsx"])
        wb = openpyxl.load_workbook(self.p("luong.xlsx"))
        self.assertEqual(wb.sheetnames[0], "Lương tháng 12")
        ten2 = wb.sheetnames[1]
        self.assertLessEqual(len(ten2), 31)
        for ch in "[]:*?/\\":
            self.assertNotIn(ch, ten2)
        ws = wb["Lương tháng 12"]
        self.assertEqual(ws["A2"].value, "Nguyễn Văn Ánh")
        self.assertEqual(ws["B2"].value, 12000000)
        self.assertEqual(ws["B3"].value, 9500000)          # chuỗi số -> số
        self.assertIsInstance(ws["B3"].value, int)
        self.assertEqual(ws["C3"].value, "0123")           # số 0 đầu giữ là chữ
        self.assertEqual(ws["B4"].value, "=SUM(B2:B3)")
        self.assertTrue(ws["A1"].font.bold)
        self.assertEqual(ws.freeze_panes, "A2")
        self.assertEqual(ws.column_dimensions["A"].width, 25)
        self.assertEqual(wb[ten2]["A2"].value, 1.5)

        kq = self.chay("doc_xlsx", {"duong_dan": "luong.xlsx", "sheet": "lương tháng 12"})
        self.assertTrue(kq["ok"], kq)
        t = kq["ketqua"]
        self.assertIn("Nguyễn Văn Ánh\t12000000", t)
        self.assertIn("=SUM(B2:B3)", t)
        self.assertIn("#\tA\tB\tC", t)
        self.assertIn("4\tTổng", t)
        kq = self.chay("doc_xlsx", {"duong_dan": "luong.xlsx"})
        self.assertIn("2 sheet", kq["ketqua"])
        kq = self.chay("doc_xlsx", {"duong_dan": "luong.xlsx", "sheet": "Không có"})
        self.assertFalse(kq["ok"])
        self.assertIn("Lương tháng 12", kq["loi"])
        kq = self.chay("doc_xlsx", {"duong_dan": "luong.xlsx", "sheet": "Lương tháng 12", "toi_da_dong": 2})
        self.assertIn("còn 2 hàng", kq["ketqua"])

    def test_gia_tri_da_tinh(self):
        """File có giá trị cache (như Excel lưu) thì doc_xlsx hiện cả giá trị lẫn công thức."""
        import re
        import zipfile
        self.assertTrue(self.tao_mau()["ok"])
        # Giả lập Excel đã tính và lưu: chèn <v>21500000</v> sau công thức trong XML của sheet 1.
        goc, moi = self.p("luong.xlsx"), self.p("da_tinh.xlsx")
        with zipfile.ZipFile(goc) as zi, zipfile.ZipFile(moi, "w", zipfile.ZIP_DEFLATED) as zo:
            for it in zi.infolist():
                du_lieu = zi.read(it.filename)
                if it.filename == "xl/worksheets/sheet1.xml":
                    s = du_lieu.decode("utf-8")
                    s, n = re.subn(r"(<f>SUM\(B2:B3\)</f>)(<v\s*/>|<v></v>)?", r"\1<v>21500000</v>", s)
                    self.assertEqual(n, 1)
                    du_lieu = s.encode("utf-8")
                zo.writestr(it, du_lieu)
        kq = self.chay("doc_xlsx", {"duong_dan": "da_tinh.xlsx", "sheet": "Lương tháng 12"})
        self.assertTrue(kq["ok"], kq)
        self.assertIn("4\tTổng\t21500000 ⟨=SUM(B2:B3)⟩", kq["ketqua"])

    def test_sua_xlsx(self):
        import openpyxl
        self.assertTrue(self.tao_mau()["ok"])
        kq = self.chay("sua_xlsx", {"duong_dan": "luong.xlsx", "sheet": "Lương tháng 12",
                                    "o": {"B2": 13000000, "c2": "Đã tăng lương", "B5": "=AVERAGE(B2;B3)",
                                          "XYZ": 1}})
        self.assertTrue(kq["ok"], kq)
        self.assertEqual(kq["files"], ["luong.xlsx"])
        self.assertIn("XYZ", kq["ketqua"])
        wb = openpyxl.load_workbook(self.p("luong.xlsx"))
        ws = wb["Lương tháng 12"]
        self.assertEqual(ws["B2"].value, 13000000)
        self.assertEqual(ws["C2"].value, "Đã tăng lương")
        self.assertEqual(ws["B5"].value, "=AVERAGE(B2,B3)")    # ';' -> ','
        self.assertEqual(ws["B4"].value, "=SUM(B2:B3)")        # phần còn lại giữ nguyên
        self.assertEqual(ws["A3"].value, "Đặng Thị Hường")
        self.assertEqual(len(wb.sheetnames), 2)
        self.assertEqual(ws.column_dimensions["A"].width, 25)
        # sheet mới + dạng list
        kq = self.chay("sua_xlsx", {"duong_dan": "luong.xlsx", "sheet": "Mới", "o": [["A1", "chào"]]})
        self.assertTrue(kq["ok"], kq)
        self.assertEqual(openpyxl.load_workbook(self.p("luong.xlsx"))["Mới"]["A1"].value, "chào")
        # file mới
        kq = self.chay("sua_xlsx", {"duong_dan": "moi.xlsx", "sheet": "S1", "o": {"A1": 5}})
        self.assertTrue(kq["ok"], kq)
        self.assertEqual(openpyxl.load_workbook(self.p("moi.xlsx")).sheetnames, ["S1"])
        kq = self.chay("sua_xlsx", {"duong_dan": "luong.xlsx", "sheet": "S", "o": {"???": 1}})
        self.assertFalse(kq["ok"])

    def test_dung_thu_tham_so(self):
        import openpyxl
        # thiếu 'sheets', có 'hang'; hàng là dict
        kq = self.chay("tao_xlsx", {"duong_dan": "a", "hang": [{"Tên": "A", "SL": 3}, {"Tên": "B", "SL": 4}]})
        self.assertTrue(kq["ok"], kq)
        ws = openpyxl.load_workbook(self.p("a.xlsx")).active
        self.assertEqual([c.value for c in ws[1]], ["Tên", "SL"])
        self.assertEqual(ws["B3"].value, 4)
        # sheets là dict {tên: hàng}
        kq = self.chay("tao_xlsx", {"duong_dan": "b.xlsx", "sheets": {"Một": [[1, 2]], "Hai": [["x"]]}})
        self.assertTrue(kq["ok"], kq)
        self.assertEqual(openpyxl.load_workbook(self.p("b.xlsx")).sheetnames, ["Một", "Hai"])
        kq = self.chay("tao_xlsx", {"duong_dan": "c.xlsx"})
        self.assertEqual(kq["ma"], "tham_so")


@unittest.skipUnless(CO_PDF and CO_PYPDF, "chưa cài reportlab/pypdf")
class TestPdf(CoSo):
    def fonts_nhung(self, duong_dan):
        """{BaseFont: có FontFile2 (nhúng)?} của mọi font trong PDF."""
        import pypdf
        kq = {}
        for trang in pypdf.PdfReader(duong_dan).pages:
            fonts = (trang.get("/Resources") or {}).get("/Font") or {}
            for _, f in fonts.items():
                f = f.get_object()
                base = str(f.get("/BaseFont"))
                desc = f.get("/FontDescriptor")
                if desc is None and f.get("/DescendantFonts"):
                    desc = f["/DescendantFonts"][0].get_object().get("/FontDescriptor")
                desc = desc.get_object() if desc is not None else {}
                kq[base] = any(k in desc for k in ("/FontFile2", "/FontFile", "/FontFile3"))
        return kq

    @unittest.skipUnless(os.path.isfile(os.path.join(FONTS, "arial.ttf")), "máy không có arial.ttf")
    def test_tao_va_doc_lai_tieng_viet(self):
        import pypdf
        _tao_png(self.p("hinh.png"), 80, 40)
        kq = self.chay("tao_pdf", {
            "duong_dan": "bao_cao.pdf", "tieu_de": "Báo cáo sản xuất",
            "noi_dung": [
                {"loai": "tieu_de", "cap": 2, "chu": "Tình hình đơn hàng"},
                {"loai": "doan", "chu": CHU_VIET, "can_le": "deu"},
                {"loai": "doan", "chu": "Dòng **đậm** <thẻ> & ký tự đặc biệt", "nghieng": True},
                {"loai": "danh_sach", "muc": ["Nhuộm vải cotton", "Kiểm tra độ bền màu"]},
                {"loai": "danh_sach", "muc": ["Bước một", "Bước hai"], "co_so": True},
                {"loai": "bang", "hang": [["Mặt hàng", "Số lượng"], ["Vải lụa tơ tằm", "1.250"]]},
                {"loai": "anh", "duong_dan": "hinh.png", "rong_cm": 4},
                {"loai": "ngat_trang"},
                {"loai": "doan", "chu": CHU_VIET_2},
            ]})
        self.assertTrue(kq["ok"], kq)
        self.assertEqual(kq["files"], ["bao_cao.pdf"])
        self.assertIn("2 trang", kq["ketqua"])
        self.assertIn("Arial", kq["ketqua"])

        rd = pypdf.PdfReader(self.p("bao_cao.pdf"))
        self.assertEqual(len(rd.pages), 2)
        self.assertAlmostEqual(float(rd.pages[0].mediabox.width), 595.27, delta=1)   # A4
        t1 = _nfc(rd.pages[0].extract_text())
        t2 = _nfc(rd.pages[1].extract_text())
        gop = lambda s: " ".join(s.split())  # noqa: E731  (bỏ xuống dòng do ngắt dòng tự động)
        self.assertIn("Báo cáo sản xuất", t1)
        self.assertIn("Tình hình đơn hàng", t1)
        for tu in CHU_VIET.replace(",", " ").replace(":", " ").split():
            self.assertIn(tu, t1, "thiếu/lỗi dấu chữ: " + tu)
        self.assertIn("<thẻ> & ký tự đặc biệt", gop(t1))
        self.assertIn("Kiểm tra độ bền màu", t1)
        self.assertIn("Vải lụa tơ tằm", t1)
        self.assertIn(_nfc(CHU_VIET_2), gop(t2))
        self.assertIn("Trang 2", t2)
        # font Arial được NHÚNG (không phải Helvetica chuẩn)
        fonts = self.fonts_nhung(self.p("bao_cao.pdf"))
        arial = {k: v for k, v in fonts.items() if "Arial" in k}
        self.assertTrue(arial, fonts)
        self.assertTrue(all(arial.values()), fonts)
        self.assertFalse(any("Helvetica" in k for k in fonts), fonts)
        # có ảnh
        self.assertTrue(any("/XObject" in (p.get("/Resources") or {}) for p in rd.pages))

        kq = self.chay("doc_pdf", {"duong_dan": "bao_cao.pdf"})
        self.assertTrue(kq["ok"], kq)
        self.assertIn("PDF 2 trang", kq["ketqua"])
        self.assertIn("--- Trang 2 ---", kq["ketqua"])
        self.assertIn("Tình hình đơn hàng", _nfc(kq["ketqua"]))
        kq = self.chay("doc_pdf", {"duong_dan": "bao_cao.pdf", "trang": "2"})
        self.assertNotIn("--- Trang 1 ---", kq["ketqua"])
        kq = self.chay("doc_pdf", {"duong_dan": "bao_cao.pdf", "trang": "9"})
        self.assertFalse(kq["ok"])

    @unittest.skipUnless(os.path.isfile(os.path.join(FONTS, "meiryo.ttc"))
                         or os.path.isfile(os.path.join(FONTS, "msgothic.ttc")), "máy không có font Nhật")
    def test_chu_nhat(self):
        import pypdf
        kq = self.chay("tao_pdf", {"duong_dan": "nhat.pdf", "noi_dung": ["日本語のテスト và tiếng Việt có dấu"]})
        self.assertTrue(kq["ok"], kq)
        t = _nfc(pypdf.PdfReader(self.p("nhat.pdf")).pages[0].extract_text())
        self.assertIn("日本語のテスト", t)
        self.assertIn("tiếng Việt có dấu", t)

    def test_dung_thu_tham_so(self):
        import pypdf
        kq = self.chay("tao_pdf", {"duong_dan": "md", "noi_dung": "# Tiêu đề\n\nĐoạn văn.\n\n- một\n- hai"})
        self.assertTrue(kq["ok"], kq)
        self.assertEqual(kq["files"], ["md.pdf"])
        t = _nfc(pypdf.PdfReader(self.p("md.pdf")).pages[0].extract_text())
        self.assertIn("Tiêu đề", t)
        self.assertIn("hai", t)
        kq = self.chay("tao_pdf", {"duong_dan": "x.pdf", "noi_dung": [{"chu": "không loai"}]})
        self.assertTrue(kq["ok"], kq)

    def test_doc_pdf_loi(self):
        import logging
        with open(self.p("hong.pdf"), "wb") as f:
            f.write(b"khong phai pdf")
        lg = logging.getLogger("pypdf")
        muc_cu = lg.level
        lg.setLevel(logging.CRITICAL)  # pypdf in cảnh báo 'invalid pdf header' ra stderr
        try:
            kq = self.chay("doc_pdf", {"duong_dan": "hong.pdf"})
        finally:
            lg.setLevel(muc_cu)
        self.assertFalse(kq["ok"])
        self.assertIn("Không mở được PDF", kq["loi"])
        kq = self.chay("doc_pdf", {"duong_dan": "a.txt"})
        self.assertFalse(kq["ok"])


class TestDuongDan(CoSo):
    """Đường dẫn thoát ra ngoài thư mục làm việc phải bị chặn (ma='bi_cam'), không tạo file bên ngoài."""

    def test_thoat_ngoai(self):
        ngoai_abs = os.path.join(self.ngoai, "ngoai.docx")
        for ten, args in (
                ("tao_docx", {"duong_dan": "../ngoai.docx", "noi_dung": ["x"]}),
                ("tao_docx", {"duong_dan": ngoai_abs, "noi_dung": ["x"]}),
                ("tao_docx", {"duong_dan": "thu_muc_con/../../ngoai.docx", "noi_dung": ["x"]}),
                ("tao_xlsx", {"duong_dan": "..\\ngoai.xlsx", "sheets": [{"ten": "a", "hang": [[1]]}]}),
                ("sua_xlsx", {"duong_dan": "../ngoai.xlsx", "sheet": "a", "o": {"A1": 1}}),
                ("tao_pdf", {"duong_dan": "../ngoai.pdf", "noi_dung": ["x"]}),
                ("doc_docx", {"duong_dan": "../ngoai.docx"}),
                ("doc_xlsx", {"duong_dan": "C:\\Windows\\win.xlsx"}),
                ("doc_pdf", {"duong_dan": "../../ngoai.pdf"})):
            kq = self.chay(ten, args)
            self.assertFalse(kq["ok"], (ten, args))
            self.assertEqual(kq["ma"], "bi_cam", (ten, args, kq))
        self.assertEqual(sorted(os.listdir(self.ngoai)), ["ws"])

    @unittest.skipUnless(CO_DOCX, "chưa cài python-docx")
    def test_anh_ngoai_bi_chan(self):
        anh = os.path.join(self.ngoai, "ngoai.png")
        _tao_png(anh)
        kq = self.chay("tao_docx", {"duong_dan": "a.docx", "noi_dung": [{"loai": "anh", "duong_dan": "../ngoai.png"}]})
        self.assertFalse(kq["ok"])
        self.assertEqual(kq["ma"], "bi_cam")


if __name__ == "__main__":
    unittest.main()
