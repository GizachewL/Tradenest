// Theme button and the three-line menu, shared by every page.
(() => {
  const $ = id => document.getElementById(id);
  const root = document.documentElement, themeButton = $('themeToggle');
  const labelTheme = () => {
    const dark = root.classList.contains('dark');
    themeButton.textContent = dark ? '☀️' : '🌙';
    themeButton.setAttribute('aria-label', dark ? 'Switch to light mode' : 'Switch to dark mode');
  };
  themeButton.addEventListener('click', () => {
    root.classList.toggle('dark');
    try { localStorage.setItem('theme', root.classList.contains('dark') ? 'dark' : 'light'); } catch {}
    labelTheme();
  });
  labelTheme();

  // The Help & Support list closes when you click elsewhere or press Escape.
  const help = document.querySelector('.helpmenu');
  document.addEventListener('click', e => { if (help && !help.contains(e.target)) help.open = false; });
  document.addEventListener('keydown', e => { if (help && e.key === 'Escape') help.open = false; });

  const menu = $('menu'), toggle = $('menuToggle'), search = $('menuSearch'), nav = menu.querySelector('nav');
  let session = null; // stays null on a static host, where there are no accounts

  function groups() {
    const list = [
      ...(session?.user ? [['My items', [['My cart', '/market/cart'], ['Favorites', '/market/saved']]]] : []),
      ['Discover', [['Home', '/#home'], ['Vision', '/#vision'], ['Categories', '/#categories']]],
      ['Work', [['Projects', '/#projects']]],
      ['Connect & share', [...(session ? [['Digital library', '/library']] : []), ['Chats', session?.user ? '/chats' : '/#chat'], ['Sell or upload', '/#upload']]],
      ['Learn', [['Library', '/#library']]],
      ['Marketplace', session
        ? [['Browse market', '/market'], ['Suppliers', '/market/suppliers'], ['Requests for quotation', '/market/rfq'], ['Sell something', '/market/sell'],
          ...(session.user ? [['Messages', '/market/messages'], ['My profile', '/market/profile'], ['My listings', '/market/mine'], ['My orders', '/market/orders']] : []),
          ['Marketplace rules', '/terms']]
        : [['Market', '/#market']]]
    ];
    if (!session) {
      // Relative anchors also work when the site lives in a sub-folder or a local file.
      return list.map(([title, links]) => [title, links.map(([text, href]) => [text, href.replace(/^\//, '')])]);
    }
    const support = [['Contact us', '/contact']];
    if (session.user) support.push(['Support chat history', '/support']);
    list.push(['Support', support]);
    if (!session.user) list.push(['Account', [['Log in', '/login'], ['Sign up', '/register'], ['Privacy', '/privacy']]]);
    if (session.role >= 1) list.push(['Admin', [['Admin page', '/admin'], ['Support inbox', '/support/inbox'], ['Admin manual (PDF)', '/admin/manual.pdf'], ...(session.role >= 4 ? [['Revenue control', '/admin/revenue'], ['Site settings', '/admin/settings']] : []),
      ...(session.role >= 2 ? [['Reported listings', '/market/reports']] : [])]]);
    // Log out and account deletion stay folded away here until Settings is opened.
    if (session.user) list.push(['Settings', [['My account', '/account'], ['My profile', '/market/profile'], ...(session.billing ? [['Billing', '/billing']] : []),
      ['Privacy', '/privacy'], ['Log out', '/logout'], ['Delete account', '/account/delete']]]);
    return list;
  }

  function logoutForm() {
    const form = document.createElement('form'), input = document.createElement('input'), button = document.createElement('button');
    form.method = 'post';
    form.action = '/logout';
    input.type = 'hidden';
    input.name = 'csrf';
    input.value = session.csrf;
    button.className = 'menu-link';
    button.textContent = 'Log out';
    form.append(input, button);
    return form;
  }

  function draw() {
    const q = search.value.trim().toLowerCase();
    nav.replaceChildren();
    groups().forEach(([title, links]) => {
      const matching = links.filter(([text]) => text.toLowerCase().includes(q));
      if (!matching.length) return;
      const folded = title === 'Settings';
      const group = document.createElement(folded ? 'details' : 'div'), heading = document.createElement(folded ? 'summary' : 'h2');
      group.className = 'group';
      heading.textContent = folded ? '⚙️ Settings' : title;
      if (folded && q) group.open = true;
      group.append(heading);
      matching.forEach(([text, href]) => {
        if (href === '/logout') return group.append(logoutForm());
        const a = document.createElement('a');
        a.className = 'menu-link';
        a.textContent = text;
        a.href = href;
        group.append(a);
      });
      nav.append(group);
    });
  }

  toggle.addEventListener('click', () => {
    search.value = '';
    draw();
    menu.showModal();
    toggle.setAttribute('aria-expanded', 'true');
  });
  search.addEventListener('input', draw);
  $('menuClose').addEventListener('click', () => menu.close());
  menu.addEventListener('close', () => toggle.setAttribute('aria-expanded', 'false'));
  menu.addEventListener('click', e => {
    if (e.target.closest('a') || (e.target === menu && e.clientX > menu.getBoundingClientRect().right)) menu.close();
  });

  // Chat button at the lower right of every page except the chat screen itself.
  function floatingChat() {
    if (!session || location.pathname.startsWith('/chats')) return;
    const link = document.createElement('a'), count = document.createElement('span');
    link.className = 'fab';
    link.href = session.user ? '/chats' : '/login';
    link.textContent = '💬';
    link.setAttribute('aria-label', 'Chats');
    count.className = 'badge';
    count.hidden = true;
    link.append(count);
    document.body.append(link);
    if (!session.user) return;
    const check = () => {
      if (document.hidden) return;
      fetch('/chats/api/unread', { redirect: 'error' }).then(r => r.ok ? r.json() : null).then(data => {
        if (!data) return;
        count.textContent = data.unread;
        count.hidden = !data.unread;
      }).catch(() => {});
    };
    check();
    setInterval(check, 20000);
  }

  if (location.protocol.startsWith('http')) {
    fetch('/api/session').then(r => r.ok ? r.json() : null)
      .then(data => { session = data;
        const account = $('accountLink');
        if (account && data?.user) {
          account.querySelector('span').textContent = 'Account';
          account.href = '/account';
          $('historyLink').hidden = false;
          $('adminManualLink').hidden = !(data.role >= 1);
        }
        if (menu.open) draw();
        floatingChat();
      }).catch(() => {});
  }
})();

if (matchMedia("(max-width: 800px)").matches) document.querySelector(".catmenu details")?.removeAttribute("open");
