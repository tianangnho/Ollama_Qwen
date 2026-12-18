"""skills.py - Đọc skill dạng SKILL.md (chuẩn Agent Skills, giống Claude) cho Qwen Offline.

Mỗi skill là một thư mục có file SKILL.md:
    ---
    name: ten-skill
    description: Một câu nói skill làm gì và khi nào dùng.
    ---
    (hướng dẫn chi tiết cho model)
Có thể kèm file khác (references/*.md, mẫu, script) để model đọc thêm khi cần.

Nơi tìm skill: thư mục skills/ cạnh app.py, cộng các thư mục người dùng thêm trong cài đặt
(skill_thu_muc_them, cách nhau bằng dấu ; hoặc xuống dòng), ví dụ C:\\Users\\<tên>\\.claude\\skills.

File này chỉ đọc, không chạy script nào trong skill.
"""
import os
import re

TEN_FILE = "skill.md"                 # so khớp không phân biệt hoa thường
TOI_DA_SKILL = 200
TOI_DA_BYTE = 200 * 1024              # SKILL.md và file đọc thêm
DUOI_DOC_DUOC = {".md", ".txt", ".json", ".yaml", ".yml", ".csv", ".py", ".ps1", ".bat", ".cmd", ".js",
                 ".html", ".css", ".xml", ".ini", ".toml", ".sh", ".sql"}
_KHOA_YAML = re.compile(r"^([A-Za-z_][\w-]*)\s*:\s*(.*)$")
_TEN_HOP_LE = re.compile(r"^[\w.-]{1,64}$")

_thu_muc_app = ""


def khoi_tao(thu_muc_app):
    global _thu_muc_app
    _thu_muc_app = os.path.join(thu_muc_app, "skills")
    os.makedirs(_thu_muc_app, exist_ok=True)


def thu_muc_chinh():
    return _thu_muc_app


def cac_thu_muc(cai_dat):
    ds = [_thu_muc_app]
    them = str((cai_dat or {}).get("skill_thu_muc_them") or "")
    for p in re.split(r"[;\r\n]+", them):
        p = os.path.expandvars(os.path.expanduser(p.strip().strip('"')))
        if p and os.path.isdir(p) and os.path.normcase(os.path.abspath(p)) not in \
                {os.path.normcase(os.path.abspath(x)) for x in ds}:
            ds.append(p)
    return ds


# ------------------------------------------------------------------ đọc SKILL.md
def _gia_tri_khoi(dong, j, kieu):
    """Đọc khối YAML "|" / ">" (hoặc giá trị để trống) gồm các dòng thụt vào ngay sau khóa."""
    khoi = []
    while j < len(dong) and (dong[j].startswith((" ", "\t")) or not dong[j].strip()):
        khoi.append(dong[j].strip())
        j += 1
    noi = "\n" if kieu.startswith("|") else " "
    return noi.join(khoi).strip(), j


def tach_frontmatter(chu):
    """Trả (meta, than). Chỉ hiểu phần YAML đơn giản: khóa: giá trị, chuỗi có nháy, khối | và >."""
    chu = chu.lstrip("\ufeff")
    dong = chu.splitlines()
    if not dong or dong[0].strip() != "---":
        return {}, chu
    ket = next((i for i in range(1, len(dong)) if dong[i].strip() == "---"), -1)
    if ket < 0:
        return {}, chu
    dau = dong[1:ket]
    meta, j = {}, 0
    while j < len(dau):
        m = _KHOA_YAML.match(dau[j])
        j += 1
        if not m:
            continue
        khoa, gt = m.group(1), m.group(2).strip()
        if gt in ("", "|", ">", "|-", ">-", "|+", ">+"):
            gt, j = _gia_tri_khoi(dau, j, gt or ">")
        elif len(gt) >= 2 and gt[0] == gt[-1] and gt[0] in "'\"":
            gt = gt[1:-1]
        meta[khoa] = gt
    return meta, "\n".join(dong[ket + 1:]).strip()


def _tim_file_skill(thu_muc):
    try:
        for ten in os.listdir(thu_muc):
            if ten.lower() == TEN_FILE and os.path.isfile(os.path.join(thu_muc, ten)):
                return os.path.join(thu_muc, ten)
    except OSError:
        pass
    return ""


def _doc_chu(duong_dan):
    with open(duong_dan, "rb") as f:
        du_lieu = f.read(TOI_DA_BYTE + 1)
    bi_cat = len(du_lieu) > TOI_DA_BYTE
    chu = du_lieu[:TOI_DA_BYTE].decode("utf-8", "replace")
    return chu + ("\n\n…(đã cắt bớt, file quá dài)" if bi_cat else "")


def danh_sach(cai_dat):
    """Mọi skill tìm thấy: [{ten, mo_ta, thu_muc, nguon}]. Trùng tên thì skill tìm thấy trước thắng."""
    ds, da_co = [], set()
    for goc in cac_thu_muc(cai_dat):
        try:
            con = sorted(os.listdir(goc))
        except OSError:
            continue
        for ten_tm in con:
            tm = os.path.join(goc, ten_tm)
            f = _tim_file_skill(tm) if os.path.isdir(tm) else ""
            if not f:
                continue
            try:
                meta, _ = tach_frontmatter(_doc_chu(f))
            except OSError:
                continue
            ten = str(meta.get("name") or "").strip()
            if not _TEN_HOP_LE.match(ten):
                ten = ten_tm if _TEN_HOP_LE.match(ten_tm) else ""
            if not ten or ten in da_co:
                continue
            da_co.add(ten)
            ds.append({"ten": ten, "mo_ta": " ".join(str(meta.get("description") or "").split()),
                       "thu_muc": tm, "nguon": "app" if goc == _thu_muc_app else goc})
            if len(ds) >= TOI_DA_SKILL:
                return ds
    return ds


def _tim(cai_dat, ten):
    for s in danh_sach(cai_dat):
        if s["ten"] == ten:
            return s
    raise ValueError(f'Không có skill "{ten}"')


def _file_kem(thu_muc, toi_da=60):
    """Các file khác trong thư mục skill (đường dẫn tương đối, dấu /), để model biết có gì đọc thêm."""
    ra = []
    for goc, cac_tm, cac_file in os.walk(thu_muc):
        cac_tm[:] = sorted(x for x in cac_tm if not x.startswith(".") and x != "__pycache__")
        for ten in sorted(cac_file):
            if ten.lower() == TEN_FILE and goc == thu_muc:
                continue
            ra.append(os.path.relpath(os.path.join(goc, ten), thu_muc).replace("\\", "/"))
            if len(ra) >= toi_da:
                return ra
    return ra


def doc_skill(cai_dat, ten):
    s = _tim(cai_dat, ten)
    _, than = tach_frontmatter(_doc_chu(_tim_file_skill(s["thu_muc"])))
    return {"ten": s["ten"], "mo_ta": s["mo_ta"], "noi_dung": than, "files": _file_kem(s["thu_muc"]),
            "thu_muc": s["thu_muc"]}


def doc_file(cai_dat, ten, duong_dan):
    """Đọc một file trong thư mục skill (chặn đi ra ngoài thư mục, chỉ file chữ)."""
    s = _tim(cai_dat, ten)
    goc = os.path.realpath(s["thu_muc"])
    p = os.path.realpath(os.path.join(goc, str(duong_dan or "").replace("/", os.sep)))
    if os.path.commonpath([goc, p]) != goc or not os.path.isfile(p):
        raise ValueError(f'Không có file "{duong_dan}" trong skill "{ten}"')
    if os.path.splitext(p)[1].lower() not in DUOI_DOC_DUOC:
        raise ValueError(f'File "{duong_dan}" không phải file chữ, không đọc được')
    return {"ten": s["ten"], "duong_dan": duong_dan, "noi_dung": _doc_chu(p)}
