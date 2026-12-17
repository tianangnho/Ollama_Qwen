# -*- coding: utf-8 -*-
"""
Tool "Markdown" cho model nhỏ (T9, DESIGN_AGENT.md mục 13).

Model 3–4B viết markdown rất tốt nhưng hay gọi sai tao_docx/tao_xlsx (schema lồng nhau). Ba tool ở đây
chỉ cần một chuỗi markdown:
    markdown_sang_docx  -> Word (dựng bằng python-docx, đủ định dạng: nghiêng, code Consolas, danh sách lồng...)
    markdown_sang_xlsx  -> Excel (mỗi bảng markdown = 1 sheet, dựng qua đường tao_xlsx của tools_office)
    markdown_sang_pdf   -> PDF   (dựng qua đường tao_pdf của tools_office, font Unicode nhúng)

Bộ phân tích dùng chung: phan_tich_markdown(chu) -> list khối theo mục 4.1 (tao_docx/tao_pdf dựng được ngay),
kèm vài khóa MỞ RỘNG mà tools_office bỏ qua:
    mọi khối chữ:  "md"        chữ markdown gốc (giữ *nghiêng*, `code`... cho bản Word đầy đủ)
    tieu_de:       "cap" 1–6   (tools_office tự ép về 1–4)
    doan:          "kieu"      "trich_dan" | "code" | "ke_ngang" | "danh_sach" (danh sách lồng cấp, xem dưới)
                   "ma", "ngon_ngu"  (khối code: nguyên văn + ngôn ngữ)
    danh_sach:     "chi_tiet"  [{"md","cap","co_so"}] từng mục với cấp lồng 0,1,2...
    bang:          "hang_md"   các ô ở dạng markdown gốc (Excel dùng để giữ công thức có dấu *)
    anh:           "alt"
Danh sách CÓ lồng cấp được trả về dạng khối "doan" (kieu="danh_sach") với chữ đã thụt lề sẵn, để tao_pdf/tao_docx
vẫn hiện đúng thứ bậc; bản Word đầy đủ đọc "chi_tiet" và dựng danh sách thật.

Thư viện ngoài chỉ import LƯỜI trong hàm (qua tools_office._nap). Không có tác dụng phụ khi import.
"""
import os
import re
import urllib.parse

from . import tools_office as _vp   # hàm dựng + tiện ích Office dùng lại (không sao chép, không sửa)
from .kieu import NHOM_GHI, LoiTool, ToolDef, ok

NBSP = " "
THUT_LE = NBSP * 4

# ======================================================================
# Chuẩn hóa chuỗi đầu vào (dung thứ lỗi hay gặp của model nhỏ)
# ======================================================================

_RE_RAO_MO = re.compile(r"^[ \t]*(`{3,}|~{3,})[ \t]*([^\s`]*)[^`]*$")


def _la_rao_dong(dong: str, rao: str) -> bool:
    """dong có phải rào đóng (``` hoặc ~~~ dài >= rao, không có chữ theo sau)?"""
    t = dong.strip()
    return len(t) >= len(rao) and set(t) == {rao[0]}


def _boc_rao_ngoai(s: str) -> str:
    """Model hay bọc cả bài trong ```markdown ... ``` -> bóc lớp bọc ngoài cùng."""
    t = s.strip()
    dong = t.split("\n")
    if len(dong) < 2:
        return s
    m = _RE_RAO_MO.match(dong[0])
    if not m:
        return s
    rao, ngon_ngu = m.group(1), m.group(2).lower()
    if ngon_ngu not in ("", "markdown", "md", "gfm", "mdx"):
        return s  # ```python ... ``` cả bài: là code thật, giữ nguyên
    if not _la_rao_dong(dong[-1], rao):
        return s
    than = dong[1:-1]
    if ngon_ngu == "":
        # ``` không ghi ngôn ngữ: chỉ bóc khi rào đầu đóng ĐÚNG ở dòng cuối (không phải nhiều khối code rời nhau)
        if any(_la_rao_dong(d, rao) for d in than):
            return s
    return "\n".join(than)


def chuan_hoa_markdown(chu) -> str:
    """Chuỗi markdown model gửi -> chuỗi sạch: xuống dòng chuẩn, đổi '\\n' viết literal thành xuống dòng thật,
    bóc lớp ```markdown bọc ngoài."""
    if chu is None:
        return ""
    if isinstance(chu, (list, tuple)):
        chu = "\n".join(_vp._chu(x) for x in chu)
    elif not isinstance(chu, str):
        chu = _vp._chu(chu)
    s = chu.lstrip("﻿").replace("\r\n", "\n").replace("\r", "\n")
    so_gia, so_that = s.count("\\n"), s.count("\n")
    if so_gia and so_gia > so_that:
        # model escape 2 lần: "# A\\n\\nĐoạn" -> xuống dòng thật
        s = re.sub(r"\\r\\n|\\n|\\r", "\n", s).replace("\\t", "\t").replace('\\"', '"')
    s = _boc_rao_ngoai(s)
    return s


# ======================================================================
# Phân tích chữ trong dòng (inline): **đậm**, *nghiêng*, `code`, ~~gạch~~, [chữ](url), ![ảnh](...)
# ======================================================================

_RE_INLINE = re.compile(
    r"(?P<thoat>\\(?P<kt>[\\`*_{}\[\]()#+\-.!|~<>]))"
    r"|(?P<code>(?P<bt>`+)(?P<codec>.+?)(?P=bt))"
    r"|(?P<anh>!\[(?P<anhalt>[^\]]*)\]\((?P<anhsrc>[^)]*)\))"
    r"|(?P<lk>\[(?P<lkchu>[^\]]+)\]\((?P<lkurl>[^)\s]+)(?:\s+\"[^\"]*\")?\))"
    r"|(?P<auto><(?P<autourl>(?:https?|ftp)://[^>\s]+|mailto:[^>\s]+)>)"
    r"|(?P<br><br\s*/?>)"
    r"|(?P<dn>\*\*\*(?=\S)(?P<dnc>.+?)(?<=\S)\*\*\*)"
    r"|(?P<d>\*\*(?=\S)(?P<dc>.+?)(?<=\S)\*\*|(?<!\w)__(?=\S)(?P<dc2>.+?)(?<=\S)__(?!\w))"
    r"|(?P<n>\*(?=[^\s*])(?P<nc>.+?)(?<=[^\s*])\*(?!\*)|(?<!\w)_(?=[^\s_])(?P<nc2>.+?)(?<=[^\s_])_(?!\w))"
    r"|(?P<g>~~(?=\S)(?P<gc>.+?)(?<=\S)~~)",
    re.S | re.I)


def phan_tich_dong(chu: str, kieu: frozenset = frozenset()) -> list:
    """Chữ markdown -> list (đoạn chữ, kiểu); kiểu là frozenset con của {'dam','nghieng','code','gach'}.
    Liên kết [chữ](url) -> 'chữ (url)'; ảnh trong dòng -> chữ thay thế."""
    kq = []
    i = 0
    for m in _RE_INLINE.finditer(chu or ""):
        if m.start() > i:
            kq.append((chu[i:m.start()], kieu))
        if m.group("thoat") is not None:
            kq.append((m.group("kt"), kieu))
        elif m.group("code") is not None:
            c = m.group("codec")
            if len(c) > 2 and c.startswith(" ") and c.endswith(" "):
                c = c[1:-1]
            kq.append((c, kieu | {"code"}))
        elif m.group("anh") is not None:
            if m.group("anhalt").strip():
                kq.append((m.group("anhalt").strip(), kieu))
        elif m.group("lk") is not None:
            kq.extend(phan_tich_dong(m.group("lkchu"), kieu))
            url = m.group("lkurl")
            if url.lower().startswith("mailto:"):
                url = url[7:]
            if url and not url.startswith("#") and url != m.group("lkchu").strip():
                kq.append((" (%s)" % url, kieu))
        elif m.group("auto") is not None:
            url = m.group("autourl")
            kq.append((url[7:] if url.lower().startswith("mailto:") else url, kieu))
        elif m.group("br") is not None:
            kq.append(("\n", kieu))
        elif m.group("dn") is not None:
            kq.extend(phan_tich_dong(m.group("dnc"), kieu | {"dam", "nghieng"}))
        elif m.group("d") is not None:
            kq.extend(phan_tich_dong(m.group("dc") if m.group("dc") is not None else m.group("dc2"), kieu | {"dam"}))
        elif m.group("n") is not None:
            kq.extend(phan_tich_dong(m.group("nc") if m.group("nc") is not None else m.group("nc2"),
                                     kieu | {"nghieng"}))
        elif m.group("g") is not None:
            kq.extend(phan_tich_dong(m.group("gc"), kieu | {"gach"}))
        i = m.end()
    if i < len(chu or ""):
        kq.append((chu[i:], kieu))
    # gộp các đoạn liền nhau cùng kiểu
    gop = []
    for s, k in kq:
        if not s:
            continue
        if gop and gop[-1][1] == k:
            gop[-1] = (gop[-1][0] + s, k)
        else:
            gop.append((s, k))
    return gop


def chu_thuan(md: str) -> str:
    """Markdown trong dòng -> chữ thuần (bỏ mọi dấu định dạng)."""
    return "".join(s for s, _ in phan_tich_dong(md))


def _chu_office(md: str) -> str:
    """Markdown trong dòng -> chữ cho tools_office (chỉ giữ **đậm**, vì tao_docx/tao_pdf chỉ hiểu dấu đó)."""
    kq = []
    for s, k in phan_tich_dong(md):
        if "dam" in k and s.strip():
            dau = s[:len(s) - len(s.lstrip())]
            cuoi = s[len(s.rstrip()):]
            kq.append("%s**%s**%s" % (dau, s.strip(), cuoi))
        else:
            kq.append(s)
    return "".join(kq)


# ======================================================================
# Phân tích khối
# ======================================================================

_RE_TIEU_DE = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*$")
_RE_SETEXT_1 = re.compile(r"^ {0,3}=+[ \t]*$")
_RE_KE = re.compile(r"^ {0,3}([-*_])(?:[ \t]*\1){2,}[ \t]*$")
_RE_NGAT = re.compile(r"^\s*(\\pagebreak|\\newpage|<!--\s*(pagebreak|ngat_trang)\s*-->|"
                      r"<div[^>]*page-break[^>]*>\s*</div>)\s*$", re.I)
_RE_TRICH = re.compile(r"^ {0,3}>[ ]?(.*)$")
_RE_MUC = re.compile(r"^([ \t]*)([-*+•]|\d{1,9}[.)])[ \t]+(.*)$")
_RE_ANH_DONG = re.compile(r"^\s*!\[([^\]]*)\]\(\s*<?([^)>]*?)>?(?:\s+\"[^\"]*\")?\s*\)\s*$")
_RE_PHAN_CACH = re.compile(r"^[ \t]*\|?[ \t]*:?-+:?[ \t]*(\|[ \t]*:?-+:?[ \t]*)*\|?[ \t]*$")


def _co_ong(t: str) -> bool:
    """Dòng có dấu | (không tính \\|)?"""
    return "|" in t.replace("\\|", "")


def _tach_o(dong: str) -> list:
    """'| a | b \\| c |' -> ['a', 'b | c']. Bỏ qua | nằm trong `code` (nếu số dấu ` chẵn)."""
    t = dong.strip()
    if t.startswith("|"):
        t = t[1:]
    if t.endswith("|") and not t.endswith("\\|"):
        t = t[:-1]
    xet_code = t.count("`") % 2 == 0
    o, cur, trong_code, i = [], [], False, 0
    while i < len(t):
        c = t[i]
        if c == "\\" and i + 1 < len(t) and t[i + 1] == "|":
            cur.append("|")
            i += 2
            continue
        if c == "`" and xet_code:
            trong_code = not trong_code
        if c == "|" and not trong_code:
            o.append("".join(cur).strip())
            cur = []
        else:
            cur.append(c)
        i += 1
    o.append("".join(cur).strip())
    return o


def _la_dau_bang(dong: list, i: int) -> bool:
    t = dong[i].strip()
    if not _co_ong(t):
        return False
    if t.startswith("|"):
        return True
    # "a | b" không có | đầu dòng: phải có dòng phân cách ngay sau
    return i + 1 < len(dong) and "|" in dong[i + 1] and bool(_RE_PHAN_CACH.match(dong[i + 1]))


def _khoi_doan(md: str, **them) -> dict:
    k = {"loai": "doan", "chu": _chu_office(md), "md": md}
    k.update(them)
    return k


def _thut_dau(dong: str) -> int:
    return len(dong) - len(dong.lstrip(" \t")) if dong.strip() else 0


def _bat_dau_khoi_khac(dong: list, i: int) -> bool:
    """Dòng i có mở một khối mới (không phải nối tiếp đoạn/mục danh sách)?"""
    d = dong[i]
    return bool(_RE_RAO_MO.match(d) or _RE_TIEU_DE.match(d) or _RE_KE.match(d) or _RE_TRICH.match(d)
                or _RE_NGAT.match(d) or _RE_ANH_DONG.match(d) or _la_dau_bang(dong, i))


def _doc_danh_sach(dong: list, i: int):
    """Đọc danh sách bắt đầu ở dòng i. Trả (i_tiếp, [{"md","cap","co_so"}])."""
    muc, ngan = [], []   # ngan: độ thụt của từng cấp đang mở
    co_so_dau = None
    n = len(dong)
    while i < n:
        d = dong[i]
        m = _RE_MUC.match(d)
        if m and not _RE_KE.match(d):
            thut = len(m.group(1).expandtabs(4))
            while len(ngan) > 1 and thut < ngan[-1] - 1:
                ngan.pop()
            if not ngan:
                ngan.append(thut)
            elif thut > ngan[-1] + 1:
                ngan.append(thut)
            cap = len(ngan) - 1
            co_so = m.group(2)[0].isdigit()
            if cap == 0:
                if co_so_dau is None:
                    co_so_dau = co_so
                elif co_so != co_so_dau:
                    break  # đổi từ gạch đầu dòng sang đánh số (hoặc ngược lại) ở cấp ngoài -> danh sách mới
            muc.append({"md": m.group(3).strip(), "cap": cap, "co_so": co_so})
            i += 1
            continue
        if not d.strip():
            j = i + 1
            while j < n and not dong[j].strip():
                j += 1
            if j < n and muc and ((_RE_MUC.match(dong[j]) and not _RE_KE.match(dong[j]))
                                  or (_thut_dau(dong[j]) >= 2 and not _bat_dau_khoi_khac(dong, j))):
                i = j  # danh sách "thưa" (cách dòng giữa các mục) vẫn là một danh sách
                continue
            break
        if muc and _thut_dau(d) >= 2 and not _bat_dau_khoi_khac(dong, i):
            muc[-1]["md"] += "\n" + d.strip()   # dòng thụt lề = nối tiếp mục trước
            i += 1
            continue
        break
    return i, muc


def _khoi_danh_sach(muc: list) -> dict:
    co_so_dau = muc[0]["co_so"]
    chi_tiet = [{"md": x["md"], "cap": x["cap"], "co_so": x["co_so"]} for x in muc]
    if all(x["cap"] == 0 for x in muc):
        return {"loai": "danh_sach", "muc": [_chu_office(x["md"]) for x in muc], "co_so": co_so_dau,
                "chi_tiet": chi_tiet}
    # Có lồng cấp: tools_office chỉ có danh sách phẳng -> dựng sẵn chữ thụt lề (bản Word đầy đủ dùng chi_tiet)
    dem, dong = {}, []
    for x in muc:
        cap = x["cap"]
        for c in [c for c in dem if c > cap]:
            del dem[c]
        dem[cap] = dem.get(cap, 0) + 1
        dau = ("%d." % dem[cap]) if x["co_so"] else ("•" if cap == 0 else "–")
        le = THUT_LE * cap
        dong.append(le + dau + " " + _chu_office(x["md"]).replace("\n", "\n" + le + NBSP * 3))
    return {"loai": "doan", "chu": "\n".join(dong), "kieu": "danh_sach", "co_so": co_so_dau, "chi_tiet": chi_tiet}


def phan_tich_markdown(chu) -> list:
    """Chuỗi markdown -> list khối (mục 4.1 + khóa mở rộng, xem đầu file). Không bao giờ raise."""
    s = chuan_hoa_markdown(chu)
    dong = s.split("\n")
    n = len(dong)
    khoi, doan = [], []

    def xa_doan():
        if doan:
            khoi.append(_khoi_doan("\n".join(doan)))
            doan.clear()

    i = 0
    while i < n:
        d = dong[i]
        t = d.strip()
        if not t:
            xa_doan()
            i += 1
            continue
        m = _RE_RAO_MO.match(d)
        if m:  # khối code ``` ... ```
            xa_doan()
            rao, ngon_ngu = m.group(1), m.group(2)
            thut = _thut_dau(d)
            i += 1
            ma = []
            while i < n and not _la_rao_dong(dong[i], rao):
                x = dong[i]
                ma.append(x[min(thut, _thut_dau(x)):] if x.strip() else "")
                i += 1
            i += 1  # bỏ rào đóng (nếu có)
            ma_s = "\n".join(ma).rstrip("\n")
            hien = "\n".join(re.sub(r"^[ ]+", lambda mm: NBSP * len(mm.group(0)), x.replace("\t", "    "))
                             for x in ma_s.split("\n"))
            khoi.append({"loai": "doan", "chu": hien, "kieu": "code", "ma": ma_s, "ngon_ngu": ngon_ngu})
            continue
        if _RE_NGAT.match(d):
            xa_doan()
            khoi.append({"loai": "ngat_trang"})
            i += 1
            continue
        m = _RE_TIEU_DE.match(d)
        if m:
            xa_doan()
            md = m.group(2).strip()
            if md:
                khoi.append({"loai": "tieu_de", "cap": len(m.group(1)), "chu": _chu_office(md), "md": md})
            i += 1
            continue
        if re.match(r"^ {0,3}#{1,6}[ \t]*$", d):  # '#' trơ trọi
            i += 1
            continue
        if _RE_SETEXT_1.match(d) and doan:  # Tiêu đề\n=====
            md = " ".join(doan)
            doan.clear()
            khoi.append({"loai": "tieu_de", "cap": 1, "chu": _chu_office(md), "md": md})
            i += 1
            continue
        if _RE_KE.match(d):  # --- *** ___ : đường kẻ ngang
            xa_doan()
            khoi.append({"loai": "doan", "chu": "", "kieu": "ke_ngang"})
            i += 1
            continue
        if _RE_TRICH.match(d):  # > trích dẫn
            xa_doan()
            cur = []
            while i < n:
                mt = _RE_TRICH.match(dong[i])
                if not mt:
                    break
                x = mt.group(1)
                while re.match(r"^ {0,3}>", x):
                    x = re.sub(r"^ {0,3}>[ ]?", "", x, count=1)
                if x.strip():
                    cur.append(x.strip())
                elif cur:
                    khoi.append(_khoi_doan("\n".join(cur), nghieng=True, kieu="trich_dan"))
                    cur = []
                i += 1
            if cur:
                khoi.append(_khoi_doan("\n".join(cur), nghieng=True, kieu="trich_dan"))
            continue
        m = _RE_ANH_DONG.match(d)
        if m:  # ảnh đứng riêng một dòng
            xa_doan()
            src = m.group(2).strip()
            if src:
                khoi.append({"loai": "anh", "duong_dan": src, "alt": m.group(1).strip()})
            i += 1
            continue
        if _la_dau_bang(dong, i):  # bảng | a | b |
            xa_doan()
            hang = []
            while i < n and dong[i].strip() and _co_ong(dong[i]):
                x = dong[i]
                # dòng phân cách |---|:--:| (thường là dòng thứ 2); "| - | - |" ở thân bảng là ô gạch, giữ lại
                if not (_RE_PHAN_CACH.match(x) and "-" in x and (len(hang) == 1 or "--" in x)):
                    hang.append(_tach_o(x))
                i += 1
            so_cot = max((len(h) for h in hang), default=0)
            if so_cot and any(o.strip() for h in hang for o in h):
                hang = [h + [""] * (so_cot - len(h)) for h in hang]
                khoi.append({"loai": "bang", "hang": [[o if o.startswith("=") else _chu_office(o) for o in h]
                                                      for h in hang],
                             "dong_dau_la_tieu_de": True, "hang_md": hang})
            continue
        if _RE_MUC.match(d):  # danh sách
            xa_doan()
            i, muc = _doc_danh_sach(dong, i)
            if muc:
                khoi.append(_khoi_danh_sach(muc))
            continue
        # đoạn văn: giữ xuống dòng (đơn từ, thư... model viết mỗi ý một dòng)
        x = d.strip()
        if x.endswith("\\"):
            x = x[:-1].rstrip()
        doan.append(x)
        i += 1
    xa_doan()
    return khoi


# ======================================================================
# Tiện ích chung cho 3 tool
# ======================================================================

def _lay_markdown(args) -> str:
    md = _vp._lay(args, "markdown", "md", "noi_dung", "content", "text", "van_ban", "chu")
    md = chuan_hoa_markdown(md)
    if not md.strip():
        raise LoiTool("Thiếu tham số 'markdown': viết TOÀN BỘ nội dung dạng markdown, ví dụ "
                      "{\"markdown\": \"# Tiêu đề\\n\\nĐoạn văn...\"}.", ma="tham_so")
    return md


def _phan_tich_hoac_loi(md: str) -> list:
    khoi = phan_tich_markdown(md)
    if not khoi:
        raise LoiTool("'markdown' không có nội dung nào dựng được thành file.", ma="tham_so")
    return khoi


def _tieu_de(args) -> str:
    return chu_thuan(_vp._chu(_vp._lay(args, "tieu_de", "title")).strip()).strip()


def _ten_file(args, khoi, duoi, canh_bao) -> str:
    """duong_dan model gửi; thiếu thì đặt theo tieu_de hoặc tiêu đề (#) đầu tiên + giờ (như tao_docx)."""
    p = _vp._lay(args, "duong_dan", "ten_file", "file", "path", "filename")
    if isinstance(p, str) and p.strip():
        return p.strip()
    goi_y = _tieu_de(args)
    if not goi_y:
        goi_y = next((chu_thuan(k.get("md") or k.get("chu") or "") for k in khoi if k.get("loai") == "tieu_de"), "")
    return _vp._duong_dan_hoac_mac_dinh({"tieu_de": goi_y}, duoi, canh_bao)


def _loc_anh(khoi, ctx, canh_bao) -> list:
    """Giữ ảnh nằm trong thư mục làm việc và có thật; ảnh trên mạng/ngoài thư mục/không có -> bỏ kèm lưu ý."""
    kq = []
    for k in khoi:
        if k.get("loai") != "anh":
            kq.append(k)
            continue
        p = (k.get("duong_dan") or "").strip()
        if re.match(r"^[a-z][a-z0-9+.-]*:(//|[^\\/])", p, re.I) and not re.match(r"^[a-z]:[\\/]", p, re.I):
            canh_bao.append("Bỏ qua ảnh '%s' (ảnh trên mạng; chỉ chèn được ảnh có trong thư mục làm việc)." % p[:80])
            continue
        try:
            that = _vp._an_toan(ctx, urllib.parse.unquote(p), ghi=False)
        except LoiTool:
            canh_bao.append("Bỏ qua ảnh '%s' (nằm ngoài thư mục làm việc)." % p[:80])
            continue
        if not os.path.isfile(that):
            canh_bao.append("Bỏ qua ảnh '%s' (không có file này trong thư mục làm việc)." % p[:80])
            continue
        kq.append(dict(k, duong_dan=_vp._tuong_doi(ctx, that)))
    return kq


def _them_luu_y(kq: dict, canh_bao: list) -> dict:
    if kq.get("ok") and canh_bao:
        s = " ".join(canh_bao)
        kq["ketqua"] = (kq.get("ketqua") or "") + ((" " + s) if "\nLưu ý: " in (kq.get("ketqua") or "")
                                                  else ("\nLưu ý: " + s))
    return kq


# ======================================================================
# Word (.docx) — dựng trực tiếp để có đủ định dạng markdown
# ======================================================================

# Thứ tự phần tử con của w:pPr (Word báo lỗi file nếu sai thứ tự)
_SAU_PBDR = ("w:shd", "w:tabs", "w:suppressAutoHyphens", "w:kinsoku", "w:wordWrap", "w:overflowPunct",
             "w:topLinePunct", "w:autoSpaceDE", "w:autoSpaceDN", "w:bidi", "w:adjustRightInd", "w:snapToGrid",
             "w:spacing", "w:ind", "w:contextualSpacing", "w:mirrorIndents", "w:suppressOverlap", "w:jc",
             "w:textDirection", "w:textAlignment", "w:textboxTightWrap", "w:outlineLvl", "w:divId", "w:cnfStyle",
             "w:rPr", "w:sectPr", "w:pPrChange")


def _docx_ppr_them(para, ten_the: str, thuoc_tinh: dict, sau: tuple):
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    ppr = para._p.get_or_add_pPr()
    el = OxmlElement(ten_the)
    for k, v in thuoc_tinh.items():
        el.set(qn(k), v)
    ppr.insert_element_before(el, *sau)
    return el


def _docx_ke_ngang(para):
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    bd = _docx_ppr_them(para, "w:pBdr", {}, _SAU_PBDR)
    duoi = OxmlElement("w:bottom")
    for k, v in (("w:val", "single"), ("w:sz", "6"), ("w:space", "1"), ("w:color", "999999")):
        duoi.set(qn(k), v)
    bd.append(duoi)


def _docx_nen(para, mau="F2F2F2"):
    _docx_ppr_them(para, "w:shd", {"w:val": "clear", "w:color": "auto", "w:fill": mau}, _SAU_PBDR[1:])


def _docx_chu(para, md: str, dam=False, nghieng=False, code=False):
    """Thêm chữ markdown (trong dòng) vào đoạn Word thành các run có định dạng."""
    from docx.shared import Pt
    for s, k in phan_tich_dong(md):
        r = para.add_run(s)   # python-docx tự đổi \n -> ngắt dòng, \t -> tab
        if dam or "dam" in k:
            r.bold = True
        if nghieng or "nghieng" in k:
            r.italic = True
        if "gach" in k:
            r.font.strike = True
        if code or "code" in k:
            r.font.name = "Consolas"
            r.font.size = Pt(10)


def _docx_danh_sach(doc, chi_tiet, canh_bao):
    from docx.shared import Cm
    so_dau = []
    for x in chi_tiet:
        cap = max(0, min(int(x.get("cap") or 0), 2))
        kieu = ("List Number" if x.get("co_so") else "List Bullet") + ("" if cap == 0 else " %d" % (cap + 1))
        try:
            p = doc.add_paragraph(style=kieu)
        except KeyError:
            p = doc.add_paragraph(style="List Bullet")
            p.paragraph_format.left_indent = Cm(0.63 * (cap + 1))
        _docx_chu(p, x.get("md") or "")
        if cap == 0 and x.get("co_so"):
            so_dau.append(p)
    if so_dau:
        _vp._docx_so_moi(doc, so_dau)   # danh sách đánh số mới bắt đầu lại từ 1


def _dung_docx(khoi, dich, tieu_de, ctx, canh_bao) -> dict:
    docx = _vp._nap("docx", "python-docx")
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt

    doc = docx.Document()
    st = doc.styles["Normal"]
    st.font.name = "Calibri"
    st.font.size = Pt(11)
    rfonts = st.element.get_or_add_rPr().get_or_add_rFonts()
    for thuoc_tinh in ("w:ascii", "w:hAnsi", "w:cs"):
        rfonts.set(qn(thuoc_tinh), "Calibri")
    rfonts.set(qn("w:eastAsia"), "MS Gothic")
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Cm(21.0), Cm(29.7)  # A4
    sec.left_margin = sec.right_margin = Cm(2.0)
    sec.top_margin = sec.bottom_margin = Cm(2.0)
    rong_toi_da = Cm(17.0)
    doc.core_properties.author = "Qwen Offline"
    if tieu_de:
        doc.core_properties.title = tieu_de
        dau = khoi[0] if khoi else {}
        if not (dau.get("loai") == "tieu_de" and chu_thuan(dau.get("md") or dau.get("chu") or "").strip() == tieu_de):
            doc.add_heading(tieu_de, level=0)

    can = {"trai": WD_ALIGN_PARAGRAPH.LEFT, "giua": WD_ALIGN_PARAGRAPH.CENTER,
           "phai": WD_ALIGN_PARAGRAPH.RIGHT, "deu": WD_ALIGN_PARAGRAPH.JUSTIFY}
    dem = {}
    for k in khoi:
        _vp._kiem_dung(ctx)
        loai, kieu = k.get("loai"), k.get("kieu")
        if k.get("chi_tiet"):
            _docx_danh_sach(doc, k["chi_tiet"], canh_bao)
            ten = "danh_sach"
        elif loai == "tieu_de":
            h = doc.add_heading("", level=max(1, min(int(k.get("cap") or 1), 6)))
            _docx_chu(h, k.get("md") or k.get("chu") or "")
            ten = "tieu_de"
        elif loai == "danh_sach":
            _docx_danh_sach(doc, [{"md": m, "cap": 0, "co_so": k.get("co_so")} for m in k.get("muc") or []],
                            canh_bao)
            ten = "danh_sach"
        elif loai == "doan" and kieu == "code":
            p = doc.add_paragraph()
            _docx_nen(p)
            r = p.add_run(k.get("ma", k.get("chu", "")))
            r.font.name = "Consolas"
            r.font.size = Pt(10)
            p.paragraph_format.space_after = Pt(6)
            ten = "code"
        elif loai == "doan" and kieu == "ke_ngang":
            _docx_ke_ngang(doc.add_paragraph())
            ten = "ke_ngang"
        elif loai == "doan" and kieu == "trich_dan":
            try:
                p = doc.add_paragraph(style="Quote")
            except KeyError:
                p = doc.add_paragraph()
            p.paragraph_format.left_indent = Cm(1.0)
            _docx_chu(p, k.get("md") or k.get("chu") or "", nghieng=True)
            ten = "trich_dan"
        elif loai == "doan":
            p = doc.add_paragraph()
            _docx_chu(p, k.get("md") if k.get("md") is not None else (k.get("chu") or ""),
                      dam=bool(k.get("dam")), nghieng=bool(k.get("nghieng")))
            if k.get("can_le") in can:
                p.alignment = can[k["can_le"]]
            ten = "doan"
        elif loai == "bang":
            hang = k.get("hang_md") or k.get("hang") or []
            if not hang:
                continue
            so_cot = max(len(h) for h in hang)
            bang = doc.add_table(rows=len(hang), cols=so_cot)
            try:
                bang.style = doc.styles["Table Grid"]
            except KeyError:
                pass
            for r, row in enumerate(hang):
                for c, gt in enumerate(row):
                    gt = _vp._chu(gt)
                    o = bang.cell(r, c).paragraphs[0]
                    if gt.startswith("="):   # công thức (=B2*C2): giữ nguyên, không hiểu * là nghiêng
                        o.add_run(gt).bold = True if r == 0 else None
                    else:
                        _docx_chu(o, gt, dam=(r == 0))
            doc.add_paragraph()
            ten = "bang"
        elif loai == "anh":
            p_anh = _vp._an_toan(ctx, k["duong_dan"], ghi=False)   # đã lọc bằng _loc_anh
            try:
                hinh = doc.add_picture(p_anh)
                if hinh.width > rong_toi_da:
                    ti_le = rong_toi_da / hinh.width
                    hinh.width, hinh.height = int(rong_toi_da), int(hinh.height * ti_le)
            except Exception as e:
                canh_bao.append("Không chèn được ảnh '%s' (%s), đã bỏ qua." % (k["duong_dan"], e))
                continue
            ten = "anh"
        elif loai == "ngat_trang":
            doc.add_page_break()
            ten = "ngat_trang"
        else:
            continue
        dem[ten] = dem.get(ten, 0) + 1

    ghi_de = _vp._luu_an_toan(dich, doc.save)
    nhan = {"tieu_de": "tiêu đề", "doan": "đoạn", "danh_sach": "danh sách", "bang": "bảng", "anh": "ảnh",
            "code": "khối code", "trich_dan": "trích dẫn", "ke_ngang": "đường kẻ", "ngat_trang": "ngắt trang"}
    mo_ta = ", ".join("%d %s" % (dem[t], nhan[t]) for t in nhan if dem.get(t))
    return {"mo_ta": mo_ta or "chỉ có tiêu đề", "ghi_de": ghi_de}


@_vp._bao_loi
def _markdown_sang_docx(args, ctx):
    canh_bao = []
    md = _lay_markdown(args)
    khoi = _phan_tich_hoac_loi(md)
    dich = _vp._an_toan(ctx, _vp._sua_duoi(_ten_file(args, khoi, ".docx", canh_bao), ".docx", canh_bao), ghi=True)
    khoi = _loc_anh(khoi, ctx, canh_bao)
    tt = _dung_docx(khoi, dich, _tieu_de(args), ctx, canh_bao)
    rel = _vp._tuong_doi(ctx, dich)
    kq = "Đã tạo %s (%s)%s." % (rel, tt["mo_ta"], ", ghi đè file cũ" if tt["ghi_de"] else "")
    if canh_bao:
        kq += "\nLưu ý: " + " ".join(canh_bao)
    return ok(kq, [rel])


# ======================================================================
# PDF — qua đường tao_pdf của tools_office
# ======================================================================

@_vp._bao_loi
def _markdown_sang_pdf(args, ctx):
    canh_bao = []
    md = _lay_markdown(args)
    khoi = _phan_tich_hoac_loi(md)
    p = _ten_file(args, khoi, ".pdf", canh_bao)
    khoi = _loc_anh(khoi, ctx, canh_bao)
    kq = _vp._tao_pdf({"duong_dan": p, "tieu_de": _tieu_de(args), "noi_dung": khoi}, ctx)
    return _them_luu_y(kq, canh_bao)


# ======================================================================
# Excel — mỗi bảng markdown = 1 sheet, qua đường tao_xlsx của tools_office
# ======================================================================

_RE_SO_US = re.compile(r"^-?\d{1,3}(,\d{3})+(\.\d+)?$")           # 1,234,567.89
_RE_SO_VN = re.compile(r"^-?\d{1,3}(\.\d{3})+,\d+$|^-?\d{1,3}(\.\d{3}){2,}$")  # 1.234.567 / 1.234,5
_RE_SO = re.compile(r"^-?(0|[1-9]\d*)(\.\d+)?$")                   # 12 / 3.5 (không có số 0 đứng đầu)
_RE_SO_PHAY = re.compile(r"^-?(0|[1-9]\d*),\d{1,2}$")              # 2,5 (thập phân kiểu Việt)


def so_tu_chuoi(s: str):
    """'8.000.000' / '1,234.5' / '12' -> số; chuỗi không đúng dạng số (vd '0123', '10%') -> None."""
    t = (s or "").strip()
    if _RE_SO_US.match(t):
        t = t.replace(",", "")
    elif _RE_SO_VN.match(t):
        t = t.replace(".", "").replace(",", ".")
    elif _RE_SO_PHAY.match(t):
        t = t.replace(",", ".")
    elif not _RE_SO.match(t):
        return None
    if len(t.lstrip("-").split(".")[0]) > 15:
        return None  # số quá dài (số tài khoản, mã...) -> giữ dạng chữ, Excel sẽ làm tròn mất
    try:
        return int(t) if "." not in t else float(t)
    except ValueError:
        return None


def _gia_tri_o_md(o_md: str):
    """Ô bảng markdown -> giá trị cho tao_xlsx: '=...' giữ nguyên công thức, số đúng dạng -> số, còn lại chữ thuần."""
    t = (o_md or "").strip()
    m = re.fullmatch(r"(`+)\s*(.+?)\s*\1", t)
    if m:
        t = m.group(2)
    if t.startswith("=") and len(t) > 1:
        return t
    chu = chu_thuan(t).strip()
    so = so_tu_chuoi(chu)
    return chu if so is None else so


def _sheets_tu_khoi(khoi):
    """-> (sheets cho tao_xlsx, số khối chữ ngoài bảng bị bỏ qua, có bảng không)."""
    sheets, tieu_de_gan, bo_qua = [], None, 0
    for k in khoi:
        loai = k.get("loai")
        if loai == "tieu_de":
            tieu_de_gan = chu_thuan(k.get("md") or k.get("chu") or "").strip() or None
        elif loai == "bang":
            hang = k.get("hang_md") or k.get("hang") or []
            sheets.append({"ten": tieu_de_gan, "hang": [[_gia_tri_o_md(_vp._chu(o)) for o in h] for h in hang]})
        elif loai in ("doan", "danh_sach") and k.get("kieu") != "ke_ngang":
            bo_qua += 1
    if sheets:
        return sheets, bo_qua, True
    # Không có bảng nào: mỗi dòng / mục danh sách là một hàng trong sheet "Noi dung"
    hang = []
    for k in khoi:
        loai, kieu = k.get("loai"), k.get("kieu")
        if loai == "tieu_de":
            hang.append([chu_thuan(k.get("md") or k.get("chu") or "").strip()])
        elif k.get("chi_tiet"):
            hang.extend([chu_thuan(x.get("md") or "").replace("\n", " ").strip()] for x in k["chi_tiet"])
        elif loai == "danh_sach":
            hang.extend([chu_thuan(x).replace("\n", " ").strip()] for x in k.get("muc") or [])
        elif loai == "doan" and kieu == "code":
            hang.extend([x] for x in (k.get("ma") or "").split("\n"))
        elif loai == "doan" and kieu != "ke_ngang":
            hang.extend([x.strip()] for x in chu_thuan(k.get("md") or k.get("chu") or "").split("\n"))
    hang = [h for h in hang if h[0].strip()]
    dau_dam = bool(khoi) and khoi[0].get("loai") == "tieu_de"
    return [{"ten": "Noi dung", "hang": hang, "dong_dau_dam": dau_dam, "dong_bang_dau": dau_dam}], 0, False


@_vp._bao_loi
def _markdown_sang_xlsx(args, ctx):
    canh_bao = []
    md = _lay_markdown(args)
    khoi = _phan_tich_hoac_loi(md)
    p = _ten_file(args, khoi, ".xlsx", canh_bao)
    sheets, bo_qua, co_bang = _sheets_tu_khoi(khoi)
    if not sheets[0]["hang"]:
        raise LoiTool("'markdown' không có bảng hay dòng chữ nào để đưa vào Excel.", ma="tham_so")
    if bo_qua:
        canh_bao.append("Đã bỏ qua %d đoạn/danh sách nằm ngoài bảng (Excel chỉ lấy các bảng)." % bo_qua)
    elif not co_bang:
        canh_bao.append("Markdown không có bảng nên mỗi dòng là một hàng trong sheet 'Noi dung'.")
    kq = _vp._tao_xlsx({"duong_dan": p, "sheets": sheets}, ctx)
    return _them_luu_y(kq, canh_bao)


# ======================================================================
# Đăng ký
# ======================================================================

def _tham_so(duoi, vd):
    return {"type": "object", "properties": {
        "markdown": {"type": "string", "description": "TOÀN BỘ nội dung, viết bằng markdown"},
        "duong_dan": {"type": "string", "description": "Tên file .%s, vd '%s' (tùy chọn)" % (duoi, vd)},
        "tieu_de": {"type": "string", "description": "Tiêu đề tài liệu (tùy chọn)"}},
        "required": ["markdown"]}


def lay_tools() -> list:
    return [
        ToolDef(
            ten="markdown_sang_docx",
            mo_ta=("Tạo file Word .docx từ markdown (# tiêu đề, **đậm**, *nghiêng*, - gạch đầu dòng, 1. đánh số, "
                   "| bảng |, > trích dẫn). Ví dụ: {\"markdown\": \"# ĐƠN XIN NGHỈ PHÉP\\n\\nKính gửi: Trưởng phòng"
                   "\\n\\n- Họ tên: Nguyễn Văn A\", \"duong_dan\": \"don_xin_nghi.docx\"}"),
            tham_so=_tham_so("docx", "don_xin_nghi.docx"),
            nhom=NHOM_GHI, ham=_markdown_sang_docx, thu_vien=["docx"]),
        ToolDef(
            ten="markdown_sang_xlsx",
            mo_ta=("Tạo file Excel .xlsx từ bảng markdown: mỗi bảng | a | b | là một sheet, tên sheet lấy từ tiêu đề "
                   "# ngay trên bảng; ô bắt đầu bằng = là công thức. Ví dụ: {\"markdown\": \"## Lương\\n"
                   "| Tên | Lương |\\n|---|---|\\n| An | 8000000 |\\n| Tổng | =SUM(B2:B2) |\", "
                   "\"duong_dan\": \"bang_luong.xlsx\"}"),
            tham_so=_tham_so("xlsx", "bang_luong.xlsx"),
            nhom=NHOM_GHI, ham=_markdown_sang_xlsx, thu_vien=["openpyxl"]),
        ToolDef(
            ten="markdown_sang_pdf",
            mo_ta=("Tạo file PDF khổ A4 (tiếng Việt có dấu đúng) từ markdown (# tiêu đề, **đậm**, - danh sách, "
                   "| bảng |). Ví dụ: {\"markdown\": \"# Báo cáo\\n\\nNội dung...\", \"duong_dan\": \"bao_cao.pdf\"}"),
            tham_so=_tham_so("pdf", "bao_cao.pdf"),
            nhom=NHOM_GHI, ham=_markdown_sang_pdf, thu_vien=["reportlab"]),
    ]
