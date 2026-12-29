// Buynder's service worker. Deliberately tiny:
//  - It keeps ONE file, /offline.html, and shows it only when a page load fails because there is no network.
//  - It never stores pages, prices, API replies, logins or private data. Every other request (the API,
//    pictures, scripts, styles) goes straight to the network as if this file did not exist.
//  - Page loads always ask the network first, so a new deploy shows up on the next open, with no reinstall.
//  - /sw.js itself is served "no-cache" by Caddy, so a changed version of this file is picked up at once.
// Bump VERSION only when this file's behaviour or /offline.html changes.
const VERSION = 'buynder-offline-v1'

self.addEventListener('install', event => {
  event.waitUntil(caches.open(VERSION).then(cache => cache.add(new Request('/offline.html', { cache: 'reload' }))))
  self.skipWaiting()
})

self.addEventListener('activate', event => {
  event.waitUntil(
    caches.keys()
      .then(names => Promise.all(names.filter(n => n !== VERSION).map(n => caches.delete(n))))
      .then(() => self.clients.claim()),
  )
})

self.addEventListener('fetch', event => {
  const req = event.request
  // Only page loads (address-bar / link navigations) from our own site. Nothing else is touched.
  if (req.mode !== 'navigate' || req.method !== 'GET' || new URL(req.url).origin !== self.location.origin) return
  event.respondWith(fetch(req).catch(() => caches.match('/offline.html')))
})
