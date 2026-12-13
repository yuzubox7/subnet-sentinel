// Subnet Sentinel edge worker: serves the dashboard and proxies the snapshot
// JSON that CI publishes to the `data` branch, with edge caching.

const RAW = "https://raw.githubusercontent.com/yuzubox7/subnet-sentinel/data/";
const ALLOWED = /^\/api\/(overview|anomalies|run)\.json$|^\/api\/subnets\/\d{1,5}\.json$/;

const ASSETS = __ASSETS__;
const BUILD = "__BUILD__";

const SECURITY = {
  "x-content-type-options": "nosniff",
  "referrer-policy": "strict-origin-when-cross-origin",
  "x-frame-options": "DENY",
  "permissions-policy": "geolocation=(), microphone=(), camera=()",
};

function assetResponse(path) {
  const key = path === "/" || path === "" ? "/index.html" : path;
  const item = ASSETS[key];
  if (!item) return null;
  const headers = new Headers(SECURITY);
  headers.set("content-type", item.type);
  headers.set("cache-control", key === "/index.html" || key === "/config.json" ? "public, max-age=60" : "public, max-age=600");
  headers.set("etag", `"${BUILD}-${key}"`);
  return new Response(item.body, { headers });
}

async function api(request, ctx, path) {
  const cache = caches.default;
  const cacheKey = new Request(`https://subnet-sentinel.internal${path}`, { method: "GET" });
  const hit = await cache.match(cacheKey);
  if (hit) {
    const res = new Response(hit.body, hit);
    res.headers.set("x-cache", "hit");
    return res;
  }
  const upstream = RAW + path.replace(/^\/api\//, "");
  let ok = null;
  try {
    ok = await fetch(upstream, { cf: { cacheTtl: 120, cacheEverything: true } });
  } catch (err) {
    ok = null;
  }
  if (!ok || !ok.ok) {
    return new Response(JSON.stringify({ error: "snapshot unavailable", upstream, status: ok ? ok.status : 0 }), {
      status: 503,
      headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store", ...SECURITY },
    });
  }
  const body = await ok.text();
  const headers = new Headers({
    "content-type": "application/json; charset=utf-8",
    "cache-control": "public, max-age=60, s-maxage=120",
    "access-control-allow-origin": "*",
    "x-cache": "miss",
    ...SECURITY,
  });
  const res = new Response(body, { headers });
  if (ctx && ctx.waitUntil) ctx.waitUntil(cache.put(cacheKey, res.clone()));
  return res;
}

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    const path = url.pathname;

    if (request.method === "OPTIONS") {
      return new Response(null, {
        status: 204,
        headers: { "access-control-allow-origin": "*", "access-control-allow-methods": "GET,HEAD,OPTIONS" },
      });
    }
    if (request.method !== "GET" && request.method !== "HEAD") {
      return new Response("method not allowed", { status: 405, headers: SECURITY });
    }
    if (path === "/api/health") {
      return new Response(JSON.stringify({ ok: true, build: BUILD, data: RAW }), {
        headers: { "content-type": "application/json", ...SECURITY },
      });
    }
    if (path.startsWith("/api/")) {
      if (!ALLOWED.test(path)) return new Response("not found", { status: 404, headers: SECURITY });
      return api(request, ctx, path);
    }
    const asset = assetResponse(path);
    if (asset) return asset;
    // SPA fallback for /#/subnet/... style routes and unknown paths
    const fallback = assetResponse("/index.html");
    if (fallback) return new Response(fallback.body, { status: 200, headers: fallback.headers });
    return new Response("not found", { status: 404, headers: SECURITY });
  },
};
