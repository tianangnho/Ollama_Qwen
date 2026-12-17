# -*- coding: utf-8 -*-
"""
Tool điều khiển phần mềm khác trên máy (T5) - xem DESIGN_AGENT.md mục 4.1 (tools_desktop).

Chỉ dùng thư viện chuẩn:
  - ctypes: liệt kê cửa sổ (EnumWindows), đưa cửa sổ lên trước, gõ phím/chuột (SendInput, gõ Unicode
    bằng KEYEVENTF_UNICODE nên gõ được tiếng Việt/Nhật), clipboard Unicode.
  - PowerShell 5.1: chụp màn hình (System.Drawing) và đọc cây điều khiển (System.Windows.Automation).

Toạ độ: mọi toạ độ (doc_giao_dien, nhap_chuot) là pixel THẬT của màn hình (chế độ DPI per-monitor),
nên dùng thẳng toạ độ doc_giao_dien trả về cho nhap_chuot là nhấp đúng chỗ dù màn hình phóng to 125%/150%.

Module chỉ xuất lay_tools(); import không có tác dụng phụ (DLL nạp lười lúc tool chạy).
"""
import base64
import ctypes
import hashlib
import os
import re
import shutil
import subprocess
import threading
import time
from contextlib import contextmanager
from ctypes import wintypes

from agent.kieu import NHOM_DIEU_KHIEN, NHOM_DOC, LoiTool, ToolDef, ok

CREATE_NO_WINDOW = 0x08000000
CREATE_NEW_CONSOLE = 0x00000010
TOI_DA_KY_TU = 6000

# Cửa sổ đã chọn theo từng run: {run_id: hwnd}. go_chu/bam_phim tự đưa cửa sổ này lên trước khi gõ,
# vì lúc người dùng bấm "Cho chạy" trên trình duyệt thì trình duyệt đang ở trước.
_CUA_SO_CHON = {}
_KHOA = threading.Lock()
_TIEN_TRINH = []   # giữ Popen đã mở để không bị ResourceWarning khi bị thu gom

# ---------------------------------------------------------------------------
# Cấu trúc Win32 (đúng kích thước cho cả 32 và 64-bit)
# ---------------------------------------------------------------------------
ULONG_PTR = ctypes.c_size_t
LONG_PTR = ctypes.c_ssize_t

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002
SW_RESTORE = 9
WM_CLOSE = 0x0010
GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_APPWINDOW = 0x00040000
DWMWA_CLOAKED = 14
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
DESKTOP_SWITCHDESKTOP = 0x0100
DPI_PER_MONITOR_V2 = -4
HWND_MESSAGE = -3


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]


class _INPUT_U(ctypes.Union):
    _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT), ("hi", _HARDWAREINPUT)]


class _INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUT_U)]   # 40 byte trên 64-bit, 28 byte trên 32-bit


class _ApiWin:
    """Khai báo argtypes/restype cho mọi hàm Win32 dùng tới (bản WinDLL riêng, không đụng ctypes.windll chung)."""

    def __init__(self):
        u = ctypes.WinDLL("user32", use_last_error=True)
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        H, B, D, U, I = wintypes.HWND, wintypes.BOOL, wintypes.DWORD, wintypes.UINT, ctypes.c_int
        HANDLE = ctypes.c_void_p

        self.WNDENUMPROC = ctypes.WINFUNCTYPE(B, H, wintypes.LPARAM)

        def khai(dll, ten, res, *args):
            f = getattr(dll, ten)
            f.restype = res
            f.argtypes = list(args)
            setattr(self, ten, f)

        khai(u, "EnumWindows", B, self.WNDENUMPROC, wintypes.LPARAM)
        khai(u, "IsWindow", B, H)
        khai(u, "IsWindowVisible", B, H)
        khai(u, "IsIconic", B, H)
        khai(u, "GetWindowTextLengthW", I, H)
        khai(u, "GetWindowTextW", I, H, wintypes.LPWSTR, I)
        khai(u, "GetWindowThreadProcessId", D, H, ctypes.POINTER(D))
        khai(u, "GetForegroundWindow", H)
        khai(u, "SetForegroundWindow", B, H)
        khai(u, "BringWindowToTop", B, H)
        khai(u, "ShowWindow", B, H, I)
        khai(u, "PostMessageW", B, H, U, wintypes.WPARAM, wintypes.LPARAM)
        khai(u, "AttachThreadInput", B, D, D, B)
        khai(u, "SendInput", U, U, ctypes.POINTER(_INPUT), I)
        khai(u, "MapVirtualKeyW", U, U, U)
        khai(u, "VkKeyScanW", ctypes.c_short, wintypes.WCHAR)
        khai(u, "SetCursorPos", B, I, I)
        khai(u, "GetDoubleClickTime", U)
        khai(u, "OpenClipboard", B, H)
        khai(u, "CloseClipboard", B)
        khai(u, "EmptyClipboard", B)
        khai(u, "IsClipboardFormatAvailable", B, U)
        khai(u, "GetClipboardData", HANDLE, U)
        khai(u, "SetClipboardData", HANDLE, U, HANDLE)
        khai(u, "CreateWindowExW", H, D, wintypes.LPCWSTR, wintypes.LPCWSTR, D, I, I, I, I,
             H, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID)
        khai(u, "DestroyWindow", B, H)
        khai(u, "OpenInputDesktop", HANDLE, D, B, D)
        khai(u, "CloseDesktop", B, HANDLE)
        self.GetWindowLongPtrW = None
        for ten in ("GetWindowLongPtrW", "GetWindowLongW"):   # 32-bit không có ...PtrW
            if hasattr(u, ten):
                f = getattr(u, ten)
                f.restype = LONG_PTR
                f.argtypes = [H, I]
                self.GetWindowLongPtrW = f
                break
        self.SetThreadDpiAwarenessContext = None
        if hasattr(u, "SetThreadDpiAwarenessContext"):          # Windows 10 1607+
            khai(u, "SetThreadDpiAwarenessContext", ctypes.c_void_p, ctypes.c_void_p)

        khai(k, "GetCurrentThreadId", D)
        khai(k, "GlobalAlloc", HANDLE, U, ctypes.c_size_t)
        khai(k, "GlobalLock", ctypes.c_void_p, HANDLE)
        khai(k, "GlobalUnlock", B, HANDLE)
        khai(k, "GlobalFree", HANDLE, HANDLE)
        khai(k, "GlobalSize", ctypes.c_size_t, HANDLE)
        khai(k, "OpenProcess", HANDLE, D, B, D)
        khai(k, "CloseHandle", B, HANDLE)
        khai(k, "QueryFullProcessImageNameW", B, HANDLE, D, wintypes.LPWSTR, ctypes.POINTER(D))
        khai(k, "GetModuleHandleW", wintypes.HMODULE, wintypes.LPCWSTR)

        self.DwmGetWindowAttribute = None
        try:
            d = ctypes.WinDLL("dwmapi")
            khai(d, "DwmGetWindowAttribute", ctypes.c_long, H, D, ctypes.c_void_p, D)
        except (OSError, AttributeError):
            pass


_API = None


def _w():
    global _API
    if os.name != "nt":
        raise LoiTool("Tool điều khiển máy tính chỉ chạy trên Windows", ma="loi")
    with _KHOA:
        if _API is None:
            _API = _ApiWin()
    return _API


@contextmanager
def _dpi_that():
    """Trong khối này luồng hiện tại dùng toạ độ pixel thật (per-monitor DPI v2), rồi trả lại như cũ."""
    f = _w().SetThreadDpiAwarenessContext
    cu = f(DPI_PER_MONITOR_V2) if f else None
    try:
        yield
    finally:
        if cu:
            f(cu)


def _co_desktop_tuong_tac():
    """True nếu đang có màn hình tương tác (đã đăng nhập, không khóa máy, không phải session dịch vụ)."""
    if os.name != "nt":
        return False
    try:
        w = _w()
        h = w.OpenInputDesktop(0, False, DESKTOP_SWITCHDESKTOP)
        if not h:
            return False
        w.CloseDesktop(h)
        return True
    except Exception:
        return False


def _can_desktop():
    if not _co_desktop_tuong_tac():
        raise LoiTool("Không có màn hình tương tác (máy đang khóa màn hình hoặc app chạy dạng dịch vụ). "
                      "Mở khóa máy rồi thử lại.", ma="loi")


# ---------------------------------------------------------------------------
# Cửa sổ
# ---------------------------------------------------------------------------
def _tieu_de(hwnd):
    w = _w()
    n = w.GetWindowTextLengthW(hwnd)
    if n <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(n + 2)
    w.GetWindowTextW(hwnd, buf, n + 2)
    return buf.value


def _pid_cua(hwnd):
    pid = wintypes.DWORD(0)
    _w().GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def _ten_tien_trinh(pid, _cache={}):
    if pid in _cache:
        return _cache[pid]
    w = _w()
    ten = "?"
    h = w.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if h:
        try:
            buf = ctypes.create_unicode_buffer(1024)
            n = wintypes.DWORD(1024)
            if w.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
                ten = os.path.basename(buf.value)
        finally:
            w.CloseHandle(h)
    if len(_cache) > 500:
        _cache.clear()
    _cache[pid] = ten
    return ten


def _bi_an(hwnd):
    """Cửa sổ 'ma' (UWP bị ẩn - cloaked) hoặc cửa sổ công cụ thì không liệt kê."""
    w = _w()
    if w.DwmGetWindowAttribute:
        v = wintypes.DWORD(0)
        if w.DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, ctypes.byref(v), ctypes.sizeof(v)) == 0 and v.value:
            return True
    if w.GetWindowLongPtrW:
        ex = w.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
        if ex & WS_EX_TOOLWINDOW and not ex & WS_EX_APPWINDOW:
            return True
    return False


def _cac_cua_so():
    """[(hwnd, pid, tiêu đề)] các cửa sổ nhìn thấy, có tiêu đề, theo thứ tự trên-xuống (z-order)."""
    w = _w()
    kq = []

    def goi_lai(hwnd, _lp):
        try:
            if w.IsWindowVisible(hwnd):
                td = _tieu_de(hwnd)
                if td and td != "Program Manager" and not _bi_an(hwnd):
                    kq.append((hwnd, _pid_cua(hwnd), td))
        except Exception:
            pass
        return True

    w.EnumWindows(w.WNDENUMPROC(goi_lai), 0)
    return kq


def _hwnd_tu_tham_so(gia_tri):
    """Nhận số hwnd (int hoặc chuỗi số/0x..) -> int hoặc None."""
    if isinstance(gia_tri, bool) or gia_tri is None:
        return None
    if isinstance(gia_tri, (int, float)):
        return int(gia_tri)
    s = str(gia_tri).strip()
    if re.fullmatch(r"\d+", s):
        return int(s)
    if re.fullmatch(r"0x[0-9a-fA-F]+", s):
        return int(s, 16)
    return None


def _tim_cua_so(tieu_de=None, hwnd=None):
    """-> (hwnd, tiêu đề). Raise LoiTool(khong_tim_thay) kèm danh sách gợi ý."""
    w = _w()
    h = _hwnd_tu_tham_so(hwnd)
    if h is None and tieu_de is not None:
        h = _hwnd_tu_tham_so(tieu_de) if re.fullmatch(r"\s*(\d{3,}|0x[0-9a-fA-F]+)\s*", str(tieu_de)) else None
    if h is not None:
        if not w.IsWindow(h):
            raise LoiTool("Không có cửa sổ hwnd=%s (có thể đã đóng). Gọi liet_ke_cua_so để xem lại." % h,
                          ma="khong_tim_thay")
        return h, _tieu_de(h)
    td = str(tieu_de or "").strip()
    if not td:
        raise LoiTool("Cần 'tieu_de' (một phần tiêu đề cửa sổ) hoặc 'hwnd'", ma="tham_so")
    ds = _cac_cua_so()
    tim = td.casefold()
    dung_het = [x for x in ds if x[2].casefold() == tim]
    chua = [x for x in ds if tim in x[2].casefold()]
    chon = (dung_het or chua)
    if not chon:
        goi_y = "\n".join("%s · %s" % (x[0], x[2]) for x in ds[:20])
        raise LoiTool("Không thấy cửa sổ có tiêu đề chứa '%s'. Các cửa sổ đang mở:\n%s" % (td, goi_y),
                      ma="khong_tim_thay")
    return chon[0][0], chon[0][2]


def _cung_tien_trinh(hwnd_a, hwnd_b):
    if not hwnd_a or not hwnd_b:
        return False
    return hwnd_a == hwnd_b or _pid_cua(hwnd_a) == _pid_cua(hwnd_b)


def _gui_input(ds):
    if not ds:
        return
    w = _w()
    n = len(ds)
    mang = (_INPUT * n)(*ds)
    da_gui = w.SendInput(n, mang, ctypes.sizeof(_INPUT))
    if da_gui != n:
        raise LoiTool("Windows chặn gửi phím/chuột (SendInput lỗi %d). Cửa sổ đích có thể đang chạy quyền "
                      "Administrator hoặc màn hình đang khóa." % ctypes.get_last_error(), ma="loi")


def _kich_hoat(hwnd, cho_giay=1.5):
    """Restore + đưa cửa sổ lên trước. Trả True nếu nó (hoặc hộp thoại của nó) đang ở trước."""
    w = _w()
    if w.IsIconic(hwnd):
        w.ShowWindow(hwnd, SW_RESTORE)
        time.sleep(0.2)
    if _cung_tien_trinh(w.GetForegroundWindow(), hwnd):
        return True
    # Windows chỉ cho SetForegroundWindow nếu tiến trình mình vừa gửi input -> gửi một cú "di chuột 0 px".
    di = _INPUT(type=INPUT_MOUSE)
    di.mi = _MOUSEINPUT(0, 0, 0, MOUSEEVENTF_MOVE, 0, 0)
    try:
        _gui_input([di])
    except LoiTool:
        pass
    w.SetForegroundWindow(hwnd)
    w.BringWindowToTop(hwnd)
    if not _doi_truoc(hwnd, 0.3):
        # Cách 2: gắn hàng đợi input với cửa sổ đang ở trước rồi đổi.
        fg = w.GetForegroundWindow()
        t_fg = w.GetWindowThreadProcessId(fg, None) if fg else 0
        t_ta = w.GetCurrentThreadId()
        gan = bool(t_fg) and t_fg != t_ta and w.AttachThreadInput(t_ta, t_fg, True)
        try:
            w.BringWindowToTop(hwnd)
            w.SetForegroundWindow(hwnd)
        finally:
            if gan:
                w.AttachThreadInput(t_ta, t_fg, False)
    return _doi_truoc(hwnd, cho_giay)


def _doi_truoc(hwnd, giay):
    w = _w()
    het = time.time() + giay
    while True:
        if _cung_tien_trinh(w.GetForegroundWindow(), hwnd):
            return True
        if time.time() >= het:
            return False
        time.sleep(0.05)


def _chuan_bi_go(ctx):
    """Trước khi gõ phím: đưa cửa sổ đã chọn của run này lên trước. Trả mô tả cửa sổ đích."""
    _can_desktop()
    w = _w()
    hwnd = _CUA_SO_CHON.get(ctx.run_id)
    if hwnd and w.IsWindow(hwnd):
        if not _kich_hoat(hwnd):
            raise LoiTool("Không đưa được cửa sổ '%s' lên trước nên không gõ (tránh gõ nhầm cửa sổ khác). "
                          "Gọi chon_cua_so lại hoặc nhap_chuot vào cửa sổ đó." % _tieu_de(hwnd), ma="loi")
        time.sleep(0.1)
        return "cửa sổ '%s'" % _tieu_de(w.GetForegroundWindow()), hwnd
    fg = w.GetForegroundWindow()
    td = _tieu_de(fg) if fg else ""
    if not fg or "qwen offline" in td.casefold():
        raise LoiTool("Chưa chọn cửa sổ để gõ. Gọi chon_cua_so (hoặc mo_chuong_trinh) trước.", ma="tham_so")
    return "cửa sổ đang ở trước '%s'" % td, fg


def _con_focus(hwnd_dich):
    """Cửa sổ đích (hoặc hộp thoại cùng tiến trình) còn ở trước không. Người dùng bấm sang cửa sổ khác
    giữa chừng thì phải dừng gõ ngay, không được gõ vào cửa sổ của họ."""
    return _cung_tien_trinh(_w().GetForegroundWindow(), hwnd_dich)


_LOI_MAT_FOCUS = ("Cửa sổ đích không còn ở trước (người dùng vừa bấm sang cửa sổ khác?) nên đã DỪNG gõ "
                  "để không gõ nhầm chỗ")


# ---------------------------------------------------------------------------
# Bàn phím
# ---------------------------------------------------------------------------
_VK_MO_RONG = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2C, 0x2D, 0x2E, 0x5B, 0x5C, 0x5D, 0x6F, 0x90,
               0xA3, 0xA5}
_TEN_PHIM = {
    "ctrl": 0x11, "control": 0x11, "ctl": 0x11, "alt": 0x12, "menu_alt": 0x12, "shift": 0x10,
    "win": 0x5B, "windows": 0x5B, "lwin": 0x5B, "rwin": 0x5C, "cmd": 0x5B,
    "enter": 0x0D, "return": 0x0D, "tab": 0x09, "esc": 0x1B, "escape": 0x1B, "space": 0x20,
    "spacebar": 0x20, "backspace": 0x08, "bksp": 0x08, "delete": 0x2E, "del": 0x2E, "insert": 0x2D,
    "ins": 0x2D, "home": 0x24, "end": 0x23, "pageup": 0x21, "pgup": 0x21, "pagedown": 0x22, "pgdn": 0x22,
    "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27,
    "len": 0x26, "xuong": 0x28, "trai": 0x25, "phai": 0x27,
    "capslock": 0x14, "numlock": 0x90, "scrolllock": 0x91, "printscreen": 0x2C, "prtsc": 0x2C,
    "pause": 0x13, "apps": 0x5D, "contextmenu": 0x5D,
    "plus": 0xBB, "minus": 0xBD, "comma": 0xBC, "period": 0xBE, "dot": 0xBE,
    "volumeup": 0xAF, "volumedown": 0xAE, "volumemute": 0xAD,
}
_PHIM_BO_TRO = {0x10, 0x11, 0x12, 0x5B, 0x5C}
for _i in range(1, 25):
    _TEN_PHIM["f%d" % _i] = 0x6F + _i
del _i


def _phan_tich_to_hop(s):
    """'ctrl+shift+s' -> [vk...] (phím bổ trợ trước, phím chính cuối). Raise LoiTool nếu sai."""
    if s.endswith("+"):          # 'ctrl++' hoặc '+' = phím dấu cộng
        phan = [p for p in s[:-1].split("+") if p] + ["+"]
    else:
        phan = s.split("+")
    vks = []
    for p in phan:
        p = p.strip()
        if not p:
            raise LoiTool("Tổ hợp phím sai: '%s'" % s, ma="tham_so")
        ten = p.lower().replace("_", "").replace("-", "") if len(p) > 1 else p
        if len(p) > 1 and ten in _TEN_PHIM:
            vks.append(_TEN_PHIM[ten])
        elif len(p) == 1:
            ch = p
            if "a" <= ch.lower() <= "z":
                vks.append(ord(ch.upper()))
            elif "0" <= ch <= "9":
                vks.append(ord(ch))
            else:
                ma = _w().VkKeyScanW(ch) if os.name == "nt" else -1
                if ma == -1 or ma & 0xFF == 0xFF:
                    raise LoiTool("Bàn phím hiện tại không có phím '%s'" % ch, ma="tham_so")
                if ma & 0x100:
                    vks.append(0x10)
                if ma & 0x200:
                    vks.append(0x11)
                if ma & 0x400:
                    vks.append(0x12)
                vks.append(ma & 0xFF)
        else:
            raise LoiTool("Không biết phím '%s'. Dùng ví dụ: ctrl+s, alt+f4, enter, tab, esc, up/down/left/right, "
                          "home, end, pageup, delete, backspace, f1..f12, win+r" % p, ma="tham_so")
    # bỏ trùng, đưa phím bổ trợ lên trước
    gon = []
    for v in vks:
        if v not in gon:
            gon.append(v)
    return [v for v in gon if v in _PHIM_BO_TRO] + [v for v in gon if v not in _PHIM_BO_TRO]


def _phan_tich_phim(chuoi):
    """'ctrl+a delete, ctrl+s' -> [[vk...], ...] (nhiều tổ hợp cách nhau bởi dấu cách hoặc dấu phẩy)."""
    s = str(chuoi or "").strip()
    if not s:
        raise LoiTool("Thiếu 'phim' (ví dụ 'ctrl+s', 'alt+f4', 'enter')", ma="tham_so")
    s = re.sub(r"(?<=\w)\s*\+\s*(?=\w)", "+", s)     # 'ctrl + s' -> 'ctrl+s'
    return [_phan_tich_to_hop(x) for x in re.split(r"[\s,]+", s) if x]


def _su_kien_phim(vk, len_):
    w = _w()
    co = KEYEVENTF_KEYUP if len_ else 0
    if vk in _VK_MO_RONG:
        co |= KEYEVENTF_EXTENDEDKEY
    i = _INPUT(type=INPUT_KEYBOARD)
    i.ki = _KEYBDINPUT(vk, w.MapVirtualKeyW(vk, 0) & 0xFFFF, co, 0, 0)
    return i


def _bam_to_hop(vks):
    ds = [_su_kien_phim(v, False) for v in vks] + [_su_kien_phim(v, True) for v in reversed(vks)]
    _gui_input(ds)


def _su_kien_unicode(don_vi, len_):
    i = _INPUT(type=INPUT_KEYBOARD)
    i.ki = _KEYBDINPUT(0, don_vi, KEYEVENTF_UNICODE | (KEYEVENTF_KEYUP if len_ else 0), 0, 0)
    return i


def _su_kien_ky_tu(ch):
    """Một ký tự -> danh sách INPUT (xuống dòng/tab gửi phím thật, còn lại gửi Unicode)."""
    if ch == "\n":
        return [_su_kien_phim(0x0D, False), _su_kien_phim(0x0D, True)]
    if ch == "\t":
        return [_su_kien_phim(0x09, False), _su_kien_phim(0x09, True)]
    b = ch.encode("utf-16-le")
    don_vi = [int.from_bytes(b[i:i + 2], "little") for i in range(0, len(b), 2)]   # cặp surrogate cho emoji
    ds = []
    for d in don_vi:
        ds += [_su_kien_unicode(d, False), _su_kien_unicode(d, True)]
    return ds


# ---------------------------------------------------------------------------
# Clipboard
# ---------------------------------------------------------------------------
@contextmanager
def _mo_clipboard():
    w = _w()
    # Cửa sổ ẩn (message-only) làm chủ clipboard: OpenClipboard(NULL) rồi EmptyClipboard có thể làm SetClipboardData lỗi.
    hwnd = w.CreateWindowExW(0, "STATIC", "qwen_clipboard", 0, 0, 0, 0, 0, HWND_MESSAGE, None,
                             w.GetModuleHandleW(None), None)
    try:
        het = time.time() + 2.0
        while not w.OpenClipboard(hwnd):
            if time.time() > het:
                raise LoiTool("Clipboard đang bị chương trình khác giữ, thử lại sau", ma="loi")
            time.sleep(0.05)
        try:
            yield w
        finally:
            w.CloseClipboard()
    finally:
        if hwnd:
            w.DestroyWindow(hwnd)


def _doc_clipboard():
    """-> chuỗi, hoặc None nếu clipboard không có chữ."""
    with _mo_clipboard() as w:
        if not w.IsClipboardFormatAvailable(CF_UNICODETEXT):
            return None
        h = w.GetClipboardData(CF_UNICODETEXT)
        if not h:
            return None
        p = w.GlobalLock(h)
        if not p:
            return None
        try:
            n = w.GlobalSize(h) // 2
            s = ctypes.wstring_at(p, n) if n else ""
        finally:
            w.GlobalUnlock(h)
        i = s.find("\x00")
        return s if i < 0 else s[:i]


def _ghi_clipboard(chu):
    du_lieu = (chu + "\x00").encode("utf-16-le")
    with _mo_clipboard() as w:
        w.EmptyClipboard()
        h = w.GlobalAlloc(GMEM_MOVEABLE, len(du_lieu))
        if not h:
            raise LoiTool("Không cấp phát được bộ nhớ cho clipboard", ma="loi")
        p = w.GlobalLock(h)
        if not p:
            w.GlobalFree(h)
            raise LoiTool("Không khóa được bộ nhớ clipboard", ma="loi")
        ctypes.memmove(p, du_lieu, len(du_lieu))
        w.GlobalUnlock(h)
        if not w.SetClipboardData(CF_UNICODETEXT, h):
            w.GlobalFree(h)      # chỉ giải phóng khi Windows KHÔNG nhận (nhận rồi thì clipboard sở hữu)
            raise LoiTool("Ghi clipboard thất bại (lỗi %d)" % ctypes.get_last_error(), ma="loi")


# ---------------------------------------------------------------------------
# PowerShell (chụp màn hình, UI Automation)
# ---------------------------------------------------------------------------
def _exe_powershell():
    p = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "WindowsPowerShell", "v1.0",
                     "powershell.exe")
    return p if os.path.isfile(p) else "powershell"


def _b64(s):
    return base64.b64encode(s.encode("utf-8")).decode("ascii")


_PS_DAU = r"""
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false
function Giai-Ma([string]$s) { [System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($s)) }
# Biên dịch C# một lần rồi giữ DLL trong %TEMP% (tên có mã băm nguồn) -> lần sau nhanh hơn ~2-3 giây.
function Nap-Kieu([string]$ma, [string]$csB64, [string[]]$thamChieu) {
  $dll = Join-Path $env:TEMP ('qwen_agent_' + $ma + '.dll')
  if (-not (Test-Path $dll)) {
    $tam = $dll + '.' + $PID + '.tmp'
    try {
      Add-Type -TypeDefinition (Giai-Ma $csB64) -ReferencedAssemblies $thamChieu -OutputAssembly $tam -OutputType Library
      Move-Item -LiteralPath $tam -Destination $dll -Force
    } catch {
      Remove-Item -LiteralPath $tam -ErrorAction SilentlyContinue
      Add-Type -TypeDefinition (Giai-Ma $csB64) -ReferencedAssemblies $thamChieu
      return
    }
  }
  Add-Type -LiteralPath $dll
}
"""

_CS_DPI = r"""
using System; using System.Runtime.InteropServices;
public static class T5Dpi {
  [DllImport("user32.dll")] static extern bool SetProcessDpiAwarenessContext(IntPtr c);
  [DllImport("user32.dll")] static extern bool SetProcessDPIAware();
  public static void Bat() {
    try { if (SetProcessDpiAwarenessContext(new IntPtr(-4))) return; } catch {}
    try { SetProcessDPIAware(); } catch {}
  }
}
"""

_CS_ANH = r"""
using System; using System.Drawing; using System.Drawing.Imaging; using System.Runtime.InteropServices;
public static class T5Anh {
  [StructLayout(LayoutKind.Sequential)] public struct RECT { public int L, T, R, B; }
  [DllImport("user32.dll")] static extern bool SetProcessDpiAwarenessContext(IntPtr c);
  [DllImport("user32.dll")] static extern bool SetProcessDPIAware();
  [DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr h, out RECT r);
  [DllImport("user32.dll")] static extern bool PrintWindow(IntPtr h, IntPtr hdc, uint f);
  [DllImport("user32.dll")] static extern int GetSystemMetrics(int i);
  [DllImport("dwmapi.dll")] static extern int DwmGetWindowAttribute(IntPtr h, int a, out RECT r, int n);
  public static string Chup(long so, string duongDan) {
    try { if (!SetProcessDpiAwarenessContext(new IntPtr(-4))) SetProcessDPIAware(); } catch { try { SetProcessDPIAware(); } catch {} }
    Bitmap anh;
    if (so == 0) {
      int x = GetSystemMetrics(76), y = GetSystemMetrics(77), w = GetSystemMetrics(78), h = GetSystemMetrics(79);
      anh = new Bitmap(w, h, PixelFormat.Format24bppRgb);
      using (Graphics g = Graphics.FromImage(anh)) { g.CopyFromScreen(x, y, 0, 0, new Size(w, h), CopyPixelOperation.SourceCopy); }
    } else {
      IntPtr hw = new IntPtr(so);
      RECT wr; if (!GetWindowRect(hw, out wr)) throw new Exception("Không lấy được vị trí cửa sổ");
      RECT fr; if (DwmGetWindowAttribute(hw, 9, out fr, Marshal.SizeOf(typeof(RECT))) != 0) fr = wr;
      int W = wr.R - wr.L, H = wr.B - wr.T;
      if (W <= 0 || H <= 0) throw new Exception("Cửa sổ có kích thước 0 (đang thu nhỏ?)");
      using (Bitmap day = new Bitmap(W, H, PixelFormat.Format24bppRgb)) {
        bool daVe;
        using (Graphics g = Graphics.FromImage(day)) {
          IntPtr hdc = g.GetHdc();
          try { daVe = PrintWindow(hw, hdc, 2); } finally { g.ReleaseHdc(hdc); }
        }
        if (!daVe) {
          using (Graphics g = Graphics.FromImage(day)) { g.CopyFromScreen(wr.L, wr.T, 0, 0, new Size(W, H), CopyPixelOperation.SourceCopy); }
        }
        int cx = Math.Max(0, fr.L - wr.L), cy = Math.Max(0, fr.T - wr.T);
        int cw = Math.Min(W - cx, fr.R - fr.L), ch = Math.Min(H - cy, fr.B - fr.T);
        if (cw <= 0 || ch <= 0) { cx = 0; cy = 0; cw = W; ch = H; }
        anh = day.Clone(new Rectangle(cx, cy, cw, ch), PixelFormat.Format24bppRgb);
      }
    }
    using (anh) { anh.Save(duongDan, ImageFormat.Png); return anh.Width + "x" + anh.Height; }
  }
}
"""

_PS_CHUP = _PS_DAU + r"""
try {
  Nap-Kieu '__MA_CS__' '__CS__' @('System.Drawing')
  $kq = [T5Anh]::Chup([long]__HWND__, (Giai-Ma '__DUONG_DAN__'))
  [Console]::Out.WriteLine('OK ' + $kq)
} catch {
  [Console]::Out.WriteLine('LOI: ' + $_.Exception.Message)
  exit 2
}
"""

_PS_UIA = _PS_DAU + r"""
try {
  Nap-Kieu '__MA_CS__' '__CS__' @('System')
  [T5Dpi]::Bat()
  Add-Type -AssemblyName UIAutomationClient
  Add-Type -AssemblyName UIAutomationTypes
  $goc = [System.Windows.Automation.AutomationElement]::FromHandle([IntPtr]::new([long]__HWND__))
  $walker = [System.Windows.Automation.TreeWalker]::ControlViewWalker
  $vp = [System.Windows.Automation.ValuePattern]::Pattern
  $tp = [System.Windows.Automation.TextPattern]::Pattern
  $script:dem = 0
  $script:cat = $false
  $toiDa = __TOI_DA__
  $sauToiDa = 30
  $het = (Get-Date).AddSeconds(__GIAY__)
  function Lam-Gon([string]$s, [int]$n) {
    if ($s -eq $null) { return '' }
    $s = ($s -replace "\r?\n", ' ⏎ ') -replace "[\x00-\x08\x0B\x0C\x0E-\x1F]", ''
    if ($s.Length -gt $n) { $s = $s.Substring(0, $n) + '…' }
    return $s
  }
  function Ghi-PhanTu($el, [int]$sau) {
    try {
      $c = $el.Current
      $loai = $c.ControlType.ProgrammaticName -replace '^ControlType\.', ''
      $dong = ('  ' * $sau) + $loai + ' · ' + (Lam-Gon $c.Name 120) + ' · ' + $c.AutomationId
      $r = $c.BoundingRectangle
      if (-not $r.IsEmpty -and -not [double]::IsInfinity($r.Width) -and $r.Width -gt 0 -and $r.Height -gt 0) {
        $dong += ' · (' + [int]($r.X + $r.Width / 2) + ',' + [int]($r.Y + $r.Height / 2) + ')'
      }
      if (-not $c.IsEnabled) { $dong += ' [tắt]' }
      $p = $null
      $gt = $null
      if ($el.TryGetCurrentPattern($vp, [ref]$p)) { $gt = $p.Current.Value }
      elseif (($loai -eq 'Document' -or $loai -eq 'Edit') -and $el.TryGetCurrentPattern($tp, [ref]$p)) {
        $gt = $p.DocumentRange.GetText(400)
      }
      if ($gt) { $dong += ' = "' + (Lam-Gon $gt 300) + '"' }
      [Console]::Out.WriteLine($dong)
    } catch {
      [Console]::Out.WriteLine(('  ' * $sau) + '(phần tử không đọc được)')
    }
    $script:dem++
  }
  function Duyet-Cay($el, [int]$sau) {
    if ($script:dem -ge $toiDa -or (Get-Date) -gt $het) { $script:cat = $true; return }
    Ghi-PhanTu $el $sau
    if ($sau -ge $sauToiDa) { return }
    try { $con = $walker.GetFirstChild($el) } catch { return }
    while ($con -ne $null) {
      if ($script:dem -ge $toiDa -or (Get-Date) -gt $het) { $script:cat = $true; return }
      Duyet-Cay $con ($sau + 1)
      try { $con = $walker.GetNextSibling($con) } catch { $con = $null }
    }
  }
  Duyet-Cay $goc 0
  if ($script:cat) {
    [Console]::Out.WriteLine('[... đã dừng ở ' + $script:dem + ' phần tử; tăng toi_da hoặc chọn cửa sổ nhỏ hơn để xem thêm]')
    # Cây bị cắt: vẫn liệt kê các ô nhập chữ (Edit/Document) vì đó là chỗ agent hay cần nhất.
    $CT = [System.Windows.Automation.ControlType]
    $P = [System.Windows.Automation.AutomationElement]::ControlTypeProperty
    $dk = New-Object System.Windows.Automation.OrCondition @(
      (New-Object System.Windows.Automation.PropertyCondition $P, $CT::Edit),
      (New-Object System.Windows.Automation.PropertyCondition $P, $CT::Document))
    $o = $goc.FindAll([System.Windows.Automation.TreeScope]::Descendants, $dk)
    if ($o.Count -gt 0) {
      [Console]::Out.WriteLine('Các ô nhập chữ trong cửa sổ:')
      $toiDa = $script:dem + 20
      $het = (Get-Date).AddSeconds(15)
      foreach ($e in $o) { if ($script:dem -ge $toiDa) { break }; Ghi-PhanTu $e 1 }
    }
  }
} catch {
  [Console]::Out.WriteLine('LOI: ' + $_.Exception.Message)
  exit 2
}
"""


def _nhung_cs(script, cs):
    """Chèn mã C# (base64) và mã băm của nó (đặt tên DLL lưu tạm) vào script PowerShell."""
    ma = hashlib.sha1(cs.encode("utf-8")).hexdigest()[:12]
    return script.replace("__MA_CS__", ma).replace("__CS__", _b64(cs))


def _chay_ps(script, ctx, gioi_han=60):
    """Chạy script PowerShell (ẩn cửa sổ, -EncodedCommand). Trả (mã thoát, stdout UTF-8). Hủy được bằng ctx.dung."""
    lenh = [_exe_powershell(), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
            "-EncodedCommand", base64.b64encode(script.encode("utf-16-le")).decode("ascii")]
    p = subprocess.Popen(lenh, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         creationflags=CREATE_NO_WINDOW, close_fds=True)
    het = time.time() + gioi_han
    while True:
        try:
            out, err = p.communicate(timeout=0.25)
            break
        except subprocess.TimeoutExpired:
            if ctx.dung.is_set() or time.time() > het:
                p.kill()
                p.communicate()
                if ctx.dung.is_set():
                    raise LoiTool("Người dùng đã bấm Dừng", ma="loi")
                raise LoiTool("PowerShell chạy quá %d giây" % gioi_han, ma="het_gio")
    chu = out.decode("utf-8", errors="replace").lstrip("\ufeff")
    if p.returncode != 0 and not chu.strip():
        chu = "LOI: " + err.decode("utf-8", errors="replace")[:1000]
    return p.returncode, chu


def _cat(chu, toi_da=TOI_DA_KY_TU):
    if len(chu) <= toi_da:
        return chu
    return chu[:toi_da - 80] + "\n[... lược %d ký tự ...]" % (len(chu) - (toi_da - 80))


# ---------------------------------------------------------------------------
# Các tool
# ---------------------------------------------------------------------------
def _liet_ke_cua_so(args, ctx):
    _can_desktop()
    w = _w()
    fg = w.GetForegroundWindow()
    chon = _CUA_SO_CHON.get(ctx.run_id)
    dong = []
    for hwnd, pid, td in _cac_cua_so():
        ghi_chu = ""
        if hwnd == chon:
            ghi_chu += "  ← đã chọn"
        if hwnd == fg:
            ghi_chu += "  ← đang ở trước"
        dong.append("%s · %s · %s%s" % (hwnd, _ten_tien_trinh(pid), td, ghi_chu))
    if not dong:
        return ok("Không có cửa sổ nào đang mở")
    return ok(_cat("\n".join(dong)), so_cua_so=len(dong))


def _la_url(s):
    return bool(re.match(r"^[a-zA-Z][a-zA-Z0-9+.\-]{1,}:(//|[^\\])", s)) and not re.match(r"^[a-zA-Z]:\\", s)


_DUOI_SCRIPT = {".bat", ".cmd", ".ps1", ".psm1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".wsh", ".hta", ".lnk",
                ".url", ".msi", ".reg", ".scr", ".jar", ".py", ".pyw", ".cpl", ".msc"}


def _mo_chuong_trinh(args, ctx):
    _can_desktop()
    w = _w()
    p = str(args.get("duong_dan") or "").strip().strip('"')
    if not p:
        raise LoiTool("Thiếu 'duong_dan' (tên/đường dẫn chương trình, file hoặc URL)", ma="tham_so")
    doi_so = args.get("doi_so") or []
    if isinstance(doi_so, str):
        doi_so = [doi_so]
    if not isinstance(doi_so, list):
        raise LoiTool("'doi_so' phải là danh sách chuỗi", ma="tham_so")
    doi_so = [str(x) for x in doi_so]
    truoc = {x[0] for x in _cac_cua_so()}

    pid = None
    cach = ""
    ten_goi = ""
    if _la_url(p):
        os.startfile(p)
        cach = "URL"
    else:
        duong = os.path.expandvars(os.path.expanduser(p))
        if not os.path.isabs(duong) and os.path.exists(os.path.join(ctx.goc, duong)):
            duong = os.path.join(ctx.goc, duong)
        exe = None
        if os.path.isfile(duong) and duong.lower().endswith((".exe", ".com")):
            exe = os.path.abspath(duong)
        elif not os.path.exists(duong):
            exe = shutil.which(duong) or (shutil.which(duong + ".exe") if not os.path.splitext(duong)[1] else None)
        if exe:
            pr = subprocess.Popen([exe] + doi_so, cwd=ctx.goc, stdin=subprocess.DEVNULL,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                  creationflags=CREATE_NEW_CONSOLE, close_fds=True)
            pid = pr.pid
            with _KHOA:
                _TIEN_TRINH[:] = [x for x in _TIEN_TRINH if x.poll() is None][-20:] + [pr]
            ten_goi = os.path.splitext(os.path.basename(exe))[0].lower()
            cach = exe
        else:
            # File tài liệu, thư mục, hoặc tên app trong "App Paths" (excel, winword...): để Windows mở.
            # Script/shortcut thì KHÔNG mở ở đây: nội dung chúng không qua danh sách cấm của safety.
            if os.path.isfile(duong) and os.path.splitext(duong)[1].lower() in _DUOI_SCRIPT:
                raise LoiTool("Không mở file script/shortcut (%s) bằng mo_chuong_trinh. Dùng chay_lenh/chay_ps1/chay_python "
                              "để chạy (có kiểm tra an toàn và hỏi duyệt)." % os.path.splitext(duong)[1].lower(), ma="bi_cam")
            try:
                if doi_so:
                    os.startfile(duong, arguments=subprocess.list2cmdline(doi_so))
                else:
                    os.startfile(duong)
            except OSError as e:
                raise LoiTool("Không mở được '%s': %s" % (p, e.strerror or e), ma="khong_tim_thay")
            cach = os.path.abspath(duong) if os.path.exists(duong) else duong
    # Gợi ý nhận diện cửa sổ mới: tên file trong đối số / đường dẫn tài liệu
    goi_y = []
    for x in doi_so + ([p] if not pid else []):
        b = os.path.basename(x.rstrip("\\/"))
        if b:
            goi_y.append(b.casefold())
            st = os.path.splitext(b)[0]
            if len(st) >= 3:
                goi_y.append(st.casefold())

    ctx.tien_do("Đang chờ cửa sổ của '%s' hiện ra..." % p)
    tim = None
    het = time.time() + float(args.get("cho_giay") or 8)
    while time.time() < het and not ctx.dung.is_set():
        hien = _cac_cua_so()
        moi = [x for x in hien if x[0] not in truoc]
        ds_xet = moi + [x for x in hien if x[0] in truoc]   # tài liệu có thể mở thành tab trong cửa sổ cũ
        for x in moi:
            if pid and x[1] == pid:
                tim = x
                break
        if not tim:
            for x in ds_xet:
                if any(g in x[2].casefold() for g in goi_y):
                    tim = x
                    break
        if not tim and ten_goi:
            for x in moi:
                if os.path.splitext(_ten_tien_trinh(x[1]))[0].lower() == ten_goi:
                    tim = x
                    break
        if tim:
            break
        time.sleep(0.25)
    if tim and goi_y and not any(g in tim[2].casefold() for g in goi_y):
        # Cửa sổ vừa hiện, tiêu đề chưa kịp đổi sang tên file -> chờ thêm chút cho tiêu đề đúng.
        het = time.time() + 3
        while time.time() < het and not ctx.dung.is_set() and w.IsWindow(tim[0]):
            td = _tieu_de(tim[0])
            if any(g in td.casefold() for g in goi_y):
                tim = (tim[0], tim[1], td)
                break
            time.sleep(0.2)

    phan = ["Đã mở %s" % cach]
    them = {}
    if pid:
        phan.append("pid tiến trình khởi chạy %d" % pid)
        them["pid"] = pid
    if tim:
        _CUA_SO_CHON[ctx.run_id] = tim[0]
        them.update(hwnd=tim[0], pid_cua_so=tim[1])
        phan.append("cửa sổ %s · %s · '%s' (đã chọn làm cửa sổ để gõ)" % (tim[0], _ten_tien_trinh(tim[1]), tim[2]))
    else:
        phan.append("chưa thấy cửa sổ mới — dùng cho rồi liet_ke_cua_so/chon_cua_so")
    return ok("; ".join(phan), **them)


def _chon_cua_so(args, ctx):
    _can_desktop()
    hwnd, td = _tim_cua_so(args.get("tieu_de"), args.get("hwnd"))
    _CUA_SO_CHON[ctx.run_id] = hwnd
    truoc = _kich_hoat(hwnd)
    ten = _ten_tien_trinh(_pid_cua(hwnd))
    if truoc:
        return ok("Đã chọn và đưa lên trước: %s · %s · %s" % (hwnd, ten, td), hwnd=hwnd)
    return ok("Đã chọn %s · %s · %s nhưng Windows không cho đưa lên trước; go_chu/bam_phim sẽ thử lại, "
              "hoặc nhap_chuot vào cửa sổ đó." % (hwnd, ten, td), hwnd=hwnd)


def _doc_giao_dien(args, ctx):
    _can_desktop()
    w = _w()
    if args.get("tieu_de") or args.get("hwnd"):
        hwnd, td = _tim_cua_so(args.get("tieu_de"), args.get("hwnd"))
    else:
        hwnd = _CUA_SO_CHON.get(ctx.run_id)
        if not hwnd or not w.IsWindow(hwnd):
            hwnd = w.GetForegroundWindow()
        if not hwnd:
            raise LoiTool("Không có cửa sổ nào. Gọi chon_cua_so trước.", ma="khong_tim_thay")
        td = _tieu_de(hwnd)
    try:
        toi_da = int(args.get("toi_da") or 150)
    except (TypeError, ValueError):
        raise LoiTool("'toi_da' phải là số", ma="tham_so")
    toi_da = max(1, min(toi_da, 1000))
    ctx.tien_do("Đang đọc cây điều khiển của '%s'..." % td)
    script = (_nhung_cs(_PS_UIA, _CS_DPI).replace("__HWND__", str(int(hwnd)))
              .replace("__TOI_DA__", str(toi_da)).replace("__GIAY__", "40"))
    ma, chu = _chay_ps(script, ctx, gioi_han=60)
    if ma != 0 or chu.startswith("LOI:"):
        raise LoiTool("Không đọc được giao diện: " + chu.strip()[:800], ma="loi")
    dau = ("Cửa sổ %s · %s · %s\nMỗi dòng: loại · tên · automation_id · (x,y tâm, pixel màn hình) [= giá trị]\n"
           % (hwnd, _ten_tien_trinh(_pid_cua(hwnd)), td))
    return ok(_cat(dau + chu.rstrip()), hwnd=hwnd)


def _bam_phim(args, ctx):
    to_hop = _phan_tich_phim(args.get("phim"))
    try:
        so_lan = int(args.get("so_lan") or 1)
    except (TypeError, ValueError):
        raise LoiTool("'so_lan' phải là số", ma="tham_so")
    so_lan = max(1, min(so_lan, 50))
    dich, hwnd_dich = _chuan_bi_go(ctx)
    tong = so_lan * len(to_hop)
    da_bam = 0
    for _ in range(so_lan):
        for vks in to_hop:
            if ctx.dung.is_set():
                raise LoiTool("Người dùng đã bấm Dừng", ma="loi")
            if not _con_focus(hwnd_dich):
                if da_bam == 0:
                    raise LoiTool(_LOI_MAT_FOCUS, ma="loi")
                # Tổ hợp trước có thể tự mở cửa sổ khác (win+r, alt+tab...) -> dừng, báo phần đã bấm.
                return ok("Đã bấm %d/%d tổ hợp; sau đó cửa sổ ở trước đổi thành '%s' nên dừng. Gọi bam_phim "
                          "riêng cho phần còn lại nếu cần." % (da_bam, tong, _tieu_de(_w().GetForegroundWindow())))
            _bam_to_hop(vks)
            da_bam += 1
            time.sleep(0.05)
    return ok("Đã bấm %s%s vào %s" % (str(args.get("phim")).strip(), " x%d" % so_lan if so_lan > 1 else "", dich))


def _go_chu(args, ctx):
    chu = args.get("chu")
    if chu is None or not isinstance(chu, (str, int, float)):
        raise LoiTool("Thiếu 'chu' (đoạn chữ cần gõ)", ma="tham_so")
    chu = str(chu).replace("\r\n", "\n").replace("\r", "\n")
    if not chu:
        raise LoiTool("'chu' rỗng", ma="tham_so")
    if len(chu) > 20000:
        raise LoiTool("Đoạn chữ quá dài (> 20000 ký tự). Dùng ghi_clipboard rồi bam_phim 'ctrl+v'.", ma="tham_so")
    try:
        tre = float(args.get("tre_ms") if args.get("tre_ms") is not None else 10)
    except (TypeError, ValueError):
        raise LoiTool("'tre_ms' phải là số", ma="tham_so")
    tre = max(0.0, min(tre, 1000.0)) / 1000.0
    dich, hwnd_dich = _chuan_bi_go(ctx)
    bo = []
    da_gui = 0
    luc_bao = time.time()
    for i, ch in enumerate(chu):
        if ctx.dung.is_set():
            raise LoiTool("Người dùng đã bấm Dừng (đã gõ %d/%d ký tự)" % (da_gui, len(chu)), ma="loi")
        bo += _su_kien_ky_tu(ch)
        if tre > 0 or len(bo) >= 40 or i == len(chu) - 1:
            if not _con_focus(hwnd_dich):     # kiểm tra trước MỖI lần gửi
                raise LoiTool(_LOI_MAT_FOCUS + " (đã gõ %d/%d ký tự)." % (da_gui, len(chu)), ma="loi")
            _gui_input(bo)
            da_gui = i + 1
            bo = []
            if tre > 0:
                time.sleep(tre)
        if time.time() - luc_bao > 2:
            ctx.tien_do("Đã gõ %d/%d ký tự" % (i + 1, len(chu)))
            luc_bao = time.time()
    return ok("Đã gõ %d ký tự vào %s" % (len(chu), dich))


def _nhap_chuot(args, ctx):
    _can_desktop()
    w = _w()
    try:
        x = int(round(float(args.get("x"))))
        y = int(round(float(args.get("y"))))
    except (TypeError, ValueError):
        raise LoiTool("Cần 'x' và 'y' là số (toạ độ pixel màn hình, lấy từ doc_giao_dien)", ma="tham_so")
    nut = str(args.get("nut") or "trai").strip().lower()
    bang = {"trai": (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP), "left": (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP),
            "phai": (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP),
            "right": (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP),
            "giua": (MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP),
            "middle": (MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP)}
    nut = nut.replace("ả", "a").replace("á", "a").replace("ữ", "u")
    if nut not in bang:
        raise LoiTool("'nut' phải là 'trai', 'phai' hoặc 'giua'", ma="tham_so")
    try:
        so_lan = max(1, min(int(args.get("so_lan") or 1), 3))
    except (TypeError, ValueError):
        raise LoiTool("'so_lan' phải là số 1-3", ma="tham_so")
    xuong, len_ = bang[nut]
    with _dpi_that():
        if not w.SetCursorPos(x, y):
            raise LoiTool("Không di chuyển được chuột tới (%d,%d)" % (x, y), ma="loi")
        time.sleep(0.05)
        ds = []
        for _ in range(so_lan):
            for co in (xuong, len_):
                i = _INPUT(type=INPUT_MOUSE)
                i.mi = _MOUSEINPUT(0, 0, 0, co, 0, 0)
                ds.append(i)
        _gui_input(ds)
    time.sleep(0.1)
    fg = w.GetForegroundWindow()
    return ok("Đã nhấp chuột %s %d lần tại (%d,%d); cửa sổ đang ở trước: '%s'"
              % (nut, so_lan, x, y, _tieu_de(fg) if fg else ""))


def _chup_man_hinh(args, ctx):
    _can_desktop()
    from agent import safety   # nạp lười: tránh vòng import và cho phép test thay bằng bản giả
    w = _w()
    p = str(args.get("duong_dan") or "man_hinh.png").strip()
    if not os.path.splitext(p)[1]:
        p += ".png"
    if os.path.splitext(p)[1].lower() != ".png":
        raise LoiTool("Chỉ lưu được ảnh .png", ma="tham_so")
    dich = safety.duong_dan_an_toan(ctx.goc, p, ghi=True)
    hwnd = 0
    mo_ta = "toàn màn hình"
    if args.get("cua_so") or args.get("hwnd"):
        hwnd, td = _tim_cua_so(args.get("cua_so"), args.get("hwnd"))
        if w.IsIconic(hwnd):
            w.ShowWindow(hwnd, SW_RESTORE)
            time.sleep(0.4)
        mo_ta = "cửa sổ '%s'" % td
    os.makedirs(os.path.dirname(dich), exist_ok=True)
    script = (_nhung_cs(_PS_CHUP, _CS_ANH).replace("__HWND__", str(int(hwnd)))
              .replace("__DUONG_DAN__", _b64(dich)))
    ma, chu = _chay_ps(script, ctx, gioi_han=60)
    chu = chu.strip()
    if ma != 0 or not chu.startswith("OK") or not os.path.isfile(dich):
        raise LoiTool("Chụp màn hình thất bại: " + chu[:800], ma="loi")
    kich_thuoc = chu[2:].strip()
    tuong_doi = os.path.relpath(dich, os.path.realpath(ctx.goc)).replace("\\", "/")
    return ok("Đã chụp %s (%s px) lưu vào %s" % (mo_ta, kich_thuoc, tuong_doi), files=[tuong_doi])


def _doc_clipboard_tool(args, ctx):
    s = _doc_clipboard()
    if s is None:
        return ok("Clipboard không có chữ (trống hoặc đang chứa ảnh/file)")
    if not s:
        return ok("Clipboard trống")
    return ok(_cat(s), so_ky_tu=len(s))


def _ghi_clipboard_tool(args, ctx):
    chu = args.get("chu")
    if chu is None:
        raise LoiTool("Thiếu 'chu' (nội dung cần chép vào clipboard)", ma="tham_so")
    chu = str(chu)
    _ghi_clipboard(chu)
    return ok("Đã chép %d ký tự vào clipboard" % len(chu))


def _cho(args, ctx):
    try:
        giay = float(args.get("giay"))
    except (TypeError, ValueError):
        raise LoiTool("Cần 'giay' là số (0.1–30)", ma="tham_so")
    giay = max(0.1, min(giay, 30.0))
    if ctx.dung.wait(giay):
        raise LoiTool("Người dùng đã bấm Dừng", ma="loi")
    return ok("Đã chờ %g giây" % giay)


# ---------------------------------------------------------------------------
def _obj(props, required=()):
    return {"type": "object", "properties": props, "required": list(required)}


def lay_tools():
    s = {"type": "string"}
    return [
        ToolDef("liet_ke_cua_so",
                "Liệt kê các cửa sổ đang mở (hwnd · tên tiến trình · tiêu đề). Dùng trước khi chon_cua_so.",
                _obj({}), NHOM_DOC, _liet_ke_cua_so),
        ToolDef("mo_chuong_trinh",
                "Mở chương trình (vd notepad.exe, calc, excel), file tài liệu hoặc URL. Cửa sổ mới tự được "
                "chọn để gõ phím. Ví dụ: duong_dan='notepad.exe', doi_so=['a.txt'].",
                _obj({"duong_dan": dict(s, description="Tên/đường dẫn .exe, file hoặc URL"),
                      "doi_so": {"type": "array", "items": s, "description": "Đối số dòng lệnh"}},
                     ["duong_dan"]), NHOM_DIEU_KHIEN, _mo_chuong_trinh),
        ToolDef("chon_cua_so",
                "Chọn cửa sổ để thao tác và đưa nó lên trước, theo một phần tiêu đề (không phân biệt hoa "
                "thường) hoặc hwnd từ liet_ke_cua_so.",
                _obj({"tieu_de": dict(s, description="Một phần tiêu đề cửa sổ"),
                      "hwnd": {"type": "integer", "description": "Mã cửa sổ"}}),
                NHOM_DIEU_KHIEN, _chon_cua_so),
        ToolDef("doc_giao_dien",
                "Đọc cây điều khiển (nút, ô nhập, menu...) của cửa sổ: mỗi dòng 'loại · tên · automation_id · "
                "(x,y)' kèm giá trị ô chữ. Đây là 'mắt' để biết trên màn hình có gì và nhấp vào đâu.",
                _obj({"tieu_de": dict(s, description="Mặc định: cửa sổ đang chọn"),
                      "toi_da": {"type": "integer", "description": "Số phần tử tối đa, mặc định 150"}}),
                NHOM_DOC, _doc_giao_dien),
        ToolDef("bam_phim",
                "Bấm phím/tổ hợp phím vào cửa sổ đang chọn, vd 'ctrl+s', 'alt+f4', 'enter', 'tab', "
                "'ctrl+a delete' (nhiều tổ hợp cách nhau dấu cách).",
                _obj({"phim": s, "so_lan": {"type": "integer", "description": "Bấm lặp lại, mặc định 1"}},
                     ["phim"]), NHOM_DIEU_KHIEN, _bam_phim),
        ToolDef("go_chu",
                "Gõ đoạn chữ (có dấu tiếng Việt/Nhật được) vào cửa sổ đang chọn, như người gõ bàn phím.",
                _obj({"chu": s, "tre_ms": {"type": "integer", "description": "Trễ giữa các ký tự (ms), mặc định 10"}},
                     ["chu"]), NHOM_DIEU_KHIEN, _go_chu),
        ToolDef("nhap_chuot",
                "Di chuột tới toạ độ màn hình (x,y lấy từ doc_giao_dien) rồi nhấp.",
                _obj({"x": {"type": "integer"}, "y": {"type": "integer"},
                      "nut": {"type": "string", "enum": ["trai", "phai", "giua"]},
                      "so_lan": {"type": "integer", "description": "1 = nhấp, 2 = nhấp đúp"}},
                     ["x", "y"]), NHOM_DIEU_KHIEN, _nhap_chuot),
        ToolDef("chup_man_hinh",
                "Chụp màn hình (hoặc một cửa sổ) lưu file PNG trong thư mục làm việc cho người dùng xem.",
                _obj({"duong_dan": dict(s, description="Mặc định man_hinh.png"),
                      "cua_so": dict(s, description="Tiêu đề cửa sổ cần chụp; bỏ trống = toàn màn hình")}),
                NHOM_DOC, _chup_man_hinh),
        ToolDef("doc_clipboard", "Đọc chữ đang có trong clipboard.", _obj({}), NHOM_DOC, _doc_clipboard_tool),
        ToolDef("ghi_clipboard", "Chép chữ vào clipboard (sau đó có thể bam_phim 'ctrl+v' để dán).",
                _obj({"chu": s}, ["chu"]), NHOM_DIEU_KHIEN, _ghi_clipboard_tool),
        ToolDef("cho", "Chờ vài giây (0.1–30), ví dụ để chương trình kịp mở.",
                _obj({"giay": {"type": "number"}}, ["giay"]), NHOM_DOC, _cho),
    ]
