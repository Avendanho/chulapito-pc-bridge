const SHELL_CACHE = "chulapito-shell-v9";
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
    caches.open(SHELL_CACHE).then((cache) =>
      Promise.all(
        SHELL_ASSETS.map((asset) =>
          fetch(new Request(asset, { cache: "reload" }))
            .then((resp) => (resp && resp.ok ? cache.put(asset, resp) : null))
            .catch(() => null)
        )
      )
    )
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
    ).then(() => self.clients.claim())
  );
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

  // Network-first com revalidacao para entregar atualizacoes do painel sem limpar cache na mao.
  const fetchReq = normalizedPath === "/painel"
    ? new Request(req.url, { cache: "no-cache" })
    : req;

  event.respondWith(
    fetch(fetchReq)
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
