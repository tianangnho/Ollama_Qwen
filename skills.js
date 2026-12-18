/*
 * skills.js - Skill dạng SKILL.md (chuẩn Agent Skills, giống Claude) cho chat của Qwen Offline.
 *
 * Hai cách dùng skill:
 *   1. Gõ "/tên-skill ..." ở đầu câu hỏi: nạp ngay hướng dẫn của skill vào system prompt (model nào cũng dùng được).
 *   2. AI tự chọn: mỗi lần hỏi chỉ gửi TÊN + MÔ TẢ các skill; model gọi công cụ doc_skill(ten) khi thấy khớp
 *      (cần model gọi được công cụ).
 * Skill đã nạp được nhớ trong cuộc trò chuyện (hoiThoai.skills), các lượt sau gửi kèm nội dung luôn.
 *
 * Dùng chung với index.html (nạp sau script chính): $, api, toast, esc, caiDat, luuCaiDat, hoiThoai, luuHoiThoai.
 * index.html gọi: Skill.chuanBi(info), Skill.laCongCu(ten), Skill.chay(ten, ts), Skill.xuLyLenh(chu).
 */
(function () {
  'use strict';

  const MO_TA_TOI_DA = 300;      // mỗi mô tả trong danh sách gửi model
  const NOI_DUNG_TOI_DA = 60000; // ký tự hướng dẫn của mỗi skill nạp vào prompt

  let ds = [], thuMuc = [], luc = 0;
  const boNho = new Map();       // ten -> {noi_dung, files}

  async function layDs(lamMoi) {
    if (!lamMoi && Date.now() - luc < 15000) return ds;
    try {
      const d = await api('skills');
      ds = d.skills || []; thuMuc = d.thu_muc || [];
    } catch (e) { ds = []; }
    luc = Date.now();
    if (lamMoi) boNho.clear();
    return ds;
  }
  function dsDangBat() {
    const tat = new Set(caiDat.skill_tat || []);
    return ds.filter((s) => !tat.has(s.ten));
  }
  async function docNoiDung(ten) {
    if (!boNho.has(ten)) boNho.set(ten, await api('skills/doc', { body: { ten } }));
    return boNho.get(ten);
  }
  function skillHoiThoai() {
    return (typeof hoiThoai !== 'undefined' && hoiThoai && Array.isArray(hoiThoai.skills)) ? hoiThoai.skills : [];
  }
  function ghiNhoSkill(ten) {
    if (typeof hoiThoai === 'undefined' || !hoiThoai) return;
    hoiThoai.skills = skillHoiThoai().filter((x) => x !== ten).concat(ten);
    veChip();
  }
  function boSkill(ten) {
    if (typeof hoiThoai === 'undefined' || !hoiThoai) return;
    hoiThoai.skills = skillHoiThoai().filter((x) => x !== ten);
    if (hoiThoai.messages && hoiThoai.messages.length) luuHoiThoai();
    veChip();
  }
  function catMoTa(s) { return s.length > MO_TA_TOI_DA ? s.slice(0, MO_TA_TOI_DA).trimEnd() + '…' : s; }
  function khoiNoiDung(d) {
    let s = d.noi_dung || '';
    if (s.length > NOI_DUNG_TOI_DA) s = s.slice(0, NOI_DUNG_TOI_DA) + '\n…(đã cắt bớt)';
    const kem = (d.files || []).length ? `\n\nFile kèm trong skill (đọc bằng công cụ doc_file_skill nếu cần): ${d.files.join(', ')}` : '';
    return s + kem;
  }

  /** "/ten-skill phần còn lại" -> {ten, conLai}; không phải lệnh skill thì null. */
  function tachLenh(chu) {
    const m = /^\/([\w.-]+)(?:\s+|$)/.exec(chu || '');
    if (!m) return null;
    const s = ds.find((x) => x.ten === m[1]);
    return s ? { ten: s.ten, conLai: chu.slice(m[0].length) } : null;
  }
  /** Gọi trước khi gửi câu hỏi: câu bắt đầu bằng /tên-skill thì ghi nhớ skill cho cuộc trò chuyện. */
  async function xuLyLenh(chu) {
    if (!/^\//.test(chu || '')) return null;
    await layDs();
    const l = tachLenh(chu);
    if (l) ghiNhoSkill(l.ten);
    return l;
  }

  /** Phần thêm vào system prompt + công cụ cho lượt hỏi này. info = thông tin model (info.tools). */
  async function chuanBi(info) {
    await layDs();
    let prompt = '';
    const dangDung = skillHoiThoai().filter((t) => ds.some((s) => s.ten === t));
    for (const ten of dangDung) {
      try {
        const d = await docNoiDung(ten);
        prompt += `\n\n# Skill đang dùng: ${ten}\nLàm theo hướng dẫn của skill này:\n\n${khoiNoiDung(d)}`;
      } catch (e) { /* skill đã bị xóa khỏi ổ đĩa */ }
    }
    const tools = [];
    const coThe = dsDangBat().filter((s) => !dangDung.includes(s.ten));
    if (caiDat.dung_skill !== false && info && info.tools && coThe.length) {
      prompt += '\n\n# Skill\nCó các skill (bộ hướng dẫn chuyên cho từng loại việc) dưới đây. Khi yêu cầu của người dùng ' +
        'khớp mô tả của một skill, hãy gọi công cụ doc_skill với tên skill đó TRƯỚC khi trả lời, rồi làm theo hướng dẫn ' +
        'trong skill. Không khớp skill nào thì trả lời bình thường, không gọi doc_skill.\n' +
        coThe.map((s) => `- ${s.ten}: ${catMoTa(s.mo_ta || '(không có mô tả)')}`).join('\n');
      tools.push({
        type: 'function',
        function: {
          name: 'doc_skill',
          description: 'Đọc toàn bộ hướng dẫn của một skill trong danh sách Skill của system prompt.',
          parameters: { type: 'object', properties: { ten: { type: 'string', enum: coThe.map((s) => s.ten), description: 'Tên skill' } }, required: ['ten'] },
        },
      });
    }
    if (info && info.tools && (dangDung.length || tools.length)) {
      tools.push({
        type: 'function',
        function: {
          name: 'doc_file_skill',
          description: 'Đọc một file kèm theo trong thư mục của skill (ví dụ references/mau.md).',
          parameters: { type: 'object', properties: {
            ten: { type: 'string', description: 'Tên skill' },
            duong_dan: { type: 'string', description: 'Đường dẫn tương đối trong thư mục skill' },
          }, required: ['ten', 'duong_dan'] },
        },
      });
    }
    return { prompt, tools };
  }

  function laCongCu(ten) { return ten === 'doc_skill' || ten === 'doc_file_skill'; }

  /** Chạy công cụ skill, trả {moTa, ketQua, loi} như các công cụ khác trong chat. */
  async function chay(ten, ts) {
    if (typeof ts === 'string') { try { ts = JSON.parse(ts); } catch (e) { ts = {}; } }
    ts = ts || {};
    const tenSkill = String(ts.ten || '').trim();
    try {
      if (ten === 'doc_skill') {
        const d = await docNoiDung(tenSkill);
        ghiNhoSkill(tenSkill);
        return { moTa: `🧩 Đọc skill: ${tenSkill}`, ketQua: khoiNoiDung(d) };
      }
      const d = await api('skills/file', { body: { ten: tenSkill, duong_dan: String(ts.duong_dan || '') } });
      return { moTa: `🧩 Đọc file skill: ${tenSkill}/${ts.duong_dan}`, ketQua: d.noi_dung || '' };
    } catch (e) {
      return { moTa: `🧩 Không đọc được skill "${tenSkill}": ${e.message}`, ketQua: 'Lỗi: ' + e.message, loi: true };
    }
  }

  // ---------------------------------------------------------------- giao diện
  /** Dòng chip "🧩 skill đang dùng" ngay trên ô nhập. */
  function veChip() {
    const hop = $('#skillDangDung');
    if (!hop) return;
    const dsTen = skillHoiThoai();
    hop.hidden = !dsTen.length;
    hop.innerHTML = '';
    for (const ten of dsTen) {
      const c = document.createElement('span');
      c.className = 'chip-skill';
      c.title = 'Skill đang dùng trong cuộc trò chuyện này';
      c.textContent = '🧩 ' + ten + ' ';
      const x = document.createElement('button');
      x.type = 'button'; x.textContent = '✕'; x.title = 'Thôi dùng skill này';
      x.onclick = () => boSkill(ten);
      c.appendChild(x);
      hop.appendChild(c);
    }
  }

  function taoHop() {
    const hop = document.createElement('dialog');
    hop.id = 'hopSkill';
    hop.innerHTML = `
      <form method="dialog" class="hop">
        <div class="hop-dau"><h2>🧩 Skill</h2><button class="nut-x" value="dong" title="Đóng">✕</button></div>
        <div class="hop-than">
          <section>
            <label><input type="checkbox" id="skDungTuDong"> Cho AI tự chọn skill phù hợp
              <small class="giai-thich">(cần model gọi được công cụ: qwen3, qwen2.5, GLM, Gemma 4... Model khác thì gõ <code>/tên-skill</code> ở đầu câu hỏi)</small></label>
            <div class="hang">
              <button type="button" class="nut nho" id="skMoThuMuc">📂 Mở thư mục skills</button>
              <button type="button" class="nut nho" id="skTaiLai">🔄 Tải lại</button>
            </div>
          </section>
          <section>
            <h3>Danh sách skill <small id="skSo"></small></h3>
            <div id="skDs"></div>
          </section>
          <section>
            <h3>Thư mục skill thêm <small>— cách nhau bằng dấu ;</small></h3>
            <input type="text" id="skThuMucThem" spellcheck="false" style="width:100%" placeholder="Ví dụ: %USERPROFILE%\\.claude\\skills">
            <small class="giai-thich">Dùng chung được skill của Claude. Khi chọn model ☁ online, nội dung skill được gửi lên Internet cùng câu hỏi.</small>
          </section>
          <section>
            <h3>Cách viết skill</h3>
            <small class="giai-thich">Tạo thư mục <code>skills/&lt;tên-skill&gt;/</code> chứa file <code>SKILL.md</code>:</small>
            <pre class="sk-mau">---
name: ten-skill
description: Skill làm gì và khi nào dùng (AI đọc dòng này để quyết định).
---
Hướng dẫn chi tiết cho AI: các bước, mẫu, lưu ý...</pre>
            <small class="giai-thich">File khác đặt cùng thư mục (ví dụ <code>references/mau.md</code>) thì AI đọc thêm khi cần. App không chạy script trong skill.</small>
          </section>
        </div>
      </form>`;
    document.body.appendChild(hop);

    const tuDong = hop.querySelector('#skDungTuDong');
    tuDong.onchange = () => luuCaiDat({ dung_skill: tuDong.checked });
    const them = hop.querySelector('#skThuMucThem');
    them.onchange = async () => { luuCaiDat({ skill_thu_muc_them: them.value.trim() }); setTimeout(() => veDs(true), 500); };
    them.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); them.blur(); } });
    hop.querySelector('#skMoThuMuc').onclick = () => api('skills/mo', { body: {} }).catch((e) => toast(e.message, 'loi'));
    hop.querySelector('#skTaiLai').onclick = () => veDs(true);
    hop.querySelector('#skDs').addEventListener('click', (e) => {
      const b = e.target.closest('button[data-dung]');
      if (!b) return;
      const nhap = $('#nhap');
      nhap.value = '/' + b.dataset.dung + ' ' + nhap.value.replace(/^\/[\w.-]+\s*/, '');
      hop.close();
      nhap.focus();
      nhap.dispatchEvent(new Event('input'));
    });
    hop.querySelector('#skDs').addEventListener('change', (e) => {
      const o = e.target.closest('input[data-bat]');
      if (!o) return;
      const tat = new Set(caiDat.skill_tat || []);
      if (o.checked) tat.delete(o.dataset.bat); else tat.add(o.dataset.bat);
      luuCaiDat({ skill_tat: [...tat] });
    });
    return hop;
  }

  async function veDs(lamMoi) {
    const hopDs = $('#skDs');
    hopDs.innerHTML = '<p class="ghi-chu-nho">Đang đọc...</p>';
    await layDs(lamMoi);
    const tat = new Set(caiDat.skill_tat || []);
    $('#skSo').textContent = `— ${ds.length} skill · tìm trong: ${thuMuc.join(' ; ')}`;
    if (!ds.length) {
      hopDs.innerHTML = '<p class="ghi-chu-nho">Chưa có skill nào. Bấm 📂 Mở thư mục skills rồi tạo thư mục con có file SKILL.md (xem cách viết bên dưới).</p>';
      return;
    }
    hopDs.innerHTML = '<table class="bang-model bang-online">' + ds.map((s) => `<tr>
      <td style="width:28px"><input type="checkbox" data-bat="${esc(s.ten)}" ${tat.has(s.ten) ? '' : 'checked'} title="Bật/tắt cho AI tự chọn"></td>
      <td title="${esc(s.thu_muc)}"><b>${esc(s.ten)}</b>${skillHoiThoai().includes(s.ten) ? '<span class="the-dang-dung">đang dùng</span>' : ''}
        <div class="mo">${esc(s.nguon === 'app' ? 'skills/ của app' : s.nguon)}</div></td>
      <td class="mo">${esc(catMoTa(s.mo_ta || '(không có mô tả)'))}</td>
      <td class="phai"><button type="button" class="nut nho" data-dung="${esc(s.ten)}" title="Chèn /${esc(s.ten)} vào ô nhập">Dùng</button></td></tr>`).join('') + '</table>';
  }

  let hop = null;
  async function moHop() {
    if (!hop) hop = taoHop();
    hop.querySelector('#skDungTuDong').checked = caiDat.dung_skill !== false;
    hop.querySelector('#skThuMucThem').value = caiDat.skill_thu_muc_them || '';
    hop.showModal();
    await veDs(true);
  }

  /** Gợi ý khi gõ "/" ở đầu ô nhập: bấm để chọn, Tab chọn gợi ý đầu tiên. */
  function ganGoiY() {
    const nhap = $('#nhap'), goiY = $('#skillGoiY');
    if (!nhap || !goiY) return;
    let dsGoiY = [];
    const an = () => { goiY.hidden = true; dsGoiY = []; };
    const chon = (ten) => {
      nhap.value = '/' + ten + ' ' + nhap.value.replace(/^\/[\w.-]*\s*/, '');
      an(); nhap.focus();
      nhap.dispatchEvent(new Event('input'));
    };
    nhap.addEventListener('input', async () => {
      const m = /^\/([\w.-]*)$/.exec(nhap.value);
      if (!m) { an(); return; }
      await layDs();
      const tu = m[1].toLowerCase();
      dsGoiY = ds.filter((s) => s.ten.toLowerCase().includes(tu)).slice(0, 8);
      if (!dsGoiY.length) { an(); return; }
      goiY.innerHTML = '';
      for (const s of dsGoiY) {
        const b = document.createElement('button');
        b.type = 'button';
        const t = document.createElement('b'); t.textContent = '/' + s.ten;
        const mo = document.createElement('span'); mo.textContent = catMoTa(s.mo_ta || '');
        b.append(t, mo);
        b.onmousedown = (e) => { e.preventDefault(); chon(s.ten); };
        goiY.appendChild(b);
      }
      goiY.hidden = false;
    });
    nhap.addEventListener('keydown', (e) => {
      if (goiY.hidden) return;
      if (e.key === 'Tab' && dsGoiY.length) { e.preventDefault(); chon(dsGoiY[0].ten); }
      if (e.key === 'Escape') { e.stopPropagation(); an(); }
    });
    nhap.addEventListener('blur', () => setTimeout(an, 150));
  }

  const nut = $('#btnSkill');
  if (nut) nut.onclick = moHop;
  ganGoiY();
  window.Skill = { chuanBi, laCongCu, chay, xuLyLenh, veChip, layDs, mo: moHop };
})();
