const CACHE_NAME = 'notas-pwa-v12';
const STATIC_ASSETS = [
  '/',
  '/tree',
  '/manifest.json',
  '/static/manifest.json',
  '/static/css/style.css?v=6',
  '/static/css/tree.css?v=8',
  '/static/css/org.css?v=5',
  '/static/js/app.js?v=6',
  '/static/js/tree.js?v=7',
  '/static/js/editor.js?v=6',
  '/static/icons/icon-192x192.png',
  '/static/icons/icon-maskable-192x192.png',
  '/static/icons/icon-512x512.png',
  '/static/icons/icon-maskable-512x512.png',
  '/static/icons/icon.svg',
  '/static/icons/apple-touch-icon.png'
];

// Install: Pre-cache core app shell safely
self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then(async (cache) => {
      for (const asset of STATIC_ASSETS) {
        try {
          await cache.add(asset);
        } catch (err) {
          console.warn('PWA: Error caching asset', asset, err);
        }
      }
    }).then(() => self.skipWaiting())
  );
});

// Activate: Clean up older caches
self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) => {
      return Promise.all(
        keys.map((key) => {
          if (key !== CACHE_NAME) {
            console.log('PWA: Deleting old cache', key);
            return caches.delete(key);
          }
        })
      );
    }).then(() => self.clients.claim())
  );
});

// Fetch: Strategy depending on request type
self.addEventListener('fetch', (event) => {
  const request = event.request;

  // Only handle GET requests
  if (request.method !== 'GET') {
    return;
  }

  const url = new URL(request.url);

  // Ignore external origins
  if (url.origin !== self.location.origin) {
    return;
  }

  // Navigation requests (HTML pages): Network First, Fallback to Cache
  if (request.mode === 'navigate') {
    event.respondWith(
      fetch(request)
        .then((response) => {
          if (response && response.status === 200) {
            const clone = response.clone();
            caches.open(CACHE_NAME).then((cache) => cache.put(request, clone));
          }
          return response;
        })
        .catch(async () => {
          const cachedResponse = await caches.match(request);
          if (cachedResponse) {
            return cachedResponse;
          }
          const treeResponse = await caches.match('/tree');
          if (treeResponse) {
            return treeResponse;
          }
          return caches.match('/');
        })
    );
    return;
  }

  // Scripts and Styles: Network First (guarantees latest code, fallbacks to cache offline)
  if (request.destination === 'style' || request.destination === 'script') {
    event.respondWith(
      fetch(request)
        .then((response) => {
          if (response && response.status === 200) {
            const clone = response.clone();
            caches.open(CACHE_NAME).then((cache) => cache.put(request, clone));
          }
          return response;
        })
        .catch(() => caches.match(request))
    );
    return;
  }

  // Images and Fonts: Cache First, fallback to network
  if (request.destination === 'image' || request.destination === 'font') {
    event.respondWith(
      caches.match(request).then((cachedResponse) => {
        if (cachedResponse) return cachedResponse;
        return fetch(request).then((networkResponse) => {
          if (networkResponse && networkResponse.status === 200) {
            const clone = networkResponse.clone();
            caches.open(CACHE_NAME).then((cache) => cache.put(request, clone));
          }
          return networkResponse;
        });
      })
    );
    return;
  }

  // API calls & JSON: Network only (never serve stale API cache)
  if (url.pathname.startsWith('/api/') || url.pathname.startsWith('/sync')) {
    event.respondWith(fetch(request));
    return;
  }

  // Default: Network First
  event.respondWith(
    fetch(request)
      .then((response) => {
        if (response && response.status === 200) {
          const clone = response.clone();
          caches.open(CACHE_NAME).then((cache) => cache.put(request, clone));
        }
        return response;
      })
      .catch(() => caches.match(request))
  );
});
