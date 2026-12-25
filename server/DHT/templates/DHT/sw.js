{% load static %}// Service worker: caches static files only (styles, scripts, icons) and lets the app be installed.
// Pages and measurements need a login, so they are never cached: nothing stays readable after logout.
const CACHE = "coldchain-v5";
const SHELL = [
  "{% static 'DHT/dashboard.css' %}",
  "{% static 'DHT/theme.js' %}",
  "{% static 'DHT/charts.js' %}",
  "{% static 'DHT/dashboard.js' %}",
  "{% static 'DHT/vendor/chart.umd.min.js' %}",
  "{% static 'DHT/vendor/chartjs-adapter-date-fns.bundle.min.js' %}",
  "{% static 'DHT/icons/icon.svg' %}",
  "{% static 'DHT/icons/icon-180.png' %}",
];

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE).then((cache) => cache.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  // Only the fixed shell is ever cached (allowlist): never pages, data, CSV exports or /admin/.
  if (event.request.method !== "GET" || url.origin !== location.origin || !SHELL.includes(url.pathname + url.search)) return;

  // Network first so a new version shows up immediately; cache as offline fallback.
  event.respondWith(
    fetch(event.request)
      .then((response) => {
        const copy = response.clone();
        caches.open(CACHE).then((cache) => cache.put(event.request, copy));
        return response;
      })
      .catch(() => caches.match(event.request))
  );
});
