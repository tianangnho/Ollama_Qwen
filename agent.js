/*
 * agent.js - Panel 🤖 Agent của Qwen Offline (DESIGN_AGENT.md mục 8 và 12.3).
 *
 * Vòng lặp agent chạy ở server; file này chỉ:
 *   - gửi mục tiêu (POST /api/agent/run), dừng, duyệt, trả lời;
 *   - xem sự kiện bằng long-poll GET /api/agent/events (nối lại được khi tải lại trang);
 *   - hiện lịch sử run, file kết quả, thư viện (cài python-docx/openpyxl/reportlab/pypdf).
 * Mọi dữ liệu từ model/tool được đưa vào DOM bằng textContent (không innerHTML) để tránh XSS.
 *
 * Dùng chung với index.html (nạp sau script chính): $, toast, caiDat, docLuong, iconFileKQ, urlFileAgent,
 * lamMoiChatTools.
 */

/*
 * LocChat - hàm thuần cho chat (DESIGN_AGENT.md mục 14), không đụng DOM nên chạy được bằng node
 * (tests/test_loc_chat.js). Trình duyệt: window.LocChat; node: module.exports.
 *   - 14.1 lọc suy nghĩ lọt vào nội dung: tachSuyNghiChat, coNghiMoCoi, laModelLuonNghi, canThemNoThink, themNoThink
 *   - 14.2 tự tạo file khi model chỉ dán markdown: nenTuTaoFile (+ coDauHieuMarkdown, nhacToiFile, chonToolMarkdown, catPhanMarkdown)
 */
(function (goc) {
  'use strict';
  const MO = '<think>', DONG = '</think>';
  // mẫu mở đầu suy nghĩ tiếng Anh quen thuộc của qwen3 (chỉ dùng khi người dùng viết tiếng Việt)
  const RE_MAU_NGHI = /^\s*(Okay|Alright|Let me|First,|Hmm)[,. ]/;
  const RE_VIET = /[ăâđêôơưạảãàáằắặẳẵầấậẩẫèéẹẻẽềếệểễìíịỉĩòóọỏõồốộổỗờớợởỡùúụủũừứựửữỳýỵỷỹ]/i;

  function laTiengViet(s) { return RE_VIET.test(String(s || '')); }

  function trongBacktick(s, i, n) { return (i > 0 && s[i - 1] === '`') || s[i + n] === '`'; }

  /** Có thẻ </think> "mồ côi" (không có <think> trước nó): Ollama đặt sẵn <think> trong prompt, model chỉ in thẻ đóng. */
  function coNghiMoCoi(noiDung) {
    const s = String(noiDung || '');
    const d = s.indexOf(DONG), o = s.indexOf(MO);
    return d >= 0 && (o < 0 || o > d) && !trongBacktick(s, d, DONG.length);
  }

  /**
   * Bóc suy nghĩ lẫn trong content -> { suyNghi, traLoi, dangNghi } (giống core.tach_suy_nghi):
   *  - phần trước </think> mồ côi; các khối <think>…</think> ở đầu; khối <think> chưa đóng ở đầu;
   *  - tuyChon.doanMau (chỉ bật khi model có suy nghĩ mà đã gửi think:false): chưa thấy thẻ nào, nội dung mở đầu bằng
   *    mẫu suy nghĩ tiếng Anh (Okay|Alright|Let me|First,|Hmm) và tuyChon.cauHoi viết tiếng Việt -> coi cả đoạn là suy nghĩ
   *    (đưa vào khối "Suy nghĩ" thu gọn, không xóa). Khi </think> tới thì quy tắc mồ côi tách đúng chỗ.
   */
  function tachSuyNghiChat(noiDung, tuyChon) {
    tuyChon = tuyChon || {};
    let s = String(noiDung || '');
    const nghi = [];
    let dangNghi = false;
    if (coNghiMoCoi(s)) {
      const d = s.indexOf(DONG);
      nghi.push(s.slice(0, d));
      s = s.slice(d + DONG.length);
    }
    for (let m = s.match(/^\s*<think>([\s\S]*?)<\/think>/); m; m = s.match(/^\s*<think>([\s\S]*?)<\/think>/)) {
      nghi.push(m[1]);
      s = s.slice(m[0].length);
    }
    const mo = s.match(/^\s*<think>/);
    if (mo) { nghi.push(s.slice(mo[0].length)); s = ''; dangNghi = true; }
    if (!nghi.length && tuyChon.doanMau && RE_MAU_NGHI.test(s) && laTiengViet(tuyChon.cauHoi)) {
      nghi.push(s); s = ''; dangNghi = true;
    }
    return { suyNghi: nghi.map((x) => x.trim()).filter(Boolean).join('\n\n'), traLoi: s.replace(/^\s+/, ''), dangNghi };
  }

  /**
   * Model "luôn suy nghĩ" (vd qwen3:4b hiện là bản Qwen3-4B-Thinking-2507): think:false không tắt được suy nghĩ mà chỉ
   * làm Ollama thôi tách -> suy nghĩ lọt vào content. Nhận theo: đã thấy </think> mồ côi (info.luonNghi), tên có
   * "thinking", hoặc họ qwen3 có 'thinking' với context ≥ 128K (Qwen3 lai think/no_think chỉ 40K; bản 2507 là 256K).
   * chiTiet: details của /api/tags (có context_length).
   */
  function laModelLuonNghi(ten, info, chiTiet) {
    if (!info || !info.thinking) return false;
    if (info.luonNghi || /thinking/i.test(String(ten || ''))) return true;
    const d = Object.assign({}, info.details || {}, chiTiet || {});
    return String(d.family || '').toLowerCase() === 'qwen3' && Number(d.context_length) >= 131072;
  }

  /** Thêm "/no_think" khi gửi: model qwen3 lai (có thinking, không phải loại luôn suy nghĩ) và đã gửi think:false. */
  function canThemNoThink(ten, info, thinkGui, luonNghi) {
    if (thinkGui !== false || luonNghi || !info || !info.thinking) return false;
    const ho = String((info.details && info.details.family) || '').toLowerCase();
    return /qwen3/i.test(String(ten || '')) || ho === 'qwen3';
  }

  /** Nối " /no_think" vào tin nhắn user cuối của danh sách GỬI API (đổi tại chỗ, không đụng lịch sử). */
  function themNoThink(ds) {
    for (let i = (ds || []).length - 1; i >= 0; i--) {
      const x = ds[i];
      if (x && x.role === 'user') {
        if (!/\/no_think\s*$/.test(x.content || '')) x.content = (x.content || '') + ' /no_think';
        break;
      }
    }
    return ds;
  }

  // ---------------------------------------------------------------- 14.2 tự tạo file từ markdown
  const RE_DONG_MD = /^\s{0,3}(#{1,6}\s+\S|[-*+]\s+\S|\d{1,3}[.)]\s+\S|\|.*\|)/;
  const RE_DONG_CAU_TRUC = /^\s{0,3}(#{1,6}\s|[-*+]\s|\d{1,3}[.)]\s|\||>|```|~~~|([-*_]\s*){3,}$)/;
  const RE_CAU_DAN = /^[^\p{L}\d]*(dưới đây|sau đây|đây là|vâng|dạ|được rồi|chắc chắn|tất nhiên|ok\b|okay\b|tuyệt|xin gửi|mời bạn|bạn tham khảo|(tôi|mình|em) (sẽ|xin|đã|gửi))|dưới đây|sau đây|như sau\s*:?\s*$/iu;
  const RE_CAU_KET = /^[^\p{L}\d]*(bạn có thể|bạn hãy|bạn (muốn|cần)|hy vọng|hi vọng|nếu (bạn|cần|anh|chị|có)|chúc bạn|mong (rằng|là|bạn)|hãy cho (tôi|mình|em) biết|cần (chỉnh|sửa|thêm)|(tôi|mình|em) có thể|lưu ý\s*:?\s*bạn)/iu;

  /** ≥ 3 dòng có chữ và có heading #, mục danh sách hoặc dòng bảng |. */
  function coDauHieuMarkdown(chu) {
    const dong = String(chu || '').split('\n').filter((l) => l.trim());
    return dong.length >= 3 && dong.some((l) => RE_DONG_MD.test(l));
  }

  /** Câu hỏi nhắc tới Word/docx/Excel/xlsx/PDF/bảng tính, hoặc "tạo/xuất/ra/thành/lưu file". */
  function nhacToiFile(cauHoi) {
    return /\b(word|docx?|excel|xlsx?|pdf)\b|bảng tính|(?:^|[^\p{L}])(?:tạo|xuất|ra|thành|lưu|làm)\s+(?:\S+\s+)?file\b/iu
      .test(String(cauHoi || ''));
  }

  function chonToolMarkdown(cauHoi) {
    const s = String(cauHoi || '');
    if (/\b(excel|xlsx?)\b|bảng tính/i.test(s)) return 'markdown_sang_xlsx';
    if (/\bpdf\b/i.test(s)) return 'markdown_sang_pdf';
    return 'markdown_sang_docx';
  }

  /** Bỏ câu dẫn ("Dưới đây là đơn...:") / câu kết ("Bạn có thể chỉnh sửa...") quanh khối markdown nếu nhận ra. */
  function catPhanMarkdown(chu) {
    let s = String(chu || '').replace(/\r\n?/g, '\n').trim();
    const rao = s.match(/(?:^|\n)(`{3,}|~{3,})[ \t]*(?:markdown|md)[ \t]*\n([\s\S]*?)\n\1[ \t]*(?:\n|$)/i);
    if (rao && coDauHieuMarkdown(rao[2])) return rao[2].trim();
    const laDongDon = (d) => d && !RE_DONG_CAU_TRUC.test(d);
    // câu dẫn: dòng đầu, theo sau là dòng trống hoặc ngay một dòng cấu trúc markdown
    let m = s.match(/^([^\n]*)\n(\s*\n)?/);
    if (m) {
      const d = m[1].trim(), sau = s.slice(m[0].length);
      const dongSau = (sau.match(/^[^\n]*/) || [''])[0];
      if (laDongDon(d) && d.length <= 250 && RE_CAU_DAN.test(d) && (m[2] || RE_DONG_CAU_TRUC.test(dongSau)) &&
          coDauHieuMarkdown(sau)) s = sau.trim();
    }
    // câu kết: các dòng cuối (đứng sau dòng trống) có mẫu lời kết; bỏ luôn đường kẻ --- thừa ở cuối
    for (let k = 0; k < 3; k++) {
      m = s.match(/\n\s*\n([^\n]*)$/) || s.match(/\n([^\n]*)$/);
      if (!m) break;
      const d = m[1].trim();
      const keNgang = /^([-*_]\s*){3,}$/.test(d);
      if (!(keNgang || (laDongDon(d) && d.length <= 300 && RE_CAU_KET.test(d)))) break;
      const truoc = s.slice(0, s.length - m[0].length).trim();
      if (!coDauHieuMarkdown(truoc)) break;
      s = truoc;
    }
    return s;
  }

  /**
   * Model trả lời bằng markdown mà không gọi tool, trong khi người dùng muốn ra file -> {ten, thamSo:{markdown}} | null.
   * o: { noiDung (phần trả lời của lượt cuối, đã bóc suy nghĩ), cauHoi, tenCongCu (Set|Array tool đang bật),
   *      cheDoGon (caiDat.chat_tool_gon), daCoToolCall (lượt trả lời này đã chạy tool), daCoFile }
   */
  function nenTuTaoFile(o) {
    o = o || {};
    if (o.cheDoGon === 'tat' || o.daCoToolCall || o.daCoFile) return null;
    const s = String(o.noiDung || '');
    if (!nhacToiFile(o.cauHoi) || !coDauHieuMarkdown(s)) return null;
    const ten = chonToolMarkdown(o.cauHoi);
    const ds = o.tenCongCu;
    if (!ds || !(typeof ds.has === 'function' ? ds.has(ten) : Array.prototype.includes.call(ds, ten))) return null;
    const md = catPhanMarkdown(s);
    if (!coDauHieuMarkdown(md)) return null;
    return { ten, thamSo: { markdown: md } };
  }

  const API = {
    laTiengViet, coNghiMoCoi, tachSuyNghiChat, laModelLuonNghi, canThemNoThink, themNoThink,
    coDauHieuMarkdown, nhacToiFile, chonToolMarkdown, catPhanMarkdown, nenTuTaoFile,
  };
  if (typeof module !== 'undefined' && module.exports) module.exports = API;
  else goc.LocChat = API;
})(typeof window !== 'undefined' ? window : globalThis);

(function () {
  'use strict';
  if (typeof document === 'undefined') return;   // chạy bằng node (test) -> chỉ có LocChat ở trên

  // ---------------------------------------------------------------- hằng số
  const NHOM = {
    doc: { ten: 'Đọc', icon: '👁' },
    ghi: { ten: 'Ghi file', icon: '✏️' },
    chay: { ten: 'Chạy lệnh', icon: '⌨' },
    dieu_khien: { ten: 'Điều khiển', icon: '🖱' },
  };
  const TEN_TOOL = {
    liet_ke_thu_muc: '📂 Liệt kê thư mục', doc_file: '📄 Đọc file', ghi_file: '✏️ Ghi file', tim_file: '🔍 Tìm file',
    chay_lenh: '⌨ Chạy lệnh', chay_python: '🐍 Chạy Python', chay_ps1: '💠 Chạy PowerShell',
    tao_docx: '📝 Tạo file Word', doc_docx: '📝 Đọc file Word', tao_xlsx: '📊 Tạo file Excel',
    doc_xlsx: '📊 Đọc file Excel', sua_xlsx: '📊 Sửa file Excel', tao_pdf: '📕 Tạo file PDF', doc_pdf: '📕 Đọc file PDF',
    markdown_sang_docx: '📝 Markdown → Word', markdown_sang_xlsx: '📊 Markdown → Excel', markdown_sang_pdf: '📕 Markdown → PDF',
    liet_ke_cua_so: '🪟 Liệt kê cửa sổ', mo_chuong_trinh: '🚀 Mở chương trình', chon_cua_so: '🪟 Chọn cửa sổ',
    doc_giao_dien: '👁 Đọc giao diện', bam_phim: '⌨ Bấm phím', go_chu: '⌨ Gõ chữ', nhap_chuot: '🖱 Nhấp chuột',
    chup_man_hinh: '📸 Chụp màn hình', doc_clipboard: '📋 Đọc clipboard', ghi_clipboard: '📋 Ghi clipboard',
    cho: '⏳ Chờ', hoan_thanh: '🏁 Hoàn thành', hoi_lai: '❓ Hỏi lại',
  };
  const TRANG_THAI = {
    dang_chay: { chu: 'Đang chạy', lop: 'chay' },
    cho_duyet: { chu: 'Chờ bạn duyệt', lop: 'cho' },
    cho_tra_loi: { chu: 'Chờ bạn trả lời', lop: 'cho' },
    xong: { chu: 'Đã xong', lop: 'ok' },
    dung: { chu: 'Đã dừng', lop: 'tat' },
    loi: { chu: 'Lỗi', lop: 'loi' },
    het_buoc: { chu: 'Hết số bước', lop: 'loi' },
  };
  const KET_THUC = {
    xong: '🏁 Hoàn thành', dung: '⏹ Đã dừng', loi: '⚠️ Kết thúc do lỗi', het_buoc: '⌛ Hết số bước cho phép',
  };
  const QUYET_DINH = {
    tu_duyet: '✔ Tự cho phép', dong_y: '✅ Bạn đã cho phép', tu_choi: '⛔ Bị từ chối', cam: '🚫 Bị cấm (lệnh nguy hiểm)',
  };
  const DANG_HOAT_DONG = new Set(['dang_chay', 'cho_duyet', 'cho_tra_loi']);
  const KHOA_CODE = new Set(['lenh', 'ma', 'noi_dung', 'chu']);
  const GOI_Y = [
    'Tạo file Word thu_moi.docx: thư mời họp phụ huynh, có tiêu đề, 2 đoạn văn và bảng 3x3 lịch họp.',
    'Tạo file Excel luong.xlsx gồm 2 sheet: "Nhân viên" (5 người mẫu, cột lương) và "Tổng" có công thức SUM.',
    'Xuất file bao_cao.pdf tiếng Việt có dấu: báo cáo công việc tuần, 3 mục gạch đầu dòng.',
    'Chạy lệnh dir trong thư mục làm việc rồi ghi kết quả vào dir.txt.',
    'Mở Notepad, gõ "xin chào", rồi lưu thành a.txt trong thư mục làm việc.',
  ];

  // ---------------------------------------------------------------- tiện ích
  const enc = encodeURIComponent;
  const ngu = (ms) => new Promise((r) => setTimeout(r, ms));
  const thongBao = (chu, loai) => (typeof toast === 'function' ? toast(chu, loai) : console.log(chu));
  // caiDat khai báo bằng `let` trong index.html nên không nằm trên window: đọc theo tên.
  const cd = () => (typeof caiDat !== 'undefined' && caiDat) || {};

  function tao(the, lop, chu) {
    const el = document.createElement(the);
    if (lop) el.className = lop;
    if (chu !== undefined && chu !== null) el.textContent = String(chu);
    return el;
  }

  /** Gọi /api/agent/<duongDan>. Lỗi ném Error có .ma = mã HTTP. */
  async function goi(duongDan, tuyChon = {}) {
    const coBody = tuyChon.body !== undefined;
    let res;
    try {
      res = await fetch('/api/agent/' + duongDan, {
        method: tuyChon.method || (coBody ? 'POST' : 'GET'),
        headers: coBody ? { 'Content-Type': 'application/json' } : {},
        body: coBody ? JSON.stringify(tuyChon.body) : undefined,
        signal: tuyChon.signal,
      });
    } catch (e) {
      if (e.name !== 'AbortError') e.ma = 0;
      throw e;
    }
    let d = null;
    try { d = await res.json(); } catch (e) { /* không phải JSON */ }
    if (!res.ok) {
      const loi = new Error((d && d.error) || ('Lỗi HTTP ' + res.status));
      loi.ma = res.status;
      throw loi;
    }
    return d;
  }

  function gio(luc) {
    if (!luc) return '';
    const t = luc > 1e12 ? luc : luc * 1000;
    return new Date(t).toLocaleTimeString('vi-VN', { hour: '2-digit', minute: '2-digit', second: '2-digit' });
  }
  function ngayGio(luc) {
    if (!luc) return '';
    const d = new Date(luc > 1e12 ? luc : luc * 1000);
    const hai = (n) => String(n).padStart(2, '0');
    return `${hai(d.getDate())}/${hai(d.getMonth() + 1)} ${hai(d.getHours())}:${hai(d.getMinutes())}`;
  }
  function catNgan(s, n) { s = String(s == null ? '' : s); return s.length > n ? s.slice(0, n - 1) + '…' : s; }
  function tenTool(ten) { return TEN_TOOL[ten] || ('🔧 ' + ten); }
  function chuanNhom(nhom) { return NHOM[nhom] ? nhom : ''; }
  function urlFile(runId, p) {
    return typeof urlFileAgent === 'function' ? urlFileAgent(runId, p) : `/api/agent/file?run_id=${enc(runId)}&p=${enc(p)}`;
  }
  function icon(p) { return typeof iconFileKQ === 'function' ? iconFileKQ(p) : '📄'; }
  function docThamSo(ts) {
    if (typeof ts === 'string') { try { return JSON.parse(ts); } catch (e) { return ts; } }
    return ts || {};
  }

  /** Một dòng tóm tắt tham số để hiện ngay trên thẻ tool. */
  function tomTatThamSo(ts) {
    ts = docThamSo(ts);
    if (typeof ts === 'string') return catNgan(ts, 140);
    for (const k of ['lenh', 'duong_dan', 'tieu_de', 'mau', 'phim', 'chu', 'cau_hoi', 'tom_tat', 'muc_tieu']) {
      if (typeof ts[k] === 'string' && ts[k]) return catNgan(ts[k].replace(/\s+/g, ' '), 140);
    }
    if (typeof ts.ma === 'string') return catNgan(ts.ma.replace(/\s+/g, ' '), 140);
    const k = Object.keys(ts);
    return k.length ? catNgan(k.map((x) => `${x}=${JSON.stringify(ts[x])}`).join(', '), 140) : '';
  }

  /** Vẽ bảng tham số: lệnh/code thành khối code, object thành JSON đẹp. */
  function veThamSo(hop, ts) {
    hop.textContent = '';
    ts = docThamSo(ts);
    if (typeof ts === 'string') { hop.append(tao('pre', 'ag-code', ts)); return; }
    const khoa = Object.keys(ts);
    if (!khoa.length) { hop.append(tao('div', 'ag-ts-trong', '(không có tham số)')); return; }
    for (const k of khoa) {
      const v = ts[k];
      const hang = tao('div', 'ag-ts-hang');
      hang.append(tao('span', 'ag-ts-khoa', k));
      if (typeof v === 'string' && (KHOA_CODE.has(k) || v.includes('\n'))) {
        hang.classList.add('khoi');
        hang.append(tao('pre', 'ag-code', v));
      } else if (v !== null && typeof v === 'object') {
        hang.classList.add('khoi');
        hang.append(tao('pre', 'ag-code ag-json', catNgan(JSON.stringify(v, null, 2), 8000)));
      } else {
        hang.append(tao('span', 'ag-ts-gt', String(v)));
      }
      hop.append(hang);
    }
  }

  /** Một dòng file kết quả: tên, nút Tải, nút Mở. */
  function taoDongFile(runId, p) {
    const dong = tao('div', 'ag-file');
    dong.append(tao('span', 'ag-file-icon', icon(p)));
    const ten = tao('span', 'ag-file-ten', p);
    ten.title = p;
    dong.append(ten);
    const tai = tao('a', 'nut nho', '⬇ Tải');
    tai.href = urlFile(runId, p);
    tai.download = p.split('/').pop();
    tai.title = 'Tải file về máy (thư mục Downloads)';
    const moNut = tao('button', 'nut nho', '↗ Mở');
    moNut.type = 'button';
    moNut.title = 'Mở file bằng chương trình mặc định trên máy';
    moNut.onclick = () => moFile(runId, p);
    dong.append(tai, moNut);
    if (!/\.(png|jpe?g|gif|webp)$/i.test(p)) return dong;
    // Ảnh Agent vẽ (ve_bieu_do / ve_so_do / ve_hinh): hiện ảnh nhỏ ngay dưới dòng file
    const khoi = tao('div', 'ag-file-khoi');
    const anh = tao('img', 'ag-anh-kq');
    anh.src = urlFile(runId, p);
    anh.alt = p; anh.loading = 'lazy';
    anh.onerror = () => anh.remove();
    khoi.append(dong, anh);
    return khoi;
  }

  async function moFile(runId, p) {
    try { await goi('open', { body: p ? { run_id: runId, p } : { run_id: runId } }); }
    catch (e) { thongBao('Không mở được: ' + e.message, 'loi'); }
  }

  // ---------------------------------------------------------------- dựng panel (khung tĩnh, không chứa dữ liệu)
  const panel = document.getElementById('agentPanel');
  const appEl = document.getElementById('app');
  const nutAgent = document.getElementById('btnAgent');
  if (!panel || !appEl) return;

  panel.innerHTML = `
    <div class="ag-dau">
      <b class="ag-tieu-de">🤖 Agent</b>
      <div class="ag-tab">
        <button type="button" data-tab="chay" class="chon">▶ Chạy</button>
        <button type="button" data-tab="lichsu">🕘 Lịch sử</button>
        <button type="button" data-tab="thuvien">📚 Thư viện</button>
      </div>
      <span class="khoang"></span>
      <button type="button" class="nut-icon" data-hd="rong" title="Phóng to / thu nhỏ panel Agent">⛶</button>
      <button type="button" class="nut-icon" data-hd="dong" title="Ẩn panel Agent (Agent vẫn chạy tiếp)">✕</button>
    </div>
    <div class="ag-than">
      <div class="ag-view ag-lichsu" data-view="lichsu">
        <div class="ag-muc-dau"><b>🕘 Lịch sử</b><span class="khoang"></span>
          <button type="button" class="nut nho" data-hd="moi" title="Nhập mục tiêu mới">＋ Mới</button>
          <button type="button" class="nut nho" data-hd="tailai" title="Tải lại danh sách">🔄</button></div>
        <div class="ag-ds-run"></div>
      </div>
      <div class="ag-view ag-chay hien" data-view="chay">
        <div class="ag-muc-tieu">
          <textarea class="ag-o-muc-tieu" rows="3" spellcheck="false"
            placeholder="Mục tiêu cho Agent, ví dụ: Tạo file Excel luong.xlsx 5 nhân viên mẫu, có cột tổng lương tính bằng công thức SUM."></textarea>
          <div class="ag-hang-nut">
            <button type="button" class="nut chinh" data-hd="chay" title="Chạy (Ctrl+Enter)">▶ Chạy</button>
            <button type="button" class="nut nguy" data-hd="dung" title="Dừng Agent" disabled>⏹ Dừng</button>
            <small class="ag-meo">Ctrl+Enter để chạy</small>
            <span class="khoang"></span>
            <button type="button" class="nut nho" data-hd="mothumuc" title="Mở thư mục làm việc của Agent trong Explorer">📂 Thư mục</button>
            <button type="button" class="nut nho" data-hd="caidat" title="Cài đặt Agent (thư mục làm việc, số bước, tự duyệt...)">⚙️</button>
          </div>
        </div>
        <div class="ag-tt"><span class="cham"></span><span class="ag-tt-chu">Chưa chạy</span><span class="ag-tt-phu"></span>
          <span class="khoang"></span><button type="button" class="nut nho" data-hd="dunglai" hidden title="Đưa mục tiêu của run này vào ô nhập">📝 Dùng lại mục tiêu</button></div>
        <div class="ag-dong-tg"></div>
        <div class="ag-hoi" hidden>
          <div class="ag-hoi-dau">❓ Agent hỏi bạn:</div>
          <div class="ag-hoi-chu"></div>
          <div class="ag-hoi-nhap"><textarea rows="2" placeholder="Nhập câu trả lời... (Enter để gửi, Shift+Enter xuống dòng)"></textarea>
            <button type="button" class="nut chinh" data-hd="traloi">Gửi</button></div>
        </div>
        <div class="ag-files" hidden>
          <div class="ag-muc-dau"><b>📦 File kết quả</b></div>
          <div class="ag-ds-file"></div>
        </div>
      </div>
      <div class="ag-view ag-thuvien" data-view="thuvien">
        <div class="ag-muc-dau"><b>📚 Thư viện cho file Word/Excel/PDF</b><span class="khoang"></span>
          <button type="button" class="nut nho" data-hd="tailaitv" title="Kiểm tra lại">🔄</button></div>
        <div class="ag-ds-goi"></div>
        <div class="ag-hang-nut"><button type="button" class="nut chinh" data-hd="cai" hidden>⬇ Cài thư viện</button>
          <span class="khoang"></span></div>
        <pre class="ag-log" hidden></pre>
        <small class="giai-thich">Cài vào thư mục <code>thu_vien</code> cạnh app — không cần quyền admin, chỉ cần Internet lúc cài.
          Xóa thư mục đó là gỡ sạch.</small>
        <div class="ag-muc-dau" style="margin-top:14px"><b>🧰 Công cụ của Agent</b></div>
        <div class="ag-ds-tool"></div>
      </div>
    </div>`;

  const q = (s) => panel.querySelector(s);
  const oMucTieu = q('.ag-o-muc-tieu');
  const nutChay = q('[data-hd=chay]');
  const nutDung = q('[data-hd=dung]');
  const dongTG = q('.ag-dong-tg');
  const hopHoi = q('.ag-hoi');
  const oTraLoi = q('.ag-hoi-nhap textarea');
  const hopFiles = q('.ag-files');

  // Hộp duyệt (dialog nổi)
  const hopDuyet = document.createElement('dialog');
  hopDuyet.id = 'hopDuyetAgent';
  hopDuyet.innerHTML = `
    <div class="hop">
      <div class="hop-dau"><h2>⏸ Agent xin phép</h2><small class="ag-duyet-buoc"></small></div>
      <div class="hop-than">
        <p class="ag-duyet-ly-do"></p>
        <div class="ag-duyet-tool"><span class="ag-nhom"></span> <b class="ag-duyet-ten"></b> <code class="ag-duyet-ma"></code></div>
        <div class="ag-duyet-ts"></div>
        <label class="ag-duyet-ghi-chu">Ghi chú cho Agent:
          <input type="text" spellcheck="false" placeholder="(tùy chọn) ví dụ: dùng thư mục khác — Enter ở ô này = Từ chối kèm ghi chú"></label>
        <label class="ag-duyet-luon"><input type="checkbox"> <span></span></label>
      </div>
      <div class="hop-chan">
        <small class="giai-thich">Enter = Cho chạy · Esc = Từ chối</small><span class="khoang"></span>
        <button type="button" class="nut" data-qd="tu_choi">⛔ Từ chối</button>
        <button type="button" class="nut chinh" data-qd="dong_y">✅ Cho chạy</button>
      </div>
    </div>`;
  document.body.appendChild(hopDuyet);
  const oGhiChu = hopDuyet.querySelector('.ag-duyet-ghi-chu input');
  const oLuon = hopDuyet.querySelector('.ag-duyet-luon input');

  // ---------------------------------------------------------------- trạng thái
  const RUNS = new Map();   // run_id -> trạng thái run đã biết
  let dangXem = null;       // run_id đang hiện trên dòng thời gian (null = mục tiêu mới)
  let V = null;             // ngữ cảnh vẽ dòng thời gian của run đang xem
  let dsRun = [];           // lịch sử (GET runs)
  let duyetHienTai = null;  // { st, ev, nhom } đang hiện trong hộp duyệt
  let daTaiLichSu = false;
  let dangCai = false;

  function layRun(id) {
    let st = RUNS.get(id);
    if (!st) {
      st = {
        id, seq: 0, suKien: [], xong: false, trangThai: 'dang_chay', mucTieu: '', model: '', goc: '', toiDa: 0,
        buocMax: 0, nhomBuoc: {}, files: [], tomTat: '', choDuyet: null, choTraLoi: null, loiCuoi: '',
        choPhepNhom: new Set(), cho: [], dangPoll: false, matKetNoi: false, moiTao: false, daTaiHoSo: false,
      };
      RUNS.set(id, st);
    }
    return st;
  }
  function runHoatDong() {
    for (const st of RUNS.values()) if (!st.xong) return st;
    return null;
  }
  function themFiles(st, files) {
    for (const f of files || []) {
      const p = typeof f === 'string' ? f : (f && f.p);
      if (p && !st.files.includes(p)) st.files.push(p);
    }
  }

  // ---------------------------------------------------------------- nhận sự kiện
  function nhanSuKien(st, ds, khongVe) {
    for (const ev of ds || []) {
      if (!ev || typeof ev !== 'object') continue;
      const seq = Number(ev.seq) || 0;
      if (seq && seq <= st.seq) continue;   // trùng (long-poll lặp lại)
      if (seq) st.seq = seq;
      st.suKien.push(ev);
      apSuKien(st, ev);
      if (!khongVe && dangXem === st.id && V) ve(ev);
    }
    if (khongVe) return;
    if (dangXem === st.id) { veHopHoi(); veFiles(); }
    capNhatThanhTT();
    xuLyCho(st);
  }

  function apSuKien(st, ev) {
    const loai = ev.loai;
    if (st.choTraLoi && loai !== 'cho_tra_loi' && loai !== 'tien_do') {
      st.choTraLoi = null;
      if (st.trangThai === 'cho_tra_loi') st.trangThai = 'dang_chay';
    }
    switch (loai) {
      case 'bat_dau':
        st.mucTieu = ev.muc_tieu || st.mucTieu;
        st.model = ev.model || st.model;
        st.goc = ev.goc || st.goc;
        if (ev.toi_da_buoc) st.toiDa = Number(ev.toi_da_buoc);
        break;
      case 'goi_tool':
        st.buocMax = Math.max(st.buocMax, Number(ev.buoc) || 0);
        st.nhomBuoc[String(ev.buoc)] = ev.nhom;
        break;
      case 'cho_duyet':
        st.trangThai = 'cho_duyet';
        st.choDuyet = ev;
        break;
      case 'da_duyet':
        if (st.choDuyet && String(st.choDuyet.buoc) === String(ev.buoc)) st.choDuyet = null;
        if (st.trangThai === 'cho_duyet') st.trangThai = 'dang_chay';
        if (duyetHienTai && duyetHienTai.st === st && String(duyetHienTai.ev.buoc) === String(ev.buoc)) dongHopDuyet();
        break;
      case 'cho_tra_loi':
        st.trangThai = 'cho_tra_loi';
        st.choTraLoi = ev;
        break;
      case 'ket_qua_tool':
        themFiles(st, ev.files);
        break;
      case 'loi':
        st.loiCuoi = ev.thong_bao || '';
        break;
      case 'ket_thuc':
        st.trangThai = ev.ly_do || 'xong';
        st.tomTat = ev.tom_tat || '';
        themFiles(st, ev.files);
        ketThucRun(st);
        break;
      default:
        break;
    }
  }

  function ketThucRun(st) {
    st.xong = true;
    st.choDuyet = null;
    st.choTraLoi = null;
    if (duyetHienTai && duyetHienTai.st === st) dongHopDuyet();
    const kq = {
      ok: st.trangThai === 'xong', ly_do: st.trangThai, tom_tat: st.tomTat, loi: st.loiCuoi,
      files: st.files.map((p) => ({ p, url: urlFile(st.id, p), run_id: st.id })),
    };
    const cho = st.cho.splice(0);
    cho.forEach((r) => r(kq));
    if (daTaiLichSu) setTimeout(taiLichSu, 300);
  }

  /** Sau mỗi lô sự kiện: mở hộp duyệt / hộp hỏi nếu run đang chờ người dùng. */
  function xuLyCho(st) {
    const ev = st.choDuyet;
    if (ev && !ev._daXuLy) {
      ev._daXuLy = true;
      const nhom = chuanNhom(st.nhomBuoc[String(ev.buoc)] || ev.nhom || '');
      if (nhom && !ev.bat_buoc && st.choPhepNhom.has(nhom)) guiDuyet(st, ev, 'dong_y', '', true);
      else hienHopDuyet(st, ev, nhom);
    }
    if (st.choTraLoi && !st.choTraLoi._daXuLy) {
      st.choTraLoi._daXuLy = true;
      mo();
      if (dangXem !== st.id) xemRun(st.id);
      else { veHopHoi(); oTraLoi.focus(); }
    }
  }

  // ---------------------------------------------------------------- long-poll
  async function theoDoi(id) {
    const st = layRun(id);
    if (st.dangPoll || st.xong) return;
    st.dangPoll = true;
    let soLoi = 0;
    try {
      while (!st.xong) {
        let d;
        try {
          d = await goi(`events?run_id=${enc(id)}&tu=${st.seq}`);
        } catch (e) {
          if (e.ma === 404) {   // run không còn
            st.trangThai = 'loi';
            st.loiCuoi = e.message;
            ketThucRun(st);
            break;
          }
          soLoi++;
          st.matKetNoi = true;
          capNhatThanhTT();
          await ngu(Math.min(10000, 1000 * soLoi));
          continue;
        }
        soLoi = 0;
        if (st.matKetNoi) { st.matKetNoi = false; capNhatThanhTT(); }
        nhanSuKien(st, (d && d.su_kien) || []);
        if (d && d.xong && !st.xong) await ketThucTheoHoSo(st);   // server báo xong mà chưa thấy sự kiện ket_thuc
      }
    } finally {
      st.dangPoll = false;
      capNhatThanhTT();
      if (dangXem === st.id) { veHopHoi(); veFiles(); }
    }
  }

  async function ketThucTheoHoSo(st) {
    try {
      const hs = await goi('runs/' + enc(st.id));
      st.trangThai = DANG_HOAT_DONG.has(hs.trang_thai) ? 'loi' : (hs.trang_thai || 'xong');
      st.tomTat = hs.tom_tat || st.tomTat;
      themFiles(st, hs.files);
    } catch (e) {
      if (DANG_HOAT_DONG.has(st.trangThai)) st.trangThai = 'xong';
    }
    ketThucRun(st);
  }

  // ---------------------------------------------------------------- vẽ dòng thời gian
  function ganCuoi() { return dongTG.scrollHeight - dongTG.scrollTop - dongTG.clientHeight < 80; }

  function veLaiDongTG() {
    dongTG.textContent = '';
    V = { the: new Map(), nghi: null, noiDung: null };
    const st = dangXem ? RUNS.get(dangXem) : null;
    if (!st) veGoiY();
    else {
      for (const ev of st.suKien) ve(ev);
      if (!st.suKien.length) {
        dongTG.append(tao('div', 'ag-cho-dau', st.xong ? 'Run này không có sự kiện nào.' : '⏳ Đang chờ Agent bắt đầu... (lần đầu nạp model có thể mất 10–40 giây)'));
      }
    }
    dongTG.scrollTop = dongTG.scrollHeight;
    capNhatThanhTT();
    veHopHoi();
    veFiles();
    veChonLichSu();
  }

  function veGoiY() {
    const hop = tao('div', 'ag-goi-y');
    hop.append(tao('p', '', 'Giao cho Agent một việc nhiều bước, Agent sẽ tự chọn công cụ (tạo file Word/Excel/PDF, chạy lệnh, điều khiển phần mềm), làm từng bước và hỏi bạn trước khi chạy lệnh trên máy.'));
    hop.append(tao('b', '', 'Thử một trong các ví dụ:'));
    for (const g of GOI_Y) {
      const b = tao('button', '', g);
      b.type = 'button';
      b.onclick = () => { oMucTieu.value = g; oMucTieu.focus(); };
      hop.append(b);
    }
    dongTG.append(hop);
  }

  function ve(ev) {
    if (!V) return;
    const cuoi = ganCuoi();
    const choDau = dongTG.querySelector('.ag-cho-dau');
    if (choDau) choDau.remove();
    const loai = ev.loai;
    if (loai !== 'suy_nghi' && loai !== 'tien_do') V.nghi = null;
    if (loai !== 'noi_dung' && loai !== 'tien_do') V.noiDung = null;

    switch (loai) {
      case 'bat_dau': {
        const d = tao('div', 'ag-dong ag-bat-dau');
        d.append(tao('div', 'ag-dong-dau', '🚀 Bắt đầu · ' + gio(ev.luc)));
        d.append(tao('div', 'ag-muc-tieu-chu', ev.muc_tieu || ''));
        const phu = [ev.model && ('Model: ' + ev.model), ev.goc && ('Thư mục làm việc: ' + ev.goc)].filter(Boolean).join(' · ');
        if (phu) d.append(tao('small', '', phu));
        dongTG.append(d);
        break;
      }
      case 'suy_nghi': {
        if (!V.nghi) {
          const det = tao('details', 'suy-nghi ag-nghi');
          det.append(tao('summary', '', '🧠 Suy nghĩ'));
          V.nghi = tao('div', 'chu-nghi');
          det.append(V.nghi);
          dongTG.append(det);
        }
        V.nghi.append(document.createTextNode(ev.chu || ''));
        break;
      }
      case 'noi_dung': {
        if (!V.noiDung) {
          V.noiDung = tao('div', 'ag-noi-dung');
          dongTG.append(V.noiDung);
        }
        V.noiDung.append(document.createTextNode(ev.chu || ''));
        break;
      }
      case 'goi_tool':
        taoThe(ev);
        break;
      case 'cho_duyet': {
        const the = layThe(ev);
        the.classList.add('dang-cho-duyet');
        datTTThe(the, '⏸ Chờ bạn duyệt');
        const lyDo = the.querySelector('.ag-the-ly-do');
        lyDo.textContent = ev.ly_do || '';
        lyDo.hidden = !ev.ly_do;
        const nut = the.querySelector('.ag-the-duyet');
        nut.hidden = false;
        nut.onclick = () => {
          const st = RUNS.get(dangXem);
          if (st && st.choDuyet && String(st.choDuyet.buoc) === String(ev.buoc)) {
            hienHopDuyet(st, st.choDuyet, chuanNhom(st.nhomBuoc[String(ev.buoc)] || ''));
          }
        };
        break;
      }
      case 'da_duyet': {
        const the = layThe(ev);
        the.classList.remove('dang-cho-duyet');
        the.querySelector('.ag-the-duyet').hidden = true;
        const qd = ev.quyet_dinh;
        if (qd === 'tu_choi' || qd === 'cam') { the.classList.add('bi-chan'); datTTThe(the, QUYET_DINH[qd]); }
        else datTTThe(the, qd === 'dong_y' ? '✅ Được phép · đang chạy...' : '⏳ Đang chạy...');
        const ghi = the.querySelector('.ag-the-qd');
        ghi.textContent = QUYET_DINH[qd] || qd || '';
        ghi.hidden = !ghi.textContent;
        break;
      }
      case 'tien_do': {
        const the = layThe(ev);
        const td = the.querySelector('.ag-the-tien-do');
        td.textContent = '⏳ ' + (ev.chu || '');
        td.hidden = false;
        break;
      }
      case 'ket_qua_tool':
        veKetQuaThe(layThe(ev), ev);
        break;
      case 'cho_tra_loi': {
        const d = tao('div', 'ag-dong ag-hoi-lai');
        d.append(tao('div', 'ag-dong-dau', '❓ Agent hỏi · ' + gio(ev.luc)));
        d.append(tao('div', 'ag-chu', ev.cau_hoi || ''));
        dongTG.append(d);
        break;
      }
      case 'tra_loi_cua_ban': {   // dòng cục bộ (không phải sự kiện server)
        const d = tao('div', 'ag-dong ag-ban-tra-loi');
        d.append(tao('div', 'ag-dong-dau', '💬 Bạn trả lời'));
        d.append(tao('div', 'ag-chu', ev.chu || ''));
        dongTG.append(d);
        break;
      }
      case 'loi':
        dongTG.append(tao('div', 'thong-bao-loi', '⚠️ ' + (ev.thong_bao || 'Lỗi không rõ')));
        break;
      case 'ket_thuc': {
        const ly = ev.ly_do || 'xong';
        for (const the of V.the.values()) {   // thẻ tool chưa có kết quả (bị dừng giữa chừng)
          if (the.classList.contains('co-kq')) continue;
          the.classList.remove('dang-cho-duyet');
          the.querySelector('.ag-the-duyet').hidden = true;
          the.querySelector('.ag-the-tien-do').hidden = true;
          if (!the.classList.contains('bi-chan')) datTTThe(the, '⏹ Không chạy xong');
        }
        const d = tao('div', 'ag-ket-thuc kt-' + ly);
        d.append(tao('div', 'ag-dong-dau', (KET_THUC[ly] || ly) + ' · ' + gio(ev.luc)));
        if (ev.tom_tat) d.append(tao('div', 'ag-chu', ev.tom_tat));
        const files = (ev.files || []).map((f) => (typeof f === 'string' ? f : f && f.p)).filter(Boolean);
        if (files.length) {
          const ds = tao('div', 'ag-the-files');
          files.forEach((p) => ds.append(taoDongFile(dangXem, p)));
          d.append(ds);
        }
        dongTG.append(d);
        break;
      }
      default:
        break;
    }
    if (cuoi) dongTG.scrollTop = dongTG.scrollHeight;
  }

  function taoThe(ev) {
    const nhom = chuanNhom(ev.nhom);
    const the = tao('div', 'ag-the' + (nhom ? ' nhom-' + nhom : ''));
    const dau = tao('div', 'ag-the-dau');
    if (nhom) dau.append(tao('span', 'ag-nhom', NHOM[nhom].icon + ' ' + NHOM[nhom].ten));
    const ten = tao('b', 'ag-the-ten', tenTool(ev.ten));
    ten.title = ev.ten || '';
    dau.append(ten, tao('span', 'ag-the-tt', '⏳ Đang chạy...'), tao('span', 'khoang'),
      tao('small', 'ag-the-gio', (ev.buoc ? 'Bước ' + ev.buoc + ' · ' : '') + gio(ev.luc)));
    the.append(dau);
    const tomTat = tomTatThamSo(ev.tham_so);
    if (tomTat) the.append(tao('div', 'ag-the-tom-tat', tomTat));
    const det = tao('details', 'ag-the-ts');
    det.append(tao('summary', '', 'Tham số'));
    const hopTS = tao('div', 'ag-ts');
    veThamSo(hopTS, ev.tham_so);
    det.append(hopTS);
    if (ev.nhom === 'chay' || ev.nhom === 'dieu_khien') det.open = true;   // lệnh chạy trên máy: luôn cho thấy
    the.append(det);
    const lyDo = tao('div', 'ag-the-ly-do'); lyDo.hidden = true;
    const qd = tao('div', 'ag-the-qd'); qd.hidden = true;
    const nutDuyet = tao('button', 'nut nho chinh ag-the-duyet', '⏸ Xem & duyệt'); nutDuyet.type = 'button'; nutDuyet.hidden = true;
    const td = tao('div', 'ag-the-tien-do'); td.hidden = true;
    const kq = tao('div', 'ag-the-kq');
    the.append(lyDo, qd, nutDuyet, td, kq);
    if (ev.buoc !== undefined) V.the.set(String(ev.buoc), the);
    dongTG.append(the);
    return the;
  }

  function layThe(ev) {
    const the = ev.buoc !== undefined && V.the.get(String(ev.buoc));
    if (the) return the;
    const st = RUNS.get(dangXem);
    return taoThe({ buoc: ev.buoc, ten: ev.ten || '?', tham_so: ev.tham_so || {}, nhom: st && st.nhomBuoc[String(ev.buoc)], luc: ev.luc });
  }

  function datTTThe(the, chu) { the.querySelector('.ag-the-tt').textContent = chu; }

  function veKetQuaThe(the, ev) {
    the.classList.add('co-kq');
    the.classList.remove('dang-cho-duyet');
    the.querySelector('.ag-the-duyet').hidden = true;
    the.querySelector('.ag-the-tien-do').hidden = true;
    the.classList.toggle('loi', !ev.ok);
    if (!the.classList.contains('bi-chan')) datTTThe(the, ev.ok ? '✅ Xong' : '⚠️ Lỗi');
    const kq = the.querySelector('.ag-the-kq');
    kq.textContent = '';
    if (ev.loi) {
      kq.append(tao('div', 'ag-the-loi', ev.loi));
      if (ev.ma === 'thieu_thu_vien' || /thư viện/i.test(ev.loi)) {
        const b = tao('button', 'nut nho', '📚 Cài thư viện');
        b.type = 'button';
        b.onclick = () => chonTab('thuvien');
        kq.append(b);
      }
    }
    if (ev.ketqua) {
      const det = tao('details', 'ag-the-ketqua');
      det.append(tao('summary', '', 'Kết quả' + (ev.ketqua.length > 200 ? ` (${ev.ketqua.length.toLocaleString('vi-VN')} ký tự)` : '')));
      det.append(tao('pre', 'ag-code', ev.ketqua));
      det.open = ev.ketqua.length <= 200;
      kq.append(det);
    }
    const files = (ev.files || []).map((f) => (typeof f === 'string' ? f : f && f.p)).filter(Boolean);
    if (files.length) {
      const ds = tao('div', 'ag-the-files');
      files.forEach((p) => ds.append(taoDongFile(dangXem, p)));
      kq.append(ds);
    }
  }

  // ---------------------------------------------------------------- thanh trạng thái, hộp hỏi, file
  function capNhatThanhTT() {
    const st = dangXem ? RUNS.get(dangXem) : null;
    const tt = q('.ag-tt'), chu = q('.ag-tt-chu'), phu = q('.ag-tt-phu');
    if (!st) {
      tt.className = 'ag-tt';
      chu.textContent = 'Chưa chạy';
      phu.textContent = 'Nhập mục tiêu rồi bấm ▶ Chạy';
    } else {
      const t = TRANG_THAI[st.trangThai] || { chu: st.trangThai, lop: '' };
      tt.className = 'ag-tt ' + t.lop;
      chu.textContent = st.matKetNoi ? 'Mất kết nối, đang thử lại...' : t.chu;
      const toiDa = st.toiDa || (st.xong ? 0 : Number(cd().agent_toi_da_buoc || 20));
      phu.textContent = [st.buocMax || toiDa ? `Bước ${st.buocMax}${toiDa ? '/' + toiDa : ''}` : '', st.model].filter(Boolean).join(' · ');
    }
    q('[data-hd=dunglai]').hidden = !(st && st.xong && st.mucTieu);
    const hd = runHoatDong();
    nutChay.disabled = !!hd;
    nutChay.title = hd ? 'Agent đang chạy một việc khác — chờ xong hoặc bấm ⏹ Dừng' : 'Chạy (Ctrl+Enter)';
    nutDung.disabled = !hd;
    if (nutAgent) {
      nutAgent.classList.toggle('dang-bat', appEl.classList.contains('co-agent'));
      nutAgent.classList.toggle('ag-dang-chay', !!hd);
      const nhan = nutAgent.querySelector('span');
      if (nhan) nhan.textContent = hd ? (hd.trangThai === 'dang_chay' ? 'Agent · đang chạy' : 'Agent · chờ bạn') : 'Agent';
    }
  }

  function veHopHoi() {
    const st = dangXem ? RUNS.get(dangXem) : null;
    const coHoi = !!(st && st.choTraLoi && !st.xong);
    hopHoi.hidden = !coHoi;
    if (coHoi) q('.ag-hoi-chu').textContent = st.choTraLoi.cau_hoi || '';
  }

  function veFiles() {
    const st = dangXem ? RUNS.get(dangXem) : null;
    const ds = q('.ag-ds-file');
    ds.textContent = '';
    const co = !!(st && st.files.length);
    hopFiles.hidden = !co;
    if (!co) return;
    st.files.forEach((p) => ds.append(taoDongFile(st.id, p)));
  }

  async function guiTraLoi() {
    const st = dangXem ? RUNS.get(dangXem) : null;
    const chu = oTraLoi.value.trim();
    if (!st || !st.choTraLoi) return;
    if (!chu) { oTraLoi.focus(); return; }
    try {
      await goi('answer', { body: { run_id: st.id, cau_tra_loi: chu } });
      oTraLoi.value = '';
      st.choTraLoi = null;
      if (st.trangThai === 'cho_tra_loi') st.trangThai = 'dang_chay';
      ve({ loai: 'tra_loi_cua_ban', chu });
      veHopHoi();
      capNhatThanhTT();
    } catch (e) { thongBao('Không gửi được câu trả lời: ' + e.message, 'loi'); }
  }

  // ---------------------------------------------------------------- hộp duyệt
  function hienHopDuyet(st, ev, nhom) {
    duyetHienTai = { st, ev, nhom };
    mo();
    if (dangXem !== st.id) xemRun(st.id);
    hopDuyet.className = nhom ? 'nhom-' + nhom : '';
    hopDuyet.querySelector('.ag-duyet-buoc').textContent = ev.buoc ? 'Bước ' + ev.buoc : '';
    hopDuyet.querySelector('.ag-duyet-ly-do').textContent = ev.ly_do || 'Agent muốn chạy công cụ sau trên máy bạn.';
    const nhomEl = hopDuyet.querySelector('.ag-nhom');
    nhomEl.textContent = nhom ? NHOM[nhom].icon + ' ' + NHOM[nhom].ten : '';
    nhomEl.hidden = !nhom;
    hopDuyet.querySelector('.ag-duyet-ten').textContent = tenTool(ev.ten);
    hopDuyet.querySelector('.ag-duyet-ma').textContent = ev.ten || '';
    veThamSo(hopDuyet.querySelector('.ag-duyet-ts'), ev.tham_so);
    oGhiChu.value = '';
    oLuon.checked = false;
    const luon = hopDuyet.querySelector('.ag-duyet-luon');
    luon.hidden = !nhom;
    if (nhom) luon.querySelector('span').textContent = `Luôn cho phép nhóm "${NHOM[nhom].ten}" trong run này (không đổi cài đặt)`;
    if (!hopDuyet.open) hopDuyet.showModal();
    hopDuyet.querySelector('[data-qd=dong_y]').focus();
  }

  function dongHopDuyet() {
    duyetHienTai = null;
    if (hopDuyet.open) hopDuyet.close();
  }

  async function quyetDinh(qd) {
    const x = duyetHienTai;
    if (!x) { dongHopDuyet(); return; }
    const ghiChu = oGhiChu.value.trim();
    if (qd === 'dong_y' && oLuon.checked && x.nhom) x.st.choPhepNhom.add(x.nhom);
    dongHopDuyet();
    await guiDuyet(x.st, x.ev, qd, ghiChu, false);
  }

  async function guiDuyet(st, ev, qd, ghiChu, tuDong) {
    try {
      await goi('approve', { body: { run_id: st.id, buoc: ev.buoc, quyet_dinh: qd, ghi_chu: ghiChu || '' } });
      if (tuDong) thongBao(`🤖 Tự cho phép bước ${ev.buoc} (${tenTool(ev.ten)}) theo lựa chọn trong run này`);
    } catch (e) {
      thongBao('Không gửi được quyết định: ' + e.message + ' — bấm "⏸ Xem & duyệt" trên thẻ để thử lại.', 'loi');
    }
  }

  hopDuyet.addEventListener('click', (e) => {
    const b = e.target.closest('button[data-qd]');
    if (b) quyetDinh(b.dataset.qd);
  });
  hopDuyet.addEventListener('cancel', (e) => { e.preventDefault(); quyetDinh('tu_choi'); });   // phím Esc
  hopDuyet.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); quyetDinh('tu_choi'); return; }
    if (e.key !== 'Enter' || e.shiftKey || e.isComposing || e.keyCode === 229) return;
    e.preventDefault(); e.stopPropagation();
    // Enter trên một nút = bấm nút đó; trong ô ghi chú = Từ chối kèm ghi chú; chỗ khác = Cho chạy
    if (e.target.dataset && e.target.dataset.qd) quyetDinh(e.target.dataset.qd);
    else quyetDinh(e.target === oGhiChu ? 'tu_choi' : 'dong_y');
  });

  // ---------------------------------------------------------------- chạy / dừng / xem run
  async function chayMoi() {
    const muc = oMucTieu.value.trim();
    if (!muc) { thongBao('Hãy nhập mục tiêu cho Agent.'); oMucTieu.focus(); return; }
    if (runHoatDong()) { thongBao('Agent đang chạy một việc khác. Hãy chờ xong hoặc bấm ⏹ Dừng.'); return; }
    nutChay.disabled = true;
    try {
      const id = await batDauRun(muc);
      oMucTieu.value = '';
      xemRun(id);
    } catch (e) {
      thongBao(e.message, 'loi');
    } finally {
      capNhatThanhTT();
    }
  }

  async function batDauRun(muc) {
    let d;
    try {
      d = await goi('run', { body: { muc_tieu: muc } });
    } catch (e) {
      if (e.ma === 409) e.message = 'Agent đang chạy một việc khác. Hãy chờ xong hoặc bấm ⏹ Dừng. (' + e.message + ')';
      else if (e.ma === 404 || e.ma === 501) e.message = 'Agent chưa sẵn sàng trong phần nền của app. (' + e.message + ')';
      throw e;
    }
    const st = layRun(d.run_id);
    st.mucTieu = muc;
    st.moiTao = true;
    st.toiDa = Number(cd().agent_toi_da_buoc || 0) || 0;
    dsRun = [{ run_id: d.run_id, muc_tieu: muc, luc: Date.now() / 1000, trang_thai: 'dang_chay', model: '' },
      ...dsRun.filter((r) => r.run_id !== d.run_id)];
    veLichSu();
    return d.run_id;
  }

  async function dungRun(id) {
    const st = id ? RUNS.get(id) : runHoatDong();
    if (!st) return;
    try { await goi('stop', { body: { run_id: st.id } }); thongBao('⏹ Đã gửi lệnh dừng Agent'); }
    catch (e) { thongBao('Không dừng được: ' + e.message, 'loi'); }
  }

  async function xemRun(id) {
    dangXem = id;
    chonTab('chay');
    const st = layRun(id);
    veLaiDongTG();
    if (st.xong || st.dangPoll) return;
    const r = dsRun.find((x) => x.run_id === id);
    if (st.moiTao || (r && DANG_HOAT_DONG.has(r.trang_thai))) { theoDoi(id); return; }
    if (!st.daTaiHoSo) {
      try {
        const hs = await goi('runs/' + enc(id));
        st.daTaiHoSo = true;
        apHoSo(st, hs);
      } catch (e) {
        thongBao('Không đọc được run: ' + e.message, 'loi');
        return;
      }
      if (dangXem === id) veLaiDongTG();
    }
    if (!st.xong) { xuLyCho(st); theoDoi(id); }
  }

  /** Nạp hồ sơ run (mục 6.2) vào trạng thái. */
  function apHoSo(st, hs) {
    hs = hs || {};
    st.mucTieu = hs.muc_tieu || st.mucTieu;
    st.model = hs.model || st.model;
    st.goc = hs.goc || st.goc;
    let ds = Array.isArray(hs.su_kien) ? hs.su_kien : [];
    if (!ds.length && Array.isArray(hs.buoc) && !DANG_HOAT_DONG.has(hs.trang_thai)) {
      // hồ sơ (đã kết thúc) không lưu sự kiện: dựng lại dòng thời gian từ danh sách bước
      ds = [{ loai: 'bat_dau', muc_tieu: hs.muc_tieu, model: hs.model, goc: hs.goc, luc: hs.luc_bat_dau }];
      for (const b of hs.buoc) {
        ds.push({ loai: 'goi_tool', buoc: b.so, ten: b.ten, tham_so: b.tham_so, nhom: b.nhom, luc: b.luc });
        if (b.quyet_dinh) ds.push({ loai: 'da_duyet', buoc: b.so, quyet_dinh: b.quyet_dinh });
        ds.push({ loai: 'ket_qua_tool', buoc: b.so, ok: b.ok, ketqua: b.ketqua, loi: b.loi || '', files: b.files || [] });
      }
      ds.push({ loai: 'ket_thuc', ly_do: hs.trang_thai, tom_tat: hs.tom_tat, files: hs.files || [], luc: hs.luc_ket_thuc });
      ds.forEach((ev) => { st.suKien.push(ev); apSuKien(st, ev); });
    } else {
      nhanSuKien(st, ds, true);
    }
    themFiles(st, hs.files);
    if (!st.xong && !DANG_HOAT_DONG.has(hs.trang_thai)) {
      st.trangThai = hs.trang_thai || 'xong';
      st.tomTat = hs.tom_tat || st.tomTat;
      st.xong = true;
    } else if (!st.xong && hs.trang_thai) {
      st.trangThai = hs.trang_thai;
    }
    // Hồ sơ cũ: không bật lại hộp duyệt/hỏi cho run đã kết thúc
    if (st.xong) { st.choDuyet = null; st.choTraLoi = null; }
  }

  function mucTieuMoi() {
    dangXem = null;
    chonTab('chay');
    veLaiDongTG();
    oMucTieu.focus();
  }

  // ---------------------------------------------------------------- lịch sử
  async function taiLichSu() {
    try {
      const d = await goi('runs');
      dsRun = Array.isArray(d) ? d : (d && d.runs) || [];
      daTaiLichSu = true;
      veLichSu();
      return true;
    } catch (e) {
      veLichSu(e);
      return false;
    }
  }

  function veLichSu(loi) {
    const hop = q('.ag-ds-run');
    hop.textContent = '';
    if (loi) {
      hop.append(tao('div', 'trong-rong', loi.ma === 404 || loi.ma === 501
        ? 'Agent chưa sẵn sàng trong phần nền của app.' : 'Không tải được lịch sử: ' + loi.message));
      return;
    }
    if (!dsRun.length) { hop.append(tao('div', 'trong-rong', 'Chưa có lần chạy nào.')); return; }
    for (const r of dsRun) {
      const st = RUNS.get(r.run_id);
      const trangThai = (st && (st.xong || !r.trang_thai) ? st.trangThai : r.trang_thai) || '';
      const t = TRANG_THAI[trangThai] || { chu: trangThai, lop: '' };
      const el = tao('div', 'ag-run');
      el.dataset.id = r.run_id;
      el.title = r.muc_tieu || '';
      el.append(tao('div', 'ag-run-muc', r.muc_tieu || '(không có mục tiêu)'));
      const phu = tao('div', 'ag-run-phu');
      phu.append(tao('span', 'ag-the-tt-nho ' + t.lop, t.chu), tao('span', '', ngayGio(r.luc)));
      if (r.model) phu.append(tao('span', '', r.model));
      el.append(phu);
      el.onclick = () => xemRun(r.run_id);
      hop.append(el);
    }
    veChonLichSu();
  }

  function veChonLichSu() {
    panel.querySelectorAll('.ag-run').forEach((el) => el.classList.toggle('chon', el.dataset.id === dangXem));
  }

  // ---------------------------------------------------------------- thư viện
  async function taiThuVien() {
    const hopGoi = q('.ag-ds-goi'), hopTool = q('.ag-ds-tool'), nutCai = q('[data-hd=cai]');
    hopGoi.textContent = 'Đang kiểm tra...';
    const [deps, tools] = await Promise.allSettled([goi('deps'), goi('tools')]);
    hopGoi.textContent = '';
    if (deps.status === 'fulfilled') {
      const ds = Array.isArray(deps.value) ? deps.value : (deps.value && deps.value.goi) || [];
      const bang = tao('table', 'bang-model ag-bang-goi');
      const thieu = [];
      for (const g of ds) {
        if (!g.da_cai) thieu.push(g.goi);
        const tr = document.createElement('tr');
        const td1 = document.createElement('td');
        td1.append(tao('b', '', g.goi || g.module || '?'));
        if (g.dung_cho) td1.append(tao('div', 'mo', 'Dùng cho: ' + g.dung_cho));
        const td2 = tao('td', 'phai ' + (g.da_cai ? 'ag-ok' : 'ag-thieu'),
          g.da_cai ? '✓ Đã cài' + (g.phien_ban ? ' ' + g.phien_ban : '') : '✗ Chưa cài');
        tr.append(td1, td2);
        bang.append(tr);
      }
      hopGoi.append(ds.length ? bang : tao('div', 'trong-rong', 'Không có thông tin thư viện.'));
      nutCai.hidden = dangCai;
      nutCai.dataset.goi = JSON.stringify(thieu);
      nutCai.textContent = thieu.length ? `⬇ Cài ${thieu.length} thư viện còn thiếu` : '🔄 Cài lại / cập nhật thư viện';
      nutCai.className = thieu.length ? 'nut chinh' : 'nut nho';
    } else {
      hopGoi.append(tao('div', 'thong-bao-loi', '⚠️ Không kiểm tra được thư viện: ' + deps.reason.message));
      nutCai.hidden = true;
    }
    hopTool.textContent = '';
    if (tools.status === 'fulfilled') {
      const ds = Array.isArray(tools.value) ? tools.value : (tools.value && tools.value.tools) || [];
      for (const nhom of Object.keys(NHOM)) {
        const cua = ds.filter((t) => t.nhom === nhom);
        if (!cua.length) continue;
        const khoi = tao('div', 'ag-nhom-tool nhom-' + nhom);
        khoi.append(tao('div', 'ag-nhom-tool-ten', NHOM[nhom].icon + ' ' + NHOM[nhom].ten));
        const hang = tao('div', 'ag-ds-chip');
        for (const t of cua) {
          const c = tao('span', 'ag-chip' + (t.san_sang === false ? ' chua-san' : ''), tenTool(t.ten));
          c.title = `${t.ten}\n${t.mo_ta || ''}` + (t.san_sang === false ? `\nChưa sẵn sàng — thiếu: ${(t.thieu || []).join(', ')}` : '');
          hang.append(c);
        }
        khoi.append(hang);
        hopTool.append(khoi);
      }
      if (!ds.length) hopTool.append(tao('div', 'trong-rong', 'Chưa có công cụ nào.'));
    } else {
      hopTool.append(tao('div', 'thong-bao-loi', '⚠️ ' + tools.reason.message));
    }
  }

  async function caiThuVien() {
    if (dangCai) return;
    const nutCai = q('[data-hd=cai]'), log = q('.ag-log');
    let goiCai = [];
    try { goiCai = JSON.parse(nutCai.dataset.goi || '[]'); } catch (e) { goiCai = []; }
    dangCai = true;
    nutCai.hidden = true;
    log.hidden = false;
    log.textContent = '⏳ Đang cài' + (goiCai.length ? ' ' + goiCai.join(', ') : ' tất cả thư viện') + '... (cần Internet, có thể mất 1–3 phút)\n';
    let ok = null;
    try {
      const res = await fetch('/api/agent/deps/install', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ goi: goiCai }),
      });
      if (!res.ok) {
        let d = {}; try { d = await res.json(); } catch (e) { /* bỏ qua */ }
        throw new Error(d.error || 'Lỗi HTTP ' + res.status);
      }
      await docLuong(res, (d) => {
        if (d.error) throw new Error(d.error);
        if (d.dong !== undefined) {
          log.append(document.createTextNode(String(d.dong).replace(/\n$/, '') + '\n'));
          log.scrollTop = log.scrollHeight;
        }
        if (d.xong) ok = !!d.ok;
      });
      if (ok) { log.append(document.createTextNode('\n✅ Cài xong.\n')); thongBao('✅ Đã cài thư viện cho Agent'); }
      else log.append(document.createTextNode('\n⚠️ Cài không thành công — xem log phía trên.\n'));
    } catch (e) {
      log.append(document.createTextNode('\n⚠️ ' + e.message + '\n'));
    } finally {
      log.scrollTop = log.scrollHeight;
      dangCai = false;
      if (typeof lamMoiChatTools === 'function') lamMoiChatTools();
      taiThuVien();
    }
  }

  // ---------------------------------------------------------------- mở / đóng panel, tab
  function chonTab(tab) {
    if (tab === 'lichsu' && appEl.classList.contains('agent-rong') && window.innerWidth > 760) tab = 'chay';
    panel.querySelectorAll('.ag-tab button').forEach((b) => b.classList.toggle('chon', b.dataset.tab === tab));
    panel.querySelectorAll('.ag-view').forEach((v) => v.classList.toggle('hien', v.dataset.view === tab));
    if (tab === 'lichsu') taiLichSu();
    if (tab === 'thuvien') taiThuVien();
  }

  function mo() {
    if (!appEl.classList.contains('co-agent')) {
      appEl.classList.add('co-agent');
      if (!daTaiLichSu) taiLichSu();
    }
    capNhatThanhTT();
  }
  function dong() {
    appEl.classList.remove('co-agent', 'agent-rong');
    capNhatThanhTT();
  }
  function batTat() {
    if (appEl.classList.contains('co-agent')) dong();
    else { mo(); if (!dangXem) oMucTieu.focus(); }
  }

  panel.addEventListener('click', (e) => {
    const tab = e.target.closest('.ag-tab button');
    if (tab) { chonTab(tab.dataset.tab); return; }
    const b = e.target.closest('button[data-hd]');
    if (!b) return;
    const hd = b.dataset.hd;
    if (hd === 'dong') dong();
    else if (hd === 'rong') {
      appEl.classList.toggle('agent-rong');
      if (appEl.classList.contains('agent-rong')) { taiLichSu(); if (panel.querySelector('.ag-view.hien[data-view=lichsu]')) chonTab('chay'); }
    } else if (hd === 'chay') chayMoi();
    else if (hd === 'dung') dungRun();
    else if (hd === 'moi') mucTieuMoi();
    else if (hd === 'tailai') taiLichSu();
    else if (hd === 'traloi') guiTraLoi();
    else if (hd === 'tailaitv') taiThuVien();
    else if (hd === 'cai') caiThuVien();
    else if (hd === 'mothumuc') moFile(dangXem || 'chat', '');
    else if (hd === 'caidat') { if (typeof moCaiDat === 'function') { moCaiDat(); const s = document.getElementById('caiDatAgent'); if (s) s.scrollIntoView(); } }
    else if (hd === 'dunglai') {
      const st = dangXem && RUNS.get(dangXem);
      if (st) { oMucTieu.value = st.mucTieu; oMucTieu.focus(); }
    }
  });
  oMucTieu.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); chayMoi(); }
  });
  oTraLoi.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && e.keyCode !== 229) { e.preventDefault(); guiTraLoi(); }
  });
  if (nutAgent) nutAgent.onclick = batTat;

  // ---------------------------------------------------------------- dùng từ chat (tool ảo giao_agent, mục 12.3)
  /**
   * Chạy một run với mục tiêu từ chat, chờ đến khi kết thúc (hộp duyệt vẫn hiện như thường).
   * Trả về { ok, ly_do, tom_tat, loi, files: [{p, url, run_id}], run_id }.
   */
  async function giaoViec(mucTieu, tuyChon = {}) {
    mucTieu = String(mucTieu || '').trim();
    if (!mucTieu) return { ok: false, ly_do: 'loi', loi: 'Thiếu mục tiêu (muc_tieu).', files: [] };
    mo();
    let id;
    try { id = await batDauRun(mucTieu); }
    catch (e) { return { ok: false, ly_do: 'loi', loi: e.message, files: [] }; }
    xemRun(id);
    const st = layRun(id);
    return new Promise((resolve) => {
      let daXong = false;
      const xong = (kq) => { if (!daXong) { daXong = true; resolve(Object.assign({ run_id: id }, kq)); } };
      st.cho.push(xong);
      if (st.xong) ketThucRun(st);
      const sig = tuyChon.signal;
      if (sig) {
        const huy = () => {
          dungRun(id);
          xong({ ok: false, ly_do: 'dung', huy: true, tom_tat: '', files: [] });
        };
        if (sig.aborted) huy(); else sig.addEventListener('abort', huy, { once: true });
      }
    });
  }

  // ---------------------------------------------------------------- khởi động: nối lại run đang chạy
  async function khoiDongAgent() {
    veLaiDongTG();
    if (!(await taiLichSu())) return;
    const dang = dsRun.find((r) => DANG_HOAT_DONG.has(r.trang_thai));
    if (!dang) return;
    const st = layRun(dang.run_id);
    st.mucTieu = dang.muc_tieu || '';
    st.model = dang.model || '';
    st.trangThai = dang.trang_thai;
    mo();
    xemRun(dang.run_id);   // long-poll từ tu=0 -> vẽ lại toàn bộ dòng thời gian
    thongBao('🤖 Agent đang chạy dở — đã nối lại');
  }

  window.Agent = { mo, dong, batTat, giaoViec, dungRun, xemRun, moFile, chonTab, dangChay: () => !!runHoatDong() };
  khoiDongAgent();
})();
