# -*- coding: utf-8 -*-
"""
Test cho agent/tools_markdown.py (T9, DESIGN_AGENT.md mục 13). Chạy từ thư mục app:
    python -m unittest tests.test_tools_markdown -v
Cần python-docx / openpyxl / reportlab / pypdf trong thu_vien\\ (thiếu thì test dựng file tương ứng bị skip).
"""
import json
import os
import shutil
import struct
import sys
import tempfile
import threading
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

from agent import tools_markdown as tm  # noqa: E402
from agent import tools_office  # noqa: E402
from agent.kieu import NHOM_GHI, Ctx, LoiTool  # noqa: E402


def _co(module):
    try:
        __import__(module)
        return True
    except ImportError:
        return False


CO_DOCX, CO_XLSX, CO_PDF, CO_PYPDF = _co("docx"), _co("openpyxl"), _co("reportlab"), _co("pypdf")


def _nfc(s):
    return unicodedata.normalize("NFC", s or "")


def _tao_png(duong_dan, rong=40, cao=20):
    def chunk(loai, du_lieu):
        return struct.pack(">I", len(du_lieu)) + loai + du_lieu + struct.pack(">I", zlib.crc32(loai + du_lieu) & 0xFFFFFFFF)
    tho = b"".join(b"\x00" + bytes([30, 120, 200]) * rong for _ in range(cao))
    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", rong, cao, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(tho)) + chunk(b"IEND", b""))
    with open(duong_dan, "wb") as f:
        f.write(png)


MD_DON = """# ĐƠN XIN NGHỈ PHÉP

Kính gửi: **Ban Giám đốc Công ty Dệt nhuộm Phú Long**
Tôi tên là *Nguyễn Văn Ánh*, mã số `NV-0123`, xem [quy chế](http://noi-bo.vn/qc).

## Thông tin

- Họ và tên: Đặng Thị Hường
  - Bộ phận: Kỹ thuật
  - Chức vụ: Tổ trưởng
- Thời gian nghỉ: 2 ngày

1. Lý do thứ nhất
2. Lý do thứ hai

> Ghi chú: ưu tiên **giải quyết** sớm.

---

| Ngày | Nội dung |
|---|---|
| 15/12 | Nghỉ ốm |
| 16/12 | Đi khám ở Bệnh viện Đà Nẵng |

```python
def chao():
    print("xin chào")
```

##### Tiêu đề cấp năm
###### Tiêu đề cấp sáu
"""


class TestPhanTich(unittest.TestCase):
    """Bộ phân tích markdown (không cần thư viện ngoài)."""

    def test_tung_phan_tu(self):
        k = tm.phan_tich_markdown(MD_DON)
        loai = [(x["loai"], x.get("kieu")) for x in k]
        self.assertEqual(loai, [
            ("tieu_de", None), ("doan", None), ("tieu_de", None), ("doan", "danh_sach"), ("danh_sach", None),
            ("doan", "trich_dan"), ("doan", "ke_ngang"), ("bang", None), ("doan", "code"),
            ("tieu_de", None), ("tieu_de", None)])
        self.assertEqual(k[0]["chu"], "ĐƠN XIN NGHỈ PHÉP")
        self.assertEqual([k[9]["cap"], k[10]["cap"]], [5, 6])
        # đoạn: giữ xuống dòng, chỉ giữ **đậm** cho tools_office, liên kết -> chữ (url)
        self.assertEqual(k[1]["chu"], "Kính gửi: **Ban Giám đốc Công ty Dệt nhuộm Phú Long**\n"
                                      "Tôi tên là Nguyễn Văn Ánh, mã số NV-0123, xem quy chế (http://noi-bo.vn/qc).")
        self.assertIn("*Nguyễn Văn Ánh*", k[1]["md"])
        # danh sách lồng cấp
        self.assertEqual([(x["md"], x["cap"]) for x in k[3]["chi_tiet"]],
                         [("Họ và tên: Đặng Thị Hường", 0), ("Bộ phận: Kỹ thuật", 1), ("Chức vụ: Tổ trưởng", 1),
                          ("Thời gian nghỉ: 2 ngày", 0)])
        self.assertTrue(k[3]["chu"].startswith("• Họ và tên"))
        self.assertIn(tm.THUT_LE + "– Bộ phận: Kỹ thuật", k[3]["chu"])
        self.assertEqual(k[4]["muc"], ["Lý do thứ nhất", "Lý do thứ hai"])
        self.assertTrue(k[4]["co_so"])
        self.assertTrue(k[5]["nghieng"])
        self.assertEqual(k[5]["chu"], "Ghi chú: ưu tiên **giải quyết** sớm.")
        self.assertEqual(k[7]["hang"], [["Ngày", "Nội dung"], ["15/12", "Nghỉ ốm"],
                                        ["16/12", "Đi khám ở Bệnh viện Đà Nẵng"]])
        self.assertTrue(k[7]["dong_dau_la_tieu_de"])
        self.assertEqual(k[8]["ma"], 'def chao():\n    print("xin chào")')
        self.assertEqual(k[8]["ngon_ngu"], "python")
        self.assertIn(tm.NBSP * 4 + "print", k[8]["chu"])   # thụt lề giữ được trong PDF

    def test_khoi_dung_duoc_cho_tools_office(self):
        """Khối trả về đúng định dạng mục 4.1: _chuan_hoa_khoi của tools_office nhận hết, không cảnh báo."""
        canh_bao = []
        k = tm.phan_tich_markdown(MD_DON)
        chuan = tools_office._chuan_hoa_khoi(k, canh_bao)
        self.assertEqual(canh_bao, [])
        self.assertEqual(len(chuan), len(k))
        self.assertEqual(chuan[9]["cap"], 4)   # tools_office ép cấp 5-6 về 4

    def test_inline(self):
        sp = tm.phan_tich_dong("a **đậm** *nghiêng* ***cả hai*** `mã` ~~gạch~~ \\*sao\\* __đậm2__ _ng2_ ten_bien_x")
        self.assertIn(("đậm", frozenset({"dam"})), sp)
        self.assertIn(("nghiêng", frozenset({"nghieng"})), sp)
        self.assertIn(("cả hai", frozenset({"dam", "nghieng"})), sp)
        self.assertIn(("mã", frozenset({"code"})), sp)
        self.assertIn(("gạch", frozenset({"gach"})), sp)
        self.assertIn(("đậm2", frozenset({"dam"})), sp)
        self.assertIn(("ng2", frozenset({"nghieng"})), sp)
        self.assertEqual(tm.chu_thuan("\\*sao\\* ten_bien_x 2 * 3 * 4"), "*sao* ten_bien_x 2 * 3 * 4")
        self.assertEqual(tm.chu_thuan("*a **b** c*"), "a b c")
        self.assertEqual(tm.phan_tich_dong("*a **b** c*")[1], ("b", frozenset({"nghieng", "dam"})))
        self.assertEqual(tm.chu_thuan("[Google](https://google.com) và <https://a.vn> dòng<br>mới"),
                         "Google (https://google.com) và https://a.vn dòng\nmới")
        self.assertEqual(tm.chu_thuan("[https://a.vn](https://a.vn) ![logo](x.png)"), "https://a.vn logo")

    def test_danh_sach(self):
        k = tm.phan_tich_markdown("* a\n* b\n\n* c\n\n1) một\n1) hai\n    tiếp\n- x\n    - y\n        - z")
        self.assertEqual(k[0]["muc"], ["a", "b", "c"])           # danh sách thưa vẫn là một
        self.assertFalse(k[0]["co_so"])
        self.assertEqual(k[1]["muc"], ["một", "hai\ntiếp"])     # dòng thụt lề = nối mục trước
        self.assertTrue(k[1]["co_so"])
        self.assertEqual([x["cap"] for x in k[2]["chi_tiet"]], [0, 1, 2])
        # đánh số lồng cấp: đếm lại theo từng cấp (model hay viết "1." cho mọi mục)
        k = tm.phan_tich_markdown("1. A\n   1. a\n   1. b\n1. B")
        self.assertEqual(k[0]["kieu"], "danh_sach")
        dong = k[0]["chu"].split("\n")
        self.assertEqual([d.replace(tm.NBSP, " ").strip() for d in dong], ["1. A", "1. a", "2. b", "2. B"])

    def test_bang(self):
        k = tm.phan_tich_markdown("Tên | SL\n--- | ---\nA \\| B | `x|y`\n\n| - | - |\n|---|---|\n| - | 5 |\n| - | - |")
        self.assertEqual(k[0]["hang"], [["Tên", "SL"], ["A | B", "x|y"]])
        self.assertEqual(k[0]["hang_md"][1][1], "`x|y`")
        self.assertEqual(k[1]["hang"], [["-", "-"], ["-", "5"], ["-", "-"]])   # ô gạch ở thân bảng không bị bỏ
        # hàng thiếu ô -> đệm cho đủ cột; không có dòng phân cách nhưng có | đầu dòng vẫn là bảng
        k = tm.phan_tich_markdown("| a | b | c |\n| 1 |")
        self.assertEqual(k[0]["hang"], [["a", "b", "c"], ["1", "", ""]])
        # chữ có | giữa câu (không có dòng phân cách) chỉ là đoạn văn
        self.assertEqual(tm.phan_tich_markdown("Chọn A | B")[0]["loai"], "doan")

    def test_khac(self):
        k = tm.phan_tich_markdown("Tiêu đề\n=====\n\n***\n\n\\pagebreak\n\n![Sơ đồ](hinh/so do.png)\n\n> > lồng\n>\n> đoạn 2")
        self.assertEqual((k[0]["loai"], k[0]["cap"], k[0]["chu"]), ("tieu_de", 1, "Tiêu đề"))
        self.assertEqual(k[1]["kieu"], "ke_ngang")
        self.assertEqual(k[2]["loai"], "ngat_trang")
        self.assertEqual((k[3]["loai"], k[3]["duong_dan"], k[3]["alt"]), ("anh", "hinh/so do.png", "Sơ đồ"))
        self.assertEqual([x["chu"] for x in k[4:]], ["lồng", "đoạn 2"])
        self.assertEqual(tm.phan_tich_markdown(""), [])
        self.assertEqual(tm.phan_tich_markdown("   \n\n"), [])
        self.assertEqual(tm.phan_tich_markdown(None), [])
        # code không đóng rào -> lấy tới hết
        k = tm.phan_tich_markdown("```\nx = 1")
        self.assertEqual((k[0]["kieu"], k[0]["ma"]), ("code", "x = 1"))

    def test_boc_rao_ngoai(self):
        self.assertEqual(tm.chuan_hoa_markdown("```markdown\n# A\n\nB\n```"), "# A\n\nB")
        self.assertEqual(tm.chuan_hoa_markdown("  ```md\n# A\n```  "), "# A")
        # bọc ngoài có khối code bên trong
        s = tm.chuan_hoa_markdown("```markdown\n# A\n```python\nx = 1\n```\n```")
        self.assertEqual(s, "# A\n```python\nx = 1\n```")
        self.assertEqual([k.get("kieu") for k in tm.phan_tich_markdown(s)], [None, "code"])
        # ``` không ngôn ngữ bọc cả bài -> bóc; nhưng hai khối code rời nhau thì giữ
        self.assertEqual(tm.chuan_hoa_markdown("```\n# A\n```"), "# A")
        rời = "```\nA\n```\n\nChữ\n\n```\nB\n```"
        self.assertEqual(tm.chuan_hoa_markdown(rời), rời)
        # cả bài là code python thật -> giữ
        self.assertEqual(tm.phan_tich_markdown("```python\nprint(1)\n```")[0]["kieu"], "code")

    def test_n_literal(self):
        s = tm.chuan_hoa_markdown("# Báo cáo\\n\\n- một\\n- hai\\r\\n\\tx \\\"y\\\"")
        self.assertEqual(s, "# Báo cáo\n\n- một\n- hai\n\tx \"y\"")
        # có xuống dòng thật nhiều hơn -> không đụng (vd code có '\n' trong chuỗi)
        s2 = "```python\nprint('a\\nb')\n```\n\nĐoạn"
        self.assertEqual(tm.chuan_hoa_markdown(s2), s2)
        self.assertEqual(tm.chuan_hoa_markdown("\ufeffA\r\nB\rC"), "A\nB\nC")
        self.assertEqual(tm.chuan_hoa_markdown(["# A", "B"]), "# A\nB")

    def test_so_tu_chuoi(self):
        bang = {"12": 12, "-3.5": -3.5, "8.000.000": 8000000, "1,500": 1500, "1,234,567.89": 1234567.89,
                "1.234,5": 1234.5, "2,5": 2.5, "0": 0, "0.75": 0.75,
                "0123": None, "10%": None, "1.000.000đ": None, "+84901234567": None, "abc": None, "": None,
                "1234567890123456789": None, "12,34,5": None}
        for s, mong in bang.items():
            kq = tm.so_tu_chuoi(s)
            self.assertEqual(kq, mong, s)
            if mong is not None:
                self.assertIs(type(kq), type(mong), s)


class CoSo(unittest.TestCase):
    def setUp(self):
        self.ngoai = tempfile.mkdtemp(prefix="t9_")
        self.goc = os.path.realpath(os.path.join(self.ngoai, "ws"))
        os.makedirs(self.goc)
        self.ctx = Ctx(run_id="test", goc=self.goc, dung=threading.Event())
        self.tools = {t.ten: t for t in tm.lay_tools()}

    def tearDown(self):
        shutil.rmtree(self.ngoai, ignore_errors=True)

    def chay(self, ten, args):
        return self.tools[ten].ham(args, self.ctx)

    def p(self, ten):
        return os.path.join(self.goc, ten)


class TestDangKy(CoSo):
    def test_lay_tools(self):
        self.assertEqual(list(self.tools), ["markdown_sang_docx", "markdown_sang_xlsx", "markdown_sang_pdf"])
        tv = {"markdown_sang_docx": ["docx"], "markdown_sang_xlsx": ["openpyxl"], "markdown_sang_pdf": ["reportlab"]}
        for ten, t in self.tools.items():
            self.assertEqual(t.nhom, NHOM_GHI)
            self.assertEqual(t.thu_vien, tv[ten])
            self.assertEqual(t.tham_so["required"], ["markdown"])
            self.assertEqual(set(t.tham_so["properties"]), {"markdown", "duong_dan", "tieu_de"})
            self.assertIn("Ví dụ", t.mo_ta)
            json.dumps(t.schema_ollama())

    def test_dung_thu(self):
        for ten in self.tools:
            for args in ({}, {"markdown": ""}, {"markdown": "  \n "}, {"markdown": None}, "không phải json"):
                kq = self.chay(ten, args)
                self.assertFalse(kq["ok"], (ten, args))
                self.assertEqual(kq["ma"], "tham_so", (ten, args))
            # thoát thư mục làm việc
            duoi = ten.rsplit("_", 1)[1]
            for p in ("../ngoai." + duoi, "..\\..\\x." + duoi, "C:\\Windows\\x." + duoi):
                kq = self.chay(ten, {"markdown": "| a |\n|---|\n| 1 |", "duong_dan": p})
                self.assertFalse(kq["ok"], (ten, p))
                self.assertEqual(kq["ma"], "bi_cam", (ten, p, kq))
            self.assertFalse(os.path.exists(os.path.join(self.ngoai, "ngoai." + duoi)))

    def test_thieu_thu_vien(self):
        def nap_loi(ten_module, ten_goi):
            raise LoiTool("Thiếu thư viện %s." % ten_goi, ma="thieu_thu_vien")
        with mock.patch.object(tools_office, "_nap", nap_loi):
            for ten in self.tools:
                kq = self.chay(ten, {"markdown": "| a |\n|---|\n| 1 |", "duong_dan": "x"})
                self.assertEqual(kq["ma"], "thieu_thu_vien", ten)


@unittest.skipUnless(CO_DOCX, "thiếu python-docx")
class TestDocx(CoSo):
    def test_tao_va_doc_lai(self):
        import docx
        from docx.oxml.ns import qn
        _tao_png(self.p("logo.png"))
        md = MD_DON + "\n![Logo](logo.png)\n\n![Ngoài](../ngoai.png)\n\n![Mạng](https://a.vn/x.png)\n\n![Không](khong.png)\n"
        kq = self.chay("markdown_sang_docx", {"markdown": md, "duong_dan": "đơn nghỉ phép.docx"})
        self.assertTrue(kq["ok"], kq)
        self.assertEqual(kq["files"], ["đơn nghỉ phép.docx"])
        self.assertIn("Bỏ qua ảnh '../ngoai.png'", kq["ketqua"])
        self.assertIn("Bỏ qua ảnh 'https://a.vn/x.png'", kq["ketqua"])
        self.assertIn("Bỏ qua ảnh 'khong.png'", kq["ketqua"])
        doc = docx.Document(self.p("đơn nghỉ phép.docx"))
        ps = doc.paragraphs
        kieu = {p.text: p.style.name for p in ps if p.text}
        self.assertEqual(kieu["ĐƠN XIN NGHỈ PHÉP"], "Heading 1")
        self.assertEqual(kieu["Thông tin"], "Heading 2")
        self.assertEqual(kieu["Tiêu đề cấp năm"], "Heading 5")
        self.assertEqual(kieu["Tiêu đề cấp sáu"], "Heading 6")
        self.assertEqual(kieu["Họ và tên: Đặng Thị Hường"], "List Bullet")
        self.assertEqual(kieu["Bộ phận: Kỹ thuật"], "List Bullet 2")
        self.assertEqual(kieu["Lý do thứ nhất"], "List Number")
        self.assertEqual(kieu["Ghi chú: ưu tiên giải quyết sớm."], "Quote")
        # đoạn có xuống dòng, đậm, nghiêng, code Consolas, liên kết giữ url
        doan = [p for p in ps if p.text.startswith("Kính gửi")][0]
        self.assertIn("\n", doan.text)
        self.assertIn("quy chế (http://noi-bo.vn/qc)", doan.text)
        runs = {r.text: r for r in doan.runs}
        self.assertTrue(runs["Ban Giám đốc Công ty Dệt nhuộm Phú Long"].bold)
        self.assertTrue(runs["Nguyễn Văn Ánh"].italic)
        self.assertEqual(runs["NV-0123"].font.name, "Consolas")
        # khối code: Consolas + nền, giữ thụt lề
        code = [p for p in ps if p.text.startswith("def chao")][0]
        self.assertEqual(code.text, 'def chao():\n    print("xin chào")')
        self.assertEqual(code.runs[0].font.name, "Consolas")
        self.assertIsNotNone(code._p.pPr.find(qn("w:shd")))
        # đường kẻ ngang
        self.assertTrue(any(p._p.pPr is not None and p._p.pPr.find(qn("w:pBdr")) is not None for p in ps))
        # bảng: hàng đầu đậm
        bang = doc.tables[0]
        self.assertEqual([c.text for c in bang.rows[2].cells], ["16/12", "Đi khám ở Bệnh viện Đà Nẵng"])
        self.assertTrue(bang.rows[0].cells[0].paragraphs[0].runs[0].bold)
        self.assertEqual(len(doc.inline_shapes), 1)
        self.assertEqual(doc.core_properties.author, "Qwen Offline")

    def test_ten_mac_dinh_va_tieu_de(self):
        import docx
        kq = self.chay("markdown_sang_docx", {"markdown": "## Báo cáo Quý IV\n\nNội dung."})
        self.assertTrue(kq["ok"], kq)
        self.assertRegex(kq["files"][0], r"^bao_cao_quy_iv_\d{6}\.docx$")
        self.assertIn("tự đặt tên", kq["ketqua"])
        kq = self.chay("markdown_sang_docx", {"markdown": "Đoạn một.", "tieu_de": "Thư mời", "duong_dan": "thu.txt"})
        self.assertTrue(kq["ok"], kq)
        self.assertEqual(kq["files"], ["thu.docx"])
        doc = docx.Document(self.p("thu.docx"))
        self.assertEqual(doc.paragraphs[0].text, "Thư mời")
        self.assertEqual(doc.paragraphs[0].style.name, "Title")
        self.assertEqual(doc.core_properties.title, "Thư mời")
        # tiêu đề trùng heading đầu tiên -> không lặp lại
        self.chay("markdown_sang_docx", {"markdown": "# Thư mời\n\nA", "tieu_de": "Thư mời", "duong_dan": "t2"})
        self.assertEqual([p.text for p in docx.Document(self.p("t2.docx")).paragraphs if p.text], ["Thư mời", "A"])

    def test_dung_thu_bo_rao_va_n_literal(self):
        import docx
        kq = self.chay("markdown_sang_docx", json.dumps(
            {"markdown": "```markdown\\n# Tiêu đề\\n\\n- một\\n- hai\\n```", "duong_dan": "boc.docx"}))
        # args là chuỗi JSON (một số bản Ollama); markdown có \\n literal + bọc ```markdown
        self.assertTrue(kq["ok"], kq)
        ps = [(p.text, p.style.name) for p in docx.Document(self.p("boc.docx")).paragraphs if p.text]
        self.assertEqual(ps, [("Tiêu đề", "Heading 1"), ("một", "List Bullet"), ("hai", "List Bullet")])
        # tên khóa khác (noi_dung) vẫn nhận
        kq = self.chay("markdown_sang_docx", {"noi_dung": "Xin chào", "duong_dan": "a.docx"})
        self.assertTrue(kq["ok"], kq)


@unittest.skipUnless(CO_XLSX, "thiếu openpyxl")
class TestXlsx(CoSo):
    MD = """# Báo cáo lương tháng 12

Đoạn giới thiệu này nằm ngoài bảng nên bị bỏ qua.

## Lương nhân viên

| Họ tên | Lương | Mã NV | Thưởng | Ghi chú |
|---|---:|---|---|---|
| Nguyễn Văn Ánh | 8.000.000 | 0123 | 1,500 | **Giỏi** |
| Đặng Thị Hường | 9500000 | 0456 | 2,5 | 10% |
| Tổng | =SUM(B2:B3) | | `=D2*2` | |

- mục danh sách cũng bị bỏ qua

## Phụ cấp: ăn/ở?

| Khoản | Số tiền |
|---|---|
| Ăn trưa | 730000 |
| Tổng | =SUM(B2:B2) |
"""

    def test_hai_bang_hai_sheet(self):
        import openpyxl
        kq = self.chay("markdown_sang_xlsx", {"markdown": self.MD, "duong_dan": "luong.xlsx"})
        self.assertTrue(kq["ok"], kq)
        self.assertEqual(kq["files"], ["luong.xlsx"])
        self.assertIn("bỏ qua 2 đoạn/danh sách", kq["ketqua"])
        wb = openpyxl.load_workbook(self.p("luong.xlsx"))
        self.assertEqual(wb.sheetnames, ["Lương nhân viên", "Phụ cấp ănở"])
        ws = wb["Lương nhân viên"]
        self.assertEqual([c.value for c in ws[1]], ["Họ tên", "Lương", "Mã NV", "Thưởng", "Ghi chú"])
        self.assertEqual([c.value for c in ws[2]], ["Nguyễn Văn Ánh", 8000000, "0123", 1500, "Giỏi"])
        self.assertEqual([c.value for c in ws[3]], ["Đặng Thị Hường", 9500000, "0456", 2.5, "10%"])
        self.assertIsInstance(ws["B2"].value, int)
        self.assertEqual(ws["B4"].value, "=SUM(B2:B3)")
        self.assertEqual(ws["D4"].value, "=D2*2")
        self.assertIsNone(ws["C4"].value)
        self.assertTrue(ws["A1"].font.bold)
        self.assertFalse(ws["A2"].font.bold)
        self.assertEqual(ws.freeze_panes, "A2")
        self.assertGreaterEqual(ws.column_dimensions["A"].width, len("Nguyễn Văn Ánh"))
        ws2 = wb["Phụ cấp ănở"]
        self.assertEqual(ws2["B2"].value, 730000)
        self.assertEqual(ws2["B3"].value, "=SUM(B2:B2)")

    def test_ten_sheet(self):
        import openpyxl
        md = ("| a |\n|---|\n| 1 |\n\n| b |\n|---|\n| 2 |\n\n### Trùng\n| c |\n|---|\n| 3 |\n\n| d |\n|---|\n| 4 |\n\n"
              "## Tên sheet rất rất dài vượt quá ba mươi mốt ký tự\n| e |\n|---|\n| 5 |")
        kq = self.chay("markdown_sang_xlsx", {"markdown": md, "duong_dan": "ten"})
        self.assertTrue(kq["ok"], kq)
        wb = openpyxl.load_workbook(self.p("ten.xlsx"))
        self.assertEqual(wb.sheetnames[:4], ["Sheet1", "Sheet2", "Trùng", "Trùng (2)"])
        self.assertEqual(wb.sheetnames[4], "Tên sheet rất rất dài vượt quá ba mươi mốt ký tự"[:31].strip())
        self.assertLessEqual(len(wb.sheetnames[4]), 31)
        self.assertEqual(wb["Sheet2"]["A2"].value, 2)

    def test_khong_co_bang(self):
        import openpyxl
        kq = self.chay("markdown_sang_xlsx", {"markdown": "# Việc cần làm\n\nGọi khách hàng\nGửi báo giá\n\n- Mua vải\n- Nhuộm 120 m"})
        self.assertTrue(kq["ok"], kq)
        self.assertIn("không có bảng", kq["ketqua"])
        self.assertRegex(kq["files"][0], r"^viec_can_lam_\d{6}\.xlsx$")
        wb = openpyxl.load_workbook(self.p(kq["files"][0]))
        self.assertEqual(wb.sheetnames, ["Noi dung"])
        ws = wb["Noi dung"]
        self.assertEqual([r[0].value for r in ws.iter_rows()],
                         ["Việc cần làm", "Gọi khách hàng", "Gửi báo giá", "Mua vải", "Nhuộm 120 m"])
        self.assertTrue(ws["A1"].font.bold)


@unittest.skipUnless(CO_PDF and CO_PYPDF, "thiếu reportlab/pypdf")
class TestPdf(CoSo):
    def test_tao_va_doc_lai(self):
        import pypdf
        kq = self.chay("markdown_sang_pdf", {"markdown": MD_DON, "duong_dan": "don.pdf", "tieu_de": "Hồ sơ nghỉ phép"})
        self.assertTrue(kq["ok"], kq)
        self.assertEqual(kq["files"], ["don.pdf"])
        rd = pypdf.PdfReader(self.p("don.pdf"))
        chu = _nfc("\n".join(pg.extract_text() for pg in rd.pages))
        gop = " ".join(chu.split())
        for tu in ("Hồ sơ nghỉ phép", "ĐƠN XIN NGHỈ PHÉP", "Ban Giám đốc Công ty Dệt nhuộm Phú Long",
                   "Nguyễn Văn Ánh", "quy chế (http://noi-bo.vn/qc)", "Đặng Thị Hường", "Bộ phận: Kỹ thuật",
                   "Lý do thứ hai", "giải quyết", "Đi khám ở Bệnh viện Đà Nẵng", "xin chào", "Tiêu đề cấp sáu"):
            self.assertIn(tu, gop, "thiếu/lỗi dấu: " + tu)
        self.assertNotIn("**", chu)
        self.assertNotIn("`", chu)
        fonts = str(rd.pages[0]["/Resources"]["/Font"].get_object())
        self.assertNotIn("Helvetica", fonts)

    def test_ten_mac_dinh_va_anh(self):
        _tao_png(self.p("a.png"))
        kq = self.chay("markdown_sang_pdf", {"markdown": "# Sơ đồ máy\n\n![](a.png)\n\n![](../b.png)"})
        self.assertTrue(kq["ok"], kq)
        self.assertRegex(kq["files"][0], r"^so_do_may_\d{6}\.pdf$")
        self.assertIn("Bỏ qua ảnh '../b.png'", kq["ketqua"])
        self.assertIn("tự đặt tên", kq["ketqua"])


if __name__ == "__main__":
    unittest.main()
