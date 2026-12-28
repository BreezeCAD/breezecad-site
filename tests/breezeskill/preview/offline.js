// Bump the version with any asset change. Keep an open editor on its own
// version until its tabs close and the browser activates the next worker.
const prefix = 'breezecad-editor:' + self.registration.scope + ':';
const cacheName = prefix + '14';
const assets = new Set([
  './', './commands.html', './archive.js', './breeze-cad/SKILL.md', './preview.css', './preview.js', './viewport.js',
  './kernel-worker.js', './runtime/breezecad-web.mjs', './runtime/breezecad-web.wasm.gz',
  './runtime/bracket.bzc', '../assets/mark.svg', '../assets/fonts/IBMPlexSans-Regular.woff',
  '../favicon.svg'
].map(path => new URL(path, self.registration.scope).href));

self.addEventListener('install', event => {
  // addAll commits the entire set or none of it. Never cache user documents.
  // URLs are stable across releases. Revalidate even a fresh HTTP cache entry.
  const requests = Array.from(assets, url => new Request(url, {
    mode: 'same-origin', redirect: 'error', cache: 'no-cache'
  }));
  event.waitUntil(caches.open(cacheName).then(cache => cache.addAll(requests)));
});

self.addEventListener('activate', event => {
  event.waitUntil(caches.keys().then(keys => Promise.all(keys
    .filter(key => key.startsWith(prefix) && key !== cacheName)
    .map(key => caches.delete(key))))
    // The first tab must also be able to restart its kernel while offline.
    .then(() => self.clients.claim()));
});

// An active registration can outlive individual Cache Storage entries.
self.addEventListener('message', event => {
  const port = event.ports[0];
  if (event.data !== 'offline-ready' || !port) return;
  event.waitUntil(caches.open(cacheName).then(cache => cache.keys()).then(keys => {
    const urls = new Set(keys.map(request => request.url));
    port.postMessage(Array.from(assets).every(url => urls.has(url)));
  }).catch(() => port.postMessage(false)));
});

self.addEventListener('fetch', event => {
  const request = event.request;
  if (request.method !== 'GET' || !assets.has(request.url)) return;
  event.respondWith(caches.match(request, { cacheName })
    .catch(() => undefined)
    .then(hit => hit || fetch(request)));
});
