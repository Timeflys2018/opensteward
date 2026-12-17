/*
 * OpenSteward Service Worker —— 只做两件事：让应用可安装、让离线打开不白屏。
 *
 * 刻意**不预缓存 `index.html`**：入口文档决定加载哪个带哈希的 bundle，服务端给它
 * `no-cache`（见 src/zeyi/channels/web/spa.py）。若在这里缓存一份，部署后用户会长期
 * 停留在旧 bundle 上——那正是 E10 修掉的缺陷，不能再被 SW 带回来。
 *
 * 策略：
 *   - 导航请求：network-first，断网时给一张内置离线页（不是缓存下来的旧首页）
 *   - /assets/*：cache-first（文件名带内容哈希，内容变了名字就变）
 *   - /api、/v1、WebSocket：完全不碰
 */

const CACHE = 'opensteward-v1';
const PRECACHE = [
  '/manifest.webmanifest',
  '/icon-192.png',
  '/icon-512.png',
  '/icon-maskable-512.png',
  '/apple-touch-icon.png',
  '/favicon.svg',
];

const OFFLINE_HTML = `<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>离线 · OpenSteward</title>
<style>
  html,body{height:100%;margin:0}
  body{display:grid;place-items:center;background:#0a0a0b;color:#e4e4e7;
       font:16px/1.6 -apple-system,system-ui,"PingFang SC",sans-serif;padding:24px}
  main{max-width:32rem;text-align:center}
  h1{font-size:1.25rem;margin:0 0 .75rem}
  p{color:#71717a;margin:0 0 1.25rem}
  button{background:#3b82f6;color:#fff;border:0;border-radius:10px;
         padding:.7rem 1.2rem;font-size:1rem;cursor:pointer}
</style></head>
<body><main>
  <h1>现在连不上 OpenSteward</h1>
  <p>你的对话与记忆都在本地服务上，网络恢复后会自动同步。请确认 OpenSteward 正在运行。</p>
  <button onclick="location.reload()">重试</button>
</main></body></html>`;

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE).then((cache) => cache.addAll(PRECACHE)).then(() => self.skipWaiting()),
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim()),
  );
});

self.addEventListener('fetch', (event) => {
  const { request } = event;
  if (request.method !== 'GET') return;

  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;
  // 接口与会话流不经过缓存：它们必须实时，且不能出现在任何缓存里。
  if (url.pathname.startsWith('/api/') || url.pathname.startsWith('/v1/')) return;

  if (request.mode === 'navigate') {
    event.respondWith(
      fetch(request).catch(
        () =>
          new Response(OFFLINE_HTML, {
            status: 200,
            headers: { 'content-type': 'text/html; charset=utf-8', 'cache-control': 'no-store' },
          }),
      ),
    );
    return;
  }

  if (url.pathname.startsWith('/assets/')) {
    event.respondWith(
      caches.match(request).then(
        (hit) =>
          hit ||
          fetch(request).then((resp) => {
            if (resp.ok) {
              const copy = resp.clone();
              caches.open(CACHE).then((cache) => cache.put(request, copy));
            }
            return resp;
          }),
      ),
    );
  }
});
