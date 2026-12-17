// Test node cho LocChat trong agent.js (DESIGN_AGENT.md mục 14 — T10).
// Chạy:  node --test tests/test_loc_chat.js      (trong thư mục Ollama_Qwen; python test_loc_suy_nghi cũng gọi file này)
'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const L = require(path.join(__dirname, '..', 'agent.js'));

// ------------------------------------------------------------------ 14.1 lọc suy nghĩ
test('</think> mồ côi: phần trước là suy nghĩ (qwen3:4b Thinking-2507 với think:false)', () => {
  const t = L.tachSuyNghiChat('Okay, the user greeted me with "Chào bạn".\n</think>\n\nChào bạn! 😊');
  assert.equal(t.suyNghi, 'Okay, the user greeted me with "Chào bạn".');
  assert.equal(t.traLoi, 'Chào bạn! 😊');
  assert.equal(t.dangNghi, false);
  assert.equal(L.coNghiMoCoi('abc</think>x'), true);
  assert.equal(L.coNghiMoCoi('<think>a</think>x'), false);
  assert.equal(L.coNghiMoCoi('Dùng thẻ `</think>` để đóng'), false);
});

test('khối <think> đầy đủ, nhiều khối, chưa đóng', () => {
  assert.deepEqual(L.tachSuyNghiChat('<think>a</think>\n<think>b</think>Xin chào'),
    { suyNghi: 'a\n\nb', traLoi: 'Xin chào', dangNghi: false });
  assert.deepEqual(L.tachSuyNghiChat('  <think>đang nghĩ'), { suyNghi: 'đang nghĩ', traLoi: '', dangNghi: true });
  assert.deepEqual(L.tachSuyNghiChat('<think></think>\n\nXin chào'), { suyNghi: '', traLoi: 'Xin chào', dangNghi: false });
});

test('nội dung thường không bị đụng', () => {
  for (const s of ['Xin chào', '', 'Câu trả lời có <think> ở giữa', 'Thẻ `</think>` dùng để đóng', 'Okay, đây là câu trả lời']) {
    assert.deepEqual(L.tachSuyNghiChat(s), { suyNghi: '', traLoi: s, dangNghi: false });
  }
  assert.deepEqual(L.tachSuyNghiChat(null), { suyNghi: '', traLoi: '', dangNghi: false });
});

test('đoán mẫu suy nghĩ: chỉ khi bật doanMau, mở đầu đúng mẫu VÀ người dùng viết tiếng Việt', () => {
  const s = 'Okay, the user wants a leave request.';
  const viet = { doanMau: true, cauHoi: 'Viết đơn xin nghỉ phép ra Word' };
  assert.deepEqual(L.tachSuyNghiChat(s, viet), { suyNghi: s, traLoi: '', dangNghi: true });
  for (const dau of ['Alright, ', 'Let me ', 'First, ', 'Hmm, ', 'Hmm. ', 'Okay. ']) {
    assert.equal(L.tachSuyNghiChat(dau + 'x', viet).traLoi, '', dau);
  }
  // không bật / người dùng viết tiếng Anh hoặc không dấu / không đúng mẫu -> giữ nguyên
  assert.equal(L.tachSuyNghiChat(s, { cauHoi: viet.cauHoi }).traLoi, s);
  assert.equal(L.tachSuyNghiChat(s, { doanMau: true, cauHoi: 'Write a leave request' }).traLoi, s);
  assert.equal(L.tachSuyNghiChat(s, { doanMau: true, cauHoi: 'viet don xin nghi' }).traLoi, s);
  assert.equal(L.tachSuyNghiChat('Okayyy the user', viet).traLoi, 'Okayyy the user');
  assert.equal(L.tachSuyNghiChat('Chào bạn! Okay, ...', viet).traLoi, 'Chào bạn! Okay, ...');
  // khi </think> tới thì tách đúng chỗ, phần trả lời hiện ra
  assert.deepEqual(L.tachSuyNghiChat(s + '\n</think>\n\nĐây là đơn.', viet),
    { suyNghi: s, traLoi: 'Đây là đơn.', dangNghi: false });
});

test('laModelLuonNghi', () => {
  const nghi = { thinking: true, tools: true, details: { family: 'qwen3', parameter_size: '4.0B' } };
  assert.equal(L.laModelLuonNghi('qwen3:4b', nghi, { family: 'qwen3', context_length: 262144 }), true);
  assert.equal(L.laModelLuonNghi('qwen3:8b', nghi, { family: 'qwen3', context_length: 40960 }), false);
  assert.equal(L.laModelLuonNghi('qwen3:8b', nghi, undefined), false);
  assert.equal(L.laModelLuonNghi('qwen3:4b-thinking-2507-q4_K_M', nghi, undefined), true);
  assert.equal(L.laModelLuonNghi('qwen3:8b', Object.assign({ luonNghi: true }, nghi)), true);
  assert.equal(L.laModelLuonNghi('qwen2.5:3b', { thinking: false, details: { family: 'qwen2' } }, { context_length: 262144 }), false);
  assert.equal(L.laModelLuonNghi('x', null), false);
});

test('canThemNoThink / themNoThink', () => {
  const info = { thinking: true, details: { family: 'qwen3' } };
  assert.equal(L.canThemNoThink('qwen3:8b', info, false, false), true);
  assert.equal(L.canThemNoThink('qwen3:8b', info, true, false), false);       // đang bật suy nghĩ
  assert.equal(L.canThemNoThink('qwen3:4b', info, false, true), false);       // loại luôn suy nghĩ: /no_think vô ích
  assert.equal(L.canThemNoThink('qwen3:8b', info, undefined, false), false);
  assert.equal(L.canThemNoThink('qwen2.5:3b', { thinking: false }, false, false), false);
  assert.equal(L.canThemNoThink('deepseek-r1:7b', { thinking: true, details: { family: 'qwen2' } }, false, false), false);
  const lichSu = [{ role: 'user', content: 'Câu 1' }, { role: 'assistant', content: 'Đáp' }, { role: 'user', content: 'Chào bạn' }];
  const gui = lichSu.map((x) => Object.assign({}, x));
  gui.push({ role: 'tool', content: 'kq' });
  L.themNoThink(gui);
  assert.equal(gui[2].content, 'Chào bạn /no_think');
  assert.equal(gui[0].content, 'Câu 1');
  assert.equal(lichSu[2].content, 'Chào bạn');      // lịch sử không đổi
  L.themNoThink(gui);
  assert.equal(gui[2].content, 'Chào bạn /no_think'); // không thêm hai lần
  assert.deepEqual(L.themNoThink([]), []);
});

// ------------------------------------------------------------------ 14.2 tự tạo file
const DON = '# ĐƠN XIN NGHỈ PHÉP\n\nKính gửi: Ban Giám đốc\n\n- Họ tên: Nguyễn Văn A\n- Thời gian: 2 ngày\n\nXin chân thành cảm ơn!';
const TOOLS = new Set(['markdown_sang_docx', 'markdown_sang_xlsx', 'markdown_sang_pdf', 'giao_agent']);

test('coDauHieuMarkdown / nhacToiFile / chonToolMarkdown', () => {
  assert.equal(L.coDauHieuMarkdown(DON), true);
  assert.equal(L.coDauHieuMarkdown('| a | b |\n|---|---|\n| 1 | 2 |'), true);
  assert.equal(L.coDauHieuMarkdown('# Tiêu đề\nmột dòng'), false);           // < 3 dòng
  assert.equal(L.coDauHieuMarkdown('Dòng 1\nDòng 2\nDòng 3'), false);        // không có dấu hiệu
  assert.equal(L.coDauHieuMarkdown('#hashtag\nb\nc'), false);
  for (const c of ['Viết đơn xin nghỉ phép ra Word', 'xuất file docx', 'bảng lương ra Excel', 'làm bảng tính lương',
    'xuất PDF báo cáo', 'tạo file đơn xin việc', 'Lưu thành file giúp mình', 'tạo một file mới']) {
    assert.equal(L.nhacToiFile(c), true, c);
  }
  for (const c of ['Chào bạn', 'Giải thích vòng lặp for', 'tra file nào cũng được', 'profile của tôi', '']) {
    assert.equal(L.nhacToiFile(c), false, c);
  }
  assert.equal(L.chonToolMarkdown('bảng lương ra Excel'), 'markdown_sang_xlsx');
  assert.equal(L.chonToolMarkdown('xuất file .xlsx'), 'markdown_sang_xlsx');
  assert.equal(L.chonToolMarkdown('làm bảng tính'), 'markdown_sang_xlsx');
  assert.equal(L.chonToolMarkdown('xuất PDF'), 'markdown_sang_pdf');
  assert.equal(L.chonToolMarkdown('ra file Word'), 'markdown_sang_docx');
  assert.equal(L.chonToolMarkdown('tạo file'), 'markdown_sang_docx');
});

test('catPhanMarkdown bỏ câu dẫn / câu kết', () => {
  assert.equal(L.catPhanMarkdown('Dưới đây là đơn xin nghỉ phép của bạn:\n\n' + DON + '\n\nBạn có thể chỉnh sửa thông tin cho phù hợp.'), DON);
  assert.equal(L.catPhanMarkdown('Vâng, đây là mẫu đơn:\n' + DON), DON);
  assert.equal(L.catPhanMarkdown(DON + '\n\n---\n\nHy vọng mẫu này hữu ích! 😊'), DON);
  assert.equal(L.catPhanMarkdown(DON), DON);                                  // không có gì để bỏ
  // dòng đầu là một phần văn bản (không phải câu dẫn) -> giữ
  const thu = 'Kính gửi: Ban Giám đốc\n\n## Nội dung\n\n- Ý 1\n- Ý 2';
  assert.equal(L.catPhanMarkdown(thu), thu);
  // khối ```markdown kèm lời dẫn ngoài
  assert.equal(L.catPhanMarkdown('Mẫu đơn:\n\n```markdown\n' + DON + '\n```\n\nChúc bạn thành công!'), DON);
  assert.equal(L.catPhanMarkdown('a\r\nb'), 'a\nb');
});

test('nenTuTaoFile: đủ điều kiện', () => {
  const md = 'Dưới đây là đơn:\n\n' + DON;
  assert.deepEqual(L.nenTuTaoFile({ noiDung: md, cauHoi: 'Viết đơn xin nghỉ phép 2 ngày, xuất ra file Word', tenCongCu: TOOLS }),
    { ten: 'markdown_sang_docx', thamSo: { markdown: DON } });
  const bang = '## Bảng lương\n\n| Tên | Lương |\n|---|---|\n| An | 8.000.000 |';
  assert.deepEqual(L.nenTuTaoFile({ noiDung: bang, cauHoi: 'bảng lương mẫu 3 người ra Excel', tenCongCu: [...TOOLS], cheDoGon: 'auto' }),
    { ten: 'markdown_sang_xlsx', thamSo: { markdown: bang } });
  assert.equal(L.nenTuTaoFile({ noiDung: DON, cauHoi: 'xuất pdf', tenCongCu: TOOLS }).ten, 'markdown_sang_pdf');
});

test('nenTuTaoFile: không làm khi không đủ điều kiện', () => {
  const q = 'Viết đơn ra Word';
  assert.equal(L.nenTuTaoFile({ noiDung: DON, cauHoi: q, tenCongCu: TOOLS, cheDoGon: 'tat' }), null);   // tắt bằng cài đặt
  assert.equal(L.nenTuTaoFile({ noiDung: DON, cauHoi: q, tenCongCu: TOOLS, daCoToolCall: true }), null);
  assert.equal(L.nenTuTaoFile({ noiDung: DON, cauHoi: q, tenCongCu: TOOLS, daCoFile: true }), null);
  assert.equal(L.nenTuTaoFile({ noiDung: DON, cauHoi: 'Viết đơn xin nghỉ phép', tenCongCu: TOOLS }), null); // không nhắc file
  assert.equal(L.nenTuTaoFile({ noiDung: 'Đã tạo file don.docx.', cauHoi: q, tenCongCu: TOOLS }), null);    // không phải markdown
  assert.equal(L.nenTuTaoFile({ noiDung: DON, cauHoi: q, tenCongCu: new Set(['giao_agent']) }), null);     // tool không bật
  assert.equal(L.nenTuTaoFile({ noiDung: DON, cauHoi: q }), null);
  assert.equal(L.nenTuTaoFile({ noiDung: DON, cauHoi: 'ra Excel', tenCongCu: new Set(['markdown_sang_docx']) }), null);
  assert.equal(L.nenTuTaoFile(), null);
});
