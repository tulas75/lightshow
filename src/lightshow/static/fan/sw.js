// Minimal service worker: caches the page shell so the PWA opens even on a weak stadium network.
const CACHE = "lightshow-shell-v4";
const SHELL = ["/", "/player.js", "/stand.js", "/manifest.webmanifest"];

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE).then((cache) => cache.addAll(SHELL)));
});

self.addEventListener("fetch", (event) => {
  if (event.request.method !== "GET") return;
  event.respondWith(
    fetch(event.request).catch(() => caches.match(event.request))
  );
});
