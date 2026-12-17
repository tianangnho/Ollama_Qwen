# -*- coding: utf-8 -*-
"""
Test T5 - agent/tools_desktop.py.

Chạy:  python -m unittest tests.test_tools_desktop -v      (trong thư mục Ollama_Qwen)

- Nhóm TestKhongCanDesktop: chạy ở mọi nơi (kiểm hợp đồng tool, phân tích phím, cấu trúc SendInput, cho).
- Nhóm TestNotepadThat (chỉ chạy khi đặt QWEN_TEST_DESKTOP=1 và người dùng rảnh tay >= 10 giây):
  chạy THẬT trên màn hình - mở notepad.exe, gõ 'xin chào', lưu, đọc cây UI, chụp ảnh,
  clipboard khứ hồi, rồi đóng đúng tiến trình Notepad do test mở (theo pid). Tự bỏ qua nếu không có màn
  hình tương tác (máy khóa, chạy dạng dịch vụ/CI) hoặc đặt biến môi trường QWEN_TEST_KHONG_DESKTOP=1.
  Lưu ý: trong lúc chạy (~30 giây) đừng gõ phím/bấm chuột, Notepad sẽ hiện lên trước. Nếu người dùng bấm
  sang cửa sổ khác, go_chu/bam_phim tự dừng (không gõ vào cửa sổ khác) và test báo lỗi.
  PowerShell:  $env:QWEN_TEST_DESKTOP='1'; python -m unittest discover -s tests -p test_tools_desktop.py -v
"""
import ctypes
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
import uuid
from ctypes import wintypes

THU_MUC_APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if THU_MUC_APP not in sys.path:
    sys.path.insert(0, THU_MUC_APP)

import agent  # noqa: E402
from agent.kieu import CAC_NHOM, Ctx, LoiTool  # noqa: E402

try:
    from agent import safety  # noqa: F401
except Exception:   # T2 chưa xong -> bản giả tối thiểu, CHỈ trong test
    _gia = types.ModuleType("agent.safety")

    def _duong_dan_an_toan(goc, p, *, ghi=False):
        goc_that = os.path.realpath(goc)
        that = os.path.realpath(os.path.join(goc_that, p))
        if os.path.commonpath([os.path.normcase(goc_that), os.path.normcase(that)]) != os.path.normcase(goc_that):
            raise LoiTool("Chỉ được dùng file bên trong thư mục làm việc: " + p, ma="bi_cam")
        return that

    _gia.duong_dan_an_toan = _duong_dan_an_toan
    sys.modules["agent.safety"] = _gia
    agent.safety = _gia

from agent import tools_desktop as td  # noqa: E402

TEN_TOOL = {
    "liet_ke_cua_so": "doc", "mo_chuong_trinh": "dieu_khien", "chon_cua_so": "dieu_khien",
    "doc_giao_dien": "doc", "bam_phim": "dieu_khien", "go_chu": "dieu_khien", "nhap_chuot": "dieu_khien",
    "chup_man_hinh": "doc", "doc_clipboard": "doc", "ghi_clipboard": "dieu_khien", "cho": "doc",
}


def _ctx(goc, run_id="test_t5"):
    return Ctx(run_id=run_id, goc=os.path.realpath(goc), dung=threading.Event())


def _kiem_png(test, duong_dan):
    """File PNG hợp lệ: chữ ký, khối IHDR đầu tiên, kích thước > 0, kết thúc bằng IEND."""
    with open(duong_dan, "rb") as f:
        b = f.read()
    test.assertEqual(b[:8], b"\x89PNG\r\n\x1a\n", "Sai chữ ký PNG")
    do_dai, loai = struct.unpack(">I4s", b[8:16])
    test.assertEqual(loai, b"IHDR")
    rong, cao = struct.unpack(">II", b[16:24])
    test.assertGreater(rong, 0)
    test.assertGreater(cao, 0)
    test.assertEqual(b[-8:-4], b"IEND", "PNG thiếu khối IEND (file bị cắt?)")
    return rong, cao


class TestKhongCanDesktop(unittest.TestCase):
    def test_hop_dong_tool(self):
        ds = td.lay_tools()
        self.assertEqual([t.ten for t in ds], list(TEN_TOOL))
        for t in ds:
            self.assertIn(t.nhom, CAC_NHOM)
            self.assertEqual(t.nhom, TEN_TOOL[t.ten], t.ten)
            self.assertTrue(t.mo_ta.strip())
            self.assertTrue(callable(t.ham))
            self.assertEqual(t.tham_so["type"], "object")
            for bat_buoc in t.tham_so.get("required", []):
                self.assertIn(bat_buoc, t.tham_so["properties"])
            json.dumps(t.schema_ollama(), ensure_ascii=False)
            self.assertEqual(t.thu_vien, [])

    def test_kich_thuoc_input(self):
        self.assertEqual(ctypes.sizeof(td._INPUT), 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28)

    @unittest.skipUnless(os.name == "nt", "Chỉ Windows")
    def test_phan_tich_phim(self):
        self.assertEqual(td._phan_tich_phim("ctrl+s"), [[0x11, 0x53]])
        self.assertEqual(td._phan_tich_phim("Alt+F4"), [[0x12, 0x73]])
        self.assertEqual(td._phan_tich_phim("enter"), [[0x0D]])
        self.assertEqual(td._phan_tich_phim("ctrl + shift + esc"), [[0x11, 0x10, 0x1B]])
        self.assertEqual(td._phan_tich_phim("s+ctrl"), [[0x11, 0x53]])      # phím bổ trợ luôn bấm trước
        self.assertEqual(td._phan_tich_phim("ctrl+a delete, tab"), [[0x11, 0x41], [0x2E], [0x09]])
        self.assertEqual(td._phan_tich_phim("win+r"), [[0x5B, 0x52]])
        for sai in ("", "ctrl+khong_co_phim", "abc", "+s"):
            with self.assertRaises(LoiTool) as ng:
                td._phan_tich_phim(sai)
            self.assertEqual(ng.exception.ma, "tham_so")

    def test_su_kien_unicode(self):
        ds = td._su_kien_ky_tu("à")
        self.assertEqual(len(ds), 2)
        self.assertEqual(ds[0].ki.wScan, 0xE0)
        self.assertTrue(ds[0].ki.dwFlags & td.KEYEVENTF_UNICODE)
        self.assertTrue(ds[1].ki.dwFlags & td.KEYEVENTF_KEYUP)
        self.assertEqual(len(td._su_kien_ky_tu("🎉")), 4)                   # cặp surrogate
        if os.name == "nt":
            self.assertEqual(td._su_kien_ky_tu("\n")[0].ki.wVk, 0x0D)

    def test_cho(self):
        cho = {t.ten: t for t in td.lay_tools()}["cho"].ham
        ctx = _ctx(tempfile.gettempdir())
        a = time.time()
        kq = cho({"giay": 0.2}, ctx)
        self.assertTrue(kq["ok"])
        self.assertGreaterEqual(time.time() - a, 0.18)
        ctx.dung.set()
        a = time.time()
        with self.assertRaises(LoiTool):
            cho({"giay": 30}, ctx)
        self.assertLess(time.time() - a, 1.0)
        with self.assertRaises(LoiTool) as ng:
            cho({"giay": "abc"}, _ctx(tempfile.gettempdir()))
        self.assertEqual(ng.exception.ma, "tham_so")


def _co_desktop():
    return os.name == "nt" and not os.environ.get("QWEN_TEST_KHONG_DESKTOP") and td._co_desktop_tuong_tac()


def _giay_ranh():
    """Số giây kể từ lần cuối người dùng chạm bàn phím/chuột (GetLastInputInfo)."""
    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]
    u = ctypes.WinDLL("user32")
    u.GetLastInputInfo.argtypes = [ctypes.POINTER(LASTINPUTINFO)]
    u.GetLastInputInfo.restype = wintypes.BOOL
    k = ctypes.WinDLL("kernel32")
    k.GetTickCount.restype = wintypes.DWORD
    li = LASTINPUTINFO(ctypes.sizeof(LASTINPUTINFO), 0)
    if not u.GetLastInputInfo(ctypes.byref(li)):
        return 0.0
    return ((k.GetTickCount() - li.dwTime) & 0xFFFFFFFF) / 1000.0


def _ly_do_bo_qua_that():
    """Test gõ phím THẬT chiếm bàn phím/màn hình: chỉ chạy khi được yêu cầu rõ và người dùng đang không dùng máy."""
    if not _co_desktop():
        return "Không có màn hình tương tác (máy khóa / dịch vụ / QWEN_TEST_KHONG_DESKTOP=1)"
    if os.environ.get("QWEN_TEST_DESKTOP") != "1":
        return "Test gõ phím thật cần đặt QWEN_TEST_DESKTOP=1 (và không chạm bàn phím/chuột khi chạy)"
    ranh = _giay_ranh()
    if ranh < 10 and os.environ.get("QWEN_TEST_DESKTOP_EP") != "1":
        return "Người dùng đang dùng máy (mới có thao tác %.0f giây trước) - bỏ qua để không gõ nhầm cửa sổ" % ranh
    return ""


def _pid_notepad():
    """Tập pid mọi tiến trình notepad.exe đang chạy (cả Notepad cổ điển lẫn bản Store)."""
    kq = subprocess.run(["tasklist", "/FI", "IMAGENAME eq notepad.exe", "/FO", "CSV", "/NH"],
                        capture_output=True, creationflags=0x08000000)
    pids = set()
    for dong in kq.stdout.decode("utf-8", errors="replace").splitlines():
        phan = [x.strip('"') for x in dong.split('","')]
        if len(phan) > 1 and phan[1].strip('"').isdigit():
            pids.add(int(phan[1].strip('"')))
    return pids


class _K32:
    def __init__(self):
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.OpenProcess.restype = ctypes.c_void_p
        k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k.WaitForSingleObject.restype = wintypes.DWORD
        k.WaitForSingleObject.argtypes = [ctypes.c_void_p, wintypes.DWORD]
        k.TerminateProcess.restype = wintypes.BOOL
        k.TerminateProcess.argtypes = [ctypes.c_void_p, wintypes.UINT]
        k.CloseHandle.restype = wintypes.BOOL
        k.CloseHandle.argtypes = [ctypes.c_void_p]
        self.k = k

    def cho_thoat(self, pid, giay, giet=False):
        """Chờ tiến trình pid thoát; giet=True thì TerminateProcess nếu hết giờ. Trả True nếu đã thoát."""
        h = self.k.OpenProcess(0x00100000 | 0x0001, False, pid)   # SYNCHRONIZE | PROCESS_TERMINATE
        if not h:
            return True
        try:
            if self.k.WaitForSingleObject(h, int(giay * 1000)) == 0:
                return True
            if giet:
                self.k.TerminateProcess(h, 1)
                return self.k.WaitForSingleObject(h, 3000) == 0
            return False
        finally:
            self.k.CloseHandle(h)


@unittest.skipIf(_ly_do_bo_qua_that(), _ly_do_bo_qua_that())
class TestNotepadThat(unittest.TestCase):
    def setUp(self):
        self.goc = os.path.realpath(tempfile.mkdtemp(prefix="t5_desktop_"))
        self.addCleanup(shutil.rmtree, self.goc, True)
        self.ctx = _ctx(self.goc, run_id="t5_" + uuid.uuid4().hex[:6])
        self.addCleanup(td._CUA_SO_CHON.pop, self.ctx.run_id, None)
        self.T = {t.ten: t for t in td.lay_tools()}

    def chay(self, ten, **args):
        kq = self.T[ten].ham(args, self.ctx)
        self.assertTrue(kq["ok"], "%s lỗi: %s" % (ten, kq.get("loi")))
        return kq

    def _dong_notepad(self, hwnd, pid, pid_truoc):
        """Đóng tab của test; chỉ đóng hẳn tiến trình Notepad nếu chính test mở nó (pid không có từ trước)."""
        w = td._w()
        if hwnd and w.IsWindow(hwnd):
            try:
                self.T["chon_cua_so"].ham({"hwnd": hwnd}, self.ctx)
                self.T["bam_phim"].ham({"phim": "ctrl+s"}, self.ctx)   # lưu vào file tạm -> đóng tab không bị hỏi
                time.sleep(0.5)
                self.T["bam_phim"].ham({"phim": "ctrl+w"}, self.ctx)
                time.sleep(0.8)
            except LoiTool:
                pass
        if not pid or pid in pid_truoc:
            return                                         # Notepad của người dùng: không đụng tới
        if td._ten_tien_trinh(pid).lower() != "notepad.exe":
            return
        k = _K32()
        if hwnd and w.IsWindow(hwnd):
            w.PostMessageW(hwnd, td.WM_CLOSE, 0, 0)
        if not k.cho_thoat(pid, 5):
            k.cho_thoat(pid, 0, giet=True)

    def test_kich_ban_notepad(self):
        ten_file = "t5_kiemtra_%s.txt" % uuid.uuid4().hex[:8]
        duong_file = os.path.join(self.goc, ten_file)
        with open(duong_file, "w", encoding="utf-8"):
            pass
        pid_truoc = _pid_notepad()

        # 1. Mở Notepad với file tạm (tab riêng, không đụng tab cũ của người dùng)
        kq = self.chay("mo_chuong_trinh", duong_dan="notepad.exe", doi_so=[duong_file])
        hwnd, pid = kq.get("hwnd"), kq.get("pid_cua_so")
        if not hwnd:
            het = time.time() + 8
            while not hwnd and time.time() < het:
                for h, p, tieu_de in td._cac_cua_so():
                    if ten_file in tieu_de:
                        hwnd, pid = h, p
                time.sleep(0.3)
        self.addCleanup(self._dong_notepad, hwnd, pid, pid_truoc)
        self.assertTrue(hwnd, "Không thấy cửa sổ Notepad: " + kq["ketqua"])

        # 2. Liệt kê cửa sổ có Notepad
        self.chay("cho", giay=1.5)                 # Notepad (bản Store) cần chút thời gian để sẵn sàng
        ds = self.chay("liet_ke_cua_so")["ketqua"]
        self.assertIn(ten_file, ds)
        self.assertIn(str(hwnd), ds)

        # 3. Chọn cửa sổ theo một phần tiêu đề (không phân biệt hoa thường)
        kq = self.chay("chon_cua_so", tieu_de=ten_file.upper())
        self.assertEqual(kq["hwnd"], hwnd)
        w = td._w()
        self.assertTrue(td._cung_tien_trinh(w.GetForegroundWindow(), hwnd), kq["ketqua"])

        # 4. Gõ chữ có dấu rồi Ctrl+S, đọc lại file
        self.chay("go_chu", chu="xin chào")
        self.chay("cho", giay=0.5)
        self.chay("bam_phim", phim="ctrl+s")
        noi_dung = ""
        het = time.time() + 6
        while time.time() < het:
            with open(duong_file, "rb") as f:
                noi_dung = f.read().decode("utf-8-sig", errors="replace")
            if noi_dung:
                break
            time.sleep(0.3)
        self.assertEqual(noi_dung.strip("\r\n"), "xin chào")

        # 5. Đọc cây UI (cửa sổ đang chọn): phải thấy khung soạn thảo và chữ vừa gõ
        cay = self.chay("doc_giao_dien", toi_da=150)["ketqua"]
        self.assertIn("Window", cay)
        self.assertTrue("Document" in cay or "Edit" in cay, cay[:1500])
        self.assertIn("xin chào", cay, cay[:3000])

        # 6. Chụp cửa sổ Notepad và toàn màn hình -> PNG hợp lệ trong thư mục làm việc
        kq = self.chay("chup_man_hinh", duong_dan="anh/notepad.png", cua_so=ten_file)
        self.assertEqual(kq["files"], ["anh/notepad.png"])
        rong, cao = _kiem_png(self, os.path.join(self.goc, "anh", "notepad.png"))
        self.assertGreater(rong, 100)
        self.assertGreater(cao, 50)
        kq = self.chay("chup_man_hinh")
        self.assertEqual(kq["files"], ["man_hinh.png"])
        _kiem_png(self, os.path.join(self.goc, "man_hinh.png"))
        with self.assertRaises(LoiTool) as ng:                     # không cho ghi ra ngoài thư mục làm việc
            self.T["chup_man_hinh"].ham({"duong_dan": "../ngoai.png"}, self.ctx)
        self.assertEqual(ng.exception.ma, "bi_cam")

        # 7. Clipboard khứ hồi (giữ lại clipboard cũ của người dùng)
        cu = td._doc_clipboard()
        try:
            mau = "Xin chào 日本語 🎉\nDòng 2"
            self.chay("ghi_clipboard", chu=mau)
            self.assertEqual(self.chay("doc_clipboard")["ketqua"], mau)
        finally:
            if cu is not None:
                td._ghi_clipboard(cu)


@unittest.skipUnless(_co_desktop(), "Không có màn hình tương tác")
class TestDesktopKhongGoPhim(unittest.TestCase):
    """Cần màn hình nhưng KHÔNG gõ phím/không đổi cửa sổ trước: an toàn khi người dùng đang dùng máy."""

    def setUp(self):
        self.goc = os.path.realpath(tempfile.mkdtemp(prefix="t5_desktop_"))
        self.addCleanup(shutil.rmtree, self.goc, True)
        self.ctx = _ctx(self.goc)
        self.T = {t.ten: t for t in td.lay_tools()}

    def test_liet_ke_va_chup_man_hinh(self):
        kq = self.T["liet_ke_cua_so"].ham({}, self.ctx)
        self.assertTrue(kq["ok"])
        self.assertRegex(kq["ketqua"], r"^\d+ · .+ · .+")
        kq = self.T["chup_man_hinh"].ham({"duong_dan": "toan"}, self.ctx)
        self.assertEqual(kq["files"], ["toan.png"])
        _kiem_png(self, os.path.join(self.goc, "toan.png"))

    def test_clipboard_khu_hoi(self):
        cu = td._doc_clipboard()
        try:
            mau = "Xin chào 日本語 🎉\nDòng 2"
            self.assertTrue(self.T["ghi_clipboard"].ham({"chu": mau}, self.ctx)["ok"])
            self.assertEqual(self.T["doc_clipboard"].ham({}, self.ctx)["ketqua"], mau)
        finally:
            if cu is not None:
                td._ghi_clipboard(cu)

    def test_loi_tham_so(self):
        with self.assertRaises(LoiTool) as ng:
            self.T["chon_cua_so"].ham({"tieu_de": "khong_co_cua_so_nay_%s" % uuid.uuid4().hex}, self.ctx)
        self.assertEqual(ng.exception.ma, "khong_tim_thay")
        with self.assertRaises(LoiTool) as ng:
            self.T["mo_chuong_trinh"].ham({"duong_dan": "khong_co_chuong_trinh_nay_%s" % uuid.uuid4().hex},
                                          self.ctx)
        self.assertEqual(ng.exception.ma, "khong_tim_thay")
        with self.assertRaises(LoiTool) as ng:
            self.T["nhap_chuot"].ham({"x": "a", "y": 1}, self.ctx)
        self.assertEqual(ng.exception.ma, "tham_so")


if __name__ == "__main__":
    unittest.main(verbosity=2)
