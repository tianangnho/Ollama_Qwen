# -*- coding: utf-8 -*-
"""
Test T3: agent/tools_file.py + agent/tools_exec.py (chạy thật cmd, PowerShell, Python trên Windows).

Chạy:  python -m unittest tests.test_tools_file_exec -v     (từ thư mục Ollama_Qwen)
"""
import codecs
import ctypes
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest

GOC_APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if GOC_APP not in sys.path:
    sys.path.insert(0, GOC_APP)

import agent  # noqa: E402
from agent.kieu import Ctx, LoiTool, ToolDef, NHOM_DOC, NHOM_GHI, NHOM_CHAY  # noqa: E402

# safety.py (T2) có thể chưa viết xong -> fallback cục bộ CHỈ trong file test
try:
    from agent import safety  # noqa: F401
    DUNG_SAFETY_THAT = True
except ImportError:
    DUNG_SAFETY_THAT = False
    _safety = types.ModuleType("agent.safety")

    def _duong_dan_an_toan(goc, p, *, ghi=False):
        p = (p or "").strip().replace("\\", "/")
        if not p or p.startswith("/") or os.path.isabs(p) and not os.path.realpath(p).startswith(goc):
            raise LoiTool("Đường dẫn không hợp lệ: " + p, ma="bi_cam")
        kq = os.path.realpath(os.path.join(goc, p))
        if os.path.commonpath([goc, kq]) != goc:
            raise LoiTool("Chỉ được dùng file trong thư mục làm việc", ma="bi_cam")
        if ".git" in os.path.relpath(kq, goc).split(os.sep):
            raise LoiTool("Không được đụng vào .git", ma="bi_cam")
        return kq

    def _rut_gon(chu, toi_da):
        if len(chu) <= toi_da:
            return chu
        dau = toi_da * 2 // 5
        return chu[:dau] + "\n[... lược %d ký tự ...]\n" % (len(chu) - toi_da) + chu[-(toi_da - dau):]

    _safety.duong_dan_an_toan = _duong_dan_an_toan
    _safety.rut_gon = _rut_gon
    sys.modules["agent.safety"] = _safety
    agent.safety = _safety

from agent import tools_exec, tools_file  # noqa: E402

PY = sys.executable


def _con_song(pid):
    """Tiến trình pid còn chạy không (OpenProcess + GetExitCodeProcess)."""
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.restype = ctypes.c_void_p
    k32.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
    k32.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
    k32.CloseHandle.argtypes = [ctypes.c_void_p]
    h = k32.OpenProcess(0x1000, False, pid)   # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return False
    try:
        ma = ctypes.c_ulong()
        if not k32.GetExitCodeProcess(h, ctypes.byref(ma)):
            return False
        return ma.value == 259   # STILL_ACTIVE
    finally:
        k32.CloseHandle(h)


def _cho_chet(pid, giay=5.0):
    het = time.time() + giay
    while time.time() < het:
        if not _con_song(pid):
            return True
        time.sleep(0.1)
    return not _con_song(pid)


class CoSo(unittest.TestCase):
    def setUp(self):
        self.goc = os.path.realpath(tempfile.mkdtemp(prefix="t3_ws_"))
        self.tam = os.path.realpath(tempfile.mkdtemp(prefix="t3_tmp_"))
        self._tam_cu = tools_exec.THU_MUC_TAM
        tools_exec.THU_MUC_TAM = self.tam          # không ghi vào data/ thật
        self.tien_do = []
        self.ctx = Ctx(run_id="t3run", goc=self.goc, dung=threading.Event(),
                       cai_dat={}, tien_do=self.tien_do.append)
        self.pid_can_giet = []

    def tearDown(self):
        for pid in self.pid_can_giet:
            if _con_song(pid):
                subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
        tools_exec.THU_MUC_TAM = self._tam_cu
        shutil.rmtree(self.goc, ignore_errors=True)
        shutil.rmtree(self.tam, ignore_errors=True)

    def ghi(self, rel, du_lieu):
        p = os.path.join(self.goc, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(du_lieu if isinstance(du_lieu, bytes) else du_lieu.encode("utf-8"))
        return p

    def doc_pid(self, ten, giay=15.0):
        p = os.path.join(self.goc, ten)
        het = time.time() + giay
        while time.time() < het:
            try:
                with open(p, encoding="utf-8") as f:
                    s = f.read().strip()
                if s:
                    pid = int(s)
                    self.pid_can_giet.append(pid)
                    return pid
            except (OSError, ValueError):
                pass
            time.sleep(0.1)
        self.fail("Không thấy file pid " + ten)


# ---------------------------------------------------------------------------
class TestLayTools(unittest.TestCase):
    def test_ds_tool(self):
        f = {t.ten: t for t in tools_file.lay_tools()}
        e = {t.ten: t for t in tools_exec.lay_tools()}
        self.assertEqual(set(f), {"liet_ke_thu_muc", "doc_file", "ghi_file", "tim_file"})
        self.assertEqual(set(e), {"chay_lenh", "chay_python", "chay_ps1"})
        self.assertEqual(f["liet_ke_thu_muc"].nhom, NHOM_DOC)
        self.assertEqual(f["doc_file"].nhom, NHOM_DOC)
        self.assertEqual(f["tim_file"].nhom, NHOM_DOC)
        self.assertEqual(f["ghi_file"].nhom, NHOM_GHI)
        for t in e.values():
            self.assertEqual(t.nhom, NHOM_CHAY)
        for t in list(f.values()) + list(e.values()):
            self.assertIsInstance(t, ToolDef)
            self.assertEqual(t.tham_so["type"], "object")
            for r in t.tham_so.get("required", []):
                self.assertIn(r, t.tham_so["properties"])
            self.assertEqual(t.thu_vien, [])
            s = t.schema_ollama()
            self.assertEqual(s["function"]["name"], t.ten)
        self.assertEqual(f["ghi_file"].tham_so["required"], ["duong_dan", "noi_dung"])
        self.assertEqual(e["chay_lenh"].tham_so["required"], ["lenh"])


# ---------------------------------------------------------------------------
class TestToolsFile(CoSo):
    def test_ghi_file_va_doc_lai(self):
        kq = tools_file.ghi_file({"duong_dan": "thu_muc/ben_trong/a.txt", "noi_dung": "Xin chào Việt Nam 日本語\n"}, self.ctx)
        self.assertTrue(kq["ok"], kq)
        self.assertEqual(kq["files"], ["thu_muc/ben_trong/a.txt"])
        so_byte = len("Xin chào Việt Nam 日本語\n".encode("utf-8"))
        self.assertIn("Đã ghi %d byte" % so_byte, kq["ketqua"])
        with open(os.path.join(self.goc, "thu_muc", "ben_trong", "a.txt"), "rb") as f:
            self.assertEqual(f.read(), "Xin chào Việt Nam 日本語\n".encode("utf-8"))   # UTF-8 không BOM
        kq = tools_file.ghi_file({"duong_dan": "thu_muc/ben_trong/a.txt", "noi_dung": "dòng 2\n", "them_vao": True},
                                 self.ctx)
        self.assertTrue(kq["ok"], kq)
        kq = tools_file.doc_file({"duong_dan": "thu_muc/ben_trong/a.txt"}, self.ctx)
        self.assertTrue(kq["ok"], kq)
        self.assertIn("Xin chào Việt Nam 日本語\ndòng 2", kq["ketqua"])
        # ghi đè
        tools_file.ghi_file({"duong_dan": "thu_muc/ben_trong/a.txt", "noi_dung": "mới"}, self.ctx)
        with open(os.path.join(self.goc, "thu_muc", "ben_trong", "a.txt"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "mới")

    def test_ghi_ps1_csv_co_bom_bat_crlf(self):
        tools_file.ghi_file({"duong_dan": "s.ps1", "noi_dung": "Write-Output 'Việt'"}, self.ctx)
        tools_file.ghi_file({"duong_dan": "b.csv", "noi_dung": "Tên,SL\nÁo,3\n"}, self.ctx)
        tools_file.ghi_file({"duong_dan": "x.bat", "noi_dung": "@echo off\necho hi\n"}, self.ctx)
        with open(os.path.join(self.goc, "s.ps1"), "rb") as f:
            self.assertTrue(f.read().startswith(codecs.BOM_UTF8))
        with open(os.path.join(self.goc, "b.csv"), "rb") as f:
            self.assertTrue(f.read().startswith(codecs.BOM_UTF8))
        with open(os.path.join(self.goc, "x.bat"), "rb") as f:
            self.assertEqual(f.read(), b"@echo off\r\necho hi\r\n")

    def test_ghi_ngoai_thu_muc_bi_chan(self):
        for p in ("../thoat.txt", "..\\thoat.txt", os.path.join(os.path.dirname(self.goc), "thoat.txt"),
                  ".git/config"):
            with self.assertRaises(LoiTool, msg=p) as cm:
                tools_file.ghi_file({"duong_dan": p, "noi_dung": "x"}, self.ctx)
            self.assertEqual(cm.exception.ma, "bi_cam", p)
        self.assertFalse(os.path.exists(os.path.join(os.path.dirname(self.goc), "thoat.txt")))
        with self.assertRaises(LoiTool):
            tools_file.ghi_file({"duong_dan": "", "noi_dung": "x"}, self.ctx)

    def test_doc_file_ma_hoa(self):
        chu = "Tiếng Việt có dấu"
        self.ghi("u8.txt", chu.encode("utf-8"))
        self.ghi("bom.txt", codecs.BOM_UTF8 + chu.encode("utf-8"))
        self.ghi("u16.txt", codecs.BOM_UTF16_LE + chu.encode("utf-16-le"))   # kiểu "dir > a.txt" của PowerShell
        self.ghi("sjis.txt", "日本語のテキスト".encode("cp932"))
        self.ghi("crlf.txt", b"a\r\nb\r\n")
        for ten, ma_hoa, mong in (("u8.txt", "utf-8", chu), ("bom.txt", "utf-8-sig", chu),
                                  ("u16.txt", "utf-16-le", chu), ("sjis.txt", "cp932", "日本語のテキスト"),
                                  ("crlf.txt", "utf-8", "a\nb\n")):
            kq = tools_file.doc_file({"duong_dan": ten}, self.ctx)
            self.assertTrue(kq["ok"], kq)
            self.assertIn(mong, kq["ketqua"], ten)
            self.assertEqual(kq["ma_hoa"], ma_hoa, ten)
            self.assertNotIn("﻿", kq["ketqua"])

    def test_doc_file_cat_va_loi(self):
        self.ghi("dai.txt", "á" * 10000)
        kq = tools_file.doc_file({"duong_dan": "dai.txt", "toi_da_ky_tu": 500}, self.ctx)
        self.assertIn("á" * 500, kq["ketqua"])
        self.assertNotIn("á" * 501, kq["ketqua"])
        self.assertIn("còn 9500 ký tự", kq["ketqua"])
        kq = tools_file.doc_file({"duong_dan": "dai.txt"}, self.ctx)
        self.assertLess(len(kq["ketqua"]), 6200)
        self.ghi("nhi_phan.dat", b"\x00\x01\x02abc")
        self.ghi("bao_cao.docx", b"PK\x03\x04")
        with self.assertRaises(LoiTool):
            tools_file.doc_file({"duong_dan": "nhi_phan.dat"}, self.ctx)
        with self.assertRaises(LoiTool) as cm:
            tools_file.doc_file({"duong_dan": "bao_cao.docx"}, self.ctx)
        self.assertIn("doc_docx", cm.exception.thong_bao)
        with self.assertRaises(LoiTool) as cm:
            tools_file.doc_file({"duong_dan": "khong_co.txt"}, self.ctx)
        self.assertEqual(cm.exception.ma, "khong_tim_thay")
        with self.assertRaises(LoiTool):
            tools_file.doc_file({"duong_dan": "../ngoai.txt"}, self.ctx)
        with self.assertRaises(LoiTool):
            tools_file.doc_file({}, self.ctx)

    def test_liet_ke_thu_muc(self):
        self.ghi("a.txt", b"x" * 2048)
        self.ghi("Bảng lương.xlsx", b"PK")
        self.ghi("tm/b.py", b"print(1)")
        self.ghi("tm/sau/c.md", b"# c")
        self.ghi(".git/config", b"[core]")
        kq = tools_file.liet_ke_thu_muc({}, self.ctx)
        self.assertTrue(kq["ok"], kq)
        dong = kq["ketqua"].splitlines()
        self.assertIn("a.txt · 2.0 KB", dong)
        self.assertIn("Bảng lương.xlsx · 2 B", dong)
        self.assertIn("tm/ · thư mục", dong)
        self.assertNotIn(".git", kq["ketqua"])
        self.assertNotIn("b.py", kq["ketqua"])
        kq = tools_file.liet_ke_thu_muc({"duong_dan": ".", "de_quy": True}, self.ctx)
        self.assertIn("tm/b.py · 8 B", kq["ketqua"])
        self.assertIn("tm/sau/c.md · 3 B", kq["ketqua"])
        self.assertNotIn("config", kq["ketqua"])
        kq = tools_file.liet_ke_thu_muc({"duong_dan": "tm"}, self.ctx)
        self.assertIn("b.py · 8 B", kq["ketqua"])
        self.assertIn("sau/ · thư mục", kq["ketqua"])
        kq = tools_file.liet_ke_thu_muc({"de_quy": True, "toi_da": 2}, self.ctx)
        self.assertIn("còn nữa", kq["ketqua"])
        with self.assertRaises(LoiTool):
            tools_file.liet_ke_thu_muc({"duong_dan": ".."}, self.ctx)
        with self.assertRaises(LoiTool):
            tools_file.liet_ke_thu_muc({"duong_dan": "khong_co"}, self.ctx)
        os.makedirs(os.path.join(self.goc, "rong"))
        self.assertIn("trống", tools_file.liet_ke_thu_muc({"duong_dan": "rong"}, self.ctx)["ketqua"])

    def test_tim_file(self):
        self.ghi("luong_t11.xlsx", b"PK")
        self.ghi("bao_cao/luong_t12.XLSX", b"PK")
        self.ghi("bao_cao/ghi_chu.txt", "Tháng 12: tăng lương\nkhác".encode("utf-8"))
        self.ghi("src/a.py", b"import os\nprint('LUONG')\n")
        self.ghi("node_modules/x.xlsx", b"PK")
        kq = tools_file.tim_file({"mau": "*.xlsx"}, self.ctx)
        self.assertTrue(kq["ok"], kq)
        self.assertIn("luong_t11.xlsx", kq["ketqua"])
        self.assertIn("bao_cao/luong_t12.XLSX", kq["ketqua"])
        self.assertNotIn("node_modules", kq["ketqua"])
        kq = tools_file.tim_file({"mau": "*", "noi_dung": "lương"}, self.ctx)
        self.assertIn("bao_cao/ghi_chu.txt", kq["ketqua"])
        self.assertIn("1: Tháng 12: tăng lương", kq["ketqua"])
        self.assertNotIn("xlsx", kq["ketqua"])
        kq = tools_file.tim_file({"mau": "src/*.py", "noi_dung": "luong"}, self.ctx)
        self.assertIn("src/a.py", kq["ketqua"])
        kq = tools_file.tim_file({"mau": "**/*.py"}, self.ctx)
        self.assertIn("src/a.py", kq["ketqua"])
        kq = tools_file.tim_file({"mau": "*.docx"}, self.ctx)
        self.assertIn("Không tìm thấy", kq["ketqua"])
        with self.assertRaises(LoiTool):
            tools_file.tim_file({}, self.ctx)


# ---------------------------------------------------------------------------
class TestChayLenh(CoSo):
    def test_cmd_tieng_viet(self):
        kq = tools_exec.chay_lenh({"lenh": "echo Xin chào Việt Nam 日本語"}, self.ctx)
        self.assertTrue(kq["ok"], kq)
        self.assertEqual(kq["ma_thoat"], 0)
        self.assertIn("Xin chào Việt Nam 日本語", kq["ketqua"])
        self.assertIn("Mã thoát: 0", kq["ketqua"])
        self.assertEqual(kq["files"], [])

    def test_cmd_ma_thoat_va_stderr(self):
        kq = tools_exec.chay_lenh({"lenh": "echo lỗi rồi 1>&2 & exit /b 3"}, self.ctx)
        self.assertFalse(kq["ok"])
        self.assertEqual(kq["ma_thoat"], 3)
        self.assertIn("lỗi rồi", kq["loi"])
        self.assertIn("Mã thoát: 3", kq["loi"])

    def test_cmd_file_moi_doi(self):
        self.ghi("cu.txt", b"cu")
        self.ghi("giu_nguyen.txt", b"giu")
        os.utime(os.path.join(self.goc, "cu.txt"), (time.time() - 100, time.time() - 100))
        kq = tools_exec.chay_lenh({"lenh": "echo mới> moi.txt & echo thêm>> cu.txt & mkdir tm & echo x> tm\\y.txt"},
                                  self.ctx)
        self.assertTrue(kq["ok"], kq)
        self.assertEqual(kq["files"], ["cu.txt", "moi.txt", "tm/y.txt"])
        self.assertIn("File mới/đổi: cu.txt, moi.txt, tm/y.txt", kq["ketqua"])
        with open(os.path.join(self.goc, "moi.txt"), "rb") as f:
            self.assertEqual(f.read().decode("utf-8").strip(), "mới")

    def test_cmd_thu_muc_con_va_nhieu_dong(self):
        os.makedirs(os.path.join(self.goc, "tm"))
        kq = tools_exec.chay_lenh({"lenh": "cd", "thu_muc": "tm"}, self.ctx)
        self.assertTrue(kq["ok"], kq)
        self.assertIn(os.path.join(self.goc, "tm"), kq["ketqua"])
        with self.assertRaises(LoiTool):
            tools_exec.chay_lenh({"lenh": "cd", "thu_muc": ".."}, self.ctx)
        with self.assertRaises(LoiTool):
            tools_exec.chay_lenh({"lenh": "cd", "thu_muc": "khong_co"}, self.ctx)
        kq = tools_exec.chay_lenh({"lenh": "echo dòng một\nset A=Việt\necho %A% hai"}, self.ctx)
        self.assertTrue(kq["ok"], kq)
        self.assertIn("dòng một", kq["ketqua"])
        self.assertIn("Việt hai", kq["ketqua"])
        self.assertEqual(kq["files"], [])        # file .cmd tạm không nằm trong thư mục làm việc

    def test_powershell(self):
        kq = tools_exec.chay_lenh({"lenh": "Write-Output 'Tiếng Việt có dấu 日本語'; Write-Error 'lỗi xấu'; exit 4",
                                   "shell": "powershell"}, self.ctx)
        self.assertFalse(kq["ok"])
        self.assertEqual(kq["ma_thoat"], 4)
        self.assertIn("Tiếng Việt có dấu 日本語", kq["loi"])
        self.assertIn("lỗi xấu", kq["loi"])
        self.assertNotIn("CLIXML", kq["loi"])
        kq = tools_exec.chay_lenh({"lenh": "Get-Location | ForEach-Object { $_.Path }; "
                                           "'Đã tạo' | Out-File -Encoding utf8 ps.txt", "shell": "powershell"},
                                  self.ctx)
        self.assertTrue(kq["ok"], kq)
        self.assertIn(self.goc, kq["ketqua"])
        self.assertEqual(kq["files"], ["ps.txt"])

    def test_tham_so_sai(self):
        with self.assertRaises(LoiTool):
            tools_exec.chay_lenh({"lenh": "  "}, self.ctx)
        with self.assertRaises(LoiTool):
            tools_exec.chay_lenh({"lenh": "dir", "shell": "bash"}, self.ctx)

    def test_cat_output_dai(self):
        ma = "print('ĐẦU' + 'a' * 100); [print('dòng', i) for i in range(20000)]; print('CUỐI')"
        kq = tools_exec.chay_lenh({"lenh": '"%s" -c "%s"' % (PY, ma)}, self.ctx)
        self.assertTrue(kq["ok"], kq)
        self.assertIn("ĐẦU", kq["ketqua"])
        self.assertIn("CUỐI", kq["ketqua"])
        self.assertIn("[... lược ", kq["ketqua"])
        self.assertLess(len(kq["ketqua"]), 6000)

    def test_het_gio_giet_ca_cay(self):
        # cmd -> python(cha) -> python(con): hết giờ phải giết cả 3
        ma = ("import subprocess,sys,os,time;"
              "c=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)']);"
              "open('pid_con.txt','w').write(str(c.pid));"
              "open('pid_cha.txt','w').write(str(os.getpid()));"
              "print('bắt đầu chờ',flush=True);time.sleep(60)")
        bd = time.time()
        kq = tools_exec.chay_lenh({"lenh": '"%s" -c "%s"' % (PY, ma), "gioi_han_giay": 6}, self.ctx)
        tg = time.time() - bd
        self.assertFalse(kq["ok"])
        self.assertEqual(kq["ma"], "het_gio")
        self.assertIsNone(kq["ma_thoat"])
        self.assertLess(tg, 20)
        self.assertIn("HẾT GIỜ", kq["loi"])
        self.assertIn("bắt đầu chờ", kq["loi"])          # output trước khi bị giết vẫn giữ
        pid_cha, pid_con = self.doc_pid("pid_cha.txt"), self.doc_pid("pid_con.txt")
        self.assertTrue(_cho_chet(pid_cha), "tiến trình cha còn sống")
        self.assertTrue(_cho_chet(pid_con), "tiến trình con còn sống")
        self.assertTrue(any("giây" in s for s in self.tien_do), self.tien_do)   # có báo tiến độ (>5 giây)

    def test_bam_dung(self):
        threading.Timer(1.0, self.ctx.dung.set).start()
        bd = time.time()
        kq = tools_exec.chay_lenh({"lenh": "ping -n 30 127.0.0.1", "gioi_han_giay": 60}, self.ctx)
        self.assertLess(time.time() - bd, 15)
        self.assertFalse(kq["ok"])
        self.assertIn("Dừng", kq["loi"])

    def test_gioi_han_tu_cai_dat(self):
        self.ctx.cai_dat = {"agent_gioi_han_giay": 2}
        bd = time.time()
        kq = tools_exec.chay_lenh({"lenh": "ping -n 30 127.0.0.1"}, self.ctx)
        self.assertEqual(kq["ma"], "het_gio")
        self.assertLess(time.time() - bd, 12)


# ---------------------------------------------------------------------------
class TestChayPython(CoSo):
    def test_ma_tieng_viet_va_file_tam(self):
        ma = ("import sys, os\n"
              "print('Xin chào Việt Nam 日本語')\n"
              "print('lỗi stderr', file=sys.stderr)\n"
              "print('PP=' + os.environ.get('PYTHONPATH', ''))\n"
              "print('CWD=' + os.getcwd())\n"
              "print('ARGS=' + '|'.join(sys.argv[1:]))\n"
              "open('ra.txt', 'w', encoding='utf-8').write('đã ghi')\n")
        kq = tools_exec.chay_python({"ma": ma, "doi_so": ["một", "hai 2"]}, self.ctx)
        self.assertTrue(kq["ok"], kq)
        self.assertIn("Xin chào Việt Nam 日本語", kq["ketqua"])
        self.assertIn("lỗi stderr", kq["ketqua"])
        self.assertIn("PP=" + tools_exec.THU_MUC_THU_VIEN, kq["ketqua"])
        self.assertIn("CWD=" + self.goc, kq["ketqua"])
        self.assertIn("ARGS=một|hai 2", kq["ketqua"])
        self.assertEqual(kq["files"], ["ra.txt"])
        tam = os.listdir(self.tam)
        self.assertEqual(len(tam), 1)
        self.assertRegex(tam[0], r"^t3run_\d+\.py$")
        with open(os.path.join(self.tam, tam[0]), encoding="utf-8") as f:
            self.assertEqual(f.read(), ma)

    def test_duong_dan_va_loi(self):
        self.ghi("tinh.py", "import sys\nprint('tổng', sum(map(int, sys.argv[1:])))\n")
        kq = tools_exec.chay_python({"duong_dan": "tinh.py", "doi_so": ["1", "2", "3"]}, self.ctx)
        self.assertTrue(kq["ok"], kq)
        self.assertIn("tổng 6", kq["ketqua"])
        kq = tools_exec.chay_python({"ma": "raise ValueError('sai rồi')"}, self.ctx)
        self.assertFalse(kq["ok"])
        self.assertEqual(kq["ma_thoat"], 1)
        self.assertIn("Traceback", kq["loi"])
        self.assertIn("sai rồi", kq["loi"])
        for args in ({}, {"ma": "print(1)", "duong_dan": "tinh.py"}, {"duong_dan": "khong_co.py"},
                     {"duong_dan": "../ngoai.py"}):
            with self.assertRaises(LoiTool, msg=str(args)):
                tools_exec.chay_python(args, self.ctx)

    def test_het_gio_giet_ca_cay(self):
        ma = ("import subprocess, sys, time\n"
              "c = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
              "open('pid_con.txt', 'w').write(str(c.pid))\n"
              "print('đang chờ')\n"
              "time.sleep(60)\n")
        bd = time.time()
        kq = tools_exec.chay_python({"ma": ma, "gioi_han_giay": 3}, self.ctx)
        self.assertLess(time.time() - bd, 15)
        self.assertEqual(kq["ma"], "het_gio")
        self.assertIn("đang chờ", kq["loi"])
        self.assertTrue(_cho_chet(self.doc_pid("pid_con.txt")), "tiến trình con còn sống")


# ---------------------------------------------------------------------------
class TestChayPs1(CoSo):
    def test_ma_va_file(self):
        ma = ("param([string]$Ten = 'mặc định')\n"
              "Write-Output \"Xin chào $Ten - Tiếng Việt 日本語\"\n"
              "Set-Content -Path ps1.txt -Value 'Việt' -Encoding UTF8\n"
              "exit 0\n")
        kq = tools_exec.chay_ps1({"ma": ma}, self.ctx)
        self.assertTrue(kq["ok"], kq)
        self.assertIn("Xin chào mặc định - Tiếng Việt 日本語", kq["ketqua"])
        self.assertEqual(kq["files"], ["ps1.txt"])
        tam = [t for t in os.listdir(self.tam) if t.endswith(".ps1")]
        self.assertEqual(len(tam), 1)
        with open(os.path.join(self.tam, tam[0]), "rb") as f:
            self.assertTrue(f.read().startswith(codecs.BOM_UTF8))
        tools_file.ghi_file({"duong_dan": "s/tinh.ps1", "noi_dung": "Write-Output ('kết quả: ' + (2+3))\nexit 7"},
                            self.ctx)
        kq = tools_exec.chay_ps1({"duong_dan": "s/tinh.ps1"}, self.ctx)
        self.assertFalse(kq["ok"])
        self.assertEqual(kq["ma_thoat"], 7)
        self.assertIn("kết quả: 5", kq["loi"])
        with self.assertRaises(LoiTool):
            tools_exec.chay_ps1({"duong_dan": "s/khong_co.ps1"}, self.ctx)
        with self.assertRaises(LoiTool):
            tools_exec.chay_ps1({}, self.ctx)

    def test_het_gio_giet_ca_cay(self):
        ma = ("$p = Start-Process -FilePath '%s' -ArgumentList '-c','import time; time.sleep(60)' "
              "-PassThru -NoNewWindow\n"
              "Set-Content -Path pid_con.txt -Value $p.Id\n"
              "Write-Output 'chờ lâu'\n"
              "Start-Sleep -Seconds 60\n") % PY
        bd = time.time()
        kq = tools_exec.chay_ps1({"ma": ma, "gioi_han_giay": 5}, self.ctx)
        self.assertLess(time.time() - bd, 20)
        self.assertEqual(kq["ma"], "het_gio")
        self.assertIn("chờ lâu", kq["loi"])
        self.assertTrue(_cho_chet(self.doc_pid("pid_con.txt")), "tiến trình con còn sống")


if __name__ == "__main__":
    unittest.main()
