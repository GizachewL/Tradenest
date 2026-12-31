const $ = id => document.getElementById(id);
// Storage can be blocked (private mode, sandboxed frames), so never let it break the page.
const store = {
  get(k) { try { return localStorage.getItem(k); } catch { return null; } },
  set(k, v) { try { localStorage.setItem(k, v); } catch {} }
};

// ===== One view at a time =====
const views = [...document.querySelectorAll('main > section')];
function showView() {
  const id = location.hash.slice(1);
  if (id === 'main') return; // the skip link
  const active = views.find(v => v.id === id) || views[0];
  views.forEach(v => { v.hidden = v !== active; });
  window.scrollTo(0, 0);
  if (active.id === 'chat') render();
}
window.addEventListener('hashchange', showView);

// ===== Category shortcuts =====
document.querySelectorAll('[data-category]').forEach(el =>
  el.addEventListener('click', () => { $('category').value = el.dataset.category; }));

// ===== Upload (preview only) =====
const area = $('uploadArea'), fileInput = $('fileInput'), form = $('uploadForm'), message = $('uploadMessage');
const describeFiles = () => {
  const n = fileInput.files.length;
  area.querySelector('p').textContent = n ? `${n} file(s) selected` : 'Choose files or drag them here';
};
fileInput.addEventListener('change', describeFiles);
area.addEventListener('dragover', e => { e.preventDefault(); area.classList.add('dragover'); });
area.addEventListener('dragleave', () => area.classList.remove('dragover'));
area.addEventListener('drop', e => {
  e.preventDefault();
  area.classList.remove('dragover');
  if (e.dataTransfer.files.length) { fileInput.files = e.dataTransfer.files; describeFiles(); }
});
form.addEventListener('submit', e => {
  e.preventDefault();
  form.reset();
  describeFiles();
  message.textContent = '✓ The form is complete. Uploading is not live yet, so nothing was sent.';
  message.hidden = false;
});

// ===== Chat demo =====
const KEY = 'tradenest_market_chats_v1';
const msg = (sender, text, time, extra = {}) => ({ sender, text, time, own: sender === 'You', ...extra });
const defaults = () => ({
  hub: { title: 'Hub Community', messages: [
    msg('System', 'Welcome! This is a demo chat. Try the 📎 button.', '14:20'),
    msg('You', 'Let’s test everything 🔥', '14:25')] },
  mind: { title: 'Mind Summit', messages: [msg('Player', 'New daily climb is live 🔥', '18:05')] },
  gebeta: { title: 'Gebeta', messages: [msg('Tigist', 'Who wants a rematch?', '11:40')] }
});
let chats;
try { chats = JSON.parse(store.get(KEY)); } catch {}
chats = chats || defaults();
delete chats.support;

let current = 'hub', reply = null;
const area2 = $('messagesArea'), input = $('chatInput'), attachMenu = $('attachMenu'), picker = $('chatFileInput');
let pickType = 'document';
const now = () => new Date().toTimeString().slice(0, 5);

// Builds elements with textContent only, so user text is never parsed as HTML.
function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function render() {
  area2.replaceChildren();
  chats[current].messages.forEach(m => {
    const row = el('div', m.own ? 'row own' : 'row'), bubble = el('div', 'bubble');
    if (!m.own) bubble.append(el('div', 'sender', m.sender));
    if (m.reply) bubble.append(el('div', 'quote', m.reply));
    if (m.url) {
      const media = el(m.type === 'video' ? 'video' : 'img');
      media.src = m.url;
      if (m.type === 'video') media.controls = true; else media.alt = m.text;
      bubble.append(media);
    }
    if (m.type === 'sticker') bubble.append(el('div', 'sticker', m.text));
    else if (m.type === 'poll') {
      const poll = el('div', 'poll');
      poll.append(el('strong', '', m.text));
      m.options.forEach((option, i) => {
        const b = el('button', '', option);
        b.setAttribute('aria-pressed', m.vote === i);
        b.addEventListener('click', () => { m.vote = i; save(); render(); });
        poll.append(b);
      });
      bubble.append(poll);
    } else bubble.append(el('div', '', m.text));
    const meta = el('div', 'meta'), replyButton = el('button', '', 'Reply');
    replyButton.addEventListener('click', () => {
      reply = `${m.sender}: ${m.text}`.slice(0, 80);
      $('replyText').textContent = reply;
      $('replyBar').hidden = false;
      input.focus();
    });
    meta.append(replyButton, el('span', '', m.time));
    bubble.append(meta);
    row.append(bubble);
    area2.append(row);
  });
  area2.scrollTop = area2.scrollHeight;
}

// Photo and video previews only live for this visit, so the temporary link is not saved.
function save() { store.set(KEY, JSON.stringify(chats, (k, v) => k === 'url' ? undefined : v)); }
function clearReply() { reply = null; $('replyBar').hidden = true; }
function add(text, extra = {}) {
  chats[current].messages.push(msg('You', text, now(), reply ? { ...extra, reply } : extra));
  clearReply();
  save();
  render();
}

function send() {
  const text = input.value.trim();
  if (!text) return;
  add(text);
  input.value = '';
  input.style.height = 'auto';
}
$('sendBtn').addEventListener('click', send);
input.addEventListener('keydown', e => {
  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(); }
});
input.addEventListener('input', () => {
  input.style.height = 'auto';
  input.style.height = Math.min(input.scrollHeight + 2, 120) + 'px';
});
$('cancelReply').addEventListener('click', clearReply);

document.querySelectorAll('.chat-conv').forEach(button => button.addEventListener('click', () => {
  current = button.dataset.chat;
  clearReply();
  $('chatTitle').textContent = chats[current].title;
  document.querySelectorAll('.chat-conv').forEach(b => b.classList.toggle('active', b === button));
  render();
}));
$('clearChat').addEventListener('click', () => {
  chats[current] = defaults()[current];
  clearReply();
  save();
  render();
});

function toggleAttach(open) {
  attachMenu.hidden = !open;
  $('attachBtn').setAttribute('aria-expanded', open);
}
$('attachBtn').addEventListener('click', e => { e.stopPropagation(); toggleAttach(attachMenu.hidden); });
document.addEventListener('click', e => { if (!attachMenu.contains(e.target)) toggleAttach(false); });
document.addEventListener('keydown', e => { if (e.key === 'Escape') toggleAttach(false); });

const samples = {
  voice: ['🎤 Sample voice note (0:12)'],
  location: ['📍 Addis Ababa, Ethiopia'],
  contact: ['👤 Hub Support (sample contact)'],
  poll: ['Which feature do you want next?', { type: 'poll', options: ['Multi-user chat', 'File storage', 'Payments', 'Mobile app'] }],
  sticker: ['🎉', { type: 'sticker' }]
};
attachMenu.querySelectorAll('[data-attach]').forEach(button => button.addEventListener('click', () => {
  const type = button.dataset.attach;
  toggleAttach(false);
  if (samples[type]) return add(...samples[type]);
  pickType = type;
  picker.accept = type === 'photo' ? 'image/*' : type === 'video' ? 'video/*' : '';
  picker.click();
}));
picker.addEventListener('change', () => {
  const file = picker.files[0];
  if (!file) return;
  const size = file.size < 1048576 ? `${Math.ceil(file.size / 1024)} KB` : `${(file.size / 1048576).toFixed(1)} MB`;
  const icon = { photo: '🖼️', video: '🎬', document: '📄' }[pickType];
  add(`${icon} ${file.name} (${size})`, pickType === 'document' ? {} : { type: pickType, url: URL.createObjectURL(file) });
  picker.value = '';
});

showView();
render();
