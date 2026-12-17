/*
 * markdown.js - Chuyển Markdown (câu trả lời của AI) sang HTML an toàn, kèm tô màu code đơn giản.
 * Không phụ thuộc DOM, không cần Internet. Chạy được trong trình duyệt lẫn Node (để kiểm thử).
 *
 * Hỗ trợ: tiêu đề, đoạn văn, **đậm**, *nghiêng*, ~~gạch~~, `code`, khối ```code``` (kể cả khi đang
 * stream chưa đóng), danh sách lồng nhau, trích dẫn >, bảng |a|b|, đường kẻ ---, link http(s).
 * Mọi chữ đều được escape trước nên AI không thể chèn HTML/JS vào giao diện.
 */
(function (goc) {
  'use strict';

  function esc(s) {
    return String(s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;')
      .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  }

  // ---------------------------------------------------------------- inline
  function inline(s) {
    const codes = [];
    s = s.replace(/`([^`\n]+)`/g, (_, c) => { codes.push(c); return '\u0000' + (codes.length - 1) + '\u0000'; });
    s = esc(s);
    s = s
      .replace(/\*\*(?=\S)([^*]*?\S)\*\*/g, '<strong>$1</strong>')
      .replace(/__(?=\S)([^_]*?\S)__/g, '<strong>$1</strong>')
      .replace(/(^|[^*\w])\*(?=\S)([^*\n]*?\S)\*(?![*\w])/g, '$1<em>$2</em>')
      .replace(/~~(?=\S)(.+?)~~/g, '<del>$1</del>')
      .replace(/\[([^\]\n]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>')
      .replace(/(^|[\s(])(https?:\/\/[^\s<)]+[^\s<).,;:!?'"])/g, '$1<a href="$2" target="_blank" rel="noopener noreferrer">$2</a>');
    return s.replace(/\u0000(\d+)\u0000/g, (_, i) => '<code>' + esc(codes[+i]) + '</code>');
  }

  // ---------------------------------------------------------------- tô màu code
  const TU_KHOA = new Set((
    'if else elif for while do switch case break continue return function def class struct enum union ' +
    'typedef const let var static public private protected void int char float double long short unsigned ' +
    'signed bool boolean true false True False None null nullptr NULL undefined new delete try catch except ' +
    'finally throw throws raise import from export default as with in is not and or lambda yield async await ' +
    'this self extern volatile register sizeof goto namespace using template typename virtual override ' +
    'interface implements extends package fn mut pub impl match use mod mod pass global nonlocal assert ' +
    'inline auto uint8_t uint16_t uint32_t uint64_t int8_t int16_t int32_t int64_t size_t string String ' +
    'SELECT FROM WHERE INSERT INTO UPDATE DELETE CREATE TABLE JOIN LEFT RIGHT ON GROUP BY ORDER AND OR NOT ' +
    'select from where insert into update create table join group order by values set param foreach end'
  ).split(' '));

  const NGON_NGU_HASH = new Set(['python', 'py', 'bash', 'sh', 'shell', 'zsh', 'powershell', 'ps1', 'ps', 'pwsh',
    'yaml', 'yml', 'ruby', 'rb', 'r', 'toml', 'ini', 'conf', 'dockerfile', 'makefile', 'make', 'cmake', 'perl', 'pl']);
  const NGON_NGU_GACH = new Set(['sql', 'lua', 'haskell', 'hs']);
  const KHONG_TO_MAU = new Set(['', 'text', 'txt', 'plain', 'plaintext', 'markdown', 'md', 'log', 'output', 'console', 'csv']);
  const bo_nho_regex = {};

  function regexChoNgonNgu(ho) {
    if (bo_nho_regex[ho]) return bo_nho_regex[ho];
    let chu_thich;
    if (ho === 'hash') chu_thich = '#[^\\n]*';
    else if (ho === 'gach') chu_thich = '--[^\\n]*|\\/\\*[\\s\\S]*?\\*\\/';
    else chu_thich = '\\/\\*[\\s\\S]*?\\*\\/|\\/\\/[^\\n]*';
    // nhóm 2: chỉ thị tiền xử lý C (#include...). Ngôn ngữ khác dùng nhóm không bao giờ khớp.
    const tien_xu_ly = ho === 'c' ? '|(^[ \\t]*#[^\\n]*)' : '|([^\\s\\S])';
    const re = new RegExp(
      '(' + chu_thich + ')' + tien_xu_ly +
      '|("(?:\\\\.|[^"\\\\\\n])*"|\'(?:\\\\.|[^\'\\\\\\n])*\'|`(?:\\\\.|[^`\\\\])*`)' +
      '|(\\b0[xX][0-9a-fA-F]+\\b|\\b\\d[\\d_]*(?:\\.\\d+)?(?:[eE][+-]?\\d+)?[fFlLuU]*\\b)' +
      '|([A-Za-z_][\\w]*)', 'gm');
    bo_nho_regex[ho] = re;
    return re;
  }

  function toMauCode(code, lang) {
    lang = (lang || '').toLowerCase();
    if (KHONG_TO_MAU.has(lang) || code.length > 60000) return esc(code);
    const ho = NGON_NGU_HASH.has(lang) ? 'hash' : NGON_NGU_GACH.has(lang) ? 'gach' : 'c';
    const re = regexChoNgonNgu(ho);
    re.lastIndex = 0;
    let kq = '', cuoi = 0, m;
    while ((m = re.exec(code)) !== null) {
      if (m[0] === '') { re.lastIndex++; continue; }
      kq += esc(code.slice(cuoi, m.index));
      let lop = '';
      if (m[1]) lop = 'tk-cm';
      else if (m[2]) lop = 'tk-pp';
      else if (m[3]) lop = 'tk-str';
      else if (m[4]) lop = 'tk-num';
      else if (m[5] && TU_KHOA.has(m[5])) lop = 'tk-kw';
      else if (m[5] && code[re.lastIndex] === '(') lop = 'tk-fn';
      kq += lop ? '<span class="' + lop + '">' + esc(m[0]) + '</span>' : esc(m[0]);
      cuoi = re.lastIndex;
    }
    return kq + esc(code.slice(cuoi));
  }

  function khoiCode(code, info) {
    // info có thể là "python" hoặc "python:src/main.py" (kèm đường dẫn file)
    const vt = (info || '').indexOf(':');
    const lang = vt > 0 ? info.slice(0, vt) : (info || '');
    return '<div class="code" data-info="' + esc(info || '') + '"><div class="code-head"><span>' + esc(info || 'code') +
      '</span><button type="button" class="copy-code" title="Sao chép code">📋 Sao chép</button></div>' +
      '<pre><code>' + toMauCode(code, lang) + '</code></pre></div>';
  }

  // ---------------------------------------------------------------- khối
  const RE_FENCE = /^\s*(`{3,}|~{3,})\s*([^\s`]*)/;
  const RE_LIST = /^(\s*)([-*+]|\d{1,9}[.)])(\s+)(.*)$/;
  const thutLe = (l) => { const m = l.match(/^[ \t]*/)[0]; return m.replace(/\t/g, '    ').length; };
  const rong = (l) => /^\s*$/.test(l);
  const laDongNgan = (l) => /^[\s|:-]+$/.test(l) && l.includes('-') && l.includes('|');

  function tachO(dong) {
    let s = dong.trim();
    if (s.startsWith('|')) s = s.slice(1);
    if (s.endsWith('|') && !s.endsWith('\\|')) s = s.slice(0, -1);
    return s.split(/(?<!\\)\|/).map((c) => c.trim().replace(/\\\|/g, '|'));
  }

  function boThut(dong, so) {
    let i = 0, da_bo = 0;
    while (i < dong.length && da_bo < so && (dong[i] === ' ' || dong[i] === '\t')) {
      da_bo += dong[i] === '\t' ? 4 : 1; i++;
    }
    return dong.slice(i);
  }

  function docDanhSach(dongs, i) {
    const dau = dongs[i].match(RE_LIST);
    const goc_thut = thutLe(dau[1]);
    const co_so = /\d/.test(dau[2]);
    const so_dau = co_so ? parseInt(dau[2], 10) : 1;
    const muc = [];
    let hien_tai = null, thut_noi_dung = 0, trong_fence = false;

    while (i < dongs.length) {
      const l = dongs[i];
      if (trong_fence) {
        hien_tai.push(boThut(l, thut_noi_dung));
        if (RE_FENCE.test(l)) trong_fence = false;
        i++; continue;
      }
      if (rong(l)) {
        let j = i + 1;
        while (j < dongs.length && rong(dongs[j])) j++;
        if (j < dongs.length) {
          const tiep = dongs[j], m2 = tiep.match(RE_LIST);
          const cung_cap = m2 && thutLe(m2[1]) <= goc_thut + 1 && thutLe(m2[1]) >= goc_thut && /\d/.test(m2[2]) === co_so;
          if (cung_cap || thutLe(tiep) >= goc_thut + 2) { hien_tai.push(''); i++; continue; }
        }
        break;
      }
      const m = l.match(RE_LIST);
      const thut = thutLe(l);
      if (m && thut >= goc_thut && thut <= goc_thut + 1) {
        if (/\d/.test(m[2]) !== co_so) break;
        hien_tai = [m[4]];
        muc.push(hien_tai);
        thut_noi_dung = thut + m[2].length + Math.min(m[3].length, 4);
        if (RE_FENCE.test(m[4])) trong_fence = true;
        i++; continue;
      }
      if (thut >= goc_thut + 2 && hien_tai) {
        const dong_moi = boThut(l, Math.min(thut, thut_noi_dung));
        hien_tai.push(dong_moi);
        if (RE_FENCE.test(dong_moi)) trong_fence = true;
        i++; continue;
      }
      break;
    }
    const the = co_so ? 'ol' : 'ul';
    const bat_dau = co_so && so_dau !== 1 ? ' start="' + so_dau + '"' : '';
    const html = '<' + the + bat_dau + '>' + muc.map((m) => '<li>' + render(m.join('\n')) + '</li>').join('') + '</' + the + '>';
    return { html, i };
  }

  function render(nguon) {
    const dongs = String(nguon || '').replace(/\r\n?/g, '\n').split('\n');
    let html = '', doan = [], i = 0, m;
    const xongDoan = () => {
      if (doan.length) { html += '<p>' + doan.map(inline).join('<br>') + '</p>'; doan = []; }
    };

    while (i < dongs.length) {
      const l = dongs[i];

      if ((m = l.match(RE_FENCE))) {
        xongDoan();
        const rao = m[1], lang = m[2];
        const thut = thutLe(l);
        const buf = [];
        i++;
        while (i < dongs.length && !(dongs[i].trim().startsWith(rao[0].repeat(rao.length)) && dongs[i].trim().replace(/[`~]/g, '') === '')) {
          buf.push(boThut(dongs[i], thut)); i++;
        }
        i++;
        html += khoiCode(buf.join('\n'), lang);
        continue;
      }
      if (rong(l)) { xongDoan(); i++; continue; }
      if ((m = l.match(/^\s{0,3}(#{1,6})\s+(.*?)(?:\s+#+)?\s*$/))) {
        xongDoan();
        const n = m[1].length;
        html += '<h' + n + '>' + inline(m[2]) + '</h' + n + '>';
        i++; continue;
      }
      if (/^\s{0,3}([-*_])(\s*\1){2,}\s*$/.test(l)) { xongDoan(); html += '<hr>'; i++; continue; }
      if (/^\s{0,3}>/.test(l)) {
        xongDoan();
        const buf = [];
        while (i < dongs.length && /^\s{0,3}>/.test(dongs[i])) { buf.push(dongs[i].replace(/^\s{0,3}>\s?/, '')); i++; }
        html += '<blockquote>' + render(buf.join('\n')) + '</blockquote>';
        continue;
      }
      if (l.includes('|') && i + 1 < dongs.length && laDongNgan(dongs[i + 1])) {
        xongDoan();
        const dau = tachO(l);
        const can = tachO(dongs[i + 1]).map((c) => (c.startsWith(':') && c.endsWith(':') ? 'center' : c.endsWith(':') ? 'right' : ''));
        i += 2;
        const hang = [];
        while (i < dongs.length && dongs[i].includes('|') && !rong(dongs[i])) { hang.push(tachO(dongs[i])); i++; }
        const o = (the, c, k) => '<' + the + (can[k] ? ' style="text-align:' + can[k] + '"' : '') + '>' + inline(c || '') + '</' + the + '>';
        html += '<div class="bang"><table><thead><tr>' + dau.map((c, k) => o('th', c, k)).join('') + '</tr></thead><tbody>' +
          hang.map((h) => '<tr>' + dau.map((_, k) => o('td', h[k], k)).join('') + '</tr>').join('') + '</tbody></table></div>';
        continue;
      }
      if (RE_LIST.test(l) && thutLe(l) <= 3) {
        xongDoan();
        const kq = docDanhSach(dongs, i);
        html += kq.html; i = kq.i;
        continue;
      }
      doan.push(l.trim());
      i++;
    }
    xongDoan();
    return html;
  }

  /** Tách phần <think>...</think> (model cũ trả suy nghĩ lẫn trong nội dung). */
  function tachSuyNghi(noi_dung) {
    const s = noi_dung || '';
    const m = s.match(/^\s*<think>([\s\S]*?)(<\/think>|$)([\s\S]*)$/);
    if (!m) return { suyNghi: '', traLoi: s };
    return { suyNghi: m[1].trim(), traLoi: m[3].replace(/^\s+/, ''), dangNghi: !m[2] };
  }

  const API = { render, inline, esc, toMauCode, tachSuyNghi };
  if (typeof module !== 'undefined' && module.exports) module.exports = API;
  else goc.Markdown = API;
})(typeof window !== 'undefined' ? window : globalThis);
