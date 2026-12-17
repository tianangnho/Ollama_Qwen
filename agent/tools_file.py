# -*- coding: utf-8 -*-
"""
Tool đọc/ghi file trong thư mục làm việc của Agent (T3). Xem DESIGN_AGENT.md mục 4.1.

Chỉ dùng thư viện chuẩn. Mọi đường dẫn đi qua safety.duong_dan_an_toan (chặn thoát ra ngoài ctx.goc).
Module xuất đúng một hàm: lay_tools().
"""
import codecs
import fnmatch
import json
import os

from agent import safety
from agent.kieu import NHOM_DOC, NHOM_GHI, Ctx, LoiTool, ToolDef, ok

# Thư mục không đi vào khi liệt kê đệ quy / tìm file (giống app.py)
BO_QUA_THU_MUC = {
    ".git", ".svn", ".hg", "node_modules", "__pycache__", ".venv", "venv", ".mypy_cache", ".pytest_cache",
    ".idea", ".vs", ".cache", ".tox", "site-packages",
}
# Đuôi file không phải chữ (không đọc như văn bản, bỏ qua khi tìm nội dung)
DUOI_NHI_PHAN = {
    ".exe", ".dll", ".obj", ".o", ".a", ".lib", ".so", ".pyc", ".pyd", ".png", ".jpg", ".jpeg", ".gif", ".bmp",
    ".ico", ".webp", ".pdf", ".zip", ".7z", ".rar", ".gz", ".tar", ".tgz", ".mp3", ".mp4", ".avi", ".mov", ".wav",
    ".xlsx", ".xls", ".docx", ".doc", ".pptx", ".ppt", ".bin", ".hex", ".elf", ".abs", ".db", ".sqlite", ".jar",
    ".class", ".woff", ".woff2", ".ttf", ".otf", ".eot", ".lnk", ".iso", ".msi", ".gguf", ".pdb", ".ilk", ".exp",
    ".ttc", ".xlsm", ".docm",
}
# File Office/PDF: chỉ cho model tool phù hợp
TOOL_DOC_RIENG = {".docx": "doc_docx", ".xlsx": "doc_xlsx", ".xlsm": "doc_xlsx", ".pdf": "doc_pdf"}

TOI_DA_BYTE_DOC = 4 * 1024 * 1024        # doc_file đọc tối đa 4 MB đầu file
TOI_DA_BYTE_TIM = 2 * 1024 * 1024        # tim_file bỏ qua file chữ lớn hơn 2 MB
TOI_DA_KY_TU_TRA = 6000                  # chuỗi trả cho model (mục 4)
TOI_DA_FILE_DUYET = 20000                # số file tối đa duyệt qua khi đi đệ quy
TOI_DA_KQ_TIM = 200


# ---------------------------------------------------------------------------
# Hàm phụ
# ---------------------------------------------------------------------------
def _duong_dan(ctx: Ctx, p, ghi=False, cho_goc=True):
    """Đường dẫn tương đối (so với ctx.goc) -> tuyệt đối an toàn. '.'/rỗng = chính thư mục làm việc."""
    if p is None:
        p = ""
    if not isinstance(p, str):
        raise LoiTool("Đường dẫn phải là chuỗi", ma="tham_so")
    p = p.strip().strip('"').strip()
    if p in ("", ".", "./", ".\\"):
        if not cho_goc:
            raise LoiTool("Thiếu đường dẫn file (tham số duong_dan)", ma="tham_so")
        return ctx.goc
    return safety.duong_dan_an_toan(ctx.goc, p, ghi=ghi)


def _tuong_doi(ctx: Ctx, p_tuyet_doi):
    rel = os.path.relpath(p_tuyet_doi, ctx.goc).replace(os.sep, "/")
    return "." if rel in ("", ".") else rel


def _kich_thuoc(n):
    n = float(n)
    for don_vi in ("B", "KB", "MB", "GB"):
        if n < 1024 or don_vi == "GB":
            return ("%d %s" % (n, don_vi)) if don_vi == "B" else ("%.1f %s" % (n, don_vi))
        n /= 1024.0
    return "%d B" % n


def _so_nguyen(gia_tri, mac_dinh, nho_nhat, lon_nhat):
    try:
        v = int(gia_tri) if gia_tri is not None and gia_tri != "" else mac_dinh
    except (TypeError, ValueError):
        v = mac_dinh
    return max(nho_nhat, min(lon_nhat, v))


def _bool(gia_tri, mac_dinh=False):
    if gia_tri is None:
        return mac_dinh
    if isinstance(gia_tri, str):
        return gia_tri.strip().lower() in ("true", "1", "yes", "co", "có", "on")
    return bool(gia_tri)


def _kiem_tra_dung(ctx: Ctx):
    if ctx.dung is not None and ctx.dung.is_set():
        raise LoiTool("Người dùng đã bấm Dừng")


def giai_ma(raw: bytes, het_file: bool = True):
    """Bytes -> (chuỗi, mã hóa). Nhận UTF-8 BOM, UTF-16 BOM, UTF-8, cp932, cuối cùng latin-1.
    het_file=False: raw là phần đầu file (bị cắt) -> cho phép ký tự cuối dở dang. Raise ValueError nếu là nhị phân."""
    if raw.startswith(codecs.BOM_UTF8):
        ma_hoa, du_lieu = "utf-8-sig", raw[3:]
        bo_giai_ma = "utf-8"
    elif raw.startswith(codecs.BOM_UTF16_LE):
        ma_hoa, du_lieu, bo_giai_ma = "utf-16-le", raw[2:], "utf-16-le"
    elif raw.startswith(codecs.BOM_UTF16_BE):
        ma_hoa, du_lieu, bo_giai_ma = "utf-16-be", raw[2:], "utf-16-be"
    else:
        if b"\x00" in raw[:8192]:
            raise ValueError("nhi_phan")
        du_lieu = raw
        for mh in ("utf-8", "cp932"):
            try:
                chu = codecs.getincrementaldecoder(mh)().decode(du_lieu, final=het_file)
                return chu, mh
            except UnicodeDecodeError:
                pass
        return du_lieu.decode("latin-1"), "latin-1"
    chu = codecs.getincrementaldecoder(bo_giai_ma)(errors="replace").decode(du_lieu, final=het_file)
    return chu, ma_hoa


def _di_cay(ctx: Ctx, goc_duyet):
    """Duyệt đệ quy, bỏ BO_QUA_THU_MUC và thư mục ẩn. Sinh (đường dẫn tuyệt đối, tên, là_thư_mục)."""
    dem = 0
    for thu_muc, cac_thu_muc, cac_file in os.walk(goc_duyet):
        _kiem_tra_dung(ctx)
        con = sorted(cac_thu_muc, key=str.lower)
        cac_thu_muc[:] = [d for d in con if d not in BO_QUA_THU_MUC and not d.startswith(".")]
        for d in con:
            yield os.path.join(thu_muc, d), d, True
        for ten in sorted(cac_file, key=str.lower):
            dem += 1
            if dem > TOI_DA_FILE_DUYET:
                return
            yield os.path.join(thu_muc, ten), ten, False


# ---------------------------------------------------------------------------
# Tool
# ---------------------------------------------------------------------------
def liet_ke_thu_muc(args, ctx: Ctx):
    thu_muc = _duong_dan(ctx, args.get("duong_dan", "."))
    if not os.path.exists(thu_muc):
        raise LoiTool("Không có thư mục: " + str(args.get("duong_dan")), ma="khong_tim_thay")
    if not os.path.isdir(thu_muc):
        raise LoiTool("Đây là file, không phải thư mục. Dùng doc_file để đọc.", ma="tham_so")
    de_quy = _bool(args.get("de_quy"), False)
    toi_da = _so_nguyen(args.get("toi_da"), 200, 1, 2000)

    dong, bi_cat = [], False
    if de_quy:
        nguon = _di_cay(ctx, thu_muc)
    else:
        try:
            ten_con = sorted(os.listdir(thu_muc), key=str.lower)
        except OSError as e:
            raise LoiTool("Không đọc được thư mục: %s" % e)
        ten_con = [t for t in ten_con if t != ".git"]
        nguon = ((os.path.join(thu_muc, t), t, os.path.isdir(os.path.join(thu_muc, t))) for t in ten_con)
    for p, ten, la_thu_muc in nguon:
        if len(dong) >= toi_da:
            bi_cat = True
            break
        ten_hien = os.path.relpath(p, thu_muc).replace(os.sep, "/") if de_quy else ten
        if la_thu_muc:
            ghi_chu = "thư mục"
            if de_quy and (ten in BO_QUA_THU_MUC or ten.startswith(".")):
                ghi_chu += " (không liệt kê bên trong)"
            dong.append("%s/ · %s" % (ten_hien, ghi_chu))
        else:
            try:
                kt = _kich_thuoc(os.path.getsize(p))
            except OSError:
                kt = "?"
            dong.append("%s · %s" % (ten_hien, kt))

    rel = _tuong_doi(ctx, thu_muc)
    if not dong:
        return ok("Thư mục %s trống." % rel)
    dau = "Thư mục %s (%d mục%s):" % (rel, len(dong), ", đệ quy" if de_quy else "")
    chu = dau + "\n" + "\n".join(dong)
    if bi_cat:
        chu += "\n[... còn nữa, chỉ hiện %d mục đầu; tăng toi_da hoặc liệt kê thư mục con ...]" % toi_da
    if len(chu) > TOI_DA_KY_TU_TRA:
        chu = chu[:TOI_DA_KY_TU_TRA] + "\n[... danh sách quá dài, đã cắt; giảm toi_da hoặc liệt kê thư mục con ...]"
    return ok(chu)


def doc_file(args, ctx: Ctx):
    p = _duong_dan(ctx, args.get("duong_dan"), cho_goc=False)
    rel = _tuong_doi(ctx, p)
    if not os.path.exists(p):
        raise LoiTool("Không có file: " + rel, ma="khong_tim_thay")
    if os.path.isdir(p):
        raise LoiTool("'%s' là thư mục, dùng liet_ke_thu_muc." % rel, ma="tham_so")
    duoi = os.path.splitext(p)[1].lower()
    if duoi in TOOL_DOC_RIENG:
        raise LoiTool("File %s không phải file chữ, dùng tool %s để đọc." % (rel, TOOL_DOC_RIENG[duoi]), ma="tham_so")
    if duoi in DUOI_NHI_PHAN:
        raise LoiTool("File %s là file nhị phân (%s), không đọc như văn bản được." % (rel, duoi), ma="tham_so")
    toi_da = _so_nguyen(args.get("toi_da_ky_tu"), TOI_DA_KY_TU_TRA, 100, TOI_DA_KY_TU_TRA)
    try:
        kt = os.path.getsize(p)
        with open(p, "rb") as f:
            raw = f.read(TOI_DA_BYTE_DOC)
    except OSError as e:
        raise LoiTool("Không đọc được file %s: %s" % (rel, e))
    cat_byte = kt > len(raw)
    try:
        chu, ma_hoa = giai_ma(raw, het_file=not cat_byte)
    except ValueError:
        raise LoiTool("File %s là file nhị phân, không phải file chữ." % rel, ma="tham_so")
    chu = chu.replace("\r\n", "\n")
    tong = len(chu)
    dau = "[%s · %s · %s · %d ký tự%s]\n" % (rel, ma_hoa, _kich_thuoc(kt), tong,
                                            " (chỉ đọc 4 MB đầu)" if cat_byte else "")
    if tong > toi_da:
        chu = chu[:toi_da] + "\n[... còn %d ký tự chưa hiện ...]" % (tong - toi_da)
    return ok(dau + chu, ma_hoa=ma_hoa)


def ghi_file(args, ctx: Ctx):
    p = _duong_dan(ctx, args.get("duong_dan"), ghi=True, cho_goc=False)
    rel = _tuong_doi(ctx, p)
    if os.path.isdir(p):
        raise LoiTool("'%s' là thư mục, không ghi đè được." % rel, ma="tham_so")
    noi_dung = args.get("noi_dung", "")
    if noi_dung is None:
        noi_dung = ""
    if isinstance(noi_dung, (dict, list)):
        noi_dung = json.dumps(noi_dung, ensure_ascii=False, indent=2)
    elif not isinstance(noi_dung, str):
        noi_dung = str(noi_dung)
    them_vao = _bool(args.get("them_vao"), False)
    duoi = os.path.splitext(p)[1].lower()
    if duoi in (".bat", ".cmd"):
        # Batch dùng xuống dòng CRLF (LF dễ làm lỗi goto/nhãn)
        noi_dung = noi_dung.replace("\r\n", "\n").replace("\n", "\r\n")

    da_co = os.path.isfile(p) and os.path.getsize(p) > 0
    if them_vao and da_co:
        with open(p, "rb") as f:
            dau_file = f.read(4)
        if dau_file.startswith(codecs.BOM_UTF16_LE):
            du_lieu = noi_dung.encode("utf-16-le")
        elif dau_file.startswith(codecs.BOM_UTF16_BE):
            du_lieu = noi_dung.encode("utf-16-be")
        else:
            du_lieu = noi_dung.encode("utf-8")
    elif duoi in (".ps1", ".psm1", ".csv"):
        # PowerShell 5.1 đọc UTF-8 không BOM thành ANSI; Excel mở CSV cần BOM -> ghi UTF-8 có BOM
        du_lieu = codecs.BOM_UTF8 + noi_dung.encode("utf-8")
    else:
        du_lieu = noi_dung.encode("utf-8")

    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        if them_vao:
            with open(p, "ab") as f:
                f.write(du_lieu)
        else:
            tam = p + ".tam_ghi"
            with open(tam, "wb") as f:
                f.write(du_lieu)
            os.replace(tam, p)
    except OSError as e:
        raise LoiTool("Không ghi được file %s: %s" % (rel, e))
    hanh_dong = "ghi thêm" if them_vao else "ghi"
    return ok("Đã %s %d byte vào %s" % (hanh_dong, len(du_lieu), rel), files=[rel])


def _khop_mau(mau, rel, ten):
    if "/" in mau:
        if fnmatch.fnmatch(rel.lower(), mau):
            return True
        return mau.startswith("**/") and fnmatch.fnmatch(rel.lower(), mau[3:])
    return fnmatch.fnmatch(ten.lower(), mau)


def tim_file(args, ctx: Ctx):
    mau = args.get("mau")
    if not isinstance(mau, str) or not mau.strip():
        raise LoiTool("Thiếu mẫu tên file (mau), ví dụ '*.xlsx'", ma="tham_so")
    mau = mau.strip().replace("\\", "/").lower()
    while mau.startswith("./"):
        mau = mau[2:]
    if not mau:
        mau = "*"
    tu_khoa = args.get("noi_dung")
    tu_khoa = tu_khoa.strip() if isinstance(tu_khoa, str) else ""
    tu_khoa_thuong = tu_khoa.lower()

    dong, so_file, bi_cat = [], 0, False
    for p, ten, la_thu_muc in _di_cay(ctx, ctx.goc):
        if la_thu_muc:
            continue
        rel = _tuong_doi(ctx, p)
        if not _khop_mau(mau, rel, ten):
            continue
        try:
            kt = os.path.getsize(p)
        except OSError:
            continue
        dong_khop = []
        if tu_khoa:
            if os.path.splitext(ten)[1].lower() in DUOI_NHI_PHAN or kt > TOI_DA_BYTE_TIM:
                continue
            try:
                with open(p, "rb") as f:
                    chu, _ = giai_ma(f.read())
            except (OSError, ValueError):
                continue
            if tu_khoa_thuong not in chu.lower():
                continue
            for so, d in enumerate(chu.splitlines(), 1):
                if tu_khoa_thuong in d.lower():
                    d = d.strip()
                    dong_khop.append("    %d: %s" % (so, d[:200] + ("…" if len(d) > 200 else "")))
                    if len(dong_khop) >= 3:
                        break
        so_file += 1
        if so_file > TOI_DA_KQ_TIM:
            bi_cat = True
            break
        dong.append("%s · %s" % (rel, _kich_thuoc(kt)))
        dong.extend(dong_khop)

    mo_ta = "'%s'" % args.get("mau").strip() + (" có chứa '%s'" % tu_khoa if tu_khoa else "")
    if not dong:
        return ok("Không tìm thấy file nào khớp %s." % mo_ta)
    chu = "Tìm thấy %s%d file khớp %s:\n" % ("hơn " if bi_cat else "", min(so_file, TOI_DA_KQ_TIM), mo_ta)
    chu += "\n".join(dong)
    if bi_cat:
        chu += "\n[... còn nữa, chỉ hiện %d file đầu; thu hẹp mẫu tìm ...]" % TOI_DA_KQ_TIM
    if len(chu) > TOI_DA_KY_TU_TRA:
        chu = chu[:TOI_DA_KY_TU_TRA] + "\n[... kết quả quá dài, đã cắt; thu hẹp mẫu tìm ...]"
    return ok(chu)


# ---------------------------------------------------------------------------
def lay_tools():
    return [
        ToolDef(
            ten="liet_ke_thu_muc",
            mo_ta="Liệt kê file và thư mục con (tên · kích thước) trong thư mục làm việc. "
                  "Dùng để xem có những file nào trước khi đọc/sửa.",
            tham_so={"type": "object", "properties": {
                "duong_dan": {"type": "string", "description": "Thư mục tương đối so với thư mục làm việc, mặc định '.'"},
                "de_quy": {"type": "boolean", "description": "true = liệt kê cả thư mục con, mặc định false"},
                "toi_da": {"type": "integer", "description": "Số mục tối đa, mặc định 200"},
            }, "required": []},
            nhom=NHOM_DOC, ham=liet_ke_thu_muc),
        ToolDef(
            ten="doc_file",
            mo_ta="Đọc nội dung một file chữ (txt, csv, py, json, log...) trong thư mục làm việc, "
                  "tự nhận mã hóa. File Word/Excel/PDF thì dùng doc_docx/doc_xlsx/doc_pdf.",
            tham_so={"type": "object", "properties": {
                "duong_dan": {"type": "string", "description": "Đường dẫn file tương đối, ví dụ 'ghi_chu.txt'"},
                "toi_da_ky_tu": {"type": "integer", "description": "Số ký tự tối đa trả về, mặc định 6000"},
            }, "required": ["duong_dan"]},
            nhom=NHOM_DOC, ham=doc_file),
        ToolDef(
            ten="ghi_file",
            mo_ta="Ghi (tạo mới hoặc ghi đè) một file chữ UTF-8 trong thư mục làm việc, ví dụ .txt, .csv, .py, .ps1, .md. "
                  "Đặt them_vao=true để nối thêm vào cuối file.",
            tham_so={"type": "object", "properties": {
                "duong_dan": {"type": "string", "description": "Đường dẫn file tương đối, ví dụ 'ket_qua.txt'"},
                "noi_dung": {"type": "string", "description": "Toàn bộ nội dung chữ cần ghi"},
                "them_vao": {"type": "boolean", "description": "true = nối vào cuối file, mặc định false (ghi đè)"},
            }, "required": ["duong_dan", "noi_dung"]},
            nhom=NHOM_GHI, ham=ghi_file),
        ToolDef(
            ten="tim_file",
            mo_ta="Tìm file trong thư mục làm việc (kể cả thư mục con) theo mẫu tên, ví dụ '*.xlsx'; "
                  "có thể lọc thêm theo từ khóa nằm trong nội dung file chữ.",
            tham_so={"type": "object", "properties": {
                "mau": {"type": "string", "description": "Mẫu tên file kiểu glob, ví dụ '*.xlsx', 'bao_cao*', 'src/*.py'"},
                "noi_dung": {"type": "string", "description": "Từ khóa cần có trong nội dung file (không phân biệt hoa thường)"},
            }, "required": ["mau"]},
            nhom=NHOM_DOC, ham=tim_file),
    ]
