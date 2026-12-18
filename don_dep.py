"""don_dep.py - Dọn dung lượng cho Qwen Offline (⚙️ Cài đặt → 🧹 Dọn dung lượng).

Chỉ xóa trong danh sách thư mục cố định của app (MUC), không nhận đường dẫn từ trình duyệt.
Xóa nội dung bên trong, giữ lại thư mục gốc; bỏ qua symlink/junction (không đi theo sang nơi khác);
bỏ qua file vừa sửa trong 2 phút (có thể đang được Agent dùng). File log thì làm rỗng thay vì xóa
(app.log đang mở để ghi).
"""
import glob
import os
import shutil
import time

GIAY_BO_QUA = 120

# ma, tên, mô tả (xóa đi thì mất gì), đường dẫn tương đối từ thư mục app, kiểu, chọn sẵn
MUC = [
    ("agent_tmp", "File tạm của Agent", "File nháp trong lúc Agent làm việc. Xóa an toàn.",
     ["data/agent/tmp"], "thu_muc", True),
    ("pycache", "Cache Python", "File biên dịch tạm (__pycache__), tự tạo lại khi mở app.",
     ["__pycache__", "agent/__pycache__", "tests/__pycache__"], "thu_muc", True),
    ("log", "Nhật ký (log)", "app.log, nhật ký Agent, nhật ký cài đặt. Chỉ dùng khi cần tìm lỗi.",
     ["data/app.log", "data/agent/audit.log", "data/setup.log"], "lam_rong", True),
    ("an_danh", "Bảng biến ẩn danh", "Các file biến của proxy ẩn danh (data/an_danh). Câu trả lời cũ đã được "
     "khôi phục sẵn nên không mất gì; lần hỏi sau sẽ tạo biến mới.", ["data/an_danh"], "thu_muc", False),
    ("agent_runs", "Lịch sử chạy Agent", "Mất danh sách các lần chạy trong tab Lịch sử của 🤖 Agent.",
     ["data/agent/runs"], "thu_muc", False),
    ("sao_luu", "Bản sao lưu khi áp dụng code", "Mất nút ↩ Hoàn tác cho những lần đã 💾 Áp dụng vào file.",
     ["data/sao_luu"], "thu_muc", False),
    ("agent_ws", "File AI đã tạo (Word/Excel/PDF...)", "⚠ Xóa các file trong data/agent_ws. "
     "Chép file cần giữ ra chỗ khác trước. Nút tải trong các tin nhắn cũ sẽ không mở được nữa.",
     ["data/agent_ws"], "thu_muc", False),
    ("cai_dat", "Bộ cài đã tải (Python, Ollama, thư viện)", "Chỉ cần khi cài lại trên máy không có mạng; "
     "setup.bat sẽ tải lại nếu cần.", ["cai_dat"], "thu_muc", False),
]

_thu_muc_app = ""


def khoi_tao(thu_muc_app):
    global _thu_muc_app
    _thu_muc_app = os.path.abspath(thu_muc_app)


def _la_lien_ket(p):
    return os.path.islink(p) or (hasattr(os.path, "isjunction") and os.path.isjunction(p))


def _duong_dan(tuong_doi):
    p = os.path.abspath(os.path.join(_thu_muc_app, tuong_doi.replace("/", os.sep)))
    if os.path.commonpath([_thu_muc_app, p]) != _thu_muc_app or p == _thu_muc_app:
        raise ValueError("Đường dẫn ngoài thư mục app: " + tuong_doi)
    return p


def _duyet(goc):
    """Mọi file trong goc (không đi qua liên kết): [(đường dẫn, byte, mtime)]."""
    ra = []
    for tm, cac_tm, cac_file in os.walk(goc):
        cac_tm[:] = [x for x in cac_tm if not _la_lien_ket(os.path.join(tm, x))]
        for ten in cac_file:
            p = os.path.join(tm, ten)
            try:
                st = os.lstat(p)
                ra.append((p, st.st_size, st.st_mtime))
            except OSError:
                pass
    return ra


def _do_muc(muc):
    tong = so = 0
    for tuong_doi in muc[3]:
        p = _duong_dan(tuong_doi)
        if muc[4] == "lam_rong":
            if os.path.isfile(p):
                tong += os.path.getsize(p)
                so += 1
        elif os.path.isdir(p) and not _la_lien_ket(p):
            for _, b, _ in _duyet(p):
                tong += b
                so += 1
    return tong, so


def thong_ke():
    ra = []
    for m in MUC:
        b, so = _do_muc(m)
        ra.append({"ma": m[0], "ten": m[1], "mo_ta": m[2], "duong_dan": m[3], "byte": b, "so_file": so,
                   "chon_san": m[5]})
    try:
        du = shutil.disk_usage(_thu_muc_app)
        o_dia = {"ten": os.path.splitdrive(_thu_muc_app)[0] or "/", "trong": du.free, "tong": du.total}
    except OSError:
        o_dia = None
    return {"muc": ra, "o_dia": o_dia}


def _xoa_trong_thu_muc(goc, kq):
    """Xóa file trong goc (trừ file vừa sửa), rồi xóa các thư mục con đã rỗng."""
    gio = time.time()
    for p, b, mtime in _duyet(goc):
        if gio - mtime < GIAY_BO_QUA:
            kq["bo_qua"] += 1
            continue
        try:
            os.remove(p)
            kq["byte"] += b
            kq["so_file"] += 1
        except OSError as e:
            kq["loi"].append(f"{os.path.relpath(p, _thu_muc_app)}: {e.strerror or e}")
    for tm, cac_tm, _ in os.walk(goc, topdown=False):
        for x in cac_tm:
            con = os.path.join(tm, x)
            if not _la_lien_ket(con):
                try:
                    os.rmdir(con)  # chỉ xóa được khi đã rỗng
                except OSError:
                    pass


def don(ds_ma):
    kq = {"byte": 0, "so_file": 0, "bo_qua": 0, "loi": []}
    chon = set(ds_ma or [])
    for m in MUC:
        if m[0] not in chon:
            continue
        for tuong_doi in m[3]:
            p = _duong_dan(tuong_doi)
            if m[4] == "lam_rong":
                if os.path.isfile(p):
                    try:
                        b = os.path.getsize(p)
                        with open(p, "w", encoding="utf-8"):
                            pass
                        kq["byte"] += b
                        kq["so_file"] += 1
                    except OSError as e:
                        kq["loi"].append(f"{tuong_doi}: {e.strerror or e}")
            elif os.path.isdir(p) and not _la_lien_ket(p):
                _xoa_trong_thu_muc(p, kq)
    kq["loi"] = kq["loi"][:20]
    return kq


# ------------------------------------------------------------------ cuộc trò chuyện
def _file_hoi_thoai(thu_muc_ht, so_ngay, tru):
    """File hội thoại không sửa trong so_ngay ngày (so_ngay <= 0: tất cả), trừ các mã trong tru."""
    moc = time.time() - so_ngay * 86400 if so_ngay > 0 else None
    tru = set(tru or [])
    ra = []
    for p in glob.glob(os.path.join(thu_muc_ht, "*.json")):
        ma = os.path.splitext(os.path.basename(p))[0]
        if ma in tru:
            continue
        try:
            st = os.stat(p)
        except OSError:
            continue
        if moc is None or st.st_mtime < moc:
            ra.append((p, st.st_size))
    return ra


def thong_ke_hoi_thoai(thu_muc_ht, so_ngay, tru):
    ds = _file_hoi_thoai(thu_muc_ht, so_ngay, tru)
    tat_ca = glob.glob(os.path.join(thu_muc_ht, "*.json"))
    return {"so": len(ds), "byte": sum(b for _, b in ds), "tong": len(tat_ca),
            "tong_byte": sum(os.path.getsize(p) for p in tat_ca if os.path.isfile(p))}


def xoa_hoi_thoai(thu_muc_ht, so_ngay, tru):
    kq = {"so": 0, "byte": 0, "loi": []}
    for p, b in _file_hoi_thoai(thu_muc_ht, so_ngay, tru):
        try:
            os.remove(p)
            kq["so"] += 1
            kq["byte"] += b
            # bảng biến ẩn danh đi kèm (data/an_danh/<mã>.txt)
            bang = os.path.join(_thu_muc_app, "data", "an_danh", os.path.basename(p)[:-5] + ".txt")
            if os.path.isfile(bang):
                kq["byte"] += os.path.getsize(bang)
                os.remove(bang)
        except OSError as e:
            kq["loi"].append(f"{os.path.basename(p)}: {e.strerror or e}")
    kq["loi"] = kq["loi"][:20]
    return kq
