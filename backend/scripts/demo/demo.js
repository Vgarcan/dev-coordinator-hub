/* Only in the public demo. A form would save something, so here it only says that this is a demo. */
(() => {
  'use strict';
  let note, timer;
  function say(text) {
    if (!note) {
      note = document.createElement('div');
      note.className = 'dc-demo-said';
      note.setAttribute('role', 'status');
      document.body.append(note);
    }
    note.textContent = text;
    note.hidden = false;
    clearTimeout(timer);
    timer = setTimeout(() => { note.hidden = true; }, 5000);
  }
  // Before the page's own scripts see it. Dialogs still close as usual.
  window.addEventListener('submit', event => {
    const form = event.target;
    if (form.method === 'dialog') return;
    event.preventDefault();
    event.stopImmediatePropagation();
    say(form.method === 'get' ? 'Searching and filtering work in your own Office. The demo has only the pages you can reach by links.'
      : 'This is a demo with invented data, so nothing is saved. In your own Office this would be done.');
  }, true);
})();
