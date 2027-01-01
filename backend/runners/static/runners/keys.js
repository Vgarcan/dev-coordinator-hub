/* Closes a real key in this browser, and signs what is done with it. What leaves can only be opened by the server of the project, and
   the password never leaves. See dch_runner/keys.py, which does the same on the other side. */
(() => {
  'use strict';
  const PIECE = 430, MARK = 16, ROUNDS = 300000, coder = new TextEncoder();
  const bytes = text => Uint8Array.from(atob(text), char => char.charCodeAt(0));
  const text = data => btoa(String.fromCharCode(...new Uint8Array(data)));

  /* Each field goes with its length, so that two different orders never have the same signature. */
  const told = fields => new Uint8Array(fields.flatMap(field => { const data = coder.encode(field); return [...coder.encode(`${data.length}:`), ...data]; }));

  /* What signs, when the password is the one of that server. Its proof says that the half which closes comes from there. */
  async function enter(seal, password) {
    const [half, salt, proof] = seal.split('.');
    const typed = await crypto.subtle.importKey('raw', coder.encode(password.toLowerCase().replace(/[^a-z0-9]/g, '')), 'PBKDF2', false, ['deriveBits']);
    const key = await crypto.subtle.deriveBits({name: 'PBKDF2', hash: 'SHA-256', salt: bytes(salt), iterations: ROUNDS}, typed, 256);
    const signer = await crypto.subtle.importKey('raw', key, {name: 'HMAC', hash: 'SHA-256'}, false, ['sign', 'verify']);
    return await crypto.subtle.verify('HMAC', signer, bytes(proof), told(['half', half])) ? {signer, half} : null;
  }

  async function sign(signer, kind, ...fields) {
    const at = String(Math.floor(Date.now() / 1000)), mark = [...crypto.getRandomValues(new Uint8Array(16))].map(byte => byte.toString(16).padStart(2, '0')).join('');
    return `${at}.${mark}.${text(await crypto.subtle.sign('HMAC', signer, told([kind, at, mark, ...fields])))}`;
  }

  async function close(half, project, name, value, hosts) {
    const key = await crypto.subtle.importKey('spki', bytes(half), {name: 'RSA-OAEP', hash: 'SHA-256'}, false, ['encrypt']);
    const data = coder.encode(JSON.stringify({hosts, value}));
    const mark = crypto.getRandomValues(new Uint8Array(MARK)), total = Math.ceil(data.length / PIECE), found = [];
    for (let number = 1; number <= total; number++) {
      const label = coder.encode(`${project}\n${name}\n${number}/${total}`);
      const piece = new Uint8Array([...mark, ...data.slice((number - 1) * PIECE, number * PIECE)]);
      found.push(text(await crypto.subtle.encrypt({name: 'RSA-OAEP', label}, key, piece)));
    }
    return found;
  }

  /* People paste whole addresses. Only the name of the place counts. */
  const places = words => [...new Set(words.toLowerCase().split(/[\s,;]+/).filter(Boolean).map(item => item.replace(/^https:\/\//, '').replace(/\/.*$/, '')))];

  /* Fills in the hidden fields of a form. Returns what is wrong, if something is. */
  const work = {
    async key(form, word) {
      const hosts = places(form.querySelector('[data-hosts]').value), real = form.querySelector('[data-real]'), value = real.value.trim();
      const project = form.dataset.project, name = form.elements.name.value.trim();
      if (value.length < 8 || coder.encode(value).length > 4000) return 'A real key has between 8 and 4000 characters.';
      if (hosts.length > 5 || !hosts.every(item => /^([a-z0-9]([a-z0-9-]*[a-z0-9])?\.)+[a-z][a-z0-9-]*[a-z0-9](:[1-9][0-9]{0,4})?$/.test(item))) return 'Write up to 5 addresses such as api.example.com.';
      const own = await enter(form.dataset.seal, word);
      if (!own) return 'That is not the keys password of this server. Nothing was sent.';
      const sealed = await close(own.half, project, name, value, hosts);
      form.elements.proof.value = await sign(own.signer, 'key', project, name, ...sealed);
      form.elements.sealed.value = sealed.join(',');
      real.value = '';
    },
    async check(form, word, button) {
      const seen = JSON.parse(form.elements.order.value), chosen = form.elements.change.selectedOptions[0], commit = chosen.value || seen.commit;
      const own = await enter(form.dataset.seal, word);
      if (!own) return 'That is not the keys password of this server. Nothing was sent.';
      form.elements.proof.value = await sign(own.signer, 'check', seen.project, chosen.dataset.branch || '', commit, seen.command, ...seen.given.flat());
      // The question that follows shows all of it: somebody could have changed what this page was given.
      button.dataset.confirm = [`Runs: ${seen.command}`, `On: ${chosen.textContent.trim()} (${commit.slice(0, 12)})`,
        seen.given.length ? `With these test values:\n${seen.given.map(([name, value]) => `${name} = ${value}`).join('\n')}` : 'With no test values.',
        'The code of the project receives the real keys. If you chose a change, read it whole first: an agent wrote it.'].join('\n\n');
    },
  };

  document.addEventListener('submit', async event => {
    const form = event.target.closest?.('form[data-sign]');
    const field = form?.querySelector('[data-word]');
    if (!field || event.defaultPrevented) return;
    // Once signed it goes on its way, and a question may come first. A key is only signed when there is one.
    if (form.elements.proof.value || (form.dataset.sign === 'key' && !form.querySelector('[data-real]').value.trim())) return;
    event.preventDefault();
    if (form.dataset.busy) return;
    const button = event.submitter, wrong = form.querySelector('[data-wrong]');
    const say = words => { wrong.textContent = words; wrong.hidden = !words; };
    say('');
    if (!field.value.trim()) return say('Type the keys password. Your server gives it with dch-runner keys.');
    form.dataset.busy = '1';
    let problem;
    try {
      problem = await work[form.dataset.sign](form, field.value, button);
    } catch {
      problem = 'This browser could not sign it, so nothing was sent. Try another one.';
    }
    delete form.dataset.busy;
    if (problem) return say(problem);
    field.value = '';
    setTimeout(() => form.requestSubmit(button));  // It can be so fast that the first submission is not over yet.
  });

  // What was signed is exactly what was on the screen. After any change, or a no, it has to be signed again.
  for (const change of ['input', 'dc-cancelled']) document.addEventListener(change, event => {
    const form = event.target.closest?.('form[data-sign]');
    if (form?.elements.proof) form.elements.proof.value = '';
  });
})();
