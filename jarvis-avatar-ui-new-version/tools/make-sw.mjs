// After the build: writes dist/sw.js that stores every built file, so the installed app starts with no network.
import { readdirSync, statSync, readFileSync, writeFileSync } from 'node:fs'; import { createHash } from 'node:crypto'; import { join } from 'node:path';
const D = 'dist', walk = d => readdirSync(d).flatMap(f => { const p = join(d, f); return statSync(p).isDirectory() ? walk(p) : [p]; });
const files = walk(D).filter(f => !/sw\.js$|devices\.html$|config\.json$|models\/jinx-full/.test(f)), h = createHash('sha256'); for (const f of files) h.update(f).update(readFileSync(f));
const list = ['./', ...files.map(f => './' + f.slice(D.length + 1))];
writeFileSync(join(D, 'sw.js'), `const N='avatar-${h.digest('hex').slice(0, 12)}',L=${JSON.stringify(list)};
self.addEventListener('install',e=>e.waitUntil(caches.open(N).then(c=>c.addAll(L)).then(()=>self.skipWaiting())));
self.addEventListener('activate',e=>e.waitUntil(caches.keys().then(k=>Promise.all(k.filter(x=>x!==N).map(x=>caches.delete(x)))).then(()=>self.clients.claim())));
self.addEventListener('fetch',e=>{const u=new URL(e.request.url);if(e.request.method!=='GET'||u.origin!==location.origin)return;
 if(u.pathname.endsWith('config.json')){e.respondWith(fetch(e.request).catch(()=>new Response('{}',{headers:{'content-type':'application/json'}})));return}
 e.respondWith(caches.match(e.request,{ignoreSearch:true,ignoreVary:true}).then(r=>r||fetch(e.request).then(x=>{if(x.ok&&x.status===200&&/models\\//.test(u.pathname)){const y=x.clone();caches.open(N).then(c=>c.put(e.request,y))}return x})))});`);
console.log('sw.js:', list.length, 'files', (files.reduce((n, f) => n + statSync(f).size, 0) / 1e6).toFixed(1), 'MB');
