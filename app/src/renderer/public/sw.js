const CACHE_NAME = "streamworks-shell-v1";

self.addEventListener("install", () => {
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(self.clients.claim());
});

self.addEventListener("fetch", (event) => {
  const request = event.request;
  const url = new URL(request.url);

  // Never cache catalog mutations, live streams or proxied media. The shell is
  // available offline after first launch; live data always remains network-first.
  if (
    request.method !== "GET" ||
    url.origin !== self.location.origin ||
    url.pathname.startsWith("/api/") ||
    url.pathname.startsWith("/stream") ||
    url.pathname.startsWith("/hls-")
  ) {
    return;
  }

  event.respondWith(
    caches.open(CACHE_NAME).then(async (cache) => {
      const cached = await cache.match(request);
      const network = fetch(request)
        .then((response) => {
          if (response.ok && response.type === "basic") {
            void cache.put(request, response.clone());
          }
          return response;
        })
        .catch(() => cached || Response.error());

      // Serve a previously loaded shell immediately, while refreshing it for
      // the next open. First visits remain network-first.
      return cached || network;
    }),
  );
});
