/* AutoCore Static Shell Service Worker
 * Security & privacy invariants:
 * - Precaches static shell & versioned /assets/* only.
 * - NEVER caches /api/*, auth endpoints, transcripts, audio, contacts, tasks,
 *   reminders, plans, drafts, or .ics / export downloads.
 * - NEVER intercepts or queues POST/PUT/PATCH/DELETE mutations.
 * - Propagates network errors truthfully to the app.
 */

const CACHE_PREFIX = "autocore-shell-";
const CACHE_NAME = "autocore-shell-v2";
const STATIC_SHELL_PATHS = new Set([
  "/",
  "/index.html",
  "/manifest.webmanifest",
  "/icons/icon-192.png",
  "/icons/icon-512.png",
  "/icons/icon.svg",
]);

function isCacheableStaticRequest(requestUrl, method, selfOrigin) {
  if (method !== "GET") return false;
  let parsed;
  try {
    parsed = new URL(requestUrl, selfOrigin);
  } catch {
    return false;
  }

  if (parsed.origin !== selfOrigin) return false;

  const pathname = parsed.pathname;

  // Never intercept or cache API, auth, speech, plans, personal records, or exports
  if (pathname.startsWith("/api/")) return false;

  const lower = pathname.toLowerCase();
  if (lower.endsWith(".ics") || lower.endsWith(".csv")) return false;
  if (lower.includes("/export/") || lower.includes("/import/")) return false;

  if (STATIC_SHELL_PATHS.has(pathname)) return true;
  if (pathname.startsWith("/assets/")) return true;
  if (pathname.startsWith("/icons/")) return true;

  return false;
}

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(Array.from(STATIC_SHELL_PATHS))),
  );
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(
          keys
            .filter((key) => key.startsWith(CACHE_PREFIX) && key !== CACHE_NAME)
            .map((key) => caches.delete(key)),
        ),
      )
      .then(() => self.clients.claim()),
  );
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (!req) return;
  const method = (req.method || "GET").toUpperCase();
  const origin = self.location ? self.location.origin : "";

  if (!isCacheableStaticRequest(req.url, method, origin)) {
    // Bypass completely: mutations and /api/* traffic hit the network directly.
    return;
  }

  const parsed = new URL(req.url, origin);
  const isAsset = parsed.pathname.startsWith("/assets/");

  if (isAsset) {
    // Versioned Vite assets: cache-first, populate cache on network success
    event.respondWith(
      caches.open(CACHE_NAME).then(async (cache) => {
        const cached = await cache.match(req);
        if (cached) return cached;
        const response = await fetch(req);
        if (response && !response.redirected && response.ok && response.type === "basic") {
          await cache.put(req, response.clone());
        }
        return response;
      }),
    );
    return;
  }

  // App shell & manifest/icons: network-first so new deployments appear promptly, fallback to cached static shell offline
  event.respondWith(
    caches.open(CACHE_NAME).then(async (cache) => {
      try {
        const response = await fetch(req);
        if (response && !response.redirected && response.ok && response.type === "basic") {
          await cache.put(req, response.clone());
        }
        return response;
      } catch (err) {
        const cached = await cache.match(req);
        if (cached) return cached;
        throw err;
      }
    }),
  );
});

self.addEventListener("message", (event) => {
  if (event.data && event.data.type === "SKIP_WAITING") {
    self.skipWaiting();
  }
});
