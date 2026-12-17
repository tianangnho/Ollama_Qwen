# -*- coding: utf-8 -*-
"""
API HTTP của Agent: các đường dẫn /api/agent/... (xem DESIGN_AGENT.md mục 6.5 và 12.2).

app.py chỉ gọi một hàm: xu_ly(handler, pt, ten) -> bool
    handler: đối tượng XuLy của app.py (dùng handler._doc_body(), handler.gui_json(d, ma), handler.path,
             handler.wfile, handler.connection)
    pt:      "GET" | "POST" | ...
    ten:     phần đường dẫn sau "/api/agent/" (vd "runs/ab12")
    Trả True nếu đã xử lý (đã gửi phản hồi), False nếu không phải route của Agent.

Chỉ dùng thư viện chuẩn. core và deps được nạp LƯỜI (lúc có yêu cầu đầu tiên) để Agent lỗi không làm sập app.
"""
import importlib
import json
import mimetypes
import os
import re
import select
import socket
import sys
import threading
import time
import unicodedata
import urllib.parse

# core: app.py gán module agent.core vào đây SAU KHI core.khoi_tao() thành công (test gán core giả).
#       Còn None -> mọi route cần core trả 501 (không tự import để tránh dùng core chưa khởi tạo).
# deps: None -> tự import agent.deps lúc cần (import lười).
core = None
deps = None

THOI_GIAN_CHO_TOI_DA = 25.0     # long-poll tối đa 25 giây
LAT_CAT_CHO = 1.0               # chia thời gian chờ thành từng lát để phát hiện client đã ngắt
MA_RUN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
RUN_CHAT = "chat"
QUYET_DINH_HOP_LE = ("dong_y", "tu_choi")

MIME_THEM = {
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".pdf": "application/pdf",
    ".txt": "text/plain; charset=utf-8",
    ".md": "text/markdown; charset=utf-8",
    ".csv": "text/csv; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".py": "text/plain; charset=utf-8",
    ".ps1": "text/plain; charset=utf-8",
    ".bat": "text/plain; charset=utf-8",
    ".cmd": "text/plain; charset=utf-8",
    ".log": "text/plain; charset=utf-8",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
}

_khoa_cai_dat = threading.Lock()   # chỉ cho 1 lần cài thư viện cùng lúc


class _LoiApi(Exception):
    """Lỗi trả về cho trình duyệt dạng {"error": ...} kèm mã HTTP."""

    def __init__(self, ma, thong_bao):
        super().__init__(thong_bao)
        self.ma = ma


# ---------------------------------------------------------------------------
# Nạp module lười
# ---------------------------------------------------------------------------
def _lay_core():
    if core is None:
        raise _LoiApi(501, "Agent chưa sẵn sàng (agent/core.py không nạp/khởi tạo được, xem data/app.log)")
    return core


def _lay_deps():
    global deps
    if deps is None:
        try:
            deps = importlib.import_module("agent.deps")
        except Exception as e:
            raise _LoiApi(501, f"Chức năng cài thư viện chưa sẵn sàng (không nạp được agent.deps: {e})")
    return deps


def _ham_core(ten):
    ham = getattr(_lay_core(), ten, None)
    if not callable(ham):
        raise _LoiApi(501, f"Agent chưa hỗ trợ chức năng này (core thiếu hàm {ten})")
    return ham


def _goi_core(ten, *args, **kwargs):
    """Gọi hàm của core, đổi lỗi theo hợp đồng mục 6.1 sang mã HTTP."""
    ham = _ham_core(ten)
    try:
        return ham(*args, **kwargs)
    except KeyError as e:
        raise _LoiApi(404, _chu_loi(e, "Không tìm thấy lần chạy này"))
    except ValueError as e:
        raise _LoiApi(400, _chu_loi(e, "Tham số không hợp lệ"))
    except RuntimeError as e:
        raise _LoiApi(409, _chu_loi(e, "Đang có một lần chạy khác, hãy chờ xong hoặc bấm Dừng"))
    except Exception as e:
        if _la_loi_tool(e):
            raise _LoiApi(403 if getattr(e, "ma", "") == "bi_cam" else 400, _chu_loi(e, "Lỗi tool"))
        raise


def _la_loi_tool(e):
    try:
        from agent.kieu import LoiTool
    except Exception:
        return False
    return isinstance(e, LoiTool)


def _chu_loi(e, mac_dinh):
    if isinstance(e, KeyError) and e.args:
        chu = str(e.args[0])
    else:
        chu = getattr(e, "thong_bao", "") or str(e)
    return chu or mac_dinh


# ---------------------------------------------------------------------------
# Tiện ích lấy dữ liệu từ app.py (không import app.py vì nó chạy dưới tên __main__)
# ---------------------------------------------------------------------------
def _module_app(handler):
    return sys.modules.get(type(handler).__module__)


def _doc_cai_dat(handler):
    ham = getattr(_module_app(handler), "doc_cai_dat", None)
    if callable(ham):
        try:
            return ham() or {}
        except Exception:
            return {}
    return {}


def _goc_chat(handler):
    """Thư mục làm việc hiện hành (cho run_id=chat): cài đặt agent_thu_muc, rỗng = data/agent_ws."""
    goc = (_doc_cai_dat(handler).get("agent_thu_muc") or "").strip()
    if not goc:
        mod = _module_app(handler)
        thu_muc_data = getattr(mod, "THU_MUC_DATA", None) or os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
        goc = os.path.join(thu_muc_data, "agent_ws")
    return os.path.realpath(goc)


def _query(handler):
    phan = handler.path.split("?", 1)
    q = urllib.parse.parse_qs(phan[1] if len(phan) > 1 else "", keep_blank_values=True)
    return {k: v[0] for k, v in q.items()}


def _body(handler):
    d = handler._doc_body()
    if not isinstance(d, dict):
        raise _LoiApi(400, "Dữ liệu gửi lên phải là đối tượng JSON")
    return d


def _chuoi(d, khoa, bat_buoc=False):
    v = d.get(khoa, "")
    if v is None:
        v = ""
    if not isinstance(v, str):
        raise _LoiApi(400, f"Trường '{khoa}' phải là chuỗi")
    if bat_buoc and not v.strip():
        raise _LoiApi(400, f"Thiếu '{khoa}'")
    return v


def _so_nguyen(v, khoa, nho_nhat=None, lon_nhat=None):
    if isinstance(v, bool):
        raise _LoiApi(400, f"Trường '{khoa}' phải là số nguyên")
    try:
        n = int(v)
        if isinstance(v, float) and n != v:
            raise ValueError
    except (TypeError, ValueError):
        raise _LoiApi(400, f"Trường '{khoa}' phải là số nguyên")
    if (nho_nhat is not None and n < nho_nhat) or (lon_nhat is not None and n > lon_nhat):
        raise _LoiApi(400, f"Trường '{khoa}' phải nằm trong khoảng {nho_nhat}–{lon_nhat}")
    return n


def _run_id(v, cho_phep_chat=False):
    if not isinstance(v, str) or not MA_RUN.match(v):
        raise _LoiApi(400, "Mã run không hợp lệ")
    if v == RUN_CHAT and not cho_phep_chat:
        raise _LoiApi(400, "Mã run 'chat' không dùng được ở đây")
    return v


# ---------------------------------------------------------------------------
# Đường dẫn file an toàn
# ---------------------------------------------------------------------------
def _kiem_cu_phap(p):
    """Chặn sớm những đường dẫn rõ ràng muốn thoát ra ngoài (tuyệt đối, ổ đĩa, UNC)."""
    if not isinstance(p, str) or not p.strip():
        raise _LoiApi(400, "Thiếu đường dẫn file (p)")
    if "\x00" in p:
        raise _LoiApi(400, "Đường dẫn file không hợp lệ")
    chuan = p.strip().replace("\\", "/")
    if chuan.startswith("/") or re.match(r"^[A-Za-z]:", chuan) or os.path.isabs(p):
        raise _LoiApi(403, "Chỉ được lấy file bên trong thư mục làm việc")
    return p.strip()


def _trong_goc(goc, p_tuyet_doi):
    """Kiểm tra (sau realpath) đường dẫn nằm trong goc và không chạm .git. Trả đường dẫn thật."""
    goc = os.path.realpath(goc)
    that = os.path.realpath(p_tuyet_doi)
    try:
        trong = os.path.commonpath([os.path.normcase(goc), os.path.normcase(that)]) == os.path.normcase(goc)
    except ValueError:  # khác ổ đĩa
        trong = False
    if not trong:
        raise _LoiApi(403, "Chỉ được lấy file bên trong thư mục làm việc")
    phan = os.path.relpath(that, goc).split(os.sep)
    if any(x.lower() == ".git" for x in phan):
        raise _LoiApi(403, "Không được đụng vào thư mục .git")
    return that


def _goc_run(run_id):
    hs = _goi_core("doc_run", run_id)
    goc = (hs or {}).get("goc") or ""
    if not goc:
        raise _LoiApi(404, "Lần chạy này không có thư mục làm việc")
    return goc


def _duong_dan_file(handler, run_id, p):
    """Đường dẫn tuyệt đối (đã kiểm an toàn 2 lớp: core/safety + kiểm lại ở đây) của file p trong run."""
    p = _kiem_cu_phap(p)
    if run_id == RUN_CHAT:
        try:
            duong_dan = _ham_core("duong_dan_file")(RUN_CHAT, p)
        except KeyError:
            duong_dan = None  # core chưa hiểu run_id=chat -> tự tính trong thư mục làm việc hiện hành
        except Exception as e:
            if _la_loi_tool(e) or isinstance(e, ValueError):
                raise _LoiApi(403 if getattr(e, "ma", "") == "bi_cam" else 400, _chu_loi(e, "Đường dẫn không hợp lệ"))
            raise
        if duong_dan is None:
            goc = _goc_chat(handler)
            return _trong_goc(goc, os.path.join(goc, p))
        return os.path.realpath(duong_dan)
    goc = _goc_run(run_id)
    duong_dan = _goi_core("duong_dan_file", run_id, p)
    return _trong_goc(goc, duong_dan)


def _ten_ascii(ten):
    """Tên thay thế chỉ có ASCII cho trình duyệt cũ (filename=...)."""
    ten = ten.replace("đ", "d").replace("Đ", "D")
    ten = unicodedata.normalize("NFKD", ten)
    ten = "".join(c for c in ten if not unicodedata.combining(c))
    ten = "".join(c if (32 <= ord(c) < 127 and c not in '"\\;') else "_" for c in ten)
    return ten.strip() or "file"


def _content_disposition(ten):
    return (f'attachment; filename="{_ten_ascii(ten)}"; '
            f"filename*=UTF-8''{urllib.parse.quote(ten, safe='')}")


def _mime(ten):
    duoi = os.path.splitext(ten)[1].lower()
    if duoi in MIME_THEM:
        return MIME_THEM[duoi]
    kieu = mimetypes.guess_type(ten)[0]
    if kieu and kieu.startswith("text/"):
        kieu += "; charset=utf-8"
    return kieu or "application/octet-stream"


def _mo(duong_dan):
    """Mở file/thư mục bằng chương trình mặc định của Windows (test thay hàm này)."""
    os.startfile(duong_dan)


def _url_file(p):
    return "/api/agent/file?run_id=" + RUN_CHAT + "&p=" + urllib.parse.quote(p, safe="/")


# ---------------------------------------------------------------------------
# Long-poll
# ---------------------------------------------------------------------------
def _client_da_ngat(handler):
    """True nếu trình duyệt đã đóng kết nối (đọc thử không lấy dữ liệu)."""
    sock = getattr(handler, "connection", None)
    if sock is None:
        return False
    try:
        doc_duoc, _, loi_sk = select.select([sock], [], [sock], 0)
        if loi_sk:
            return True
        if not doc_duoc:
            return False
        return sock.recv(1, socket.MSG_PEEK) == b""
    except (OSError, ValueError):
        return True


def _su_kien(handler):
    q = _query(handler)
    run_id = _run_id(q.get("run_id", ""))
    tu = _so_nguyen(q.get("tu", "0") or "0", "tu", 0)
    cho = THOI_GIAN_CHO_TOI_DA
    if q.get("cho", "") != "":
        try:
            cho = float(q["cho"])
        except ValueError:
            raise _LoiApi(400, "Trường 'cho' phải là số giây")
        cho = min(max(cho, 0.0), THOI_GIAN_CHO_TOI_DA)
    het_han = time.monotonic() + cho
    while True:
        con_lai = het_han - time.monotonic()
        ds, xong = _goi_core("su_kien", run_id, tu, max(0.0, min(LAT_CAT_CHO, con_lai)))
        if ds or xong or con_lai <= LAT_CAT_CHO:
            return handler.gui_json({"su_kien": ds or [], "xong": bool(xong)})
        if _client_da_ngat(handler):
            return None  # trình duyệt đã đóng (tải lại trang...) -> thả luồng ngay, không trả lời


# ---------------------------------------------------------------------------
# Các route
# ---------------------------------------------------------------------------
def _tai_file(handler):
    q = _query(handler)
    run_id = _run_id(q.get("run_id", ""), cho_phep_chat=True)
    duong_dan = _duong_dan_file(handler, run_id, q.get("p", ""))
    if not os.path.isfile(duong_dan):
        raise _LoiApi(404, "Không có file: " + q.get("p", ""))
    ten = os.path.basename(duong_dan)
    kich_thuoc = os.path.getsize(duong_dan)
    with open(duong_dan, "rb") as f:
        handler.send_response(200)
        handler.send_header("Content-Type", _mime(ten))
        handler.send_header("Content-Length", str(kich_thuoc))
        handler.send_header("Content-Disposition", _content_disposition(ten))
        handler.send_header("Cache-Control", "no-store")
        handler.send_header("X-Content-Type-Options", "nosniff")
        handler.send_header("Content-Security-Policy", "sandbox")
        handler.end_headers()
        while True:
            khoi = f.read(65536)
            if not khoi:
                break
            handler.wfile.write(khoi)


DUOI_KHONG_MO = {".bat", ".cmd", ".ps1", ".psm1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".wsh", ".hta", ".lnk",
                 ".url", ".msi", ".reg", ".scr", ".exe", ".com", ".dll", ".jar", ".py", ".pyw", ".cpl", ".msc"}


def _mo_file(handler):
    d = _body(handler)
    run_id = _run_id(d.get("run_id", ""), cho_phep_chat=True)
    p = _chuoi(d, "p")
    if p.strip():
        duong_dan = _duong_dan_file(handler, run_id, p)
    elif run_id == RUN_CHAT:
        try:  # core: p rỗng -> chính thư mục làm việc hiện hành
            duong_dan = os.path.realpath(_ham_core("duong_dan_file")(RUN_CHAT, ""))
        except KeyError:
            duong_dan = _goc_chat(handler)
        except ValueError as e:
            raise _LoiApi(400, _chu_loi(e, "Thư mục làm việc không hợp lệ"))
    else:
        duong_dan = os.path.realpath(_goc_run(run_id))
    if not os.path.exists(duong_dan):
        raise _LoiApi(404, "Không có file/thư mục: " + (p or duong_dan))
    if os.path.isfile(duong_dan) and os.path.splitext(duong_dan)[1].lower() in DUOI_KHONG_MO:
        raise _LoiApi(403, "Không mở file chương trình/script từ giao diện (đuôi %s). Hãy tải về và tự kiểm tra trước."
                      % os.path.splitext(duong_dan)[1].lower())
    try:
        _mo(duong_dan)
    except OSError as e:
        raise _LoiApi(500, f"Không mở được: {e}")
    return handler.gui_json({"ok": True})


def _bat_dau(handler):
    d = _body(handler)
    muc_tieu = _chuoi(d, "muc_tieu", bat_buoc=True)
    toi_da_buoc = 0
    if d.get("toi_da_buoc") not in (None, ""):
        toi_da_buoc = _so_nguyen(d.get("toi_da_buoc"), "toi_da_buoc", 0, 100)
    run_id = _goi_core("bat_dau", muc_tieu.strip(), model=_chuoi(d, "model").strip(),
                       thu_muc=_chuoi(d, "thu_muc").strip(), toi_da_buoc=toi_da_buoc)
    return handler.gui_json({"run_id": run_id})


def _duyet(handler):
    d = _body(handler)
    run_id = _run_id(d.get("run_id", ""))
    buoc = _so_nguyen(d.get("buoc"), "buoc", 0)
    quyet_dinh = d.get("quyet_dinh")
    if quyet_dinh not in QUYET_DINH_HOP_LE:
        raise _LoiApi(400, "quyet_dinh phải là 'dong_y' hoặc 'tu_choi'")
    _goi_core("duyet", run_id, buoc, quyet_dinh, _chuoi(d, "ghi_chu"))
    return handler.gui_json({"ok": True})


def _tra_loi(handler):
    d = _body(handler)
    run_id = _run_id(d.get("run_id", ""))
    _goi_core("tra_loi", run_id, _chuoi(d, "cau_tra_loi"))
    return handler.gui_json({"ok": True})


def _dung(handler):
    d = _body(handler)
    _goi_core("dung", _run_id(d.get("run_id", "")))
    return handler.gui_json({"ok": True})


def _chat_tools(handler):
    # ?gon=1: bộ tool gọn cho model nhỏ (3 tool markdown_sang_* + giao_agent, mục 13.2)
    gon = str(_query(handler).get("gon", "")).strip().lower() in ("1", "true", "co", "yes", "on")
    tools = _goi_core("ds_tool_chat", gon=True) if gon else _goi_core("ds_tool_chat")
    bat = _doc_cai_dat(handler).get("chat_dung_agent", True)
    return handler.gui_json({"tools": tools or [], "bat": bool(bat), "gon": gon})


def _chay_tool(handler):
    d = _body(handler)
    ten = _chuoi(d, "ten", bat_buoc=True).strip()
    tham_so = d.get("tham_so")
    if tham_so in (None, ""):
        tham_so = {}
    if isinstance(tham_so, str):  # một số model gửi arguments dạng chuỗi JSON
        try:
            tham_so = json.loads(tham_so)
        except ValueError:
            raise _LoiApi(400, "tham_so không phải JSON hợp lệ")
    if not isinstance(tham_so, dict):
        raise _LoiApi(400, "tham_so phải là đối tượng JSON")
    ham = _ham_core("chay_tool_don")
    try:
        kq = ham(ten, tham_so, thu_muc=_chuoi(d, "thu_muc").strip())
    except KeyError:
        raise _LoiApi(400, f"Tool '{ten}' không dùng được trong chat")
    except ValueError as e:
        raise _LoiApi(400, _chu_loi(e, "Tham số không hợp lệ"))
    kq = kq or {}
    files = []
    for p in kq.get("files") or []:
        if isinstance(p, str) and p:
            files.append({"p": p, "url": _url_file(p)})
    tra = {"ok": bool(kq.get("ok")), "ketqua": kq.get("ketqua", ""), "files": files, "loi": kq.get("loi", "")}
    if kq.get("ma"):
        tra["ma"] = kq["ma"]
    return handler.gui_json(tra)


def _ds_deps(handler):
    return handler.gui_json(_lay_deps().trang_thai())


def _cai_deps(handler):
    d = _body(handler)
    goi = d.get("goi") or []
    if not isinstance(goi, list) or not all(isinstance(g, str) and g.strip() for g in goi):
        raise _LoiApi(400, "goi phải là danh sách tên gói")
    m = _lay_deps()
    hop_le = [g[0] for g in getattr(m, "GOI", [])]
    if hop_le:
        la = [g for g in goi if g not in hop_le]
        if la:
            raise _LoiApi(400, "Gói không nằm trong danh sách cho phép: " + ", ".join(la))
    if not _khoa_cai_dat.acquire(blocking=False):
        raise _LoiApi(409, "Đang cài thư viện, hãy chờ lần cài trước xong")
    try:
        handler.send_response(200)
        handler.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        handler.send_header("Cache-Control", "no-store")
        handler.send_header("X-Accel-Buffering", "no")
        handler.end_headers()
        con_ket_noi = [True]

        def gui(obj):
            if not con_ket_noi[0]:
                return
            try:
                handler.wfile.write((json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8"))
                handler.wfile.flush()
            except (OSError, ValueError):
                con_ket_noi[0] = False  # trình duyệt đóng -> pip vẫn chạy cho xong, chỉ thôi gửi log

        def ghi_dong(dong):
            gui({"dong": str(dong).rstrip("\r\n")})

        try:
            ket_qua = bool(m.cai(goi or None, ghi_dong))
        except Exception as e:
            ghi_dong(f"Lỗi khi cài thư viện: {e}")
            ket_qua = False
        gui({"xong": True, "ok": ket_qua})
    finally:
        _khoa_cai_dat.release()


# (phương thức, tên) -> hàm
ROUTE = {
    ("GET", "tools"): lambda h: h.gui_json(_goi_core("ds_tool") or []),
    ("POST", "run"): _bat_dau,
    ("GET", "events"): _su_kien,
    ("POST", "approve"): _duyet,
    ("POST", "answer"): _tra_loi,
    ("POST", "stop"): _dung,
    ("GET", "runs"): lambda h: h.gui_json(_goi_core("ds_run") or []),
    ("GET", "file"): _tai_file,
    ("POST", "open"): _mo_file,
    ("GET", "deps"): _ds_deps,
    ("POST", "deps/install"): _cai_deps,
    ("GET", "chat-tools"): _chat_tools,
    ("POST", "tool"): _chay_tool,
}
TEN_ROUTE = {ten for _, ten in ROUTE}


def xu_ly(handler, pt, ten):
    """Xử lý /api/agent/<ten>. Trả True nếu đã gửi phản hồi, False nếu không phải route của Agent."""
    ten = ten.strip("/")
    try:
        ham = ROUTE.get((pt, ten))
        if ham is not None:
            ham(handler)
            return True
        if ten == "runs" or ten.startswith("runs/"):
            if pt != "GET":
                raise _LoiApi(405, "Phương thức không hợp lệ")
            handler.gui_json(_goi_core("doc_run", _run_id(ten[5:])))
            return True
        if ten in TEN_ROUTE:
            raise _LoiApi(405, "Phương thức không hợp lệ")
        return False
    except _LoiApi as e:
        handler.gui_json({"error": str(e)}, e.ma)
        return True
