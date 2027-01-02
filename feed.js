// The scrolling feed of posted listings on the home page.
(() => {
  const feed = document.getElementById('feed');
  if (!feed || !location.protocol.startsWith('http')) return;
  const status = document.getElementById('feedStatus'), ask = document.getElementById('signInPrompt');
  let next = 0, busy = false, done = false, session = null;
  const seen = new Set();

  const el = (tag, cls, text) => {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined) node.textContent = text;
    return node;
  };

  // Visitors are asked to log in or sign up, then brought back to the item.
  function prompt(id) {
    const back = encodeURIComponent('/market/listing/' + id);
    document.getElementById('promptLogin').href = '/login?next=' + back;
    document.getElementById('promptSignup').href = '/register?next=' + back;
    ask.showModal();
  }
  document.getElementById('promptClose').addEventListener('click', () => ask.close());

  async function toggle(button, item, kind) {
    if (!session?.user) return prompt(item.id);
    button.disabled = true;
    try {
      const body = new URLSearchParams({ csrf: session.csrf });
      if (kind === 'cart' && item.cart) body.set('remove', '1');
      const response = await fetch(`/market/listing/${item.id}/${kind === 'cart' ? 'cart' : 'save'}`,
        { method: 'POST', body, headers: { Accept: 'application/json' }, redirect: 'error' });
      if (!response.ok) throw new Error();
      const data = await response.json();
      item[kind] = data.on;
      label(button, item, kind);
      status.textContent = data.message || '';
    } catch {
      status.textContent = 'That did not work. Reload the page and try again.';
    }
    button.disabled = false;
  }

  function label(button, item, kind) {
    button.textContent = kind === 'cart'
      ? (item.cart ? '✓ In cart' : '🛒 Add to cart')
      : (item.favorite ? '♥ Favorite' : '♡ Favorite');
    button.setAttribute('aria-pressed', String(item[kind]));
  }

  function banner(ad) {
    const card = el('a', 'card post', '');
    card.href = '/market/listing/' + ad.listing_id;
    card.addEventListener('click', e => { if (!session?.user) { e.preventDefault(); prompt(ad.listing_id); } });
    card.append(el('small', '', 'Sponsored'), el('h2', '', ad.text));
    return card;
  }

  function post(item) {
    const card = el('article', 'card post');
    const head = el('div', 'post-head'), who = el('div'), seller = el('a', '', item.seller);
    seller.href = '/market/supplier/' + item.seller_id;
    const name = el('strong');
    name.append(seller);
    who.append(name, el('small', '', [item.seller_type, item.location, item.when].filter(Boolean).join(' · ')));
    head.append(el('span', 'avatar', (item.seller[0] || '?').toUpperCase()), who);
    if (item.featured) card.append(el('span', 'badge', '★ Featured'));
    card.append(head, el('h2', '', item.title), el('p', 'body', item.description));
    const open = el('a');
    open.href = '/market/listing/' + item.id;
    open.addEventListener('click', e => { if (!session?.user) { e.preventDefault(); prompt(item.id); } });
    if (item.image) {
      const picture = el('img');
      picture.src = '/market/image/' + item.image;
      picture.alt = item.title;
      picture.loading = 'lazy';
      const frame = open.cloneNode();
      frame.addEventListener('click', e => { if (!session?.user) { e.preventDefault(); prompt(item.id); } });
      frame.append(picture);
      card.append(frame);
    }
    card.append(el('p', 'price', item.price));
    const actions = el('div', 'post-actions');
    if (!item.own) {
      ['favorite', 'cart'].forEach(kind => {
        const button = el('button', 'small-btn');
        button.type = 'button';
        label(button, item, kind);
        button.addEventListener('click', () => toggle(button, item, kind));
        actions.append(button);
      });
    }
    open.className = 'small-btn';
    open.textContent = '👁 View';
    actions.append(open);
    card.append(actions);
    return card;
  }

  async function more() {
    if (busy || done || !session) return;
    busy = true;
    status.textContent = 'Loading…';
    try {
      const response = await fetch('/market/api/feed' + (next ? '?before=' + next : ''), { redirect: 'error' });
      if (!response.ok) throw new Error();
      const data = await response.json();
      const promos = (data.banners || []).map(banner);
      const fresh = [...(data.featured || []), ...data.items].filter(i => !seen.has(i.id) && seen.add(i.id));
      feed.append(...promos, ...fresh.map(post));
      next = data.next;
      done = !next;
      status.textContent = done ? (feed.children.length ? 'You have seen everything.' : 'Nothing has been posted yet.') : '';
      busy = false;
      // Keep going while the end of the list is still on screen.
      if (!done && status.getBoundingClientRect().top < innerHeight && status.offsetParent) more();
    } catch {
      busy = false;
      status.textContent = 'Could not load posts. Scroll to try again.';
    }
  }

  fetch('/api/session').then(r => r.ok ? r.json() : null).then(data => {
    if (!data) return;
    session = data;
    new IntersectionObserver(entries => { if (entries[0].isIntersecting) more(); }, { rootMargin: '500px' }).observe(status);
  }).catch(() => {});
})();
