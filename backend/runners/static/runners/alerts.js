/* Turns notifications on in this browser and plays the sound of each project while the site is open. */
(() => {
  'use strict';
  const able = 'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window;
  // Each sound is a list of [frequency, start, length] in hertz and seconds.
  const TONES = {
    soft: [[523, 0, .35]], bell: [[1047, 0, .9], [2093, 0, .4]], two: [[587, 0, .18], [784, .2, .3]],
    low: [[262, 0, .3], [196, .25, .45]], bright: [[784, 0, .12], [988, .13, .12], [1175, .26, .3]],
  };
  let audio;
  // Browsers only allow sound after the first tap or key on the page.
  for (const kind of ['pointerdown', 'keydown']) document.addEventListener(kind, () => {
    audio ||= new AudioContext();
    if (audio.state === 'suspended') audio.resume();
  }, {capture: true});

  function play(tone) {
    if (!TONES[tone] || !audio) return;
    for (const [frequency, start, length] of TONES[tone]) {
      const at = audio.currentTime + start, note = audio.createOscillator(), volume = audio.createGain();
      note.type = 'sine';
      note.frequency.value = frequency;
      volume.gain.setValueAtTime(0, at);
      volume.gain.linearRampToValueAtTime(.22, at + .015);
      volume.gain.exponentialRampToValueAtTime(.001, at + length);
      note.connect(volume).connect(audio.destination);
      note.start(at);
      note.stop(at + length + .05);
    }
  }

  const bytes = text => Uint8Array.from(atob(text.replace(/-/g, '+').replace(/_/g, '/')), char => char.charCodeAt(0));
  const text = buffer => btoa(String.fromCharCode(...new Uint8Array(buffer))).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
  const current = async () => able ? (await (await navigator.serviceWorker.getRegistration('/'))?.pushManager.getSubscription()) || null : null;

  async function mark(address) {
    const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(address));
    return [...new Uint8Array(digest)].map(byte => byte.toString(16).padStart(2, '0')).join('').slice(0, 16);
  }

  /* Say in Settings how this browser stands. The page works without this file: it then only lists the devices. */
  async function show() {
    const box = document.querySelector('[data-alerts-state]');
    if (!box) return;
    const button = document.querySelector('[data-alerts-on]');
    document.querySelectorAll('[data-tone-play]').forEach(item => { item.hidden = false; });
    const say = (words, offer) => { if (box.isConnected) { box.textContent = words; button.hidden = !offer; } };
    if (!able) {
      const apple = /iPhone|iPad/.test(navigator.userAgent) || navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1;
      say(apple ? 'On an iPhone or iPad, first add this site to the Home Screen: Share, then Add to Home Screen. Open it from there and come back here.'
        : 'This browser cannot receive notifications.', false);
      return;
    }
    if (Notification.permission === 'denied') { say('This browser is blocking notifications from this site. Allow them in its settings and reload.', false); return; }
    const subscription = await current();
    const row = subscription && document.querySelector(`[data-device="${await mark(subscription.endpoint)}"]`);
    if (row) row.hidden = false;
    say(row ? 'On in this browser.' : 'Off in this browser.', !row);
  }

  async function turnOn(button) {
    const form = button.closest('form'), box = document.querySelector('[data-alerts-state]');
    button.disabled = true;
    try {
      if (await Notification.requestPermission() !== 'granted') { await show(); return; }
      await navigator.serviceWorker.register('/sw.js');
      const registration = await navigator.serviceWorker.ready;
      // One made with an earlier key would be refused.
      await (await registration.pushManager.getSubscription())?.unsubscribe();
      const subscription = await registration.pushManager.subscribe({userVisibleOnly: true, applicationServerKey: bytes(form.dataset.key)});
      form.elements.endpoint.value = subscription.endpoint;
      form.elements.p256dh.value = text(subscription.getKey('p256dh'));
      form.elements.auth.value = text(subscription.getKey('auth'));
      form.requestSubmit();
    } catch (error) {
      box.textContent = 'This browser could not turn them on: ' + error.message;
    } finally { button.disabled = false; }
  }

  document.addEventListener('click', event => {
    const on = event.target.closest('[data-alerts-on]');
    if (on) turnOn(on);
    const listen = event.target.closest('[data-tone-play]');
    if (listen) play(document.getElementById(listen.dataset.tonePlay).value);
  });
  if (able) navigator.serviceWorker.addEventListener('message', event => {
    if (event.data?.office === 'alert') play(event.data.tone);
    if (event.data?.office === 'open' && new URL(event.data.url).origin === location.origin) location.assign(event.data.url);
  });
  document.addEventListener('dc:render', show);
  show();
})();
