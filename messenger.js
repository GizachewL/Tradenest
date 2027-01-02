// Chat screen. All user text is added with textContent, never as HTML.
(() => {
  const $ = id => document.getElementById(id);
  const app = $('messenger');
  const csrf = app.dataset.csrf;
  const reactions = JSON.parse($('reactions').textContent);
  let current = Number(app.dataset.current), chat = null, chats = [], drawn = '';
  let replyTo = null, editing = null, recorder = null, lastTyping = 0;

  const el = (tag, className, text) => {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  };
  const button = (text, action, className = '') => {
    const b = el('button', className, text);
    b.type = 'button';
    b.addEventListener('click', action);
    return b;
  };

  async function get(url) {
    const r = await fetch(url, { redirect: 'error' });
    if (!r.ok) throw new Error(r.status);
    return r.json();
  }
  async function post(path, values = {}) {
    const body = new FormData();
    body.append('csrf', csrf);
    Object.entries(values).forEach(([k, v]) => [].concat(v).forEach(x => body.append(k, x)));
    try {
      const r = await fetch('/chats/api/' + path, { method: 'POST', body, redirect: 'error' });
      const data = await r.json().catch(() => ({}));
      if (!r.ok) { notice(data.error || 'That did not work. Reload the page and try again.'); return false; }
      await refresh();
      return true;
    } catch { notice('No connection. Try again.'); return false; }
  }

  // ----- dialog -----
  function dialog(title, ...nodes) {
    $('dialogTitle').textContent = title;
    $('dialogBody').replaceChildren(...nodes);
    if (!$('dialog').open) $('dialog').showModal();
  }
  const close = () => $('dialog').close();
  const notice = text => dialog('Notice', el('p', '', text));
  function ask(title, labels, done, value = '') {
    const form = el('form');
    const inputs = labels.map(label => {
      const wrap = el('label', '', label), input = el('input');
      input.value = value;
      input.maxLength = 100;
      wrap.append(input);
      form.append(wrap);
      return input;
    });
    form.append(el('button', 'btn', 'OK'));
    form.addEventListener('submit', e => { e.preventDefault(); close(); done(inputs.map(i => i.value)); });
    dialog(title, form);
    inputs[0].focus();
  }

  // ----- chat list -----
  function drawList() {
    const q = $('chatSearch').value.trim().toLowerCase();
    const items = chats.filter(c => c.title.toLowerCase().includes(q)).map(c => {
      const item = button('', () => open(c.id), 'tg-item' + (c.id === current ? ' active' : ''));
      const avatar = el('span', 'avatar', Array.from(c.title)[0].toUpperCase());
      if (c.online) avatar.classList.add('online');
      const text = el('span', 'tg-text');
      text.append(el('strong', '', c.title), el('small', '', c.last));
      item.append(avatar, text);
      if (c.unread) item.append(el('span', 'badge', c.unread));
      return item;
    });
    $('chatList').replaceChildren(...items);
    const unread = chats.reduce((n, c) => n + c.unread, 0);
    document.title = (unread ? `(${unread}) ` : '') + 'Chats — TradeNest';
  }

  // ----- messages -----
  function actions(m) {
    const row = el('div', 'tg-reacts');
    reactions.forEach(emoji => row.append(button(emoji, () => { close(); post(`${current}/message/${m.id}/react`, { emoji }); })));
    const list = [row, button('↩️ Reply', () => { close(); setContext(m, false); }, 'tg-item')];
    if (m.mine && m.kind === 'text') list.push(button('✏️ Edit', () => { close(); setContext(m, true); }, 'tg-item'));
    if (m.text) list.push(button('📋 Copy', () => { close(); navigator.clipboard?.writeText(m.text); }, 'tg-item'));
    list.push(button('📌 Pin or unpin', () => { close(); post(`${current}/message/${m.id}/pin`); }, 'tg-item'));
    list.push(button('➡️ Forward', () => dialog('Forward to', ...chats.map(c =>
      button(c.title, () => { close(); post(`${current}/message/${m.id}/forward`, { to: c.id }); }, 'tg-item'))), 'tg-item'));
    if (m.mine || chat.admin) list.push(button('🗑️ Delete for everyone', () => dialog('Delete this message?',
      button('Delete', () => { close(); post(`${current}/message/${m.id}/delete`); }, 'btn')), 'tg-item'));
    dialog('Message', ...list);
  }

  function bubble(m) {
    const row = el('div', 'row' + (m.mine ? ' own' : ''));
    row.dataset.id = m.id;
    const box = el('div', 'bubble');
    if (!m.mine && chat.group) box.append(el('div', 'sender', m.sender));
    if (m.forwarded) box.append(el('div', 'sender', 'Forwarded from ' + m.forwarded));
    if (m.reply) box.append(button(`${m.reply.sender}: ${m.reply.text}`, () => jump(m.reply.id), 'quote'));
    if (m.kind === 'photo' || m.kind === 'video' || m.kind === 'voice') {
      const media = el({ photo: 'img', video: 'video', voice: 'audio' }[m.kind]);
      media.src = m.file;
      if (m.kind === 'photo') { media.alt = m.file_name; media.loading = 'lazy'; }
      else { media.controls = true; media.preload = 'metadata'; }
      box.append(media);
    }
    if (m.file && m.kind !== 'voice') {
      const link = el('a', '', m.kind === 'file' ? '📄 ' + m.file_name : 'Open');
      link.href = m.file;
      link.target = '_blank';
      box.append(link);
    }
    if (m.kind === 'sticker') box.append(el('div', 'sticker', m.text));
    else if (m.kind === 'location') {
      const link = el('a', '', `📍 ${m.lat}, ${m.lon} (open map)`);
      link.href = `https://www.openstreetmap.org/?mlat=${m.lat}&mlon=${m.lon}#map=16/${m.lat}/${m.lon}`;
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
      box.append(link);
    } else if (m.kind === 'contact') box.append(el('div', 'body', '👤 @' + m.contact));
    else if (m.text) box.append(el('div', 'body', m.text));
    if (m.kind === 'poll') {
      const total = m.options.reduce((n, o) => n + o.votes, 0);
      m.options.forEach((o, i) => box.append(button(
        `${o.mine ? '✓ ' : ''}${o.text} · ${total ? Math.round(100 * o.votes / total) : 0}% (${o.votes})`,
        () => post(`${current}/message/${m.id}/vote`, { option: i }), 'tg-option')));
    }
    if (m.reactions.length) {
      const chips = el('div', 'tg-reacts');
      m.reactions.forEach(r => chips.append(button(`${r.emoji} ${r.count}`,
        () => post(`${current}/message/${m.id}/react`, { emoji: r.emoji }), r.mine ? 'mine' : '')));
      box.append(chips);
    }
    const meta = el('div', 'meta');
    meta.append(el('span', '', `${m.edited ? 'edited ' : ''}${m.at.slice(11, 16)} UTC${m.mine ? (m.read ? ' ✓✓' : ' ✓') : ''}`),
      button('⋯', () => actions(m), 'linklike'));
    box.append(meta);
    box.addEventListener('dblclick', () => setContext(m, false));
    row.append(box);
    return row;
  }

  function jump(id) {
    const row = $('messages').querySelector(`[data-id="${id}"]`);
    if (row) row.scrollIntoView({ block: 'center' });
  }

  function drawChat() {
    $('title').textContent = chat.title;
    $('status').textContent = chat.typing.length ? `${chat.typing.join(', ')} typing…` : chat.status;
    $('pinned').hidden = !chat.pinned;
    if (chat.pinned) $('pinned').textContent = '📌 ' + chat.pinned.text;
    // Redraw only when something changed, so playing audio and video is not interrupted.
    const signature = JSON.stringify(chat.messages);
    if (signature === drawn) return;
    drawn = signature;
    const log = $('messages'), atEnd = log.scrollHeight - log.scrollTop - log.clientHeight < 80 || !log.childElementCount;
    let day = '';
    const nodes = [];
    chat.messages.forEach(m => {
      if (m.at.slice(0, 10) !== day) { day = m.at.slice(0, 10); nodes.push(el('div', 'tg-day', day)); }
      nodes.push(bubble(m));
    });
    log.replaceChildren(...nodes);
    if (atEnd) log.scrollTop = log.scrollHeight;
  }

  async function refresh() {
    chats = (await get('/chats/api/list')).chats;
    drawList();
    if (!current) return;
    const asked = current, q = $('find').value.trim();
    try {
      const data = await get(`/chats/api/${asked}${q ? '?q=' + encodeURIComponent(q) : ''}`);
      if (asked === current) { chat = data; drawChat(); }
    } catch (e) {
      if (e.message === '404') open(0);
    }
  }

  function open(id) {
    current = id;
    chat = null;
    drawn = '';
    clearContext();
    $('text').value = sessionStorageGet('draft' + id);
    $('find').value = '';
    $('find').hidden = true;
    $('messages').replaceChildren();
    $('room').hidden = !id;
    $('empty').hidden = !!id;
    app.classList.toggle('open', !!id);
    history.replaceState(null, '', id ? '/chats/' + id : '/chats');
    refresh().catch(() => {});
  }

  // Drafts survive switching chats; storage may be blocked, so failures are ignored.
  function sessionStorageGet(k) { try { return sessionStorage.getItem(k) || ''; } catch { return ''; } }
  function sessionStorageSet(k, v) { try { sessionStorage.setItem(k, v); } catch {} }

  // ----- writing -----
  function setContext(m, edit) {
    replyTo = edit ? null : m.id;
    editing = edit ? m.id : null;
    $('context').hidden = false;
    $('contextText').textContent = edit ? 'Editing message' : `Reply to ${m.sender}: ${m.text || m.file_name || m.kind}`.slice(0, 90);
    if (edit) $('text').value = m.text;
    $('text').focus();
  }
  function clearContext() {
    if (editing) $('text').value = '';
    replyTo = editing = null;
    $('context').hidden = true;
  }
  const hidePanels = () => { ['attach', 'stickers', 'faq'].forEach(id => { $(id).hidden = true; }); };
  async function send(values) {
    hidePanels();
    if (replyTo) values.reply_to = replyTo;
    const ok = await post(`${current}/send`, values);
    if (ok) { replyTo = null; $('context').hidden = true; $('messages').scrollTop = $('messages').scrollHeight; }
    return ok;
  }
  let sending = false;
  async function sendText() {
    const text = $('text').value.trim();
    if (!text || sending) return;
    sending = true;
    const ok = editing ? await post(`${current}/message/${editing}/edit`, { text }) : await send({ text });
    if (ok) { $('text').value = ''; sessionStorageSet('draft' + current, ''); editing = null; $('context').hidden = true; }
    sending = false;
  }

  $('send').addEventListener('click', sendText);
  $('text').addEventListener('keydown', e => {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); sendText(); }
  });
  $('text').addEventListener('input', () => {
    sessionStorageSet('draft' + current, $('text').value);
    if (Date.now() - lastTyping > 3000) {
      lastTyping = Date.now();
      const body = new FormData();
      body.append('csrf', csrf);
      fetch(`/chats/api/${current}/typing`, { method: 'POST', body }).catch(() => {});
    }
  });
  $('faqToggle').addEventListener('click', () => { const show = $('faq').hidden; hidePanels(); $('faq').hidden = !show; });
  document.querySelectorAll('[data-quick]').forEach(b => b.addEventListener('click', () => {
    hidePanels();
    $('text').value = b.textContent;
    $('text').focus();
  }));
  $('contextCancel').addEventListener('click', clearContext);
  $('attachToggle').addEventListener('click', () => { const show = $('attach').hidden; hidePanels(); $('attach').hidden = !show; });
  $('stickerToggle').addEventListener('click', () => { const show = $('stickers').hidden; hidePanels(); $('stickers').hidden = !show; });
  document.querySelectorAll('[data-sticker]').forEach(b => b.addEventListener('click', () => send({ kind: 'sticker', text: b.dataset.sticker })));
  document.querySelectorAll('[data-pick]').forEach(b => b.addEventListener('click', () => { $('file').accept = b.dataset.pick; $('file').click(); }));
  $('file').addEventListener('change', async () => {
    const file = $('file').files[0];
    if (!file) return;
    if (file.size > app.dataset.maxMb * 1024 * 1024) notice(`Attachments must be ${app.dataset.maxMb} MB or smaller.`);
    else if (await send({ file, text: $('text').value.trim() })) $('text').value = '';
    $('file').value = '';
  });
  $('sendLocation').addEventListener('click', () => {
    hidePanels();
    dialog('Share your location?', el('p', '', 'Everyone in this chat will see it.'), button('Share', () => {
      close();
      navigator.geolocation.getCurrentPosition(
        p => send({ kind: 'location', lat: p.coords.latitude, lon: p.coords.longitude }),
        () => notice('Your browser did not share the location.'));
    }, 'btn'));
  });
  $('sendContact').addEventListener('click', () => { hidePanels(); ask('Share a member', ['Username'], ([contact]) => send({ kind: 'contact', contact })); });
  $('sendPoll').addEventListener('click', () => {
    hidePanels();
    ask('New poll', ['Question', 'Option 1', 'Option 2', 'Option 3 (optional)', 'Option 4 (optional)'],
      ([text, ...option]) => send({ kind: 'poll', text, option }));
  });
  $('voice').addEventListener('click', async () => {
    if (recorder) return recorder.stop();
    const target = current;
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const parts = [];
      recorder = new MediaRecorder(stream, { audioBitsPerSecond: 32000 });
      const limit = setTimeout(() => recorder?.stop(), 5 * 60 * 1000);
      recorder.ondataavailable = e => parts.push(e.data);
      recorder.onstop = () => {
        clearTimeout(limit);
        stream.getTracks().forEach(t => t.stop());
        const type = recorder.mimeType;
        recorder = null;
        $('voice').textContent = '🎤';
        const file = new File(parts, type.includes('mp4') ? 'voice.m4a' : 'voice.webm', { type });
        // A recording belongs to the chat it was started in.
        if (current === target) dialog('Send voice message?', button('Send', () => { close(); send({ kind: 'voice', file }); }, 'btn'));
      };
      recorder.start();
      $('voice').textContent = '⏹️';
    } catch { notice('The microphone is not available. Allow it in your browser settings.'); }
  });

  // ----- header and options -----
  $('back').addEventListener('click', () => open(0));
  $('findToggle').addEventListener('click', () => { $('find').hidden = !$('find').hidden; $('find').value = ''; if (!$('find').hidden) $('find').focus(); });
  $('find').addEventListener('input', () => refresh().catch(() => {}));
  $('pinned').addEventListener('click', () => jump(chat.pinned.id));
  $('infoToggle').addEventListener('click', () => {
    if (!chat) return;
    const items = [el('p', '', chat.members.map(m => '@' + m.name).join(', '))];
    const item = (text, action) => items.push(button(text, () => { close(); action(); }, 'tg-item'));
    if (chat.admin) {
      item('➕ Add member', () => ask('Add member', ['Username'], ([username]) => post(`${current}/add`, { username })));
      item('➖ Remove member', () => ask('Remove member', ['Username'], ([username]) => post(`${current}/remove`, { username })));
      item('✏️ Rename group', () => ask('Rename group', ['Name'], ([name]) => post(`${current}/rename`, { name }), chat.title));
    }
    if (chat.private) item(chat.blocked ? '✅ Unblock' : '🚫 Block', () => post(`${current}/block`));
    item(chat.hide_seen ? '👁️ Show my online status' : '🙈 Hide my online status', () => post(`${current}/privacy`));
    item('🚪 Leave chat', () => dialog('Leave this chat?', button('Leave', async () => { close(); if (await post(`${current}/leave`)) open(0); }, 'btn')));
    dialog(chat.title, ...items);
  });
  $('newChat').addEventListener('click', () => dialog('New chat or group', $('newForm').content.cloneNode(true)));
  $('dialogClose').addEventListener('click', close);
  let searching = 0;
  $('chatSearch').addEventListener('input', async () => {
    drawList();
    const q = $('chatSearch').value.trim(), turn = ++searching;
    let found = [];
    if (q.length >= 2) {
      try { found = (await get('/chats/api/people?q=' + encodeURIComponent(q))).people; } catch {}
    }
    if (turn !== searching) return;
    const nodes = found.map(p => {
      const item = button('', () => {
        const form = $('startChat');
        form.elements.usernames.value = p.username;
        form.submit();
      }, 'tg-item');
      const text = el('span', 'tg-text');
      text.append(el('strong', '', '@' + p.username), el('small', '', [p.company, p.type].filter(Boolean).join(' · ')));
      item.append(el('span', 'avatar', p.username[0].toUpperCase()), text);
      return item;
    });
    if (nodes.length) nodes.unshift(el('div', 'tg-day', 'People'));
    $('people').replaceChildren(...nodes);
  });

  open(current);
  if (app.dataset.draft) $('text').value = app.dataset.draft;
  setInterval(() => { if (!document.hidden) refresh().catch(() => {}); }, 2500);
})();
