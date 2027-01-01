/* Closes a real key in this browser. What leaves it can only be opened by the server of the project: see dch_runner/keys.py. */
(() => {
  'use strict';
  const PIECE = 430, MARK = 16;
  const bytes = text => Uint8Array.from(atob(text), char => char.charCodeAt(0));
  const text = data => btoa(String.fromCharCode(...new Uint8Array(data)));

  async function close(half, project, name, value, hosts) {
    const key = await crypto.subtle.importKey('spki', bytes(half), {name: 'RSA-OAEP', hash: 'SHA-256'}, false, ['encrypt']);
    const coder = new TextEncoder(), data = coder.encode(JSON.stringify({hosts, value}));
    const mark = crypto.getRandomValues(new Uint8Array(MARK)), total = Math.ceil(data.length / PIECE), found = [];
    for (let number = 1; number <= total; number++) {
      const label = coder.encode(`${project}\n${name}\n${number}/${total}`);
      const piece = new Uint8Array([...mark, ...data.slice((number - 1) * PIECE, number * PIECE)]);
      found.push(text(await crypto.subtle.encrypt({name: 'RSA-OAEP', label}, key, piece)));
    }
    return found.join(',');
  }

  /* People paste whole addresses. Only the name of the place counts. */
  const places = words => [...new Set(words.toLowerCase().split(/[\s,;]+/).filter(Boolean).map(item => item.replace(/^https:\/\//, '').replace(/\/.*$/, '')))];

  document.addEventListener('submit', async event => {
    const form = event.target.closest?.('form[data-seal]');
    const real = form?.querySelector('[data-real]');
    if (!form || event.defaultPrevented) return;
    const wrong = form.querySelector('[data-wrong]'), hosts = places(form.querySelector('[data-hosts]').value), value = real.value.trim();
    const say = words => { wrong.textContent = words; wrong.hidden = !words; };
    say('');
    // The second time it goes on its way, with the key already closed.
    if (form.dataset.closed) { delete form.dataset.closed; return; }
    form.elements.sealed.value = '';
    if (!value) return;
    event.preventDefault();
    const button = event.submitter;
    if (value.length < 8 || new TextEncoder().encode(value).length > 4000) return say('A real key has between 8 and 4000 characters.');
    if (hosts.length > 5 || !hosts.every(item => /^([a-z0-9]([a-z0-9-]*[a-z0-9])?\.)+[a-z][a-z0-9-]*[a-z0-9](:[1-9][0-9]{0,4})?$/.test(item))) return say('Write up to 5 addresses such as api.example.com.');
    try {
      form.elements.sealed.value = await close(form.dataset.seal, form.dataset.project, form.elements.name.value.trim(), value, hosts);
    } catch {
      return say('This browser could not close the key, so nothing was sent. Try another one.');
    }
    real.value = '';
    form.dataset.closed = '1';
    setTimeout(() => form.requestSubmit(button));  // A browser can close it so fast that the first submission is not over yet.
  });
})();
