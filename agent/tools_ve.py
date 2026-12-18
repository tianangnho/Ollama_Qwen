# -*- coding: utf-8 -*-
"""
Tool vẽ hình cho Agent: ve_bieu_do (matplotlib), ve_so_do và ve_hinh (Pillow). Ảnh ra .png (hoặc .jpg).

- Thư viện ngoài import LƯỜI trong hàm tool (thiếu -> loi(..., ma="thieu_thu_vien"), cài ở 📚 Thư viện).
- matplotlib dùng Figure + FigureCanvasAgg (không dùng pyplot): chạy được trong luồng nền, không mở cửa sổ.
- Chữ tiếng Việt: font Arial / Segoe UI / Tahoma của Windows; không có thì dùng font mặc định.
- Model nhỏ hay gửi tham số lệch: số dạng chuỗi, tên khóa tiếng Anh, thiếu tên file... đều được chấp nhận.
- Không có tác dụng phụ khi import module này.
"""
import os
import time

from .kieu import NHOM_GHI, LoiTool, ToolDef, ok
from .tools_office import _an_toan, _bao_loi, _chu, _lay, _luu_an_toan, _nap, _thu_muc_font, _tuong_doi

KICH_THUOC_TOI_DA = 4000
DUOI_ANH = (".png", ".jpg", ".jpeg")
BANG_MAU = ["#1e6fd0", "#e8710a", "#2e7d32", "#c62828", "#7b1fa2", "#00838f", "#f9a825", "#6d4c41", "#546e7a"]
TEN_MAU = {  # tên màu tiếng Việt (bỏ dấu, viết liền) -> mã màu
    "do": "#d32f2f", "xanh": "#1e6fd0", "xanhduong": "#1e6fd0", "xanhla": "#2e7d32", "xanhlacay": "#2e7d32",
    "vang": "#fbc02d", "cam": "#ef6c00", "tim": "#7b1fa2", "hong": "#e91e63", "den": "#000000",
    "trang": "#ffffff", "xam": "#9e9e9e", "nau": "#6d4c41", "xanhngoc": "#00897b", "xanhnhat": "#90caf9",
}
FONT_THUONG = ("arial.ttf", "segoeui.ttf", "tahoma.ttf")
FONT_DAM = ("arialbd.ttf", "segoeuib.ttf", "tahomabd.ttf")


# ======================================================================
# Tiện ích
# ======================================================================

def _so(v, mac_dinh=0.0):
    try:
        if isinstance(v, str):
            v = v.strip().replace(",", ".").rstrip("%")
        x = float(v)
        return x if x == x else mac_dinh  # bỏ NaN
    except (TypeError, ValueError):
        return mac_dinh


def _so_nguyen(v, mac_dinh, nho=1, lon=KICH_THUOC_TOI_DA):
    return int(max(nho, min(lon, _so(v, mac_dinh))))


def _bool(v, mac_dinh=False):
    if isinstance(v, bool):
        return v
    if isinstance(v, str):
        return v.strip().lower() in ("1", "true", "co", "có", "yes", "bat", "bật")
    return mac_dinh if v is None else bool(v)


def _bo_dau(s: str) -> str:
    import unicodedata
    s = unicodedata.normalize("NFD", s).replace("đ", "d").replace("Đ", "D")
    return "".join(c for c in s if unicodedata.category(c) != "Mn")


def _mau(v, mac_dinh):
    """Màu: '#rrggbb', tên CSS (red, blue...) hoặc tên tiếng Việt ('đỏ', 'xanh lá'). Sai thì dùng mặc định."""
    if v is None or v == "":
        return mac_dinh
    if isinstance(v, (list, tuple)) and len(v) >= 3:
        try:
            return "#%02x%02x%02x" % tuple(int(max(0, min(255, _so(x)))) for x in v[:3])
        except (TypeError, ValueError):
            return mac_dinh
    s = str(v).strip()
    khoa = _bo_dau(s).lower().replace(" ", "").replace("_", "")
    if khoa in TEN_MAU:
        return TEN_MAU[khoa]
    try:
        from PIL import ImageColor
        ImageColor.getrgb(s)
        return s
    except Exception:
        return mac_dinh


def _duong_dan_anh(args, ctx, canh_bao, ten_mac_dinh):
    """Đường dẫn ảnh an toàn trong thư mục làm việc; thiếu thì đặt theo tiêu đề + giờ; đuôi lạ thì đổi .png."""
    import re
    p = _lay(args, "duong_dan", "ten_file", "file", "path", "filename")
    if not (isinstance(p, str) and p.strip()):
        goc = re.sub(r"[^A-Za-z0-9]+", "_", _bo_dau(_chu(_lay(args, "tieu_de", "title")))).strip("_").lower()[:40]
        p = "%s_%s.png" % (goc or ten_mac_dinh, time.strftime("%H%M%S"))
        canh_bao.append("Thiếu 'duong_dan' nên tự đặt tên file là %s." % p)
    p = p.strip()
    goc, ext = os.path.splitext(p)
    if ext.lower() not in DUOI_ANH:
        if ext:
            canh_bao.append("Đã đổi đuôi '%s' thành '.png'." % ext)
        p = (goc if ext else p) + ".png"
    return _an_toan(ctx, p, ghi=True)


def _font(co: int, dam=False):
    from PIL import ImageFont
    fd = _thu_muc_font()
    for ten in (FONT_DAM if dam else ()) + FONT_THUONG:
        f = os.path.join(fd, ten)
        if os.path.isfile(f):
            try:
                return ImageFont.truetype(f, co)
            except OSError:
                continue
    try:
        return ImageFont.load_default(co)       # Pillow >= 10.1
    except TypeError:
        return ImageFont.load_default()


def _xuong_dong(chu: str, font, rong_toi_da: float) -> list:
    """Chia chữ thành các dòng vừa rong_toi_da (pixel), giữ xuống dòng có sẵn."""
    ra = []
    for doan in str(chu).split("\n"):
        dong = ""
        for tu in doan.split(" "):
            thu = (dong + " " + tu) if dong else tu
            if font.getlength(thu) <= rong_toi_da or not dong:
                dong = thu
            else:
                ra.append(dong)
                dong = tu
        ra.append(dong)
    return ra or [""]


def _cao_dong(font) -> int:
    _, tren, _, duoi = font.getbbox("ĐÁÝgjẬ")
    return int((duoi - tren) * 1.3) + 1


def _viet_giua(ve, hop, chu, font, mau):
    """Viết nhiều dòng chữ căn giữa trong hộp (x0, y0, x1, y1)."""
    x0, y0, x1, y1 = hop
    dong = _xuong_dong(chu, font, max(10, (x1 - x0) - 8))
    h = _cao_dong(font)
    y = (y0 + y1) / 2 - h * len(dong) / 2
    for d in dong:
        ve.text(((x0 + x1) / 2, y + h / 2), d, font=font, fill=mau, anchor="mm")
        y += h


def _mui_ten(ve, a, b, mau, do_day=3, co_dau=14):
    import math
    (x0, y0), (x1, y1) = a, b
    goc = math.atan2(y1 - y0, x1 - x0)
    # thân dừng trước đầu mũi tên để đầu nhọn gọn
    xt, yt = x1 - co_dau * 0.8 * math.cos(goc), y1 - co_dau * 0.8 * math.sin(goc)
    ve.line([(x0, y0), (xt, yt)], fill=mau, width=do_day)
    trai = (x1 - co_dau * math.cos(goc - 0.45), y1 - co_dau * math.sin(goc - 0.45))
    phai = (x1 - co_dau * math.cos(goc + 0.45), y1 - co_dau * math.sin(goc + 0.45))
    ve.polygon([(x1, y1), trai, phai], fill=mau)


def _ket_qua(ctx, dich, ghi_de, mo_ta, canh_bao):
    rel = _tuong_doi(ctx, dich)
    kq = "Đã vẽ %s (%s)%s. Ảnh đã hiện cho người dùng, không cần mô tả lại từng chi tiết." % (
        rel, mo_ta, ", ghi đè file cũ" if ghi_de else "")
    if canh_bao:
        kq += "\nLưu ý: " + " ".join(canh_bao)
    return ok(kq, [rel])


def _luu_pil(anh, dich):
    jpg = os.path.splitext(dich)[1].lower() in (".jpg", ".jpeg")
    return _luu_an_toan(dich, lambda p: (anh.convert("RGB") if jpg else anh).save(p, "JPEG" if jpg else "PNG"))


# ======================================================================
# ve_bieu_do (matplotlib)
# ======================================================================

LOAI_BIEU_DO = ["cot", "cot_chong", "cot_ngang", "duong", "mien", "tron", "phan_tan"]
_LOAI_THAY = {"bar": "cot", "column": "cot", "stacked": "cot_chong", "barh": "cot_ngang", "line": "duong",
              "area": "mien", "pie": "tron", "scatter": "phan_tan", "cot_doc": "cot", "duong_ke": "duong"}


def _chuan_hoa_chuoi(args, canh_bao):
    """-> [(tên, [số...])]. Nhận list dict {ten, gia_tri}, dict {tên: [số]}, hoặc 'gia_tri' một chuỗi số."""
    raw = _lay(args, "chuoi", "series", "du_lieu", "data", "datasets")
    if raw is None:
        raw = _lay(args, "gia_tri", "values", "so_lieu")
    if isinstance(raw, dict):
        raw = [{"ten": k, "gia_tri": v} for k, v in raw.items()]
    if isinstance(raw, list) and raw and not isinstance(raw[0], (dict, list)):
        raw = [{"ten": "", "gia_tri": raw}]
    if isinstance(raw, list) and raw and isinstance(raw[0], list):
        raw = [{"ten": "Chuỗi %d" % (i + 1), "gia_tri": v} for i, v in enumerate(raw)]
    if not isinstance(raw, list) or not raw:
        raise LoiTool("Thiếu số liệu: 'chuoi' = [{\"ten\": \"Doanh thu\", \"gia_tri\": [10, 20, 30]}] "
                      "và 'nhan' = [\"T1\", \"T2\", \"T3\"].", ma="tham_so")
    ra = []
    for i, c in enumerate(raw):
        if not isinstance(c, dict):
            continue
        gt = _lay(c, "gia_tri", "values", "data", "so_lieu", "y")
        if not isinstance(gt, list):
            canh_bao.append("Chuỗi %d không có 'gia_tri' dạng list, đã bỏ qua." % (i + 1))
            continue
        ten = _chu(_lay(c, "ten", "name", "label", mac_dinh=""))
        if not ten and len(raw) > 1:
            ten = "Chuỗi %d" % (i + 1)   # nhiều chuỗi thì cần tên cho chú thích
        ra.append((ten, [_so(x) for x in gt]))
    if not ra:
        raise LoiTool("Không có chuỗi số liệu hợp lệ trong 'chuoi'.", ma="tham_so")
    return ra


@_bao_loi
def _ve_bieu_do(args, ctx):
    matplotlib = _nap("matplotlib", "matplotlib")
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    canh_bao = []
    loai = _bo_dau(_chu(_lay(args, "loai", "kieu", "type", mac_dinh="cot"))).lower().strip().replace(" ", "_")
    loai = _LOAI_THAY.get(loai, loai)
    if loai not in LOAI_BIEU_DO:
        canh_bao.append("Loại '%s' không có, đã vẽ biểu đồ cột." % loai)
        loai = "cot"
    chuoi = _chuan_hoa_chuoi(args, canh_bao)
    n = max(len(v) for _, v in chuoi)
    nhan = _lay(args, "nhan", "labels", "truc_x_nhan", "categories", "x")
    nhan = [_chu(x) for x in nhan] if isinstance(nhan, list) and nhan else [str(i + 1) for i in range(n)]
    if len(nhan) < n:
        nhan += [str(i + 1) for i in range(len(nhan), n)]
    nhan = nhan[:n]
    chuoi = [(t, (v + [0.0] * n)[:n]) for t, v in chuoi]
    tieu_de = _chu(_lay(args, "tieu_de", "title", mac_dinh=""))
    truc_x = _chu(_lay(args, "truc_x", "xlabel", "ten_truc_x", mac_dinh=""))
    truc_y = _chu(_lay(args, "truc_y", "ylabel", "ten_truc_y", mac_dinh=""))
    hien_so = _bool(_lay(args, "hien_so", "show_values", "hien_gia_tri"), True)
    rong = _so_nguyen(_lay(args, "rong", "width"), 1000, 300)
    cao = _so_nguyen(_lay(args, "cao", "height"), 600, 200)
    mau_gui = _lay(args, "mau", "colors")
    mau = [_mau(m, BANG_MAU[i % len(BANG_MAU)]) for i, m in enumerate(mau_gui)] if isinstance(mau_gui, list) else []
    mau += BANG_MAU[len(mau):]   # thiếu màu thì lấy tiếp từ bảng màu mặc định
    dich = _duong_dan_anh(args, ctx, canh_bao, "bieu_do")

    rc = {"font.family": ["Arial", "Segoe UI", "Tahoma", "DejaVu Sans"], "font.size": 12,
          "axes.spines.top": False, "axes.spines.right": False}
    with matplotlib.rc_context(rc):
        fig = Figure(figsize=(rong / 100, cao / 100), dpi=100)
        FigureCanvasAgg(fig)
        ax = fig.add_subplot(111)
        x = list(range(n))
        if loai == "tron":
            ten, gt = chuoi[0]
            if len(chuoi) > 1:
                canh_bao.append("Biểu đồ tròn chỉ vẽ chuỗi đầu tiên ('%s')." % ten)
            gt = [max(0.0, v) for v in gt]
            if not sum(gt):
                raise LoiTool("Biểu đồ tròn cần ít nhất một giá trị dương.", ma="tham_so")
            ax.pie(gt, labels=nhan, colors=[mau[i % len(mau)] for i in range(n)], startangle=90, counterclock=False,
                   autopct="%1.1f%%" if hien_so else None, wedgeprops={"linewidth": 1, "edgecolor": "white"})
            ax.axis("equal")
        elif loai in ("cot", "cot_ngang"):
            so = len(chuoi)
            rong_cot = 0.8 / so
            for i, (ten, gt) in enumerate(chuoi):
                vt = [k - 0.4 + rong_cot * (i + 0.5) for k in x]
                ham = ax.barh if loai == "cot_ngang" else ax.bar
                cot = ham(vt, gt, rong_cot * 0.95, label=ten or None, color=mau[i % len(mau)])
                if hien_so:
                    ax.bar_label(cot, fmt="%g", padding=2, fontsize=10)
            (ax.set_yticks if loai == "cot_ngang" else ax.set_xticks)(x)
            (ax.set_yticklabels if loai == "cot_ngang" else ax.set_xticklabels)(nhan)
            if loai == "cot_ngang":
                ax.invert_yaxis()
        elif loai == "cot_chong":
            day = [0.0] * n
            for i, (ten, gt) in enumerate(chuoi):
                cot = ax.bar(x, gt, 0.6, bottom=day, label=ten or None, color=mau[i % len(mau)])
                if hien_so:
                    ax.bar_label(cot, fmt="%g", label_type="center", fontsize=9, color="white")
                day = [a + b for a, b in zip(day, gt)]
            ax.set_xticks(x)
            ax.set_xticklabels(nhan)
        elif loai == "phan_tan":
            try:
                xs = [float(str(v).replace(",", ".")) for v in nhan]
            except ValueError:
                xs = x
                ax.set_xticks(x)
                ax.set_xticklabels(nhan)
            for i, (ten, gt) in enumerate(chuoi):
                ax.scatter(xs, gt, s=50, label=ten or None, color=mau[i % len(mau)])
        else:  # duong, mien
            for i, (ten, gt) in enumerate(chuoi):
                m = mau[i % len(mau)]
                ax.plot(x, gt, marker="o", linewidth=2.2, label=ten or None, color=m)
                if loai == "mien":
                    ax.fill_between(x, gt, alpha=0.18, color=m)
                if hien_so and n <= 24:
                    for xi, yi in zip(x, gt):
                        ax.annotate("%g" % yi, (xi, yi), textcoords="offset points", xytext=(0, 7),
                                    ha="center", fontsize=9)
            ax.set_xticks(x)
            ax.set_xticklabels(nhan)
        if loai != "tron":
            ax.grid(axis="x" if loai == "cot_ngang" else "y", alpha=0.3)
            ax.set_axisbelow(True)
            if truc_x:
                ax.set_xlabel(truc_x)
            if truc_y:
                ax.set_ylabel(truc_y)
            if n > 8 and loai != "cot_ngang" and max(len(s) for s in nhan) > 4:
                for t in ax.get_xticklabels():
                    t.set_rotation(30)
                    t.set_ha("right")
        if len(chuoi) > 1 and loai != "tron":
            ax.legend(frameon=False)
        if tieu_de:
            ax.set_title(tieu_de, fontsize=15, fontweight="bold", pad=14)
        fig.tight_layout()
        dinh_dang = "jpg" if dich.lower().endswith((".jpg", ".jpeg")) else "png"
        ghi_de = _luu_an_toan(dich, lambda p: fig.savefig(p, format=dinh_dang, facecolor="white"))
    ten_loai = {"cot": "cột", "cot_chong": "cột chồng", "cot_ngang": "cột ngang", "duong": "đường",
                "mien": "miền", "tron": "tròn", "phan_tan": "phân tán"}[loai]
    return _ket_qua(ctx, dich, ghi_de, "biểu đồ %s, %d chuỗi × %d nhãn, %dx%d" % (ten_loai, len(chuoi), n, rong, cao),
                    canh_bao)


# ======================================================================
# ve_so_do (Pillow): sơ đồ các bước nối bằng mũi tên, tự dàn trang
# ======================================================================

KIEU_BUOC = {  # loại -> (viền, nền)
    "bat_dau": ("#2e7d32", "#e8f5e9"), "buoc": ("#1e6fd0", "#e3f0fd"),
    "quyet_dinh": ("#d35400", "#fdebd8"), "ket_thuc": ("#c62828", "#fdecec"),
}
_KIEU_THAY = {"start": "bat_dau", "begin": "bat_dau", "end": "ket_thuc", "stop": "ket_thuc", "step": "buoc",
              "process": "buoc", "decision": "quyet_dinh", "if": "quyet_dinh", "hoi": "quyet_dinh"}


def _chuan_hoa_buoc(args):
    raw = _lay(args, "cac_buoc", "buoc", "steps", "nodes", "noi_dung")
    if isinstance(raw, str):
        raw = [x.strip(" -•\t") for x in raw.replace("→", "\n").replace("->", "\n").split("\n") if x.strip(" -•\t")]
    if not isinstance(raw, list) or not raw:
        raise LoiTool("Thiếu 'cac_buoc': list các bước, vd [\"Bắt đầu\", \"Nhập số liệu\", \"Kết thúc\"] "
                      "hoặc [{\"chu\": \"Đủ tiền?\", \"loai\": \"quyet_dinh\", \"nhan\": \"Có\"}].", ma="tham_so")
    ra = []
    for i, b in enumerate(raw[:40]):
        if isinstance(b, dict):
            chu = _chu(_lay(b, "chu", "text", "ten", "label", "noi_dung", mac_dinh=""))
            loai = _bo_dau(_chu(_lay(b, "loai", "type", "kieu", mac_dinh=""))).lower().replace(" ", "_")
            nhan = _chu(_lay(b, "nhan", "nhan_mui_ten", "arrow_label", mac_dinh=""))
            mau = _lay(b, "mau", "color")
        else:
            chu, loai, nhan, mau = _chu(b), "", "", None
        loai = _KIEU_THAY.get(loai, loai)
        if loai not in KIEU_BUOC:  # không ghi loại: đoán theo vị trí và dấu '?'
            if chu.endswith("?"):
                loai = "quyet_dinh"
            elif len(raw) > 2 and i == 0:
                loai = "bat_dau"
            elif len(raw) > 2 and i == len(raw) - 1:
                loai = "ket_thuc"
            else:
                loai = "buoc"
        ra.append({"chu": chu, "loai": loai, "nhan": nhan, "mau": mau})
    return ra


@_bao_loi
def _ve_so_do(args, ctx):
    _nap("PIL", "pillow")
    from PIL import Image, ImageDraw

    canh_bao = []
    buoc = _chuan_hoa_buoc(args)
    ngang = _bo_dau(_chu(_lay(args, "huong", "direction", mac_dinh="doc"))).lower() in ("ngang", "horizontal", "lr")
    tieu_de = _chu(_lay(args, "tieu_de", "title", mac_dinh=""))
    nen = _mau(_lay(args, "nen", "background"), "#ffffff")
    dich = _duong_dan_anh(args, ctx, canh_bao, "so_do")

    f_chu, f_tieu_de, f_nhan = _font(20), _font(28, dam=True), _font(16)
    le, khoang, dem = 40, (90 if ngang else 70), 18
    rong_hop = 240 if ngang else 340
    dong_h = _cao_dong(f_chu)
    for b in buoc:  # kích thước từng hộp theo số dòng chữ
        rong_chu = rong_hop * (0.62 if b["loai"] == "quyet_dinh" else 1.0) - 2 * dem
        so_dong = len(_xuong_dong(b["chu"], f_chu, rong_chu))
        b["w"] = rong_hop
        b["h"] = max(64, so_dong * dong_h + 2 * dem)
        if b["loai"] == "quyet_dinh":
            b["h"] = int(b["h"] * 1.7)
    tieu_de_h = (_cao_dong(f_tieu_de) + 24) if tieu_de else 0
    if ngang:
        W = le * 2 + sum(b["w"] for b in buoc) + khoang * (len(buoc) - 1)
        H = le * 2 + tieu_de_h + max(b["h"] for b in buoc)
    else:
        W = le * 2 + rong_hop
        H = le * 2 + tieu_de_h + sum(b["h"] for b in buoc) + khoang * (len(buoc) - 1)
    if tieu_de:
        W = max(W, int(f_tieu_de.getlength(tieu_de)) + 2 * le)
    if W > KICH_THUOC_TOI_DA or H > KICH_THUOC_TOI_DA:
        raise LoiTool("Sơ đồ quá lớn (%dx%d). Bớt số bước hoặc đổi 'huong'." % (W, H), ma="tham_so")

    anh = Image.new("RGB", (W, H), nen)
    ve = ImageDraw.Draw(anh)
    if tieu_de:
        ve.text((W / 2, le + _cao_dong(f_tieu_de) / 2), tieu_de, font=f_tieu_de, fill="#1d1b26", anchor="mm")
    # vị trí từng hộp
    if ngang:
        tam_y = le + tieu_de_h + max(b["h"] for b in buoc) / 2
        x = le
        for b in buoc:
            b["hop"] = (x, tam_y - b["h"] / 2, x + b["w"], tam_y + b["h"] / 2)
            x += b["w"] + khoang
    else:
        y = le + tieu_de_h
        for b in buoc:
            x0 = (W - b["w"]) / 2
            b["hop"] = (x0, y, x0 + b["w"], y + b["h"])
            y += b["h"] + khoang
    # mũi tên (vẽ trước để hộp đè lên đầu đuôi)
    for a, b in zip(buoc, buoc[1:]):
        ax0, ay0, ax1, ay1 = a["hop"]
        bx0, by0, bx1, by1 = b["hop"]
        if ngang:
            p, q = (ax1, (ay0 + ay1) / 2), (bx0 - 2, (by0 + by1) / 2)
        else:
            p, q = ((ax0 + ax1) / 2, ay1), ((bx0 + bx1) / 2, by0 - 2)
        _mui_ten(ve, p, q, "#5f5c70", 3, 14)
        if a["nhan"]:
            vt = ((p[0] + q[0]) / 2, p[1] - 14) if ngang else (p[0] + 12, (p[1] + q[1]) / 2)
            ve.text(vt, a["nhan"], font=f_nhan, fill="#5f5c70", anchor="mm" if ngang else "lm")
    # hộp
    for b in buoc:
        vien, nen_hop = KIEU_BUOC[b["loai"]]
        if b["mau"]:
            vien = _mau(b["mau"], vien)
        x0, y0, x1, y1 = b["hop"]
        if b["loai"] == "quyet_dinh":
            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
            ve.polygon([(cx, y0), (x1, cy), (cx, y1), (x0, cy)], fill=nen_hop, outline=vien, width=3)
            vung = (cx - (x1 - x0) * 0.31, y0, cx + (x1 - x0) * 0.31, y1)
        else:
            r = (y1 - y0) / 2 if b["loai"] in ("bat_dau", "ket_thuc") else 14
            ve.rounded_rectangle(b["hop"], radius=r, fill=nen_hop, outline=vien, width=3)
            vung = (x0 + dem, y0, x1 - dem, y1)
        _viet_giua(ve, vung, b["chu"], f_chu, "#1d1b26")

    ghi_de = _luu_pil(anh, dich)
    return _ket_qua(ctx, dich, ghi_de, "sơ đồ %d bước, %s, %dx%d" % (len(buoc), "ngang" if ngang else "dọc", W, H),
                    canh_bao)


# ======================================================================
# ve_hinh (Pillow): vẽ tự do theo danh sách hình
# ======================================================================

LOAI_HINH = ["chu_nhat", "tron", "elip", "duong", "mui_ten", "da_giac", "chu", "anh"]
_HINH_THAY = {"rect": "chu_nhat", "rectangle": "chu_nhat", "hinh_chu_nhat": "chu_nhat", "vuong": "chu_nhat",
              "circle": "tron", "hinh_tron": "tron", "ellipse": "elip", "line": "duong", "duong_thang": "duong",
              "arrow": "mui_ten", "polygon": "da_giac", "tam_giac": "da_giac", "text": "chu", "van_ban": "chu",
              "image": "anh", "hinh_anh": "anh"}


def _diem(v):
    """[[x,y],...] hoặc [x1,y1,x2,y2,...] -> [(x,y),...]."""
    if not isinstance(v, list):
        return []
    if v and not isinstance(v[0], (list, tuple, dict)):
        v = [v[i:i + 2] for i in range(0, len(v) - 1, 2)]
    ra = []
    for p in v:
        if isinstance(p, dict):
            ra.append((_so(p.get("x")), _so(p.get("y"))))
        elif isinstance(p, (list, tuple)) and len(p) >= 2:
            ra.append((_so(p[0]), _so(p[1])))
    return ra


def _ve_mot_hinh(anh, ve, h, ctx, canh_bao, i):
    loai = _bo_dau(_chu(_lay(h, "loai", "type", "kieu", "shape", mac_dinh=""))).lower().replace(" ", "_")
    loai = _HINH_THAY.get(loai, loai)
    mau = _mau(_lay(h, "mau", "fill", "color", "mau_nen"), None)
    vien = _mau(_lay(h, "vien", "outline", "mau_vien", "stroke"), None)
    do_day = _so_nguyen(_lay(h, "do_day", "width_line", "stroke_width", "net"), 3, 1, 50)
    x, y = _so(_lay(h, "x", "left")), _so(_lay(h, "y", "top"))
    chu = _chu(_lay(h, "chu", "text", "noi_dung", mac_dinh=""))
    co = _so_nguyen(_lay(h, "co_chu", "font_size", "size", "co"), 22, 6, 300)
    mau_chu = _mau(_lay(h, "mau_chu", "text_color"), "#1d1b26")
    if loai in ("chu_nhat", "tron", "elip"):
        if loai == "tron" and _lay(h, "ban_kinh", "r", "radius") is not None:
            r = _so(_lay(h, "ban_kinh", "r", "radius"))
            hop = (x - r, y - r, x + r, y + r)        # tròn: x, y là tâm
        else:
            w, hh = _so(_lay(h, "rong", "w", "width"), 100), _so(_lay(h, "cao", "h", "height"), 100)
            hop = (x, y, x + max(1, w), y + max(1, hh))
        if mau is None and vien is None:
            vien = "#1d1b26"
        if loai == "chu_nhat":
            bo = _so(_lay(h, "bo_goc", "radius_corner", "bo_tron"), 0)
            ve.rounded_rectangle(hop, radius=bo, fill=mau, outline=vien, width=do_day) if bo > 0 else \
                ve.rectangle(hop, fill=mau, outline=vien, width=do_day)
        else:
            ve.ellipse(hop, fill=mau, outline=vien, width=do_day)
        if chu:
            _viet_giua(ve, hop, chu, _font(co, _bool(_lay(h, "dam", "bold"))), mau_chu)
    elif loai in ("duong", "mui_ten"):
        ds = _diem(_lay(h, "diem", "points"))
        if not ds:
            tu, den = _diem([_lay(h, "tu", "from", mac_dinh=[x, y])]), _diem([_lay(h, "den", "to", mac_dinh=[x, y])])
            ds = tu + den
        if len(ds) < 2:
            canh_bao.append("Hình %d (%s) cần ít nhất 2 điểm, đã bỏ qua." % (i, loai))
            return False
        m = mau or vien or "#1d1b26"
        if loai == "mui_ten":
            if len(ds) > 2:
                ve.line(ds[:-1], fill=m, width=do_day)
            _mui_ten(ve, ds[-2], ds[-1], m, do_day, max(12, do_day * 4))
        else:
            ve.line(ds, fill=m, width=do_day, joint="curve")
        if chu:
            (ax, ay), (bx, by) = ds[0], ds[-1]
            ve.text(((ax + bx) / 2, (ay + by) / 2 - co), chu, font=_font(co), fill=mau_chu, anchor="mm")
    elif loai == "da_giac":
        ds = _diem(_lay(h, "diem", "points"))
        if len(ds) < 3:
            canh_bao.append("Hình %d (đa giác) cần ít nhất 3 điểm, đã bỏ qua." % i)
            return False
        ve.polygon(ds, fill=mau, outline=vien or ("#1d1b26" if mau is None else None), width=do_day)
        if chu:
            xs, ys = [p[0] for p in ds], [p[1] for p in ds]
            _viet_giua(ve, (min(xs), min(ys), max(xs), max(ys)), chu, _font(co), mau_chu)
    elif loai == "chu":
        if not chu:
            return False
        can = {"trai": "la", "left": "la", "giua": "ma", "center": "ma", "phai": "ra", "right": "ra"}.get(
            _bo_dau(_chu(_lay(h, "can", "align", mac_dinh="trai"))).lower(), "la")
        f = _font(co, _bool(_lay(h, "dam", "bold")))
        hdong = _cao_dong(f)
        for k, d in enumerate(chu.split("\n")):
            ve.text((x, y + k * hdong), d, font=f, fill=mau or mau_chu, anchor=can)
    elif loai == "anh":
        from PIL import Image
        p = _an_toan(ctx, _chu(_lay(h, "duong_dan", "file", "path")), ghi=False)
        if not os.path.isfile(p):
            canh_bao.append("Hình %d: không thấy ảnh '%s', đã bỏ qua." % (i, _lay(h, "duong_dan", "file", "path")))
            return False
        with Image.open(p) as nguon:
            con = nguon.convert("RGBA")
        w, hh = _lay(h, "rong", "width"), _lay(h, "cao", "height")
        if w is not None or hh is not None:
            w = _so_nguyen(w, con.width * _so(hh, con.height) / con.height if hh else con.width)
            hh = _so_nguyen(hh, con.height * w / con.width)
            con = con.resize((w, hh))
        anh.paste(con, (int(x), int(y)), con)
    else:
        canh_bao.append("Hình %d: loại '%s' không có (dùng %s), đã bỏ qua." % (i, loai, ", ".join(LOAI_HINH)))
        return False
    return True


@_bao_loi
def _ve_hinh(args, ctx):
    _nap("PIL", "pillow")
    from PIL import Image, ImageDraw

    canh_bao = []
    rong = _so_nguyen(_lay(args, "rong", "width"), 800, 50)
    cao = _so_nguyen(_lay(args, "cao", "height"), 600, 50)
    nen = _mau(_lay(args, "nen", "background", "mau_nen"), "#ffffff")
    hinh = _lay(args, "hinh", "cac_hinh", "shapes", "elements", "noi_dung")
    if isinstance(hinh, dict):
        hinh = [hinh]
    if not isinstance(hinh, list) or not hinh:
        raise LoiTool("Thiếu 'hinh': list các hình, vd [{\"loai\": \"tron\", \"x\": 400, \"y\": 300, \"ban_kinh\": 80, "
                      "\"mau\": \"vàng\"}, {\"loai\": \"chu\", \"x\": 20, \"y\": 20, \"chu\": \"Xin chào\"}].",
                      ma="tham_so")
    dich = _duong_dan_anh(args, ctx, canh_bao, "hinh_ve")
    anh = Image.new("RGB", (rong, cao), nen)
    ve = ImageDraw.Draw(anh)
    so = 0
    for i, h in enumerate(hinh[:300], 1):
        if not isinstance(h, dict):
            canh_bao.append("Hình %d không phải object, đã bỏ qua." % i)
            continue
        if ctx.dung.is_set():
            break
        if _ve_mot_hinh(anh, ve, h, ctx, canh_bao, i):
            so += 1
    tieu_de = _chu(_lay(args, "tieu_de", "title", mac_dinh=""))
    if tieu_de and _bool(_lay(args, "hien_tieu_de", "show_title"), False):
        ve.text((rong / 2, 24), tieu_de, font=_font(26, dam=True), fill="#1d1b26", anchor="mm")
    ghi_de = _luu_pil(anh, dich)
    return _ket_qua(ctx, dich, ghi_de, "%d hình, %dx%d" % (so, rong, cao), canh_bao[:10])


# ======================================================================
# Đăng ký
# ======================================================================

def lay_tools() -> list:
    dd = {"type": "string", "description": "Tên file ảnh .png (hoặc .jpg), tương đối thư mục làm việc"}
    return [
        ToolDef(
            ten="ve_bieu_do",
            mo_ta=("Vẽ biểu đồ từ số liệu ra ảnh PNG (cột, cột chồng, cột ngang, đường, miền, tròn, phân tán). "
                   "Dùng khi người dùng muốn biểu đồ/đồ thị. Ví dụ: {\"loai\": \"cot\", \"tieu_de\": \"Doanh thu\", "
                   "\"nhan\": [\"T1\", \"T2\", \"T3\"], \"chuoi\": [{\"ten\": \"2026\", \"gia_tri\": [12, 18, 9]}]}"),
            tham_so={"type": "object", "properties": {
                "duong_dan": dict(dd, description="Tên file, vd 'doanh_thu.png'"),
                "loai": {"type": "string", "enum": LOAI_BIEU_DO, "description": "Loại biểu đồ, mặc định 'cot'"},
                "tieu_de": {"type": "string"},
                "nhan": {"type": "array", "items": {"type": "string"}, "description": "Nhãn trục X (hoặc tên từng miếng của biểu đồ tròn)"},
                "chuoi": {"type": "array", "description": "Các chuỗi số liệu, mỗi chuỗi cùng số phần tử với 'nhan'",
                          "items": {"type": "object", "properties": {
                              "ten": {"type": "string", "description": "Tên chuỗi (hiện ở chú thích)"},
                              "gia_tri": {"type": "array", "items": {"type": "number"}}},
                              "required": ["gia_tri"]}},
                "truc_x": {"type": "string", "description": "Tên trục X"},
                "truc_y": {"type": "string", "description": "Tên trục Y, vd 'Triệu đồng'"},
                "hien_so": {"type": "boolean", "description": "Ghi số trên cột/điểm, mặc định true"},
                "mau": {"type": "array", "items": {"type": "string"}, "description": "Màu từng chuỗi, vd [\"#1e6fd0\", \"cam\"]"},
                "rong": {"type": "integer", "description": "Chiều rộng px, mặc định 1000"},
                "cao": {"type": "integer", "description": "Chiều cao px, mặc định 600"}},
                "required": ["chuoi"]},
            nhom=NHOM_GHI, ham=_ve_bieu_do, thu_vien=["matplotlib"]),
        ToolDef(
            ten="ve_so_do",
            mo_ta=("Vẽ sơ đồ các bước (quy trình, lưu đồ) nối bằng mũi tên, tự dàn trang, ra ảnh PNG. "
                   "Bước kết thúc bằng '?' tự thành ô quyết định hình thoi. Ví dụ: {\"tieu_de\": \"Quy trình nghỉ phép\", "
                   "\"cac_buoc\": [\"Bắt đầu\", \"Viết đơn\", \"Trưởng phòng duyệt?\", \"Nghỉ phép\"]}"),
            tham_so={"type": "object", "properties": {
                "duong_dan": dict(dd, description="Tên file, vd 'quy_trinh.png'"),
                "tieu_de": {"type": "string"},
                "cac_buoc": {"type": "array", "items": {"type": "string"},
                             "description": ("Các bước theo thứ tự, mỗi bước là một chuỗi. Muốn chỉnh thêm thì dùng "
                                             "object {\"chu\": \"Đủ tiền?\", \"loai\": \"bat_dau|buoc|quyet_dinh|ket_thuc\", "
                                             "\"nhan\": \"chữ trên mũi tên đi ra, vd Có\", \"mau\": \"đỏ\"}")},
                "huong": {"type": "string", "enum": ["doc", "ngang"], "description": "Mặc định 'doc' (từ trên xuống)"}},
                "required": ["cac_buoc"]},
            nhom=NHOM_GHI, ham=_ve_so_do, thu_vien=["PIL"]),
        ToolDef(
            ten="ve_hinh",
            mo_ta=("Vẽ hình tự do ra ảnh PNG từ danh sách hình: chu_nhat, tron, elip, duong, mui_ten, da_giac, chu, anh. "
                   "Tọa độ pixel, gốc (0,0) ở góc trên bên trái. Hình có 'chu' thì viết chữ căn giữa trong hình. "
                   "Ví dụ: {\"rong\": 600, \"cao\": 400, \"hinh\": [{\"loai\": \"tron\", \"x\": 300, \"y\": 200, "
                   "\"ban_kinh\": 80, \"mau\": \"vàng\"}, {\"loai\": \"chu\", \"x\": 300, \"y\": 340, \"chu\": \"Mặt trời\", "
                   "\"can\": \"giua\"}]}"),
            tham_so={"type": "object", "properties": {
                "duong_dan": dict(dd, description="Tên file, vd 'hinh_ve.png'"),
                "rong": {"type": "integer", "description": "Chiều rộng px, mặc định 800"},
                "cao": {"type": "integer", "description": "Chiều cao px, mặc định 600"},
                "nen": {"type": "string", "description": "Màu nền, mặc định trắng"},
                "hinh": {"type": "array", "description": "Các hình, vẽ theo thứ tự (hình sau đè hình trước)",
                         "items": {"type": "object", "properties": {
                             "loai": {"type": "string", "enum": LOAI_HINH},
                             "x": {"type": "number", "description": "chu_nhat/elip: góc trên trái; tron có ban_kinh: tâm; chu: điểm neo"},
                             "y": {"type": "number"},
                             "rong": {"type": "number"}, "cao": {"type": "number"},
                             "ban_kinh": {"type": "number", "description": "Bán kính (hình tròn)"},
                             "diem": {"type": "array", "description": "duong/mui_ten/da_giac: [[x,y], [x,y], ...]"},
                             "mau": {"type": "string", "description": "Màu tô (hoặc màu nét với duong/mui_ten): '#rrggbb', 'red', 'đỏ'"},
                             "vien": {"type": "string", "description": "Màu viền"},
                             "do_day": {"type": "number", "description": "Độ dày nét px"},
                             "bo_goc": {"type": "number", "description": "Bo góc chữ nhật px"},
                             "chu": {"type": "string"},
                             "co_chu": {"type": "number", "description": "Cỡ chữ px, mặc định 22"},
                             "mau_chu": {"type": "string"},
                             "dam": {"type": "boolean"},
                             "can": {"type": "string", "enum": ["trai", "giua", "phai"]},
                             "duong_dan": {"type": "string", "description": "anh: ảnh có sẵn trong thư mục làm việc"}},
                             "required": ["loai"]}}},
                "required": ["hinh"]},
            nhom=NHOM_GHI, ham=_ve_hinh, thu_vien=["PIL"]),
    ]
