const CACHE_NAME = "streamworks-shell-v2";

// Assets do Vite trazem hash de conteúdo no nome: mudou o build, mudou a URL.
// Só esses podem ser cache-first sem risco de servir uma versão antiga. O HTML
// e tudo que tem URL estável precisa ser network-first, senão o shell cacheado
// continua apontando para os chunks do build anterior — o app fica preso numa
// versão velha mesmo depois de atualizar.
const IMMUTABLE_ASSET = /\/assets\/[^/]+-[A-Za-z0-9_-]{8,}\.(?:js|css|woff2?)$/;

self.addEventListener("install", () => {
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    (async () => {
      const names = await caches.keys();
      await Promise.all(
        names
          .filter((name) => name.startsWith("streamworks-shell-") && name !== CACHE_NAME)
          .map((name) => caches.delete(name)),
      );
      await self.clients.claim();
    })(),
  );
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

      // Asset com hash é imutável: serve do cache e nem revalida.
      if (cached && IMMUTABLE_ASSET.test(url.pathname)) return cached;

      // Resto (shell, HTML, ícones): rede primeiro, cache só como rede offline.
      return fetch(request)
        .then((response) => {
          if (response.ok && response.type === "basic") {
            void cache.put(request, response.clone());
          }
          return response;
        })
        .catch(() => cached || Response.error());
    }),
  );
});
