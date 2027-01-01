/* Links, filters and buttons of the private site without reloading the page.
   The server answers every address and form with a full page, so all of it also works without this file. */
(() => {
  'use strict';
  const main = document.querySelector('#main-content');
  if (!main || !document.body.hasAttribute('data-dc-django')) return;
  const status = document.querySelector('#dc-load-status');
  const all = (selector, scope = document) => [...scope.querySelectorAll(selector)];
  const store = {
    get(key) { try { return sessionStorage.getItem(key) || ''; } catch { return ''; } },
    set(key, value) { try { value ? sessionStorage.setItem(key, value) : sessionStorage.removeItem(key); } catch { /* Private mode */ } },
  };
  let controller;
  let timer;

  /* Only pages of this workspace are inserted. Sign-in, files and Django Admin open normally. */
  async function read(url, options = {}) {
    const response = await fetch(url, {credentials: 'same-origin', cache: 'no-store', headers: {Accept: 'text/html'}, ...options});
    const text = await response.text();
    const page = new DOMParser().parseFromString(text, 'text/html');
    const incoming = page.querySelector('#main-content');
    const usable = response.ok && incoming && page.body.hasAttribute('data-dc-django') && !incoming.querySelector('script,iframe,object,embed');
    return {response, page, incoming: usable ? incoming : null};
  }

  function show({page, incoming}) {
    main.replaceChildren(...[...incoming.childNodes].map(node => document.importNode(node, true)));
    count(page);
    // The menus carry the chosen project and the current section.
    for (const selector of ['.dc-brand', '.dc-desktop-nav', '.dc-mobile-nav', '.dc-bottom-nav']) {
      const fresh = page.querySelector(selector);
      if (fresh) document.querySelector(selector).replaceWith(document.importNode(fresh, true));
    }
    document.querySelector('#dc-detail-dialog')?.close();
    prepare();
  }

  /* The numbers on buttons and tabs, the one in the title and the one on the icon of the installed site. */
  function count(page) {
    document.title = page.title;
    for (const old of all('[data-badge]')) {
      const fresh = page.querySelector(`[data-badge="${old.dataset.badge}"]`);
      if (fresh && old.outerHTML !== fresh.outerHTML) old.replaceWith(document.importNode(fresh, true));
    }
    for (const name of ['needs', 'scope']) document.body.dataset[name] = page.body.dataset[name];
    icon();
  }
  function icon() {
    const number = Number(document.body.dataset.needs);
    (number ? navigator.setAppBadge?.(number) : navigator.clearAppBadge?.())?.catch(() => { /* Not installed */ });
  }

  /* An answer read inside a list, or beside it, is no longer new. */
  async function opened(item) {
    const address = item.dataset.read, token = document.querySelector('[name=csrfmiddlewaretoken]')?.value;
    if (!address || !token) return;
    delete item.dataset.read;
    try { await fetch(address, {method: 'POST', credentials: 'same-origin', headers: {'X-CSRFToken': token}}); again(100); } catch { /* It stays as new. */ }
  }
  document.addEventListener('toggle', event => { if (event.target.open && event.target.dataset?.read) opened(event.target); }, true);

  function fail(text, address) {
    main.querySelector('.dc-error')?.remove();
    const box = document.createElement('div');
    box.className = 'dc-error';
    box.setAttribute('role', 'alert');
    box.append(text + ' ');
    if (address) {
      const link = document.createElement('a');
      link.href = address; link.textContent = 'Open it anyway'; link.dataset.dcNormal = '';
      box.append(link);
    }
    main.prepend(box);
    window.scrollTo(0, 0);
  }

  async function navigate(url, push = true, stay = false) {
    // A second tap cancels the first, so answers never arrive out of order.
    controller?.abort();
    const current = controller = new AbortController();
    main.setAttribute('aria-busy', 'true'); status.hidden = false;
    try {
      const result = await read(url.href, {signal: current.signal});
      if (current.signal.aborted) return;
      if (!result.incoming) { location.assign(url.href); return; }
      const address = result.response.url + url.hash;
      if (push) history.pushState({}, '', address);
      show(result);
      const target = url.hash ? document.getElementById(url.hash.slice(1)) : null;
      const reader = target?.closest('.rn-reader');
      if (!stay) target ? target.scrollIntoView() : window.scrollTo(0, 0);
      else if (reader) reader.scrollTop = target.getBoundingClientRect().top - reader.getBoundingClientRect().top;
      main.focus({preventScroll: true});
    } catch {
      if (!current.signal.aborted) fail('This could not be loaded. Check your connection.', url.href);
    } finally {
      if (controller === current) { main.removeAttribute('aria-busy'); status.hidden = true; }
    }
  }

  async function send(form, button) {
    if (form.dataset.sent) return;
    form.dataset.sent = '1';
    controller?.abort();
    // It always reaches the server. Going somewhere else meanwhile only means that its answer is not shown.
    const current = controller = new AbortController();
    clearTimeout(timer);
    main.setAttribute('aria-busy', 'true'); status.hidden = false;
    const data = new FormData(form, button);
    const before = location.pathname + location.search;
    const height = window.scrollY;
    try {
      const result = await read(form.action, {method: 'POST', body: data});
      if (!result.incoming) {
        // The session ended, or the server refused. What was typed stays in this tab.
        if (result.response.ok) location.assign(result.response.url);
        else fail('The server did not accept it. Nothing was changed.', location.href);
        return;
      }
      const url = new URL(result.response.url);
      const same = url.pathname + url.search === before;
      if (!same && !current.signal.aborted) history.pushState({}, '', url.href);
      // Accepted: a comment or an answer is no longer a draft. A summary does not use what was typed.
      if (button?.value !== 'card' && !result.incoming.querySelector('[role=alert]')) {
        all('[data-draft]', form).forEach(field => store.set('draft:' + field.dataset.draft, ''));
      }
      if (current.signal.aborted) return;
      show(result);
      // An action on a list leaves you where you were, with its result in sight.
      window.scrollTo(0, same ? height : 0);
      if (form.id === 'reply') document.getElementById('reply')?.scrollIntoView({block: 'nearest'});
      main.focus({preventScroll: true});
    } catch {
      fail('There is no connection. It may or may not have arrived: look in Work items before repeating it.', location.href);
    } finally {
      delete form.dataset.sent;
      if (controller === current) { main.removeAttribute('aria-busy'); status.hidden = true; }
      again();
    }
  }

  /* A button with data-confirm explains itself first. */
  function confirmFirst(form, button) {
    const dialog = document.querySelector('#dc-detail-dialog');
    const box = document.createElement('div');
    box.className = 'dc-record-detail';
    const text = document.createElement('p');
    text.textContent = button.dataset.confirm;
    const row = document.createElement('div');
    row.className = 'dc-filter-actions';
    const yes = document.createElement('button'), no = document.createElement('button');
    yes.type = no.type = 'button';
    yes.className = 'dc-button dc-button-primary'; no.className = 'dc-button';
    yes.textContent = button.textContent.trim(); no.textContent = 'Cancel';
    no.addEventListener('click', () => { dialog.close(); button.focus(); });
    let agreed = false;
    yes.addEventListener('click', () => { agreed = true; dialog.close(); send(form, button); });
    dialog.addEventListener('close', () => { if (!agreed) form.dispatchEvent(new CustomEvent('dc-cancelled', {bubbles: true})); }, {once: true});
    row.append(yes, no);
    box.append(text, row);
    dialog.querySelector('#dc-dialog-title').textContent = button.dataset.title;
    dialog.querySelector('#dc-dialog-body').replaceChildren(box);
    dialog.showModal();
    no.focus();
  }

  document.addEventListener('click', event => {
    const link = event.target.closest('a[href]');
    if (link && !event.defaultPrevented && event.button === 0 && !event.ctrlKey && !event.metaKey && !event.altKey && !event.shiftKey &&
        !link.target && !link.hasAttribute('download') && link.dataset.dcNormal === undefined) {
      const url = new URL(link.href);
      if (url.origin !== location.origin || /^\/(admin|accounts|private|static)\//.test(url.pathname)) return;
      if (url.hash && url.pathname + url.search === location.pathname + location.search) return;
      event.preventDefault();
      // A list beside what it opens stays where it was. On a phone each one takes the whole screen.
      navigate(url, true, link.dataset.dcStay !== undefined && matchMedia('(min-width:861px)').matches);
      return;
    }
    const idea = event.target.closest('[data-idea]');
    if (idea) {
      const text = idea.closest('form').querySelector('textarea');
      const ideas = all('[data-idea]', idea.parentElement).map(item => item.dataset.idea);
      // Never replace words the person wrote. An idea goes below them.
      const own = text.value.trim() && !ideas.includes(text.value.trim());
      text.value = own ? text.value.trimEnd() + '\n\n' + idea.dataset.idea : idea.dataset.idea;
      text.dispatchEvent(new Event('input', {bubbles: true}));
      // Offer the agent made for this kind of work, unless the person already picked one.
      const agents = idea.closest('form').querySelector('[name=agent]');
      const suited = agents && !agents.dataset.picked && all('option', agents).find(item => item.dataset.role === idea.dataset.role);
      if (suited) agents.value = suited.value;
      text.focus();
    }
    // A usual order of work: put the agent made for each part in its place.
    const recipe = event.target.closest('[data-recipe]');
    if (recipe) {
      const order = recipe.dataset.recipe.split(',');
      all('select[name^=step]', recipe.closest('form')).forEach((turn, index) => {
        turn.value = all('option', turn).find(item => order[index] && item.dataset.role === order[index])?.value || '';
      });
    }
    const copy = event.target.closest('[data-copy]');
    if (copy) navigator.clipboard.writeText(document.getElementById(copy.dataset.copy).innerText.trim())
      .then(() => { copy.textContent = 'Copied'; }, () => { copy.textContent = 'Could not copy'; });
  });

  document.addEventListener('submit', event => {
    const form = event.target;
    if (event.defaultPrevented || form.method === 'dialog') return;
    const button = event.submitter;
    if (form.method === 'get') {
      if (!form.hasAttribute('data-dc-filter')) return;
      event.preventDefault();
      const url = new URL(form.action);
      url.search = new URLSearchParams([...new FormData(form)].filter(([, value]) => value)).toString();
      navigate(url);
    } else if (!/^\/(admin|accounts|private)\//.test(new URL(form.action).pathname)) {
      event.preventDefault();
      button?.dataset.confirm ? confirmFirst(form, button) : send(form, button);
    }
  });

  document.addEventListener('change', event => {
    if (event.target.name === 'agent') event.target.dataset.picked = '1';
    if (event.target.id === 'project-scope') event.target.form.requestSubmit();
  });
  document.addEventListener('input', event => {
    if (event.target.dataset.draft) store.set('draft:' + event.target.dataset.draft, event.target.value);
  });
  window.addEventListener('popstate', () => navigate(new URL(location.href), false));

  /* Regions marked data-live refresh by themselves, unless someone is using them. */
  /* What the server sent, without what this page added: icons, open answers and the form token. */
  function plain(node) {
    const copy = node.cloneNode(true);
    all('[data-glyph]', copy).forEach(icon => icon.replaceChildren());
    all('details', copy).forEach(item => { item.open = false; });
    all('[data-previews]', copy).forEach(row => { row.replaceChildren(); });
    all('[data-copy], [data-idea], [data-recipe]', copy).forEach(button => { button.hidden = true; });
    all('[name=csrfmiddlewaretoken]', copy).forEach(token => token.setAttribute('value', ''));
    return copy.outerHTML;
  }
  async function refresh() {
    const regions = all('[data-live]', main);
    if (!document.hidden && !main.hasAttribute('aria-busy') && !document.querySelector('dialog[open], :popover-open')) {
      const address = location.href;
      try {
        const {response, page, incoming} = await read(address);
        if (location.href !== address || main.hasAttribute('aria-busy') || document.querySelector('dialog[open]')) { again(); return; }
        if (!incoming) {
          if (response.redirected || response.status === 403) { fail('Your session has expired. What you were writing is still saved in this tab.', address); return; }
        } else if (page.body.dataset.scope !== document.body.dataset.scope) {
          show({page, incoming});  // Another project was chosen in another window.
        } else {
          let changed = false;
          for (const old of regions) {
            const fresh = page.getElementById(old.id);
            // What someone is writing or has just attached is never taken away.
            if (!fresh || !old.isConnected || all('input[type=file]', old).some(item => item.files.length) || old.contains(document.activeElement) && document.activeElement.matches('input, select, textarea')) continue;
            if (plain(old) === plain(fresh)) continue;
            all('details[id][open]', old).forEach(item => { const same = page.getElementById(item.id); if (same) same.open = true; });
            old.replaceWith(document.importNode(fresh, true));
            changed = true;
          }
          count(page);
          if (changed) settle();
        }
      } catch { /* The network dropped. The next turn tries again. */ }
    }
    again();
  }
  function again(wait) {
    clearTimeout(timer);
    timer = setTimeout(refresh, wait || (main.querySelector('[data-live][data-soon]') ? 1000 : main.querySelector('[data-live][data-open]') ? 4000 : 20000));
  }
  // Coming back to the phone shows what happened meanwhile.
  document.addEventListener('visibilitychange', () => { if (!document.hidden) again(100); });

  /* After any change in the page: icons, drafts and the buttons that need this file. */
  function settle() {
    all('[data-copy][hidden], [data-idea][hidden], [data-recipe][hidden]', main).forEach(button => { button.hidden = false; });
    all('[data-draft]', main).forEach(field => { if (!field.value) field.value = store.get('draft:' + field.dataset.draft); });
    document.dispatchEvent(new Event('dc:render'));
  }
  function prepare() {
    settle(); again(); icon();
    all('[data-read]:not(details)', main).filter(item => item.offsetParent).forEach(opened);
  }
  prepare();
})();
