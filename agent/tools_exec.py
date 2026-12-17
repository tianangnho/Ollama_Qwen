# -*- coding: utf-8 -*-
"""
Tool chạy lệnh / script của Agent (T3): chay_lenh, chay_python, chay_ps1. Xem DESIGN_AGENT.md mục 4.1.

- Ẩn cửa sổ (CREATE_NO_WINDOW), stdin=DEVNULL, cwd = thư mục làm việc (hoặc thư mục con của nó).
- Gom stdout+stderr, giải mã UTF-8 an toàn (cmd/PowerShell được ép code page 65001 bằng chcp).
- Hết giờ / bấm Dừng -> giết cả cây tiến trình (Job Object + taskkill /T /F), ma="het_gio".
- Cắt output giữ đầu 2000 + cuối 3000 ký tự. Liệt kê file mới/đổi trong thư mục làm việc (mtime+size).
Chỉ dùng thư viện chuẩn. Module xuất đúng một hàm: lay_tools().
"""
import codecs
import ctypes
import itertools
import os
import re
import subprocess
import sys
import threading
import time
from ctypes import wintypes

from agent import safety
from agent.kieu import NHOM_CHAY, Ctx, LoiTool, ToolDef, loi, ok

THU_MUC_APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
THU_MUC_TAM = os.path.join(THU_MUC_APP, "data", "agent", "tmp")      # file script tạm (test có thể đổi)
THU_MUC_THU_VIEN = os.path.join(THU_MUC_APP, "thu_vien")              # thư viện pip --target (mục 7)

CREATE_NO_WINDOW = 0x08000000
GIU_DAU, GIU_CUOI = 2000, 3000          # cắt output: giữ đầu + cuối (ký tự)
GIU_BYTE = 256 * 1024                   # bộ đệm thô giữ đầu/cuối (byte) để không phình bộ nhớ
GIOI_HAN_MAC_DINH = 60
GIOI_HAN_TOI_DA = 3600
TOI_DA_FILE_CHUP = 20000                # số file tối đa khi so sánh trước/sau
TOI_DA_FILE_HIEN = 30
BO_QUA_CHUP = {".git", "__pycache__"}
GIU_FILE_TAM_GIAY = 7 * 24 * 3600       # file script tạm cũ hơn 7 ngày thì dọn

_dem_tam = itertools.count(1)
_khoa_tam = threading.Lock()


# ---------------------------------------------------------------------------
# Hàm phụ: tham số
# ---------------------------------------------------------------------------
def _gioi_han(args, ctx: Ctx):
    mac_dinh = GIOI_HAN_MAC_DINH
    try:
        mac_dinh = float((ctx.cai_dat or {}).get("agent_gioi_han_giay") or GIOI_HAN_MAC_DINH)
    except (TypeError, ValueError, AttributeError):
        pass
    gt = args.get("gioi_han_giay")
    try:
        v = float(gt) if gt not in (None, "") else mac_dinh
    except (TypeError, ValueError):
        v = mac_dinh
    if v != v or v <= 0:     # NaN hoặc <= 0
        v = mac_dinh
    return max(1.0, min(float(GIOI_HAN_TOI_DA), v))


def _thu_muc_chay(ctx: Ctx, thu_muc):
    if thu_muc is None or (isinstance(thu_muc, str) and thu_muc.strip() in ("", ".", "./", ".\\")):
        return ctx.goc
    if not isinstance(thu_muc, str):
        raise LoiTool("thu_muc phải là chuỗi", ma="tham_so")
    p = safety.duong_dan_an_toan(ctx.goc, thu_muc.strip())
    if not os.path.isdir(p):
        raise LoiTool("Không có thư mục: " + thu_muc, ma="khong_tim_thay")
    return p


def _lay_ma_hoac_file(args, ctx: Ctx, duoi):
    """chay_python/chay_ps1: đúng một trong `ma` hoặc `duong_dan`. Trả (ma, duong_dan_tuyet_doi)."""
    ma = args.get("ma")
    duong_dan = args.get("duong_dan")
    co_ma = isinstance(ma, str) and ma.strip() != ""
    co_file = isinstance(duong_dan, str) and duong_dan.strip() != ""
    if co_ma and co_file:
        raise LoiTool("Chỉ truyền một trong hai: 'ma' (đoạn code) hoặc 'duong_dan' (file %s)" % duoi, ma="tham_so")
    if not co_ma and not co_file:
        raise LoiTool("Thiếu 'ma' (đoạn code) hoặc 'duong_dan' (file %s)" % duoi, ma="tham_so")
    if co_ma:
        return ma, None
    p = safety.duong_dan_an_toan(ctx.goc, duong_dan.strip())
    if not os.path.isfile(p):
        raise LoiTool("Không có file: " + duong_dan, ma="khong_tim_thay")
    if os.path.splitext(p)[1].lower() != duoi:
        raise LoiTool("File phải có đuôi %s: %s" % (duoi, duong_dan), ma="tham_so")
    return None, p


def _ghi_file_tam(ctx: Ctx, noi_dung, duoi, bom=False):
    """Ghi code ra data/agent/tmp/<run_id>_<n><duoi>. Trả đường dẫn tuyệt đối."""
    os.makedirs(THU_MUC_TAM, exist_ok=True)
    _don_file_tam()
    ten_run = re.sub(r"[^A-Za-z0-9_-]", "_", str(ctx.run_id or "")) or "run"
    with _khoa_tam:
        while True:
            p = os.path.join(THU_MUC_TAM, "%s_%d%s" % (ten_run, next(_dem_tam), duoi))
            if not os.path.exists(p):
                break
        with open(p, "wb") as f:
            f.write((codecs.BOM_UTF8 if bom else b"") + noi_dung.encode("utf-8"))
    return p


def _don_file_tam():
    try:
        gioi_han = time.time() - GIU_FILE_TAM_GIAY
        for ten in os.listdir(THU_MUC_TAM):
            p = os.path.join(THU_MUC_TAM, ten)
            if os.path.isfile(p) and os.path.getmtime(p) < gioi_han:
                os.remove(p)
    except OSError:
        pass


def _python_exe():
    exe = sys.executable or "python"
    thu_muc, ten = os.path.split(exe)
    if ten.lower() == "pythonw.exe":
        p = os.path.join(thu_muc, "python.exe")
        if os.path.isfile(p):
            return p
    return exe


def _powershell_exe():
    p = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "WindowsPowerShell", "v1.0",
                     "powershell.exe")
    return p if os.path.isfile(p) else "powershell.exe"


def _cmd_exe():
    p = os.environ.get("ComSpec") or ""
    return p if os.path.isfile(p) else "cmd.exe"


def _moi_truong():
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    env["PYTHONUNBUFFERED"] = "1"
    cu = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = THU_MUC_THU_VIEN + (os.pathsep + cu if cu else "")
    return env


def _lenh_powershell_file(p):
    """Chạy file .ps1 qua cmd để ép code page 65001 -> PowerShell 5.1 xuất UTF-8 ra ống."""
    return '%s /d /s /c "chcp 65001 >nul & "%s" -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "%s""' % (
        _cmd_exe(), _powershell_exe(), p)


# ---------------------------------------------------------------------------
# Hàm phụ: giết cả cây tiến trình (Job Object + taskkill)
# ---------------------------------------------------------------------------
class _Job:
    """Gom tiến trình và mọi con cháu vào 1 Job Object để giết sạch khi hết giờ.
    Không đặt KILL_ON_JOB_CLOSE: chạy xong bình thường thì chương trình nền (vd 'start notepad') vẫn sống."""

    def __init__(self, pid):
        self.job = None
        try:
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.CreateJobObjectW.restype = wintypes.HANDLE
            k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
            k32.OpenProcess.restype = wintypes.HANDLE
            k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
            k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
            k32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
            k32.CloseHandle.argtypes = [wintypes.HANDLE]
            self.k32 = k32
            job = k32.CreateJobObjectW(None, None)
            if not job:
                return
            h = k32.OpenProcess(0x0100 | 0x0001, False, pid)   # PROCESS_SET_QUOTA | PROCESS_TERMINATE
            if not h:
                k32.CloseHandle(job)
                return
            gan = k32.AssignProcessToJobObject(job, h)
            k32.CloseHandle(h)
            if gan:
                self.job = job
            else:
                k32.CloseHandle(job)
        except Exception:
            self.job = None

    def giet(self):
        if self.job:
            try:
                self.k32.TerminateJobObject(self.job, 1)
            except Exception:
                pass

    def dong(self):
        if self.job:
            try:
                self.k32.CloseHandle(self.job)
            except Exception:
                pass
            self.job = None


def _giet_cay(proc, job):
    try:
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=CREATE_NO_WINDOW,
                       timeout=15)
    except Exception:
        pass
    job.giet()
    try:
        proc.kill()
    except Exception:
        pass
    try:
        proc.wait(timeout=5)
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Hàm phụ: gom output, giải mã, cắt
# ---------------------------------------------------------------------------
class _Gom:
    """Đọc ống stdout trong luồng riêng, giữ GIU_BYTE đầu + GIU_BYTE cuối."""

    def __init__(self, ong):
        self.ong = ong
        self.dau = bytearray()
        self.cuoi = bytearray()
        self.tong = 0
        self.luong = threading.Thread(target=self._doc, daemon=True)
        self.luong.start()

    def _doc(self):
        try:
            while True:
                khoi = self.ong.read1(65536) if hasattr(self.ong, "read1") else self.ong.read(65536)
                if not khoi:
                    break
                self.tong += len(khoi)
                con_cho = GIU_BYTE - len(self.dau)
                if con_cho > 0:
                    self.dau += khoi[:con_cho]
                    khoi = khoi[con_cho:]
                if khoi:
                    self.cuoi += khoi
                    if len(self.cuoi) > GIU_BYTE * 2:
                        del self.cuoi[:len(self.cuoi) - GIU_BYTE]
        except (OSError, ValueError):
            pass

    def chu(self):
        dau = _giai_ma(bytes(self.dau))
        bo_qua = self.tong - len(self.dau) - len(self.cuoi)    # số byte đã bỏ ở giữa (ước lượng ký tự)
        cuoi = _giai_ma(bytes(self.cuoi)) if self.cuoi else ""
        if bo_qua <= 0:
            return _cat_dau_cuoi(dau + cuoi)
        return _cat_dau_cuoi(dau + cuoi, them=bo_qua)


def _ma_oem():
    try:
        return "cp%d" % ctypes.windll.kernel32.GetOEMCP()
    except Exception:
        return "cp437"


def _giai_ma(raw: bytes):
    if not raw:
        return ""
    if raw.startswith(codecs.BOM_UTF8):
        raw = raw[3:]
    elif raw.startswith(codecs.BOM_UTF16_LE):
        return raw[2:].decode("utf-16-le", errors="replace")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        pass
    try:
        return raw.decode(_ma_oem())
    except (UnicodeDecodeError, LookupError):
        return raw.decode("utf-8", errors="replace")


def _cat_dau_cuoi(chu, dau=GIU_DAU, cuoi=GIU_CUOI, them=0):
    """Giữ `dau` ký tự đầu + `cuoi` ký tự cuối, chèn "[... lược N ký tự ...]"."""
    chu = chu.replace("\r\n", "\n")
    if len(chu) <= dau + cuoi and them <= 0:
        return chu
    if len(chu) <= dau + cuoi:
        giua = len(chu) // 2
        return chu[:giua] + "\n[... lược %d ký tự ...]\n" % them + chu[giua:]
    luoc = len(chu) - dau - cuoi + max(0, them)
    return chu[:dau] + "\n[... lược %d ký tự ...]\n" % luoc + chu[-cuoi:]


# ---------------------------------------------------------------------------
# Hàm phụ: chụp danh sách file trước/sau
# ---------------------------------------------------------------------------
def _chup(goc):
    kq = {}
    for thu_muc, cac_thu_muc, cac_file in os.walk(goc):
        cac_thu_muc[:] = [d for d in cac_thu_muc if d not in BO_QUA_CHUP]
        for ten in cac_file:
            p = os.path.join(thu_muc, ten)
            try:
                st = os.stat(p)
            except OSError:
                continue
            kq[p] = (st.st_mtime_ns, st.st_size)
            if len(kq) >= TOI_DA_FILE_CHUP:
                return kq
    return kq


def _file_moi_doi(goc, truoc, sau, bo_qua=()):
    bo_qua = {os.path.normcase(os.path.abspath(p)) for p in bo_qua if p}
    ds = []
    for p, dau_hieu in sau.items():
        if truoc.get(p) == dau_hieu or os.path.normcase(p) in bo_qua:
            continue
        if p.endswith(".tam_ghi"):
            continue
        ds.append(os.path.relpath(p, goc).replace(os.sep, "/"))
    return sorted(ds, key=str.lower)


# ---------------------------------------------------------------------------
# Lõi: chạy một tiến trình
# ---------------------------------------------------------------------------
def _chay(lenh, ctx: Ctx, cwd, gioi_han, nhan, bo_qua_file=()):
    """lenh: list hoặc chuỗi (chuỗi được đưa thẳng cho CreateProcess). Trả dict ok/loi."""
    truoc = _chup(ctx.goc)
    bat_dau = time.monotonic()
    try:
        proc = subprocess.Popen(lenh, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, env=_moi_truong(), creationflags=CREATE_NO_WINDOW)
    except OSError as e:
        raise LoiTool("Không khởi động được %s: %s" % (nhan, e))
    job = _Job(proc.pid)
    gom = _Gom(proc.stdout)
    ly_do = ""
    lan_bao = bat_dau
    try:
        while True:
            try:
                proc.wait(timeout=0.2)
                break
            except subprocess.TimeoutExpired:
                pass
            bay_gio = time.monotonic()
            if ctx.dung is not None and ctx.dung.is_set():
                ly_do = "dung"
            elif bay_gio - bat_dau > gioi_han:
                ly_do = "het_gio"
            if ly_do:
                _giet_cay(proc, job)
                break
            if bay_gio - lan_bao >= 5:
                lan_bao = bay_gio
                try:
                    ctx.tien_do("Đang chạy %s... %d giây" % (nhan, int(bay_gio - bat_dau)))
                except Exception:
                    pass
        # Tiến trình con chạy nền (vd 'start ...') có thể giữ ống output -> không chờ mãi
        gom.luong.join(timeout=5 if ly_do else 3)
    finally:
        job.dong()
    thoi_gian = time.monotonic() - bat_dau
    con_giu_ong = gom.luong.is_alive()
    if not con_giu_ong:
        try:
            proc.stdout.close()
        except OSError:
            pass
    output = gom.chu().rstrip()
    files = _file_moi_doi(ctx.goc, truoc, _chup(ctx.goc), bo_qua_file)

    phan = []
    if ly_do == "het_gio":
        phan.append("HẾT GIỜ sau %d giây: đã dừng %s và cả cây tiến trình con." % (round(gioi_han), nhan))
    elif ly_do == "dung":
        phan.append("Người dùng đã bấm Dừng: đã dừng %s và cả cây tiến trình con." % nhan)
    else:
        phan.append("Mã thoát: %d%s · %.1f giây · %s" % (proc.returncode, " (thành công)" if proc.returncode == 0
                                                          else " (có lỗi)", thoi_gian, nhan))
    phan.append("--- Đầu ra (stdout+stderr) ---")
    phan.append(output if output else "(không có đầu ra)")
    if con_giu_ong and not ly_do:
        phan.append("[Có tiến trình con vẫn chạy nền; chỉ lấy phần đầu ra đã nhận được.]")
    if files:
        hien = files[:TOI_DA_FILE_HIEN]
        them = " (và %d file khác)" % (len(files) - len(hien)) if len(files) > len(hien) else ""
        phan.append("File mới/đổi: " + ", ".join(hien) + them)
    chu = "\n".join(phan)

    if ly_do:
        kq = loi(chu, ma="het_gio" if ly_do == "het_gio" else "loi")
    elif proc.returncode != 0:
        kq = loi(chu, ma="loi")
    else:
        kq = ok(chu)
    kq["files"] = files
    kq["ma_thoat"] = None if ly_do else proc.returncode
    return kq


# ---------------------------------------------------------------------------
# Tool
# ---------------------------------------------------------------------------
def chay_lenh(args, ctx: Ctx):
    lenh = args.get("lenh")
    if not isinstance(lenh, str) or not lenh.strip():
        raise LoiTool("Thiếu lệnh cần chạy (tham số lenh)", ma="tham_so")
    lenh = lenh.strip()
    shell = str(args.get("shell") or "cmd").strip().lower()
    if shell in ("powershell", "ps", "ps1", "pwsh", "powershell.exe"):
        shell = "powershell"
    elif shell in ("cmd", "cmd.exe", "bat"):
        shell = "cmd"
    else:
        raise LoiTool("shell chỉ được là 'cmd' hoặc 'powershell'", ma="tham_so")
    cwd = _thu_muc_chay(ctx, args.get("thu_muc"))
    gioi_han = _gioi_han(args, ctx)

    if shell == "powershell":
        # Ghi lệnh ra file .ps1 tạm (UTF-8 BOM) rồi chạy -File: tránh lỗi trích dẫn và CLIXML ở stderr
        p = _ghi_file_tam(ctx, lenh + "\r\n", ".ps1", bom=True)
        return _chay(_lenh_powershell_file(p), ctx, cwd, gioi_han, "PowerShell", bo_qua_file=[p])
    if "\n" in lenh or "\r" in lenh:
        # Nhiều dòng -> file .cmd tạm (cmd /c chỉ chạy dòng đầu)
        noi_dung = "@echo off\r\nchcp 65001 >nul\r\n" + lenh.replace("\r\n", "\n").replace("\n", "\r\n") + "\r\n"
        p = _ghi_file_tam(ctx, noi_dung, ".cmd")
        return _chay('%s /d /s /c ""%s""' % (_cmd_exe(), p), ctx, cwd, gioi_han, "cmd", bo_qua_file=[p])
    return _chay('%s /d /s /c "chcp 65001 >nul & %s"' % (_cmd_exe(), lenh), ctx, cwd, gioi_han, "cmd")


def chay_python(args, ctx: Ctx):
    ma, p = _lay_ma_hoac_file(args, ctx, ".py")
    doi_so = args.get("doi_so") or []
    if isinstance(doi_so, (str, int, float)):
        doi_so = [doi_so]
    if not isinstance(doi_so, list):
        raise LoiTool("doi_so phải là danh sách chuỗi", ma="tham_so")
    doi_so = [str(x) for x in doi_so]
    gioi_han = _gioi_han(args, ctx)
    if ma is not None:
        p = _ghi_file_tam(ctx, ma, ".py")
    # Không dùng -I: cần PYTHONPATH để import thư viện trong thu_vien\
    lenh = [_python_exe(), "-X", "utf8", "-u", p] + doi_so
    return _chay(lenh, ctx, ctx.goc, gioi_han, "Python", bo_qua_file=[p])


def chay_ps1(args, ctx: Ctx):
    ma, p = _lay_ma_hoac_file(args, ctx, ".ps1")
    gioi_han = _gioi_han(args, ctx)
    if ma is not None:
        p = _ghi_file_tam(ctx, ma, ".ps1", bom=True)
    return _chay(_lenh_powershell_file(p), ctx, ctx.goc, gioi_han, "PowerShell", bo_qua_file=[p])


# ---------------------------------------------------------------------------
def lay_tools():
    gioi_han = {"type": "integer", "description": "Giới hạn thời gian (giây), mặc định 60; quá giờ sẽ bị dừng"}
    return [
        ToolDef(
            ten="chay_lenh",
            mo_ta="Chạy một lệnh cmd hoặc PowerShell trên máy (Windows) trong thư mục làm việc, trả đầu ra và mã thoát. "
                  "PowerShell 5.1: không dùng '&&'/'||', nối lệnh bằng ';'.",
            tham_so={"type": "object", "properties": {
                "lenh": {"type": "string", "description": "Lệnh cần chạy, ví dụ 'dir' hoặc 'Get-ChildItem'"},
                "shell": {"type": "string", "enum": ["cmd", "powershell"], "description": "Mặc định 'cmd'"},
                "thu_muc": {"type": "string", "description": "Thư mục con (tương đối) để chạy, mặc định '.'"},
                "gioi_han_giay": gioi_han,
            }, "required": ["lenh"]},
            nhom=NHOM_CHAY, ham=chay_lenh),
        ToolDef(
            ten="chay_python",
            mo_ta="Chạy code Python (truyền 'ma') hoặc một file .py trong thư mục làm việc (truyền 'duong_dan'). "
                  "Thư mục hiện hành là thư mục làm việc; dùng print() để xem kết quả.",
            tham_so={"type": "object", "properties": {
                "ma": {"type": "string", "description": "Đoạn code Python cần chạy"},
                "duong_dan": {"type": "string", "description": "File .py tương đối (thay cho 'ma')"},
                "doi_so": {"type": "array", "items": {"type": "string"}, "description": "Đối số dòng lệnh"},
                "gioi_han_giay": gioi_han,
            }, "required": []},
            nhom=NHOM_CHAY, ham=chay_python),
        ToolDef(
            ten="chay_ps1",
            mo_ta="Chạy script PowerShell 5.1 (truyền 'ma') hoặc một file .ps1 trong thư mục làm việc (truyền 'duong_dan').",
            tham_so={"type": "object", "properties": {
                "ma": {"type": "string", "description": "Nội dung script PowerShell"},
                "duong_dan": {"type": "string", "description": "File .ps1 tương đối (thay cho 'ma')"},
                "gioi_han_giay": gioi_han,
            }, "required": []},
            nhom=NHOM_CHAY, ham=chay_ps1),
    ]
