/*
 * chat_online.js - Hộp 🌐 Chat online của Qwen Offline.
 *
 * Mở trang chat miễn phí của các hãng (ChatGPT, Gemini, Claude...) trong tab trình duyệt.
 * Các trang này chặn nhúng iframe (X-Frame-Options / CSP), nên không hiện được ngay trong app.
 * Nếu ô nhập đang có câu hỏi: chép vào clipboard để dán (Ctrl+V); trang nào nhận tham số URL
 * (trường `q`) thì điền sẵn luôn.
 *
 * Dùng chung với index.html (nạp sau script chính): $, toast.
 */
(function () {
  'use strict';

  /*
   * ---- CẤU HÌNH: thêm / bớt / sửa trang chat ở đây ----
   *   ten   : tên hiện trên thẻ
   *   hang  : công ty
   *   url   : địa chỉ mở
   *   q     : tên tham số URL để điền sẵn câu hỏi (ví dụ 'q' -> url?q=...); null = chỉ chép clipboard
   *   mau   : màu ô chữ viết tắt
   *   ghiChu: một dòng lưu ý (đăng nhập, giới hạn, khu vực)
   */
  const DS_CHAT_ONLINE = [
    { ten: 'ChatGPT', hang: 'OpenAI', url: 'https://chatgpt.com/', q: 'q', mau: '#10a37f',
      ghiChu: 'Dùng được không cần đăng nhập; model mạnh có giới hạn lượt.' },
    { ten: 'Gemini', hang: 'Google', url: 'https://gemini.google.com/app', q: null, mau: '#4285f4',
      ghiChu: 'Cần tài khoản Google.' },
    { ten: 'Claude', hang: 'Anthropic', url: 'https://claude.ai/new', q: 'q', mau: '#d97757',
      ghiChu: 'Cần đăng nhập; gói miễn phí giới hạn lượt theo giờ.' },
    { ten: 'Grok', hang: 'xAI', url: 'https://grok.com/', q: 'q', mau: '#555555',
      ghiChu: 'Đăng nhập bằng tài khoản X, Google hoặc email.' },
    { ten: 'Qwen', hang: 'Alibaba', url: 'https://chat.qwen.ai/', q: null, mau: '#615ced',
      ghiChu: 'Cùng dòng model với Qwen offline, nhưng bản online lớn hơn.' },
    { ten: 'Copilot', hang: 'Microsoft', url: 'https://copilot.microsoft.com/', q: 'q', mau: '#0078d4',
      ghiChu: 'Đăng nhập tài khoản Microsoft để dùng lâu hơn.' },
    { ten: 'Kimi', hang: 'Moonshot', url: 'https://www.kimi.com/', q: null, mau: '#1a1a1a',
      ghiChu: 'Ngữ cảnh dài, đọc được file lớn.' },
    { ten: 'DeepSeek', hang: 'DeepSeek', url: 'https://chat.deepseek.com/', q: null, mau: '#4d6bfe',
      ghiChu: 'Có chế độ suy nghĩ sâu (DeepThink).' },
    { ten: 'Mistral Vibe', hang: 'Mistral', url: 'https://chat.mistral.ai/chat', q: 'q', mau: '#fa520f',
      ghiChu: 'Tên cũ là Le Chat.' },
  ];

  const KHOA_KEM = 'chatOnline.kemCauHoi';

  function docKem() {
    try { return localStorage.getItem(KHOA_KEM) !== '0'; } catch (e) { return true; }
  }
  function ghiKem(bat) {
    try { localStorage.setItem(KHOA_KEM, bat ? '1' : '0'); } catch (e) { /* bỏ qua */ }
  }

  function vietTat(ten) {
    const tu = ten.split(/\s+/);
    return (tu.length > 1 ? tu[0][0] + tu[1][0] : ten.slice(0, 2)).toUpperCase();
  }

  function taoUrl(muc, cauHoi) {
    if (!cauHoi || !muc.q) return muc.url;
    const u = new URL(muc.url);
    u.searchParams.set(muc.q, cauHoi);
    return u.toString();
  }

  async function chepClipboard(chu) {
    try { await navigator.clipboard.writeText(chu); return true; } catch (e) { /* thử cách cũ */ }
    try {
      const ta = document.createElement('textarea');
      ta.value = chu; document.body.appendChild(ta); ta.select();
      const ok = document.execCommand('copy'); ta.remove();
      return ok;
    } catch (e) { return false; }
  }

  async function moChat(muc) {
    const kem = $('#coKemCauHoi').checked;
    const cauHoi = kem ? $('#nhap').value.trim() : '';
    window.open(taoUrl(muc, cauHoi), '_blank', 'noopener');
    if (!cauHoi) return;
    const daChep = await chepClipboard(cauHoi);
    if (muc.q) toast(`🌐 Đã điền sẵn câu hỏi vào ${muc.ten}` + (daChep ? ' (và chép vào clipboard)' : ''));
    else if (daChep) toast(`📋 Đã chép câu hỏi — bấm Ctrl+V trong ${muc.ten} để dán`);
    else toast('Không chép được câu hỏi, hãy tự sao chép.', 'loi');
  }

  function taoHop() {
    const hop = document.createElement('dialog');
    hop.id = 'hopChatOnline';
    hop.innerHTML = `
      <form method="dialog" class="hop">
        <div class="hop-dau"><h2>🌐 Chat online miễn phí</h2><button class="nut-x" value="dong" title="Đóng">✕</button></div>
        <div class="hop-than">
          <div class="co-canh-bao">⚠️ Các trang này chạy trên máy chủ của hãng, câu hỏi sẽ <b>rời khỏi máy</b>.
            Không dán tài liệu nội bộ, mật khẩu hay dữ liệu cá nhân.</div>
          <label class="co-kem"><input type="checkbox" id="coKemCauHoi"> Gửi kèm câu hỏi đang gõ trong ô nhập
            <small class="giai-thich">(chép vào clipboard; trang có dấu ⚡ còn điền sẵn luôn)</small></label>
          <div id="coLuoi" class="co-luoi"></div>
        </div>
      </form>`;
    document.body.appendChild(hop);

    const kem = hop.querySelector('#coKemCauHoi');
    kem.checked = docKem();
    kem.onchange = () => ghiKem(kem.checked);

    const luoi = hop.querySelector('#coLuoi');
    for (const muc of DS_CHAT_ONLINE) {
      const the = document.createElement('button');
      the.type = 'button';
      the.className = 'co-the';
      the.title = muc.url;
      const logo = document.createElement('span');
      logo.className = 'co-logo';
      logo.style.background = muc.mau;
      logo.textContent = vietTat(muc.ten);
      const chu = document.createElement('span');
      chu.className = 'co-chu';
      const ten = document.createElement('b');
      ten.textContent = muc.ten + (muc.q ? ' ⚡' : '');
      const hang = document.createElement('small');
      hang.textContent = muc.hang;
      const ghi = document.createElement('small');
      ghi.className = 'co-ghi';
      ghi.textContent = muc.ghiChu || '';
      chu.append(ten, hang, ghi);
      the.append(logo, chu);
      the.onclick = () => moChat(muc);
      luoi.appendChild(the);
    }
    return hop;
  }

  let hop = null;
  function moHop() {
    if (!hop) hop = taoHop();
    hop.showModal();
  }

  const nut = $('#btnChatOnline');
  if (nut) nut.onclick = moHop;
  window.ChatOnline = { mo: moHop, danhSach: DS_CHAT_ONLINE };
})();
