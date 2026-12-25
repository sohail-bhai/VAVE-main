/* ALINA mobile service worker: caches the app shell only, never API data. */

const SHELL = ["./", "index.html", "styles.css", "app.js",
               "manifest.webmanifest", "icon-192.svg", "icon-512.svg"];
const CACHE = "vave-shell-v3";

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE)
      .then((cache) => cache.addAll(SHELL))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(
        keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);

  // API traffic always goes to the network. Caching a token-bearing
  // response or a stale task list would be a lie and a leak.
  if (url.pathname.startsWith("/api/") || event.request.method !== "GET") {
    return;
  }

  event.respondWith(
    fetch(event.request)
      .then((response) => {
        if (url.origin === location.origin && response.ok) {
          const copy = response.clone();
          caches.open(CACHE).then((cache) => cache.put(event.request, copy));
        }
        return response;
      })
      .catch(() => caches.match(event.request).then((hit) => hit || caches.match("index.html")))
  );
});

/* Web Push (opt-in on the server). One visible notification per push;
   never API data beyond the line the server chose to send. */
self.addEventListener("push", (event) => {
  let data = {};
  try {
    data = event.data ? event.data.json() : {};
  } catch (e) {
    data = { message: event.data ? event.data.text() : "" };
  }
  event.waitUntil(self.registration.showNotification(data.title || "ALINA", {
    body: data.message || "",
    icon: "icon-192.svg",
    badge: "icon-192.svg"
  }));
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  event.waitUntil(clients.matchAll({ type: "window", includeUncontrolled: true })
    .then((list) => {
      for (const client of list) {
        if ("focus" in client) return client.focus();
      }
      return clients.openWindow("./");
    }));
});
