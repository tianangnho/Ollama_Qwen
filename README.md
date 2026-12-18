# Qwen Offline — Trợ lý AI chạy ngay trên máy

App chat với AI **Qwen** qua **Ollama**, chạy hoàn toàn trên máy tính Windows:
miễn phí, **không cần Internet**, dữ liệu không gửi đi đâu.

## Cài trên máy mới

1. Chép cả thư mục app sang máy mới. Không cần chép `data/` nếu không muốn mang theo lịch sử trò chuyện.
2. Bấm đúp **`setup.bat`**. Không cần quyền Administrator, nhưng cần Internet để tải.

Setup tự làm các bước sau, thứ gì đã có thì bỏ qua:

| Bước | Việc làm |
|---|---|
| 1. Python | Chưa có Python 3.8 trở lên thì cài **Python 3.12.1** cho tài khoản hiện tại |
| 2. Ollama | Chưa có thì cài **Ollama 0.40.19**. Có bản cũ hơn thì hỏi nâng cấp |
| 3. Model | Cho chọn model (gợi ý theo RAM), báo nếu model tải về khác bản đã kiểm thử |
| 4. Kiểm tra | Kiểm tra thư viện chuẩn, cú pháp `app.py` và `agent\*.py`. Phần chat không cần `pip install` gì |
| 5. Thư viện cho Agent | Hỏi có cài `python-docx`, `openpyxl`, `reportlab`, `pypdf` (để Agent tạo/đọc Word, Excel, PDF) vào `thu_vien\` không. Có sẵn wheel trong `cai_dat\wheels\` thì cài từ đó (không cần mạng). Không cài được (mất mạng...) chỉ cảnh báo, cài đặt vẫn tiếp tục |
| 6. Shortcut | Tạo shortcut ngoài Desktop và trong Start Menu |

- `setup.bat /auto`: không hỏi gì, model chọn theo RAM, cài luôn thư viện cho Agent.
- `setup.bat /tai-truoc`: chỉ tải bộ cài vào `cai_dat/` (khoảng 2 GB), kèm wheel thư viện Agent vào `cai_dat\wheels\`.
  Chép kèm thư mục này sang máy khác thì không phải tải lại (xem "Cài trên máy không có mạng" bên dưới).
- Bộ cài được kiểm tra chữ ký số (Python Software Foundation / Ollama Inc.) trước khi chạy.
- Nhật ký cài đặt nằm ở `data/setup.log`.

### Cài trên máy không có mạng

1. Trên máy **có mạng** (nên có sẵn Python để tải được wheel thư viện Agent): chạy `setup.bat /tai-truoc`.
   Setup tải vào `cai_dat\`:
   - `python-3.12.1-amd64.exe`, `OllamaSetup-0.40.19.exe`
   - `wheels\*.whl`: `python-docx`, `openpyxl`, `reportlab`, `pypdf` và các gói phụ thuộc (`lxml`, `pillow`...),
     đúng bản cho **Python 3.12, Windows 64-bit** (khoảng 15 MB). Máy chưa có Python thì bước này bị bỏ qua (chỉ cảnh báo).
2. Chép **cả thư mục app kèm `cai_dat\`** sang máy mới.
3. Model: chép thư mục `%USERPROFILE%\.ollama\models` từ máy có model sang máy mới (setup không tải được model khi không có mạng).
4. Chạy `setup.bat` trên máy mới. Bước 5 tự cài thư viện từ `cai_dat\wheels\` bằng
   `pip install --no-index --find-links cai_dat\wheels --target thu_vien`; chỉ khi thiếu wheel mới lên mạng.
   Nút **Cài thư viện** trong app cũng tự dùng `cai_dat\wheels\` nếu có.

Wheel chỉ dùng được cho Python 3.12. Nếu máy mới đã có sẵn Python bản khác (ví dụ 3.11), setup dùng Python đó và
`lxml`/`pillow` trong `wheels\` không khớp → phải cài thư viện qua mạng, hoặc gỡ Python cũ để setup cài 3.12.1.

### Phiên bản đã kiểm thử

| Thành phần | Phiên bản |
|---|---|
| Python | 3.12.1 (64-bit), chỉ dùng thư viện chuẩn (Agent dùng thêm 4 thư viện trong `thu_vien\`, xem mục Agent) |
| Ollama | 0.40.19 |
| Model | `qwen3:4b` (ID 359d7dd4bcda) · `qwen2.5:3b` (357c53fb659c) · `qwen2.5:1.5b` (65ec06548149) · `qwen2.5:0.5b` (a8b0c5157701) |

Kho Ollama có thể cập nhật model cùng tên, nên máy mới có thể nhận ID khác. Muốn chắc chắn giống hệt máy gốc
thì chép thư mục `%USERPROFILE%\.ollama\models` từ máy gốc sang máy mới (trước khi chạy setup).

## Mở app

- Bấm đúp **`Mo_Qwen.bat`**, hoặc
- Bấm đúp shortcut **Qwen Offline** ngoài Desktop / gõ "Qwen" trong Start Menu
  (chưa có shortcut thì chạy `Tao_Shortcut.bat` một lần).

App mở trong một cửa sổ riêng (dùng Edge ở chế độ app, không có thanh địa chỉ).
Đóng cửa sổ thì phần nền tự tắt sau vài giây và giải phóng RAM.

## Cách dùng

| Việc | Cách làm |
|---|---|
| Hỏi | Gõ câu hỏi rồi bấm **Enter** (Shift+Enter để xuống dòng) |
| Dừng khi đang trả lời | Bấm **⏹ Dừng** hoặc phím **Esc** |
| Chọn model | Ô đầu tiên trên thanh trên cùng |
| Chọn chế độ | Trò chuyện, Sửa lỗi code, Giải thích code, Dịch Anh ⇄ Việt, Dịch Nhật ⇄ Việt, Viết email, Tóm tắt, Tùy chỉnh |
| 🧠 Suy nghĩ sâu | Chỉ có với model `qwen3`. Chính xác hơn với câu khó nhưng chậm hơn nhiều |
| Đính kèm file | Bấm 📎 hoặc kéo thả file chữ/code (.txt, .py, .c, .json, .csv, .log...) vào cửa sổ |
| Sửa câu hỏi / Tạo lại | Rê chuột vào tin nhắn để thấy nút ✏️ Sửa, 🔄 Tạo lại, 📋 Sao chép |
| Lịch sử | Cột bên trái: tìm, đổi tên ✏️, xóa 🗑️ |
| Làm việc với source code | Bấm **📁 Dự án** (góc trên bên phải) → chọn thư mục. Xem mục bên dưới |
| Tạo file Word/Excel/PDF, chạy lệnh, điều khiển phần mềm | Gõ yêu cầu ngay trong chat, hoặc bấm **🤖 Agent**. Xem mục [Agent](#agent--tạo-file-chạy-lệnh-điều-khiển-phần-mềm) |
| 🌐 Chat online | Mở trang chat miễn phí (ChatGPT, Gemini, Claude, Grok, Qwen, Copilot, Kimi, DeepSeek, Mistral Vibe) trong trình duyệt. Xem mục [Online](#dùng-ai-online-cần-internet) |
| ☁ Model online miễn phí | Chọn nhóm **☁ Online miễn phí · OpenRouter** trong ô chọn model (cần key) |
| 🧩 Skill | Bấm 🧩 cạnh 📎, hoặc gõ `/` ở đầu câu hỏi. Xem mục [Skill](#skill-skillmd) |
| 🧹 Ổ đĩa đầy | ⚙️ Cài đặt → **🧹 Dọn dung lượng**: chọn mục cần xóa (file tạm, log, cache, file AI đã tạo, bộ cài...), hoặc xóa các cuộc trò chuyện cũ hơn 7/30/90/180 ngày. Phần lớn dung lượng thường là model Ollama: xóa model không dùng ở mục "Model đã có trên máy" |

## Dùng AI online (cần Internet)

Hai phần này gửi câu hỏi ra Internet: **không dán tài liệu nội bộ, mật khẩu, dữ liệu cá nhân**.

- **🌐 Chat online** (nút trên thanh trên cùng): mở trang chat của hãng trong tab trình duyệt (các trang này chặn
  nhúng vào app). Câu hỏi đang gõ được chép vào clipboard để dán; trang có dấu ⚡ được điền sẵn câu hỏi.
  Sửa danh sách trang trong mảng `DS_CHAT_ONLINE` ở đầu `chat_online.js`.
- **☁ Model online miễn phí (OpenRouter)**: dùng ngay trong khung chat như model trên máy (suy nghĩ sâu, tạo file
  Word/Excel/PDF vẫn chạy).
  1. Đăng ký và lấy key miễn phí tại https://openrouter.ai/keys
  2. ⚙️ Cài đặt → **☁ Model online miễn phí** → dán key → **Lưu key** (lưu ở `data/openrouter_key.txt`, đã loại
     khỏi git). Hoặc đặt biến môi trường `OPENROUTER_API_KEY`.
  3. Chọn model trong nhóm ☁ của ô chọn model. Bảng trong Cài đặt cho biết ngữ cảnh, đầu vào và model mạnh về gì.
  - **Ngữ cảnh** là lượng chữ model đọc được một lần (câu hỏi + lịch sử + file đính kèm), tính bằng token;
    `1M` = 1 triệu token, `256K` = 256 nghìn token.
  - Bản miễn phí giới hạn số lượt mỗi phút và mỗi ngày; danh sách model thay đổi thường xuyên (bấm 🔄 để tải lại).
  - Agent (🤖) chưa chạy với model online: chọn model offline trong Cài đặt → Model cho Agent.
- **🛡 Ẩn thông tin nhạy cảm (proxy trong app, mặc định bật)**: trước khi gửi lên OpenRouter, app thay thông tin nhạy cảm
  bằng biến (`[[EMAIL_1]]`, `[[SDT_1]]`, `[[TEN_1]]`...), khi nhận về thì thay lại giá trị thật. Bảng biến lưu ở
  `data/an_danh/<mã cuộc trò chuyện>.txt`, không rời khỏi máy.
  - Tự nhận ra: email, số điện thoại, CCCD/CMND, số tài khoản, mã số thuế, mật khẩu, API key, IP nội bộ, tên người dùng
    trong đường dẫn `C:\Users\...`. Thêm từ khóa riêng (tên công ty, dự án...) trong ⚙️ Cài đặt; dòng `re:` là regex.
  - Tùy chọn: dùng model trên máy tìm thêm tên người, tổ chức, địa chỉ (chậm hơn).
  - Câu trả lời, phần suy nghĩ và file Word/Excel/PDF tạo ra đều chứa giá trị thật.
  - Bật/tắt: ô **🛡 Ẩn thông tin nhạy cảm** dưới ô nhập (khi chọn model ☁) hoặc trong ⚙️ Cài đặt.
  - Số tiền, ngày tháng, số phiên bản không bị che (để model còn tính toán được). Ảnh đính kèm không che được.
  - Chỉ áp dụng cho model ☁ online trong khung chat. 🌐 Chat online (mở trang web) không đi qua proxy này.

## Skill (SKILL.md)

Skill là bộ hướng dẫn chuyên cho một loại việc, cùng định dạng với skill của Claude. Mỗi skill là một thư mục
trong `skills/` có file `SKILL.md`:

```
---
name: ten-skill
description: Skill làm gì và khi nào dùng (AI đọc dòng này để quyết định).
---
Hướng dẫn chi tiết cho AI...
```

- **AI tự chọn**: mỗi lần hỏi app chỉ gửi tên + mô tả các skill; model thấy khớp thì tự đọc toàn bộ skill
  (cần model gọi được công cụ: qwen3, qwen2.5, GLM, Gemma 4...).
- **Chọn tay**: gõ `/ten-skill` ở đầu câu hỏi (gõ `/` để hiện gợi ý, Tab để chọn). Dùng được với mọi model.
- Skill đã dùng được nhớ trong cuộc trò chuyện (chip 🧩 trên ô nhập, bấm ✕ để bỏ).
- Bấm 🧩 để bật/tắt từng skill, mở thư mục `skills/`, hoặc thêm thư mục skill khác (ví dụ
  `%USERPROFILE%\.claude\skills` để dùng chung skill của Claude).
- File khác trong thư mục skill (ví dụ `references/mau.md`) thì AI đọc thêm khi cần. App không chạy script trong skill.
- Có sẵn skill mẫu `van-ban-hanh-chinh` (đơn từ, giấy đề nghị, thông báo đúng thể thức).

## Đọc và sửa source code trong một thư mục

1. Bấm **📁 Dự án** → **📂 Chọn thư mục...** (hoặc **⌨ Nhập đường dẫn**). Bên phải hiện danh sách file.
   Các thư mục `.git`, `node_modules`, `Debug`, `Release`, `build`... và file nhị phân được bỏ qua.
2. Có hai cách cho AI xem code:
   - Bấm vào file trong danh sách để **đính kèm** vào câu hỏi. Cách này chắc chắn nhất.
   - Bật **🔧 Cho AI tự đọc & tìm trong file**: AI tự liệt kê, đọc và tìm kiếm file (chỉ đọc, không tự ghi).
     `qwen3:4b` dùng công cụ ổn định nhất; `qwen2.5:3b` đôi khi quên dùng.
3. AI đưa code đã sửa → bấm **💾 Áp dụng vào file** trên khối code → xem trước phần thay đổi
   (xanh là thêm, đỏ là xóa) → **Ghi vào file**.
   - Bản cũ được sao lưu trong `data/sao_luu`. Bấm **↩ Hoàn tác** trên khối code để trả lại.
   - Giữ nguyên mã hóa (UTF-8, Shift-JIS...) và kiểu xuống dòng (CRLF/LF) của file gốc.
   - Nếu AI chỉ đưa một đoạn ngắn (thiếu phần còn lại của file), hộp xem trước sẽ cảnh báo, đừng ghi.
4. Nên đặt **Độ dài ngữ cảnh ≥ 16.384** trong ⚙️ Cài đặt khi làm với code.
| Tải / xóa model, chỉnh độ sáng tạo, độ dài ngữ cảnh | ⚙️ Cài đặt (góc dưới bên trái) |

## Agent — tạo file, chạy lệnh, điều khiển phần mềm

Agent là vòng lặp kiểu AutoGPT chạy ngay trong app với Qwen (không cài AutoGPT thật, không cần Internet):
nhận mục tiêu → Qwen chọn công cụ → app chạy → Qwen đọc kết quả → lặp đến khi xong.
Làm được: tạo/đọc file **Word (.docx)**, **Excel (.xlsx)**, **PDF**; đọc/ghi file chữ; chạy **cmd, Python, PowerShell (.ps1)**;
mở chương trình, chọn cửa sổ, gõ phím, nhấp chuột, đọc giao diện, chụp màn hình, dùng clipboard;
**vẽ hình** ra ảnh PNG/JPG (ảnh hiện ngay trong tin nhắn):

| Công cụ | Vẽ gì | Ví dụ yêu cầu |
|---|---|---|
| `ve_bieu_do` | Biểu đồ cột, cột chồng, cột ngang, đường, miền, tròn, phân tán (matplotlib) | *"Vẽ biểu đồ cột doanh thu T1=12, T2=18, T3=9 triệu"* |
| `ve_so_do` | Sơ đồ các bước nối bằng mũi tên, tự dàn trang; bước có dấu `?` thành ô quyết định | *"Vẽ sơ đồ quy trình xin nghỉ phép"* |
| `ve_hinh` | Hình tự do: chữ nhật, tròn, elip, đường, mũi tên, đa giác, chữ, chèn ảnh | *"Vẽ ngôi nhà và mặt trời"* |

AI chỉ vẽ bằng hình khối và biểu đồ, không tạo được ảnh chụp/tranh vẽ chi tiết như AI tạo ảnh.
Cần thư viện `matplotlib` và `pillow`: 🤖 Agent → 📚 Thư viện → Cài thư viện.
Model nhỏ (qwen3:4b) vẽ qua Agent; model lớn hơn hoặc model ☁ online gọi công cụ vẽ ngay trong chat.

Nên dùng model `qwen3:4b` trở lên (hoặc `qwen3:8b` nếu máy đủ RAM). Model quá nhỏ hay chọn sai công cụ.

### Cách 1: gõ ngay trong khung chat

Gõ bình thường, ví dụ *"Viết đơn xin nghỉ phép 2 ngày, xuất ra file Word"* hoặc *"Lập bảng lương mẫu 5 người ra Excel"*.
Qwen tự gọi công cụ tạo file, tin nhắn trả lời có **thẻ file** với nút **Tải** và **Mở**.

- Chỉ các việc tạo/đọc file (Word, Excel, PDF, file chữ) chạy thẳng trong chat, không cần duyệt.
- Việc phức tạp hơn (nhiều bước, chạy lệnh/script, điều khiển phần mềm khác) Qwen tự chuyển sang **Agent**: panel Agent mở ra, hộp duyệt vẫn hiện như bình thường.
- Tắt/bật trong ⚙️ Cài đặt → **"Cho Qwen tạo file Word/Excel/PDF ngay trong chat"**.
- Model không gọi được công cụ (ví dụ model không hỗ trợ `tools`) thì app nhắc chọn `qwen3` hoặc `qwen2.5`.

### Cách 2: panel 🤖 Agent

1. Bấm **🤖 Agent** trên thanh trên cùng (cạnh **📁 Dự án**).
2. Gõ **Mục tiêu** (càng cụ thể càng tốt, nêu rõ tên file muốn tạo) → **▶ Chạy**.
3. Dòng thời gian hiện từng bước: Qwen nghĩ gì, gọi công cụ nào, kết quả ra sao. Bấm **⏹ Dừng** bất cứ lúc nào.
4. Xong thì danh sách **file kết quả** hiện bên dưới (nút **Tải**, **Mở**). Cột **Lịch sử** giữ các lần chạy trước.
5. Agent không chắc thì hỏi lại — gõ câu trả lời vào ô hiện ra.

Tải lại trang giữa chừng không làm mất lần chạy (Agent chạy ở phần nền). Mỗi lúc chỉ chạy được một Agent.

### Duyệt lệnh

| Nhóm công cụ | Ví dụ | Cách xử lý |
|---|---|---|
| Đọc | đọc file, liệt kê thư mục, liệt kê cửa sổ, chụp màn hình | Tự chạy |
| Ghi | tạo Word/Excel/PDF, ghi file | Tự chạy nếu file nằm trong thư mục làm việc, ngoài đó thì hỏi |
| Chạy | `chay_lenh`, `chay_python`, `chay_ps1` | **Luôn hỏi** trước khi chạy |
| Điều khiển | mở chương trình, gõ phím, nhấp chuột, clipboard | **Luôn hỏi** trước khi chạy |

- Hộp duyệt hiện công cụ, lệnh/code sẽ chạy và lý do. Bấm **Cho chạy** (Enter) hoặc **Từ chối** (Esc, có thể ghi chú để Qwen đổi cách khác).
- Tích **"Luôn cho phép nhóm này trong run này"** để khỏi hỏi lại trong lần chạy hiện tại.
- Muốn không bao giờ hỏi: ⚙️ Cài đặt → Agent → tự duyệt nhóm **chạy** / **điều khiển**. Chỉ bật khi hiểu rõ rủi ro.

### Thư mục làm việc

- Mặc định `data\agent_ws\`. File Agent tạo ra nằm ở đây; đường dẫn Agent dùng đều tính từ thư mục này.
- Đổi trong ⚙️ Cài đặt → Agent → **Thư mục làm việc** (nên chọn một thư mục riêng, đừng chọn cả ổ C:).
- Lệnh/script chạy với thư mục hiện hành là thư mục làm việc. Công cụ file chỉ làm việc trong thư mục này;
  còn lệnh cmd/PowerShell/Python thì chạm được cả máy — vì vậy chúng luôn phải duyệt.

### Thư viện cho Word/Excel/PDF

Phần chat và phần lõi Agent chỉ dùng thư viện chuẩn Python. Riêng file Office/PDF cần 4 thư viện:

| Thư viện | Dùng cho |
|---|---|
| `python-docx` | Tạo/đọc Word |
| `openpyxl` | Tạo/đọc/sửa Excel |
| `reportlab` | Tạo PDF (nhúng font Arial/Segoe UI của Windows, tiếng Việt có dấu hiện đúng) |
| `pypdf` | Đọc PDF |
| `matplotlib` | Vẽ biểu đồ (`ve_bieu_do`) |
| `pillow` | Vẽ sơ đồ và hình (`ve_so_do`, `ve_hinh`); thường đã có sẵn vì `reportlab` cần |

- Cài vào thư mục `thu_vien\` cạnh `app.py` (`pip install --target`), **không cần quyền Administrator**, không đụng Python của máy.
  Xóa thư mục `thu_vien\` là gỡ sạch.
- Cách cài: bước 5 của `setup.bat`, hoặc nút **Cài thư viện** trong panel Agent (log pip hiện ngay trong hộp chữ).
  Có `cai_dat\wheels\` (từ `setup.bat /tai-truoc`) thì cài từ đó, không cần mạng.
- Thiếu thư viện thì công cụ tương ứng báo "Thiếu thư viện ..." — các công cụ khác vẫn dùng được.
- Lỗi "No module named pip": chạy `python -m ensurepip --upgrade` rồi cài lại.
- Lỗi "Access is denied" khi cài lại/nâng cấp: tắt app (thư viện đang được dùng) rồi chạy `setup.bat`.

### An toàn

- Model nhỏ hay sai, và **lệnh chạy được là lệnh xóa được**: đọc kỹ hộp duyệt trước khi bấm **Cho chạy**.
- Một số lệnh nguy hiểm **luôn bị chặn**, kể cả khi đã bật tự duyệt: `format`, `diskpart`, xóa đệ quy ở gốc ổ, `reg delete HKLM`,
  `bcdedit`, `shutdown`, `vssadmin delete`, tạo user, tải rồi chạy script từ Internet (`iex ... http`), tắt Windows Defender...
- Mọi công cụ đã chạy (tham số, ai duyệt, kết quả) được ghi vào `data\agent\audit.log`.
- Agent chỉ dùng Qwen trên máy (Ollama), không gửi dữ liệu ra ngoài. Lệnh do Agent chạy thì có thể dùng mạng như mọi chương trình khác.
- Khi Agent điều khiển chuột/phím, đừng dùng máy cùng lúc (phím gõ có thể vào nhầm cửa sổ).

## Model trên máy này (CPU i5-1145G7, 16 GB RAM, không có GPU rời)

| Model | Tốc độ ước tính | Ghi chú |
|---|---|---|
| `qwen2.5:0.5b` | rất nhanh | Hay trả lời sai, lan man — chỉ để thử |
| `qwen2.5:1.5b` | ~10 token/giây | Nhanh, đủ cho câu hỏi đơn giản |
| `qwen2.5:3b` | ~6 token/giây | Cân bằng |
| `qwen3:4b` | ~4 token/giây | Thông minh nhất trên máy (mặc định) |

Lần hỏi đầu tiên phải chờ 10–40 giây để nạp model vào RAM; các lần sau trả lời ngay.
Muốn model mạnh hơn (ví dụ `qwen3:8b`, ~5 GB, chậm hơn khoảng 2 lần) thì vào
⚙️ Cài đặt → Tải thêm model (chỉ cần Internet lúc tải).

## File trong thư mục

| File | Vai trò |
|---|---|
| `app.py` | Phần nền: server nội bộ (127.0.0.1:8686), tự bật Ollama, lưu lịch sử. Chỉ dùng thư viện chuẩn Python |
| `index.html`, `markdown.js` | Giao diện |
| `chat_online.js` | Hộp 🌐 Chat online (danh sách trang chat) |
| `openrouter.py` | Nối model miễn phí OpenRouter: danh sách model, ghi chú, chuyển đổi chat |
| `an_danh.py` | Proxy ẩn danh: thay thông tin nhạy cảm bằng biến trước khi gửi ra ngoài, khôi phục khi nhận về |
| `don_dep.py` | Dọn dung lượng: đo và xóa trong danh sách thư mục cố định của app, xóa cuộc trò chuyện cũ |
| `skills.py`, `skills.js`, `skills/` | Skill dạng SKILL.md: đọc skill (phần nền), hộp 🧩 và lệnh `/` (giao diện), các skill |
| `setup.bat` | Cài đặt trên máy mới (Python, Ollama, model, thư viện Agent, shortcut) |
| `cai_dat/` | Bộ cài Python/Ollama do setup tải về, `wheels\` = thư viện Agent tải sẵn (có thể xóa sau khi cài) |
| `Mo_Qwen.bat` | Mở app |
| `Tao_Shortcut.bat` | Tạo shortcut ngoài Desktop và trong Start Menu |
| `data/` | Lịch sử trò chuyện (`hoi_thoai/*.json`), cài đặt (`cai_dat.json`), nhật ký lỗi (`app.log`) |
| `ban_cu/` | Bản nháp Code Fixer (Flask) trước đây |

File mới của Agent:

| File | Vai trò |
|---|---|
| `agent.js` | Giao diện panel Agent, hộp duyệt, thẻ file trong chat |
| `agent/core.py` | Vòng lặp Agent (gọi Ollama, chọn công cụ, chờ duyệt, lưu lần chạy) |
| `agent/api.py` | API HTTP `/api/agent/...` cho giao diện |
| `agent/safety.py` | Kiểm tra đường dẫn, danh sách lệnh cấm, quyết định cần duyệt, nhật ký audit |
| `agent/kieu.py` | Kiểu dữ liệu dùng chung giữa các module |
| `agent/deps.py` | Kiểm tra / cài thư viện Word-Excel-PDF vào `thu_vien\` |
| `agent/tools_file.py` | Công cụ đọc/ghi/tìm/liệt kê file |
| `agent/tools_exec.py` | Công cụ chạy cmd, Python, PowerShell |
| `agent/tools_office.py` | Công cụ tạo/đọc Word, Excel, PDF |
| `agent/tools_desktop.py` | Công cụ cửa sổ, phím, chuột, giao diện, chụp màn hình, clipboard |
| `thu_vien/` | Thư viện `python-docx`, `openpyxl`, `reportlab`, `pypdf` (xóa đi là gỡ) |
| `data/agent_ws/` | Thư mục làm việc mặc định — file Agent tạo ra nằm ở đây |
| `data/agent/runs/*.json` | Hồ sơ từng lần chạy Agent (mục tiêu, các bước, kết quả) |
| `data/agent/audit.log` | Nhật ký mọi công cụ Agent đã chạy |
| `tests/` | Kiểm thử tự động: `python -m unittest discover tests -v` |

## Gặp lỗi

- **"Không kết nối được Ollama"**: bấm "Thử bật lại Ollama" ở góc dưới bên trái, hoặc mở Ollama từ Start Menu.
- **"Không đủ RAM"**: chọn model nhỏ hơn hoặc giảm "Độ dài ngữ cảnh" trong ⚙️ Cài đặt.
- **Cửa sổ không mở**: xem `data/app.log`, hoặc chạy `python app.py` trong terminal để xem lỗi.
- Chạy thử phần nền, không mở cửa sổ: `python app.py --dev`, rồi mở http://127.0.0.1:8686/

## Tác giả

- Người lập trình: **Hoang Nguyen**
- Email: hoangmechatronics@gmail.com
