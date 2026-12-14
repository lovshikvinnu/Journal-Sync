const CACHE_NAME = "journal-sync-shell-v8";
const NAVIGATION_TIMEOUT_MS = 3500;
const APP_SHELL_ASSETS = [
  "/",
  "/index.html",
  "/css/style.css",
  "/js/db.js",
  "/js/app.js",
  "/manifest.json",
  "/assets/icon.svg",
  "/assets/icon-192.png",
  "/assets/icon-512.png"
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(APP_SHELL_ASSETS))
  );
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(
        keys
          .filter((key) => key !== CACHE_NAME)
          .map((key) => caches.delete(key))
      )
    )
  );
  self.clients.claim();
});

function fetchWithTimeout(request, timeoutMs) {
  return new Promise((resolve, reject) => {
    const controller = typeof AbortController !== "undefined" ? new AbortController() : null;
    const timerId = setTimeout(() => {
      if (controller) {
        controller.abort();
      }
      reject(new Error("Navigation network timeout"));
    }, timeoutMs);

    const fetchPromise = controller
      ? fetch(request, { signal: controller.signal })
      : fetch(request);

    fetchPromise
      .then((response) => {
        clearTimeout(timerId);
        resolve(response);
      })
      .catch((err) => {
        clearTimeout(timerId);
        reject(err);
      });
  });
}

async function handleNavigationRequest(request) {
  try {
    const networkResponse = await fetchWithTimeout(request, NAVIGATION_TIMEOUT_MS);
    if (networkResponse && networkResponse.ok) {
      const cache = await caches.open(CACHE_NAME);
      cache.put("/", networkResponse.clone());
      cache.put("/index.html", networkResponse.clone());
    }
    return networkResponse;
  } catch {
    const cache = await caches.open(CACHE_NAME);
    return (
      (await cache.match("/")) ||
      (await cache.match("/index.html")) ||
      new Response("Journal Sync offline shell unavailable.", {
        status: 503,
        headers: { "Content-Type": "text/plain" }
      })
    );
  }
}

async function handleStaticAssetRequest(request) {
  const cache = await caches.open(CACHE_NAME);
  const cached = await cache.match(request);
  if (cached) {
    return cached;
  }

  const networkResponse = await fetch(request);
  if (networkResponse && networkResponse.ok) {
    cache.put(request, networkResponse.clone());
  }
  return networkResponse;
}

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);

  // Never cache API calls, non-GET requests, or authenticated requests.
  if (
    event.request.method !== "GET" ||
    url.origin !== self.location.origin ||
    url.pathname.startsWith("/api/") ||
    event.request.headers.has("Authorization")
  ) {
    return;
  }

  const isNavigation =
    event.request.mode === "navigate" ||
    url.pathname === "/" ||
    url.pathname === "/index.html";

  if (isNavigation) {
    event.respondWith(handleNavigationRequest(event.request));
    return;
  }

  event.respondWith(handleStaticAssetRequest(event.request));
});

self.addEventListener("sync", (event) => {
  if (event.tag === "journal-sync-queue") {
    event.waitUntil(
      self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((clients) => {
        clients.forEach((client) => {
          client.postMessage({ type: "JOURNAL_SYNC_BACKGROUND_SYNC" });
        });
      })
    );
  }
});
