/*
 * Service worker de l'app de contrôle, enregistré avec la portée /verifier SEULEMENT (app/verifier/page.tsx) :
 * il ne touche jamais aux espaces client, entreprise et assureur.
 *
 * - Écran /verifier : servi depuis le cache (ouverture hors ligne au bord de la route), puis rafraîchi en
 *   arrière-plan quand le réseau répond ; ses scripts et styles (/_next/static, noms à empreinte, jamais
 *   modifiés) sont gardés avec lui. Une nouvelle version de l'écran crée un nouveau cache, l'ancien est effacé.
 * - API (/api/…) : jamais mise en cache ici. Clés, annulations et annuaire sont gardés par l'app elle-même
 *   (localStorage, liste des annulations signée) ; la confirmation en ligne doit toujours aller au serveur.
 * - Rien d'autre : aucune donnée de contrôle, aucun historique.
 */
const PREFIX = "sanad-verifier-";
const PAGE = "/verifier";
const STATIC_FILES = [
  "/verifier/manifest.webmanifest?v=2",
  "/icon.svg?v=2",
  "/icon-192.png?v=2",
  "/icon-512.png?v=2",
  "/icon-maskable-512.png?v=2",
  "/favicon.ico?v=2",
  "/favicon-32.png?v=2",
  "/apple-touch-icon.png?v=2",
];

/** Fichiers de l'app cités par l'écran (scripts, styles, polices locales). */
function assetsOf(html) {
  const urls = new Set();
  for (const match of html.matchAll(/(?:src|href)="(\/_next\/static\/[^"?#]+)"/g)) urls.add(match[1]);
  return [...urls];
}

/** Petite empreinte d'une liste de fichiers : nom du cache d'une version de l'écran. */
function hash(text) {
  let h = 5381;
  for (let i = 0; i < text.length; i++) h = ((h << 5) + h + text.charCodeAt(i)) | 0;
  return (h >>> 0).toString(36);
}

async function currentCache() {
  const names = (await caches.keys()).filter((name) => name.startsWith(PREFIX));
  return names.length ? caches.open(names[names.length - 1]) : null;
}

/** Télécharge l'écran et tout ce qu'il cite ; nouveau cache si la version a changé, ancien effacé ensuite. */
async function refresh() {
  const response = await fetch(PAGE, { cache: "no-store", credentials: "same-origin" });
  if (!response.ok) return;
  const html = await response.clone().text();
  const assets = assetsOf(html);
  const name = PREFIX + hash(assets.sort().join("|"));
  const cache = await caches.open(name);
  const missing = [];
  for (const url of [...assets, ...STATIC_FILES]) if (!(await cache.match(url))) missing.push(url);
  await Promise.all(missing.map((url) => cache.add(url).catch(() => undefined)));
  await cache.put(PAGE, response);
  for (const old of await caches.keys()) if (old.startsWith(PREFIX) && old !== name) await caches.delete(old);
}

self.addEventListener("install", (event) => {
  event.waitUntil(refresh().catch(() => undefined).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(self.clients.claim());
});

/** L'écran signale ce qu'il a chargé (scripts découpés chargés après coup, icônes) : gardé pour hors ligne. */
self.addEventListener("message", (event) => {
  const data = event.data || {};
  if (data.type !== "cache" || !Array.isArray(data.urls)) return;
  event.waitUntil((async () => {
    const cache = await currentCache();
    if (!cache) return;
    for (const raw of data.urls.slice(0, 200)) {
      const url = new URL(raw, self.location.origin);
      if (url.origin !== self.location.origin || url.pathname.startsWith("/api/")) continue;
      const key = url.pathname.startsWith("/_next/static/") ? url.pathname : url.pathname + url.search;
      if (key === PAGE || (await cache.match(key))) continue;
      await cache.add(key).catch(() => undefined);
    }
  })());
});

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET") return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin || url.pathname.startsWith("/api/")) return; // réseau, sans cache

  if (request.mode === "navigate" && (url.pathname === PAGE || url.pathname === PAGE + "/")) {
    event.respondWith((async () => {
      const cache = await currentCache();
      const cached = cache && (await cache.match(PAGE));
      const update = refresh().catch(() => undefined);
      if (cached) {
        event.waitUntil(update);
        return cached;
      }
      await update;
      const fresh = await currentCache();
      return (fresh && (await fresh.match(PAGE))) || fetch(request);
    })());
    return;
  }

  if (url.pathname.startsWith("/_next/static/") || STATIC_FILES.includes(url.pathname + url.search)) {
    const key = url.pathname.startsWith("/_next/static/") ? url.pathname : url.pathname + url.search;
    event.respondWith((async () => {
      const cache = await currentCache();
      const cached = cache && (await cache.match(key));
      if (cached) return cached;
      const response = await fetch(request);
      if (response.ok && cache) cache.put(key, response.clone()).catch(() => undefined);
      return response;
    })());
  }
});
