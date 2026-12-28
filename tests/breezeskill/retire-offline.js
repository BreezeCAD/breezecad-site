// Rollback only. Serve THIS file at /preview/offline.js on the same origin.
// Leave existing clients alone until they close so unsaved documents survive.
self.addEventListener('activate', event => {
  const prefix = 'breezecad-editor:' + self.registration.scope + ':';
  event.waitUntil((async () => {
    const keys = await caches.keys();
    await Promise.all(keys.filter(key => key.startsWith(prefix)).map(key => caches.delete(key)));
    await self.registration.unregister();
  })());
});
