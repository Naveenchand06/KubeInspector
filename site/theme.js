/* Theme before first paint (same logic and storage key as learn.naveenops.com). */
(function () {
  var t = null;
  try { t = localStorage.getItem('nn-theme'); } catch (e) {}
  if (t !== 'light' && t !== 'dark') {
    t = window.matchMedia && window.matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark';
  }
  document.documentElement.setAttribute('data-theme', t);
})();
