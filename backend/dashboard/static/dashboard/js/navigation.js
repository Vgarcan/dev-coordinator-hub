/* AJAX for Django read-only views. Server routes remain canonical and enforce
   authentication. Full document responses keep no-JavaScript navigation intact. */
(() => {
  'use strict';
  const main = document.querySelector('#main-content');
  if (!main || !document.body.hasAttribute('data-dc-django')) return;
  let controller;
  const loadStatus = document.querySelector('#dc-load-status');
  const allowed = new Set(Array.from(document.querySelectorAll('a[data-dc-nav]'), a => new URL(a.href).pathname));
  const isInternal = url => url.origin === location.origin && allowed.has(url.pathname);
  async function navigate(url, push = true) {
    if (!isInternal(url)) { location.assign(url.href); return; }
    // Cancel stale requests to prevent out-of-order rendering on rapid taps.
    controller?.abort();
    const current = new AbortController(); controller = current;
    main.setAttribute('aria-busy','true'); loadStatus.hidden = false;
    main.querySelector('.dc-error')?.remove();
    try {
      const response = await fetch(url.href,{signal:current.signal,credentials:'same-origin',cache:'no-store',headers:{'X-Requested-With':'XMLHttpRequest','Accept':'text/html'}});
      if (current.signal.aborted) return;
      // Staff-only inventory may be redirected to Django Admin. Never insert the login page into the workspace.
      if (response.redirected || !isInternal(new URL(response.url))) { location.assign(response.url); return; }
      if (!response.ok) throw new Error('HTTP ' + response.status);
      const page = new DOMParser().parseFromString(await response.text(),'text/html');
      if (current.signal.aborted) return;
      const incoming = page.querySelector('#main-content');
      if (!incoming || !page.body.hasAttribute('data-dc-django')) throw new Error('Unexpected page');
      if (incoming.querySelector('script,iframe,object,embed')) throw new Error('Unexpected active content');
      main.replaceChildren(...Array.from(incoming.childNodes, node => document.importNode(node,true)));
      document.title = page.title;
      if (push) history.pushState({workspace:true},'',url.href);
      // Refresh scope-aware URLs without replacing the persistent navigation shell.
      const selector = '.dc-topbar [data-dc-nav], .dc-bottom-nav [data-dc-nav], .dc-brand';
      const navLinks = page.querySelectorAll(selector);
      document.querySelectorAll(selector).forEach((link,index) => {
        const next = navLinks[index];
        if (!next) return;
        const destination = new URL(next.getAttribute('href'),url.href);
        if (!isInternal(destination)) return;
        link.href = destination.href;
        if (next.hasAttribute('aria-current')) link.setAttribute('aria-current','page');
        else link.removeAttribute('aria-current');
      });
      document.dispatchEvent(new Event('dc:render'));
      document.querySelector('#dc-detail-dialog')?.close();
      window.scrollTo(0,0);
      main.focus({preventScroll:true});
    } catch (error) {
      if (current.signal.aborted) return;
      const box = document.createElement('div'); box.className = 'dc-error'; box.setAttribute('role','alert');
      const message = document.createTextNode('Could not load this view. ');
      const retry = document.createElement('a'); retry.href = url.href; retry.textContent = 'Open normally';
      retry.dataset.dcNormal = 'true'; box.append(message,retry); main.prepend(box);
    } finally {
      if (controller === current) { main.removeAttribute('aria-busy'); loadStatus.hidden = true; }
    }
  }
  document.addEventListener('click',event => {
    const link = event.target.closest('a[href]');
    if (!link || event.defaultPrevented || event.button !== 0 || event.ctrlKey || event.metaKey || event.altKey || event.shiftKey || link.target || link.hasAttribute('download') || link.dataset.dcNormal) return;
    const url = new URL(link.href);
    if (!isInternal(url) || url.hash) return;
    event.preventDefault(); navigate(url);
  });
  document.addEventListener('submit',event => {
    const form = event.target;
    if (!form.matches('form[data-dc-filter]') || form.method.toLowerCase() !== 'get') return;
    const url = new URL(form.action); if (!isInternal(url)) return;
    event.preventDefault(); url.search = new URLSearchParams(new FormData(form)).toString(); navigate(url);
  });
  document.addEventListener('change',event => {
    if (event.target.id === 'project-scope') event.target.form.requestSubmit();
    // A story belongs to exactly one project. Drop it if the user changes project.
    if (event.target.id === 'task-project') {
      const story = event.target.form.elements.namedItem('story');
      if (story) story.value = '';
    }
  });
  window.addEventListener('popstate', () => navigate(new URL(location.href),false));
})();
