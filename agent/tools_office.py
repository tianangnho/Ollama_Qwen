# -*- coding: utf-8 -*-
"""
Tool Office/PDF cho Agent (T4): tạo/đọc Word (.docx), Excel (.xlsx), PDF.
Xem DESIGN_AGENT.md mục 4 và 4.1.

- Thư viện ngoài (python-docx, openpyxl, reportlab, pypdf) chỉ import LƯỜI bên trong hàm tool;
  thiếu thì trả loi(..., ma="thieu_thu_vien").
- Mọi đường dẫn đi qua safety.duong_dan_an_toan (tương đối thư mục làm việc ctx.goc).
- Không có tác dụng phụ khi import module này.
- Model nhỏ hay gửi tham số lệch nhẹ: hàm _chuan_hoa_khoi() dung thứ (chuỗi, dict lẻ, thiếu 'loai', tên khóa tiếng Anh...).
"""
import importlib
import json
import os
import re
import sys

from .kieu import NHOM_DOC, NHOM_GHI, LoiTool, ToolDef, loi, ok

TOI_DA_KY_TU = 6000
_THU_MUC_APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


# ======================================================================
# Tiện ích chung
# ======================================================================

def _nap(ten_module: str, ten_goi: str):
    """Import lười một thư viện ngoài. Thiếu -> LoiTool(ma='thieu_thu_vien')."""
    try:
        return importlib.import_module(ten_module)
    except ImportError:
        pass
    # Dự phòng: core thường đã thêm thu_vien\ vào sys.path; nếu chưa thì thêm rồi thử lại.
    tv = os.path.join(_THU_MUC_APP, "thu_vien")
    if os.path.isdir(tv) and tv not in sys.path:
        sys.path.insert(0, tv)
        importlib.invalidate_caches()
        try:
            return importlib.import_module(ten_module)
        except ImportError:
            pass
    raise LoiTool("Thiếu thư viện %s. Bấm 'Cài thư viện' trong panel Agent (hoặc chạy setup.bat)." % ten_goi,
                  ma="thieu_thu_vien")


def _bao_loi(ham):
    """Bọc hàm tool: LoiTool -> loi(...); file bị khóa -> thông báo dễ hiểu. Lỗi khác để core xử lý."""
    def boc(args, ctx):
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except ValueError:
                args = {}
        if not isinstance(args, dict):
            args = {}
        try:
            return ham(args, ctx)
        except LoiTool as e:
            return loi(e.thong_bao, e.ma)
        except PermissionError as e:
            return loi("Không ghi/đọc được file (%s). Có thể file đang mở trong Word/Excel/trình xem PDF: "
                       "đóng file rồi thử lại, hoặc dùng tên file khác." % getattr(e, "filename", "") , "loi")
    boc.__name__ = ham.__name__
    boc.__doc__ = ham.__doc__
    return boc


def _lay(args: dict, *ten, mac_dinh=None):
    """Lấy tham số theo tên chuẩn hoặc tên thay thế (model hay dùng tên tiếng Anh)."""
    for t in ten:
        if t in args and args[t] is not None:
            return args[t]
    return mac_dinh


def _bool(v, mac_dinh=False) -> bool:
    if v is None:
        return mac_dinh
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return v != 0
    s = str(v).strip().lower()
    if s in ("true", "1", "yes", "co", "có", "x", "on"):
        return True
    if s in ("false", "0", "no", "khong", "không", "off", ""):
        return False
    return mac_dinh


def _so(v, mac_dinh=None):
    try:
        return float(v)
    except (TypeError, ValueError):
        return mac_dinh


def _duong_dan_hoac_mac_dinh(args, duoi, canh_bao) -> str:
    """Model nhỏ hay bỏ trống 'duong_dan': tự đặt tên theo tiêu đề + giờ (vd don_xin_nghi_153012.docx)."""
    import re
    import time
    import unicodedata
    p = _lay(args, "duong_dan", "ten_file", "file", "path", "filename")
    if isinstance(p, str) and p.strip():
        return p
    tieu_de = _chu(_lay(args, "tieu_de", "title")).strip()
    ten = unicodedata.normalize("NFD", tieu_de).replace("đ", "d").replace("Đ", "D")
    ten = "".join(c for c in ten if unicodedata.category(c) != "Mn")
    ten = re.sub(r"[^A-Za-z0-9]+", "_", ten).strip("_").lower()[:40] or "van_ban"
    ten = "%s_%s%s" % (ten, time.strftime("%H%M%S"), duoi)
    canh_bao.append("Thiếu 'duong_dan' nên tự đặt tên file là %s." % ten)
    return ten


def _an_toan(ctx, p, ghi=False) -> str:
    """Đường dẫn tuyệt đối an toàn trong ctx.goc (qua safety). Raise LoiTool."""
    if not isinstance(p, str) or not p.strip():
        raise LoiTool("Thiếu tham số 'duong_dan' (tên file, tương đối thư mục làm việc).", ma="tham_so")
    from . import safety  # lười: T2 sở hữu module này
    return safety.duong_dan_an_toan(ctx.goc, p.strip(), ghi=ghi)


def _tuong_doi(ctx, p_tuyet_doi: str) -> str:
    try:
        r = os.path.relpath(p_tuyet_doi, ctx.goc)
    except ValueError:
        r = os.path.basename(p_tuyet_doi)
    return r.replace("\\", "/")


def _sua_duoi(p: str, duoi: str, canh_bao: list) -> str:
    """Bảo đảm đuôi file đúng (.docx/.xlsx/.pdf). Thiếu thì thêm, sai thì thay (có cảnh báo)."""
    p = p.strip()
    goc, ext = os.path.splitext(p)
    if ext.lower() == duoi:
        return p
    if ext == "":
        return p + duoi
    canh_bao.append("Đã đổi đuôi '%s' thành '%s'." % (ext, duoi))
    return goc + duoi


def _file_doc(ctx, args, cac_duoi) -> str:
    p = _an_toan(ctx, _lay(args, "duong_dan", "ten_file", "file", "path", "filename"), ghi=False)
    if not os.path.isfile(p):
        raise LoiTool("Không tìm thấy file '%s' trong thư mục làm việc." % _tuong_doi(ctx, p), ma="khong_tim_thay")
    if os.path.splitext(p)[1].lower() not in cac_duoi:
        raise LoiTool("Tool này chỉ đọc file %s (file cũ .doc/.xls hãy mở bằng Office rồi lưu lại dạng mới)."
                      % "/".join(cac_duoi), ma="tham_so")
    return p


def _luu_an_toan(dich: str, ham_luu) -> bool:
    """Ghi ra file tạm cạnh đích rồi đổi tên (không để lại file hỏng). Trả True nếu ghi đè file cũ."""
    thu_muc = os.path.dirname(dich)
    os.makedirs(thu_muc, exist_ok=True)
    da_co = os.path.exists(dich)
    tam = os.path.join(thu_muc, "~tam%d_%s" % (os.getpid(), os.path.basename(dich)))
    try:
        ham_luu(tam)
        os.replace(tam, dich)
    except PermissionError:
        raise LoiTool("Không ghi được '%s': file đang mở trong chương trình khác (Word/Excel/trình xem PDF?). "
                      "Đóng file rồi thử lại, hoặc dùng tên file khác." % os.path.basename(dich))
    finally:
        if os.path.exists(tam):
            try:
                os.remove(tam)
            except OSError:
                pass
    return da_co


def _cat(chu: str, toi_da: int = TOI_DA_KY_TU) -> str:
    if len(chu) <= toi_da:
        return chu
    return chu[:toi_da - 120] + "\n[... lược %d ký tự cuối, file còn dài hơn ...]" % (len(chu) - (toi_da - 120))


def _kiem_dung(ctx):
    dung = getattr(ctx, "dung", None)
    if dung is not None and dung.is_set():
        raise LoiTool("Đã dừng theo yêu cầu người dùng.", ma="loi")


# ======================================================================
# Chuẩn hóa khối nội dung (dùng chung tao_docx / tao_pdf)
# ======================================================================

_BI_DANH_LOAI = {
    "tieu_de": "tieu_de", "heading": "tieu_de", "title": "tieu_de", "header": "tieu_de", "h": "tieu_de",
    "h1": "tieu_de", "h2": "tieu_de", "h3": "tieu_de", "h4": "tieu_de", "tieude": "tieu_de",
    "doan": "doan", "doan_van": "doan", "paragraph": "doan", "text": "doan", "p": "doan", "van_ban": "doan",
    "danh_sach": "danh_sach", "list": "danh_sach", "bullet": "danh_sach", "bullets": "danh_sach",
    "ul": "danh_sach", "ol": "danh_sach", "danhsach": "danh_sach", "numbered_list": "danh_sach",
    "bang": "bang", "table": "bang", "bảng": "bang",
    "anh": "anh", "image": "anh", "img": "anh", "hinh": "anh", "hinh_anh": "anh", "picture": "anh",
    "ngat_trang": "ngat_trang", "page_break": "ngat_trang", "pagebreak": "ngat_trang", "break": "ngat_trang",
}
_BI_DANH_CAN_LE = {
    "trai": "trai", "left": "trai", "giua": "giua", "center": "giua", "centre": "giua", "giữa": "giua",
    "phai": "phai", "right": "phai", "phải": "phai", "deu": "deu", "justify": "deu", "đều": "deu",
    "trái": "trai", "both": "deu",
}


def _chu(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    if isinstance(v, (list, tuple)):
        return "\n".join(_chu(x) for x in v)
    if isinstance(v, dict):
        return json.dumps(v, ensure_ascii=False)
    return str(v)


def _chuoi_thanh_khoi(s: str) -> list:
    """Chuỗi tự do (có thể là markdown đơn giản) -> list khối.
    '# x' -> tieu_de; '- x' / '1. x' -> danh_sach; '| a | b |' -> bang; đoạn cách nhau dòng trống -> doan."""
    s = s.strip()
    if s[:1] in ("[", "{"):
        try:
            v = json.loads(s)
            if isinstance(v, (list, dict)):
                return _chuan_hoa_khoi(v, [])
        except ValueError:
            pass
    khoi, doan, ds, bang = [], [], None, None

    def xa():
        nonlocal doan, ds, bang
        if doan:
            khoi.append({"loai": "doan", "chu": "\n".join(doan)})
        if ds:
            khoi.append(ds)
        if bang:
            khoi.append({"loai": "bang", "hang": bang, "dong_dau_la_tieu_de": True})
        doan, ds, bang = [], None, None

    for dong in s.splitlines():
        t = dong.strip()
        if not t:
            xa()
            continue
        m = re.match(r"^(#{1,6})\s+(.*)$", t)
        if m:
            xa()
            khoi.append({"loai": "tieu_de", "cap": min(len(m.group(1)), 4), "chu": m.group(2).strip()})
            continue
        if t.startswith("|") and t.endswith("|") and len(t) > 1:
            if doan or ds:
                d, b = doan, ds
                doan, ds = [], None
                if d:
                    khoi.append({"loai": "doan", "chu": "\n".join(d)})
                if b:
                    khoi.append(b)
            o = [c.strip() for c in t[1:-1].split("|")]
            if all(re.fullmatch(r":?-{2,}:?", c) for c in o if c):
                continue  # dòng phân cách |---|---|
            bang = (bang or []) + [o]
            continue
        m1 = re.match(r"^[-*•+]\s+(.*)$", t)
        m2 = re.match(r"^\d{1,3}[.)]\s+(.*)$", t)
        if m1 or m2:
            co_so = bool(m2)
            if bang:
                khoi.append({"loai": "bang", "hang": bang, "dong_dau_la_tieu_de": True})
                bang = None
            if doan:
                khoi.append({"loai": "doan", "chu": "\n".join(doan)})
                doan = []
            if ds is None or ds["co_so"] != co_so:
                if ds:
                    khoi.append(ds)
                ds = {"loai": "danh_sach", "muc": [], "co_so": co_so}
            ds["muc"].append((m2 or m1).group(1).strip())
            continue
        if ds or bang:
            xa()
        doan.append(t)
    xa()
    return khoi


def _chuan_hoa_mot(k, canh_bao: list, so: int) -> list:
    """Một phần tử của noi_dung -> list khối chuẩn (thường 1 khối)."""
    if k is None:
        return []
    if isinstance(k, str):
        return _chuoi_thanh_khoi(k) if k.strip() else []
    if isinstance(k, (int, float)):
        return [{"loai": "doan", "chu": _chu(k)}]
    if isinstance(k, list):
        # list chuỗi lồng nhau -> danh sách; list list -> bảng
        if k and all(isinstance(x, (list, tuple)) for x in k):
            return [{"loai": "bang", "hang": k, "dong_dau_la_tieu_de": True}]
        return [{"loai": "danh_sach", "muc": [_chu(x) for x in k], "co_so": False}]
    if not isinstance(k, dict):
        canh_bao.append("Bỏ qua khối %d (kiểu không hợp lệ)." % so)
        return []

    loai_goc = _lay(k, "loai", "type", "kind", "kieu")
    loai = _BI_DANH_LOAI.get(str(loai_goc).strip().lower()) if loai_goc is not None else None
    chu = _lay(k, "chu", "text", "noi_dung", "content", "van_ban", "value")
    muc = _lay(k, "muc", "items", "danh_sach", "list")
    hang = _lay(k, "hang", "rows", "bang", "table", "data")
    anh = _lay(k, "duong_dan", "path", "src", "file")
    if loai is None:
        # Đoán loại theo khóa có mặt
        if loai_goc is not None and str(loai_goc).strip().lower() in ("ul", "ol"):
            loai = "danh_sach"
        elif hang is not None:
            loai = "bang"
        elif muc is not None:
            loai = "danh_sach"
        elif anh is not None and chu is None:
            loai = "anh"
        elif chu is not None:
            loai = "tieu_de" if _lay(k, "cap", "level") is not None else "doan"
        elif str(loai_goc or "").strip().lower() in ("ngat_trang", "page_break"):
            loai = "ngat_trang"
        else:
            canh_bao.append("Bỏ qua khối %d (không rõ loại '%s')." % (so, loai_goc))
            return []
        if loai_goc is not None:
            canh_bao.append("Khối %d: loại '%s' không có, đã hiểu là '%s'." % (so, loai_goc, loai))

    if loai == "tieu_de":
        cap = _lay(k, "cap", "level")
        if cap is None and isinstance(loai_goc, str) and re.fullmatch(r"h[1-6]", loai_goc.strip().lower()):
            cap = int(loai_goc.strip()[1])
        cap = int(_so(cap, 1) or 1)
        return [{"loai": "tieu_de", "cap": max(1, min(cap, 4)), "chu": _chu(chu)}]
    if loai == "doan":
        if chu is None and muc is not None:
            chu = muc
        can = _BI_DANH_CAN_LE.get(str(_lay(k, "can_le", "align", "alignment", mac_dinh="trai")).strip().lower(), "trai")
        return [{"loai": "doan", "chu": _chu(chu),
                 "dam": _bool(_lay(k, "dam", "bold", "dam_net")), "nghieng": _bool(_lay(k, "nghieng", "italic")),
                 "can_le": can}]
    if loai == "danh_sach":
        if muc is None:
            muc = chu
        if isinstance(muc, str):
            muc = [re.sub(r"^\s*([-*•+]|\d{1,3}[.)])\s+", "", x) for x in muc.splitlines() if x.strip()]
        elif not isinstance(muc, (list, tuple)):
            muc = [muc]
        co_so = _bool(_lay(k, "co_so", "numbered", "ordered", "so"), str(loai_goc).lower() == "ol")
        return [{"loai": "danh_sach", "muc": [_chu(x) for x in muc if _chu(x).strip()], "co_so": co_so}]
    if loai == "bang":
        if hang is None:
            hang = chu
        hang = _chuan_hoa_hang_bang(hang)
        if not hang:
            canh_bao.append("Bỏ qua khối %d (bảng rỗng)." % so)
            return []
        return [{"loai": "bang", "hang": hang,
                 "dong_dau_la_tieu_de": _bool(_lay(k, "dong_dau_la_tieu_de", "header", "co_tieu_de"), True)}]
    if loai == "anh":
        if not isinstance(anh, str) or not anh.strip():
            canh_bao.append("Bỏ qua khối %d (ảnh thiếu 'duong_dan')." % so)
            return []
        return [{"loai": "anh", "duong_dan": anh.strip(), "rong_cm": _so(_lay(k, "rong_cm", "width_cm", "rong"))}]
    return [{"loai": "ngat_trang"}]


def _chuan_hoa_hang_bang(hang) -> list:
    """hang -> list[list[str]] chữ nhật (đệm ô trống cho đủ cột)."""
    if hang is None:
        return []
    if isinstance(hang, str):
        kq = _chuoi_thanh_khoi(hang)
        for k in kq:
            if k.get("loai") == "bang":
                return k["hang"]
        hang = [d.split("\t") if "\t" in d else [d] for d in hang.splitlines() if d.strip()]
    if isinstance(hang, dict):
        hang = [hang]
    rows = []
    if isinstance(hang, (list, tuple)) and hang and all(isinstance(r, dict) for r in hang):
        cot = []
        for r in hang:
            for key in r:
                if key not in cot:
                    cot.append(key)
        rows.append([_chu(c) for c in cot])
        for r in hang:
            rows.append([_chu(r.get(c)) for c in cot])
    else:
        for r in hang if isinstance(hang, (list, tuple)) else [hang]:
            if isinstance(r, (list, tuple)):
                rows.append([_chu(c) for c in r])
            elif isinstance(r, dict):
                rows.append([_chu(v) for v in r.values()])
            else:
                s = _chu(r)
                rows.append(s.split("\t") if "\t" in s else [s])
    n = max((len(r) for r in rows), default=0)
    if n == 0:
        return []
    return [r + [""] * (n - len(r)) for r in rows]


def _chuan_hoa_khoi(noi_dung, canh_bao: list) -> list:
    """noi_dung (list khối, hoặc chuỗi, hoặc dict lẻ) -> list khối chuẩn."""
    if noi_dung is None:
        return []
    if isinstance(noi_dung, str):
        return _chuoi_thanh_khoi(noi_dung)
    if isinstance(noi_dung, dict):
        # {"khoi":[...]} hoặc một khối lẻ
        con = _lay(noi_dung, "khoi", "blocks", "noi_dung", "content")
        if isinstance(con, list):
            noi_dung = con
        else:
            noi_dung = [noi_dung]
    if not isinstance(noi_dung, (list, tuple)):
        return [{"loai": "doan", "chu": _chu(noi_dung)}]
    kq = []
    for i, k in enumerate(noi_dung, 1):
        kq.extend(_chuan_hoa_mot(k, canh_bao, i))
    return kq


_RE_DAM = re.compile(r"\*\*(.+?)\*\*", re.S)


def _tach_dam(chu: str) -> list:
    """'a **b** c' -> [('a ',False),('b',True),(' c',False)] (markdown đậm đơn giản)."""
    kq, i = [], 0
    for m in _RE_DAM.finditer(chu):
        if m.start() > i:
            kq.append((chu[i:m.start()], False))
        kq.append((m.group(1), True))
        i = m.end()
    if i < len(chu):
        kq.append((chu[i:], False))
    return kq or [("", False)]


_SCHEMA_KHOI = {
    "type": "array",
    "description": "Danh sách khối theo thứ tự. Mỗi khối là object có 'loai'.",
    "items": {
        "type": "object",
        "properties": {
            "loai": {"type": "string", "enum": ["tieu_de", "doan", "danh_sach", "bang", "anh", "ngat_trang"]},
            "chu": {"type": "string", "description": "Chữ của tieu_de/doan. Viết **chữ** để in đậm một phần"},
            "cap": {"type": "integer", "description": "Cấp tiêu đề 1-4"},
            "dam": {"type": "boolean"}, "nghieng": {"type": "boolean"},
            "can_le": {"type": "string", "enum": ["trai", "giua", "phai", "deu"]},
            "muc": {"type": "array", "items": {"type": "string"}, "description": "Các mục của danh_sach"},
            "co_so": {"type": "boolean", "description": "danh_sach đánh số 1,2,3 (mặc định gạch đầu dòng)"},
            "hang": {"type": "array", "items": {"type": "array", "items": {"type": "string"}},
                     "description": "Các hàng của bang, hàng đầu là tiêu đề"},
            "dong_dau_la_tieu_de": {"type": "boolean"},
            "duong_dan": {"type": "string", "description": "File ảnh (png/jpg) trong thư mục làm việc"},
            "rong_cm": {"type": "number"},
        },
        "required": ["loai"],
    },
}

_MO_TA_KHOI = (" Khối: {loai:'tieu_de',cap,chu} {loai:'doan',chu,dam?,nghieng?,can_le?} "
               "{loai:'danh_sach',muc:[...],co_so?} {loai:'bang',hang:[[...]]} {loai:'anh',duong_dan,rong_cm?} "
               "{loai:'ngat_trang'}. Dễ dãi: noi_dung là chuỗi thì tự chia đoạn (hiểu cả markdown #, -, 1., |bảng|); "
               "khối thiếu 'loai' mà có 'chu' thì là đoạn.")


# ======================================================================
# Word (.docx)
# ======================================================================

def _docx_so_moi(doc, para_list):
    """Cho danh sách đánh số bắt đầu lại từ 1 (python-docx mặc định đếm nối tiếp các danh sách)."""
    try:
        numbering = doc.part.numbering_part.element
        style = doc.styles["List Number"]
        num_id = style.element.pPr.numPr.numId.val
        abs_id = numbering.num_having_numId(num_id).abstractNumId.val
        num = numbering.add_num(abs_id)
        num.add_lvlOverride(ilvl=0).add_startOverride(1)
        for p in para_list:
            numPr = p._p.get_or_add_pPr().get_or_add_numPr()
            numPr.get_or_add_ilvl().val = 0
            numPr.get_or_add_numId().val = num.numId
    except Exception:
        pass  # không đánh số lại được thì vẫn dùng kiểu List Number mặc định


def _docx_them_chu(para, chu, dam=False, nghieng=False):
    for doan, d in _tach_dam(chu):
        dong = doan.split("\n")
        for j, s in enumerate(dong):
            r = para.add_run(s)
            r.bold = True if (dam or d) else None
            r.italic = True if nghieng else None
            if j < len(dong) - 1:
                r.add_break()


@_bao_loi
def _tao_docx(args, ctx):
    docx = _nap("docx", "python-docx")
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt

    canh_bao = []
    p_goc = _duong_dan_hoac_mac_dinh(args, ".docx", canh_bao)
    dich = _an_toan(ctx, _sua_duoi(p_goc, ".docx", canh_bao), ghi=True)
    tieu_de = _chu(_lay(args, "tieu_de", "title")).strip()
    khoi = _chuan_hoa_khoi(_lay(args, "noi_dung", "khoi", "blocks", "content", "noi_dung_van_ban"), canh_bao)
    if not khoi and not tieu_de:
        raise LoiTool("'noi_dung' rỗng. Truyền list khối, ví dụ [{\"loai\":\"doan\",\"chu\":\"...\"}].", ma="tham_so")

    doc = docx.Document()
    st = doc.styles["Normal"]
    st.font.name = "Calibri"
    st.font.size = Pt(11)
    rfonts = st.element.get_or_add_rPr().get_or_add_rFonts()  # đúng thứ tự phần tử XML mà Word yêu cầu
    for thuoc_tinh in ("w:ascii", "w:hAnsi", "w:cs"):
        rfonts.set(qn(thuoc_tinh), "Calibri")
    rfonts.set(qn("w:eastAsia"), "MS Gothic")  # chữ Nhật/Hán hiện đúng
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Cm(21.0), Cm(29.7)  # A4
    sec.left_margin = sec.right_margin = Cm(2.0)
    sec.top_margin = sec.bottom_margin = Cm(2.0)
    rong_toi_da = Cm(17.0)

    if tieu_de:
        doc.core_properties.title = tieu_de
        if not (khoi and khoi[0]["loai"] == "tieu_de" and khoi[0]["chu"].strip() == tieu_de):
            doc.add_heading(tieu_de, level=0)
    doc.core_properties.author = "Qwen Offline"

    can = {"trai": WD_ALIGN_PARAGRAPH.LEFT, "giua": WD_ALIGN_PARAGRAPH.CENTER,
           "phai": WD_ALIGN_PARAGRAPH.RIGHT, "deu": WD_ALIGN_PARAGRAPH.JUSTIFY}
    dem = {"tieu_de": 0, "doan": 0, "danh_sach": 0, "bang": 0, "anh": 0, "ngat_trang": 0}
    for i, k in enumerate(khoi, 1):
        _kiem_dung(ctx)
        loai = k["loai"]
        if loai == "tieu_de":
            h = doc.add_heading("", level=k["cap"])
            _docx_them_chu(h, k["chu"])
        elif loai == "doan":
            p = doc.add_paragraph()
            _docx_them_chu(p, k["chu"], k.get("dam"), k.get("nghieng"))
            p.alignment = can.get(k.get("can_le"), WD_ALIGN_PARAGRAPH.LEFT)
        elif loai == "danh_sach":
            if not k["muc"]:
                continue
            kieu = "List Number" if k["co_so"] else "List Bullet"
            ds_p = []
            for m in k["muc"]:
                p = doc.add_paragraph(style=kieu)
                _docx_them_chu(p, m)
                ds_p.append(p)
            if k["co_so"]:
                _docx_so_moi(doc, ds_p)
        elif loai == "bang":
            hang = k["hang"]
            bang = doc.add_table(rows=len(hang), cols=len(hang[0]))
            try:
                bang.style = doc.styles["Table Grid"]
            except KeyError:
                pass
            for r, row in enumerate(hang):
                for c, gt in enumerate(row):
                    o = bang.cell(r, c)
                    _docx_them_chu(o.paragraphs[0], gt, dam=(r == 0 and k["dong_dau_la_tieu_de"]))
            doc.add_paragraph()  # khoảng cách sau bảng
        elif loai == "anh":
            p_anh = _an_toan(ctx, k["duong_dan"], ghi=False)
            if not os.path.isfile(p_anh):
                canh_bao.append("Khối %d: không thấy ảnh '%s', đã bỏ qua." % (i, k["duong_dan"]))
                continue
            try:
                if k.get("rong_cm"):
                    doc.add_picture(p_anh, width=min(Cm(k["rong_cm"]), rong_toi_da))
                else:
                    hinh = doc.add_picture(p_anh)
                    if hinh.width > rong_toi_da:
                        ti_le = rong_toi_da / hinh.width
                        hinh.width, hinh.height = int(rong_toi_da), int(hinh.height * ti_le)
            except Exception as e:
                canh_bao.append("Khối %d: không chèn được ảnh '%s' (%s), đã bỏ qua." % (i, k["duong_dan"], e))
                continue
        elif loai == "ngat_trang":
            doc.add_page_break()
        dem[loai] += 1

    ghi_de = _luu_an_toan(dich, doc.save)
    rel = _tuong_doi(ctx, dich)
    mo_ta = ", ".join("%d %s" % (v, {"tieu_de": "tiêu đề", "doan": "đoạn", "danh_sach": "danh sách",
                                     "bang": "bảng", "anh": "ảnh", "ngat_trang": "ngắt trang"}[t])
                      for t, v in dem.items() if v)
    kq = "Đã tạo %s (%s)%s." % (rel, mo_ta or "chỉ có tiêu đề", ", ghi đè file cũ" if ghi_de else "")
    if canh_bao:
        kq += "\nLưu ý: " + " ".join(canh_bao)
    return ok(kq, [rel])


@_bao_loi
def _doc_docx(args, ctx):
    docx = _nap("docx", "python-docx")
    from docx.table import Table
    from docx.text.paragraph import Paragraph
    from docx.oxml.ns import qn

    p = _file_doc(ctx, args, (".docx", ".docm"))
    doc = docx.Document(p)
    dong = []
    for el in doc.element.body.iterchildren():
        if el.tag == qn("w:p"):
            para = Paragraph(el, doc)
            chu = para.text
            ten_kieu = (para.style.name if para.style is not None else "") or ""
            co_anh = bool(el.findall(".//" + qn("w:drawing")))
            if not chu.strip() and not co_anh:
                continue
            m = re.match(r"Heading (\d)", ten_kieu)
            if ten_kieu == "Title":
                chu = "# " + chu
            elif m:
                chu = "#" * int(m.group(1)) + " " + chu
            elif ten_kieu.startswith("List"):
                chu = "- " + chu
            if co_anh:
                chu = (chu + " [ảnh]").strip()
            dong.append(chu)
        elif el.tag == qn("w:tbl"):
            bang = Table(el, doc)
            for row in bang.rows:
                o = []
                truoc = None
                for cell in row.cells:
                    if cell._tc is truoc:  # ô gộp lặp lại
                        continue
                    truoc = cell._tc
                    o.append(cell.text.replace("\n", " ").strip())
                dong.append(" | ".join(o))
            dong.append("")
    chu = "\n".join(dong).strip()
    if not chu:
        return ok("(File %s không có chữ.)" % _tuong_doi(ctx, p))
    return ok(_cat(chu))


# ======================================================================
# Excel (.xlsx)
# ======================================================================

_RE_SO = re.compile(r"^-?(0|[1-9]\d*)(\.\d+)?$")


def _sua_cong_thuc(f: str) -> str:
    """Đổi ';' ngăn tham số (kiểu Excel tiếng Việt/Đức) thành ',' (ngoài chuỗi trong ngoặc kép)."""
    kq, trong_chuoi = [], False
    for ch in f:
        if ch == '"':
            trong_chuoi = not trong_chuoi
        if ch == ";" and not trong_chuoi:
            ch = ","
        kq.append(ch)
    return "".join(kq)


def _gia_tri_o(v):
    """Giá trị JSON -> giá trị ô openpyxl. '=...' là công thức; chuỗi số '12' / '3.5' thành số."""
    if v is None or isinstance(v, (bool, int, float)):
        return v
    if isinstance(v, (list, dict)):
        return json.dumps(v, ensure_ascii=False)
    s = str(v)
    t = s.strip()
    if t.startswith("=") and len(t) > 1:
        return _sua_cong_thuc(t)
    if _RE_SO.match(t):
        try:
            return int(t) if "." not in t else float(t)
        except ValueError:
            pass
    return s


def _ten_sheet(ten, so: int, da_dung: set) -> str:
    s = re.sub(r"[\[\]:*?/\\]", "", _chu(ten)).strip().strip("'")[:31].strip()
    if not s:
        s = "Sheet%d" % so
    goc, n = s, 2
    while s.lower() in da_dung:
        hau = " (%d)" % n
        s = goc[:31 - len(hau)] + hau
        n += 1
    da_dung.add(s.lower())
    return s


def _chuan_hoa_sheets(args, canh_bao) -> list:
    sheets = _lay(args, "sheets", "sheet", "bang_tinh", "trang_tinh")
    if sheets is None and _lay(args, "hang", "rows", "data") is not None:
        sheets = [{"ten": _lay(args, "ten", "ten_sheet", mac_dinh="Sheet1"), "hang": _lay(args, "hang", "rows", "data")}]
    if isinstance(sheets, str):
        try:
            sheets = json.loads(sheets)
        except ValueError:
            raise LoiTool("'sheets' phải là list [{ten, hang:[[...]]}].", ma="tham_so")
    if isinstance(sheets, dict):
        if any(k in sheets for k in ("hang", "rows", "data", "ten", "name")):
            sheets = [sheets]
        else:  # {"Tên sheet": [[...]], ...}
            sheets = [{"ten": k, "hang": v} for k, v in sheets.items()]
    if not isinstance(sheets, (list, tuple)) or not sheets:
        raise LoiTool("Thiếu 'sheets': list [{\"ten\":\"Sheet1\",\"hang\":[[\"A\",1],[\"B\",2]]}].", ma="tham_so")
    if all(isinstance(x, (list, tuple)) for x in sheets):  # model đưa thẳng list hàng
        sheets = [{"ten": "Sheet1", "hang": sheets}]
    kq = []
    for i, sh in enumerate(sheets, 1):
        if not isinstance(sh, dict):
            canh_bao.append("Bỏ qua sheet %d (không phải object)." % i)
            continue
        hang = _lay(sh, "hang", "rows", "data", "du_lieu", mac_dinh=[])
        if isinstance(hang, dict):
            hang = [hang]
        if isinstance(hang, (list, tuple)) and hang and all(isinstance(r, dict) for r in hang):
            cot = []
            for r in hang:
                cot += [c for c in r if c not in cot]
            hang = [cot] + [[r.get(c) for c in cot] for r in hang]
        rows = []
        for r in hang if isinstance(hang, (list, tuple)) else [hang]:
            if isinstance(r, (list, tuple)):
                rows.append(list(r))
            elif isinstance(r, str) and "\t" in r:
                rows.append(r.split("\t"))
            else:
                rows.append([r])
        kq.append({"ten": _lay(sh, "ten", "name", "title", "ten_sheet"), "hang": rows,
                   "dong_dau_dam": _bool(_lay(sh, "dong_dau_dam", "header_bold"), True),
                   "do_rong_cot": _lay(sh, "do_rong_cot", "column_widths", "widths"),
                   "dong_bang_dau": _bool(_lay(sh, "dong_bang_dau", "freeze_header"), True)})
    if not kq:
        raise LoiTool("Không có sheet hợp lệ trong 'sheets'.", ma="tham_so")
    return kq


@_bao_loi
def _tao_xlsx(args, ctx):
    openpyxl = _nap("openpyxl", "openpyxl")
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import column_index_from_string, get_column_letter

    canh_bao = []
    p_goc = _duong_dan_hoac_mac_dinh(args, ".xlsx", canh_bao)
    dich = _an_toan(ctx, _sua_duoi(p_goc, ".xlsx", canh_bao), ghi=True)
    sheets = _chuan_hoa_sheets(args, canh_bao)

    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    da_dung, tom = set(), []
    for i, sh in enumerate(sheets, 1):
        _kiem_dung(ctx)
        ten = _ten_sheet(sh["ten"], i, da_dung)
        if sh["ten"] is not None and ten != _chu(sh["ten"]).strip():
            canh_bao.append("Tên sheet '%s' đổi thành '%s' (≤31 ký tự, không có []:*?/\\)." % (sh["ten"], ten))
        ws = wb.create_sheet(ten)
        n_ct = 0
        rong = {}
        for r, row in enumerate(sh["hang"], 1):
            for c, v in enumerate(row, 1):
                gt = _gia_tri_o(v)
                if gt is None:
                    continue
                o = ws.cell(row=r, column=c, value=gt)
                if isinstance(gt, str) and gt.startswith("="):
                    n_ct += 1
                    rong[c] = max(rong.get(c, 0), 10)
                else:
                    dai = max((len(x) for x in _chu(gt).split("\n")), default=0)
                    rong[c] = max(rong.get(c, 0), dai)
                if r == 1 and sh["dong_dau_dam"]:
                    o.font = Font(bold=True)
                    o.fill = PatternFill("solid", fgColor="DDEBF7")
        # Độ rộng cột: tự ước lượng, rồi áp do_rong_cot nếu có
        for c, d in rong.items():
            ws.column_dimensions[get_column_letter(c)].width = min(max(8, d + 2), 60)
        drc = sh["do_rong_cot"]
        if isinstance(drc, (list, tuple)):
            drc = {get_column_letter(j): w for j, w in enumerate(drc, 1)}
        if isinstance(drc, dict):
            for cot, w in drc.items():
                try:
                    chu_cot = get_column_letter(int(cot)) if str(cot).isdigit() else str(cot).strip().upper()
                    column_index_from_string(chu_cot)
                    ws.column_dimensions[chu_cot].width = float(w)
                except (ValueError, TypeError):
                    canh_bao.append("Bỏ qua độ rộng cột '%s'." % cot)
        if sh["dong_bang_dau"] and len(sh["hang"]) > 1:
            ws.freeze_panes = "A2"
        tom.append("'%s' %d hàng%s" % (ten, len(sh["hang"]), (", %d công thức" % n_ct) if n_ct else ""))

    ghi_de = _luu_an_toan(dich, wb.save)
    rel = _tuong_doi(ctx, dich)
    kq = "Đã tạo %s: %d sheet (%s)%s." % (rel, len(tom), "; ".join(tom), ", ghi đè file cũ" if ghi_de else "")
    if canh_bao:
        kq += "\nLưu ý: " + " ".join(canh_bao)
    return ok(kq, [rel])


def _hien_gia_tri(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    if hasattr(v, "isoformat"):
        return v.isoformat()
    return str(v).replace("\t", " ").replace("\r", " ").replace("\n", " ")


def _tim_sheet(wb, sheet):
    if sheet is None or (isinstance(sheet, str) and not sheet.strip()):
        return None
    if isinstance(sheet, int) or (isinstance(sheet, str) and sheet.strip().isdigit()
                                  and sheet.strip() not in wb.sheetnames):
        i = int(sheet)
        if 1 <= i <= len(wb.sheetnames):
            return wb.sheetnames[i - 1]
    s = str(sheet).strip()
    for ten in wb.sheetnames:
        if ten == s:
            return ten
    for ten in wb.sheetnames:
        if ten.lower() == s.lower():
            return ten
    return False


@_bao_loi
def _doc_xlsx(args, ctx):
    openpyxl = _nap("openpyxl", "openpyxl")
    from openpyxl.utils import get_column_letter

    p = _file_doc(ctx, args, (".xlsx", ".xlsm"))
    toi_da = int(_so(_lay(args, "toi_da_dong", "max_rows"), 100) or 100)
    toi_da = max(1, min(toi_da, 2000))
    wb_ct = openpyxl.load_workbook(p, data_only=False)
    wb_gt = openpyxl.load_workbook(p, data_only=True)
    ten = _tim_sheet(wb_ct, _lay(args, "sheet", "ten_sheet", "sheet_name"))
    if ten is False:
        raise LoiTool("Không có sheet '%s'. Các sheet: %s" % (_lay(args, "sheet"), ", ".join(wb_ct.sheetnames)),
                      ma="khong_tim_thay")
    cac_ten = [ten] if ten else wb_ct.sheetnames
    phan = []
    if not ten and len(wb_ct.sheetnames) > 1:
        phan.append("File có %d sheet: %s" % (len(wb_ct.sheetnames), ", ".join(wb_ct.sheetnames)))
    for t in cac_ten:
        _kiem_dung(ctx)
        ws, wv = wb_ct[t], wb_gt[t]
        max_r, max_c = ws.max_row or 0, min(ws.max_column or 0, 50)
        dong = []  # (có dữ liệu?, dòng TSV)
        for r in range(1, min(max_r, toi_da) + 1):
            o = []
            for c in range(1, max_c + 1):
                f = ws.cell(row=r, column=c).value
                v = wv.cell(row=r, column=c).value
                if isinstance(f, str) and f.startswith("="):
                    o.append(("%s ⟨%s⟩" % (_hien_gia_tri(v), f)) if v is not None else f)
                else:
                    o.append(_hien_gia_tri(f))
            while o and o[-1] == "":
                o.pop()
            dong.append((bool(o), str(r) + "\t" + "\t".join(o)))
        while dong and not dong[-1][0]:
            dong.pop()
        dong = [d for _, d in dong]
        tieu = "## Sheet '%s' (%d hàng × %d cột)" % (t, max_r, ws.max_column or 0)
        dau = "#\t" + "\t".join(get_column_letter(c) for c in range(1, max_c + 1))
        khoi = [tieu, dau] + dong
        if max_r > toi_da:
            khoi.append("[... còn %d hàng nữa, tăng toi_da_dong để xem ...]" % (max_r - toi_da))
        phan.append("\n".join(khoi))
    kq = "\n\n".join(phan)
    if "⟨=" in kq or re.search(r"\t=", kq):
        kq += "\n(Ô công thức hiện dạng 'giá_trị ⟨=công thức⟩'; chỉ có công thức nghĩa là file chưa được Excel tính lại.)"
    return ok(_cat(kq))


@_bao_loi
def _sua_xlsx(args, ctx):
    openpyxl = _nap("openpyxl", "openpyxl")
    from openpyxl.utils.cell import coordinate_from_string

    canh_bao = []
    p_goc = _lay(args, "duong_dan", "ten_file", "file", "path", "filename")
    if not isinstance(p_goc, str) or not p_goc.strip():
        raise LoiTool("Thiếu 'duong_dan' (file .xlsx cần sửa).", ma="tham_so")
    dich = _an_toan(ctx, p_goc, ghi=True)
    if os.path.splitext(dich)[1].lower() not in (".xlsx", ".xlsm"):
        raise LoiTool("sua_xlsx chỉ sửa file .xlsx/.xlsm.", ma="tham_so")
    o = _lay(args, "o", "cells", "o_moi", "gia_tri", "values")
    if isinstance(o, str):
        try:
            o = json.loads(o)
        except ValueError:
            raise LoiTool("'o' phải là object {\"A1\": giá_trị, ...}.", ma="tham_so")
    if isinstance(o, (list, tuple)):  # [{"o":"A1","gia_tri":5}] hoặc [["A1",5]]
        d = {}
        for x in o:
            if isinstance(x, dict):
                k = _lay(x, "o", "dia_chi", "cell", "address")
                d[k] = _lay(x, "gia_tri", "value", "v")
            elif isinstance(x, (list, tuple)) and len(x) == 2:
                d[x[0]] = x[1]
        o = d
    if not isinstance(o, dict) or not o:
        raise LoiTool("Thiếu 'o': object {\"A1\": giá_trị, \"B2\": \"=SUM(B1:B1)\"}.", ma="tham_so")

    moi = not os.path.isfile(dich)
    if moi:
        wb = openpyxl.Workbook()
        canh_bao.append("File chưa có nên đã tạo mới.")
    else:
        wb = openpyxl.load_workbook(dich, keep_vba=dich.lower().endswith(".xlsm"))
    sheet = _lay(args, "sheet", "ten_sheet", "sheet_name")
    ten = _tim_sheet(wb, sheet)
    if ten is None:
        ws = wb.active
    elif ten is False:
        ws = wb.create_sheet(_ten_sheet(sheet, len(wb.sheetnames) + 1, {s.lower() for s in wb.sheetnames}))
        if moi and wb.sheetnames[0] == "Sheet" and wb["Sheet"].max_row == 1 and wb["Sheet"]["A1"].value is None:
            wb.remove(wb["Sheet"])
        canh_bao.append("Đã tạo sheet mới '%s'." % ws.title)
    else:
        ws = wb[ten]
    sai = []
    n = 0
    for dia_chi, v in o.items():
        dc = str(dia_chi).strip().upper().replace("$", "")
        try:
            coordinate_from_string(dc)
            ws[dc] = _gia_tri_o(v)
            n += 1
        except Exception:
            sai.append(str(dia_chi))
    if sai:
        canh_bao.append("Bỏ qua địa chỉ ô không hợp lệ: %s (dạng đúng: A1, B12)." % ", ".join(sai))
    if n == 0:
        raise LoiTool("Không có ô hợp lệ nào để ghi. " + " ".join(canh_bao), ma="tham_so")
    _luu_an_toan(dich, wb.save)
    rel = _tuong_doi(ctx, dich)
    kq = "Đã ghi %d ô vào sheet '%s' của %s." % (n, ws.title, rel)
    if canh_bao:
        kq += "\nLưu ý: " + " ".join(canh_bao)
    return ok(kq, [rel])


# ======================================================================
# PDF
# ======================================================================

_FONT_DA_DANG_KY = {}   # khóa -> tên font reportlab (đăng ký 1 lần trong tiến trình)

_HO_FONT = [  # (tên, thường, đậm, nghiêng, đậm nghiêng) trong C:\Windows\Fonts
    ("Arial", "arial.ttf", "arialbd.ttf", "ariali.ttf", "arialbi.ttf"),
    ("SegoeUI", "segoeui.ttf", "segoeuib.ttf", "segoeuii.ttf", "segoeuiz.ttf"),
    ("Tahoma", "tahoma.ttf", "tahomabd.ttf", None, None),
]
_FONT_CJK = [("Meiryo", "meiryo.ttc", "meiryob.ttc"), ("MSGothic", "msgothic.ttc", None)]
_RE_CJK = re.compile(r"[\u3000-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uff00-\uffef]+")


def _thu_muc_font() -> str:
    return os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")


def _dang_ky_font_chinh():
    """Đăng ký họ font Unicode (Arial → Segoe UI → Tahoma). Trả (thường, đậm, nghiêng, đậm_nghiêng) hoặc None."""
    if "chinh" in _FONT_DA_DANG_KY:
        return _FONT_DA_DANG_KY["chinh"]
    from reportlab.lib.fonts import addMapping
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    fd = _thu_muc_font()
    kq = None
    for ten, *tep in _HO_FONT:
        if not os.path.isfile(os.path.join(fd, tep[0])):
            continue
        try:
            ten_bien = []
            for j, hau in enumerate(("", "-Bold", "-Italic", "-BoldItalic")):
                f = tep[j] if tep[j] and os.path.isfile(os.path.join(fd, tep[j])) else None
                if f is None:  # thiếu biến thể -> dùng bản đậm hoặc thường
                    ten_bien.append(ten_bien[1] if j == 3 and len(ten_bien) > 1 else ten_bien[0])
                    continue
                pdfmetrics.registerFont(TTFont("Q" + ten + hau, os.path.join(fd, f)))
                ten_bien.append("Q" + ten + hau)
            for b, i, tn in ((0, 0, ten_bien[0]), (1, 0, ten_bien[1]), (0, 1, ten_bien[2]), (1, 1, ten_bien[3])):
                addMapping(ten_bien[0], b, i, tn)
            kq = tuple(ten_bien)
            break
        except Exception:
            continue
    _FONT_DA_DANG_KY["chinh"] = kq
    return kq


def _dang_ky_font_cjk():
    if "cjk" in _FONT_DA_DANG_KY:
        return _FONT_DA_DANG_KY["cjk"]
    from reportlab.lib.fonts import addMapping
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    fd = _thu_muc_font()
    kq = None
    for ten, thuong, dam in _FONT_CJK:
        if not os.path.isfile(os.path.join(fd, thuong)):
            continue
        try:
            pdfmetrics.registerFont(TTFont("Q" + ten, os.path.join(fd, thuong), subfontIndex=0))
            ten_dam = "Q" + ten
            if dam and os.path.isfile(os.path.join(fd, dam)):
                try:
                    pdfmetrics.registerFont(TTFont("Q" + ten + "-Bold", os.path.join(fd, dam), subfontIndex=0))
                    ten_dam = "Q" + ten + "-Bold"
                except Exception:
                    pass
            for b, i, tn in ((0, 0, "Q" + ten), (1, 0, ten_dam), (0, 1, "Q" + ten), (1, 1, ten_dam)):
                addMapping("Q" + ten, b, i, tn)
            kq = "Q" + ten
            break
        except Exception:
            continue
    _FONT_DA_DANG_KY["cjk"] = kq
    return kq


def _pdf_markup(chu: str, cjk_font) -> str:
    """Chữ thường -> mini-markup reportlab (escape XML, **đậm**, xuống dòng, bọc chữ Nhật/Hán bằng font CJK)."""
    from xml.sax.saxutils import escape

    def ma_hoa(s):
        s = escape(s)
        if cjk_font:
            s = _RE_CJK.sub(lambda m: '<font name="%s">%s</font>' % (cjk_font, m.group(0)), s)
        return s.replace("\n", "<br/>")

    return "".join(("<b>%s</b>" % ma_hoa(s)) if d else ma_hoa(s) for s, d in _tach_dam(chu))


@_bao_loi
def _tao_pdf(args, ctx):
    _nap("reportlab", "reportlab")
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT, TA_RIGHT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.platypus import (Image, ListFlowable, ListItem, PageBreak, Paragraph, SimpleDocTemplate,
                                    Spacer, Table, TableStyle)

    canh_bao = []
    p_goc = _duong_dan_hoac_mac_dinh(args, ".pdf", canh_bao)
    dich = _an_toan(ctx, _sua_duoi(p_goc, ".pdf", canh_bao), ghi=True)
    tieu_de = _chu(_lay(args, "tieu_de", "title")).strip()
    khoi = _chuan_hoa_khoi(_lay(args, "noi_dung", "khoi", "blocks", "content"), canh_bao)
    if not khoi and not tieu_de:
        raise LoiTool("'noi_dung' rỗng. Truyền list khối, ví dụ [{\"loai\":\"doan\",\"chu\":\"...\"}].", ma="tham_so")

    ho = _dang_ky_font_chinh()
    if ho is None:
        ho = ("Helvetica", "Helvetica-Bold", "Helvetica-Oblique", "Helvetica-BoldOblique")
        canh_bao.append("Không tìm thấy font Arial/Segoe UI/Tahoma: chữ tiếng Việt có dấu có thể lỗi.")
    thuong, dam = ho[0], ho[1]
    tat_ca_chu = tieu_de + json.dumps(khoi, ensure_ascii=False)
    cjk = _dang_ky_font_cjk() if _RE_CJK.search(tat_ca_chu) else None
    if _RE_CJK.search(tat_ca_chu) and not cjk:
        canh_bao.append("Không có font tiếng Nhật (Meiryo/MS Gothic): chữ Nhật có thể không hiện.")

    co = {1: 18, 2: 15, 3: 13, 4: 12}
    kieu_doan = ParagraphStyle("Doan", fontName=thuong, fontSize=11, leading=15, spaceAfter=6)
    kieu_tieu_de = ParagraphStyle("TieuDe", fontName=dam, fontSize=22, leading=28, alignment=TA_CENTER,
                                  spaceAfter=14)
    kieu_h = {c: ParagraphStyle("H%d" % c, fontName=dam, fontSize=s, leading=s * 1.3, spaceBefore=10,
                                spaceAfter=6, textColor=colors.HexColor("#1F3864")) for c, s in co.items()}
    kieu_o = ParagraphStyle("O", fontName=thuong, fontSize=10, leading=13)
    kieu_o_dau = ParagraphStyle("ODau", parent=kieu_o, fontName=dam)
    can = {"trai": TA_LEFT, "giua": TA_CENTER, "phai": TA_RIGHT, "deu": TA_JUSTIFY}
    rong_trang = A4[0] - 4 * cm

    cac_trang = [0]

    def chan_trang(canvas, doc):
        cac_trang[0] = max(cac_trang[0], doc.page)
        canvas.saveState()
        canvas.setFont(thuong, 9)
        canvas.drawCentredString(A4[0] / 2, 1.2 * cm, "Trang %d" % doc.page)
        canvas.restoreState()

    luong = []
    if tieu_de and not (khoi and khoi[0]["loai"] == "tieu_de" and khoi[0]["chu"].strip() == tieu_de):
        luong.append(Paragraph(_pdf_markup(tieu_de, cjk), kieu_tieu_de))
    for i, k in enumerate(khoi, 1):
        _kiem_dung(ctx)
        loai = k["loai"]
        if loai == "tieu_de":
            luong.append(Paragraph(_pdf_markup(k["chu"], cjk), kieu_h[k["cap"]]))
        elif loai == "doan":
            m = _pdf_markup(k["chu"], cjk)
            if k.get("dam"):
                m = "<b>%s</b>" % m
            if k.get("nghieng"):
                m = "<i>%s</i>" % m
            luong.append(Paragraph(m, ParagraphStyle("D%d" % i, parent=kieu_doan,
                                                     alignment=can.get(k.get("can_le"), TA_LEFT))))
        elif loai == "danh_sach":
            if not k["muc"]:
                continue
            muc = [ListItem(Paragraph(_pdf_markup(m, cjk), kieu_doan), leftIndent=18) for m in k["muc"]]
            if k["co_so"]:
                luong.append(ListFlowable(muc, bulletType="1", bulletFormat="%s.", bulletFontName=thuong,
                                          bulletFontSize=11, leftIndent=18))
            else:
                luong.append(ListFlowable(muc, bulletType="bullet", start="\u2022", bulletFontName=thuong,
                                          bulletFontSize=11, leftIndent=18))
            luong.append(Spacer(1, 4))
        elif loai == "bang":
            hang = k["hang"]
            dau = k["dong_dau_la_tieu_de"]
            du_lieu = [[Paragraph(_pdf_markup(gt, cjk), kieu_o_dau if (r == 0 and dau) else kieu_o)
                        for gt in row] for r, row in enumerate(hang)]
            n_cot = len(hang[0])
            b = Table(du_lieu, colWidths=[rong_trang / n_cot] * n_cot, repeatRows=1 if dau else 0)
            kieu_bang = [("FONT", (0, 0), (-1, -1), thuong, 10),  # mặc định của Table là Helvetica
                         ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                         ("VALIGN", (0, 0), (-1, -1), "TOP"),
                         ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4)]
            if dau:
                kieu_bang.append(("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#DDEBF7")))
            b.setStyle(TableStyle(kieu_bang))
            luong.append(b)
            luong.append(Spacer(1, 8))
        elif loai == "anh":
            p_anh = _an_toan(ctx, k["duong_dan"], ghi=False)
            if not os.path.isfile(p_anh):
                canh_bao.append("Khối %d: không thấy ảnh '%s', đã bỏ qua." % (i, k["duong_dan"]))
                continue
            try:
                from reportlab.lib.utils import ImageReader
                w, h = ImageReader(p_anh).getSize()
                rong = min(k["rong_cm"] * cm if k.get("rong_cm") else w * 0.75, rong_trang)  # px -> pt (96 dpi)
                cao = h * rong / w
                if cao > A4[1] - 6 * cm:
                    cao = A4[1] - 6 * cm
                    rong = w * cao / h
                luong.append(Image(p_anh, width=rong, height=cao))
                luong.append(Spacer(1, 6))
            except Exception as e:
                canh_bao.append("Khối %d: không chèn được ảnh '%s' (%s), đã bỏ qua." % (i, k["duong_dan"], e))
                continue
        elif loai == "ngat_trang":
            luong.append(PageBreak())
    if not luong:
        luong.append(Spacer(1, 1))

    def luu(tep):
        doc = SimpleDocTemplate(tep, pagesize=A4, leftMargin=2 * cm, rightMargin=2 * cm, topMargin=2 * cm,
                                bottomMargin=2 * cm, title=tieu_de or os.path.splitext(os.path.basename(dich))[0],
                                author="Qwen Offline",
                                initialFontName=thuong)  # không kéo Helvetica vào PDF
        doc.build(luong, onFirstPage=chan_trang, onLaterPages=chan_trang)

    if callable(getattr(ctx, "tien_do", None)):
        ctx.tien_do("Đang dựng PDF...")
    ghi_de = _luu_an_toan(dich, luu)
    rel = _tuong_doi(ctx, dich)
    kq = "Đã tạo %s (%d trang, font %s)%s." % (rel, cac_trang[0], thuong.lstrip("Q"),
                                              ", ghi đè file cũ" if ghi_de else "")
    if canh_bao:
        kq += "\nLưu ý: " + " ".join(canh_bao)
    return ok(kq, [rel])


def _phan_trang(trang, tong: int) -> list:
    """'1-3' / '2' / '1,3,5-7' / 'tat_ca' -> list số trang (1-based) hợp lệ."""
    if trang is None:
        trang = "1-3"
    if isinstance(trang, (int, float)):
        trang = str(int(trang))
    if isinstance(trang, (list, tuple)):
        trang = ",".join(str(x) for x in trang)
    s = str(trang).strip().lower().replace(" ", "")
    if s in ("", "tat_ca", "tatca", "all", "*", "tất_cả", "tấtcả"):
        return list(range(1, tong + 1))
    kq = []
    for phan in s.split(","):
        if not phan:
            continue
        m = re.fullmatch(r"(\d+)?-(\d+)?", phan)
        try:
            if m:
                a = int(m.group(1) or 1)
                b = min(int(m.group(2) or tong), tong)
                a = max(a, 1)
                kq += list(range(a, b + 1))
            else:
                kq.append(int(phan))
        except ValueError:
            raise LoiTool("'trang' không hợp lệ: '%s' (vd '1-3', '2', '1,4-6', 'tat_ca')." % trang, ma="tham_so")
    return [t for t in dict.fromkeys(kq) if 1 <= t <= tong]


@_bao_loi
def _doc_pdf(args, ctx):
    pypdf = _nap("pypdf", "pypdf")
    p = _file_doc(ctx, args, (".pdf",))
    try:
        rd = pypdf.PdfReader(p)
        if rd.is_encrypted:
            try:
                rd.decrypt("")
            except Exception:
                raise LoiTool("PDF có mật khẩu, không đọc được.")
        tong = len(rd.pages)
    except LoiTool:
        raise
    except Exception as e:
        raise LoiTool("Không mở được PDF (%s)." % e)
    ds = _phan_trang(_lay(args, "trang", "pages", "page"), tong)
    if not ds:
        raise LoiTool("PDF có %d trang; 'trang' nằm ngoài phạm vi." % tong, ma="tham_so")
    phan = ["(PDF %d trang; đang xem trang %s)" % (tong, _rut_ds_trang(ds))]
    for t in ds:
        _kiem_dung(ctx)
        try:
            chu = rd.pages[t - 1].extract_text() or ""
        except Exception as e:
            chu = "[không trích được chữ: %s]" % e
        phan.append("--- Trang %d ---\n%s" % (t, chu.strip() or "[trang không có chữ — có thể là ảnh quét]"))
        if sum(len(x) for x in phan) > TOI_DA_KY_TU:
            break
    return ok(_cat("\n".join(phan)))


def _rut_ds_trang(ds: list) -> str:
    if not ds:
        return ""
    kq, dau, truoc = [], ds[0], ds[0]
    for t in ds[1:] + [None]:
        if t is not None and t == truoc + 1:
            truoc = t
            continue
        kq.append(str(dau) if dau == truoc else "%d-%d" % (dau, truoc))
        if t is not None:
            dau = truoc = t
    return ",".join(kq)


# ======================================================================
# Đăng ký
# ======================================================================

def lay_tools() -> list:
    dd = {"type": "string", "description": "Tên file, tương đối thư mục làm việc"}
    return [
        ToolDef(
            ten="tao_docx",
            mo_ta=("Tạo file Word .docx (đơn, thư, báo cáo, hợp đồng...). Dùng khi người dùng muốn file Word; "
                   "đừng dán nội dung ra chat. Font Calibri 11, khổ A4, tiếng Việt/Nhật đúng." + _MO_TA_KHOI),
            tham_so={"type": "object", "properties": {
                "duong_dan": dict(dd, description="Tên file .docx, vd 'don_xin_nghi.docx'"),
                "tieu_de": {"type": "string", "description": "Tiêu đề lớn đầu văn bản (tùy chọn)"},
                "noi_dung": _SCHEMA_KHOI},
                "required": ["noi_dung"]},
            nhom=NHOM_GHI, ham=_tao_docx, thu_vien=["docx"]),
        ToolDef(
            ten="doc_docx",
            mo_ta="Đọc chữ trong file Word .docx theo thứ tự (tiêu đề '#', danh sách '-', bảng dạng 'a | b').",
            tham_so={"type": "object", "properties": {"duong_dan": dd}, "required": ["duong_dan"]},
            nhom=NHOM_DOC, ham=_doc_docx, thu_vien=["docx"]),
        ToolDef(
            ten="tao_xlsx",
            mo_ta=("Tạo file Excel .xlsx nhiều sheet. Chuỗi bắt đầu '=' là công thức (tên hàm tiếng Anh, ngăn bằng "
                   "dấu phẩy, vd '=SUM(B2:B5)'); số giữ kiểu số (chuỗi '12' cũng thành số). Hàng đầu in đậm, "
                   "cố định hàng đầu, tự chỉnh độ rộng cột. Dễ dãi: thiếu 'sheets' mà có 'hang' thì tạo 1 sheet."),
            tham_so={"type": "object", "properties": {
                "duong_dan": dict(dd, description="Tên file .xlsx, vd 'bang_luong.xlsx'"),
                "sheets": {"type": "array", "items": {"type": "object", "properties": {
                    "ten": {"type": "string", "description": "Tên sheet (≤31 ký tự)"},
                    "hang": {"type": "array", "items": {"type": "array"},
                             "description": "Các hàng, mỗi hàng là list giá trị ô"},
                    "dong_dau_dam": {"type": "boolean"},
                    "do_rong_cot": {"type": "object", "description": "vd {\"A\": 20, \"B\": 12}"},
                    "dong_bang_dau": {"type": "boolean"}},
                    "required": ["ten", "hang"]}}},
                "required": ["sheets"]},
            nhom=NHOM_GHI, ham=_tao_xlsx, thu_vien=["openpyxl"]),
        ToolDef(
            ten="doc_xlsx",
            mo_ta=("Đọc file Excel .xlsx ra bảng TSV (cột đầu là số hàng, dòng '#' là chữ cột A,B,C để biết địa chỉ ô). "
                   "Ô công thức hiện 'giá_trị ⟨=công thức⟩'. Không ghi 'sheet' thì đọc mọi sheet."),
            tham_so={"type": "object", "properties": {
                "duong_dan": dd,
                "sheet": {"type": "string", "description": "Tên sheet (tùy chọn)"},
                "toi_da_dong": {"type": "integer", "description": "Số hàng tối đa mỗi sheet, mặc định 100"}},
                "required": ["duong_dan"]},
            nhom=NHOM_DOC, ham=_doc_xlsx, thu_vien=["openpyxl"]),
        ToolDef(
            ten="sua_xlsx",
            mo_ta=("Ghi giá trị/công thức vào một số ô của file Excel có sẵn, giữ nguyên phần còn lại. "
                   "Sheet chưa có thì tạo mới; file chưa có thì tạo mới."),
            tham_so={"type": "object", "properties": {
                "duong_dan": dd,
                "sheet": {"type": "string", "description": "Tên sheet"},
                "o": {"type": "object", "description": "{\"A1\": giá_trị, \"C5\": \"=SUM(C2:C4)\"}; null để xóa ô"}},
                "required": ["duong_dan", "sheet", "o"]},
            nhom=NHOM_GHI, ham=_sua_xlsx, thu_vien=["openpyxl"]),
        ToolDef(
            ten="tao_pdf",
            mo_ta=("Tạo file PDF khổ A4 (nhúng font Arial, tiếng Việt có dấu đúng; có chữ Nhật thì dùng Meiryo), "
                   "đánh số trang." + _MO_TA_KHOI),
            tham_so={"type": "object", "properties": {
                "duong_dan": dict(dd, description="Tên file .pdf, vd 'bao_cao.pdf'"),
                "tieu_de": {"type": "string", "description": "Tiêu đề lớn đầu tài liệu (tùy chọn)"},
                "noi_dung": _SCHEMA_KHOI},
                "required": ["noi_dung"]},
            nhom=NHOM_GHI, ham=_tao_pdf, thu_vien=["reportlab"]),
        ToolDef(
            ten="doc_pdf",
            mo_ta="Trích chữ từ file PDF. 'trang' dạng '1-3' (mặc định), '2', '1,4-6' hoặc 'tat_ca'.",
            tham_so={"type": "object", "properties": {
                "duong_dan": dd,
                "trang": {"type": "string", "description": "Trang cần đọc, mặc định '1-3'"}},
                "required": ["duong_dan"]},
            nhom=NHOM_DOC, ham=_doc_pdf, thu_vien=["pypdf"]),
    ]
