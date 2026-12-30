/* Refresh an open job in place. A finished job or an ended session reloads the page. */
(() => {
  'use strict';
  const timer = setInterval(async () => {
    if (document.hidden) return;
    try {
      const response = await fetch(location.href, {credentials: 'same-origin', cache: 'no-store'});
      if (response.redirected || !response.ok) { clearInterval(timer); location.reload(); return; }
      const page = new DOMParser().parseFromString(await response.text(), 'text/html');
      const next = page.querySelector('#job-live');
      if (!next || !next.hasAttribute('data-open')) { clearInterval(timer); location.reload(); return; }
      document.querySelector('#job-live').replaceWith(document.importNode(next, true));
    } catch { /* The network dropped. The next tick tries again. */ }
  }, 3000);
})();
