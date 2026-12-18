# -*- coding: utf-8 -*-
"""
Qwen Offline - Trợ lý AI chạy hoàn toàn trên máy tính (Ollama + Qwen), không cần Internet.

Chỉ dùng thư viện chuẩn của Python 3, không cần cài thêm gói nào.

Cách chạy:
    pythonw app.py              Mở app (không hiện cửa sổ console)
    python  app.py --shortcut   Tạo shortcut "Qwen Offline" ngoài Desktop và trong Start Menu
    python  app.py --dev        Chỉ chạy server (không mở cửa sổ, không tự tắt) để thử nghiệm

Dữ liệu (lịch sử trò chuyện, cài đặt) lưu trong thư mục data/ cạnh file này.
"""
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PHIEN_BAN = "1.0"
TEN_APP = "Qwen Offline"
CONG_MAC_DINH = 8686

THU_MUC = os.path.dirname(os.path.abspath(__file__))
THU_MUC_DATA = os.path.join(THU_MUC, "data")
THU_MUC_HOI_THOAI = os.path.join(THU_MUC_DATA, "hoi_thoai")
FILE_CAI_DAT = os.path.join(THU_MUC_DATA, "cai_dat.json")
FILE_LOG = os.path.join(THU_MUC_DATA, "app.log")
FILE_ICON = os.path.join(THU_MUC_DATA, "icon.ico")

# Các file giao diện được phép phục vụ
FILE_TINH = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/markdown.js": ("markdown.js", "text/javascript; charset=utf-8"),
    "/agent.js": ("agent.js", "text/javascript; charset=utf-8"),
    "/chat_online.js": ("chat_online.js", "text/javascript; charset=utf-8"),
    "/skills.js": ("skills.js", "text/javascript; charset=utf-8"),
}

CAI_DAT_MAC_DINH = {
    "model": "qwen3:4b",
    "che_do": "chat",
    "suy_nghi": False,
    "nhiet_do": 0.7,
    "num_ctx": 8192,
    "keep_alive": "30m",
    "giai_phong_ram": True,
    "prompt_tuy_chinh": "",
    "giao_dien": "auto",
    "thu_muc_du_an": "",
    "ai_tu_doc": True,
    # --- Agent (DESIGN_AGENT.md mục 6.6) ---
    "agent_thu_muc": "",          # rỗng = data/agent_ws
    "agent_toi_da_buoc": 20,      # 1-100
    "agent_tu_duyet": [],         # tập con của ["chay", "dieu_khien"]
    "agent_model": "",            # rỗng = dùng "model"
    "agent_gioi_han_giay": 60,
    "chat_dung_agent": True,      # chat thường được gọi tool tạo file Office/PDF
    "chat_tool_gon": "auto",      # "auto" (model < 6B dùng bộ tool markdown gọn) | "bat" | "tat" — mục 13.2
    # --- Skill (SKILL.md, xem skills.py) ---
    "dung_skill": True,           # cho AI tự chọn skill (cần model gọi được công cụ); gõ /tên-skill luôn dùng được
    "skill_tat": [],              # tên các skill đã tắt
    "skill_thu_muc_them": "",     # thư mục skill thêm, cách nhau bằng ; (ví dụ C:\Users\...\.claude\skills)
    # --- Proxy ẩn danh khi gửi ra ngoài (model ☁ online), xem an_danh.py ---
    "an_danh_bat": True,          # thay thông tin nhạy cảm bằng biến [[LOAI_n]] trước khi gửi, khôi phục khi nhận
    "an_danh_tu_khoa": "",        # từ khóa nhạy cảm thêm, mỗi dòng một từ ("re:" đầu dòng = regex)
    "an_danh_dung_ai": False,     # dùng model trên máy tìm thêm tên người / tổ chức / địa chỉ (chậm)
    "an_danh_model": "",          # model trên máy cho việc trên; rỗng = tự chọn
}


def chuan_hoa_cai_dat_agent(cd):
    """Ép các khóa cài đặt Agent về giá trị hợp lệ (dùng khi PUT /api/settings)."""
    def so(khoa, nho, lon):
        try:
            cd[khoa] = min(lon, max(nho, int(cd.get(khoa))))
        except (TypeError, ValueError):
            cd[khoa] = CAI_DAT_MAC_DINH[khoa]
    so("agent_toi_da_buoc", 1, 100)
    so("agent_gioi_han_giay", 1, 3600)
    tu_duyet = cd.get("agent_tu_duyet")
    cd["agent_tu_duyet"] = [n for n in ("chay", "dieu_khien") if isinstance(tu_duyet, list) and n in tu_duyet]
    for khoa in ("agent_thu_muc", "agent_model"):
        cd[khoa] = cd[khoa].strip() if isinstance(cd.get(khoa), str) else ""
    cd["chat_dung_agent"] = cd.get("chat_dung_agent") is not False
    if cd.get("chat_tool_gon") not in ("auto", "bat", "tat"):
        cd["chat_tool_gon"] = "auto"
    return cd


# Agent là phần thêm: lỗi import không được làm sập app (khi đó /api/agent/... trả 501)
_LOI_AGENT = ""
try:
    from agent import api as agent_api
except Exception as _e:
    agent_api = None
    _LOI_AGENT = str(_e)
agent_core = None

# Model online miễn phí trên OpenRouter (tên "or:<id>"), xem openrouter.py
import openrouter
openrouter.khoi_tao(THU_MUC_DATA)
# Skill dạng SKILL.md (thư mục skills/ + thư mục thêm trong cài đặt), xem skills.py
import skills
skills.khoi_tao(THU_MUC)
# Dọn dung lượng (⚙️ Cài đặt → 🧹), xem don_dep.py
import don_dep
don_dep.khoi_tao(THU_MUC)
# Proxy ẩn danh cho dữ liệu gửi ra ngoài (chỉ trong app), xem an_danh.py
import an_danh
an_danh.khoi_tao(THU_MUC_DATA)

# Model trên máy nên dùng để tìm thông tin nhạy cảm (nhỏ, trả lời thẳng trước)
MODEL_LOC_UU_TIEN = ["qwen3:4b-instruct", "qwen3:4b-instruct-2507-q4_K_M", "qwen2.5:3b", "qwen3:4b", "qwen2.5:1.5b"]


def model_loc_an_danh(cd):
    """Model Ollama cho bộ lọc AI: cài đặt an_danh_model, rồi theo MODEL_LOC_UU_TIEN, rồi model đầu tiên. "" nếu không có."""
    muon = str(cd.get("an_danh_model") or "").strip()
    if muon:
        return muon
    try:
        co = [m.get("name", "") for m in goi_ollama("GET", "/api/tags", timeout=5).get("models") or []]
    except Exception:
        return ""
    for ten in MODEL_LOC_UU_TIEN:
        if ten in co:
            return ten
    return co[0] if co else ""


def chuan_bi_an_danh(d):
    """Bộ lọc cho một lượt chat online (None khi đã tắt). Lớp AI chỉ quét tin của người dùng và kết quả công cụ."""
    cd = doc_cai_dat()
    if not cd.get("an_danh_bat", True):
        return None
    bo_loc = {"bang": an_danh.BangBien(str(d.get("ma_hoi_thoai") or "")), "cai_dat": cd, "them": [], "loi_ai": ""}
    if cd.get("an_danh_dung_ai"):
        model = model_loc_an_danh(cd)
        if model:
            doan = [m.get("content") for m in d.get("messages") or [] if m.get("role") in ("user", "tool")]
            bo_loc["them"], loi = an_danh.tim_bang_ai(doan, goi_ollama, model)
            if loi:
                bo_loc["loi_ai"] = f"Bộ lọc AI ({model}) lỗi, chỉ dùng quy tắc: {loi}"
        else:
            bo_loc["loi_ai"] = "Chưa có model trên máy cho bộ lọc AI, chỉ dùng quy tắc."
    return bo_loc

MA_HOI_THOAI = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
CREATE_NO_WINDOW = 0x08000000


# ---------------------------------------------------------------------------
# Ghi log (pythonw không có console nên ghi ra file)
# ---------------------------------------------------------------------------
os.makedirs(THU_MUC_HOI_THOAI, exist_ok=True)
CO_CONSOLE = sys.stdout is not None
if sys.stdout is None or sys.stderr is None:
    _f_log = open(FILE_LOG, "a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stdout or _f_log
    sys.stderr = sys.stderr or _f_log


def ghi_log(*noi_dung):
    dong = time.strftime("%Y-%m-%d %H:%M:%S ") + " ".join(str(x) for x in noi_dung)
    try:
        with open(FILE_LOG, "a", encoding="utf-8") as f:
            f.write(dong + "\n")
    except OSError:
        pass
    if CO_CONSOLE:
        try:
            print(dong, flush=True)
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Kết nối Ollama
# ---------------------------------------------------------------------------
def _dia_chi_ollama():
    h = os.environ.get("OLLAMA_HOST", "").strip()
    if not h:
        return "http://127.0.0.1:11434"
    if "://" not in h:
        h = "http://" + h
    scheme, phan_con = h.split("://", 1)
    phan_con = phan_con.rstrip("/")
    host, _, cong = phan_con.partition(":")
    if host in ("", "0.0.0.0"):
        host = "127.0.0.1"
    return f"{scheme}://{host}:{cong or '11434'}"


OLLAMA = _dia_chi_ollama()


class TrangThai:
    """Trạng thái dùng chung giữa các luồng."""
    khoa = threading.Lock()
    luc_bat_dau = time.time()
    lan_ping_cuoi = None
    luc_bye = None
    ollama_dang_khoi_dong = False
    loi_ollama = ""
    model_da_dung = set()


def goi_ollama(phuong_thuc, duong_dan, du_lieu=None, timeout=30):
    """Gọi API Ollama, trả về dict (đã parse JSON)."""
    body = None if du_lieu is None else json.dumps(du_lieu).encode("utf-8")
    req = urllib.request.Request(
        OLLAMA + duong_dan, data=body, method=phuong_thuc,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        noi_dung = r.read()
    return json.loads(noi_dung) if noi_dung.strip() else {}


def phien_ban_ollama():
    try:
        return goi_ollama("GET", "/api/version", timeout=2).get("version") or "?"
    except Exception:
        return None


def tim_ollama_exe():
    exe = shutil.which("ollama")
    if exe:
        return exe
    for p in (
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Ollama", "ollama.exe"),
        os.path.join(os.environ.get("ProgramFiles", ""), "Ollama", "ollama.exe"),
    ):
        if os.path.isfile(p):
            return p
    return None


def khoi_dong_ollama():
    """Bật Ollama (chạy ẩn) nếu chưa chạy. Gọi trong luồng nền."""
    with TrangThai.khoa:
        if TrangThai.ollama_dang_khoi_dong:
            return
        TrangThai.ollama_dang_khoi_dong = True
    try:
        if phien_ban_ollama():
            TrangThai.loi_ollama = ""
            return
        exe = tim_ollama_exe()
        if not exe:
            TrangThai.loi_ollama = ("Không tìm thấy Ollama trên máy. Hãy cài Ollama "
                                    "(https://ollama.com/download) rồi mở lại app.")
            ghi_log("LOI:", TrangThai.loi_ollama)
            return
        ghi_log("Khởi động Ollama:", exe)
        subprocess.Popen([exe, "serve"], creationflags=CREATE_NO_WINDOW,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, close_fds=True)
        for _ in range(60):
            time.sleep(0.5)
            if phien_ban_ollama():
                TrangThai.loi_ollama = ""
                ghi_log("Ollama đã sẵn sàng")
                return
        TrangThai.loi_ollama = "Đã thử bật Ollama nhưng không thấy phản hồi sau 30 giây."
        ghi_log("LOI:", TrangThai.loi_ollama)
    finally:
        TrangThai.ollama_dang_khoi_dong = False


def giai_phong_ram():
    """Gỡ các model app đã dùng khỏi RAM (keep_alive = 0)."""
    for ten in list(TrangThai.model_da_dung):
        try:
            goi_ollama("POST", "/api/generate", {"model": ten, "keep_alive": 0}, timeout=10)
            ghi_log("Đã giải phóng RAM:", ten)
        except Exception as e:
            ghi_log("Không giải phóng được", ten, e)


# ---------------------------------------------------------------------------
# Lưu trữ: cài đặt và hội thoại (file JSON trong data/)
# ---------------------------------------------------------------------------
def ghi_json_an_toan(duong_dan, du_lieu):
    tam = duong_dan + ".tmp"
    with open(tam, "w", encoding="utf-8") as f:
        json.dump(du_lieu, f, ensure_ascii=False, indent=1)
    os.replace(tam, duong_dan)


def doc_cai_dat():
    cd = dict(CAI_DAT_MAC_DINH)
    try:
        with open(FILE_CAI_DAT, encoding="utf-8") as f:
            cd.update(json.load(f))
    except (OSError, ValueError):
        pass
    return cd


def file_hoi_thoai(ma):
    if not MA_HOI_THOAI.match(ma or ""):
        raise ValueError("Mã hội thoại không hợp lệ")
    return os.path.join(THU_MUC_HOI_THOAI, ma + ".json")


def ds_hoi_thoai():
    kq = []
    for ten in os.listdir(THU_MUC_HOI_THOAI):
        if not ten.endswith(".json"):
            continue
        try:
            with open(os.path.join(THU_MUC_HOI_THOAI, ten), encoding="utf-8") as f:
                d = json.load(f)
            kq.append({
                "id": d.get("id") or ten[:-5],
                "title": d.get("title") or "(không tên)",
                "updated": d.get("updated") or 0,
                "model": d.get("model") or "",
                "so_tin": len(d.get("messages") or []),
            })
        except (OSError, ValueError):
            continue
    kq.sort(key=lambda x: x["updated"], reverse=True)
    return kq


# ---------------------------------------------------------------------------
# Thư mục dự án: cho AI đọc / sửa source code trong một thư mục người dùng chọn
# ---------------------------------------------------------------------------
THU_MUC_SAO_LUU = os.path.join(THU_MUC_DATA, "sao_luu")
BO_QUA_THU_MUC = {
    ".git", ".svn", ".hg", "node_modules", "__pycache__", ".venv", "venv", ".mypy_cache", ".pytest_cache",
    ".idea", ".vs", "dist", "build", "out", "obj", "bin", "Debug", "Release", "HardwareDebug", ".metadata",
    ".cache", "target", ".gradle", ".next", ".tox", "site-packages",
}
DUOI_NHI_PHAN = {
    ".exe", ".dll", ".obj", ".o", ".a", ".lib", ".so", ".pyc", ".pyd", ".png", ".jpg", ".jpeg", ".gif", ".bmp",
    ".ico", ".webp", ".pdf", ".zip", ".7z", ".rar", ".gz", ".tar", ".tgz", ".mp3", ".mp4", ".avi", ".mov", ".wav",
    ".xlsx", ".xls", ".docx", ".doc", ".pptx", ".ppt", ".bin", ".hex", ".mot", ".srec", ".elf", ".abs", ".x",
    ".db", ".sqlite", ".jar", ".class", ".woff", ".woff2", ".ttf", ".otf", ".eot", ".lnk", ".iso", ".msi",
    ".gguf", ".pdb", ".ilk", ".exp", ".lib", ".map",
}
TOI_DA_FILE_LIET_KE = 3000
TOI_DA_KICH_THUOC_DOC = 1024 * 1024
khoa_hop_thoai = threading.Lock()


def goc_du_an():
    goc = doc_cai_dat().get("thu_muc_du_an") or ""
    if not goc or not os.path.isdir(goc):
        raise LoiYeuCau(400, "Chưa chọn thư mục dự án (hoặc thư mục không còn tồn tại)")
    return os.path.realpath(goc)


def duong_dan_trong_du_an(goc, tuong_doi):
    """Đổi đường dẫn tương đối sang tuyệt đối, chặn mọi đường dẫn thoát ra ngoài thư mục dự án."""
    tuong_doi = (tuong_doi or "").strip().replace("\\", "/")
    if not tuong_doi or tuong_doi.startswith("/") or os.path.isabs(tuong_doi) or re.match(r"^[A-Za-z]:", tuong_doi):
        raise LoiYeuCau(400, "Đường dẫn file không hợp lệ: " + tuong_doi)
    p = os.path.realpath(os.path.join(goc, tuong_doi))
    if os.path.commonpath([goc, p]) != goc or p == goc:
        raise LoiYeuCau(403, "Chỉ được đọc/ghi file bên trong thư mục dự án")
    phan = os.path.relpath(p, goc).split(os.sep)
    if ".git" in phan:
        raise LoiYeuCau(403, "Không được đụng vào thư mục .git")
    return p


def la_nhi_phan(ten):
    return os.path.splitext(ten)[1].lower() in DUOI_NHI_PHAN


def liet_ke_file(goc):
    ds, bi_cat = [], False
    for thu_muc, cac_thu_muc, cac_file in os.walk(goc):
        cac_thu_muc[:] = sorted(d for d in cac_thu_muc if d not in BO_QUA_THU_MUC and not d.startswith("."))
        for ten in sorted(cac_file):
            if la_nhi_phan(ten):
                continue
            p = os.path.join(thu_muc, ten)
            try:
                kt = os.path.getsize(p)
            except OSError:
                continue
            ds.append({"p": os.path.relpath(p, goc).replace(os.sep, "/"), "kt": kt})
            if len(ds) >= TOI_DA_FILE_LIET_KE:
                return ds, True
    return ds, bi_cat


def doc_van_ban(p):
    """Đọc file chữ, tự nhận mã hóa (UTF-8, UTF-8 BOM, Shift-JIS, Latin-1) và kiểu xuống dòng."""
    if os.path.getsize(p) > TOI_DA_KICH_THUOC_DOC:
        raise LoiYeuCau(413, "File lớn hơn 1 MB, không đọc được")
    with open(p, "rb") as f:
        raw = f.read()
    if b"\x00" in raw[:8192]:
        raise LoiYeuCau(415, "Đây là file nhị phân, không phải file chữ")
    if raw.startswith(b"\xef\xbb\xbf"):
        ma_hoa = "utf-8-sig"
    else:
        ma_hoa = None
        for mh in ("utf-8", "cp932"):
            try:
                raw.decode(mh)
                ma_hoa = mh
                break
            except UnicodeDecodeError:
                pass
        ma_hoa = ma_hoa or "latin-1"
    chu = raw.decode(ma_hoa)
    xuong_dong = "\r\n" if b"\r\n" in raw else "\n"
    return {
        "noi_dung": chu.replace("\r\n", "\n"),
        "ma_hoa": ma_hoa,
        "xuong_dong": xuong_dong,
        "sha": hashlib.sha1(raw).hexdigest(),
    }


def ghi_van_ban(goc, tuong_doi, noi_dung, sha_cu=None):
    p = duong_dan_trong_du_an(goc, tuong_doi)
    da_co = os.path.isfile(p)
    ma_hoa, xuong_dong, raw_cu = "utf-8", "\n", None
    if da_co:
        cu = doc_van_ban(p)
        if sha_cu and cu["sha"] != sha_cu:
            raise LoiYeuCau(409, "File đã bị thay đổi từ lúc xem trước. Hãy bấm Áp dụng lại để xem bản mới nhất.")
        ma_hoa, xuong_dong = cu["ma_hoa"], cu["xuong_dong"]
        with open(p, "rb") as f:
            raw_cu = f.read()
        if cu["noi_dung"].endswith("\n") and not noi_dung.endswith("\n"):
            noi_dung += "\n"
    noi_dung = noi_dung.replace("\r\n", "\n")
    try:
        raw_moi = noi_dung.replace("\n", xuong_dong).encode(ma_hoa)
    except UnicodeEncodeError as e:
        raise LoiYeuCau(400, f"Nội dung mới có ký tự không lưu được bằng mã hóa {ma_hoa} của file gốc ({e.object[e.start:e.end]!r})")

    # Sao lưu bản cũ vào data/sao_luu/<mã>/ để hoàn tác (không làm bẩn thư mục dự án)
    ma_sao_luu = time.strftime("%Y%m%d-%H%M%S-") + format(int(time.time() * 1000) % 1000, "03d") + "-" + format(os.getpid() % 1000, "03d")
    thu_muc_sl = os.path.join(THU_MUC_SAO_LUU, ma_sao_luu)
    os.makedirs(thu_muc_sl, exist_ok=True)
    if raw_cu is not None:
        with open(os.path.join(thu_muc_sl, "ban_cu"), "wb") as f:
            f.write(raw_cu)
    ghi_json_an_toan(os.path.join(thu_muc_sl, "meta.json"),
                     {"goc": goc, "duong_dan": tuong_doi, "da_co": da_co, "luc": time.time()})

    os.makedirs(os.path.dirname(p), exist_ok=True)
    tam = p + ".qwen_tmp"
    with open(tam, "wb") as f:
        f.write(raw_moi)
    os.replace(tam, p)
    ghi_log("Đã ghi file", p, "(sao lưu:", ma_sao_luu + ")")
    return {"ok": True, "sao_luu": ma_sao_luu, "moi": not da_co, "sha": hashlib.sha1(raw_moi).hexdigest()}


def hoan_tac(ma_sao_luu):
    if not re.match(r"^[0-9-]{1,40}$", ma_sao_luu or ""):
        raise LoiYeuCau(400, "Mã sao lưu không hợp lệ")
    thu_muc_sl = os.path.join(THU_MUC_SAO_LUU, ma_sao_luu)
    try:
        with open(os.path.join(thu_muc_sl, "meta.json"), encoding="utf-8") as f:
            meta = json.load(f)
    except OSError:
        raise LoiYeuCau(404, "Không còn bản sao lưu để hoàn tác")
    goc = os.path.realpath(meta["goc"])
    p = duong_dan_trong_du_an(goc, meta["duong_dan"])
    if meta["da_co"]:
        with open(os.path.join(thu_muc_sl, "ban_cu"), "rb") as f:
            raw = f.read()
        with open(p, "wb") as f:
            f.write(raw)
    elif os.path.isfile(p):
        os.remove(p)  # file do AI tạo mới -> xóa đi
    shutil.rmtree(thu_muc_sl, ignore_errors=True)
    ghi_log("Đã hoàn tác", p)
    return {"ok": True, "duong_dan": meta["duong_dan"]}


def tim_trong_du_an(goc, tu_khoa, toi_da=60):
    tu_khoa = (tu_khoa or "").strip()
    if not tu_khoa:
        raise LoiYeuCau(400, "Thiếu từ khóa tìm kiếm")
    tk = tu_khoa.lower()
    kq = []
    ds, _ = liet_ke_file(goc)
    for f in ds:
        if f["kt"] > TOI_DA_KICH_THUOC_DOC:
            continue
        try:
            noi_dung = doc_van_ban(os.path.join(goc, f["p"]))["noi_dung"]
        except Exception:
            continue
        for so, dong in enumerate(noi_dung.split("\n"), 1):
            if tk in dong.lower():
                kq.append(f"{f['p']}:{so}: {dong.strip()[:160]}")
                if len(kq) >= toi_da:
                    return kq, True
    return kq, False


def hop_thoai_chon_thu_muc(ban_dau):
    """Mở hộp thoại chọn thư mục của Windows (qua tkinter có sẵn trong Python)."""
    import tkinter as tk
    from tkinter import filedialog
    with khoa_hop_thoai:
        goc = tk.Tk()
        goc.withdraw()
        goc.attributes("-topmost", True)
        goc.update()
        try:
            d = filedialog.askdirectory(parent=goc, mustexist=True, title="Chọn thư mục chứa source code",
                                        initialdir=ban_dau if ban_dau and os.path.isdir(ban_dau) else os.path.expanduser("~"))
        finally:
            goc.destroy()
    return os.path.normpath(d) if d else ""


# ---------------------------------------------------------------------------
# HTTP server
# ---------------------------------------------------------------------------
class LoiYeuCau(Exception):
    def __init__(self, ma, thong_bao):
        super().__init__(thong_bao)
        self.ma = ma


class XuLy(BaseHTTPRequestHandler):
    server_version = "QwenOffline/" + PHIEN_BAN
    protocol_version = "HTTP/1.0"  # đóng kết nối sau mỗi phản hồi -> stream kết thúc rõ ràng

    def log_message(self, fmt, *args):  # tắt log mặc định (ghi ra stderr)
        pass

    # ---- tiện ích ----
    def _nguon_hop_le(self):
        cong = self.server.server_address[1]
        host_hop_le = {f"127.0.0.1:{cong}", f"localhost:{cong}"}
        if self.headers.get("Host", "") not in host_hop_le:
            return False
        origin = self.headers.get("Origin")
        if origin and origin not in {"http://" + h for h in host_hop_le}:
            return False
        return True

    def _doc_body(self):
        do_dai = int(self.headers.get("Content-Length") or 0)
        if do_dai > 50 * 1024 * 1024:
            raise LoiYeuCau(413, "Dữ liệu gửi lên quá lớn")
        if do_dai <= 0:
            return {}
        raw = self.rfile.read(do_dai)
        try:
            return json.loads(raw.decode("utf-8"))
        except ValueError:
            raise LoiYeuCau(400, "Dữ liệu JSON không hợp lệ")

    def gui_json(self, du_lieu, ma=200):
        data = json.dumps(du_lieu, ensure_ascii=False).encode("utf-8")
        self.send_response(ma)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def gui_file(self, ten, kieu):
        with open(os.path.join(THU_MUC, ten), "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", kieu)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)

    def chuyen_tiep_stream(self, duong_dan, du_lieu):
        """Gửi yêu cầu stream tới Ollama và chuyển từng dòng NDJSON về trình duyệt."""
        req = urllib.request.Request(
            OLLAMA + duong_dan, data=json.dumps(du_lieu).encode("utf-8"), method="POST",
            headers={"Content-Type": "application/json"},
        )
        try:
            resp = urllib.request.urlopen(req, timeout=900)
        except urllib.error.HTTPError as e:
            thong_bao = ""
            try:
                thong_bao = json.loads(e.read().decode("utf-8")).get("error", "")
            except Exception:
                pass
            self.gui_json({"error": thong_bao or f"Ollama báo lỗi HTTP {e.code}"}, e.code)
            return
        except Exception as e:
            self.gui_json({"error": f"Không kết nối được Ollama ({e}). Ollama đã được bật chưa?"}, 502)
            return

        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()
        try:
            with resp:
                while True:
                    dong = resp.readline()
                    if not dong:
                        break
                    self.wfile.write(dong)
                    self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass  # người dùng bấm "Dừng" hoặc đóng cửa sổ -> đóng kết nối, Ollama tự dừng sinh chữ
        except Exception as e:
            try:
                self.wfile.write((json.dumps({"error": f"Mất kết nối với Ollama: {e}"},
                                             ensure_ascii=False) + "\n").encode("utf-8"))
            except Exception:
                pass

    # ---- định tuyến ----
    def do_GET(self):
        self._xu_ly("GET")

    def do_POST(self):
        self._xu_ly("POST")

    def do_PUT(self):
        self._xu_ly("PUT")

    def do_DELETE(self):
        self._xu_ly("DELETE")

    def _xu_ly(self, pt):
        try:
            if not self._nguon_hop_le():
                raise LoiYeuCau(403, "Truy cập bị từ chối")
            duong_dan = self.path.split("?", 1)[0]
            if pt == "GET" and duong_dan in FILE_TINH:
                self.gui_file(*FILE_TINH[duong_dan])
                return
            if duong_dan.startswith("/api/"):
                self._api(pt, duong_dan[5:])
                return
            raise LoiYeuCau(404, "Không tìm thấy")
        except LoiYeuCau as e:
            self.gui_json({"error": str(e)}, e.ma)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        except urllib.error.HTTPError as e:
            thong_bao = ""
            try:
                thong_bao = json.loads(e.read().decode("utf-8")).get("error", "")
            except Exception:
                pass
            self.gui_json({"error": thong_bao or f"Ollama báo lỗi HTTP {e.code}"}, e.code)
        except (urllib.error.URLError, socket.timeout, ConnectionRefusedError) as e:
            self.gui_json({"error": f"Không kết nối được Ollama: {e}"}, 502)
        except Exception as e:
            ghi_log("LOI", pt, self.path, traceback.format_exc())
            try:
                self.gui_json({"error": f"Lỗi trong app: {e}"}, 500)
            except Exception:
                pass

    def _api(self, pt, ten):
        # --- Agent (agent/api.py) ---
        if ten.startswith("agent/"):
            if agent_api is None:
                raise LoiYeuCau(501, "Agent chưa sẵn sàng: " + _LOI_AGENT)
            if agent_api.xu_ly(self, pt, ten[6:]):
                return
        # --- trạng thái app ---
        if ten == "hello":
            return self.gui_json({"app": "qwen-offline", "version": PHIEN_BAN})
        if ten == "ping" and pt == "POST":
            TrangThai.lan_ping_cuoi = time.time()
            ver = phien_ban_ollama()
            return self.gui_json({
                "ollama": ver,
                "dang_khoi_dong": TrangThai.ollama_dang_khoi_dong,
                "loi": "" if ver else TrangThai.loi_ollama,
                "dia_chi": OLLAMA,
            })
        if ten == "bye" and pt == "POST":
            TrangThai.luc_bye = time.time()
            return self.gui_json({"ok": True})
        if ten == "start-ollama" and pt == "POST":
            threading.Thread(target=khoi_dong_ollama, daemon=True).start()
            return self.gui_json({"ok": True})
        if ten == "open-data" and pt == "POST":
            os.startfile(THU_MUC_DATA)
            return self.gui_json({"ok": True})

        # --- proxy ẩn danh: mở bảng biến của cuộc trò chuyện (chưa có thì mở thư mục) ---
        if ten == "an-danh/mo" and pt == "POST":
            p = an_danh.file_bang(str(self._doc_body().get("ma_hoi_thoai") or ""))
            os.startfile(p if os.path.isfile(p) else an_danh.thu_muc())
            return self.gui_json({"ok": True, "co_file": os.path.isfile(p)})

        # --- dọn dung lượng ---
        if ten == "don-dep" or ten.startswith("don-dep/"):
            return self._api_don_dep(pt, ten[8:])

        # --- skill ---
        if ten == "skills" or ten.startswith("skills/"):
            return self._api_skill(pt, ten[7:])

        # --- model online (OpenRouter) ---
        if ten.startswith("openrouter/"):
            return self._api_openrouter(pt, ten[11:])

        # --- model ---
        if ten == "models" and pt == "GET":
            return self.gui_json(goi_ollama("GET", "/api/tags", timeout=10))
        if ten == "show" and pt == "POST":
            d = self._doc_body()
            if openrouter.la_model_online(d.get("model")):
                return self.gui_json(openrouter.thong_tin(d["model"]))
            kq = goi_ollama("POST", "/api/show", {"model": d.get("model", "")}, timeout=20)
            return self.gui_json({
                "capabilities": kq.get("capabilities") or [],
                "details": kq.get("details") or {},
            })
        if ten == "chat" and pt == "POST":
            d = self._doc_body()
            if openrouter.la_model_online(d.get("model")):
                return openrouter.chuyen_tiep_chat(self, d, chuan_bi_an_danh(d))
            d.pop("ma_hoi_thoai", None)   # chỉ dùng cho proxy ẩn danh, không gửi cho Ollama
            if d.get("model"):
                TrangThai.model_da_dung.add(d["model"])
            d["stream"] = True
            return self.chuyen_tiep_stream("/api/chat", d)
        if ten == "pull" and pt == "POST":
            d = self._doc_body()
            return self.chuyen_tiep_stream("/api/pull", {"model": d.get("model", ""), "stream": True})
        if ten == "unload" and pt == "POST":  # gỡ model khỏi RAM (khi người dùng đổi sang model khác)
            ten_model = self._doc_body().get("model", "")
            if ten_model and not openrouter.la_model_online(ten_model):
                goi_ollama("POST", "/api/generate", {"model": ten_model, "keep_alive": 0}, timeout=15)
                TrangThai.model_da_dung.discard(ten_model)
            return self.gui_json({"ok": True})
        if ten == "delete-model" and pt == "POST":
            d = self._doc_body()
            goi_ollama("DELETE", "/api/delete", {"model": d.get("model", "")}, timeout=30)
            return self.gui_json({"ok": True})

        # --- thư mục dự án ---
        if ten.startswith("ws"):
            return self._api_du_an(pt, ten)

        # --- cài đặt ---
        if ten == "settings":
            if pt == "GET":
                return self.gui_json(doc_cai_dat())
            if pt == "PUT":
                d = self._doc_body()
                cd = doc_cai_dat()
                cd.update({k: v for k, v in d.items() if k in CAI_DAT_MAC_DINH and k != "thu_muc_du_an"})
                chuan_hoa_cai_dat_agent(cd)
                ghi_json_an_toan(FILE_CAI_DAT, cd)
                return self.gui_json(cd)

        # --- hội thoại ---
        if ten == "convs" and pt == "GET":
            return self.gui_json(ds_hoi_thoai())
        if ten.startswith("convs/"):
            ma = ten[6:]
            try:
                duong_dan = file_hoi_thoai(ma)
            except ValueError as e:
                raise LoiYeuCau(400, str(e))
            if pt == "GET":
                if not os.path.isfile(duong_dan):
                    raise LoiYeuCau(404, "Không tìm thấy cuộc trò chuyện")
                with open(duong_dan, encoding="utf-8") as f:
                    return self.gui_json(json.load(f))
            if pt == "PUT":
                d = self._doc_body()
                d["id"] = ma
                ghi_json_an_toan(duong_dan, d)
                return self.gui_json({"ok": True})
            if pt == "DELETE":
                if os.path.isfile(duong_dan):
                    os.remove(duong_dan)
                an_danh.xoa_bang(ma)   # bảng biến ẩn danh của cuộc trò chuyện này
                return self.gui_json({"ok": True})

        raise LoiYeuCau(404, "API không tồn tại: " + ten)

    def _api_don_dep(self, pt, ten):
        def so_ngay(gt):
            try:
                return max(0, int(gt or 0))
            except (TypeError, ValueError):
                raise LoiYeuCau(400, "Số ngày không hợp lệ")
        if ten == "" and pt == "GET":
            return self.gui_json(don_dep.thong_ke())
        if ten == "" and pt == "POST":
            kq = don_dep.don(self._doc_body().get("muc") or [])
            ghi_log("Dọn dung lượng:", kq["so_file"], "file,", kq["byte"], "byte")
            return self.gui_json(kq)
        if ten == "hoi-thoai":
            if pt == "GET":
                tham_so = dict(x.split("=", 1) for x in (self.path.split("?", 1) + [""])[1].split("&") if "=" in x)
                tru = [urllib.parse.unquote(x) for x in tham_so.get("tru", "").split(",") if x]
                return self.gui_json(don_dep.thong_ke_hoi_thoai(THU_MUC_HOI_THOAI, so_ngay(tham_so.get("ngay")), tru))
            if pt == "POST":
                d = self._doc_body()
                kq = don_dep.xoa_hoi_thoai(THU_MUC_HOI_THOAI, so_ngay(d.get("ngay")), d.get("tru") or [])
                ghi_log("Xóa cuộc trò chuyện:", kq["so"], "cuộc")
                return self.gui_json(kq)
        raise LoiYeuCau(404, "Không tìm thấy")

    def _api_skill(self, pt, ten):
        cd = doc_cai_dat()
        try:
            if ten == "" and pt == "GET":
                return self.gui_json({"skills": skills.danh_sach(cd), "thu_muc": skills.cac_thu_muc(cd)})
            if ten == "doc" and pt == "POST":
                return self.gui_json(skills.doc_skill(cd, str(self._doc_body().get("ten") or "")))
            if ten == "file" and pt == "POST":
                d = self._doc_body()
                return self.gui_json(skills.doc_file(cd, str(d.get("ten") or ""), d.get("duong_dan")))
            if ten == "mo" and pt == "POST":  # mở thư mục skills/ trong Explorer
                os.startfile(skills.thu_muc_chinh())
                return self.gui_json({"ok": True})
        except ValueError as e:
            raise LoiYeuCau(400, str(e))
        raise LoiYeuCau(404, "Không tìm thấy")

    def _api_openrouter(self, pt, ten):
        if ten == "models" and pt == "GET":
            lam_moi = "moi=1" in (self.path.split("?", 1)[1] if "?" in self.path else "")
            try:
                ds = openrouter.danh_sach_model(lam_moi)
                loi = ""
            except Exception as e:
                ds, loi = [], f"Không lấy được danh sách model của OpenRouter ({e}). Máy có Internet không?"
            return self.gui_json(dict(openrouter.trang_thai_key(), models=ds, khac=openrouter.danh_sach_khac(), loi=loi))
        if ten == "key":
            if pt == "GET":
                return self.gui_json(openrouter.trang_thai_key())
            if pt == "PUT":
                try:
                    openrouter.ghi_key(self._doc_body().get("key", ""))
                except ValueError as e:
                    raise LoiYeuCau(400, str(e))
                return self.gui_json(openrouter.trang_thai_key())
        raise LoiYeuCau(404, "Không tìm thấy")

    def _api_du_an(self, pt, ten):
        if ten == "ws" and pt == "GET":  # thông tin thư mục + danh sách file
            goc = doc_cai_dat().get("thu_muc_du_an") or ""
            if not goc:
                return self.gui_json({"goc": ""})
            if not os.path.isdir(goc):
                return self.gui_json({"goc": goc, "loi": "Thư mục không còn tồn tại"})
            ds, bi_cat = liet_ke_file(os.path.realpath(goc))
            return self.gui_json({"goc": goc, "ten": os.path.basename(goc.rstrip("\\/")) or goc,
                                  "files": ds, "bi_cat": bi_cat})
        if pt != "POST":
            raise LoiYeuCau(405, "Phương thức không hợp lệ")
        d = self._doc_body()
        if ten == "ws/chon":
            duong_dan = (d.get("duong_dan") or "").strip().strip('"')
            if not duong_dan:
                try:
                    duong_dan = hop_thoai_chon_thu_muc(doc_cai_dat().get("thu_muc_du_an"))
                except ImportError:
                    raise LoiYeuCau(501, "khong_co_hop_thoai")
                if not duong_dan:
                    return self.gui_json({"huy": True})
            duong_dan = os.path.abspath(os.path.expanduser(duong_dan))
            if not os.path.isdir(duong_dan):
                raise LoiYeuCau(400, "Không tìm thấy thư mục: " + duong_dan)
            cd = doc_cai_dat()
            cd["thu_muc_du_an"] = duong_dan
            ghi_json_an_toan(FILE_CAI_DAT, cd)
            ghi_log("Chọn thư mục dự án:", duong_dan)
            return self.gui_json({"goc": duong_dan})
        if ten == "ws/bo":
            cd = doc_cai_dat()
            cd["thu_muc_du_an"] = ""
            ghi_json_an_toan(FILE_CAI_DAT, cd)
            return self.gui_json({"ok": True})
        if ten == "ws/mo":  # mở thư mục dự án trong Explorer
            os.startfile(goc_du_an())
            return self.gui_json({"ok": True})

        goc = goc_du_an()
        if ten == "ws/doc":
            p = duong_dan_trong_du_an(goc, d.get("duong_dan"))
            if not os.path.isfile(p):
                raise LoiYeuCau(404, "Không có file: " + d.get("duong_dan", ""))
            kq = doc_van_ban(p)
            kq["duong_dan"] = os.path.relpath(p, goc).replace(os.sep, "/")
            return self.gui_json(kq)
        if ten == "ws/ghi":
            return self.gui_json(ghi_van_ban(goc, d.get("duong_dan"), d.get("noi_dung", ""), d.get("sha_cu")))
        if ten == "ws/hoantac":
            return self.gui_json(hoan_tac(d.get("sao_luu")))
        if ten == "ws/tim":
            kq, bi_cat = tim_trong_du_an(goc, d.get("tu_khoa"))
            return self.gui_json({"ket_qua": kq, "bi_cat": bi_cat})
        raise LoiYeuCau(404, "API không tồn tại: " + ten)


class MayChu(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False  # trên Windows, reuse cho phép 2 app chiếm cùng cổng -> tắt


# ---------------------------------------------------------------------------
# Cửa sổ app (Edge/Chrome ở chế độ --app) và tự tắt khi đóng cửa sổ
# ---------------------------------------------------------------------------
def tim_trinh_duyet():
    pf86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
    pf = os.environ.get("ProgramFiles", r"C:\Program Files")
    lad = os.environ.get("LOCALAPPDATA", "")
    for p in (
        os.path.join(pf86, "Microsoft", "Edge", "Application", "msedge.exe"),
        os.path.join(pf, "Microsoft", "Edge", "Application", "msedge.exe"),
        os.path.join(pf, "Google", "Chrome", "Application", "chrome.exe"),
        os.path.join(pf86, "Google", "Chrome", "Application", "chrome.exe"),
        os.path.join(lad, "Google", "Chrome", "Application", "chrome.exe"),
    ):
        if p and os.path.isfile(p):
            return p
    return None


def mo_cua_so(cong):
    url = f"http://127.0.0.1:{cong}/"
    exe = tim_trinh_duyet()
    if exe:
        subprocess.Popen([exe, f"--app={url}", "--window-size=1200,840"], close_fds=True)
    else:
        webbrowser.open(url)


def app_dang_chay(cong):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{cong}/api/hello", timeout=1.5) as r:
            return json.load(r).get("app") == "qwen-offline"
    except Exception:
        return False


def canh_gac(may_chu):
    """Tự tắt server khi cửa sổ app đã đóng (không còn tín hiệu ping)."""
    while True:
        time.sleep(2)
        bay_gio = time.time()
        ping = TrangThai.lan_ping_cuoi
        if ping is None:
            if bay_gio - TrangThai.luc_bat_dau > 180:
                ghi_log("Không thấy cửa sổ app kết nối sau 3 phút -> tắt")
                break
            continue
        bye = TrangThai.luc_bye
        if bye and bye >= ping and bay_gio - bye > 6:
            ghi_log("Cửa sổ app đã đóng -> tắt")
            break
        if bay_gio - ping > 240:
            ghi_log("Mất tín hiệu từ cửa sổ app quá 4 phút -> tắt")
            break
    if doc_cai_dat().get("giai_phong_ram", True):
        giai_phong_ram()
    may_chu.shutdown()


# ---------------------------------------------------------------------------
# Tạo icon (.ico) và shortcut
# ---------------------------------------------------------------------------
def _png(kich_thuoc, mau_diem):
    import struct
    import zlib
    dong = bytearray()
    for y in range(kich_thuoc):
        dong.append(0)
        for x in range(kich_thuoc):
            dong.extend(mau_diem(x, y, kich_thuoc))

    def khoi(loai, d):
        return struct.pack(">I", len(d)) + loai + d + struct.pack(">I", zlib.crc32(loai + d) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n"
            + khoi(b"IHDR", struct.pack(">IIBBBBB", kich_thuoc, kich_thuoc, 8, 6, 0, 0, 0))
            + khoi(b"IDAT", zlib.compress(bytes(dong), 9))
            + khoi(b"IEND", b""))


def _diem_icon(x, y, n):
    """Ô vuông bo góc màu tím + bong bóng chat trắng có 3 chấm. Khử răng cưa 3x3."""
    def hop_bo_goc(u, v, x0, y0, x1, y1, r):
        cx = min(max(u, x0 + r), x1 - r)
        cy = min(max(v, y0 + r), y1 - r)
        return (u - cx) ** 2 + (v - cy) ** 2 <= r * r and x0 <= u <= x1 and y0 <= v <= y1

    def trong_tam_giac(u, v, a, b, c):
        def s(p1, p2, p3):
            return (p1[0] - p3[0]) * (p2[1] - p3[1]) - (p2[0] - p3[0]) * (p1[1] - p3[1])
        d1, d2, d3 = s((u, v), a, b), s((u, v), b, c), s((u, v), c, a)
        return not ((d1 < 0 or d2 < 0 or d3 < 0) and (d1 > 0 or d2 > 0 or d3 > 0))

    tong = [0.0, 0.0, 0.0, 0.0]
    for sy in range(3):
        for sx in range(3):
            u = (x + (sx + 0.5) / 3) / n
            v = (y + (sy + 0.5) / 3) / n
            if not hop_bo_goc(u, v, 0.02, 0.02, 0.98, 0.98, 0.22):
                continue
            # nền gradient tím -> chàm
            r, g, b = 124 + (79 - 124) * v, 58 + (70 - 58) * v, 237 + (229 - 237) * v
            bong = (hop_bo_goc(u, v, 0.18, 0.22, 0.82, 0.68, 0.13)
                    or trong_tam_giac(u, v, (0.28, 0.6), (0.48, 0.6), (0.24, 0.82)))
            if bong:
                r, g, b = 255, 255, 255
                for cx in (0.34, 0.5, 0.66):
                    if (u - cx) ** 2 + (v - 0.45) ** 2 <= 0.055 ** 2:
                        r, g, b = 109, 64, 233
            tong[0] += r
            tong[1] += g
            tong[2] += b
            tong[3] += 255
    so_mau = tong[3] / 255
    if so_mau == 0:
        return (0, 0, 0, 0)
    return (int(tong[0] / so_mau), int(tong[1] / so_mau), int(tong[2] / so_mau), int(tong[3] / 9))


def tao_icon(duong_dan):
    import struct
    kich_thuocs = [256, 48, 32, 16]
    anh = [_png(k, _diem_icon) for k in kich_thuocs]
    dau = struct.pack("<HHH", 0, 1, len(anh))
    vi_tri = 6 + 16 * len(anh)
    muc_luc = b""
    for k, png in zip(kich_thuocs, anh):
        muc_luc += struct.pack("<BBBBHHII", k % 256, k % 256, 0, 0, 1, 32, len(png), vi_tri)
        vi_tri += len(png)
    with open(duong_dan, "wb") as f:
        f.write(dau + muc_luc + b"".join(anh))


def tao_shortcut():
    if not os.path.isfile(FILE_ICON):
        tao_icon(FILE_ICON)
    pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    if not os.path.isfile(pythonw):
        pythonw = sys.executable
    env = dict(os.environ,
               QO_TARGET=pythonw,
               QO_ARGS=f'"{os.path.join(THU_MUC, "app.py")}"',
               QO_DIR=THU_MUC,
               QO_ICON=FILE_ICON,
               QO_TEN=TEN_APP)
    script = (
        "$ws = New-Object -ComObject WScript.Shell; "
        "foreach ($thuMuc in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))) { "
        "  $p = Join-Path $thuMuc ($env:QO_TEN + '.lnk'); "
        "  $s = $ws.CreateShortcut($p); $s.TargetPath = $env:QO_TARGET; $s.Arguments = $env:QO_ARGS; "
        "  $s.WorkingDirectory = $env:QO_DIR; $s.IconLocation = $env:QO_ICON; "
        "  $s.Description = 'Tro ly AI offline (Ollama + Qwen)'; $s.Save(); Write-Output $p }"
    )
    kq = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
                        env=env, capture_output=True, text=True)
    if kq.returncode == 0:
        print("Đã tạo shortcut:")
        print(kq.stdout.strip())
    else:
        print("Lỗi khi tạo shortcut:", kq.stderr.strip())
    return kq.returncode


# ---------------------------------------------------------------------------
def main():
    if "--shortcut" in sys.argv:
        sys.exit(tao_shortcut())
    che_do_dev = "--dev" in sys.argv
    mo_giao_dien = "--khong-mo-cua-so" not in sys.argv  # dùng khi kiểm thử tự động

    # Đã có app đang chạy -> chỉ mở thêm cửa sổ
    if not che_do_dev and mo_giao_dien and app_dang_chay(CONG_MAC_DINH):
        mo_cua_so(CONG_MAC_DINH)
        return

    try:
        may_chu = MayChu(("127.0.0.1", CONG_MAC_DINH), XuLy)
    except OSError:
        may_chu = MayChu(("127.0.0.1", 0), XuLy)  # cổng bận -> lấy cổng trống bất kỳ
    cong = may_chu.server_address[1]
    ghi_log(f"{TEN_APP} {PHIEN_BAN} chạy tại http://127.0.0.1:{cong}/  (Ollama: {OLLAMA})")

    global agent_core
    try:  # Agent lỗi không được làm sập app
        from agent import core as agent_core
        agent_core.khoi_tao(THU_MUC, OLLAMA, doc_cai_dat, ghi_log)
        if agent_api is not None:
            agent_api.core = agent_core  # chỉ giao core cho API khi đã khởi tạo xong
    except Exception:
        agent_core = None
        ghi_log("LOI: không khởi tạo được Agent (app vẫn chạy bình thường):", traceback.format_exc())

    threading.Thread(target=khoi_dong_ollama, daemon=True).start()
    if not che_do_dev:
        threading.Thread(target=canh_gac, args=(may_chu,), daemon=True).start()
        if mo_giao_dien:
            mo_cua_so(cong)
    try:
        may_chu.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        if agent_core is not None:
            try:
                agent_core.dung_tat_ca()  # dừng mọi run đang chạy
            except Exception as e:
                ghi_log("Không dừng được Agent:", e)
        may_chu.server_close()
        ghi_log("Đã tắt")


if __name__ == "__main__":
    main()
