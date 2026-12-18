"""openrouter.py - Nối Qwen Offline với các model miễn phí trên OpenRouter (chạy online).

Giao diện coi model online như model Ollama, chỉ khác tên có tiền tố "or:" (ví dụ "or:z-ai/glm-5.3:free").
File này lo phần chuyển đổi để index.html không phải đổi luồng chat:
  - lấy danh sách model miễn phí (GET /api/v1/models, mọi mức giá đều bằng 0), nhớ tạm 1 giờ;
  - đổi tin nhắn kiểu Ollama /api/chat sang kiểu OpenAI, gọi /api/v1/chat/completions (stream SSE);
  - đổi từng đoạn SSE về dòng NDJSON kiểu Ollama (message.content / thinking / tool_calls, done).

Key lấy từ data/openrouter_key.txt (đã thêm vào .gitignore), không có thì từ biến môi trường OPENROUTER_API_KEY.
Không gửi kèm header định danh nào ngoài key.
"""
import json
import os
import threading
import time
import urllib.error
import urllib.request

import an_danh

TIEN_TO = "or:"
GOC_API = "https://openrouter.ai/api/v1"
GIAY_NHO_DS = 3600

# Ghi chú "mạnh về gì" (tiếng Việt), viết theo mô tả của OpenRouter 12/2026. Khóa = id bỏ "~" và ":free".
# Model mới chưa có ở đây thì hiện câu đầu của mô tả tiếng Anh.
GHI_CHU = {
    "z-ai/glm-5.3": "Mạnh về lập trình, sửa code phức tạp và việc agent nhiều bước kéo dài.",
    "z-ai/glm-latest": "Luôn trỏ tới bản GLM mới nhất của Z.ai (hiện là GLM 5.3): lập trình, agent.",
    "nvidia/nemotron-3-ultra-550b-a55b": "Model lớn nhất nhóm miễn phí (550B, 55B hoạt động): suy luận khó, "
                                         "lập kế hoạch, điều phối việc nhiều bước.",
    "nvidia/nemotron-3.5-super-vl": "Đọc ảnh, tài liệu scan, ảnh chụp màn hình giao diện và video "
                                    "(120B, 12B hoạt động).",
    "nvidia/nemotron-3.5-lightning": "Nhanh (30B, 3B hoạt động): việc agent khối lượng lớn, tác vụ chuyên biệt.",
    "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning": "Nhận chữ, ảnh, video và âm thanh, có suy luận: đọc hiểu, "
                                                     "tóm tắt nội dung đa phương tiện.",
    "google/gemma-4-31b-it": "Đa năng, đa ngôn ngữ, đọc được ảnh, có chế độ suy nghĩ và gọi công cụ.",
    "google/gemma-4-26b-a4b-it": "Gần bằng Gemma 4 31B nhưng nhanh hơn (MoE, 3.8B hoạt động), đọc được ảnh.",
    "recursive/flint-v1.1": "Agent lập trình cỡ nhỏ (39.8B, 2.5B hoạt động): gọi công cụ nhiều lượt, sửa code.",
    "recursive/flint-latest": "Luôn trỏ tới bản Flint mới nhất (hiện là Flint 1.1): agent lập trình.",
    "liquid/lfm-3-1.7b": "Rất nhỏ (1.7B), nhanh: gọi công cụ, xuất JSON có cấu trúc. Câu hỏi khó thì kém. "
                         "Câu hỏi có thể bị hãng lưu lại.",
    "scaledown/toolcall": "⚠ Chỉ trả về lời gọi công cụ, không viết câu trả lời bằng chữ: không dùng để chat.",
    "scaledown/toolcall-fast": "⚠ Như Toolcall, đầu vào tối đa 100K: chỉ gọi công cụ, không dùng để chat.",
    "openrouter/free": "Bộ định tuyến: mỗi lần hỏi tự chọn ngẫu nhiên một model miễn phí phù hợp, "
                       "chất lượng không đều.",
    # --- loại khác (không chat được, chỉ hiện trong bảng cài đặt) ---
    "langchain/raven-1": "Chấm điểm và gắn nhãn một lượt chạy của agent (tin nhắn, lời gọi công cụ, kết quả).",
    "nvidia/nemotron-3.5-decision-8b": "Đọc nội dung rồi trả lời các câu hỏi chọn đáp án kèm xác suất "
                                       "(phân loại, có/không).",
    "antdigital/lingdt-decision-fast-1.0": "Phân loại, chấm điểm, trả lời có/không về code và việc phần mềm.",
    "perplexity/pplx-decider-v1.3": "Đọc chữ, JSON hoặc ảnh rồi chọn đáp án kèm xác suất (định tuyến, phân loại).",
    "perplexity/pplx-decider-flash-v1.3": "Bản nhỏ, nhanh của Decider V1.3: chọn đáp án kèm xác suất.",
    "perplexity/pplx-decider-latest": "Luôn trỏ tới bản Decider mới nhất của Perplexity.",
    "perplexity/pplx-decider-flash-latest": "Luôn trỏ tới bản Decider Flash mới nhất của Perplexity.",
    "respan/span-01-lite": "Cho xác suất một hành vi (tự mô tả bằng lời) có xuất hiện trong nội dung hay không.",
    "fish-audio/transcribe-2-pro": "Chuyển giọng nói (file ghi âm) thành chữ, nhiều ngôn ngữ.",
    "fish-audio/s3-pro": "Đọc chữ thành giọng nói tự nhiên, độ trễ thấp, nhiều ngôn ngữ.",
    "fish-audio/s2.1-pro-free": "Đọc chữ thành giọng nói (bản thử nghiệm, lượng dùng thấp).",
    "heygen/heygen-voice-1-turbo": "Đọc chữ thành giọng nói, 10 giọng có sẵn, độ trễ thấp.",
    "nvidia/nemotron-3.5-embed-1b": "Tạo embedding để tìm kiếm tài liệu theo nghĩa (chữ và ảnh trang tài liệu), "
                                    "nhiều ngôn ngữ; bản nhỏ.",
    "nvidia/nemotron-3.5-embed-8b": "Tạo embedding để tìm kiếm tài liệu theo nghĩa (chữ, bảng, biểu đồ), "
                                    "nhiều ngôn ngữ; bản lớn, chính xác hơn.",
    "nvidia/nemotron-3.5-rerank-8b": "Xếp hạng lại kết quả tìm kiếm theo mức liên quan tới câu hỏi.",
}
TEN_DAU_RA = {"decisions": "quyết định", "speech": "giọng nói", "transcription": "chữ (từ ghi âm)",
              "embeddings": "embedding", "rerank": "xếp hạng", "image": "ảnh", "video": "video", "audio": "âm thanh"}
# Model không viết câu trả lời bằng chữ: hiện trong bảng cài đặt nhưng không cho vào ô chọn model chat
KHONG_CHAT = {"scaledown/toolcall", "scaledown/toolcall-fast"}

_khoa = threading.Lock()
_bo_nho = {"luc": 0.0, "ds": [], "khac": []}
_file_key = ""


def khoi_tao(thu_muc_data):
    global _file_key
    _file_key = os.path.join(thu_muc_data, "openrouter_key.txt")


def la_model_online(ten):
    return isinstance(ten, str) and ten.startswith(TIEN_TO)


# ------------------------------------------------------------------ key
def doc_key():
    if _file_key:
        try:
            with open(_file_key, encoding="utf-8") as f:
                k = f.read().strip()
            if k:
                return k
        except OSError:
            pass
    return os.environ.get("OPENROUTER_API_KEY", "").strip()


def ghi_key(key):
    key = (key or "").strip()
    if not key:
        try:
            os.remove(_file_key)
        except OSError:
            pass
        return
    if any(c.isspace() for c in key) or len(key) > 300:
        raise ValueError("Key không hợp lệ (có dấu cách hoặc quá dài)")
    with open(_file_key, "w", encoding="utf-8") as f:
        f.write(key)


def trang_thai_key():
    k = doc_key()
    tu_file = False
    if k and _file_key:
        try:
            with open(_file_key, encoding="utf-8") as f:
                tu_file = f.read().strip() == k
        except OSError:
            pass
    return {"co_key": bool(k), "cuoi": k[-4:] if k else "", "nguon": "file" if tu_file else ("env" if k else "")}


def _header(key=None):
    h = {"Content-Type": "application/json", "Accept": "application/json"}
    if key:
        h["Authorization"] = "Bearer " + key
    return h


# ------------------------------------------------------------------ danh sách model miễn phí
def _la_mien_phi(m):
    gia = m.get("pricing") or {}
    if not gia:
        return False
    for v in gia.values():
        try:
            if float(v or 0) != 0:
                return False
        except (TypeError, ValueError):
            return False
    return True


def _khoa_ghi_chu(ma):
    ma = ma.lstrip("~")
    return ma[:-5] if ma.endswith(":free") else ma


def _cau_dau(mo_ta, toi_da=180):
    s = " ".join(str(mo_ta or "").split())
    vi_tri = s.find(". ")
    if 0 < vi_tri < toi_da:
        return s[:vi_tri + 1]
    return s if len(s) <= toi_da else s[:toi_da].rstrip() + "..."


def _rut_gon(m):
    kt = m.get("architecture") or {}
    vao = kt.get("input_modalities") or ["text"]
    ts = m.get("supported_parameters") or []
    khoa = _khoa_ghi_chu(m["id"])
    ten = m.get("name") or m["id"]
    return {
        "name": TIEN_TO + m["id"],
        "id": m["id"],
        "ten_hien": ten[:-7] if ten.endswith(" (free)") else ten,
        "context_length": m.get("context_length") or 0,
        "dau_vao": vao,                       # text / image / video / audio / file
        "dau_ra": kt.get("output_modalities") or ["text"],
        "tools": "tools" in ts,
        "thinking": "reasoning" in ts or "include_reasoning" in ts,
        "anh": "image" in vao,
        "chat": khoa not in KHONG_CHAT,
        "ghi_chu": GHI_CHU.get(khoa) or _cau_dau(m.get("description")),
        "mo_ta": " ".join(str(m.get("description") or "").split())[:600],
    }


def _tai_ds(lam_moi=False):
    """Lấy mọi model (output_modalities=all), tách 2 nhóm, nhớ tạm 1 giờ. Lỗi mạng mà có bản cũ thì dùng bản cũ.
      - ds  : model chat miễn phí (đầu ra chỉ là chữ, mọi mức giá bằng 0)
      - khac: model miễn phí loại khác (id ":free", đầu ra là quyết định / giọng nói / embedding...), không chat được.
        Bắt buộc ":free" vì model video/ảnh có thể tính tiền theo đơn vị không có trong bảng giá của API."""
    with _khoa:
        if not lam_moi and _bo_nho["ds"] and time.time() - _bo_nho["luc"] < GIAY_NHO_DS:
            return _bo_nho
    try:
        req = urllib.request.Request(GOC_API + "/models?output_modalities=all", headers=_header(), method="GET")
        with urllib.request.urlopen(req, timeout=20) as r:
            du_lieu = json.loads(r.read().decode("utf-8"))
    except Exception:
        with _khoa:
            if _bo_nho["ds"]:
                return _bo_nho
        raise
    ds, khac = [], []
    for m in du_lieu.get("data") or []:
        kt = m.get("architecture") or {}
        if not m.get("id") or not _la_mien_phi(m):
            continue
        dau_ra = kt.get("output_modalities") or ["text"]
        if dau_ra == ["text"]:
            if "text" in (kt.get("input_modalities") or ["text"]):
                ds.append(_rut_gon(m))
        elif m["id"].endswith(":free"):
            x = _rut_gon(m)
            x["chat"] = False
            khac.append(x)
    ds.sort(key=lambda x: x["id"].lstrip("~"))
    khac.sort(key=lambda x: (",".join(x["dau_ra"]), x["id"].lstrip("~")))
    with _khoa:
        _bo_nho.update(luc=time.time(), ds=ds, khac=khac)
    return _bo_nho


def danh_sach_model(lam_moi=False):
    """Model chat miễn phí (kèm 2 model ScaleDown chỉ gọi công cụ, có chat=False)."""
    return list(_tai_ds(lam_moi)["ds"])


def danh_sach_khac():
    """Model miễn phí loại khác (gọi sau danh_sach_model, dùng bản đã nhớ)."""
    with _khoa:
        return list(_bo_nho.get("khac") or [])


def thong_tin(ten):
    """Giống /api/show của Ollama: capabilities + details, đủ cho index.html bật nút Suy nghĩ sâu / công cụ."""
    try:
        ds = danh_sach_model()
    except Exception:
        ds = []
    for m in ds:
        if m["name"] == ten:
            kn = (["tools"] if m["tools"] else []) + (["thinking"] if m["thinking"] else []) + \
                 (["vision"] if m["anh"] else [])
            return {"capabilities": kn, "details": {"family": "openrouter", "context_length": m["context_length"]}}
    return {"capabilities": [], "details": {"family": "openrouter"}}


# ------------------------------------------------------------------ chat
def _doi_tin_nhan(ds_ollama):
    """Tin nhắn kiểu Ollama -> kiểu OpenAI. Tin "tool" của Ollama chỉ có tool_name: ghép với id lời gọi theo tên/thứ tự."""
    ra, cho_id, dem = [], [], 0
    for x in ds_ollama or []:
        vai = x.get("role") or "user"
        if vai == "assistant":
            tin = {"role": "assistant", "content": x.get("content") or ""}
            goi = []
            for g in x.get("tool_calls") or []:
                f = g.get("function") or {}
                dem += 1
                ts = f.get("arguments")
                goi.append({
                    "id": g.get("id") or f"call_{dem}", "type": "function",
                    "function": {"name": f.get("name") or "",
                                 "arguments": ts if isinstance(ts, str) else json.dumps(ts or {}, ensure_ascii=False)},
                })
            if goi:
                tin["tool_calls"] = goi
                cho_id = [(g["id"], g["function"]["name"]) for g in goi]
            ra.append(tin)
        elif vai == "tool":
            ten = x.get("tool_name") or x.get("name") or ""
            ma = None
            for i, (m, t) in enumerate(cho_id):
                if t == ten:
                    ma = m
                    del cho_id[i]
                    break
            if ma is None and cho_id:
                ma = cho_id.pop(0)[0]
            ra.append({"role": "tool", "tool_call_id": ma or f"call_{dem}", "content": str(x.get("content") or "")})
        else:
            anh = x.get("images") or []
            if anh and vai == "user":
                phan = [{"type": "text", "text": x.get("content") or ""}]
                for a in anh:
                    url = a if str(a).startswith("data:") else "data:image/png;base64," + str(a)
                    phan.append({"type": "image_url", "image_url": {"url": url}})
                ra.append({"role": "user", "content": phan})
            else:
                ra.append({"role": vai, "content": x.get("content") or ""})
    return ra


def _tao_body(d):
    body = {"model": d["model"][len(TIEN_TO):], "messages": _doi_tin_nhan(d.get("messages")), "stream": True}
    tuy_chon = d.get("options") or {}
    if "temperature" in tuy_chon:
        body["temperature"] = tuy_chon["temperature"]
    if d.get("tools"):
        body["tools"] = d["tools"]
    if "think" in d:
        body["reasoning"] = {"enabled": bool(d["think"])}
    return body


def _dich_loi(ma, thong_bao):
    s = str(thong_bao or "")
    if "data policy" in s.lower() or "privacy" in s.lower():
        return ("OpenRouter từ chối vì cài đặt quyền riêng tư: model miễn phí cần bật cho phép trong "
                "openrouter.ai/settings/privacy. (" + s + ")")
    if ma == 401:
        return "OpenRouter API key sai hoặc đã bị thu hồi. Vào ⚙️ Cài đặt → ☁ Model online để nhập lại key."
    if ma == 402:
        return "Model này không còn miễn phí hoặc tài khoản OpenRouter hết tiền. Hãy chọn model khác. (" + s + ")"
    if ma == 429:
        return ("Đã hết lượt miễn phí của OpenRouter (giới hạn theo phút và theo ngày). "
                "Chờ một lúc hoặc chọn model khác. (" + s + ")")
    if ma == 404:
        return ("Model không còn trên OpenRouter (danh sách miễn phí thay đổi thường xuyên). "
                "Vào ⚙️ Cài đặt → 🔄 Tải lại danh sách. (" + s + ")")
    return f"OpenRouter báo lỗi {ma}: {s}" if ma else f"OpenRouter báo lỗi: {s}"


def _loi_tu_http(e):
    thong_bao = ""
    try:
        d = json.loads(e.read().decode("utf-8"))
        loi = d.get("error")
        thong_bao = loi.get("message", "") if isinstance(loi, dict) else str(loi or "")
    except Exception:
        pass
    return _dich_loi(e.code, thong_bao or e.reason)


def _doc_doi_so(chu):
    try:
        v = json.loads(chu) if chu.strip() else {}
        return v if isinstance(v, dict) else {}
    except ValueError:
        return {}


def _che_body(body, bo_loc):
    """Proxy ẩn danh lượt đi: che tin nhắn, nhắc model giữ nguyên biến, lưu bảng biến. Trả tóm tắt (hoặc None)."""
    if not bo_loc:
        return None
    bang = bo_loc["bang"]
    dem = an_danh.che_tin_nhan(body["messages"], bang, bo_loc.get("cai_dat"), bo_loc.get("them"))
    if dem:
        dau = body["messages"][0] if body["messages"] else None
        if dau and dau.get("role") == "system" and isinstance(dau.get("content"), str):
            dau["content"] += an_danh.LOI_NHAC_MODEL
        else:
            body["messages"].insert(0, {"role": "system", "content": an_danh.LOI_NHAC_MODEL.strip()})
    bang.luu()
    tom = an_danh.tom_tat(dem)
    if bo_loc.get("loi_ai"):
        tom["loi_ai"] = bo_loc["loi_ai"]
    return tom


def chuyen_tiep_chat(handler, d, bo_loc=None):
    """Gọi OpenRouter (stream) và trả về trình duyệt các dòng NDJSON kiểu Ollama /api/chat.
    bo_loc = {"bang": an_danh.BangBien, "cai_dat", "them", "loi_ai"}: bật proxy ẩn danh (None = gửi nguyên văn)."""
    key = doc_key()
    if not key:
        return handler.gui_json({"error": "Chưa có OpenRouter API key. Vào ⚙️ Cài đặt → ☁ Model online để nhập key "
                                          "(đăng ký miễn phí tại openrouter.ai/keys)."}, 400)
    body = _tao_body(d)
    tom_an_danh = _che_body(body, bo_loc)
    bang = bo_loc["bang"] if bo_loc else None
    kp_chu = an_danh.KhoiPhucDong(bang) if bang else None
    kp_nghi = an_danh.KhoiPhucDong(bang) if bang else None
    req = urllib.request.Request(GOC_API + "/chat/completions", data=json.dumps(body).encode("utf-8"),
                                 method="POST", headers=_header(key))
    bat_dau = time.time()
    try:
        resp = urllib.request.urlopen(req, timeout=300)
    except urllib.error.HTTPError as e:
        return handler.gui_json({"error": _loi_tu_http(e)}, e.code if 400 <= e.code < 600 else 502)
    except Exception as e:
        return handler.gui_json({"error": f"Không kết nối được OpenRouter ({e}). Máy có Internet không, "
                                          "hay mạng đang chặn openrouter.ai?"}, 502)

    handler.send_response(200)
    handler.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("X-Accel-Buffering", "no")
    handler.end_headers()

    model = d.get("model") or ""

    def gui(obj):
        handler.wfile.write((json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8"))
        handler.wfile.flush()

    goi = {}  # index -> {"id", "ten", "ts"}: lời gọi công cụ đến từng mảnh
    ly_do, so_token = "stop", 0
    try:
        if tom_an_danh and (tom_an_danh["so"] or tom_an_danh.get("loi_ai")):
            gui({"model": model, "an_danh": tom_an_danh})   # giao diện ghi "🛡 Đã ẩn ..." vào tin nhắn
        with resp:
            while True:
                dong = resp.readline()
                if not dong:
                    break
                dong = dong.decode("utf-8", "replace").strip()
                if not dong.startswith("data:"):
                    continue  # dòng trống hoặc ": OPENROUTER PROCESSING"
                du = dong[5:].strip()
                if du == "[DONE]":
                    break
                try:
                    c = json.loads(du)
                except ValueError:
                    continue
                if c.get("error"):
                    loi = c["error"]
                    ma = loi.get("code") if isinstance(loi, dict) else None
                    gui({"error": _dich_loi(ma if isinstance(ma, int) else 0,
                                            loi.get("message") if isinstance(loi, dict) else loi)})
                    return
                if c.get("usage"):
                    so_token = c["usage"].get("completion_tokens") or so_token
                for ch in c.get("choices") or []:
                    delta = ch.get("delta") or {}
                    chu, nghi = delta.get("content") or "", delta.get("reasoning") or ""
                    if bang:   # proxy ẩn danh lượt về: biến -> giá trị thật (giữ lại biến đang bị cắt ngang)
                        chu = kp_chu.nap(chu) if chu else ""
                        nghi = kp_nghi.nap(nghi) if nghi else ""
                    msg = {"role": "assistant", "content": chu}
                    if nghi:
                        msg["thinking"] = nghi
                    for g in delta.get("tool_calls") or []:
                        o = goi.setdefault(g.get("index", len(goi)), {"id": "", "ten": "", "ts": ""})
                        f = g.get("function") or {}
                        if g.get("id"):
                            o["id"] = g["id"]
                        if f.get("name") and not o["ten"]:
                            o["ten"] = f["name"]
                        if f.get("arguments"):
                            o["ts"] += f["arguments"]
                    if msg["content"] or msg.get("thinking"):
                        gui({"model": model, "message": msg, "done": False})
                    if ch.get("finish_reason"):
                        ly_do = ch["finish_reason"]
        if bang:   # phần còn giữ lại trong bộ khôi phục
            con_nghi, con_chu = kp_nghi.xa(), kp_chu.xa()
            if con_nghi or con_chu:
                msg = {"role": "assistant", "content": con_chu}
                if con_nghi:
                    msg["thinking"] = con_nghi
                gui({"model": model, "message": msg, "done": False})
        if goi:
            ds_goi = [{"id": o["id"] or f"call_{i}", "function": {"name": o["ten"], "arguments": _doc_doi_so(o["ts"])}}
                      for i, o in sorted(goi.items())]
            if bang:   # tham số công cụ cũng khôi phục -> file Word/Excel tạo trên máy chứa dữ liệu thật
                for g in ds_goi:
                    g["function"]["arguments"] = an_danh.khoi_phuc_obj(g["function"]["arguments"], bang)
            gui({"model": model, "message": {"role": "assistant", "content": "", "tool_calls": ds_goi}, "done": False})
        tg = int((time.time() - bat_dau) * 1e9)
        gui({"model": model, "message": {"role": "assistant", "content": ""}, "done": True,
             "done_reason": "length" if ly_do == "length" else "stop",
             "eval_count": so_token, "eval_duration": tg, "total_duration": tg})
    except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
        pass  # người dùng bấm "Dừng" -> đóng kết nối, OpenRouter tự dừng
    except Exception as e:
        try:
            gui({"error": f"Mất kết nối với OpenRouter: {e}"})
        except Exception:
            pass
