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

  const menu = $('menu'), toggle = $('menuToggle'), search = $('menuSearch'), nav = menu.querySelector('nav');
  let session = null; // stays null on a static host, where there are no accounts

  function groups() {
    const github = ['GitHub profile ↗', 'https://github.com/GizachewL'];
    const list = [
      ['Discover', [['Home', '/#home'], ['Vision', '/#vision'], ['Categories', '/#categories']]],
      ['Work', [['Projects', '/#projects'], github]],
      ['Connect & share', [...(session?.user ? [['My chats', '/chats']] : []), ['Chat demo', '/#chat'], ['Sell or upload', '/#upload']]],
      ['Learn', [['Library', '/#library']]],
      ['Marketplace', session
        ? [['Browse market', '/market'], ['Suppliers', '/market/suppliers'], ['Requests for quotation', '/market/rfq'], ['Sell something', '/market/sell'],
          ...(session.user ? [['Messages', '/market/messages'], ['Supplier profile', '/market/profile'], ['My listings', '/market/mine'], ['My orders', '/market/orders'], ['Saved items', '/market/saved']] : []),
          ['Marketplace rules', '/terms']]
        : [['Market', '/#market']]]
    ];
    if (!session) {
      list.push(['Support', [['Contact us', github[1]]]]);
      // Relative anchors also work when the site lives in a sub-folder or a local file.
      return list.map(([title, links]) => [title, links.map(([text, href]) => [text, href.replace(/^\//, '')])]);
    }
    const support = [['Contact us', '/contact']];
    if (session.user) support.push(['Support chat history', '/support']);
    list.push(['Support', support]);
    list.push(['Account', session.user
      ? [['My account', '/account'], ['Privacy', '/privacy'], ['Log out', '/logout']]
      : [['Log in', '/login'], ['Sign up', '/register'], ['Privacy', '/privacy']]]);
    if (session.role >= 1) list.push(['Admin', [['Admin page', '/admin'], ['Support inbox', '/support/inbox'],
      ...(session.role >= 2 ? [['Reported listings', '/market/reports']] : [])]]);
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
      const group = document.createElement('div'), heading = document.createElement('h2');
      group.className = 'group';
      heading.textContent = title;
      group.append(heading);
      matching.forEach(([text, href]) => {
        if (href === '/logout') return group.append(logoutForm());
        const a = document.createElement('a');
        a.className = 'menu-link';
        a.textContent = text;
        a.href = href;
        if (href.startsWith('https:')) { a.target = '_blank'; a.rel = 'noopener'; }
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

  if (location.protocol.startsWith('http')) {
    fetch('/api/session').then(r => r.ok ? r.json() : null)
      .then(data => { session = data; if (menu.open) draw(); }).catch(() => {});
  }
})();

if (matchMedia("(max-width: 800px)").matches) document.querySelector(".catmenu details")?.removeAttribute("open");
