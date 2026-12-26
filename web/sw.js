const SHELL_CACHE = "chulapito-shell-v8";
const SHELL_ASSETS = [
  "/painel",
  "/manifest.webmanifest",
  "/icons/icon.svg",
  "/icons/icon-180.png",
  "/icons/icon-192.png",
  "/icons/icon-512.png",
  "/icons/icon-maskable-512.png"
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(SHELL_CACHE).then((cache) => cache.addAll(SHELL_ASSETS))
  );
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(
        keys
          .filter((key) => key !== SHELL_CACHE)
          .map((key) => caches.delete(key))
      )
    )
  );
  self.clients.claim();
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  // Nunca intercepta nem guarda em cache chamadas POST ou com token.
  if (req.method !== "GET" || req.headers.has("X-Chulapito-Token")) {
    return;
  }

  const url = new URL(req.url);
  if (url.origin !== self.location.origin) {
    return;
  }

  // Nunca guarda em cache rotas dinamicas ou autenticadas.
  const noCachePrefixes = [
    "/command", "/commands", "/health", "/estado", "/apps",
    "/jogos", "/steam-capa", "/avisos", "/rotinas", "/historico", "/enviar-arquivo"
  ];
  if (noCachePrefixes.some((p) => url.pathname === p || url.pathname.startsWith(p + "/"))) {
    return;
  }

  const normalizedPath = url.pathname === "/painel/" ? "/painel" : url.pathname;
  if (!SHELL_ASSETS.includes(normalizedPath)) {
    return;
  }

  // Network-first apenas para a casca visual estatica; fallback offline se preciso.
  event.respondWith(
    fetch(req)
      .then((networkResp) => {
        if (networkResp && networkResp.ok && networkResp.type === "basic") {
          const copy = networkResp.clone();
          caches.open(SHELL_CACHE).then((cache) => cache.put(normalizedPath, copy));
        }
        return networkResp;
      })
      .catch(() => caches.match(normalizedPath))
  );
});
