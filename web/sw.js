const SHELL_CACHE = "chulapito-shell-v14";
const PANEL_NETWORK_TIMEOUT_MS = 1800;
const ASSET_NETWORK_TIMEOUT_MS = 2500;
const SHELL_ASSETS = [
  "/painel",
  "/manifest.webmanifest",
  "/icons/icon.svg",
  "/icons/icon-180.png",
  "/icons/icon-192.png",
  "/icons/icon-512.png",
  "/icons/icon-maskable-512.png"
];

function fetchWithTimeout(request, timeoutMs) {
  if (typeof AbortController !== "function") {
    return fetch(request);
  }
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  return fetch(request, { signal: controller.signal }).finally(() => clearTimeout(timer));
}

function offlineFallbackResponse() {
  const html = `<!DOCTYPE html>
<html lang="pt-BR">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <meta name="theme-color" content="#090d16">
  <title>Notebook sem resposta</title>
  <style>
    body { margin: 0; font-family: "Segoe UI", system-ui, sans-serif; background: #080c15; color: #f8fafc; min-height: 100dvh; display: flex; align-items: center; justify-content: center; padding: 20px; box-sizing: border-box; }
    .box { max-width: 460px; width: 100%; background: #101727; border: 1px solid rgba(250, 204, 21, 0.45); border-radius: 18px; padding: 22px; box-shadow: 0 18px 44px rgba(0, 0, 0, 0.45); }
    h1 { margin: 0 0 10px; font-size: 1.25rem; color: #facc15; }
    p { margin: 0 0 16px; line-height: 1.5; color: #d5dfec; font-size: 0.96rem; }
    button { width: 100%; min-height: 48px; border: none; border-radius: 12px; background: #2563eb; color: #fff; font-size: 0.96rem; font-weight: 700; cursor: pointer; }
  </style>
</head>
<body>
  <div class="box">
    <h1>Notebook dormindo ou sem resposta</h1>
    <p>Não achei seu notebook. Ele pode estar dormindo, desligado ou fora da rede. Acorde ele no botão de energia ou confira o Tailscale no celular.</p>
    <button type="button" onclick="location.reload()">Tentar de novo</button>
  </div>
</body>
</html>`;
  return new Response(html, {
    status: 503,
    headers: {
      "Content-Type": "text/html; charset=utf-8",
      "Cache-Control": "no-store"
    }
  });
}

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(SHELL_CACHE).then((cache) =>
      Promise.all(
        SHELL_ASSETS.map((asset) =>
          fetchWithTimeout(new Request(asset, { cache: "reload" }), ASSET_NETWORK_TIMEOUT_MS)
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
    "/jogos", "/steam-capa", "/avisos", "/rotinas", "/historico", "/despertares", "/enviar-arquivo"
  ];
  if (noCachePrefixes.some((p) => url.pathname === p || url.pathname.startsWith(p + "/"))) {
    return;
  }

  const normalizedPath = url.pathname === "/painel/" ? "/painel" : url.pathname;
  if (!SHELL_ASSETS.includes(normalizedPath)) {
    return;
  }

  // Para /painel: network-first com timeout curto (1.8s) para nao travar na splash screen quando o notebook dorme.
  if (normalizedPath === "/painel") {
    event.respondWith(
      caches.open(SHELL_CACHE).then((cache) =>
        cache.match("/painel", { ignoreSearch: true }).then((cached) =>
          fetchWithTimeout(new Request("/painel", { cache: "no-cache" }), PANEL_NETWORK_TIMEOUT_MS)
            .then((networkResp) => {
              if (networkResp && networkResp.ok && networkResp.type === "basic") {
                const copy = networkResp.clone();
                cache.put("/painel", copy).catch(() => null);
              }
              return networkResp;
            })
            .catch(() => cached || offlineFallbackResponse())
        )
      )
    );
    return;
  }

  // Icones e manifest: cache-first instantaneo com atualizacao em segundo plano.
  event.respondWith(
    caches.open(SHELL_CACHE).then((cache) =>
      cache.match(normalizedPath, { ignoreSearch: true }).then((cached) => {
        const refreshPromise = fetchWithTimeout(new Request(normalizedPath, { cache: "no-cache" }), ASSET_NETWORK_TIMEOUT_MS)
          .then((networkResp) => {
            if (networkResp && networkResp.ok && networkResp.type === "basic") {
              cache.put(normalizedPath, networkResp.clone()).catch(() => null);
            }
            return networkResp;
          })
          .catch(() => null);

        if (cached) {
          event.waitUntil(refreshPromise);
          return cached;
        }
        return refreshPromise.then((resp) => resp || new Response("", { status: 504 }));
      })
    )
  );
});
