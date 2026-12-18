# -*- coding: utf-8 -*-
"""Test agent/deps.py (T8). Không gọi mạng/pip thật: subprocess.Popen được thay bằng bản giả.
Chạy: python -m unittest tests.test_deps -v   (trong thư mục app)
"""
import io
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

THU_MUC_APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if THU_MUC_APP not in sys.path:
    sys.path.insert(0, THU_MUC_APP)

from agent import deps  # noqa: E402


class PopenGia:
    """Giả subprocess.Popen: ghi lại lệnh, trả output và mã thoát định sẵn (theo thứ tự từng lần gọi)."""

    def __init__(self, ket_qua):
        self.ket_qua = list(ket_qua)   # [(mã thoát, "output nhiều dòng"), ...]
        self.cac_lan = []              # [(lenh, kwargs), ...]

    def __call__(self, lenh, **kw):
        self.cac_lan.append((lenh, kw))
        ma, out = self.ket_qua.pop(0) if self.ket_qua else (0, "")
        p = mock.Mock()
        p.stdout = io.BytesIO(out.encode("utf-8"))
        p.wait.return_value = ma
        return p


class CoSo(unittest.TestCase):
    def setUp(self):
        self.tam = tempfile.mkdtemp(prefix="qo_test_deps_")
        self.thu_vien = os.path.join(self.tam, "thu_vien")
        self.wheel = os.path.join(self.tam, "wheels")
        self.sys_path_cu = list(sys.path)
        self.p = [mock.patch.object(deps, "THU_MUC_THU_VIEN", self.thu_vien),
                  mock.patch.object(deps, "THU_MUC_WHEEL", self.wheel),
                  mock.patch.object(deps, "_co_pip", return_value=True)]
        for x in self.p:
            x.start()
        self.dong = []

    def tearDown(self):
        for x in self.p:
            x.stop()
        sys.path[:] = self.sys_path_cu
        shutil.rmtree(self.tam, ignore_errors=True)

    def ghi(self, chu):
        self.dong.append(chu)

    def chay_cai(self, goi, ket_qua, thieu=None):
        """Chạy deps.cai với Popen giả; `thieu` = danh sách module coi như chưa cài (mặc định: tất cả)."""
        thieu = [m for _, m, _ in deps.GOI] if thieu is None else thieu
        tt = [{"goi": g, "module": m, "da_cai": m not in thieu, "phien_ban": None, "dung_cho": d}
              for g, m, d in deps.GOI]
        gia = PopenGia(ket_qua)
        with mock.patch.object(deps.subprocess, "Popen", gia), \
                mock.patch.object(deps, "trang_thai", return_value=tt):
            kq = deps.cai(goi, self.ghi)
        return kq, gia


class TestHangSo(unittest.TestCase):
    def test_goi_va_thu_muc(self):
        self.assertEqual([g[0] for g in deps.GOI], ["python-docx", "openpyxl", "reportlab", "pypdf",
                                                    "matplotlib", "pillow"])
        self.assertEqual([g[1] for g in deps.GOI], ["docx", "openpyxl", "reportlab", "pypdf", "matplotlib", "PIL"])
        self.assertEqual(os.path.normcase(deps.THU_MUC_THU_VIEN),
                         os.path.normcase(os.path.join(THU_MUC_APP, "thu_vien")))


class TestSysPath(CoSo):
    def test_khong_co_thu_muc_thi_khong_them(self):
        deps.them_vao_sys_path()
        self.assertNotIn(self.thu_vien, sys.path)

    def test_them_mot_lan_idempotent(self):
        os.makedirs(self.thu_vien)
        deps.them_vao_sys_path()
        deps.them_vao_sys_path()
        deps.them_vao_sys_path()
        self.assertEqual(sum(1 for p in sys.path if os.path.normcase(p) == os.path.normcase(self.thu_vien)), 1)
        self.assertEqual(sys.path.index(self.thu_vien), 1)   # ngay sau thư mục script, trước site-packages

    def test_khac_hoa_thuong_van_coi_la_mot(self):
        os.makedirs(self.thu_vien)
        sys.path.append(self.thu_vien.upper())
        deps.them_vao_sys_path()
        self.assertNotIn(self.thu_vien, sys.path)


class TestTrangThai(CoSo):
    def test_nhan_ra_goi_trong_thu_vien(self):
        # Gói giả nằm trong thu_vien\ (kèm dist-info để đọc phiên bản)
        os.makedirs(os.path.join(self.thu_vien, "qo_gia_co"))
        open(os.path.join(self.thu_vien, "qo_gia_co", "__init__.py"), "w").close()
        di = os.path.join(self.thu_vien, "qo_gia_co-1.2.3.dist-info")
        os.makedirs(di)
        with open(os.path.join(di, "METADATA"), "w", encoding="utf-8") as f:
            f.write("Metadata-Version: 2.1\nName: qo-gia-co\nVersion: 1.2.3\n")
        goi = [("qo-gia-co", "qo_gia_co", "Thử"), ("qo-gia-khong", "qo_gia_khong_co_dau", "Không có")]
        with mock.patch.object(deps, "GOI", goi):
            tt = deps.trang_thai()
        self.assertEqual(tt[0], {"goi": "qo-gia-co", "module": "qo_gia_co", "da_cai": True,
                                 "phien_ban": "1.2.3", "dung_cho": "Thử"})
        self.assertEqual(tt[1]["da_cai"], False)
        self.assertIsNone(tt[1]["phien_ban"])
        self.assertNotIn("qo_gia_co", sys.modules)   # chỉ tìm, không import

    def test_dung_khoa_dung_api(self):
        tt = deps.trang_thai()
        self.assertEqual(len(tt), len(deps.GOI))
        for d in tt:
            self.assertEqual(set(d), {"goi", "module", "da_cai", "phien_ban", "dung_cho"})
            self.assertIsInstance(d["da_cai"], bool)


class TestCai(CoSo):
    def test_lenh_pip_dung(self):
        kq, gia = self.chay_cai(["python-docx", "openpyxl"], [(0, "Collecting python-docx\r\nSuccessfully installed\n")])
        self.assertTrue(kq)
        self.assertEqual(len(gia.cac_lan), 1)
        lenh, kw = gia.cac_lan[0]
        self.assertEqual(lenh[1:], ["-m", "pip", "install", "--target", self.thu_vien, "--upgrade",
                                    "python-docx", "openpyxl"])
        self.assertEqual(kw["creationflags"] & 0x08000000, 0x08000000)
        self.assertEqual(kw["stdout"], deps.subprocess.PIPE)
        self.assertEqual(kw["stderr"], deps.subprocess.STDOUT)
        self.assertEqual(kw["stdin"], deps.subprocess.DEVNULL)
        self.assertIn("Collecting python-docx", self.dong)       # log pip đi qua ghi_dong, bỏ \r\n
        self.assertTrue(any(d.startswith("Xong") for d in self.dong))

    def test_ten_module_doi_sang_ten_pip_va_bo_trung(self):
        kq, gia = self.chay_cai(["docx", "python-docx", "PYPDF"], [(0, "")])
        self.assertTrue(kq)
        self.assertEqual(gia.cac_lan[0][0][-2:], ["python-docx", "pypdf"])

    def test_goi_la_bi_tu_choi(self):
        kq, gia = self.chay_cai(["requests"], [(0, "")])
        self.assertFalse(kq)
        self.assertEqual(gia.cac_lan, [])
        self.assertIn("không nằm trong danh sách", self.dong[-1])

    def test_none_chi_cai_goi_thieu(self):
        kq, gia = self.chay_cai(None, [(0, "")], thieu=["reportlab"])
        self.assertTrue(kq)
        self.assertEqual(gia.cac_lan[0][0][-1], "reportlab")
        self.assertNotIn("openpyxl", gia.cac_lan[0][0])

    def test_du_het_thi_khong_goi_pip(self):
        kq, gia = self.chay_cai([], [(0, "")], thieu=[])
        self.assertTrue(kq)
        self.assertEqual(gia.cac_lan, [])
        self.assertIn("Đã đủ", self.dong[-1])

    def test_pip_loi_mang(self):
        kq, _ = self.chay_cai(None, [(1, "ERROR: Could not find a version that satisfies the requirement\n")])
        self.assertFalse(kq)
        self.assertTrue(any("pip báo lỗi" in d for d in self.dong))

    def test_thieu_pip_trong_output(self):
        kq, _ = self.chay_cai(None, [(1, "C:\\Python\\python.exe: No module named pip\n")])
        self.assertFalse(kq)
        self.assertTrue(any("ensurepip" in d for d in self.dong))

    def test_thieu_pip_truoc_khi_chay(self):
        with mock.patch.object(deps, "_co_pip", return_value=False):
            kq, gia = self.chay_cai(None, [(0, "")])
        self.assertFalse(kq)
        self.assertEqual(gia.cac_lan, [])
        self.assertTrue(any("ensurepip" in d for d in self.dong))

    def test_popen_loi_oserror(self):
        with mock.patch.object(deps.subprocess, "Popen", side_effect=FileNotFoundError("không có python")), \
                mock.patch.object(deps, "trang_thai", return_value=[]):
            kq = deps.cai(["pypdf"], self.ghi)
        self.assertFalse(kq)
        self.assertTrue(any("Không chạy được pip" in d for d in self.dong))
        self.assertTrue(deps._khoa_cai.acquire(blocking=False))   # khóa đã được nhả
        deps._khoa_cai.release()

    def test_ghi_dong_loi_khong_lam_hong(self):
        def ghi_hong(_):
            raise BrokenPipeError("trình duyệt đã đóng")
        gia = PopenGia([(0, "a\nb\nc\n")])
        with mock.patch.object(deps.subprocess, "Popen", gia):
            self.assertTrue(deps.cai(["pypdf"], ghi_hong))

    def test_dang_cai_thi_tu_choi_lan_hai(self):
        deps._khoa_cai.acquire()
        try:
            kq, gia = self.chay_cai(["pypdf"], [(0, "")])
        finally:
            deps._khoa_cai.release()
        self.assertFalse(kq)
        self.assertEqual(gia.cac_lan, [])

    def test_pythonw_doi_sang_python(self):
        os.makedirs(os.path.join(self.tam, "py"))
        pyw = os.path.join(self.tam, "py", "pythonw.exe")
        py = os.path.join(self.tam, "py", "python.exe")
        for f in (pyw, py):
            open(f, "w").close()
        with mock.patch.object(deps.sys, "executable", pyw):
            kq, gia = self.chay_cai(["pypdf"], [(0, "")])
        self.assertTrue(kq)
        self.assertEqual(gia.cac_lan[0][0][0], py)

    def test_wheel_co_san_cai_offline_truoc(self):
        os.makedirs(self.wheel)
        open(os.path.join(self.wheel, "pypdf-5.0.0-py3-none-any.whl"), "w").close()
        kq, gia = self.chay_cai(["pypdf"], [(0, "")])
        self.assertTrue(kq)
        self.assertEqual(len(gia.cac_lan), 1)
        lenh = gia.cac_lan[0][0]
        self.assertIn("--no-index", lenh)
        self.assertEqual(lenh[lenh.index("--find-links") + 1], self.wheel)

    def test_wheel_hong_thi_thu_qua_internet(self):
        os.makedirs(self.wheel)
        open(os.path.join(self.wheel, "pypdf-5.0.0-py3-none-any.whl"), "w").close()
        kq, gia = self.chay_cai(["pypdf"], [(1, "ERROR: No matching distribution\n"), (0, "")])
        self.assertTrue(kq)
        self.assertEqual(len(gia.cac_lan), 2)
        self.assertNotIn("--no-index", gia.cac_lan[1][0])

    def test_thanh_cong_thi_them_sys_path(self):
        def tao_thu_muc(lenh, **kw):
            os.makedirs(self.thu_vien, exist_ok=True)   # pip --target tạo thư mục
            return PopenGia([(0, "")])(lenh, **kw)
        with mock.patch.object(deps.subprocess, "Popen", side_effect=tao_thu_muc):
            self.assertTrue(deps.cai(["pypdf"], self.ghi))
        self.assertIn(self.thu_vien, sys.path)


class TestDongLenh(CoSo):
    def test_trang_thai_in_tab(self):
        tt = [{"goi": "python-docx", "module": "docx", "da_cai": True, "phien_ban": "1.1.2", "dung_cho": "Word"},
              {"goi": "pypdf", "module": "pypdf", "da_cai": False, "phien_ban": None, "dung_cho": "Đọc PDF"}]
        ra = []
        with mock.patch.object(deps, "trang_thai", return_value=tt), mock.patch.object(deps, "_in", ra.append):
            self.assertEqual(deps.main(["trang-thai"]), 0)
        self.assertEqual(ra, ["OK\tpython-docx\t1.1.2\tWord", "THIEU\tpypdf\t\tĐọc PDF"])

    def test_cai_tra_ma_thoat(self):
        with mock.patch.object(deps, "cai", return_value=False) as c, mock.patch.object(deps, "_in"):
            self.assertEqual(deps.main(["cai"]), 1)
        self.assertIsNone(c.call_args[0][0])
        with mock.patch.object(deps, "cai", return_value=True) as c, mock.patch.object(deps, "_in"):
            self.assertEqual(deps.main(["cai", "pypdf"]), 0)
        self.assertEqual(c.call_args[0][0], ["pypdf"])

    def test_tai_wheel(self):
        gia = PopenGia([(0, "Saved x.whl\n")])
        with mock.patch.object(deps.subprocess, "Popen", gia):
            self.assertTrue(deps.tai_wheel(self.wheel, "3.12", "win_amd64", self.ghi))
        lenh = gia.cac_lan[0][0]
        self.assertEqual(lenh[1:5], ["-m", "pip", "download", "--dest"])
        for x in ("--only-binary=:all:", "win_amd64", "3.12", "python-docx", "pypdf"):
            self.assertIn(x, lenh)
        self.assertTrue(os.path.isdir(self.wheel))

    def test_lenh_sai(self):
        with mock.patch.object(deps, "_in"):
            self.assertEqual(deps.main(["linh-tinh"]), 2)


if __name__ == "__main__":
    unittest.main()
