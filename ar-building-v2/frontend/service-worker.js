// service-worker.js – PWA Service Worker.
// Cache-First für statische Assets, Network-First für API-Anfragen.
// Ermöglicht Offline-Betrieb für die App-Shell.

// WICHTIG: Die Version im Cache-Namen bei JEDER Änderung an den Dateien unten
// hochzählen. Der activate-Handler löscht alle Caches mit anderem Namen –
// dadurch werden JS, CSS und HTML nach einem Update neu geladen.
// Ohne Versionswechsel liefert die Cache-First-Strategie dauerhaft die alten
// Dateien aus, und ein Update wird auf dem Gerät nie sichtbar.
const CACHE_VERSION = 'v1.1.16';
const CACHE_NAME = 'ar-building-v2-' + CACHE_VERSION;

// Statische Dateien die beim Install gecacht werden
const PRECACHE_URLS = [
  '/',
  '/index.html',
  '/css/main.css',
  '/js/app.js',
  '/js/api.js',
  '/js/auth.js',
  '/js/camera.js',
  '/js/qr-scanner.js',
  '/js/onnx-detector.js',
  '/js/ar-overlay.js',
  '/js/room-view.js',
  '/js/object-view.js',
  '/js/audio-manager.js',
  '/js/video-overlay.js',
  '/js/stats-tracker.js',
  '/js/debug-overlay.js',
  '/manifest.json',
  '/assets/icon-192.png',
];

// ---- Install: statische Assets vorab cachen ----
self.addEventListener('install', event => {
  event.waitUntil(
    caches.open(CACHE_NAME).then(cache => {
      // Einzelne Fehler beim Pre-Caching nicht den gesamten Install stoppen
      return Promise.allSettled(
        PRECACHE_URLS.map(url => cache.add(url).catch(() => {}))
      );
    })
  );
  // Direkt aktivieren ohne auf bestehende Tabs zu warten
  self.skipWaiting();
});

// ---- Activate: alte Caches löschen ----
self.addEventListener('activate', event => {
  event.waitUntil(
    caches.keys().then(keys =>
      Promise.all(
        keys
          .filter(k => k !== CACHE_NAME)
          .map(k => caches.delete(k))
      )
    )
  );
  // Sofort Kontrolle über alle Tabs übernehmen
  self.clients.claim();
});

// ---- Fetch: Anfragen abfangen ----
self.addEventListener('fetch', event => {
  const url = new URL(event.request.url);

  // API-Anfragen (/api/*): Network-First
  // → immer aktuelle Daten vom Server, Cache als Fallback
  if (url.pathname.startsWith('/api/')) {
    event.respondWith(networkFirst(event.request));
    return;
  }

  // Externe CDN-Anfragen (jsQR, ONNX Runtime): Network-First mit Cache-Fallback
  if (!url.hostname.includes(self.location.hostname)) {
    event.respondWith(networkFirst(event.request));
    return;
  }

  // App-Shell (HTML, CSS, JS, Manifest): aus dem Cache ausliefern, aber im
  // Hintergrund erneuern. Die App startet dadurch weiter sofort, eine neue
  // Fassung ist aber beim nächsten Start da – auch wenn einmal vergessen
  // wurde, CACHE_VERSION hochzuzählen.
  if (isAppShell(url)) {
    event.respondWith(staleWhileRevalidate(event, event.request));
    return;
  }

  // Alles andere (Uploads, Bilder, Modelle): Cache-First.
  // Diese Dateien haben eindeutige Pfade und sind teils sehr groß – sie
  // sollen nicht bei jedem Aufruf im Hintergrund neu geladen werden.
  event.respondWith(cacheFirst(event.request));
});

// Gehört der Pfad zur App-Shell?
function isAppShell(url) {
  const p = url.pathname;
  return p === '/' ||
         p === '/index.html' ||
         p === '/manifest.json' ||
         p.startsWith('/js/') ||
         p.startsWith('/css/');
}

// Stale-While-Revalidate: sofort aus dem Cache antworten und parallel die
// Datei erneuern. event.waitUntil hält den Service Worker am Leben, bis die
// Hintergrund-Anfrage fertig ist.
async function staleWhileRevalidate(event, request) {
  const cache  = await caches.open(CACHE_NAME);
  const cached = await cache.match(request);

  const update = fetch(request)
    .then(response => {
      if (response.ok) cache.put(request, response.clone());
      return response;
    })
    .catch(() => null);

  if (cached) {
    event.waitUntil(update);
    return cached;
  }

  const response = await update;
  return response || new Response('Offline', { status: 503 });
}

// Cache-First Strategie: Erst Cache prüfen, dann Netzwerk.
async function cacheFirst(request) {
  const cached = await caches.match(request);
  if (cached) return cached;

  // Nicht im Cache → vom Netzwerk holen und cachen
  try {
    const response = await fetch(request);
    if (response.ok) {
      const cache = await caches.open(CACHE_NAME);
      cache.put(request, response.clone());
    }
    return response;
  } catch {
    // Offline und nicht gecacht → leere Fehler-Antwort
    return new Response('Offline', { status: 503 });
  }
}

// Network-First Strategie: Erst Netzwerk, dann Cache als Fallback.
async function networkFirst(request) {
  try {
    const response = await fetch(request);
    // Erfolgreiche Antwort im Cache aktualisieren
    if (response.ok) {
      const cache = await caches.open(CACHE_NAME);
      cache.put(request, response.clone());
    }
    return response;
  } catch {
    // Netzwerk nicht erreichbar → aus Cache bedienen
    const cached = await caches.match(request);
    if (cached) return cached;
    return new Response('Offline', { status: 503 });
  }
}