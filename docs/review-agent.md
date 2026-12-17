# Report review — Agent (AutoGPT-style) cho Qwen Offline

Ngày: 2026-12-13 · Người viết spec: Sonnet 5.5 · Người implement: 8 agent Opus 5.5 (T1–T8) · Review: `/code-review` mức high
Phạm vi: `agent/*.py`, `app.py`, `agent.js`, `setup.bat`, phần Agent của `index.html`. Thư mục không phải git repo nên review trực tiếp file.
Tên code kèm vị trí theo dòng **tại thời điểm review** (trước khi sửa).

## 1. Kết quả kiểm thử ghép

| Việc | Kết quả |
|---|---|
| `python -m unittest discover -s tests` | **179 test qua, 2 bỏ qua** (symlink của T2 không tạo được trên máy này; kịch bản Notepad gõ phím thật của T5 chỉ chạy khi đặt `QWEN_TEST_DESKTOP=1`) |
| Parse PowerShell trong `setup.bat` (AST PowerShell 5.1) | 0 lỗi. **Không** chạy `setup.bat` thật (nó cài Python/Ollama) |
| **Chat thường tạo file Word** (yêu cầu mới của bạn), `qwen3:8b` thật, `think=False` | **Đạt.** Gõ "Viết đơn xin nghỉ phép 2 ngày, xuất ra file Word" → model gọi `tao_docx` → file `don_xin_nghi.docx` mở được bằng python-docx, chữ Việt đúng, tải được qua `/api/agent/file`. Mất khoảng 6 phút trên CPU (lần đầu nạp model) |
| Run Agent thật, `qwen3:8b`: "chạy `echo xin chao`, ghi vào `ket_qua.txt`, hoàn thành" | **Đạt.** `chay_lenh` hiện hộp duyệt (`cho_duyet`) → duyệt → `ghi_file` tự chạy (`tu_duyet`) → `hoan_thanh`. File `ket_qua.txt` có "xin chao". Khoảng 6 phút |
| Chặn thoát thư mục qua HTTP (`p=../app.py`) | Đạt, trả lỗi "Chỉ được dùng file bên trong thư mục làm việc" |
| `app.py --dev` với core thật | Khởi động được, 27 tool nạp |
| Giao diện trên Edge headless (T7, server giả) | 52/52 theo báo cáo của T7; **tôi chưa mở bằng tay** |

**Chưa kiểm:** kịch bản Notepad gõ phím thật sau khi T5 thêm chốt kiểm tra focus (cần lúc bạn không dùng máy); chat tạo file với giao diện thật trên trình duyệt; Excel/PDF qua chat bằng model thật; `setup.bat` chạy thật; máy không có mạng.

## 2. Bảng phát hiện của `/code-review`

| # | Mức | Vấn đề (phát hiện bởi `/code-review`) | Model kiểm tra | Kết luận |
|---|---|---|---|---|
| 1 | Quan trọng | `_mo_file`(`agent/api.py:362`): nút "↗ Mở" gọi `os.startfile` trên mọi file trong thư mục làm việc, kể cả `.bat`, `.vbs`, `.lnk`... Agent ghi `bao_cao.bat` bằng `ghi_file` (nhóm `ghi`, không cần duyệt) rồi người dùng bấm Mở thì script chạy, không qua duyệt/danh sách cấm | Opus (review) báo; Sonnet đọc lại `_mo_file`: đúng là không kiểm đuôi file, `ghi_file` đúng là nhóm `ghi` tự chạy. Đã sửa bằng `DUOI_KHONG_MO` (từ chối `.bat .cmd .ps1 .vbs .js .hta .lnk .exe .py ...`, trả 403). Test hiện có vẫn qua; **chưa viết test riêng, chưa gọi thử API** | Đọc code thì thấy chắc chắn lỗi, nhưng chưa chạy thử. Đã sửa, cần thêm test |
| 2 | Quan trọng | `_mo_chuong_trinh`(`agent/tools_desktop.py:875`): mở script/`.lnk` bằng `os.startfile` mà `safety.kiem_tra` chỉ soát nội dung script cho nhóm `chay`, nên nội dung `.bat` không qua danh sách cấm, và nhóm `dieu_khien` có thể đang bật tự duyệt | Sonnet đọc `_mo_chuong_trinh` và `kiem_tra`(`agent/safety.py:263`): đúng, đường `os.startfile` không soát nội dung. Đã sửa: `_DUOI_SCRIPT` → từ chối với `ma="bi_cam"`, hướng dẫn dùng `chay_lenh`/`chay_ps1`/`chay_python` (có soát và hỏi duyệt). Chưa có test riêng | Đọc code thì thấy chắc chắn lỗi, nhưng chưa chạy thử. Đã sửa, cần thêm test |
| 3 | Quan trọng | `xuLyCho`(`agent.js:395`): tích "Luôn cho phép nhóm này" thì trình duyệt tự duyệt cả những lần server cố ý hỏi (gõ chữ giống lệnh cấm, ghi ngoài thư mục) | Sonnet đọc `xuLyCho` và `kiem_tra`: đúng, client không có cách biết lần nào bắt buộc hỏi. Đã sửa: `kiem_tra` trả `bat_buoc: true` cho hai trường hợp đó, `_cho_duyet`(`agent/core.py:1155`) đưa vào sự kiện `cho_duyet`, `agent.js` bỏ qua tự duyệt khi `ev.bat_buoc`. Test hiện có qua; chưa thử trên giao diện | Đọc code thì thấy chắc chắn lỗi, nhưng chưa chạy thử. Đã sửa |
| 4 | Quan trọng | `_vong_lap`(`agent/core.py:1034`): `keep_alive` lấy nguyên chuỗi `"-1"` ("Luôn luôn") gửi cho Ollama, Ollama trả HTTP 400 "missing unit in duration"; chat chính đã đổi sang số -1 còn Agent thì không | Sonnet đọc code: đúng, `index.html` đổi `'-1'` thành số, `core.py` thì không. Đã sửa: chuỗi toàn chữ số (kể cả `-1`) đổi sang `int`. **Chưa thử với Ollama thật ở mức "Luôn luôn"** | Đọc code thì thấy chắc chắn lỗi, nhưng chưa chạy thử. Đã sửa |
| 5 | Nhỏ | `_phan_trang`(`agent/tools_office.py:1190`): `doc_pdf` với `trang="1-999999999"` dựng `range` khổng lồ trước khi lọc theo số trang | Sonnet đọc code: đúng. Đã sửa: cắt `b` về `tong`, `a` về ≥ 1 | Đọc code thì thấy chắc chắn lỗi, nhưng chưa chạy thử. Đã sửa |
| 6 | Nhỏ | `kiem_tra`(`agent/safety.py:290`): ghi ngoài thư mục làm việc trả `can_duyet`, nhưng mọi tool ghi vẫn từ chối bằng `bi_cam`, nên duyệt cũng vô ích; chữ trong `index.html` hứa "Agent phải hỏi bạn" là sai | Sonnet đồng ý đây là mâu thuẫn giữa safety và các tool. **Chưa sửa**: đổi sang `cam` làm hỏng test của T2 và cần quyết định của bạn (cho phép ghi ngoài sau khi duyệt, hay cấm hẳn) | Lỗi có thật, cần sửa (chưa sửa, chờ bạn chọn hướng) |
| 7 | Nhỏ | `chup_man_hinh`(`agent/tools_desktop.py:1183`) thuộc nhóm `doc` nhưng ghi file PNG và chụp cả màn hình; `doc_clipboard`/`doc_giao_dien` đọc dữ liệu nhạy cảm không hỏi | Sonnet đọc code: đúng là nhóm `doc` nên không qua kiểm tra ghi. **Chưa sửa**: đổi nhóm sang `ghi` phải sửa test của T5 và spec | Lỗi có thật, cần sửa (chưa sửa) |
| 8 | Nhỏ | `_duong_dan_file`(`agent/api.py:244`): thẻ file trong chat lưu `run_id=chat`, đường dẫn tính theo `agent_thu_muc` hiện hành; đổi thư mục làm việc thì nút Tải/Mở của hội thoại cũ trỏ sai file | Sonnet đọc code: đúng, T6 cũng đã tự ghi nhận hạn chế này. Chưa sửa | Lỗi có thật, cần sửa (chưa sửa; đề xuất lưu đường dẫn tuyệt đối trong thẻ file) |
| 9 | Nhỏ | `setup.bat:348`: danh sách file bắt buộc chỉ có `app.py`, `index.html`, `markdown.js`, copy thiếu `agent.js`/`agent\` vẫn báo "CÀI ĐẶT XONG" | Sonnet đọc code: đúng. Đã thêm `agent.js`, `agent\core.py`, `agent\kieu.py`. Đã parse lại PowerShell (0 lỗi), **chưa chạy setup thật** | Đọc code thì thấy chắc chắn lỗi, nhưng chưa chạy thử. Đã sửa |
| 10 | Nhỏ | `agent.js:765`: hộp duyệt tự lấy focus và Enter ở bất kỳ đâu = "Cho chạy"; Enter người dùng đang gõ dở có thể duyệt lệnh | Sonnet đọc code, chưa tái hiện bằng tay. Chưa sửa | Chưa đủ thông tin để kết luận, phải thử thật (mở panel, gõ trong ô chat lúc agent xin duyệt, xem Enter có duyệt không). Đề xuất: mặc định focus "Từ chối" hoặc trễ ~500ms |
| 11 | — | (model tìm thêm) `tao_docx`/`tao_xlsx`/`tao_pdf` bắt buộc `duong_dan` nên model nhỏ hay bỏ trống thì lỗi (T7 gặp với `qwen2.5:3b`) | Sonnet chạy thật: `POST /api/agent/tool` không có `duong_dan` bị từ chối "Thiếu tham số bắt buộc" ngay ở core. Đã sửa: bỏ `duong_dan` khỏi `required`, `_duong_dan_hoac_mac_dinh`(`agent/tools_office.py`) tự đặt tên theo tiêu đề + giờ. Chạy thật lại: tạo `don_xin_nghi_phep_093816.docx` | Lỗi có thật, cần sửa (đã sửa, đã chạy thử) |
| 12 | — | (model tìm thêm) T7 báo `qwen3:4b` và `qwen2.5:3b` chat chưa ra được file Word (viết JSON thành chữ, thiếu tham số) | T7 thử Ollama thật. Sonnet thử `qwen3:8b` (model đang đặt trong `data/cai_dat.json`): đạt như bảng mục 1 | Chưa đủ thông tin để kết luận cho model nhỏ; với `qwen3:8b` đã chạy được. Nên dùng `qwen3:8b` trở lên cho tạo file |

## 3. Chi tiết và thứ tự xử lý đề xuất

1. **Việc nên làm trước khi dùng hằng ngày**
   - Viết test riêng cho #1, #2, #3, #4 (hiện chỉ có suite cũ qua, chưa có test chứng minh đã sửa).
   - Bạn chọn hướng cho #6: (a) cấm hẳn ghi ngoài thư mục làm việc và đổi chữ trong cài đặt; hoặc (b) cho ghi ngoài sau khi duyệt. Tôi nghiêng về (a).
2. **Thử bằng tay:** #10 và toàn bộ giao diện; chạy kịch bản Notepad (nhắn trước để bạn không chạm bàn phím).
3. **Nên sửa tiếp:** #7, #8.

## 4. Khác với spec ban đầu (đã chấp nhận)

- Không cài AutoGPT thật; tự viết vòng lặp kiểu AutoGPT (quyết định D1 trong `DESIGN_AGENT.md`).
- `app.py` gán `agent_api.core` sau khi `khoi_tao` thành công, chưa gán thì route trả 501 (T6).
- Thêm tham số/trường ngoài spec: `hwnd?`, `so_lan?` (T5); `ma_thoat`, `ma_hoa` (T3); `bat_buoc` trong sự kiện `cho_duyet`, `toi_da_buoc` trong `bat_dau` (T1/review); `THU_MUC_WHEEL`, `tai_wheel()`, `main()` trong `deps.py` (T8).
- Mẫu cấm `del /s` kèm đường dẫn tuyệt đối chặn cả trong thư mục làm việc (đúng spec, người dùng không duyệt qua được); regex chỉ soát từng dòng nên lệnh gán biến rồi mới xóa không bị bắt (T2).
- `sua_xlsx` dùng openpyxl nên mất biểu đồ/ảnh có sẵn trong file Excel (T4).

## 5. Việc cần bạn làm

- Kiểm tra phiên Claude Code trong VS Code: T5 báo test gõ phím thật đã gõ nhầm vào ô chat đó (xem mục "Sự cố" của T5). Xóa tin nhắn lạ nếu có.
- Cài thư viện cho máy khác: chạy `setup.bat` (bước 5/6) hoặc `setup.bat /tai-truoc` để chuẩn bị gói offline (`cai_dat\wheels`).
- Dùng `qwen3:8b` trở lên (đã đặt sẵn trong cài đặt). Model 3–4B hay gọi tool sai.
