// Common messages, "use my location" and copy discouragement. Shared by every server page.
(() => {
  document.addEventListener('click', e => {
    const chip = e.target.closest('[data-fill]');
    if (chip) {
      const box = document.getElementById(chip.dataset.fill);
      box.value = box.value.trim() ? `${box.value.trim()} ${chip.textContent}` : chip.textContent;
      box.focus();
    }
  });

  const locate = document.getElementById('locate');
  locate?.addEventListener('click', () => {
    const status = document.getElementById('locateStatus');
    status.textContent = 'Finding your location…';
    navigator.geolocation.getCurrentPosition(
      p => {
        document.getElementById('map').value = `${p.coords.latitude.toFixed(5)}, ${p.coords.longitude.toFixed(5)}`;
        status.textContent = 'Location filled in. Press Save.';
      },
      () => { status.textContent = 'Your browser did not share the location.'; });
  });

  // Discourages copying. It cannot stop screenshots or screen recording.
  const guarded = document.querySelector('.viewer.protected');
  if (guarded) {
    ['contextmenu', 'dragstart', 'copy', 'selectstart'].forEach(type => guarded.addEventListener(type, e => e.preventDefault()));
    document.addEventListener('keydown', e => {
      if ((e.ctrlKey || e.metaKey) && ['s', 'p', 'c', 'u'].includes(e.key.toLowerCase())) e.preventDefault();
    });
  }
})();
