const SHELL_CACHE = "chulapito-shell-v27";
const PANEL_NETWORK_TIMEOUT_MS = 4500;
const ASSET_NETWORK_TIMEOUT_MS = 3500;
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
  <meta name="viewport" content="width=device-width, initial-scale=1.0, viewport-fit=cover">
  <meta name="theme-color" content="#121315">
  <title>Notebook sem resposta</title>
  <style>
    body { margin: 0; font-family: system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; background: #121315; color: #ECEEF0; min-height: 100dvh; display: flex; align-items: center; justify-content: center; padding: max(20px, env(safe-area-inset-top)) max(20px, env(safe-area-inset-right)) max(20px, env(safe-area-inset-bottom)) max(20px, env(safe-area-inset-left)); box-sizing: border-box; }
    .box { max-width: 440px; width: 100%; background: #191B1E; border: 1px solid #2E323A; border-radius: 8px; overflow: hidden; }
    .head { display: flex; align-items: center; gap: 8px; padding: 10px 16px; border-bottom: 1px solid #2E323A; font-family: ui-monospace, "Cascadia Mono", Consolas, monospace; font-size: 11px; font-weight: 600; letter-spacing: 0.08em; text-transform: uppercase; color: #9BA1AB; }
    .led { width: 7px; height: 7px; border-radius: 50%; background: #F08C34; }
    .body { padding: 18px 16px; }
    h1 { margin: 0 0 10px; font-size: 1.15rem; color: #ECEEF0; letter-spacing: -0.015em; }
    p { margin: 0 0 16px; line-height: 1.5; color: #9BA1AB; font-size: 0.94rem; }
    button { width: 100%; min-height: 48px; border: 1px solid #E3B341; border-radius: 6px; background: #E3B341; color: #121315; font-size: 0.92rem; font-weight: 700; cursor: pointer; }
  </style>
</head>
<body>
  <div class="box">
    <div class="head"><span class="led"></span><span>Status / Offline</span></div>
    <div class="body">
      <h1>Notebook dormindo ou sem resposta</h1>
      <p>Não achei seu notebook. Ele pode estar dormindo, desligado ou fora da rede. Acorde ele no botão de energia ou confira o Tailscale no celular.</p>
      <button type="button" onclick="location.reload()">Tentar de novo</button>
    </div>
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
  // Nunca intercepta nem guarda em cache chamadas POST, WebSocket Upgrade, com token principal ou codigo de convidado.
  if (req.method !== "GET" || req.headers.has("X-Chulapito-Token") || req.headers.has("X-Chulapito-Guest") || String(req.headers.get("upgrade") || "").toLowerCase() === "websocket") {
    return;
  }

  const url = new URL(req.url);
  if (url.origin !== self.location.origin) {
    return;
  }

  // Nunca guarda em cache rotas dinamicas ou autenticadas.
  const noCachePrefixes = [
    "/command", "/commands", "/health", "/estado", "/apps",
    "/jogos", "/steam-capa", "/avisos", "/rotinas", "/historico", "/despertares", "/enviar-arquivo",
    "/clipboard", "/downloads", "/capturas", "/captura",
    "/tela-viva", "/jogos/perfis", "/foco",
    "/saude", "/intencoes", "/convidado", "/convidados",
    "/audio", "/baterias",
    "/onboarding", "/setup", "/diagnostico", "/atualizacao",
    "/espelho", "/upload", "/layouts-janelas", "/monitor-externo",
    "/replay", "/phonecam", "/steam", "/aba-ativa", "/ia-local",
    "/gatilhos", "/chegada", "/apoio"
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
