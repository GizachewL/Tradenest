// ===== One view at a time =====
const views = [...document.querySelectorAll('main > section')];
function showView() {
  const id = location.hash.slice(1);
  if (id === 'main') return; // the skip link
  const active = views.find(v => v.id === id) || views[0];
  views.forEach(v => { v.hidden = v !== active; });
  window.scrollTo(0, 0);
}
window.addEventListener('hashchange', showView);

showView();
