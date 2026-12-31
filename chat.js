// Fetches new messages every few seconds while the page is in view.
(() => {
  const thread = document.querySelector('.thread[data-live]');
  if (!thread) return;
  setInterval(async () => {
    if (document.hidden) return;
    try {
      const response = await fetch(location.href, { redirect: 'error' });
      if (!response.ok) return;
      const fresh = new DOMParser().parseFromString(await response.text(), 'text/html').querySelector('.thread[data-live]');
      if (fresh && fresh.textContent !== thread.textContent) thread.innerHTML = fresh.innerHTML;
    } catch {}
  }, 8000);
})();
