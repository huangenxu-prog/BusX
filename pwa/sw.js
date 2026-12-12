// Cache the web shell only. All bus API requests are network-only.
const CACHE="busx-shell-v4";
const SHELL=["/","/index.html","/app.css","/app.js","/api.js","/hills.svg","/manifest.webmanifest","/icon.png"];
self.addEventListener("install",e=>e.waitUntil(caches.open(CACHE).then(c=>c.addAll(SHELL))));
self.addEventListener("activate",e=>e.waitUntil(caches.keys().then(keys=>Promise.all(keys.filter(k=>k.startsWith("busx-shell-")&&k!==CACHE).map(k=>caches.delete(k)))).then(()=>self.clients.claim())));
self.addEventListener("fetch",e=>{
 const u=new URL(e.request.url);
 if(e.request.method!=="GET"||u.origin!==self.location.origin||(u.pathname.startsWith("/busx/")||u.pathname.startsWith("/transit/")))return;
 if(e.request.mode==="navigate"||SHELL.includes(u.pathname)){
  e.respondWith(fetch(e.request,{cache:"no-store"}).catch(async()=>{const c=await caches.open(CACHE);return await c.match(e.request.mode==="navigate"?"/":u.pathname)||Response.error()}));
 }
});