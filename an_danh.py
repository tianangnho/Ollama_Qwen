"""an_danh.py - Bộ lọc ẩn danh cho dữ liệu gửi ra ngoài (model ☁ online qua OpenRouter).

Lượt đi : thay thông tin nhạy cảm bằng biến [[LOAI_n]] (cùng một giá trị luôn ra cùng một biến trong một cuộc
          trò chuyện) và lưu bảng biến vào data/an_danh/<mã hội thoại>.txt.
Lượt về : khôi phục biến thành giá trị thật, kể cả khi biến bị cắt giữa hai đoạn stream (KhoiPhucDong) và
          trong tham số công cụ (khoi_phuc_obj) -> file tạo trên máy chứa dữ liệu thật.

Hai lớp phát hiện:
  1. Quy tắc (luôn chạy, nhanh): email, SĐT, CCCD/CMND, số tài khoản, mã số thuế, mật khẩu, API key, IP nội bộ,
     tên người dùng trong đường dẫn C:\\Users\\..., cộng từ khóa người dùng tự thêm (dòng "re:" là regex).
  2. Model trên máy (tùy chọn, chậm): hỏi Ollama tìm tên người, tổ chức, địa chỉ; kết quả nhớ tạm theo nội dung.

Chỉ dùng thư viện chuẩn. File bảng biến nằm trong data/ (đã loại khỏi git).
"""
import hashlib
import json
import os
import re
import threading
from collections import OrderedDict

MA_HOP_LE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
MAU_BIEN = re.compile(r"\[{1,2}\s*([A-Z][A-Z_]*_\d+)\s*\]{1,2}")   # chịu cả [X_1] khi model bỏ bớt ngoặc
GIU_TOI_DA = 48                                                      # ký tự giữ lại chờ biến bị cắt ngang

TEN_LOAI = {"EMAIL": "email", "SDT": "số điện thoại", "CCCD": "CCCD/CMND", "STK": "số tài khoản",
            "MST": "mã số thuế", "MAT_KHAU": "mật khẩu", "KHOA_API": "khóa API", "IP": "địa chỉ IP nội bộ",
            "NGUOI_DUNG": "tên người dùng Windows", "TU_KHOA": "từ khóa", "TEN": "tên người",
            "TO_CHUC": "tổ chức", "DIA_CHI": "địa chỉ"}

# (loại, regex). Có nhóm 'v' thì chỉ thay phần 'v' (giữ nhãn như "STK: "), không có thì thay cả chuỗi khớp.
QUY_TAC = [
    ("KHOA_API", re.compile(r"\b(?:sk-(?:or-|proj-|ant-)?[A-Za-z0-9_-]{16,}|ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}"
                            r"|AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{30,}|xox[abprs]-[A-Za-z0-9-]{10,})")),
    ("EMAIL", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
    ("MAT_KHAU", re.compile(r"(?i)(?:mật\s*khẩu|mat\s*khau|password|passwd|pwd|pass)\s*[:=]\s*(?P<v>[^\s,;\"']{3,})")),
    ("CCCD", re.compile(r"(?i)(?:cccd|cmnd|căn\s*cước|can\s*cuoc|chứng\s*minh)[^\d\n]{0,25}(?P<v>\d{9}(?:\d{3})?)(?!\d)")),
    ("STK", re.compile(r"(?i)(?:stk|số\s*tài\s*khoản|so\s*tai\s*khoan|tài\s*khoản\s*(?:ngân\s*hàng|số)|account\s*(?:no|number))"
                       r"[^\d\n]{0,25}(?P<v>\d[\d\s.-]{5,22}\d)")),
    ("MST", re.compile(r"(?i)(?:mst|mã\s*số\s*thuế|ma\s*so\s*thue|tax\s*code)[^\d\n]{0,20}(?P<v>\d{10}(?:-\d{3})?)(?!\d)")),
    ("SDT", re.compile(r"(?<![\d+])(?:\+84|0084|0)(?:[\s.-]?\d){9}(?![\d])")),
    ("IP", re.compile(r"(?<![\d.])(?:10(?:\.\d{1,3}){3}|192\.168(?:\.\d{1,3}){2}|172\.(?:1[6-9]|2\d|3[01])(?:\.\d{1,3}){2})(?![\d.])")),
    ("NGUOI_DUNG", re.compile(r"(?i)[\\/](?:users|home)[\\/](?P<v>[^\\/\s\"'<>|:*?]+)")),
]
_BO_QUA_NGUOI_DUNG = {"public", "default", "all users", "default user", "<tên>", "<ten>", "..."}

_khoa = threading.Lock()
_thu_muc = ""
_bo_nho_ai = OrderedDict()   # sha1(nội dung) -> [(loại, giá trị)]


def khoi_tao(thu_muc_data):
    global _thu_muc
    _thu_muc = os.path.join(thu_muc_data, "an_danh")
    os.makedirs(_thu_muc, exist_ok=True)


def thu_muc():
    return _thu_muc


def file_bang(ma):
    ma = ma if MA_HOP_LE.match(str(ma or "")) else "chung"
    return os.path.join(_thu_muc, ma + ".txt")


def xoa_bang(ma):
    if MA_HOP_LE.match(str(ma or "")):
        try:
            os.remove(file_bang(ma))
        except OSError:
            pass


# ------------------------------------------------------------------ bảng biến
class BangBien:
    """Ánh xạ giá trị thật <-> biến của một cuộc trò chuyện, đọc/ghi file txt (biến<TAB>giá trị)."""

    def __init__(self, ma):
        self.duong_dan = file_bang(ma)
        self.bien = {}       # "EMAIL_1" -> giá trị
        self.nguoc = {}      # (loại, giá trị) -> "EMAIL_1"
        self.dem = {}        # loại -> số lớn nhất đã dùng
        self.thay_doi = False
        self._doc()

    def _doc(self):
        try:
            with open(self.duong_dan, encoding="utf-8") as f:
                for dong in f:
                    if not dong.strip() or dong.startswith("#") or "\t" not in dong:
                        continue
                    k, v = dong.rstrip("\r\n").split("\t", 1)
                    v = v.replace("\\n", "\n").replace("\\t", "\t").replace("\\\\", "\\")
                    m = re.match(r"^\[\[([A-Z][A-Z_]*)_(\d+)\]\]$", k)
                    if not m:
                        continue
                    ten = m.group(1) + "_" + m.group(2)
                    self.bien[ten] = v
                    self.nguoc[(m.group(1), v)] = ten
                    self.dem[m.group(1)] = max(self.dem.get(m.group(1), 0), int(m.group(2)))
        except OSError:
            pass

    def lay_bien(self, loai, gia_tri):
        k = (loai, gia_tri)
        if k not in self.nguoc:
            n = self.dem.get(loai, 0) + 1
            self.dem[loai] = n
            ten = "%s_%d" % (loai, n)
            self.nguoc[k] = ten
            self.bien[ten] = gia_tri
            self.thay_doi = True
        return "[[%s]]" % self.nguoc[k]

    def luu(self):
        if not self.thay_doi:
            return
        dong = ["# Bảng biến ẩn danh của Qwen Offline: biến<TAB>giá trị thật. Không gửi file này cho ai.\n"]
        for ten, v in self.bien.items():
            v = v.replace("\\", "\\\\").replace("\n", "\\n").replace("\t", "\\t")
            dong.append("[[%s]]\t%s\n" % (ten, v))
        tam = self.duong_dan + ".tmp"
        with open(tam, "w", encoding="utf-8") as f:
            f.writelines(dong)
        os.replace(tam, self.duong_dan)
        self.thay_doi = False

    def khoi_phuc(self, chu):
        if not chu or not self.bien:
            return chu
        return MAU_BIEN.sub(lambda m: self.bien.get(m.group(1), m.group(0)), chu)


# ------------------------------------------------------------------ che (lượt đi)
def _tu_khoa(cai_dat):
    """Từ khóa người dùng: mỗi dòng một từ; 're:' đầu dòng là regex. Trả list regex (dài trước)."""
    ra, thuong = [], []
    for dong in str((cai_dat or {}).get("an_danh_tu_khoa") or "").splitlines():
        dong = dong.strip()
        if not dong or dong.startswith("#"):
            continue
        if dong.lower().startswith("re:"):
            try:
                ra.append(re.compile(dong[3:].strip()))
            except re.error:
                pass
        elif len(dong) >= 2:
            thuong.append(dong)
    for t in sorted(set(thuong), key=len, reverse=True):
        ra.append(re.compile(r"(?i)(?<!\w)" + re.escape(t) + r"(?!\w)"))
    return ra


def _thay(chu, mau, loai, bang, dem):
    def f(m):
        if "v" in mau.groupindex and m.group("v") is not None:
            v = m.group("v")
            if (loai == "NGUOI_DUNG" and v.lower() in _BO_QUA_NGUOI_DUNG) or MAU_BIEN.search(v):
                return m.group(0)   # bỏ qua tên chung chung, và phần đã là biến [[...]]
            bien = bang.lay_bien(loai, v)
            dem.add(bien)
            s, e = m.start("v") - m.start(0), m.end("v") - m.start(0)
            return m.group(0)[:s] + bien + m.group(0)[e:]
        if MAU_BIEN.fullmatch(m.group(0)):
            return m.group(0)
        bien = bang.lay_bien(loai, m.group(0))
        dem.add(bien)
        return bien
    return mau.sub(f, chu)


def che_chu(chu, bang, cai_dat, dem, them=None):
    """Thay thông tin nhạy cảm trong một chuỗi. them = [(loại, giá trị)] do model trên máy tìm thêm."""
    if not isinstance(chu, str) or not chu:
        return chu
    for loai, gt in sorted(them or [], key=lambda x: len(x[1]), reverse=True):
        if gt in chu:   # chỉ thay nguyên từ: tên "An" không được ăn vào chữ "Anh"
            mau = re.compile(r"(?<!\w)" + re.escape(gt) + r"(?!\w)")
            if mau.search(chu):
                bien = bang.lay_bien(loai, gt)
                dem.add(bien)
                chu = mau.sub(lambda _m, b=bien: b, chu)
    for mau in _tu_khoa(cai_dat):
        chu = _thay(chu, mau, "TU_KHOA", bang, dem)
    for loai, mau in QUY_TAC:
        chu = _thay(chu, mau, loai, bang, dem)
    return chu


def che_tin_nhan(messages, bang, cai_dat, them=None):
    """Che mọi chữ trong danh sách tin nhắn kiểu OpenAI (đổi tại chỗ). Trả tập biến đã dùng trong lượt này."""
    dem = set()
    for x in messages:
        c = x.get("content")
        if isinstance(c, str):
            x["content"] = che_chu(c, bang, cai_dat, dem, them)
        elif isinstance(c, list):
            for phan in c:
                if isinstance(phan, dict) and phan.get("type") == "text":
                    phan["text"] = che_chu(phan.get("text") or "", bang, cai_dat, dem, them)
        for g in x.get("tool_calls") or []:
            f = g.get("function") or {}
            if isinstance(f.get("arguments"), str):
                f["arguments"] = _che_json(f["arguments"], bang, cai_dat, dem, them)
    return dem


def _che_json(chu, bang, cai_dat, dem, them):
    """Che trong từng chuỗi của JSON (không làm hỏng cú pháp JSON)."""
    try:
        obj = json.loads(chu)
    except ValueError:
        return che_chu(chu, bang, cai_dat, dem, them)

    def di(o):
        if isinstance(o, str):
            return che_chu(o, bang, cai_dat, dem, them)
        if isinstance(o, list):
            return [di(v) for v in o]
        if isinstance(o, dict):
            return {k: di(v) for k, v in o.items()}
        return o
    return json.dumps(di(obj), ensure_ascii=False)


def tom_tat(dem):
    """{"so": n, "loai": {"EMAIL": 2, ...}, "chu": "2 email, 1 số điện thoại"}."""
    loai = {}
    for b in dem:
        m = MAU_BIEN.fullmatch(b)
        if m:
            k = m.group(1).rsplit("_", 1)[0]
            loai[k] = loai.get(k, 0) + 1
    chu = ", ".join("%d %s" % (n, TEN_LOAI.get(k, k.lower())) for k, n in sorted(loai.items(), key=lambda x: -x[1]))
    return {"so": len(dem), "loai": loai, "chu": chu}


LOI_NHAC_MODEL = ("\n\n[Lưu ý bảo mật] Một số thông tin trong cuộc trò chuyện đã được thay bằng mã dạng [[LOAI_n]] "
                  "(ví dụ [[EMAIL_1]], [[TEN_2]]). Giữ nguyên chính xác các mã này khi cần nhắc tới (cả trong tham số "
                  "công cụ), không đoán hay tự bịa giá trị thật. Ứng dụng sẽ tự thay lại giá trị thật cho người dùng.")


# ------------------------------------------------------------------ khôi phục (lượt về)
class KhoiPhucDong:
    """Khôi phục biến trong stream: giữ lại phần cuối có thể là biến đang bị cắt ngang ('[[EMA' + 'IL_1]]')."""

    def __init__(self, bang):
        self.bang = bang
        self.dem = ""

    def nap(self, chu):
        self.dem += chu or ""
        i = self.dem.rfind("[")
        if i >= 0 and len(self.dem) - i <= GIU_TOI_DA and "]]" not in self.dem[i:]:
            # có thể là đầu biến: giữ từ dấu '[' (lùi thêm 1 nếu là '[[')
            if i > 0 and self.dem[i - 1] == "[":
                i -= 1
            ra, self.dem = self.dem[:i], self.dem[i:]
        else:
            ra, self.dem = self.dem, ""
        return self.bang.khoi_phuc(ra)

    def xa(self):
        ra, self.dem = self.dem, ""
        return self.bang.khoi_phuc(ra)


def khoi_phuc_obj(o, bang):
    if isinstance(o, str):
        return bang.khoi_phuc(o)
    if isinstance(o, list):
        return [khoi_phuc_obj(v, bang) for v in o]
    if isinstance(o, dict):
        return {k: khoi_phuc_obj(v, bang) for k, v in o.items()}
    return o


# ------------------------------------------------------------------ model trên máy tìm thêm (tùy chọn)
_PROMPT_AI = ("Bạn là bộ lọc dữ liệu nhạy cảm. Đọc văn bản và liệt kê NGUYÊN VĂN (chép đúng từng ký tự như trong văn bản):\n"
              "- ho_ten: họ tên người cụ thể\n- to_chuc: tên công ty, cơ quan, tổ chức cụ thể\n"
              "- dia_chi: địa chỉ nhà, địa chỉ công ty\n"
              "Không liệt kê từ chung chung (\"khách hàng\", \"công ty\"), không liệt kê mã dạng [[...]].\n"
              "Chỉ trả JSON: {\"ho_ten\": [], \"to_chuc\": [], \"dia_chi\": []}")
_LOAI_AI = {"ho_ten": "TEN", "to_chuc": "TO_CHUC", "dia_chi": "DIA_CHI"}


def tim_bang_ai(cac_doan, goi_ollama, model, toi_da_ky_tu=6000):
    """Hỏi model trên máy tìm tên người / tổ chức / địa chỉ. Trả ([(loại, giá trị)], lỗi hoặc "")."""
    ra, loi = [], ""
    for doan in cac_doan:
        if not isinstance(doan, str) or len(doan.strip()) < 20:
            continue
        doan = doan[:toi_da_ky_tu]
        k = hashlib.sha1((model + "\0" + doan).encode("utf-8")).hexdigest()
        with _khoa:
            co = _bo_nho_ai.get(k)
        if co is None:
            try:
                kq = goi_ollama("POST", "/api/chat", {
                    "model": model, "stream": False, "format": "json", "keep_alive": "10m",
                    "options": {"temperature": 0, "num_ctx": 8192},
                    "messages": [{"role": "system", "content": _PROMPT_AI}, {"role": "user", "content": doan}]},
                    timeout=180)
                d = json.loads(((kq.get("message") or {}).get("content")) or "{}")
            except Exception as e:  # Ollama tắt, model lỗi, JSON hỏng -> chỉ dùng lớp quy tắc
                loi = str(e)
                continue
            co = []
            for khoa, loai in _LOAI_AI.items():
                for v in d.get(khoa) or []:
                    v = str(v).strip()
                    if 2 <= len(v) <= 120 and v in doan and not MAU_BIEN.search(v):
                        co.append((loai, v))
            with _khoa:
                _bo_nho_ai[k] = co
                while len(_bo_nho_ai) > 300:
                    _bo_nho_ai.popitem(last=False)
        ra.extend(co)
    return ra, loi
