// Network-only. No credentials, audio, documents or conversations in the Cache API.
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", event => event.waitUntil(self.clients.claim()));
self.addEventListener("fetch", event => {
  if (event.request.mode !== "navigate" || new URL(event.request.url).pathname !== "/mobile") return;
  event.respondWith(fetch(event.request).catch(() => new Response(
    "<!doctype html><meta name=viewport content='width=device-width,initial-scale=1'><title>RAGForge</title><h1>You're offline</h1><p>Connect to the internet to access your PDFs.</p><a href='/mobile'>Try again</a>",
    {headers: {"Content-Type":"text/html; charset=utf-8","Cache-Control":"no-store"}}
  )));
});
