# -*- coding: utf-8 -*-
"""
Module an toàn của Agent (DESIGN_AGENT.md mục 5).

API:
    duong_dan_an_toan(goc, p, *, ghi=False) -> str
    kiem_tra(tool, args, ctx) -> {"hanh_dong": "cho_phep"|"can_duyet"|"cam", "ly_do": str}
    audit(run_id, su_kien) -> None
    rut_gon(chu, toi_da) -> str
    tim_mau_cam(chu) -> str | None      (tiện ích: trả mẫu cấm đầu tiên khớp, None nếu không)

Chỉ dùng thư viện chuẩn. Không có tác dụng phụ khi import.
"""
import json
import os
import re
import threading
import time

from agent.kieu import (LoiTool, NHOM_CHAY, NHOM_DIEU_KHIEN, NHOM_DOC, NHOM_GHI)

THU_MUC_APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# Test có thể gán lại biến này trước khi gọi audit().
FILE_AUDIT = os.path.join(THU_MUC_APP, "data", "agent", "audit.log")
GIOI_HAN_AUDIT = 10 * 1024 * 1024        # > 10 MB thì đổi tên thành audit.log.1 rồi ghi file mới
GIOI_HAN_CHUOI_AUDIT = 4000              # chuỗi dài trong tham số bị rút gọn khi ghi audit
GIOI_HAN_DOC_SCRIPT = 2 * 1024 * 1024    # đọc tối đa 2 MB file script để soát lệnh cấm

_khoa_audit = threading.Lock()

# Tên thiết bị của Windows: mở "CON", "NUL.txt"... là mở thiết bị chứ không phải file.
THIET_BI = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"} | \
    {"COM%d" % i for i in range(10)} | {"LPT%d" % i for i in range(10)}

# ---------------------------------------------------------------------------
# Danh sách cấm (mục 5.3). Không phân biệt hoa thường, so từng dòng (re.M, không DOTALL).
# Mỗi mục: (regex, mô tả tiếng Việt).
# ---------------------------------------------------------------------------
_GOC_O = r"(?<![\w\\])[a-z]:\\?\*?(?=[\s\"';|&)]|$)"          # C:  C:\  C:\*  (gốc ổ)
_DE_QUY_CMD = r"(?=.*(?<!\w)/s\b)"                                 # có /s
_DE_QUY_PS = r"(?=.*\s-r[a-z]*\b)"                                # -r, -rf, -Recurse (PowerShell cho viết tắt)
_THU_MUC_HE_THONG = (r"\$env:(?:USERPROFILE|SystemRoot|windir|SystemDrive|HOMEDRIVE|ProgramFiles|"
                     r"ProgramData|ALLUSERSPROFILE)|\$HOME\b|[a-z]:\\(?:windows|users|program files)\\?(?=[\s\"';]|$)")

DANH_SACH_CAM = [
    (r"\bformat\s+[a-z]:", "Định dạng (format) ổ đĩa"),
    (r"\bFormat-Volume\b|\bClear-Disk\b|\bInitialize-Disk\b", "Định dạng/xóa sạch ổ đĩa (PowerShell)"),
    (r"\bdiskpart\b", "diskpart (chia/xóa phân vùng)"),
    # del/erase đệ quy có đường dẫn ổ tuyệt đối hoặc "\*" (theo mục 5.3, không phụ thuộc thứ tự tham số)
    (r"\b(?:del|erase)\s+(?=.*(?:/s\b|-recurse\b))(?=.*(?:[a-z]:\\|\\\*))", "Xóa đệ quy ở gốc ổ / đường dẫn tuyệt đối"),
    (r"\b(?:rd|rmdir)\s+" + _DE_QUY_CMD + r"(?=.*" + _GOC_O + r")", "Xóa đệ quy cả gốc ổ"),
    (r"\b(?:Remove-Item|ri|rm|rmdir|rd|del|erase)\b" + _DE_QUY_PS +
     r"(?=.*(?:\s" + _GOC_O + r"|" + _THU_MUC_HE_THONG + r"))", "Xóa đệ quy gốc ổ / thư mục hệ thống (PowerShell)"),
    (r"\bshutil\.rmtree\s*\(\s*r?[\"'][a-z]:[\\/]*[\"']", "Xóa đệ quy gốc ổ (Python)"),
    (r"\breg(?:\.exe)?\s+delete\s+(?:HKLM|HKEY_LOCAL_MACHINE)\b", "Xóa khóa registry HKLM"),
    (r"\bRemove-Item(?:Property)?\b.*\b(?:HKLM|HKEY_LOCAL_MACHINE):", "Xóa khóa registry HKLM (PowerShell)"),
    (r"\bbcdedit\b", "bcdedit (sửa cấu hình khởi động)"),
    (r"(?<![.\w])shutdown\b(?!\s*\()|\bStop-Computer\b|\bRestart-Computer\b", "Tắt/khởi động lại máy"),
    (r"\bcipher\s+/w", "cipher /w (xóa trắng ổ đĩa)"),
    (r"\bvssadmin\s+delete\b|\bwmic\s+shadowcopy\s+delete\b|\bwbadmin\s+delete\b", "Xóa bản sao lưu/shadow copy"),
    (r"\bnet1?\s+user\s+.*/add\b", "Tạo tài khoản người dùng"),
    (r"\bnet1?\s+localgroup\s+administrators\s+.*/add\b|\bNew-LocalUser\b", "Thêm tài khoản/quyền quản trị"),
    (r"\bInvoke-Expression\b.*(?:DownloadString|\biwr\b|\birm\b|Invoke-WebRequest|Invoke-RestMethod)",
     "Tải mã từ mạng rồi chạy"),
    (r"\biex\b.*https?://", "Tải mã từ mạng rồi chạy"),
    (r"(?:DownloadString|\biwr\b|\birm\b|Invoke-WebRequest|Invoke-RestMethod).*\|\s*(?:iex|Invoke-Expression)\b",
     "Tải mã từ mạng rồi chạy"),
    (r"\bSet-MpPreference\b|\bAdd-MpPreference\b", "Tắt/sửa Windows Defender"),
    (r"\b(?:Stop-Process|spps|kill)\b.*-Name\s+[\"']?(?:explorer|winlogon|csrss|lsass|wininit|smss|services)\b",
     "Tắt tiến trình hệ thống"),
    (r"\btaskkill\b.*/im\s+[\"']?(?:explorer|winlogon|csrss|lsass|wininit|smss|services)(?:\.exe)?\b",
     "Tắt tiến trình hệ thống"),
]
_MAU_CAM = [(re.compile(m, re.I | re.M), mo_ta) for m, mo_ta in DANH_SACH_CAM]


def _bien_the(chu):
    """Các biến thể để so mẫu: nguyên bản + bỏ ký tự thoát ^ (cmd), ` (PowerShell) và dấu nháy."""
    yield chu
    bo = re.sub(r"[\^`\"']", "", chu)
    if bo != chu:
        yield bo
    if "\\\\" in bo:          # chuỗi trong code Python/JS: hai dấu \ liền nhau -> một dấu
        yield bo.replace("\\\\", "\\")


def tim_mau_cam(chu):
    """Trả mô tả mẫu cấm đầu tiên khớp với chuỗi, None nếu không khớp."""
    if not chu or not isinstance(chu, str):
        return None
    for bt in _bien_the(chu):
        for mau, mo_ta in _MAU_CAM:
            if mau.search(bt):
                return mo_ta
    return None


# ---------------------------------------------------------------------------
# Đường dẫn
# ---------------------------------------------------------------------------
def _bo_tien_to(p):
    """realpath trên Windows đôi khi trả \\\\?\\C:\\... -> bỏ tiền tố cho dễ so."""
    if p.startswith("\\\\?\\UNC\\"):
        return "\\\\" + p[8:]
    if p.startswith("\\\\?\\"):
        return p[4:]
    return p


def _nam_trong(goc, p):
    try:
        return os.path.commonpath([os.path.normcase(goc), os.path.normcase(p)]) == os.path.normcase(goc)
    except ValueError:   # khác ổ đĩa
        return False


def _cam(thong_bao):
    return LoiTool(thong_bao, ma="bi_cam")


def duong_dan_an_toan(goc, p, *, ghi=False):
    """p tương đối (hoặc tuyệt đối nằm trong goc) -> đường dẫn tuyệt đối đã realpath.

    Raise LoiTool(ma="bi_cam") nếu thoát ra ngoài goc (.., symlink/junction, ổ khác, UNC, "C:..."),
    chạm vào .git, dùng tên thiết bị (CON, NUL...) hoặc luồng NTFS (a.txt:x).
    p rỗng hoặc "." = chính goc (chỉ khi ghi=False). File .exe/.dll/.bat trong goc vẫn cho ghi.
    """
    if not isinstance(goc, str) or not goc.strip():
        raise LoiTool("Thư mục làm việc không hợp lệ", ma="tham_so")
    if p is None:
        p = ""
    if not isinstance(p, str):
        raise LoiTool("Đường dẫn phải là chuỗi, nhận được: %s" % type(p).__name__, ma="tham_so")
    if "\x00" in p:
        raise LoiTool("Đường dẫn chứa ký tự rỗng (\\0)", ma="tham_so")
    goc_that = _bo_tien_to(os.path.realpath(os.path.abspath(goc)))
    s = p.strip()
    if not s:
        s = "."
    s = s.replace("/", "\\")
    hien = p.strip()

    if s.startswith("\\\\"):
        raise _cam("Không được dùng đường dẫn mạng/thiết bị (UNC): " + hien)
    if re.match(r"^[A-Za-z]:(?!\\)", s):
        raise _cam("Đường dẫn dạng 'C:..' (thiếu dấu \\ sau ổ đĩa) không được phép: " + hien)
    if s.startswith("\\"):
        raise _cam("Đường dẫn bắt đầu bằng '\\' (gốc ổ hiện hành) không được phép: " + hien)
    o_dia, phan_con = os.path.splitdrive(s)
    if ":" in phan_con:
        raise _cam("Ký tự ':' trong tên file (luồng dữ liệu NTFS) không được phép: " + hien)
    for phan in phan_con.split("\\"):
        if phan in ("", ".", ".."):
            continue
        if phan != phan.rstrip(" ."):
            # Windows tự bỏ dấu cách/chấm cuối tên: ".. " thành ".." -> thoát thư mục.
            raise _cam("Tên file/thư mục không được kết thúc bằng dấu cách hoặc dấu chấm: " + hien)
        if phan.split(".")[0].strip().upper() in THIET_BI:
            raise _cam("Không được dùng tên thiết bị của Windows (CON, NUL, COM1...): " + hien)
    if re.search(r"[<>\"|?*]", phan_con):
        raise LoiTool("Đường dẫn chứa ký tự không hợp lệ (< > \" | ? *): " + hien, ma="tham_so")

    ung_vien = s if os.path.isabs(s) else os.path.join(goc_that, s)
    that = _bo_tien_to(os.path.realpath(os.path.abspath(ung_vien)))
    if not _nam_trong(goc_that, that):
        raise _cam("Chỉ được dùng file bên trong thư mục làm việc (%s): %s" % (goc_that, hien))
    tuong_doi = os.path.relpath(that, goc_that)
    cac_phan = [] if tuong_doi == "." else tuong_doi.split(os.sep)
    if any(x.lower() == ".git" for x in cac_phan):
        raise _cam("Không được đụng vào thư mục .git: " + hien)
    if ghi and not cac_phan:
        raise LoiTool("Không thể ghi đè chính thư mục làm việc, hãy ghi tên file", ma="tham_so")
    return that


# ---------------------------------------------------------------------------
# Kiểm tra trước khi chạy tool
# ---------------------------------------------------------------------------
def _lay_duong_dan(args, ket=None, sau=0):
    """Gom mọi giá trị chuỗi của khóa tên 'duong_dan*' / 'thu_muc' (kể cả lồng trong list/dict)."""
    if ket is None:
        ket = []
    if sau > 20:
        return ket
    if isinstance(args, dict):
        for k, v in args.items():
            la_khoa_duong_dan = isinstance(k, str) and (k.startswith("duong_dan") or k == "thu_muc")
            if la_khoa_duong_dan and isinstance(v, str):
                ket.append(v)
            elif la_khoa_duong_dan and isinstance(v, list):
                ket.extend(x for x in v if isinstance(x, str))
            else:
                _lay_duong_dan(v, ket, sau + 1)
    elif isinstance(args, list):
        for v in args:
            _lay_duong_dan(v, ket, sau + 1)
    return ket


def _doc_script(goc, p):
    """Đọc file script (trong goc) để soát lệnh cấm. Lỗi -> ''."""
    try:
        that = duong_dan_an_toan(goc, p)
        if not os.path.isfile(that):
            return ""
        with open(that, "rb") as f:
            du_lieu = f.read(GIOI_HAN_DOC_SCRIPT)
    except Exception:
        return ""
    for ma_hoa in ("utf-8-sig", "utf-16") if du_lieu[:2] in (b"\xff\xfe", b"\xfe\xff") else ("utf-8-sig",):
        try:
            return du_lieu.decode(ma_hoa)
        except UnicodeDecodeError:
            pass
    return du_lieu.decode("cp1252", errors="replace")


def _chu_can_soat(tool, args, ctx):
    """Các chuỗi lệnh/code cần so với danh sách cấm."""
    ds = []
    for k in ("lenh", "ma"):
        v = args.get(k)
        if isinstance(v, str):
            ds.append(v)
    doi_so = args.get("doi_so")
    if isinstance(doi_so, list):
        ds.append(" ".join(str(x) for x in doi_so))
    elif isinstance(doi_so, str):
        ds.append(doi_so)
    if tool.nhom == NHOM_CHAY and isinstance(args.get("duong_dan"), str):
        ds.append(_doc_script(getattr(ctx, "goc", ""), args["duong_dan"]))
    if tool.nhom == NHOM_DIEU_KHIEN and isinstance(args.get("duong_dan"), str):
        # mo_chuong_trinh("shutdown.exe", ["/s"])
        ds.append(" ".join([args["duong_dan"]] + ([str(x) for x in doi_so] if isinstance(doi_so, list) else [])))
    return ds


def _tom_tham_so(args, toi_da=300):
    try:
        s = json.dumps(args, ensure_ascii=False, default=str)
    except Exception:
        s = str(args)
    return rut_gon(s, toi_da)


def _ly_do_chay(tool, args):
    ten = tool.ten
    if ten == "chay_lenh":
        shell = args.get("shell") or "cmd"
        return "Chạy lệnh trên máy bạn (%s): %s" % (shell, rut_gon(str(args.get("lenh", "")), 300))
    if ten in ("chay_python", "chay_ps1"):
        loai = "Python" if ten == "chay_python" else "PowerShell"
        if isinstance(args.get("ma"), str) and args.get("ma"):
            return "Chạy code %s trên máy bạn:\n%s" % (loai, rut_gon(args["ma"], 600))
        return "Chạy file %s trên máy bạn: %s" % (loai, args.get("duong_dan", ""))
    return "Chạy trên máy bạn: %s %s" % (ten, _tom_tham_so(args))


def _ly_do_dieu_khien(tool, args):
    return "Điều khiển máy tính (%s): %s" % (tool.ten, _tom_tham_so(args))


def kiem_tra(tool, args, ctx):
    """-> {"hanh_dong": "cho_phep"|"can_duyet"|"cam", "ly_do": str}. Không raise."""
    try:
        if not isinstance(args, dict):
            args = {}
        nhom = getattr(tool, "nhom", "")
        ten = getattr(tool, "ten", "?")

        # 1. Danh sách cấm (cả khi đã bật tự duyệt)
        if nhom in (NHOM_CHAY, NHOM_DIEU_KHIEN) or str(ten).startswith("chay_"):
            for chu in _chu_can_soat(tool, args, ctx):
                mo_ta = tim_mau_cam(chu)
                if mo_ta:
                    return {"hanh_dong": "cam",
                            "ly_do": "Lệnh bị cấm (%s), không bao giờ được chạy: %s" % (mo_ta, rut_gon(chu, 300))}

        # 2. Chỉ đọc
        if nhom == NHOM_DOC:
            return {"hanh_dong": "cho_phep", "ly_do": "Chỉ đọc"}

        # 3. Ghi file
        if nhom == NHOM_GHI:
            goc = getattr(ctx, "goc", "")
            for p in _lay_duong_dan(args):
                try:
                    duong_dan_an_toan(goc, p)
                except LoiTool as e:
                    return {"hanh_dong": "can_duyet", "bat_buoc": True,
                            "ly_do": "Ghi file ngoài thư mục làm việc (%s): %s" % (e.thong_bao, p)}
            return {"hanh_dong": "cho_phep", "ly_do": "Ghi file trong thư mục làm việc"}

        # 4. Chạy / điều khiển
        if nhom in (NHOM_CHAY, NHOM_DIEU_KHIEN):
            tu_duyet = (getattr(ctx, "cai_dat", None) or {}).get("agent_tu_duyet") or []
            if isinstance(tu_duyet, str):
                tu_duyet = [tu_duyet]
            ly_do = _ly_do_chay(tool, args) if nhom == NHOM_CHAY else _ly_do_dieu_khien(tool, args)
            if nhom == NHOM_DIEU_KHIEN and ten == "go_chu" and tim_mau_cam(args.get("chu")):
                # Gõ chữ trông như lệnh cấm (có thể vào cửa sổ cmd) -> luôn hỏi người dùng
                return {"hanh_dong": "can_duyet", "bat_buoc": True,
                        "ly_do": "Chữ sắp gõ trông giống lệnh nguy hiểm. " + ly_do}
            if isinstance(tu_duyet, (list, tuple, set)) and nhom in tu_duyet:
                return {"hanh_dong": "cho_phep", "ly_do": "Nhóm '%s' đã bật tự duyệt. %s" % (nhom, ly_do)}
            return {"hanh_dong": "can_duyet", "ly_do": ly_do}

        return {"hanh_dong": "can_duyet", "ly_do": "Tool '%s' thuộc nhóm lạ '%s'" % (ten, nhom)}
    except Exception as e:  # không bao giờ để lỗi kiểm tra làm sập vòng lặp; mặc định hỏi người dùng
        return {"hanh_dong": "can_duyet", "ly_do": "Không kiểm tra được an toàn (%s), cần bạn duyệt" % e}


# ---------------------------------------------------------------------------
# Audit + rút gọn
# ---------------------------------------------------------------------------
def _rut_gon_sau(v, sau=0):
    if isinstance(v, str):
        return rut_gon(v, GIOI_HAN_CHUOI_AUDIT)
    if sau > 20:
        return str(v)[:200]
    if isinstance(v, dict):
        return {str(k): _rut_gon_sau(x, sau + 1) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_rut_gon_sau(x, sau + 1) for x in v]
    return v


def audit(run_id, su_kien):
    """Nối 1 dòng JSON vào data/agent/audit.log (UTF-8). Không bao giờ raise."""
    try:
        dong = {"luc": time.time(), "run_id": run_id}
        if isinstance(su_kien, dict):
            dong.update(_rut_gon_sau(su_kien))
        else:
            dong["su_kien"] = _rut_gon_sau(su_kien)
        chu = json.dumps(dong, ensure_ascii=False, default=str) + "\n"
        p = FILE_AUDIT
        with _khoa_audit:
            os.makedirs(os.path.dirname(p), exist_ok=True)
            try:
                if os.path.getsize(p) > GIOI_HAN_AUDIT:
                    os.replace(p, p + ".1")
            except OSError:
                pass
            with open(p, "a", encoding="utf-8", newline="\n") as f:
                f.write(chu)
    except Exception:
        pass


def rut_gon(chu, toi_da):
    """Cắt giữ đầu (40%) + cuối (60%), chèn "[... lược N ký tự ...]"."""
    if chu is None:
        return ""
    if not isinstance(chu, str):
        chu = str(chu)
    try:
        toi_da = int(toi_da)
    except (TypeError, ValueError):
        return chu
    if len(chu) <= toi_da:
        return chu
    if toi_da <= 0:
        return "[... lược %d ký tự ...]" % len(chu)
    dau = toi_da * 2 // 5
    cuoi = toi_da - dau
    luoc = len(chu) - dau - cuoi
    return chu[:dau] + "\n[... lược %d ký tự ...]\n" % luoc + (chu[-cuoi:] if cuoi else "")
