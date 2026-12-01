/* 谛听 PWA Service Worker：缓存应用壳，离线可打开；API 一律走网络（数据以电脑为准）。
 * 注册在根作用域（/sw.js，服务端带 Service-Worker-Allowed: /），这样才能接住
 * share_target 的 POST /api/share：离线时把分享内容转交给应用壳排队，联网后再甄别。 */
const CACHE = "diting-shell-v1";
const SHELL = ["/m/", "/m/index.html", "/m/app.js", "/m/styles.css", "/m/manifest.webmanifest",
               "/m/icons/icon-192.png", "/m/icons/icon-512.png"];

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(caches.keys()
    .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});

async function shareFallback(request) {
  // 浏览器分享导航不带 Bearer；在线时服务端会 303 到应用壳，离线时在这里做同样的事
  try {
    return await fetch(request.clone());
  } catch {
    const form = await request.formData();
    const params = new URLSearchParams();
    for (const k of ["title", "text", "url"]) params.set(k, form.get(k) || "");
    return Response.redirect("/m/#share?" + params.toString(), 303);
  }
}

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (url.origin !== self.location.origin) return;
  if (url.pathname === "/api/share" && event.request.method === "POST") {
    event.respondWith(shareFallback(event.request));
    return;
  }
  if (url.pathname.startsWith("/api/") || event.request.method !== "GET") return;
  // 应用壳：网络优先（拿到最新版本），失败回落缓存
  event.respondWith(
    fetch(event.request)
      .then((res) => {
        if (res.ok && url.pathname.startsWith("/m/")) {
          const copy = res.clone();
          caches.open(CACHE).then((c) => c.put(event.request, copy));
        }
        return res;
      })
      .catch(() => caches.match(event.request, { ignoreSearch: true })
        .then((hit) => hit || caches.match("/m/index.html"))));
});
