// Hehe.. Cells v2.11.1: opens from the copy on this device straight away; a newer version is fetched in the background.
// For every release change the version here AND APPV in index.html, or devices keep the old copy.
const C="hehe-cells-v2.11.1",FONTS="hehe-fonts";
const CORE=["./","index.html","cloud.js","vendor/firebase-app.js","vendor/firebase-auth.js","vendor/firebase-firestore.js","manifest.webmanifest","icon-192.png","icon-512.png","apple-touch-icon.png"];
self.addEventListener("install",e=>{e.waitUntil(caches.open(C).then(c=>c.addAll(CORE.map(u=>new Request(u,{cache:"reload"})))).then(()=>self.skipWaiting()))});
self.addEventListener("activate",e=>{e.waitUntil(caches.keys().then(ks=>Promise.all(ks.filter(k=>k.startsWith("hehe-cells-")&&k!==C).map(k=>caches.delete(k)))).then(()=>self.clients.claim()))});
self.addEventListener("fetch",e=>{const r=e.request,u=new URL(r.url);if(r.method!=="GET")return;
  if(u.hostname==="fonts.googleapis.com"||u.hostname==="fonts.gstatic.com"){
    e.respondWith(caches.open(FONTS).then(c=>c.match(r).then(m=>m||fetch(r).then(res=>{if(res&&(res.ok||res.type==="opaque"))c.put(r,res.clone());return res}))));return}
  if(u.origin!==location.origin||!u.href.startsWith(self.registration.scope))return; // Google sign-in and the database go straight to the internet
  e.respondWith(caches.open(C).then(c=>c.match(r,{ignoreSearch:true}).then(m=>m||(r.mode==="navigate"?c.match("index.html"):null))).then(m=>m||fetch(r)))});
