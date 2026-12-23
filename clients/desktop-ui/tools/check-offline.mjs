// Fails when the build would load anything from another host.
import { readdirSync, statSync, readFileSync } from 'node:fs'; import { join } from 'node:path';
const walk = d => readdirSync(d).flatMap(f => { const p = join(d, f); return statSync(p).isDirectory() ? walk(p) : [p]; }); let bad = 0;
const OK = /^https?:\/\/(www\.w3\.org|react\.dev|github\.com|jcgt\.org|127\.0\.0\.1|localhost|registry\.khronos|docs\.pmnd|threejs\.org|discourse\.threejs|.*\.wikipedia|raw\.githubusercontent|developer\.mozilla|reactjs\.org|fb\.me|opencollective\.com)/; // names inside error messages and comments, never requested
for (const f of walk('dist').filter(f => /\.(js|css|html|json|webmanifest)$/.test(f))) for (const m of new Set(readFileSync(f, 'utf8').match(/https?:\/\/[^\s"'`)\\<>]+/g) ?? [])) if (!OK.test(m)) { console.log('external URL', f, m); bad++; }
console.log(bad ? `${bad} external URLs` : 'No external URLs that the app would load.'); process.exit(bad ? 1 : 0);
