# DESIGN_AGENT — Thêm "Agent" (kiểu AutoGPT) vào Qwen Offline

Trạng thái: **spec v1** (Sonnet 5.5 viết) · Người implement: Opus 5.5 · Ngày: 2026-12-13

## 1. Yêu cầu gốc (`idea.md`)

Thêm Agent kiểu AutoGPT, chạy với Qwen ngay trong app, làm được:

1. Tạo file Word (docx)
2. Tạo file Excel (xlsx)
3. Tạo file PDF
4. Chạy cmd, python, ps1 script...
5. Tương tác phần mềm khác trên máy

**Bổ sung (2026-12-13):** Hiện Qwen **không tạo được file Word**. Sau bản cập nhật này, người dùng chỉ cần gõ yêu cầu trong **khung chat thường** (ví dụ "viết đơn xin nghỉ phép ra file Word") là Qwen tự gọi tool tạo file `.docx` và trả link tải ngay trong tin nhắn — **không cần mở panel Agent**. Việc phức tạp hơn (nhiều bước, chạy script, điều khiển phần mềm) thì chat chuyển cho Agent. Xem mục 12.

## 2. Quyết định thiết kế (đọc trước khi làm)

| # | Quyết định | Lý do |
|---|---|---|
| D1 | **Không cài AutoGPT thật**. Tự viết vòng lặp agent kiểu AutoGPT (mục tiêu → model chọn tool → chạy → đọc kết quả → lặp đến khi `hoan_thanh`) | AutoGPT thật cần Docker/Node/Postgres, mặc định gọi OpenAI, và lệnh của nó không ổn với model 4–8B. App hiện chỉ dùng thư viện chuẩn, offline. Vòng lặp tự viết ~300 dòng, dùng được tool-calling gốc của Ollama |
| D2 | Phần lõi agent **chỉ dùng thư viện chuẩn Python** (giữ nguyên nguyên tắc của app) | Máy mới chỉ cần `setup.bat` |
| D3 | Thư viện ngoài chỉ cho file Office/PDF: `python-docx`, `openpyxl`, `reportlab`, `pypdf`. Cài bằng `pip install --target thu_vien\` (thư mục cạnh `app.py`), nạp **lười** (import lúc tool chạy). Thiếu thư viện thì tool báo `thieu_thu_vien`, giao diện có nút "Cài thư viện" | Không cần quyền admin; xóa `thu_vien\` là gỡ sạch; không phình `app.py` |
| D4 | Điều khiển phần mềm khác **không dùng thư viện ngoài**: `ctypes` (EnumWindows, SendInput, clipboard) + PowerShell (chụp màn hình bằng System.Drawing, đọc cây điều khiển bằng System.Windows.Automation) | Tránh pyautogui/Pillow/pywinauto |
| D5 | Vòng lặp chạy **ở server** (luồng nền trong `app.py`), giao diện chỉ xem sự kiện và bấm duyệt | Agent chạy lâu, cần dừng/duyệt được, không mất khi tải lại trang |
| D6 | **Duyệt trước khi chạy**: tool nhóm `chay` và `dieu_khien` luôn hỏi người dùng (trừ khi bật tự duyệt trong cài đặt). Nhóm `ghi` tự chạy nếu ghi trong thư mục làm việc. Có danh sách lệnh bị **cấm** không bao giờ chạy | Model nhỏ hay sai; lệnh chạy được là lệnh xóa được |
| D7 | Model dùng **tool-calling gốc của Ollama** (`/api/chat` với `tools`). Model không hỗ trợ `tools` thì dùng giao thức dự phòng trong văn bản (mục 6.4) | `qwen3:*`, `qwen2.5:*` đều hỗ trợ |
| D8 | Tên mới theo kiểu sẵn có: tiếng Việt không dấu (`chay_lenh`, `thu_muc_lam_viec`), giao diện/comment tiếng Việt có dấu. Windows only | Theo phong cách `app.py` |

## 3. Kiến trúc

```
index.html ──(nút 🤖 Agent)── agent.js ──HTTP──► app.py (XuLy._api)
                                                    │  ten.startswith("agent/")
                                                    ▼
                                           agent/api.py      ← T6 (định tuyến + stream)
                                                    │
                                           agent/core.py     ← T1 (vòng lặp, registry, lưu run, chờ duyệt)
                                      ┌─────────┼──────────┬─────────────┐
                              agent/safety.py  tools_file  tools_exec  tools_office  tools_desktop
                                  ← T2         tools_exec ← T3   ← T4        ← T5
                                                    agent/deps.py ← T8 (cài/kiểm tra thư viện)
                                  agent/kieu.py  ← ĐÃ VIẾT SẴN (kiểu dùng chung, xem mục 4)
```

Quy tắc: module chỉ gọi nhau qua API ở mục 4–6. Không import ruột của nhau ngoài `agent.kieu`.

### Cấu trúc thư mục / dữ liệu

```
Ollama_Qwen/
  app.py                  (T6 sửa: thêm route agent/, FILE_TINH, khởi tạo)
  index.html, agent.js    (T7)
  agent/ __init__.py kieu.py core.py safety.py api.py deps.py
         tools_file.py tools_exec.py tools_office.py tools_desktop.py
  thu_vien/               (pip --target, T8; thêm vào .gitignore nếu có)
  tests/ test_*.py        (unittest, chỉ stdlib; mỗi task tự viết test của mình)
  data/agent_ws/          Thư mục làm việc mặc định của agent (file agent tạo ra nằm ở đây)
  data/agent/runs/<run_id>.json    Hồ sơ một lần chạy (mục 6.2)
  data/agent/audit.log             Nhật ký mọi tool đã chạy (mục 5.2)
```

## 4. API nội bộ: hợp đồng tool (`agent/kieu.py`, đã có sẵn — đọc file đó)

Mọi tool là `ToolDef(ten, mo_ta, tham_so, nhom, ham, thu_vien)`; `ham(args: dict, ctx: Ctx) -> dict`.

Kết quả trả về luôn là dict từ `ok(...)` hoặc `loi(...)`:

```json
{"ok": true,  "ketqua": "Đã tạo bao_cao.docx (3 trang)", "files": ["bao_cao.docx"], "loi": ""}
{"ok": false, "ketqua": "", "files": [], "loi": "Thiếu thư viện python-docx. Bấm 'Cài thư viện'.", "ma": "thieu_thu_vien"}
```

- `files`: đường dẫn **tương đối** so với `ctx.goc`, dùng `/`.
- Tool có thể `raise LoiTool("...")`; core đổi thành `loi(...)`. Exception khác → core ghi log, trả `loi("Lỗi nội bộ tool: ...")`.
- Tool dài (> vài giây) phải kiểm tra `ctx.dung.is_set()` và gọi `ctx.tien_do("...")`.
- Chuỗi trả cho model tối đa ~6000 ký tự (core sẽ cắt tiếp nếu dài hơn, đừng dựa vào đó).
- Mỗi `tools_*.py` xuất đúng một hàm: `def lay_tools() -> list[ToolDef]`. Không có tác dụng phụ khi import.

### 4.1 Danh sách tool (tên, tham số, nhóm)

Kiểu tham số theo JSON Schema; `?` = tùy chọn. Đường dẫn file luôn **tương đối thư mục làm việc** trừ khi ghi khác.

**tools_file.py (T3)** — nhóm `doc`/`ghi`

| Tool | Nhóm | Tham số | Trả về (`ketqua`) |
|---|---|---|---|
| `liet_ke_thu_muc` | doc | `duong_dan?`="." , `de_quy?`=false, `toi_da?`=200 | Danh sách "tên · kích thước" mỗi dòng |
| `doc_file` | doc | `duong_dan`, `toi_da_ky_tu?`=6000 | Nội dung chữ (tự nhận mã hóa UTF-8/BOM/cp932) |
| `ghi_file` | ghi | `duong_dan`, `noi_dung`, `them_vao?`=false | "Đã ghi N byte"; `files`=[duong_dan] |
| `tim_file` | doc | `mau` (glob, vd `*.xlsx`), `noi_dung?` (từ khóa trong file chữ) | Danh sách file khớp |

**tools_exec.py (T3)** — nhóm `chay`

| Tool | Tham số | Hành vi |
|---|---|---|
| `chay_lenh` | `lenh`, `shell?`="cmd"\|"powershell"(mặc định cmd), `thu_muc?`=".", `gioi_han_giay?`=60 | Chạy 1 lệnh, gom stdout+stderr (UTF-8 an toàn), trả mã thoát. Hết giờ → kill cả cây tiến trình, `ma="het_gio"` |
| `chay_python` | `ma?` (đoạn code) hoặc `duong_dan?` (file .py), `doi_so?`=[], `gioi_han_giay?`=60 | Chạy bằng `sys.executable -I`-không (cần import `thu_vien`: thêm `thu_vien\` vào `PYTHONPATH`). Code `ma` ghi ra `data/agent/tmp/<run_id>_<n>.py` trước khi chạy |
| `chay_ps1` | `ma?` hoặc `duong_dan?`, `gioi_han_giay?`=60 | `powershell -NoProfile -ExecutionPolicy Bypass -File`, mã hóa UTF-8 BOM cho file tạm |

Chung: ẩn cửa sổ (`CREATE_NO_WINDOW`), `stdin=DEVNULL`, cwd=thư mục làm việc (hoặc `thu_muc` nằm trong đó), cắt output giữ **đầu 2000 + cuối 3000 ký tự** kèm "[... lược N ký tự ...]". Danh sách file mới/đổi trong thư mục làm việc sau khi chạy → `files` (so sánh trước/sau theo mtime+size).

**tools_office.py (T4)** — nhóm `ghi`, `thu_vien` ghi rõ

Khối nội dung dùng chung cho `tao_docx` và `tao_pdf` (`khoi`):

```json
{"loai":"tieu_de","cap":1,"chu":"Báo cáo tháng 12"}
{"loai":"doan","chu":"Đoạn văn...","dam?":false,"nghieng?":false,"can_le?":"trai|giua|phai|deu"}
{"loai":"danh_sach","muc":["a","b"],"co_so?":false}
{"loai":"bang","hang":[["Tên","SL"],["A","3"]],"dong_dau_la_tieu_de?":true}
{"loai":"anh","duong_dan":"hinh.png","rong_cm?":12}
{"loai":"ngat_trang"}
```

| Tool | Tham số | Ghi chú |
|---|---|---|
| `tao_docx` | `duong_dan` (.docx), `tieu_de?`, `noi_dung`: list `khoi` | python-docx. Font mặc định Calibri 11; tiếng Việt/Nhật không lỗi |
| `doc_docx` | `duong_dan` | Trả chữ theo thứ tự (đoạn + bảng dạng `a \| b`) |
| `tao_xlsx` | `duong_dan` (.xlsx), `sheets`: list `{ten, hang: [[...]], dong_dau_dam?:true, do_rong_cot?:{"A":20}, dong_bang_dau?:true}` | openpyxl. Giá trị chuỗi bắt đầu bằng `=` là công thức; số giữ kiểu số. Tên sheet ≤ 31 ký tự, bỏ ký tự cấm |
| `doc_xlsx` | `duong_dan`, `sheet?`, `toi_da_dong?`=100 | Trả bảng dạng TSV; công thức trả cả giá trị đã tính (`data_only`) và công thức nếu có |
| `sua_xlsx` | `duong_dan`, `sheet`, `o`: `{"A1": giá_trị,...}` | Giữ nguyên phần còn lại của file |
| `tao_pdf` | `duong_dan` (.pdf), `tieu_de?`, `noi_dung`: list `khoi` | reportlab. **Nhúng font Unicode**: ưu tiên `C:\Windows\Fonts\arial.ttf`, rồi `segoeui.ttf`, `tahoma.ttf`; tiếng Việt có dấu phải hiện đúng. Nhật: `meiryo.ttc`/`msgothic.ttc` nếu có chữ CJK. Khổ A4 |
| `doc_pdf` | `duong_dan`, `trang?`="1-3" | pypdf, trả chữ |

Thư viện: `tao_docx/doc_docx` → `["docx"]`; `*_xlsx` → `["openpyxl"]`; `tao_pdf` → `["reportlab"]`; `doc_pdf` → `["pypdf"]`.

**tools_desktop.py (T5)** — nhóm `dieu_khien` (trừ các tool `doc`)

| Tool | Nhóm | Tham số | Trả về |
|---|---|---|---|
| `liet_ke_cua_so` | doc | — | Mỗi dòng: `hwnd · tên tiến trình · tiêu đề` (chỉ cửa sổ nhìn thấy, có tiêu đề) |
| `mo_chuong_trinh` | dieu_khien | `duong_dan` (exe hoặc file/URL), `doi_so?`=[] | Mở bằng `os.startfile`/`Popen`; trả pid nếu biết |
| `chon_cua_so` | dieu_khien | `tieu_de` (khớp chứa, không phân biệt hoa thường) hoặc `hwnd` | Đưa cửa sổ lên trước (restore + SetForegroundWindow) |
| `doc_giao_dien` | doc | `tieu_de?` (mặc định cửa sổ đang chọn), `toi_da?`=150 | Cây điều khiển (UI Automation qua PowerShell): `loai · tên · automation_id` mỗi dòng |
| `bam_phim` | dieu_khien | `phim`: vd `"ctrl+s"`, `"alt+f4"`, `"enter"` | SendInput. Hỗ trợ ctrl/alt/shift/win, F1–F12, enter, tab, esc, mũi tên... |
| `go_chu` | dieu_khien | `chu`, `tre_ms?`=10 | Gõ bằng SendInput KEYEVENTF_UNICODE (gõ được tiếng Việt/Nhật) |
| `nhap_chuot` | dieu_khien | `x`, `y` (toạ độ màn hình), `nut?`="trai"\|"phai", `so_lan?`=1 | Di chuyển + nhấp |
| `chup_man_hinh` | doc | `duong_dan?`="man_hinh.png", `cua_so?` (tiêu đề) | Lưu PNG vào thư mục làm việc (PowerShell + System.Drawing); `files`=[...] |
| `doc_clipboard` / `ghi_clipboard` | doc / dieu_khien | — / `chu` | Clipboard Unicode bằng ctypes |
| `cho` | doc | `giay` (0.1–30) | Ngủ có kiểm tra `ctx.dung` (để chờ ứng dụng mở) |

Model chữ không xem được ảnh; `chup_man_hinh` chủ yếu để người dùng xem và để `doc_giao_dien` làm "mắt" của agent.

**Tool tích hợp sẵn trong core (T1)** (không nằm trong module nào)

| Tool | Tham số | Ý nghĩa |
|---|---|---|
| `hoan_thanh` | `tom_tat`, `files?`=[] | Báo xong mục tiêu → kết thúc run (`ly_do="xong"`) |
| `hoi_lai` | `cau_hoi` | Dừng chờ người dùng trả lời (sự kiện `cho_tra_loi`) |

## 5. Module an toàn `agent/safety.py` (T2)

### 5.1 API

```python
def duong_dan_an_toan(goc: str, p: str, *, ghi: bool = False) -> str
    # p tương đối (hoặc tuyệt đối nằm trong goc) -> đường dẫn tuyệt đối đã realpath.
    # Raise LoiTool(ma="bi_cam") nếu thoát ra ngoài goc (.., symlink/junction, ổ khác, UNC, "C:..."),
    # chạm vào .git, hoặc (ghi=True) ghi đè file hệ thống/.exe/.dll/.bat trong goc? -> cho phép, chỉ cấm ngoài goc.

def kiem_tra(tool: ToolDef, args: dict, ctx: Ctx) -> dict
    # -> {"hanh_dong": "cho_phep"|"can_duyet"|"cam", "ly_do": str}
    # Quy tắc:
    #  1. Lệnh nằm trong danh sách CẤM (5.3) -> "cam" (kể cả khi đã bật tự duyệt)
    #  2. nhom "doc" -> "cho_phep"
    #  3. nhom "ghi" -> "cho_phep" nếu mọi đường dẫn trong args nằm trong ctx.goc, ngược lại "can_duyet"
    #  4. nhom "chay"/"dieu_khien" -> "cho_phep" nếu nhóm đó nằm trong ctx.cai_dat["agent_tu_duyet"], ngược lại "can_duyet"
    #  ly_do là câu tiếng Việt hiển thị cho người dùng ("Chạy lệnh trên máy bạn: ...")

def audit(run_id: str, su_kien: dict) -> None      # nối 1 dòng JSON vào data/agent/audit.log (UTF-8), không bao giờ raise
def rut_gon(chu: str, toi_da: int) -> str          # cắt giữ đầu+cuối, chèn "[... lược N ký tự ...]"
```

### 5.2 Nhật ký audit (`data/agent/audit.log`, mỗi dòng 1 JSON)

```json
{"luc": 1765600000.1, "run_id": "ab12", "buoc": 3, "tool": "chay_lenh", "tham_so": {"lenh": "dir"}, "quyet_dinh": "tu_duyet|nguoi_duyet|tu_choi|cam", "ok": true}
```

### 5.3 Danh sách cấm (regex, không phân biệt hoa thường, kiểm tra trên `lenh`/`ma` của `chay_*`)

`format\s+[a-z]:`, `diskpart`, `del\s+.*(/s|-recurse).*([a-z]:\\|\\\*)` (xóa đệ quy ở gốc ổ), `rd\s+/s.*[a-z]:\\\s*$`, `Remove-Item.*-Recurse.*(\s[a-z]:\\\s*$|\$env:(USERPROFILE|SystemRoot))`, `reg\s+delete\s+HKLM`, `bcdedit`, `shutdown`, `cipher\s+/w`, `vssadmin\s+delete`, `net\s+user\s+.*\/add`, tải rồi chạy (`Invoke-Expression.*(DownloadString|iwr)`, `iex.*http`), `Set-MpPreference`, `Stop-Process.*-Name\s+(explorer|winlogon)`. T2 viết thêm test cho từng mẫu và cho **mẫu không bị cấm nhầm** (`dir`, `echo`, `python -V`, `del tam.txt`).

## 6. Core `agent/core.py` (T1) và API HTTP `agent/api.py` (T6)

### 6.1 API Python của core

```python
def khoi_tao(thu_muc_app: str, ollama_url: str, doc_cai_dat: Callable[[], dict], ghi_log: Callable[..., None]) -> None
    # Gọi 1 lần từ app.main(). Tạo data/agent/..., đăng ký tool từ 4 module (mỗi module bọc try/except:
    # module lỗi import -> ghi log, bỏ qua, các module khác vẫn chạy), thêm thu_vien/ vào sys.path.

def ds_tool() -> list[dict]
    # [{"ten","mo_ta","nhom","tham_so","san_sang":bool,"thieu":["docx"]}...]  (san_sang=False nếu thiếu thu_vien)

def bat_dau(muc_tieu: str, *, model: str = "", thu_muc: str = "", toi_da_buoc: int = 0) -> str
    # Tạo run, chạy luồng nền, trả run_id. Giá trị rỗng/0 lấy từ cài đặt. Raise ValueError nếu muc_tieu rỗng.

def su_kien(run_id: str, tu_seq: int = 0, cho_giay: float = 25.0) -> tuple[list[dict], bool]
    # Long-poll: trả (các sự kiện có seq > tu_seq, run_da_ket_thuc). Chờ tối đa cho_giay nếu chưa có sự kiện mới.

def duyet(run_id: str, buoc: int, quyet_dinh: str, ghi_chu: str = "") -> None   # "dong_y" | "tu_choi"
def tra_loi(run_id: str, cau_tra_loi: str) -> None                                # cho tool hoi_lai
def dung(run_id: str) -> None                                                     # set ctx.dung, mở khóa mọi chỗ đang chờ
def ds_run() -> list[dict]                                                        # [{run_id, muc_tieu, luc, trang_thai, model}] mới nhất trước
def doc_run(run_id: str) -> dict                                                  # hồ sơ đầy đủ (6.2); raise KeyError nếu không có
def duong_dan_file(run_id: str, p: str) -> str                                    # file kết quả để tải (đi qua safety.duong_dan_an_toan)
```

Lỗi ném ra: `KeyError` (run không tồn tại), `ValueError` (tham số sai), `RuntimeError` (đã có run đang chạy — **chỉ cho 1 run chạy cùng lúc**, máy CPU yếu).

### 6.2 Hồ sơ run `data/agent/runs/<run_id>.json`

```json
{
  "run_id": "mx9k2a", "muc_tieu": "Tạo bảng lương mẫu ra Excel", "model": "qwen3:8b",
  "goc": "C:\\...\\data\\agent_ws", "luc_bat_dau": 1765600000.0, "luc_ket_thuc": 1765600100.0,
  "trang_thai": "dang_chay|cho_duyet|cho_tra_loi|xong|dung|loi|het_buoc",
  "tom_tat": "…", "files": ["luong.xlsx"],
  "buoc": [{"so": 1, "ten": "tao_xlsx", "tham_so": {…}, "nhom": "ghi", "quyet_dinh": "tu_duyet", "ok": true, "ketqua": "…(đã cắt)", "files": ["luong.xlsx"], "luc": 1765600010.0}],
  "su_kien": [ … toàn bộ sự kiện, tối đa 2000 …]
}
```

Ghi bằng ghi-tạm-rồi-đổi-tên (như `ghi_json_an_toan` của app). Run đang `dang_chay` lúc app khởi động lại → đánh dấu `loi` ("App tắt giữa chừng").

### 6.3 Sự kiện (`su_kien`) — mỗi sự kiện có `seq` (tăng dần từ 1), `luc` (epoch giây), `loai`

| `loai` | Trường thêm | Khi nào |
|---|---|---|
| `bat_dau` | `run_id, muc_tieu, model, goc` | Đầu run |
| `suy_nghi` | `chu` | Delta `message.thinking` (gộp mỗi ≥ 200ms để đỡ spam) |
| `noi_dung` | `chu` | Delta `message.content` |
| `goi_tool` | `buoc, ten, tham_so, nhom` | Model yêu cầu tool |
| `cho_duyet` | `buoc, ten, tham_so, ly_do` | `kiem_tra` trả `can_duyet`. Run tạm dừng |
| `da_duyet` | `buoc, quyet_dinh` (`tu_duyet\|dong_y\|tu_choi\|cam`) | Sau khi có quyết định |
| `tien_do` | `buoc, chu` | Tool gọi `ctx.tien_do` |
| `ket_qua_tool` | `buoc, ok, ketqua, loi, files` | Tool xong (`ketqua` cắt 1500 ký tự cho giao diện; model nhận bản ≤ 6000) |
| `cho_tra_loi` | `cau_hoi` | Tool `hoi_lai` |
| `loi` | `thong_bao` | Lỗi vòng lặp (Ollama sập...) |
| `ket_thuc` | `ly_do` (`xong\|dung\|het_buoc\|loi`), `tom_tat`, `files` | Cuối run, luôn là sự kiện cuối |

### 6.4 Vòng lặp

```
messages = [system(prompt agent) , user(muc_tieu)]
for buoc in 1..toi_da_buoc:
    gọi POST {ollama}/api/chat stream, tools=[schema các tool san_sang + hoan_thanh + hoi_lai], think=False
        options: temperature=0.2, num_ctx=cai_dat.num_ctx (tối thiểu 8192)
    gom content/thinking/tool_calls, phát sự kiện
    không có tool_calls -> coi là xong (tom_tat = content) -> ket_thuc("xong")
    với mỗi tool_call: kiem_tra -> (duyệt) -> chạy -> thêm {"role":"tool","tool_name":..,"content": kết quả ≤ 6000}
    ctx.dung set -> ket_thuc("dung") ngay
hết bước -> ket_thuc("het_buoc")
```

- **Thu gọn ngữ cảnh**: ước lượng token = ký tự/3. Vượt 70% `num_ctx` thì thay nội dung các message `tool` cũ (trừ 4 gần nhất) bằng `"[kết quả cũ đã lược]"`.
- **Chống lặp**: cùng `ten`+`tham_so` 3 lần liên tiếp → chèn message hệ thống "Bạn đang lặp lại. Đổi cách khác hoặc gọi hoan_thanh/hoi_lai."; lặp 5 lần → `ket_thuc("loi")`.
- **Tool lạ / tham số sai** (model bịa tên): trả `loi("Tool 'x' không tồn tại. Các tool có: ...")` cho model, không ném lỗi, tính là 1 bước.
- **`arguments` có thể là chuỗi JSON** thay vì dict (một số bản Ollama) → `json.loads`.
- **Giao thức dự phòng** (model không có capability `tools`): thêm vào system prompt hướng dẫn trả `<tool_call>{"name":"…","arguments":{…}}</tool_call>`, core tự parse từ `content` bằng regex. Test bằng Ollama giả.
- **System prompt** (tiếng Việt, ngắn, ≤ 400 token): vai trò, thư mục làm việc, quy tắc "mỗi lượt gọi một tool, đọc kết quả rồi mới đi tiếp", "file tạo ra phải nằm trong thư mục làm việc", "xong thì gọi hoan_thanh", "không chắc thì hoi_lai", nhắc là Windows + PowerShell 5.1 (không `&&`).
- Lỗi mạng Ollama: thử lại 1 lần sau 2 giây, rồi `loi`.

### 6.5 API HTTP (`/api/agent/...`) — `agent/api.py`

Tất cả trả JSON UTF-8 `{...}`; lỗi trả `{"error": "thông báo tiếng Việt"}` kèm mã HTTP (400 tham số, 404 không có run, 409 đang có run khác chạy, 501 chưa sẵn sàng). Đi qua kiểm tra `Host/Origin` sẵn có của `XuLy._nguon_hop_le`.

| Phương thức + đường dẫn | Body / query | Trả về |
|---|---|---|
| `GET /api/agent/tools` | — | `[{ten, mo_ta, nhom, san_sang, thieu}]` |
| `POST /api/agent/run` | `{muc_tieu, model?, thu_muc?, toi_da_buoc?}` | `{"run_id": "…"}` · 400 nếu `muc_tieu` rỗng · 409 nếu đang có run |
| `GET /api/agent/events?run_id=&tu=0` | query | `{"su_kien":[…], "xong": bool}` — long-poll tối đa 25s (đơn giản và chịu được tải lại trang hơn SSE). Giao diện gọi lặp với `tu` = seq cuối |
| `POST /api/agent/approve` | `{run_id, buoc, quyet_dinh:"dong_y"\|"tu_choi", ghi_chu?}` | `{"ok":true}` |
| `POST /api/agent/answer` | `{run_id, cau_tra_loi}` | `{"ok":true}` |
| `POST /api/agent/stop` | `{run_id}` | `{"ok":true}` |
| `GET /api/agent/runs` | — | `[{run_id, muc_tieu, luc, trang_thai, model}]` |
| `GET /api/agent/runs/<run_id>` | — | Hồ sơ đầy đủ (6.2) |
| `GET /api/agent/file?run_id=&p=` | query (`p` tương đối) | Nội dung file (`Content-Disposition: attachment`, MIME theo đuôi); 403 nếu ra ngoài thư mục làm việc |
| `POST /api/agent/open` | `{run_id, p?}` | Mở file (hoặc thư mục làm việc) bằng `os.startfile`: `{"ok":true}` |
| `GET /api/agent/deps` | — | `[{goi, module, da_cai, phien_ban}]` (từ T8) |
| `POST /api/agent/deps/install` | `{goi?:[…]}` (rỗng = tất cả) | NDJSON: `{"dong":"…"}` từng dòng log pip, cuối `{"xong":true,"ok":bool}` |

`api.py` đưa ra một hàm duy nhất cho `app.py`: `xu_ly(handler, pt: str, ten: str) -> bool` (`ten` là phần sau `agent/`, trả `True` nếu đã xử lý). `handler` là `XuLy` (dùng `handler._doc_body()`, `handler.gui_json(d, ma)`, `handler.path` để lấy query). Phần stream NDJSON của deps/install tự ghi vào `handler.wfile` giống `chuyen_tiep_stream`.

### 6.6 Cài đặt mới (thêm vào `CAI_DAT_MAC_DINH` trong `app.py`, sửa được qua `PUT /api/settings`)

| Khóa | Mặc định | Ý nghĩa |
|---|---|---|
| `agent_thu_muc` | `""` | Thư mục làm việc; rỗng = `data/agent_ws` |
| `agent_toi_da_buoc` | `20` | Số bước tối đa mỗi run (1–100) |
| `agent_tu_duyet` | `[]` | Danh sách nhóm tự duyệt, tập con của `["chay","dieu_khien"]` |
| `agent_model` | `""` | Rỗng = dùng `model` chính |
| `agent_gioi_han_giay` | `60` | Giới hạn mặc định cho `chay_*` |
| `chat_dung_agent` | `true` | Chat thường được gọi tool tạo file Office/PDF (mục 12) |

## 7. Thư viện — `agent/deps.py` (T8)

```python
GOI = [  # (tên pip, module import, dùng cho)
  ("python-docx", "docx", "Word"), ("openpyxl", "openpyxl", "Excel"),
  ("reportlab", "reportlab", "PDF"), ("pypdf", "pypdf", "Đọc PDF"),
]
THU_MUC_THU_VIEN: str            # <thư mục app>/thu_vien
def them_vao_sys_path() -> None  # chèn THU_MUC_THU_VIEN vào sys.path nếu tồn tại (idempotent)
def trang_thai() -> list[dict]   # [{"goi","module","da_cai":bool,"phien_ban":str|None,"dung_cho":str}]
def cai(goi: list[str] | None, ghi_dong: Callable[[str], None]) -> bool
    # chạy: [sys.executable, "-m", "pip", "install", "--target", THU_MUC_THU_VIEN, "--upgrade", *goi]
    # CREATE_NO_WINDOW, đọc từng dòng đẩy qua ghi_dong, trả True nếu mã thoát 0. Không cần admin.
    # Dùng được pythonw (stdout=PIPE). Bắt lỗi "No module named pip" -> hướng dẫn chạy `python -m ensurepip`.
```

`setup.bat` thêm bước **[5/6] Thư viện cho Agent** (hỏi `C/k`, `/auto` thì cài luôn) gọi `python -c "from agent import deps; ..."`; bước shortcut thành [6/6]. README thêm mục Agent.

## 8. Giao diện (T7)

- Nút **🤖 Agent** trên thanh trên cùng cạnh **📁 Dự án**, mở panel bên phải (hoặc chế độ toàn màn hình khung chat) — giữ nguyên phong cách `index.html` hiện có (biến CSS, giao diện sáng/tối).
- Panel gồm: ô **Mục tiêu** (nhiều dòng) + nút **▶ Chạy** / **⏹ Dừng**; thanh trạng thái (model, bước n/N); **dòng thời gian** các sự kiện (suy nghĩ thu gọn, nội dung, thẻ tool với tham số và kết quả thu gọn được, màu theo nhóm doc/ghi/chay/dieu_khien); danh sách **file kết quả** (nút Tải, Mở); cột **Lịch sử run**.
- **Hộp duyệt** nổi khi gặp `cho_duyet`: hiển thị tool, tham số (code/lệnh định dạng đẹp), lý do; nút **Cho chạy** / **Từ chối** (+ ô ghi chú); phím Enter/Esc. Có tích **"Luôn cho phép nhóm này trong run này"** (chỉ giao diện: gửi `dong_y` cho các lần sau, không đổi cài đặt).
- Khi `cho_tra_loi` → ô nhập trả lời.
- Panel **Thư viện**: gọi `GET deps`; nếu thiếu → nút **Cài thư viện** (stream log vào hộp chữ).
- Cài đặt Agent trong ⚙️ Cài đặt: thư mục làm việc (dùng `ws/chon`-giống hoặc nhập tay), số bước tối đa, tự duyệt từng nhóm (cảnh báo đỏ khi bật `chay`), model riêng.
- Tải lại trang giữa chừng: đọc `GET runs`, nếu có run `dang_chay|cho_duyet` thì nối lại `events` từ `tu=0`.
- Toàn bộ chữ trên giao diện: tiếng Việt có dấu. Dùng `textContent`/hàm escape sẵn có, **không** `innerHTML` với dữ liệu từ model/tool (XSS).
- Logic JS nằm trong file mới `agent.js` (T6 thêm route tĩnh `/agent.js`); `index.html` chỉ thêm nút, thẻ container, CSS và `<script src="/agent.js">`.

## 9. Danh sách task, chủ sở hữu file, phụ thuộc

Mỗi task **chỉ được sửa file của mình**. Cần thay đổi hợp đồng → dừng, ghi ở mục "Đề nghị đổi API" cuối báo cáo của task; người điều phối (Sonnet) cập nhật file này.

| Task | File sở hữu | Dùng API của | Giả lập (stub) khi chưa có |
|---|---|---|---|
| **T1 Core** (+ mục 12.1) | `agent/core.py`, `tests/test_core.py` | `kieu`, `safety` (mục 5.1), `deps.them_vao_sys_path`, `tools_*.lay_tools` | Tự viết `safety` giả và tool giả trong test; Ollama giả bằng `http.server` |
| **T2 Safety** | `agent/safety.py`, `tests/test_safety.py` | `kieu` | — |
| **T3 File+Exec** | `agent/tools_file.py`, `agent/tools_exec.py`, `tests/test_tools_file_exec.py` | `kieu`, `safety.duong_dan_an_toan`, `safety.rut_gon` | Nếu `safety` chưa có: `try: from agent import safety` rồi fallback cục bộ tạm trong test (không commit fallback vào module) |
| **T4 Office** | `agent/tools_office.py`, `tests/test_tools_office.py` | `kieu`, `safety.duong_dan_an_toan` | Như T3. Test cần python-docx/openpyxl/reportlab: tự `pip install --target thu_vien` để chạy thử |
| **T5 Desktop** | `agent/tools_desktop.py`, `tests/test_tools_desktop.py` | `kieu`, `safety.duong_dan_an_toan` | Như T3. Test tự động mở `notepad.exe`, gõ chữ, đọc cây UI, chụp ảnh rồi đóng |
| **T6 API+app.py** (+ mục 12.2) | `agent/api.py`, **sửa tối thiểu** `app.py`, `tests/test_api.py` | `core` (mục 6.1) | `core` giả (module nhỏ cùng API) để test định tuyến |
| **T7 UI** (+ mục 12.3, sửa `chayAI` trong `index.html`) | `agent.js`, **sửa** `index.html` | HTTP mục 6.5 | Server giả bằng `http.server` trả dữ liệu mẫu để xem giao diện |
| **T9 Markdown** (mục 13) | `agent/tools_markdown.py`, `tests/test_tools_markdown.py`; **sửa**: `agent/core.py` (CHAT_TOOLS, MODULE_TOOL, `ds_tool_chat`), `agent/api.py` (`gon`), `app.py` (khóa `chat_tool_gon`), `index.html`, `agent.js` | `kieu`, `tools_office` (hàm dựng) | — |
| **T8 Deps+Setup** | `agent/deps.py`, `setup.bat`, `README.md`, `tests/test_deps.py` | — | — |

Sửa `app.py` (T6) gồm đúng 5 chỗ: (1) thêm `"/agent.js": ("agent.js", "text/javascript; charset=utf-8")` vào `FILE_TINH`; (2) thêm 6 khóa vào `CAI_DAT_MAC_DINH` (mục 6.6) và cho phép chúng trong `PUT /api/settings`; (3) trong `_api`: `if ten.startswith("agent/") and agent_api.xu_ly(self, pt, ten[6:]): return`; (4) trong `main()` gọi `core.khoi_tao(THU_MUC, OLLAMA, doc_cai_dat, ghi_log)` bọc `try/except` (Agent lỗi không được làm sập app); (5) khi tắt: `core.dung_tat_ca()` (T1 cung cấp `dung_tat_ca()` — dừng mọi run, không raise). `import agent...` đặt trong `try/except ImportError`.

Thứ tự thực hiện: **Giai đoạn A** (đã xong) spec + `kieu.py` → **Giai đoạn B** T1–T8 chạy song song → **Giai đoạn C** ghép + chạy thử toàn bộ (mục 10) → **Giai đoạn D** `/code-review` và viết report.

## 12. Tích hợp vào chat thường ("Qwen gọi AutoGPT tạo Word ngay trong yêu cầu")

Vòng lặp tool của chat nằm ở trình duyệt (`chayAI` trong `index.html`, hiện chỉ có tool đọc file dự án). Mở rộng như sau, **không đổi kiến trúc**:

**12.1 Core (T1)** thêm:

```python
CHAT_TOOLS = ["tao_docx","doc_docx","tao_xlsx","doc_xlsx","sua_xlsx","tao_pdf","doc_pdf","ghi_file","doc_file","liet_ke_thu_muc"]
def ds_tool_chat() -> list[dict]                      # schema Ollama ({"type":"function","function":{...}}) của CHAT_TOOLS đang san_sang, + tool ảo giao_agent
def chay_tool_don(ten: str, tham_so: dict, *, thu_muc: str = "") -> dict
    # Chạy ĐỒNG BỘ 1 tool thuộc CHAT_TOOLS (qua safety.kiem_tra; chỉ nhóm doc/ghi nên không bao giờ cần duyệt;
    # "can_duyet"/"cam" -> trả loi(...)). Ctx.run_id = "chat". Ghi audit. Raise KeyError nếu ten không thuộc CHAT_TOOLS.
    # Trả {"ok","ketqua","files","loi","ma?"}.
```
Tool ảo `giao_agent` — tham số `{"muc_tieu": str}`, mô tả: "Giao việc phức tạp (nhiều bước, chạy script, điều khiển phần mềm khác) cho Agent". Chỉ có trong schema, không chạy qua `chay_tool_don` (giao diện tự gọi `POST agent/run`).

**12.2 HTTP (T6)** thêm hai route:

| Phương thức + đường dẫn | Body | Trả về |
|---|---|---|
| `GET /api/agent/chat-tools` | — | `{"tools": [schema Ollama...], "bat": bool}` (`bat` = cài đặt `chat_dung_agent`) |
| `POST /api/agent/tool` | `{ten, tham_so, thu_muc?}` | `{"ok","ketqua","files":[{"p":"a.docx","url":"/api/agent/file?run_id=chat&p=a.docx"}],"loi"}`; 400 nếu tool không thuộc `CHAT_TOOLS` |

`GET /api/agent/file` chấp nhận `run_id=chat` (thư mục làm việc hiện hành). Cài đặt mới `chat_dung_agent` (mặc định `true`) thêm vào `CAI_DAT_MAC_DINH`.

**12.3 Giao diện (T7)**: trong `chayAI()` khi `info.tools` và `caiDat.chat_dung_agent !== false` thì **luôn** nối `body.tools` = CONG_CU hiện có (nếu đã chọn dự án) + `GET chat-tools`. Khi model gọi:
- tool trong `CHAT_TOOLS` → `POST agent/tool`, đưa `ketqua` cho model, và hiện **thẻ file** (tên, nút Tải, nút Mở) ngay trong tin nhắn của AI (`m.files`, lưu cùng hội thoại);
- `giao_agent` → mở panel Agent, chạy run với `muc_tieu`, chờ run kết thúc (hộp duyệt vẫn hiện), rồi đưa `tom_tat` + danh sách file cho model làm kết quả tool.
- Thêm vào system prompt của chat (chỉ khi bật tool): "Khi người dùng muốn tạo file Word/Excel/PDF, hãy gọi tool tương ứng, đừng dán nội dung ra như văn bản. Sau khi tool xong, nói ngắn gọn đã tạo file gì." Giữ giới hạn 10 lượt tool như hiện nay.
- Model không có capability `tools` (ví dụ model nhỏ không hỗ trợ): hiện gợi ý "Model này không gọi được công cụ — chọn qwen3 hoặc qwen2.5".
- Cài đặt ⚙️: ô bật/tắt "Cho Qwen tạo file Word/Excel/PDF ngay trong chat".

**12.4 Kiểm thử** (Giai đoạn C): trong khung chat thường gõ "Viết đơn xin nghỉ phép 2 ngày, xuất ra file Word" → tin nhắn AI có thẻ file `.docx`, tải về mở được bằng Word/python-docx, chữ Việt đúng. Gõ "Chạy lệnh dir rồi tóm tắt" → chuyển Agent, có hộp duyệt.

## 13. Tool "Markdown" cho model nhỏ (T9, bổ sung 2026-12-13)

**Vấn đề:** model 3–4B (`qwen3:4b`, `qwen2.5:3b`) hay gọi `tao_docx` sai (thiếu tham số, viết JSON thành chữ) vì schema nhiều trường lồng nhau. **Cách xử lý (hướng 2):** thêm tool chỉ có một tham số chính là chuỗi **markdown** (thứ model nhỏ viết rất tốt), và cho chat dùng bộ tool gọn khi model nhỏ.

### 13.1 Tool mới (file mới `agent/tools_markdown.py`, `lay_tools()`; nhóm `ghi`)

| Tool | Tham số | Hành vi |
|---|---|---|
| `markdown_sang_docx` | `markdown` (bắt buộc), `duong_dan?`, `tieu_de?` | Chuyển markdown thành Word. Hỗ trợ: `#`–`######` (Heading 1–6), đoạn văn, `**đậm**`, `*nghiêng*`, `` `code` `` (font Consolas), danh sách `-`/`*`/`1.` (có lồng cấp bằng thụt lề 2–4 khoảng), bảng `\| a \| b \|` (hàng đầu đậm), `> trích dẫn`, khối code ``` ``` ```, `---` (đường kẻ ngang), liên kết `[chữ](url)` (giữ chữ + url trong ngoặc), ảnh `![](duong_dan)` nằm trong thư mục làm việc (ảnh ngoài/không có → bỏ qua kèm lưu ý). Không `duong_dan` thì đặt tên theo `tieu_de` hoặc heading đầu tiên + giờ (như `tao_docx`) |
| `markdown_sang_xlsx` | `markdown` (bắt buộc), `duong_dan?`, `tieu_de?` | **Mỗi bảng markdown = một sheet**, tên sheet lấy từ heading gần nhất phía trên (cắt ≤31 ký tự, bỏ ký tự cấm, trùng thì thêm số), không có heading thì `Sheet1`, `Sheet2`... Hàng đầu đậm + cố định; ô số → kiểu số (bỏ dấu `,`/`.` ngăn cách nghìn **chỉ khi** chuỗi đúng dạng số; chuỗi như `0123` giữ nguyên chữ); ô bắt đầu `=` → công thức; độ rộng cột tự theo nội dung (tối đa 60). Văn bản ngoài bảng: bỏ qua nếu có bảng; **không có bảng nào** thì mỗi dòng/ mục danh sách là một hàng trong sheet `Noi dung` |
| `markdown_sang_pdf` | `markdown`, `duong_dan?`, `tieu_de?` | Dùng chung bộ phân tích markdown rồi dựng bằng đường `tao_pdf` sẵn có (font Unicode nhúng như `tao_pdf`) |

Dùng chung **một bộ phân tích markdown** `phan_tich_markdown(chu) -> list[khoi]` (khối theo định dạng mục 4.1, `tao_docx`/`tao_pdf` dựng được ngay) đặt trong `tools_markdown.py`; **gọi lại** hàm dựng của `tools_office` qua `from . import tools_office` (không sao chép code, không sửa `tools_office.py`; nếu cần hàm dùng chung chưa có thì tách thành hàm công khai trong `tools_markdown.py` hoặc báo "Đề nghị đổi API"). `markdown_sang_xlsx` dựng qua đường `tao_xlsx`. Dung thứ: `markdown` rỗng → `loi(..., ma="tham_so")`; model hay bọc cả bài trong khối ``` ```markdown ``` ``` → tự bóc lớp bọc; chuỗi có `\n` literal (hai ký tự) thay vì xuống dòng thật → đổi lại.

Thư viện: docx → `["docx"]`; xlsx → `["openpyxl"]`; pdf → `["reportlab"]`.

### 13.2 Chat dùng bộ tool gọn (core + API + UI)

- `agent/core.py`: thêm `markdown_sang_docx`, `markdown_sang_xlsx`, `markdown_sang_pdf` vào `CHAT_TOOLS` và danh sách module (`MODULE_TOOL`). `ds_tool_chat(gon: bool = False)`: khi `gon=True` chỉ trả **`markdown_sang_docx`, `markdown_sang_xlsx`, `markdown_sang_pdf`, `giao_agent`** (schema tối giản, mô tả ngắn, ví dụ gọi trong `mo_ta`); `gon=False` trả đầy đủ như cũ + 3 tool markdown.
- `agent/api.py`: `GET /api/agent/chat-tools?gon=1` → `{"tools":[...], "bat":bool, "gon":bool}`; `POST /api/agent/tool` chấp nhận 3 tool mới.
- `index.html`/`agent.js`: khi model có `tools` và kích thước < 6B (lấy từ `details.parameter_size`, ví dụ "4.0B", "3.1B"; không đọc được thì coi là nhỏ nếu tên chứa `:0.5b|:1.5b|:3b|:4b`) → gọi `chat-tools?gon=1`. System prompt chat cho bản gọn: "Khi người dùng muốn tạo file Word/Excel/PDF: viết TOÀN BỘ nội dung dạng markdown rồi gọi markdown_sang_docx / markdown_sang_xlsx / markdown_sang_pdf với tham số markdown. Không dán nội dung ra như văn bản thường." Cơ chế dự phòng của T7 (nhận lời gọi tool viết thành chữ) phải nhận cả 3 tool mới.
- Bảng "cài đặt": thêm khóa `chat_tool_gon` (`"auto"` mặc định | `"bat"` | `"tat"`) vào `CAI_DAT_MAC_DINH` của `app.py` và ô chọn trong ⚙️ Cài đặt.

### 13.3 Kiểm thử

Unit: `tests/test_tools_markdown.py` (tiếng Việt có dấu, từng phần tử markdown, bảng → sheet, số/chuỗi, không có bảng, bóc ``` bọc ngoài, `\n` literal, đường dẫn thoát thư mục). Cập nhật `test_core.py`, `test_api.py` cho `gon`. Ghép (người điều phối): chat thật với `qwen3:4b` và `qwen2.5:3b`, "đơn xin nghỉ phép ra Word", "bảng lương mẫu 3 người ra Excel".

### 13.4 Ghi chú triển khai (T9) — chỗ lệch / làm rõ spec

- **Word không đi qua `tao_docx`**: `tao_docx` chỉ hiểu `**đậm**`, tiêu đề cấp 1–4, danh sách phẳng, nên không làm được *nghiêng*, `code` Consolas, danh sách lồng cấp, trích dẫn, khối code, `---`, Heading 5–6 như 13.1 yêu cầu. `markdown_sang_docx` vì vậy dựng Word trực tiếp (`_dung_docx` trong `tools_markdown.py`) nhưng **dùng lại** tiện ích của `tools_office` (`_nap`, `_an_toan`, `_sua_duoi`, `_duong_dan_hoac_mac_dinh`, `_luu_an_toan`, `_tuong_doi`, `_docx_so_moi`, `_bao_loi`, `_kiem_dung`, `_lay`, `_chu`); cùng font Calibri 11/A4/lề 2 cm như `tao_docx`. PDF và Excel đi đúng đường `tools_office._tao_pdf` / `_tao_xlsx`. `tools_office.py` không sửa.
- **Khối mở rộng**: `phan_tich_markdown` trả khối mục 4.1 (đã kiểm: `_chuan_hoa_khoi` của tools_office nhận hết, không cảnh báo) kèm khóa thêm mà tools_office bỏ qua: `md` (chữ markdown gốc), `tieu_de.cap` 1–6, `doan.kieu` = `trich_dan|code|ke_ngang|danh_sach`, `ma`/`ngon_ngu` (code), `danh_sach.chi_tiet` = `[{md,cap,co_so}]`, `bang.hang_md`, `anh.alt`. Trong `chu` chỉ còn dấu `**đậm**` (các dấu khác đã bóc; liên kết thành `chữ (url)`).
- **Danh sách lồng cấp** được trả thành khối `doan` (`kieu="danh_sach"`) có chữ thụt lề sẵn (NBSP, `•`/`–`/`1.` đếm lại theo cấp) để `tao_pdf` hiện đúng thứ bậc; Word đọc `chi_tiet` và dùng kiểu `List Bullet 2/3`, `List Number 2/3` thật. Khối code trong PDF: thụt lề đổi thành NBSP (font vẫn là Arial).
- **Khác CommonMark (cố ý, hợp với cách model viết đơn/thư)**: xuống dòng đơn trong đoạn được **giữ** thành ngắt dòng; `---` luôn là đường kẻ (không hiểu là tiêu đề setext cấp 2), `Tiêu đề\n===` vẫn là H1; mục danh sách được ngắt đoạn văn ngay (không cần dòng trống); thêm `\pagebreak` / `\newpage` / `<!-- pagebreak -->` = ngắt trang; `<br>` = xuống dòng.
- **Số trong Excel**: `8.000.000`, `1,234,567.89`, `1.234,5` → số; `2,5` → 2.5; `1,500` → 1500 (kiểu Mỹ). `1.500` (chỉ một nhóm sau dấu chấm) **không** coi là nghìn — để `tao_xlsx` hiểu là 1.5 (mơ hồ, chọn giống Python). `0123`, `+84...`, `10%`, `1.000.000đ`, số > 15 chữ số → giữ chữ. Ô bắt đầu `=` (kể cả bọc trong `` ` ``) giữ nguyên công thức, không bóc `*` (vd `=B2*C2`). Không có bảng: tiêu đề/đoạn/mục danh sách/dòng code mỗi dòng một hàng sheet `Noi dung` (hàng đầu đậm chỉ khi khối đầu là tiêu đề). Có bảng: đoạn ngoài bảng bỏ qua kèm "Lưu ý: Đã bỏ qua N...".
- **Ảnh**: chỉ chèn ảnh nằm trong thư mục làm việc và có thật; ảnh URL/`data:`/ngoài thư mục/không có file → bỏ qua kèm "Lưu ý" (lọc trước để `tao_pdf` không báo lỗi `bi_cam` cho cả file). Ảnh nằm giữa dòng chữ → thay bằng chữ thay thế (alt).
- **Dung thứ thêm**: tham số markdown nhận cả tên `md|noi_dung|content|text|van_ban|chu` và list dòng; `\"` cũng được đổi khi gặp `\n` literal; rào ``` không ghi ngôn ngữ chỉ bóc khi rào đầu đóng đúng ở dòng cuối (hai khối code rời nhau thì giữ); ```` ```python ```` bọc cả bài thì giữ là code.
- **core**: thêm `CHAT_TOOLS_GON`; `ds_tool_chat(gon=True)` dùng `SCHEMA_GIAO_AGENT_GON` (mô tả ngắn + ví dụ); 3 tool markdown dùng nguyên schema của `ToolDef` (vốn đã tối giản: `markdown` bắt buộc, `duong_dan?`, `tieu_de?`, `mo_ta` có ví dụ gọi). Vì thêm vào `MODULE_TOOL` nên **Agent (vòng lặp) cũng có 3 tool này**.
- **API**: `gon` nhận `1|true|co|yes|on`; không có `gon` thì gọi `core.ds_tool_chat()` không đối số (giữ nguyên hành vi cũ).
- **UI**: đoán model nhỏ theo tên khi thiếu `parameter_size`: mọi tag `:<số>b` với số < 6 (rộng hơn danh sách `:0.5b|:1.5b|:3b|:4b`, vd `:1.7b`, `:0.6b`). Bản đầy đủ (gon=False) thêm một câu gợi ý dùng tool markdown vào system prompt. Dự phòng "lời gọi tool viết thành chữ" nhận thêm object `{"markdown": ...}` (chọn tool theo tên `markdown_sang_*` viết trong chữ → đuôi `duong_dan` → câu hỏi có Excel/PDF → mặc định Word) và JSON có xuống dòng thật trong chuỗi. Cài đặt `chat_tool_gon` chuẩn hóa về `auto` nếu giá trị lạ.

## 14. Chat model nhỏ: lọc suy nghĩ + tự tạo file khi model chỉ dán markdown (T10, 2026-12-13)

Thử thật 2026-12-13 với bộ tool gọn: `qwen3:4b` gọi đúng `markdown_sang_docx` nhưng tin nhắn trả lời còn in suy nghĩ tiếng Anh ("Okay, let's tackle this user request...") dù đã gửi `think:false`; model nhỏ cũng có thể chỉ dán markdown vào chat mà không gọi tool.

**14.1 Lọc suy nghĩ lọt vào nội dung** (chỉ sửa giao diện `index.html`/`agent.js`, và `core.py` cho vòng lặp Agent):
- Tìm nguyên nhân bằng thử nhanh với Ollama thật (`qwen3:4b`, prompt ngắn, vài lần): `think:false` có thật sự tới Ollama không (chat chỉ gửi `think` khi `info.thinking` — kiểm tra), và model có tuân theo không.
- Biện pháp: (a) qwen3 và `think` tắt → thêm `/no_think` vào cuối tin nhắn người dùng **chỉ khi gửi API** (không lưu vào lịch sử, không hiện ra); (b) luôn bóc khối `<think>…</think>` (kể cả chưa đóng) khỏi `content` và chuyển sang `thinking`; (c) không dùng heuristic đoán "câu tiếng Anh là suy nghĩ" nếu không có dấu hiệu chắc chắn — nếu thêm, phải có test, chỉ áp dụng khi nội dung mở đầu bằng mẫu suy nghĩ quen thuộc (`^(Okay|Alright|Let me|First,|Hmm)[,. ]`) **và** người dùng viết tiếng Việt; phần bị bóc đưa vào khối "Suy nghĩ" thu gọn được, không xóa mất.
- Áp dụng cho cả `core.py` (Agent) với `message.content` của run.

**14.2 Tự tạo file khi model chỉ dán markdown** (giao diện, `index.html`/`agent.js`):
- Điều kiện: bộ tool đang bật, lượt model kết thúc **không** có `tool_calls`, nội dung dài ≥ 3 dòng và có dấu hiệu markdown (heading `#`, danh sách, bảng `|`), và tin nhắn người dùng gần nhất nhắc tới Word/docx/Excel/xlsx/PDF hoặc "file". Chọn tool theo từ khóa (excel/xlsx/bảng tính → `markdown_sang_xlsx`; pdf → `markdown_sang_pdf`; còn lại → `markdown_sang_docx`).
- Gọi `POST agent/tool` với `markdown` = nội dung vừa dán (bỏ câu dẫn/kết lời trước-sau khối markdown nếu nhận ra), hiện thẻ file như lời gọi tool thường kèm ghi chú nhỏ "Đã tự tạo file từ nội dung ở trên". Chỉ làm **một lần** mỗi lượt trả lời; lỗi thì chỉ hiện lỗi, không vòng lặp. Không áp dụng cho `giao_agent`.
- Tắt được bằng cài đặt `chat_tool_gon = "tat"`.

### 14.3 Nguyên nhân tìm được + ghi chú triển khai (T10)

**Nguyên nhân (thử thật Ollama 0.40.21, gọi thẳng `127.0.0.1:11434/api/chat`, prompt "Chào bạn", `num_predict` 60–80):**
- Chat **có** gửi `think` đúng: `qwen3:4b` có capability `thinking` nên `body.think = ô 🧠` (false khi tắt); proxy `/api/chat` của `app.py` chuyển nguyên body.
- `qwen3:4b` trên máy này **không phải Qwen3 lai** mà là **Qwen3-4B-Thinking-2507** (`/api/show`: `general.finetune = "Thinking"`, context 262144). Template của nó luôn kết thúc prompt bằng `<|im_start|>assistant\n<think>\n` và **không đọc `.Think`** (chỉ `$.IsThinkSet`), nên model luôn suy nghĩ. `think:false` chỉ làm Ollama **thôi tách** suy nghĩ: `content` = "Okay, the user greeted me with "Chào bạn"... " (không có `<think>` mở vì nó nằm trong prompt; chỉ có `</think>` đóng ở giữa), `thinking` rỗng. `think:true` hoặc không gửi `think` → Ollama tách đúng vào `thinking`, `content` sạch.
- `/no_think` **vô hiệu và có hại** với bản này: model coi là chữ của người dùng ("the user said "Chào bạn /no_think"... that's probably a command"). `qwen3:8b` là bản lai: template có `{{ if and $.IsThinkSet (not $.Think) }}<think>\n\n</think>` nên `think:false` tắt được thật.
- Vòng lặp Agent (`core.py`) luôn gửi `think:false` nên với `qwen3:4b` suy nghĩ cũng lọt vào `noi_dung` và vào `tom_tat` (`RE_THINK` cũ cần `<think>` mở).

**Đã làm (khác/làm rõ 14.1):**
- Biện pháp gốc: model "luôn suy nghĩ" → **gửi `think:true`** kể cả khi ô 🧠 tắt (model vẫn nghĩ như nhau, chỉ là suy nghĩ về đúng khối "Suy nghĩ" thu gọn). Nhận biết: core — `/api/show` có `thinking` mà template không có `\.Think\b` (`core._thong_tin_model`); giao diện (proxy `show` không trả template) — `LocChat.laModelLuonNghi`: tên có `thinking`, hoặc họ `qwen3` + `thinking` + `context_length` ≥ 128K (lấy từ `/api/tags`; Qwen3 lai chỉ 40K), hoặc đã thấy `</think>` mồ côi trong phiên (`info.luonNghi`).
- (a) `/no_think` chỉ thêm cho qwen3 **lai** + `think:false` (vào bản gửi API, không vào lịch sử); không thêm cho loại luôn suy nghĩ. Agent không thêm `/no_think` (bản lai đã tắt được bằng `think:false`).
- (b) Bóc suy nghĩ (JS `LocChat.tachSuyNghiChat` trong `agent.js` = Python `core.tach_suy_nghi`): phần trước `</think>` **mồ côi** (không có `<think>` trước, không nằm trong backtick), các khối `<think>…</think>` ở đầu, `<think>` chưa đóng ở đầu. Chỉ xử lý thẻ **ở đầu** content (như `Markdown.tachSuyNghi` cũ) để không ăn mất câu trả lời có nhắc tới thẻ. Chat dùng khi stream (mỗi vòng tool), khi vẽ lại, khi dựng lịch sử gửi API, khi Sao chép; core dùng khi stream (`_BoTachNghi`, giữ lại đuôi thẻ viết dở) và trước khi đưa content vào lịch sử/tóm tắt.
- (c) Có heuristic, có test: chỉ khi model có `thinking` mà đã gửi `think:false`, chưa thấy thẻ nào, content mở đầu `^(Okay|Alright|Let me|First,|Hmm)[,. ]` **và** câu hỏi có dấu tiếng Việt → cả đoạn vào khối "Suy nghĩ" (không xóa); `</think>` tới sau thì tách đúng chỗ.
- Hàm thuần (`LocChat`, khối đầu `agent.js`, xuất `module.exports` cho node; khối giao diện bỏ qua khi không có `document`). Agent (stream): khi chưa nhận ra model luôn suy nghĩ, phần đã phát `noi_dung` trước `</think>` mồ côi không rút lại được (phần sau đó đúng, `tom_tat` sạch).

**14.2:** `LocChat.nenTuTaoFile` — chỉ khi lượt trả lời không chạy tool nào (kể cả dự phòng) và chưa có file; "nhắc tới file" hiểu hẹp hơn chữ "file" trần: Word/docx/Excel/xlsx/PDF/bảng tính hoặc `tạo|xuất|ra|thành|lưu|làm (…) file` (để "đọc file main.c" không bị tự tạo Word). Cắt câu dẫn (dòng đầu có "Dưới đây/Đây là/Vâng/…", "như sau:") và câu kết (dòng cuối "Bạn có thể/Hy vọng/Nếu bạn/Chúc bạn/…", `---` thừa); có khối ```` ```markdown ```` thì lấy bên trong. Thẻ file + ghi chú "📎 Đã tự tạo file từ nội dung ở trên." (`m.tu_tao_file`, lưu cùng hội thoại); lỗi → bước ⚠️, không gửi lại model.

**Test:** `tests/test_loc_chat.js` (node, `node --test tests/test_loc_chat.js`), `tests/test_loc_suy_nghi.py` (core + gọi node nếu có). Chưa chạy thử được trong trình duyệt thật (chỉ node + unittest + gọi Ollama thật bằng curl).

## 10. Kiểm thử ghép (Giai đoạn C — người điều phối làm)

1. `python -m unittest discover tests -v` toàn bộ qua.
2. `python app.py --dev --khong-mo-cua-so`, rồi dùng `curl` kiểm từng API mục 6.5.
3. Kịch bản đầu-cuối với Ollama thật (`qwen3:8b` hoặc `qwen3:4b`), mỗi kịch bản phải ra file đúng:
   - "Tạo file Word `thu_moi.docx` có tiêu đề, 2 đoạn, bảng 3x3" → mở được bằng python-docx, chữ Việt đúng.
   - "Tạo Excel `luong.xlsx` 2 sheet, có công thức SUM" → openpyxl đọc lại đúng công thức.
   - "Xuất `bao_cao.pdf` tiếng Việt có dấu" → pypdf trích ra đúng chữ.
   - "Chạy `dir` và ghi kết quả vào `dir.txt`" → có hộp duyệt; từ chối thì không chạy.
   - "Mở Notepad, gõ 'xin chào', lưu `a.txt` vào thư mục làm việc" → file có chữ.
   - Lệnh bị cấm (`format c:`) → bị chặn dù bật tự duyệt.
4. Bấm Dừng giữa chừng; tắt cửa sổ khi đang chạy; hai run cùng lúc → 409.
5. Máy không có thư viện: tool báo `thieu_thu_vien`, nút cài chạy được.

## 11. Quy tắc cho mọi agent implement

- Tiếng Việt cho giao diện/comment/thông báo lỗi (có dấu); tên hàm/biến tiếng Việt không dấu như `app.py`. Windows 11, PowerShell 5.1 (không `&&`, `||`). File Python UTF-8 không BOM; `# -*- coding: utf-8 -*-` ở đầu.
- Chỉ stdlib (trừ các thư viện ở mục 7, import lười, trong hàm).
- Đọc `app.py`, `agent/kieu.py`, và mục liên quan của file này trước khi viết. Không sửa file của task khác.
- Chạy thử thật (không chỉ viết): unittest của mình phải qua. Nói thật nếu cái gì chưa chạy thử được.
- Xong **mỗi task**: chạy `notify.cmd "Done. <tên task + kết quả ngắn>"` trong terminal (đã có sẵn trong PATH).
- Cuối cùng báo cáo ngắn (tiếng Việt): file đã tạo/sửa, cách chạy test, kết quả test, chỗ chưa chắc, "Đề nghị đổi API" (nếu có).
- Không commit/push git. Không đụng `data/`, `ban_cu/`, thư mục cài đặt Ollama/Python.
