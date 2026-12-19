/* Shared progressive enhancement: native details without JS, native modal
   with JS. No agent execution or state mutation is performed here. */
(() => {
  'use strict';
  const root = document.documentElement;
  const dialog = document.querySelector('#dc-detail-dialog');
  let opener;
  try { root.dataset.dcTheme = localStorage.getItem('dch-theme') === 'light' ? 'light' : 'dark'; } catch (_) { root.dataset.dcTheme = 'dark'; }
  const updateTheme = () => {
    document.querySelectorAll('[data-dc-theme-toggle]').forEach(button => {
      const light = root.dataset.dcTheme === 'light';
      button.textContent = light ? '☾' : '☀';
      button.setAttribute('aria-label', light ? 'Switch to dark mode' : 'Switch to light mode');
    });
  };
  updateTheme();
  document.querySelectorAll('[data-dc-theme-toggle]').forEach(button => button.addEventListener('click', () => {
    root.dataset.dcTheme = root.dataset.dcTheme === 'light' ? 'dark' : 'light';
    try { localStorage.setItem('dch-theme',root.dataset.dcTheme); } catch (_) {}
    updateTheme();
  }));
  // Every record retains its native details content as a no-JS fallback.
  document.addEventListener('click', event => {
    const summary = event.target.closest('.dc-record > summary');
    if (!summary || !dialog || typeof dialog.showModal !== 'function' || dialog.open) return;
    const detail = summary.parentElement.querySelector('.dc-record-detail');
    if (!detail) return;
    event.preventDefault();
    opener = summary;
    dialog.querySelector('#dc-dialog-title').textContent = summary.querySelector('strong')?.textContent || 'Details';
    const clone = detail.cloneNode(true);
    // Avoid duplicate IDs while the original record remains in the DOM.
    clone.querySelectorAll('[id]').forEach(node => node.removeAttribute('id'));
    dialog.querySelector('#dc-dialog-body').replaceChildren(clone);
    dialog.showModal();
    dialog.querySelector('[data-dc-close]').focus();
  });
  if (dialog) {
    dialog.querySelector('[data-dc-close]').addEventListener('click', () => dialog.close());
    dialog.addEventListener('click', event => { if (event.target === dialog) {
      const rect = dialog.getBoundingClientRect();
      if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) dialog.close();
    }});
    dialog.addEventListener('close', () => { dialog.querySelector('#dc-dialog-body').replaceChildren(); if (opener?.isConnected) opener.focus(); });
  }
  // Close the small-screen menu when selecting an item or clicking outside.
  document.addEventListener('click', event => {
    document.querySelectorAll('.dc-mobile-menu[open]').forEach(menu => {
      if (!menu.contains(event.target) || event.target.closest('a')) menu.open = false;
    });
  });
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape') document.querySelectorAll('.dc-mobile-menu[open]').forEach(menu => { menu.open = false; menu.querySelector('summary').focus(); });
  });
})();
