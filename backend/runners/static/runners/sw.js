/* Shows the notices Office sends to this browser, also when no page is open. It keeps no copy of any page. */
'use strict';
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', event => event.waitUntil(self.clients.claim()));

const pages = () => self.clients.matchAll({type: 'window', includeUncontrolled: true});

self.addEventListener('push', event => {
  let data = {};
  try { data = event.data.json(); } catch { /* A notice without words still says that something happened. */ }
  event.waitUntil((async () => {
    // With the site in sight, the page plays the sound of the project. Otherwise the device plays its own.
    if (self.navigator.setAppBadge && data.count) self.navigator.setAppBadge(data.count).catch(() => {});
    const seen = (await pages()).filter(page => page.visibilityState === 'visible');
    seen.forEach(page => page.postMessage({office: 'alert', tone: data.tone}));
    await self.registration.showNotification(data.title || 'Dev Office', {
      body: data.body || 'Something needs you.', tag: data.tag || 'office', renotify: true, silent: seen.length > 0 || data.tone === 'none',
      icon: data.icon || '/static/runners/icon-192.png', data: {url: data.url || '/'}});
  })());
});

self.addEventListener('notificationclick', event => {
  event.notification.close();
  const url = new URL(event.notification.data.url, self.location.origin);
  if (url.origin !== self.location.origin) return;
  event.waitUntil((async () => {
    const [page] = await pages();
    if (!page) { await self.clients.openWindow(url.href); return; }
    await page.focus();
    page.postMessage({office: 'open', url: url.href});
  })());
});
