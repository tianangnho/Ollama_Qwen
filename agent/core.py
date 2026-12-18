# -*- coding: utf-8 -*-
"""
Lõi Agent (kiểu AutoGPT) của Qwen Offline - xem DESIGN_AGENT.md mục 6 và 12.1.

- Registry tool: nạp từ agent/tools_*.py (mỗi module có lay_tools()), cộng 2 tool tích hợp hoan_thanh, hoi_lai.
- Vòng lặp: mục tiêu -> model (Ollama /api/chat, stream, tool-calling) chọn tool -> kiểm tra an toàn
  (safety.kiem_tra) -> chờ người dùng duyệt nếu cần -> chạy -> đưa kết quả lại cho model -> lặp đến khi xong.
- Mỗi lần chạy (run) chạy trong một luồng nền, phát sự kiện (có seq) để giao diện long-poll,
  và lưu hồ sơ vào data/agent/runs/<run_id>.json.
- Chỉ cho 1 run chạy cùng lúc (máy CPU yếu).

Chỉ dùng thư viện chuẩn.
"""
import importlib
import importlib.util
import json
import os
import queue
import random
import re
import socket
import string
import sys
import threading
import time
import traceback
import urllib.error
import urllib.request

from agent.kieu import CAC_NHOM, NHOM_DOC, NHOM_GHI, Ctx, LoiTool, ToolDef, loi, ok

# ---------------------------------------------------------------------------
# Hằng số
# ---------------------------------------------------------------------------
CHAT_TOOLS = ["tao_docx", "doc_docx", "tao_xlsx", "doc_xlsx", "sua_xlsx", "tao_pdf", "doc_pdf",
              "ghi_file", "doc_file", "liet_ke_thu_muc",
              "markdown_sang_docx", "markdown_sang_xlsx", "markdown_sang_pdf",
              "ve_bieu_do", "ve_so_do", "ve_hinh"]
# Bộ tool gọn cho model nhỏ (< 6B, mục 13.2): chỉ cần viết markdown
CHAT_TOOLS_GON = ["markdown_sang_docx", "markdown_sang_xlsx", "markdown_sang_pdf"]
MODULE_TOOL = ["tools_file", "tools_exec", "tools_office", "tools_desktop", "tools_markdown",
               "tools_ve"]  # trong gói agent

TOI_DA_SU_KIEN = 2000          # số sự kiện giữ lại mỗi run
TOI_DA_KQ_MODEL = 6000         # ký tự kết quả tool gửi cho model
TOI_DA_KQ_GIAO_DIEN = 1500     # ký tự kết quả tool gửi cho giao diện / lưu trong "buoc"
GOP_DELTA_GIAY = 0.2           # gộp delta suy_nghi/noi_dung mỗi >= 200ms
NUM_CTX_TOI_THIEU = 8192
TY_LE_THU_GON = 0.7            # vượt 70% num_ctx thì lược kết quả tool cũ
GIU_KQ_TOOL_GAN_NHAT = 4
CHU_DA_LUOC = "[kết quả cũ đã lược]"
LAP_CANH_BAO = 3
LAP_DUNG = 5
TIMEOUT_OLLAMA = 900
CHO_THU_LAI_GIAY = 2.0

TRANG_THAI_DANG = ("dang_chay", "cho_duyet", "cho_tra_loi")
MA_RUN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
MA_TEN_TOOL = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
RE_TOOL_CALL = re.compile(r"<tool_call>\s*(.*?)\s*(?:</tool_call>|$)", re.S)
RE_THINK = re.compile(r"<think>.*?(?:</think>|$)", re.S)

CANH_BAO_LAP = "Bạn đang lặp lại. Đổi cách khác hoặc gọi hoan_thanh/hoi_lai."


# ---------------------------------------------------------------------------
# Trạng thái module (khoi_tao đặt giá trị)
# ---------------------------------------------------------------------------
_khoa = threading.RLock()
_da_khoi_tao = False
_thu_muc_app = ""
_thu_muc_agent = ""     # data/agent
_thu_muc_runs = ""      # data/agent/runs
_thu_muc_ws = ""        # data/agent_ws
_ollama = "http://127.0.0.1:11434"
_ham_doc_cai_dat = lambda: {}   # noqa: E731
_ham_ghi_log = None
_safety = None          # module agent.safety (hoặc bản dự phòng / bản giả khi test)
_tools = {}             # ten -> ToolDef
_runs = {}              # run_id -> _Run (đang chạy + vài run mới xong)
_cache_ds_run = {}      # đường dẫn file -> (mtime, tóm tắt) cho ds_run
_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # Ollama ở máy này: bỏ qua proxy


class _DaDung(Exception):
    """Người dùng bấm Dừng."""


class _LoiOllama(Exception):
    """Lỗi khi gọi Ollama (đã thử lại nếu là lỗi mạng)."""


class _LoiMang(Exception):
    """Lỗi kết nối trước khi nhận được dữ liệu -> được thử lại."""


def _log(*noi_dung):
    try:
        if _ham_ghi_log:
            _ham_ghi_log("[agent]", *noi_dung)
    except Exception:
        pass


def _rut_gon(chu, toi_da):
    """Cắt giữ đầu + cuối, chèn '[... lược N ký tự ...]'."""
    chu = "" if chu is None else str(chu)
    if len(chu) <= toi_da:
        return chu
    dau = max(toi_da * 2 // 5, 1)
    cuoi = max(toi_da - dau - 40, 0)
    bo = len(chu) - dau - cuoi
    return chu[:dau] + f"\n[... lược {bo} ký tự ...]\n" + (chu[-cuoi:] if cuoi else "")


def _ghi_json(duong_dan, du_lieu):
    """Ghi tạm rồi đổi tên. Thử lại vài lần nếu Windows đang khóa file (đang có người đọc)."""
    tam = duong_dan + ".tmp"
    with open(tam, "w", encoding="utf-8") as f:
        json.dump(du_lieu, f, ensure_ascii=False, indent=1, default=str)
    for lan in range(10):
        try:
            os.replace(tam, duong_dan)
            return
        except PermissionError:
            if lan == 9:
                raise
            time.sleep(0.05)


def _doc_json(duong_dan):
    with open(duong_dan, encoding="utf-8") as f:
        return json.load(f)


def _cai_dat():
    try:
        cd = _ham_doc_cai_dat() or {}
        return dict(cd)
    except Exception as e:
        _log("Không đọc được cài đặt:", e)
        return {}


# ---------------------------------------------------------------------------
# An toàn: dùng agent/safety.py; nếu module đó lỗi thì dùng bản dự phòng chặt hơn
# ---------------------------------------------------------------------------
class _SafetyDuPhong:
    """Bản tạm khi agent/safety.py không nạp được: mọi chay/dieu_khien đều phải duyệt (không tự duyệt)."""

    @staticmethod
    def duong_dan_an_toan(goc, p, *, ghi=False):
        goc_t = os.path.realpath(goc)
        if not isinstance(p, str) or not p.strip() or "\x00" in p:
            raise LoiTool("Đường dẫn không hợp lệ", ma="tham_so")
        p = p.strip()
        if p.startswith("\\\\") or p.startswith("//"):
            raise LoiTool("Không được dùng đường dẫn mạng (UNC): " + p, ma="bi_cam")
        dd = os.path.realpath(os.path.join(goc_t, p))
        try:
            chung = os.path.commonpath([os.path.normcase(goc_t), os.path.normcase(dd)])
        except ValueError:
            chung = ""
        if chung != os.path.normcase(goc_t):
            raise LoiTool("Đường dẫn nằm ngoài thư mục làm việc: " + p, ma="bi_cam")
        if ".git" in [x.lower() for x in os.path.relpath(dd, goc_t).split(os.sep)]:
            raise LoiTool("Không được đụng vào thư mục .git", ma="bi_cam")
        return dd

    @classmethod
    def kiem_tra(cls, tool, args, ctx):
        if tool.nhom == NHOM_DOC:
            return {"hanh_dong": "cho_phep", "ly_do": ""}
        if tool.nhom == NHOM_GHI:
            p = args.get("duong_dan")
            try:
                if isinstance(p, str):
                    cls.duong_dan_an_toan(ctx.goc, p, ghi=True)
                    return {"hanh_dong": "cho_phep", "ly_do": ""}
            except LoiTool:
                pass
            return {"hanh_dong": "can_duyet", "ly_do": "Ghi file (không xác định được đường dẫn): " + tool.ten}
        return {"hanh_dong": "can_duyet",
                "ly_do": f"Chạy '{tool.ten}' trên máy bạn: " + _rut_gon(json.dumps(args, ensure_ascii=False), 300)}

    @staticmethod
    def audit(run_id, su_kien):
        try:
            if _thu_muc_agent:
                d = dict(su_kien)
                d.setdefault("run_id", run_id)
                with open(os.path.join(_thu_muc_agent, "audit.log"), "a", encoding="utf-8") as f:
                    f.write(json.dumps(d, ensure_ascii=False, default=str) + "\n")
        except Exception:
            pass

    @staticmethod
    def rut_gon(chu, toi_da):
        return _rut_gon(chu, toi_da)


def _lay_safety():
    global _safety
    if _safety is None:
        try:
            from agent import safety as s
            _safety = s
        except Exception as e:
            _log("Không nạp được agent/safety.py, dùng bản dự phòng:", e)
            _safety = _SafetyDuPhong
    return _safety


def _kiem_tra(td, args, ctx):
    try:
        kq = _lay_safety().kiem_tra(td, args, ctx) or {}
        hd = kq.get("hanh_dong")
        if hd not in ("cho_phep", "can_duyet", "cam"):
            hd = "can_duyet"
        return {"hanh_dong": hd, "ly_do": str(kq.get("ly_do") or ""), "bat_buoc": bool(kq.get("bat_buoc"))}
    except Exception as e:
        _log("safety.kiem_tra lỗi:", traceback.format_exc())
        return {"hanh_dong": "can_duyet", "ly_do": f"Không kiểm tra được an toàn ({e}). Cần bạn duyệt."}


def _audit(run_id, su_kien):
    try:
        _lay_safety().audit(run_id, su_kien)
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Registry tool
# ---------------------------------------------------------------------------
def _ham_khong(args, ctx):
    return loi("Tool tích hợp được core xử lý trực tiếp")


TOOL_HOAN_THANH = ToolDef(
    ten="hoan_thanh",
    mo_ta="Gọi khi đã hoàn thành mục tiêu: tóm tắt ngắn kết quả và liệt kê các file đã tạo.",
    tham_so={"type": "object",
             "properties": {"tom_tat": {"type": "string", "description": "Tóm tắt ngắn đã làm được gì"},
                            "files": {"type": "array", "items": {"type": "string"},
                                      "description": "Các file đã tạo (đường dẫn tương đối thư mục làm việc)"}},
             "required": ["tom_tat"]},
    nhom=NHOM_DOC, ham=_ham_khong)
TOOL_HOI_LAI = ToolDef(
    ten="hoi_lai",
    mo_ta="Hỏi lại người dùng khi thiếu thông tin hoặc không chắc chắn; chờ người dùng trả lời.",
    tham_so={"type": "object",
             "properties": {"cau_hoi": {"type": "string", "description": "Câu hỏi cho người dùng"}},
             "required": ["cau_hoi"]},
    nhom=NHOM_DOC, ham=_ham_khong)
TOOL_TICH_HOP = {TOOL_HOAN_THANH.ten: TOOL_HOAN_THANH, TOOL_HOI_LAI.ten: TOOL_HOI_LAI}

SCHEMA_GIAO_AGENT = {
    "type": "function",
    "function": {
        "name": "giao_agent",
        "description": ("Giao việc phức tạp (nhiều bước, chạy script, điều khiển phần mềm khác, vẽ biểu đồ / "
                        "sơ đồ / hình ảnh) cho Agent"),
        "parameters": {"type": "object",
                       "properties": {"muc_tieu": {"type": "string",
                                                   "description": "Mục tiêu đầy đủ, rõ ràng cho Agent"}},
                       "required": ["muc_tieu"]},
    },
}
SCHEMA_GIAO_AGENT_GON = {   # bản mô tả ngắn + ví dụ cho model nhỏ (mục 13.2)
    "type": "function",
    "function": {
        "name": "giao_agent",
        "description": ("Giao việc nhiều bước (chạy lệnh, chạy script, điều khiển phần mềm khác, vẽ biểu đồ / sơ đồ / "
                        "hình ảnh) cho Agent. Ví dụ: {\"muc_tieu\": \"Vẽ biểu đồ cột doanh thu T1=12, T2=18, T3=9 "
                        "ra file doanh_thu.png\"}"),
        "parameters": {"type": "object",
                       "properties": {"muc_tieu": {"type": "string", "description": "Việc cần làm, viết rõ ràng"}},
                       "required": ["muc_tieu"]},
    },
}


def dang_ky_tool(ds):
    """Thêm tool vào registry (khoi_tao gọi; test cũng dùng). Tool sai/trùng tên -> ghi log, bỏ qua.
    Trả số tool đã thêm."""
    so = 0
    with _khoa:
        for td in ds or []:
            if not isinstance(td, ToolDef):
                _log("Bỏ qua tool không phải ToolDef:", repr(td)[:100])
                continue
            if not MA_TEN_TOOL.match(td.ten or "") or td.ten in TOOL_TICH_HOP or td.nhom not in CAC_NHOM \
                    or not callable(td.ham) or not isinstance(td.tham_so, dict):
                _log("Bỏ qua tool sai định dạng:", td.ten, td.nhom)
                continue
            if td.ten in _tools:
                _log("Bỏ qua tool trùng tên:", td.ten)
                continue
            _tools[td.ten] = td
            so += 1
    return so


def _them_sys_path():
    try:
        from agent import deps
        deps.them_vao_sys_path()
        return
    except Exception:
        pass
    if _thu_muc_app:
        tv = os.path.join(_thu_muc_app, "thu_vien")
        if os.path.isdir(tv) and tv not in sys.path:
            sys.path.insert(0, tv)


def _co_module(ten):
    if ten in sys.modules:
        return True
    try:
        return importlib.util.find_spec(ten) is not None
    except (ImportError, ValueError, AttributeError):
        return False


def _thieu(td):
    return [m for m in (td.thu_vien or []) if not _co_module(m)]


def _lam_moi_thu_vien():
    """Thư viện có thể vừa được cài (deps.cai) -> thêm sys.path và xóa cache tìm module."""
    _them_sys_path()
    importlib.invalidate_caches()


def _tools_san_sang():
    with _khoa:
        ds = list(_tools.values())
    return [td for td in ds if not _thieu(td)]


def ds_tool():
    _lam_moi_thu_vien()
    with _khoa:
        ds = list(_tools.values())
    kq = []
    for td in ds + [TOOL_HOAN_THANH, TOOL_HOI_LAI]:
        thieu = _thieu(td)
        kq.append({"ten": td.ten, "mo_ta": td.mo_ta, "nhom": td.nhom, "tham_so": td.tham_so,
                   "san_sang": not thieu, "thieu": thieu})
    return kq


def ds_tool_chat(gon=False):
    """Schema Ollama của các tool CHAT_TOOLS đang sẵn sàng + tool ảo giao_agent (mục 12.1).
    gon=True (model nhỏ, mục 13.2): chỉ 3 tool markdown_sang_* + giao_agent bản mô tả ngắn."""
    _lam_moi_thu_vien()
    kq = []
    with _khoa:
        tools = dict(_tools)
    for ten in (CHAT_TOOLS_GON if gon else CHAT_TOOLS):
        td = tools.get(ten)
        if td is not None and not _thieu(td):
            kq.append(td.schema_ollama())
    kq.append(json.loads(json.dumps(SCHEMA_GIAO_AGENT_GON if gon else SCHEMA_GIAO_AGENT)))
    return kq


# ---------------------------------------------------------------------------
# Khởi tạo
# ---------------------------------------------------------------------------
def khoi_tao(thu_muc_app, ollama_url, doc_cai_dat, ghi_log):
    """Gọi 1 lần từ app.main(). Tạo thư mục data/agent..., nạp tool, đánh dấu run dở dang."""
    global _da_khoi_tao, _thu_muc_app, _thu_muc_agent, _thu_muc_runs, _thu_muc_ws
    global _ollama, _ham_doc_cai_dat, _ham_ghi_log, _safety
    _thu_muc_app = os.path.abspath(thu_muc_app)
    _thu_muc_agent = os.path.join(_thu_muc_app, "data", "agent")
    _thu_muc_runs = os.path.join(_thu_muc_agent, "runs")
    _thu_muc_ws = os.path.join(_thu_muc_app, "data", "agent_ws")
    for p in (_thu_muc_runs, os.path.join(_thu_muc_agent, "tmp"), _thu_muc_ws):
        os.makedirs(p, exist_ok=True)
    _ollama = (ollama_url or "http://127.0.0.1:11434").rstrip("/")
    _ham_doc_cai_dat = doc_cai_dat or (lambda: {})
    _ham_ghi_log = ghi_log
    _them_sys_path()
    _safety = None
    _lay_safety()

    with _khoa:
        _tools.clear()
        _cache_ds_run.clear()
    for ten in MODULE_TOOL:
        try:
            mod = importlib.import_module("agent." + ten)
            so = dang_ky_tool(mod.lay_tools())
            _log(f"Đã nạp {so} tool từ agent/{ten}.py")
        except Exception:
            _log(f"Không nạp được agent/{ten}.py (bỏ qua):", traceback.format_exc())
    _sua_run_do_dang()
    _da_khoi_tao = True


def _sua_run_do_dang():
    """Run còn 'đang chạy' trên đĩa lúc khởi động -> app đã tắt giữa chừng -> đánh dấu lỗi."""
    try:
        ten_files = os.listdir(_thu_muc_runs)
    except OSError:
        return
    for ten in ten_files:
        if not ten.endswith(".json"):
            continue
        run_id = ten[:-5]
        with _khoa:
            if run_id in _runs:
                continue
        p = os.path.join(_thu_muc_runs, ten)
        try:
            hs = _doc_json(p)
            if hs.get("trang_thai") not in TRANG_THAI_DANG:
                continue
            bay_gio = time.time()
            hs["trang_thai"] = "loi"
            hs["tom_tat"] = "App tắt giữa chừng"
            hs["luc_ket_thuc"] = bay_gio
            sk = hs.setdefault("su_kien", [])
            seq = max([s.get("seq", 0) for s in sk] or [0]) + 1
            sk.append({"seq": seq, "luc": bay_gio, "loai": "ket_thuc", "ly_do": "loi",
                       "tom_tat": "App tắt giữa chừng", "files": hs.get("files") or []})
            _ghi_json(p, hs)
            _log("Đánh dấu run dở dang là lỗi:", run_id)
        except Exception as e:
            _log("Không sửa được hồ sơ run", ten, e)


# ---------------------------------------------------------------------------
# Một lần chạy
# ---------------------------------------------------------------------------
class _Run:
    def __init__(self, run_id, muc_tieu, model, goc, cai_dat, toi_da_buoc):
        self.run_id = run_id
        self.muc_tieu = muc_tieu
        self.model = model
        self.goc = goc
        self.cai_dat = cai_dat
        self.toi_da_buoc = toi_da_buoc
        self.so_buoc = 0
        self.luc_bat_dau = time.time()
        self.luc_ket_thuc = None
        self.trang_thai = "dang_chay"
        self.tom_tat = ""
        self.files = []
        self.buoc = []
        self.su_kien = []
        self.seq = 0
        self.da_ket_thuc = False
        self.cond = threading.Condition(threading.RLock())
        self.dung = threading.Event()
        self.cho = None          # {"loai": "duyet", "buoc": n, "kq": None|(quyet_dinh, ghi_chu)} | {"loai": "tra_loi", "kq": None|str}
        self.luong = None
        self.khoa_ghi = threading.Lock()

    def phat(self, loai, **truong):
        with self.cond:
            if self.da_ket_thuc:
                return None   # ket_thuc luôn là sự kiện cuối
            self.seq += 1
            sk = {"seq": self.seq, "luc": time.time(), "loai": loai}
            sk.update(truong)
            self.su_kien.append(sk)
            if len(self.su_kien) > TOI_DA_SU_KIEN:   # giữ sự kiện bat_dau + các sự kiện mới nhất
                del self.su_kien[1:len(self.su_kien) - TOI_DA_SU_KIEN + 1]
            self.cond.notify_all()
            return sk

    def them_files(self, files):
        with self.cond:
            for f in files or []:
                if isinstance(f, str) and f:
                    f = f.replace("\\", "/")
                    if f not in self.files:
                        self.files.append(f)

    def tom_tat_ngan(self):
        return {"run_id": self.run_id, "muc_tieu": self.muc_tieu, "luc": self.luc_bat_dau,
                "trang_thai": self.trang_thai, "model": self.model}

    def ho_so(self):
        with self.cond:
            d = {"run_id": self.run_id, "muc_tieu": self.muc_tieu, "model": self.model, "goc": self.goc,
                 "luc_bat_dau": self.luc_bat_dau, "luc_ket_thuc": self.luc_ket_thuc,
                 "trang_thai": self.trang_thai, "tom_tat": self.tom_tat, "files": list(self.files),
                 "toi_da_buoc": self.toi_da_buoc, "buoc": self.buoc, "su_kien": self.su_kien}
            return json.loads(json.dumps(d, ensure_ascii=False, default=str))

    def luu(self):
        try:
            hs = self.ho_so()
            with self.khoa_ghi:
                _ghi_json(os.path.join(_thu_muc_runs, self.run_id + ".json"), hs)
        except Exception as e:
            _log("Không lưu được run", self.run_id, e)


def _tao_run_id():
    chu = string.ascii_lowercase + string.digits
    while True:
        rid = "".join(random.choice(chu) for _ in range(6))
        if rid not in _runs and not os.path.exists(os.path.join(_thu_muc_runs, rid + ".json")) and rid != "chat":
            return rid


def _goc_lam_viec(cd, thu_muc=""):
    tm = (thu_muc or "").strip().strip('"') or str(cd.get("agent_thu_muc") or "").strip().strip('"')
    if not tm:
        os.makedirs(_thu_muc_ws, exist_ok=True)
        return os.path.realpath(_thu_muc_ws)
    tm = os.path.abspath(os.path.expanduser(tm))
    if not os.path.isdir(tm):
        raise ValueError("Không tìm thấy thư mục làm việc: " + tm)
    return os.path.realpath(tm)


def bat_dau(muc_tieu, *, model="", thu_muc="", toi_da_buoc=0):
    """Tạo run, chạy luồng nền, trả run_id."""
    if not isinstance(muc_tieu, str) or not muc_tieu.strip():
        raise ValueError("Mục tiêu đang trống")
    if not _da_khoi_tao:
        raise RuntimeError("Agent chưa được khởi tạo")
    cd = _cai_dat()
    model = (model or "").strip() or str(cd.get("agent_model") or "").strip() or str(cd.get("model") or "").strip()
    if not model:
        raise ValueError("Chưa chọn model")
    if model.startswith("or:"):  # model online OpenRouter: Agent chỉ gọi Ollama trên máy
        raise ValueError("Agent chỉ chạy được với model trên máy (Ollama). Vào ⚙️ Cài đặt → Model cho Agent "
                         "để chọn một model offline như qwen3:8b.")
    goc = _goc_lam_viec(cd, thu_muc)
    try:
        n = int(toi_da_buoc or cd.get("agent_toi_da_buoc") or 20)
    except (TypeError, ValueError):
        raise ValueError("Số bước tối đa không hợp lệ")
    n = max(1, min(n, 100))

    with _khoa:
        for r in _runs.values():
            if not r.da_ket_thuc:
                raise RuntimeError(f"Đang có một lần chạy khác ({r.run_id}). Hãy chờ xong hoặc bấm Dừng.")
        # chỉ giữ vài run đã xong trong bộ nhớ
        xong = sorted((r for r in _runs.values() if r.da_ket_thuc), key=lambda r: r.luc_bat_dau)
        for r in xong[:-5]:
            _runs.pop(r.run_id, None)
        run = _Run(_tao_run_id(), muc_tieu.strip(), model, goc, cd, n)
        _runs[run.run_id] = run
    run.luong = threading.Thread(target=_chay, args=(run,), name="agent-" + run.run_id, daemon=True)
    run.luong.start()
    _log("Bắt đầu run", run.run_id, "model", model, "goc", goc)
    return run.run_id


def _lay_run(run_id):
    if not isinstance(run_id, str) or not MA_RUN.match(run_id):
        raise KeyError("Không tìm thấy lần chạy: " + str(run_id))
    with _khoa:
        r = _runs.get(run_id)
    return r


def su_kien(run_id, tu_seq=0, cho_giay=25.0):
    """Long-poll: (các sự kiện có seq > tu_seq, run_da_ket_thuc)."""
    try:
        tu_seq = int(tu_seq or 0)
        cho_giay = max(0.0, min(float(cho_giay), 60.0))
    except (TypeError, ValueError):
        raise ValueError("Tham số tu/cho_giay không hợp lệ")
    r = _lay_run(run_id)
    if r is None:
        hs = doc_run(run_id)
        return [s for s in hs.get("su_kien") or [] if s.get("seq", 0) > tu_seq], True
    with r.cond:
        r.cond.wait_for(lambda: r.seq > tu_seq or r.da_ket_thuc, timeout=cho_giay)
        return [dict(s) for s in r.su_kien if s["seq"] > tu_seq], r.da_ket_thuc


def duyet(run_id, buoc, quyet_dinh, ghi_chu=""):
    if quyet_dinh not in ("dong_y", "tu_choi"):
        raise ValueError("Quyết định phải là 'dong_y' hoặc 'tu_choi'")
    try:
        buoc = int(buoc)
    except (TypeError, ValueError):
        raise ValueError("Số bước không hợp lệ")
    r = _lay_run(run_id)
    if r is None:
        doc_run(run_id)  # KeyError nếu không có
        raise ValueError("Lần chạy này đã kết thúc")
    with r.cond:
        c = r.cho
        if not c or c["loai"] != "duyet" or c["buoc"] != buoc or c["kq"] is not None:
            raise ValueError(f"Bước {buoc} không ở trạng thái chờ duyệt")
        c["kq"] = (quyet_dinh, str(ghi_chu or "").strip())
        r.cond.notify_all()


def tra_loi(run_id, cau_tra_loi):
    if not isinstance(cau_tra_loi, str):
        raise ValueError("Câu trả lời phải là chuỗi")
    r = _lay_run(run_id)
    if r is None:
        doc_run(run_id)
        raise ValueError("Lần chạy này đã kết thúc")
    with r.cond:
        c = r.cho
        if not c or c["loai"] != "tra_loi" or c["kq"] is not None:
            raise ValueError("Agent không đang chờ câu trả lời")
        c["kq"] = cau_tra_loi
        r.cond.notify_all()


def dung(run_id):
    r = _lay_run(run_id)
    if r is None:
        doc_run(run_id)  # KeyError nếu không có; đã xong thì không cần làm gì
        return
    r.dung.set()
    with r.cond:
        r.cond.notify_all()


def dung_tat_ca():
    """Dừng mọi run (gọi khi app tắt). Không bao giờ raise."""
    try:
        with _khoa:
            ds = list(_runs.values())
        for r in ds:
            try:
                r.dung.set()
                with r.cond:
                    r.cond.notify_all()
            except Exception:
                pass
        han = time.time() + 3.0
        for r in ds:
            try:
                if r.luong and r.luong.is_alive():
                    r.luong.join(max(0.0, han - time.time()))
            except Exception:
                pass
    except Exception:
        pass


def ds_run():
    kq = {}
    try:
        ds = []
        for ten in os.listdir(_thu_muc_runs):
            if ten.endswith(".json"):
                p = os.path.join(_thu_muc_runs, ten)
                try:
                    ds.append((os.path.getmtime(p), p))
                except OSError:
                    pass
        ds.sort(reverse=True)
        for mtime, p in ds[:300]:
            cache = _cache_ds_run.get(p)
            if cache and cache[0] == mtime:
                tt = cache[1]
            else:
                try:
                    hs = _doc_json(p)
                except (OSError, ValueError):
                    continue
                tt = {"run_id": hs.get("run_id") or os.path.basename(p)[:-5], "muc_tieu": hs.get("muc_tieu", ""),
                      "luc": hs.get("luc_bat_dau") or 0, "trang_thai": hs.get("trang_thai", ""),
                      "model": hs.get("model", "")}
                _cache_ds_run[p] = (mtime, tt)
            kq[tt["run_id"]] = dict(tt)
    except OSError:
        pass
    with _khoa:
        for r in _runs.values():
            kq[r.run_id] = r.tom_tat_ngan()
    return sorted(kq.values(), key=lambda x: x.get("luc") or 0, reverse=True)


def doc_run(run_id):
    r = _lay_run(run_id)
    if r is not None:
        return r.ho_so()
    p = os.path.join(_thu_muc_runs, run_id + ".json") if _thu_muc_runs else ""
    if not p or not os.path.isfile(p):
        raise KeyError("Không tìm thấy lần chạy: " + run_id)
    try:
        return _doc_json(p)
    except (OSError, ValueError):
        raise KeyError("Hồ sơ lần chạy bị hỏng: " + run_id)


def duong_dan_file(run_id, p):
    """Đường dẫn tuyệt đối của file kết quả (đi qua safety.duong_dan_an_toan).
    run_id='chat' -> thư mục làm việc hiện hành. p rỗng/'.' -> chính thư mục làm việc.
    Raise KeyError (không có run), LoiTool (ma='bi_cam' nếu ra ngoài thư mục làm việc)."""
    if run_id == "chat":
        goc = _goc_lam_viec(_cai_dat())
    else:
        goc = doc_run(run_id).get("goc") or ""
        if not goc:
            raise KeyError("Lần chạy không có thư mục làm việc: " + run_id)
    p = (p or "").strip() if isinstance(p, str) else p
    if p in ("", ".", "./"):
        return os.path.realpath(goc)
    return _lay_safety().duong_dan_an_toan(goc, p)


# ---------------------------------------------------------------------------
# Gọi Ollama
# ---------------------------------------------------------------------------
def _goi_json(duong_dan, du_lieu, timeout=20):
    req = urllib.request.Request(_ollama + duong_dan, data=json.dumps(du_lieu).encode("utf-8"),
                                 method="POST", headers={"Content-Type": "application/json"})
    with _opener.open(req, timeout=timeout) as r:
        raw = r.read()
    return json.loads(raw) if raw.strip() else {}


def _model_co_tools(model):
    """True nếu model có capability 'tools' (hoặc không biết chắc -> thử tool-calling gốc)."""
    return _thong_tin_model(model)[0]


def _thong_tin_model(model):
    """-> (co_tools, luon_nghi). luon_nghi: model 'thinking' mà template không đọc .Think (vd qwen3:4b bản
    Thinking-2507): think:false không tắt được suy nghĩ, chỉ làm Ollama thôi tách -> suy nghĩ lọt vào content
    (mục 14.1). Với model như vậy Agent gửi think:true để Ollama tách suy nghĩ ra trường thinking."""
    try:
        d = _goi_json("/api/show", {"model": model})
    except Exception:
        return True, False
    caps = d.get("capabilities")
    tpl = d.get("template") or ""
    luon_nghi = bool(caps) and "thinking" in caps and isinstance(tpl, str) and bool(tpl.strip()) \
        and not re.search(r"\.Think\b", tpl)
    if not caps:
        return True, False
    return "tools" in caps, luon_nghi


def tach_suy_nghi(chu):
    """Bóc suy nghĩ lẫn trong content (mục 14.1) -> (suy_nghi, tra_loi). Giống LocChat.tachSuyNghiChat (agent.js):
    - phần trước một </think> "mồ côi" (không có <think> trước nó, không nằm trong `...`): Ollama đặt sẵn <think>
      trong prompt nên model chỉ in thẻ đóng;
    - các khối <think>...</think> ở đầu; khối <think> chưa đóng ở đầu (đang nghĩ / bị cắt)."""
    s = chu or ""
    nghi = []
    i_dong, i_mo = s.find("</think>"), s.find("<think>")
    if i_dong >= 0 and (i_mo < 0 or i_mo > i_dong) and not _trong_backtick(s, i_dong, len("</think>")):
        nghi.append(s[:i_dong])
        s = s[i_dong + len("</think>"):]
    while True:
        m = re.match(r"\s*<think>(.*?)</think>", s, re.S)
        if not m:
            break
        nghi.append(m.group(1))
        s = s[m.end():]
    m = re.match(r"\s*<think>", s)
    if m:
        nghi.append(s[m.end():])
        s = ""
    return "\n\n".join(x.strip() for x in nghi if x.strip()), s.lstrip()


def _trong_backtick(s, i, n):
    return (i > 0 and s[i - 1] == "`") or s[i + n:i + n + 1] == "`"


class _BoTachNghi:
    """Tách suy nghĩ khỏi content khi đang stream: trả phần mới (suy_nghi, noi_dung) sau mỗi mảnh."""
    THE = ("</think>", "<think>")

    def __init__(self):
        self.tho, self.da_nghi, self.da_noi = "", "", ""

    def them(self, manh, het=False):
        self.tho += manh or ""
        s = self.tho
        if not het:
            # giữ lại đuôi có thể là thẻ đang viết dở ("</thi") tới mảnh sau
            for the in self.THE:
                k = next((k for k in range(len(the) - 1, 0, -1) if s.endswith(the[:k])), 0)
                if k:
                    s = s[:-k]
                    break
        nghi, noi = tach_suy_nghi(s)
        moi_nghi, moi_noi = self._moi(self.da_nghi, nghi), self._moi(self.da_noi, noi)
        self.da_nghi, self.da_noi = nghi, noi
        return moi_nghi, moi_noi

    @staticmethod
    def _moi(cu, moi):
        if moi.startswith(cu):
            return moi[len(cu):]
        return moi   # đổi cách hiểu (gặp </think> mồ côi): phát phần mới từ đầu


def _thong_bao_http(e):
    try:
        return json.loads(e.read().decode("utf-8", "replace")).get("error", "")
    except Exception:
        return ""


def _goi_chat(run, body):
    """Gọi /api/chat (stream), phát sự kiện suy_nghi/noi_dung. Trả (content, tool_calls).
    Lỗi mạng (chưa nhận được gì) -> thử lại 1 lần sau 2 giây."""
    for lan in (1, 2):
        try:
            return _goi_chat_mot_lan(run, body)
        except _LoiMang as e:
            if lan == 2:
                raise _LoiOllama(f"Không kết nối được Ollama ({e}). Ollama đã được bật chưa?")
            _log("Lỗi kết nối Ollama, thử lại sau 2 giây:", e)
            if run.dung.wait(CHO_THU_LAI_GIAY):
                raise _DaDung()


def _goi_chat_mot_lan(run, body):
    q = queue.Queue()
    hop = {"resp": None, "bo": False}
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")

    def doc():
        # luồng phụ đọc stream -> luồng run vẫn phản hồi được nút Dừng ngay cả khi model đang nạp/chờ
        try:
            req = urllib.request.Request(_ollama + "/api/chat", data=data, method="POST",
                                         headers={"Content-Type": "application/json"})
            resp = _opener.open(req, timeout=TIMEOUT_OLLAMA)
            hop["resp"] = resp
            with resp:
                while not hop["bo"]:
                    dong = resp.readline()
                    if not dong:
                        break
                    q.put(("dong", dong))
            q.put(("het", None))
        except urllib.error.HTTPError as e:
            q.put(("http", (e.code, _thong_bao_http(e))))
        except Exception as e:
            q.put(("mang", e))

    threading.Thread(target=doc, name="agent-ollama-" + run.run_id, daemon=True).start()
    noi_dung, tool_calls = [], []
    bo_dem = {"suy_nghi": [], "noi_dung": []}
    bo_tach = _BoTachNghi()   # <think> lẫn trong content -> sự kiện suy_nghi (mục 14.1)
    luc_xa = [time.monotonic()]
    nhan_duoc = False

    def tach(manh, het=False):
        nghi, noi = bo_tach.them(manh, het)
        if nghi:
            bo_dem["suy_nghi"].append(nghi)
        if noi:
            bo_dem["noi_dung"].append(noi)

    def xa():
        for loai in ("suy_nghi", "noi_dung"):
            if bo_dem[loai]:
                run.phat(loai, chu="".join(bo_dem[loai]))
                bo_dem[loai].clear()
        luc_xa[0] = time.monotonic()

    try:
        while True:
            if run.dung.is_set():
                raise _DaDung()
            try:
                loai, gt = q.get(timeout=0.2)
            except queue.Empty:
                if time.monotonic() - luc_xa[0] >= GOP_DELTA_GIAY:
                    xa()
                continue
            if loai == "dong":
                nhan_duoc = True
                dong = gt.strip()
                if not dong:
                    continue
                try:
                    d = json.loads(dong.decode("utf-8", "replace"))
                except ValueError:
                    continue
                if not isinstance(d, dict):
                    continue
                if d.get("error"):
                    raise _LoiOllama("Ollama báo lỗi: " + str(d["error"]))
                msg = d.get("message") or {}
                if msg.get("thinking"):
                    bo_dem["suy_nghi"].append(msg["thinking"])
                if msg.get("content"):
                    tach(msg["content"])
                    noi_dung.append(msg["content"])
                if msg.get("tool_calls"):
                    tool_calls.extend(tc for tc in msg["tool_calls"] if isinstance(tc, dict))
                if time.monotonic() - luc_xa[0] >= GOP_DELTA_GIAY:
                    xa()
                if d.get("done"):
                    break
            elif loai == "het":
                break
            elif loai == "http":
                ma, tb = gt
                raise _LoiOllama(f"Ollama báo lỗi HTTP {ma}" + (f": {tb}" if tb else ""))
            elif loai == "mang":
                if nhan_duoc:
                    raise _LoiOllama(f"Mất kết nối với Ollama: {gt}")
                raise _LoiMang(str(gt))
    finally:
        hop["bo"] = True
        r = hop["resp"]
        if r is not None:
            # Không gọi r.close() ở đây: luồng đọc đang giữ khóa của BufferedReader trong readline() nên close()
            # sẽ bị chặn. shutdown socket làm readline() trả về ngay, luồng đọc tự đóng, Ollama ngừng sinh chữ.
            try:
                sock = r.fp.raw._sock
                sock.shutdown(socket.SHUT_RDWR)
            except Exception:
                pass
        tach("", het=True)
        xa()
    return "".join(noi_dung), tool_calls


# ---------------------------------------------------------------------------
# Vòng lặp
# ---------------------------------------------------------------------------
def _prompt_he_thong(goc, tools_du_phong=None):
    dong = [
        "Bạn là Agent tự động chạy offline trên máy tính Windows của người dùng. "
        "Hãy hoàn thành mục tiêu người dùng giao bằng cách gọi các tool.",
        f"Thư mục làm việc: {goc}",
        f"Hôm nay: {time.strftime('%Y-%m-%d')}.",
        "Quy tắc:",
        "- Mỗi lượt chỉ gọi MỘT tool, đọc kết quả rồi mới làm bước tiếp theo.",
        "- Đường dẫn file viết tương đối so với thư mục làm việc; file tạo ra phải nằm trong thư mục làm việc.",
        "- Tool báo lỗi thì đọc kỹ lỗi, sửa tham số hoặc đổi cách khác; đừng lặp lại y hệt.",
        "- Máy chạy Windows: lệnh cmd hoặc PowerShell 5.1 (không dùng && hay ||; PowerShell nối lệnh bằng dấu ;).",
        "- Không chắc hoặc thiếu thông tin thì gọi hoi_lai để hỏi người dùng.",
        "- Xong mục tiêu thì gọi hoan_thanh với tóm tắt ngắn và danh sách file đã tạo.",
        "- Viết tiếng Việt, ngắn gọn.",
    ]
    if tools_du_phong is not None:
        dong += ["",
                 "Cách gọi tool: trả lời bằng đúng một khối",
                 '<tool_call>{"name": "ten_tool", "arguments": {...}}</tool_call>',
                 "rồi dừng lại chờ kết quả. Các tool có (tham số có ? là tùy chọn):"]
        for td in tools_du_phong:
            props = (td.tham_so or {}).get("properties") or {}
            bat_buoc = set((td.tham_so or {}).get("required") or [])
            ts = ", ".join(f"{k}{'' if k in bat_buoc else '?'}:{(v or {}).get('type', 'any')}"
                           for k, v in props.items())
            dong.append(f"- {td.ten}({ts}): {td.mo_ta}")
    return "\n".join(dong)


def _tach_tool_call(content):
    """Giao thức dự phòng: lấy các khối <tool_call>{...}</tool_call> trong nội dung."""
    kq = []
    for m in RE_TOOL_CALL.finditer(content or ""):
        raw = m.group(1).strip()
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw)
        d = None
        for thu in (raw, raw[raw.find("{"):raw.rfind("}") + 1] if "{" in raw else ""):
            try:
                d = json.loads(thu)
                break
            except ValueError:
                continue
        if isinstance(d, dict):
            args = d.get("arguments", d.get("parameters", {}))
            kq.append({"function": {"name": str(d.get("name") or ""), "arguments": args}})
        else:
            kq.append({"function": {"name": "", "arguments": raw[:200]}})
    return kq


def _lam_sach(content):
    chu = RE_THINK.sub("", content or "")
    chu = RE_TOOL_CALL.sub("", chu)
    return chu.strip()


def _doc_tool_call(tc):
    """-> (ten, args: dict, loi_tham_so: str)"""
    fn = tc.get("function") if isinstance(tc.get("function"), dict) else tc
    ten = str(fn.get("name") or "").strip()
    args = fn.get("arguments")
    if args is None or args == "":
        return ten, {}, ""
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            return ten, {}, "Tham số (arguments) không phải JSON hợp lệ: " + args[:200]
    if not isinstance(args, dict):
        return ten, {}, "Tham số (arguments) phải là một object JSON"
    return ten, args, ""


def _thieu_bat_buoc(td, args):
    return [k for k in (td.tham_so or {}).get("required") or [] if k not in args]


def _chuan_hoa_kq(kq):
    if not isinstance(kq, dict):
        return loi("Tool trả về kết quả không hợp lệ (không phải dict)")
    d = dict(kq)
    d["ok"] = bool(d.get("ok"))
    d["ketqua"] = "" if d.get("ketqua") is None else str(d.get("ketqua"))
    d["loi"] = "" if d.get("loi") is None else str(d.get("loi"))
    files = d.get("files") or []
    if not isinstance(files, (list, tuple)):
        files = [files]
    d["files"] = [str(f).replace("\\", "/") for f in files if f]
    if not d["ok"] and not d["loi"]:
        d["loi"] = "Tool báo thất bại"
    return d


def _goi_ham(td, args, ctx):
    try:
        kq = td.ham(args, ctx)
    except LoiTool as e:
        return loi(e.thong_bao, e.ma)
    except Exception as e:
        _log(f"Tool {td.ten} lỗi:", traceback.format_exc())
        return loi(f"Lỗi nội bộ tool: {type(e).__name__}: {e}")
    return _chuan_hoa_kq(kq)


def _chu_cho_model(kq):
    if kq.get("ok"):
        chu = kq.get("ketqua") or "Xong."
        if kq.get("files"):
            chu += "\nFile: " + ", ".join(kq["files"])
    else:
        chu = "LỖI: " + (kq.get("loi") or "không rõ")
    return _rut_gon(chu, TOI_DA_KQ_MODEL)


def _msg_ket_qua(ten, kq, goc_tools):
    chu = _chu_cho_model(kq)
    if goc_tools:
        return {"role": "tool", "tool_name": ten, "content": chu, "_tool": True}
    return {"role": "user", "content": f"[Kết quả tool {ten}]\n{chu}", "_tool": True}


def _uoc_luong_token(messages):
    tong = 0
    for m in messages:
        tong += len(m.get("content") or "")
        if m.get("tool_calls"):
            tong += len(json.dumps(m["tool_calls"], ensure_ascii=False))
    return tong // 3


def _thu_gon(messages, num_ctx):
    """Vượt 70% num_ctx -> thay kết quả tool cũ (trừ 4 gần nhất) bằng CHU_DA_LUOC. Trả True nếu có lược."""
    if _uoc_luong_token(messages) <= TY_LE_THU_GON * num_ctx:
        return False
    chi_so = [i for i, m in enumerate(messages) if m.get("_tool")]
    doi = False
    for i in chi_so[:-GIU_KQ_TOOL_GAN_NHAT] if len(chi_so) > GIU_KQ_TOOL_GAN_NHAT else []:
        m = messages[i]
        moi = CHU_DA_LUOC if m.get("role") == "tool" else m["content"].split("\n", 1)[0] + "\n" + CHU_DA_LUOC
        if m["content"] != moi:
            m["content"] = moi
            doi = True
    return doi


def _chay(run):
    ly_do, tom_tat = "loi", ""
    try:
        ly_do, tom_tat = _vong_lap(run)
    except _DaDung:
        ly_do, tom_tat = "dung", "Người dùng đã dừng Agent."
    except _LoiOllama as e:
        ly_do, tom_tat = "loi", str(e)
        run.phat("loi", thong_bao=str(e))
    except Exception as e:
        _log("Vòng lặp agent lỗi:", traceback.format_exc())
        ly_do, tom_tat = "loi", f"Lỗi vòng lặp agent: {e}"
        run.phat("loi", thong_bao=tom_tat)
    finally:
        if run.dung.is_set() and ly_do not in ("xong",):
            ly_do, tom_tat = "dung", tom_tat if ly_do == "dung" else "Người dùng đã dừng Agent."
        _ket_thuc(run, ly_do, tom_tat)


def _ket_thuc(run, ly_do, tom_tat):
    with run.cond:
        run.trang_thai = ly_do
        run.tom_tat = tom_tat or ""
        run.luc_ket_thuc = time.time()
        run.cho = None
        run.phat("ket_thuc", ly_do=ly_do, tom_tat=run.tom_tat, files=list(run.files))
        run.luu()   # lưu trước khi báo xong (người đang long-poll chỉ chạy tiếp khi ta nhả khóa)
        run.da_ket_thuc = True
        run.cond.notify_all()
    _log("Kết thúc run", run.run_id, ly_do)


def _vong_lap(run):
    run.phat("bat_dau", run_id=run.run_id, muc_tieu=run.muc_tieu, model=run.model, goc=run.goc,
             toi_da_buoc=getattr(run, "toi_da_buoc", 0))
    run.luu()
    goc_tools, luon_nghi = _thong_tin_model(run.model)
    _lam_moi_thu_vien()
    tools = _tools_san_sang() + [TOOL_HOAN_THANH, TOOL_HOI_LAI]
    messages = [{"role": "system", "content": _prompt_he_thong(run.goc, None if goc_tools else tools)},
                {"role": "user", "content": run.muc_tieu}]
    try:
        num_ctx = max(NUM_CTX_TOI_THIEU, int(run.cai_dat.get("num_ctx") or 0))
    except (TypeError, ValueError):
        num_ctx = NUM_CTX_TOI_THIEU
    tuy_chon = {"temperature": 0.2, "num_ctx": num_ctx}
    ky_cuoi, so_lap = None, 0

    while run.so_buoc < run.toi_da_buoc:
        if run.dung.is_set():
            raise _DaDung()
        _thu_gon(messages, num_ctx)
        # think:false để nhanh; model luôn suy nghĩ thì think:true để Ollama tách suy nghĩ khỏi content (mục 14.1)
        body = {"model": run.model, "stream": True, "think": luon_nghi, "options": tuy_chon,
                "messages": [{k: v for k, v in m.items() if not k.startswith("_")} for m in messages]}
        if run.cai_dat.get("keep_alive"):
            ka = run.cai_dat["keep_alive"]
            if isinstance(ka, str) and ka.strip().lstrip("-").isdigit():
                ka = int(ka)  # "-1" (luôn giữ) phải gửi dạng số; chuỗi "-1" làm Ollama báo lỗi thiếu đơn vị
            body["keep_alive"] = ka
        if goc_tools:
            body["tools"] = [td.schema_ollama() for td in tools]
        content, tool_calls = _goi_chat(run, body)
        content = tach_suy_nghi(content)[1]   # suy nghĩ lọt vào content không đưa vào lịch sử / tóm tắt
        if run.dung.is_set():
            raise _DaDung()
        if not tool_calls and "<tool_call>" in (content or ""):
            tool_calls = _tach_tool_call(content)   # giao thức dự phòng (hoặc model in tool_call ra chữ)
        if not tool_calls:
            return "xong", _lam_sach(content) or "(Model không trả lời thêm.)"

        if goc_tools:
            messages.append({"role": "assistant", "content": content, "tool_calls": tool_calls})
        else:
            messages.append({"role": "assistant", "content": content})

        for tc in tool_calls:
            if run.so_buoc >= run.toi_da_buoc:
                break
            run.so_buoc += 1
            n = run.so_buoc
            ten, args, loi_ts = _doc_tool_call(tc)
            ky = ten + "\x00" + json.dumps(args, sort_keys=True, ensure_ascii=False)
            if ky == ky_cuoi:
                so_lap += 1
            else:
                ky_cuoi, so_lap = ky, 1
            if so_lap >= LAP_DUNG:
                tb = f"Agent lặp lại cùng một thao tác ({ten}) {LAP_DUNG} lần liên tiếp nên đã dừng."
                run.phat("loi", thong_bao=tb)
                return "loi", tb
            kq, ket = _xu_ly_tool_call(run, n, ten, args, loi_ts)
            if ket is not None:
                return ket
            messages.append(_msg_ket_qua(ten, kq, goc_tools))
            if so_lap >= LAP_CANH_BAO:
                messages.append({"role": "system", "content": CANH_BAO_LAP})
    return "het_buoc", f"Đã dùng hết {run.toi_da_buoc} bước mà chưa xong mục tiêu."


def _xu_ly_tool_call(run, n, ten, args, loi_ts):
    """Xử lý 1 lời gọi tool. Trả (kq, ket_thuc|None); ket_thuc = ("xong", tom_tat) khi hoan_thanh."""
    with _khoa:
        td = TOOL_TICH_HOP.get(ten) or _tools.get(ten)
    nhom = td.nhom if td else ""
    run.phat("goi_tool", buoc=n, ten=ten, tham_so=args, nhom=nhom)
    quyet_dinh = ""
    ket = None
    if not ten:
        kq = loi('Không đọc được lời gọi tool (thiếu tên tool hoặc JSON sai). Đúng dạng: '
                 '<tool_call>{"name": "ten_tool", "arguments": {...}}</tool_call>', "tham_so")
    elif td is None:
        co = ", ".join(t.ten for t in _tools_san_sang() + [TOOL_HOAN_THANH, TOOL_HOI_LAI])
        kq = loi(f"Tool '{ten}' không tồn tại. Các tool có: {co}", "khong_tim_thay")
    elif loi_ts:
        kq = loi(loi_ts, "tham_so")
    elif _thieu_bat_buoc(td, args):
        kq = loi("Thiếu tham số bắt buộc: " + ", ".join(_thieu_bat_buoc(td, args)), "tham_so")
    elif ten == "hoan_thanh":
        tom_tat = str(args.get("tom_tat") or "").strip()
        run.them_files(_loc_files(run.goc, args.get("files")))
        kq = ok(tom_tat or "Xong.")
        ket = ("xong", tom_tat or "Đã hoàn thành.")
    elif ten == "hoi_lai":
        cau_tra_loi = _cho_tra_loi(run, str(args.get("cau_hoi") or ""))
        kq = ok("Người dùng trả lời: " + (cau_tra_loi.strip() or "(không trả lời gì)"))
    elif _thieu(td):
        kq = loi(f"Thiếu thư viện {', '.join(_thieu(td))}. Bấm 'Cài thư viện'.", "thieu_thu_vien")
    else:
        quyet_dinh, kq = _duyet_va_chay(run, n, td, args)

    kq = _chuan_hoa_kq(kq)
    if kq["ok"]:
        run.them_files(kq["files"])
    ketqua_gd = _rut_gon(kq["ketqua"], TOI_DA_KQ_GIAO_DIEN)
    with run.cond:
        run.buoc.append({"so": n, "ten": ten, "tham_so": args, "nhom": nhom, "quyet_dinh": quyet_dinh,
                         "ok": kq["ok"], "ketqua": ketqua_gd, "loi": kq["loi"], "files": kq["files"],
                         "luc": time.time()})
    them = {"ma": kq["ma"]} if kq.get("ma") else {}
    run.phat("ket_qua_tool", buoc=n, ok=kq["ok"], ketqua=ketqua_gd, loi=kq["loi"], files=kq["files"], **them)
    run.luu()
    return kq, ket


def _loc_files(goc, files):
    """Chỉ giữ file có thật trong thư mục làm việc (model hay bịa tên file)."""
    kq = []
    if isinstance(files, str):
        files = [files]
    if not isinstance(files, (list, tuple)):
        return kq
    for f in files:
        if not isinstance(f, str) or not f.strip():
            continue
        try:
            p = _lay_safety().duong_dan_an_toan(goc, f.strip())
        except Exception:
            continue
        if os.path.isfile(p):
            kq.append(os.path.relpath(p, goc).replace(os.sep, "/"))
    return kq


def _cho_tra_loi(run, cau_hoi):
    with run.cond:
        run.cho = {"loai": "tra_loi", "kq": None}
        run.trang_thai = "cho_tra_loi"
        run.phat("cho_tra_loi", cau_hoi=cau_hoi)
    run.luu()
    with run.cond:
        while run.cho["kq"] is None and not run.dung.is_set():
            run.cond.wait(0.5)
        if run.dung.is_set():
            raise _DaDung()
        tl = run.cho["kq"]
        run.cho = None
        run.trang_thai = "dang_chay"
    return tl


def _cho_duyet(run, n, td, args, ly_do, bat_buoc=False):
    with run.cond:
        run.cho = {"loai": "duyet", "buoc": n, "kq": None}
        run.trang_thai = "cho_duyet"
        run.phat("cho_duyet", buoc=n, ten=td.ten, tham_so=args, ly_do=ly_do, bat_buoc=bat_buoc)
    run.luu()
    with run.cond:
        while run.cho["kq"] is None and not run.dung.is_set():
            run.cond.wait(0.5)
        if run.dung.is_set():
            raise _DaDung()
        qd, ghi_chu = run.cho["kq"]
        run.cho = None
        run.trang_thai = "dang_chay"
    return qd, ghi_chu


def _duyet_va_chay(run, n, td, args):
    ctx = Ctx(run_id=run.run_id, goc=run.goc, dung=run.dung, model=run.model, cai_dat=dict(run.cai_dat),
              tien_do=lambda s: run.phat("tien_do", buoc=n, chu=_rut_gon(s, 500)))
    kt = _kiem_tra(td, args, ctx)
    hd, ly_do = kt["hanh_dong"], kt["ly_do"]
    if hd == "cam":
        qd = "cam"
        run.phat("da_duyet", buoc=n, quyet_dinh=qd)
        kq = loi("Bị chặn vì lý do an toàn" + (f": {ly_do}" if ly_do else "") + ". Đừng thử lại lệnh này.", "bi_cam")
    elif hd == "can_duyet":
        qd, ghi_chu = _cho_duyet(run, n, td, args, ly_do, kt.get("bat_buoc", False))
        run.phat("da_duyet", buoc=n, quyet_dinh=qd)
        if qd == "tu_choi":
            kq = loi("Người dùng đã từ chối chạy tool này." + (f" Ghi chú: {ghi_chu}" if ghi_chu else "")
                     + " Hãy đổi cách khác hoặc gọi hoi_lai.", "tu_choi")
        else:
            kq = _goi_ham(td, args, ctx)
    else:
        qd = "tu_duyet"
        run.phat("da_duyet", buoc=n, quyet_dinh=qd)
        kq = _goi_ham(td, args, ctx)
    kq = _chuan_hoa_kq(kq)
    _audit(run.run_id, {"luc": time.time(), "run_id": run.run_id, "buoc": n, "tool": td.ten, "tham_so": args,
                        "quyet_dinh": {"dong_y": "nguoi_duyet"}.get(qd, qd), "ok": kq["ok"]})
    return qd, kq


# ---------------------------------------------------------------------------
# Chat thường gọi tool (mục 12.1)
# ---------------------------------------------------------------------------
def chay_tool_don(ten, tham_so, *, thu_muc=""):
    """Chạy đồng bộ 1 tool thuộc CHAT_TOOLS (không bao giờ chờ duyệt). Raise KeyError nếu ten không thuộc CHAT_TOOLS."""
    if ten not in CHAT_TOOLS:
        raise KeyError(f"Tool '{ten}' không dùng được trong chat")
    with _khoa:
        td = _tools.get(ten)
    if td is None:
        return loi(f"Tool '{ten}' chưa có (module chứa nó chưa nạp được).", "khong_tim_thay")
    _lam_moi_thu_vien()
    thieu = _thieu(td)
    if thieu:
        return loi(f"Thiếu thư viện {', '.join(thieu)}. Bấm 'Cài thư viện' trong panel Agent.", "thieu_thu_vien")
    if tham_so is None or tham_so == "":
        tham_so = {}
    if isinstance(tham_so, str):
        try:
            tham_so = json.loads(tham_so)
        except ValueError:
            return loi("Tham số không phải JSON hợp lệ", "tham_so")
    if not isinstance(tham_so, dict):
        return loi("Tham số phải là một object JSON", "tham_so")
    thieu_ts = _thieu_bat_buoc(td, tham_so)
    if thieu_ts:
        return loi("Thiếu tham số bắt buộc: " + ", ".join(thieu_ts), "tham_so")
    cd = _cai_dat()
    try:
        goc = _goc_lam_viec(cd, thu_muc)
    except ValueError as e:
        return loi(str(e), "tham_so")
    ctx = Ctx(run_id="chat", goc=goc, dung=threading.Event(), model=str(cd.get("model") or ""), cai_dat=cd)
    kt = _kiem_tra(td, tham_so, ctx)
    if kt["hanh_dong"] == "cho_phep":
        qd = "tu_duyet"
        kq = _goi_ham(td, tham_so, ctx)
    elif kt["hanh_dong"] == "cam":
        qd = "cam"
        kq = loi("Bị chặn vì lý do an toàn" + (f": {kt['ly_do']}" if kt["ly_do"] else ""), "bi_cam")
    else:
        qd = "tu_choi"
        kq = loi("Thao tác này cần người dùng duyệt nên không chạy trong chat được"
                 + (f" ({kt['ly_do']})" if kt["ly_do"] else "") + ". Hãy giao cho Agent (giao_agent).", "can_duyet")
    kq = _chuan_hoa_kq(kq)
    _audit("chat", {"luc": time.time(), "run_id": "chat", "buoc": 0, "tool": ten, "tham_so": tham_so,
                    "quyet_dinh": qd, "ok": kq["ok"]})
    return kq
