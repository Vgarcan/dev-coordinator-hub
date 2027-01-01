/* Shared progressive enhancement: native details without JS, native modal
   with JS. No agent execution or state mutation is performed here. */
(() => {
  'use strict';
  const root = document.documentElement;
  const dialog = document.querySelector('#dc-detail-dialog');
  let opener;
  root.classList.add('dc-enhanced');
  try { root.dataset.dcTheme = localStorage.getItem('dch-theme') === 'dark' ? 'dark' : 'light'; } catch (_) { root.dataset.dcTheme = 'light'; }
  const updateTheme = () => {
    document.querySelectorAll('[data-dc-theme-toggle]').forEach(button => {
      const light = root.dataset.dcTheme === 'light';
      const icon = button.querySelector('i');
      icon.dataset.glyph = light ? 'moon' : 'sun';
      icon.replaceChildren();
      button.setAttribute('aria-label', light ? 'Switch to dark mode' : 'Switch to light mode');
    });
    document.dispatchEvent(new Event('dc:render'));
  };
  updateTheme();
  document.querySelectorAll('[data-dc-theme-toggle]').forEach(button => button.addEventListener('click', () => {
    root.dataset.dcTheme = root.dataset.dcTheme === 'light' ? 'dark' : 'light';
    try { localStorage.setItem('dch-theme',root.dataset.dcTheme); } catch (_) {}
    updateTheme();
  }));
  // Preserve the demo hash when skipping navigation on a deep link.
  document.querySelector('.dc-skip-link').addEventListener('click', event => {
    event.preventDefault();
    document.querySelector('#main-content').focus({preventScroll:true});
    window.scrollTo(0,0);
  });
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
    // Initialisers should bind to the new copy, never the hidden record.
    clone.dispatchEvent(new Event('dc:detail',{bubbles:true}));
    dialog.showModal();
    dialog.querySelector('[data-dc-close]').focus();
  });
  if (dialog) {
    dialog.querySelector('[data-dc-close]').addEventListener('click', () => dialog.close());
    dialog.addEventListener('click', event => { if (event.target === dialog) {
      const rect = dialog.getBoundingClientRect();
      if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) dialog.close();
    }});
    dialog.addEventListener('close', () => {
      // A queued close from the previous record may arrive after Ctrl+K
      // has already reopened this shared dialog with a different body.
      if (dialog.open) return;
      dialog.querySelector('#dc-dialog-body').replaceChildren();
      if (opener?.isConnected && !document.activeElement.closest('main')) opener.focus();
    });
  }
  // Use the scope-aware URLs already emitted by each renderer. A search never
  // sends a query to a third party or opens a staff page automatically.
  const trigger = document.querySelector('[data-dc-search]');
  function openSearch() {
    if (dialog.open || document.querySelector('.dc-tour[open]')) return;
    const links = [...document.querySelectorAll('.dc-mobile-nav [data-dc-nav]')];
    // A link may also carry how many things wait behind it.
    const named = link => (link.querySelector('strong') || link).textContent.trim();
    const work = links.find(link => named(link) === 'Work items');
    if (!work) return;
    opener = trigger;
    const form = document.createElement('form');
    form.className = 'dc-jump';
    form.innerHTML = '<input type="search" aria-label="Search modules or work items" placeholder="Module, work item, ID or agent" maxlength="100"><div></div>';
    const input = form.querySelector('input'), results = form.querySelector('div');
    function filter() {
      results.replaceChildren();
      const q = input.value.trim();
      for (const link of links) {
        if (!named(link).toLowerCase().includes(q.toLowerCase())) continue;
        const copy = link.cloneNode(true);
        copy.removeAttribute('data-dc-nav');
        copy.removeAttribute('aria-current');
        results.append(copy);
      }
      if (!q) return;
      const search = document.createElement('a');
      search.className = 'dc-nav-link';
      search.textContent = 'Search work items for “' + q + '”';
      const url = new URL(work.href);
      if (url.hash) url.hash += (url.hash.includes('?') ? '&' : '?') + 'q=' + encodeURIComponent(q);
      else url.searchParams.set('q',q);
      search.href = url.href;
      results.append(search);
    }
    input.addEventListener('input', filter);
    form.addEventListener('submit', event => {
      event.preventDefault();
      results.querySelector('a')?.click();
    });
    filter();
    dialog.querySelector('#dc-dialog-title').textContent = 'Search workspace';
    dialog.querySelector('#dc-dialog-body').replaceChildren(form);
    dialog.showModal();
    input.focus();
  }
  trigger.addEventListener('click',openSearch);
  document.addEventListener('keydown', event => {
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
      event.preventDefault();
      openSearch();
    }
  });
  dialog.addEventListener('click', event => {
    if (event.target.closest('a') && !event.ctrlKey && !event.metaKey) {
      opener = null;
      dialog.close();
    }
  });
  // Close the small-screen menu when selecting an item or clicking outside.
  document.addEventListener('click', event => {
    document.querySelectorAll('.dc-mobile-menu[open]').forEach(menu => {
      if (!menu.contains(event.target) || event.target.closest('a')) menu.open = false;
    });
  });
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape') document.querySelectorAll('.dc-mobile-menu[open]').forEach(menu => { menu.open = false; menu.querySelector('summary').focus(); });
  });

  // A static contour drawing scales with the banner. It has no animation,
  // network dependency or meaning that would need a text equivalent.
  function contours() {
    const canvas = document.querySelector('.dc-banner canvas');
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    const w = canvas.clientWidth, h = canvas.clientHeight;
    const scale = Math.min(devicePixelRatio || 1, 2);
    canvas.width = w * scale;
    canvas.height = h * scale;
    ctx.scale(scale,scale);
    ctx.translate(w * .66,h * .38);
    ctx.rotate(-.29);
    ctx.scale(1.64,1);
    for (let level = 0; level < 54; level++) {
      ctx.beginPath();
      for (let i = 0; i <= 240; i++) {
        const a = i * Math.PI / 120;
        const radius = (14 + level * 6) * (1 + .17*Math.sin(3*a + .7) + .08*Math.cos(5*a - .1*level) + .034*Math.sin(8*a));
        ctx.lineTo(radius*Math.cos(a),radius*Math.sin(a));
      }
      ctx.closePath();
      ctx.lineWidth = level % 5 ? .65 : .95;
      ctx.strokeStyle = level % 5 ? 'rgba(153,184,232,.26)' : 'rgba(198,218,250,.39)';
      ctx.stroke();
    }
  }
  document.addEventListener('dc:render',contours);
  window.addEventListener('resize',contours);
  contours();
})();
