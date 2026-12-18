# -*- coding: utf-8 -*-
"""
Thư viện ngoài cho Agent (file Word/Excel/PDF và vẽ hình) - xem DESIGN_AGENT.md mục 7.

- Cài bằng `pip install --target thu_vien\\` (thư mục cạnh app.py): không cần quyền admin,
  xóa thư mục thu_vien\\ là gỡ sạch.
- Nếu có sẵn wheel trong cai_dat\\wheels\\ (do `setup.bat /tai-truoc` tải về) thì cài từ đó trước,
  không cần Internet; không được mới thử lại qua Internet.
- Chạy được dưới pythonw (không có console): mọi output của pip đọc qua PIPE rồi đẩy vào ghi_dong.
- Import module này không có tác dụng phụ. Chỉ dùng thư viện chuẩn.

Dùng từ dòng lệnh (setup.bat gọi):
    python -c "import sys; sys.path.insert(0, r'<thư mục app>'); from agent import deps; sys.exit(deps.main(['cai']))"
    lệnh: trang-thai | cai [gói...] | tai-wheel <thư mục đích> <phiên bản python, vd 3.12> <nền tảng, vd win_amd64>
"""
import importlib
import importlib.util
import os
import subprocess
import sys
import threading
from typing import Callable, Dict, List, Optional

try:  # Python 3.8+
    import importlib.metadata as _metadata
except ImportError:  # pragma: no cover
    _metadata = None

GOI = [  # (tên pip, module import, dùng cho)
    ("python-docx", "docx", "Word"),
    ("openpyxl", "openpyxl", "Excel"),
    ("reportlab", "reportlab", "PDF"),
    ("pypdf", "pypdf", "Đọc PDF"),
    ("matplotlib", "matplotlib", "Vẽ biểu đồ"),
    ("pillow", "PIL", "Vẽ sơ đồ, hình"),
]

THU_MUC_APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
THU_MUC_THU_VIEN = os.path.join(THU_MUC_APP, "thu_vien")
THU_MUC_WHEEL = os.path.join(THU_MUC_APP, "cai_dat", "wheels")   # wheel tải sẵn (setup.bat /tai-truoc)

CREATE_NO_WINDOW = 0x08000000
_khoa_cai = threading.Lock()   # chỉ cho 1 lần cài chạy cùng lúc


# ---------------------------------------------------------------- sys.path & trạng thái
def _cung_duong_dan(a: str, b: str) -> bool:
    try:
        return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))
    except Exception:
        return False


def them_vao_sys_path() -> None:
    """Chèn THU_MUC_THU_VIEN vào sys.path (ngay sau thư mục script) nếu thư mục tồn tại. Gọi nhiều lần không sao."""
    if not os.path.isdir(THU_MUC_THU_VIEN):
        return
    if any(isinstance(p, str) and _cung_duong_dan(p, THU_MUC_THU_VIEN) for p in sys.path):
        return
    # Đặt trước site-packages để bản trong thu_vien\ được ưu tiên hơn bản cũ (nếu máy có cài sẵn)
    sys.path.insert(1 if sys.path else 0, THU_MUC_THU_VIEN)
    # Thư mục có thể vừa được tạo: bỏ bộ nhớ đệm "không tìm thấy" của importlib
    sys.path_importer_cache.pop(THU_MUC_THU_VIEN, None)
    importlib.invalidate_caches()


def _phien_ban(goi: str, module: str) -> Optional[str]:
    if _metadata is not None:
        try:
            return _metadata.version(goi)
        except Exception:
            pass
    m = sys.modules.get(module)
    v = getattr(m, "__version__", None) if m is not None else None
    return str(v) if v else None


def trang_thai() -> List[Dict]:
    """[{"goi","module","da_cai","phien_ban","dung_cho"}] cho từng gói trong GOI. Không import thư viện (nhanh)."""
    them_vao_sys_path()
    kq = []
    for goi, module, dung_cho in GOI:
        try:
            da_cai = module in sys.modules or importlib.util.find_spec(module) is not None
        except Exception:
            da_cai = False
        kq.append({"goi": goi, "module": module, "da_cai": bool(da_cai),
                   "phien_ban": _phien_ban(goi, module) if da_cai else None, "dung_cho": dung_cho})
    return kq


# ---------------------------------------------------------------- cài đặt
def _python_exe() -> str:
    """pythonw.exe chạy pip cũng được (stdout=PIPE), nhưng ưu tiên python.exe cạnh nó cho chắc."""
    exe = sys.executable or "python"
    thu_muc, ten = os.path.split(exe)
    if ten.lower() == "pythonw.exe":
        py = os.path.join(thu_muc, "python.exe")
        if os.path.isfile(py):
            return py
    return exe


def _co_pip() -> bool:
    try:
        return importlib.util.find_spec("pip") is not None
    except Exception:
        return False


def _co_wheel() -> bool:
    try:
        return any(f.lower().endswith(".whl") for f in os.listdir(THU_MUC_WHEEL))
    except OSError:
        return False


def _ghi_an_toan(ghi_dong: Callable[[str], None]) -> Callable[[str], None]:
    """Bọc ghi_dong: nếu nó lỗi (vd trình duyệt đã đóng kết nối) thì thôi gọi, pip vẫn chạy tiếp cho xong."""
    hong = []

    def ghi(chu: str) -> None:
        if hong:
            return
        try:
            ghi_dong(chu)
        except Exception:
            hong.append(1)
    return ghi


def _chuan_hoa_goi(goi: Optional[List[str]]) -> List[str]:
    """Đổi tên module ("docx") sang tên pip ("python-docx"). Raise ValueError nếu gói không nằm trong GOI."""
    theo_ten = {}
    for ten_pip, module, _ in GOI:
        theo_ten[ten_pip.lower()] = ten_pip
        theo_ten[module.lower()] = ten_pip
    kq = []
    for g in goi or []:
        ten = theo_ten.get(str(g).strip().lower())
        if not ten:
            raise ValueError("Gói '%s' không nằm trong danh sách được phép (%s)."
                             % (g, ", ".join(x[0] for x in GOI)))
        if ten not in kq:
            kq.append(ten)
    return kq


def _chay_pip(doi_so: List[str], ghi: Callable[[str], None]) -> tuple:
    """Chạy `python -m pip <doi_so>`, đẩy từng dòng output vào ghi. Trả (mã thoát, có báo thiếu pip)."""
    lenh = [_python_exe(), "-m", "pip"] + doi_so
    env = dict(os.environ)
    env.update({"PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1",
                "PIP_DISABLE_PIP_VERSION_CHECK": "1", "PIP_NO_INPUT": "1", "PIP_PROGRESS_BAR": "off"})
    p = subprocess.Popen(lenh, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         env=env, cwd=THU_MUC_APP, creationflags=CREATE_NO_WINDOW)
    thieu_pip = False
    try:
        for dong in iter(p.stdout.readline, b""):
            chu = dong.decode("utf-8", errors="replace").rstrip("\r\n")
            if "No module named pip" in chu:
                thieu_pip = True
            if chu.strip():
                ghi(chu)
    finally:
        try:
            p.stdout.close()
        except Exception:
            pass
        ma = p.wait()
    return ma, thieu_pip


def _huong_dan_ensurepip(ghi: Callable[[str], None]) -> None:
    ghi("[LỖI] Python này chưa có pip. Mở cửa sổ lệnh và chạy:")
    ghi('    "%s" -m ensurepip --upgrade' % _python_exe())
    ghi("rồi bấm 'Cài thư viện' lần nữa (hoặc chạy lại setup.bat).")


def cai(goi: Optional[List[str]], ghi_dong: Callable[[str], None]) -> bool:
    """
    Cài thư viện vào THU_MUC_THU_VIEN bằng pip --target. Trả True nếu xong (mã thoát 0).
    goi = None/[] -> các gói trong GOI còn thiếu (đủ hết thì không gọi pip, trả True);
    goi = [...]   -> cài/nâng cấp đúng các gói đó (tên pip hoặc tên module trong GOI; gói lạ -> False).
    Không bao giờ raise; mọi thông báo (tiếng Việt) và log pip đi qua ghi_dong.
    """
    ghi = _ghi_an_toan(ghi_dong)
    try:
        ds = _chuan_hoa_goi(goi)
    except ValueError as e:
        ghi("[LỖI] %s" % e)
        return False
    if not ds:
        ds = [d["goi"] for d in trang_thai() if not d["da_cai"]]
        if not ds:
            ghi("Đã đủ thư viện: %s." % ", ".join(g[0] for g in GOI))
            return True

    if not _khoa_cai.acquire(blocking=False):
        ghi("[LỖI] Đang có một lần cài thư viện khác chạy. Chờ xong rồi thử lại.")
        return False
    try:
        if not _co_pip():
            _huong_dan_ensurepip(ghi)
            return False
        ghi("Cài vào %s: %s" % (THU_MUC_THU_VIEN, " ".join(ds)))
        chung = ["install", "--target", THU_MUC_THU_VIEN, "--upgrade"]
        ma, thieu_pip = None, False
        try:
            if _co_wheel():
                ghi("Thử cài từ bộ wheel có sẵn (không cần Internet): %s" % THU_MUC_WHEEL)
                ma, thieu_pip = _chay_pip(chung + ["--no-index", "--find-links", THU_MUC_WHEEL] + ds, ghi)
                if ma != 0 and not thieu_pip:
                    ghi("Bộ wheel có sẵn không dùng được (thiếu gói hoặc khác phiên bản Python), thử qua Internet...")
            if ma != 0 and not thieu_pip:
                ma, thieu_pip = _chay_pip(chung + ds, ghi)
        except OSError as e:
            ghi("[LỖI] Không chạy được pip: %s" % e)
            return False
        if thieu_pip:
            _huong_dan_ensurepip(ghi)
            return False
        if ma != 0:
            ghi("[LỖI] pip báo lỗi (mã %s). Kiểm tra kết nối Internet/proxy rồi thử lại." % ma)
            ghi("Nếu lỗi 'Access is denied' / 'đang được dùng': tắt app Qwen Offline rồi chạy lại setup.bat.")
            return False
        them_vao_sys_path()
        sys.path_importer_cache.pop(THU_MUC_THU_VIEN, None)
        importlib.invalidate_caches()
        ghi("Xong: đã cài %s." % ", ".join(ds))
        return True
    except Exception as e:  # không để lỗi lạ làm sập luồng HTTP
        ghi("[LỖI] Lỗi khi cài thư viện: %s" % e)
        return False
    finally:
        _khoa_cai.release()


def tai_wheel(thu_muc: str, phien_ban_python: str, nen_tang: str, ghi_dong: Callable[[str], None]) -> bool:
    """Tải wheel của mọi gói trong GOI (kèm phụ thuộc) cho máy khác: Python `phien_ban_python` (vd "3.12"),
    nền tảng `nen_tang` (vd "win_amd64"). Dùng cho `setup.bat /tai-truoc`. Không bao giờ raise."""
    ghi = _ghi_an_toan(ghi_dong)
    if not _co_pip():
        _huong_dan_ensurepip(ghi)
        return False
    try:
        os.makedirs(thu_muc, exist_ok=True)
        ma, thieu_pip = _chay_pip(["download", "--dest", thu_muc, "--only-binary=:all:",
                                   "--platform", nen_tang, "--python-version", phien_ban_python,
                                   "--implementation", "cp"] + [g[0] for g in GOI], ghi)
    except OSError as e:
        ghi("[LỖI] Không chạy được pip: %s" % e)
        return False
    if thieu_pip:
        _huong_dan_ensurepip(ghi)
        return False
    return ma == 0


# ---------------------------------------------------------------- dòng lệnh (setup.bat)
def _in(chu: str) -> None:
    print(chu, flush=True)


def main(argv: Optional[List[str]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    lenh = argv[0] if argv else "trang-thai"
    if lenh == "trang-thai":
        # Mỗi dòng: OK|THIEU <tab> gói <tab> phiên bản <tab> dùng cho  (setup.bat đọc dòng này)
        for d in trang_thai():
            _in("\t".join(["OK" if d["da_cai"] else "THIEU", d["goi"], d["phien_ban"] or "", d["dung_cho"]]))
        return 0
    if lenh == "cai":
        return 0 if cai(argv[1:] or None, _in) else 1
    if lenh == "tai-wheel" and len(argv) == 4:
        return 0 if tai_wheel(argv[1], argv[2], argv[3], _in) else 1
    _in("Cách dùng: trang-thai | cai [gói...] | tai-wheel <thư mục> <phiên bản python> <nền tảng>")
    return 2


if __name__ == "__main__":
    sys.exit(main())
