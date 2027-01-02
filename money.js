// Keeps the ledger fresh and works out the price of lead credits.
(() => {
  const table = document.getElementById('feedTable');
  if (table) setInterval(async () => {
    if (document.hidden) return;
    try {
      const response = await fetch(location.href, { redirect: 'error' });
      if (!response.ok) return;
      const fresh = new DOMParser().parseFromString(await response.text(), 'text/html').getElementById('feedTable');
      if (fresh) table.replaceChildren(...fresh.childNodes);
    } catch { /* try again next time */ }
  }, 60000);

  const credits = document.getElementById('credits');
  credits?.addEventListener('input', () => {
    const cents = Math.max(0, Math.floor(Number(credits.value) || 0)) * Number(credits.dataset.price);
    document.getElementById('leadAmount').value = cents;
    document.getElementById('leadTotal').textContent = 'ETB ' + (cents / 100).toLocaleString('en', { maximumFractionDigits: 2 });
  });
})();
