import * as T from 'three';
import type { PoseOut } from '../core/engine';
import { rng } from '../core/math';
import { CRATE_TOP, LOUNGE_TOP, LOUNGE_Z } from '../core/postures';
import type { Quality } from './AvatarRig';

const INK = '#141a26';
/** Chalk scribbles for the wall, drawn once in code so nothing is downloaded. */
function chalkWall(size: number): T.CanvasTexture {
  const c = document.createElement('canvas'); c.width = size; c.height = size / 2; const g = c.getContext('2d')!, r = rng(41), W = c.width, H = c.height; g.lineCap = 'round'; g.lineJoin = 'round';
  g.fillStyle = '#1b2434'; g.fillRect(0, 0, W, H);
  for (let i = 0; i < 70; i++) { g.fillStyle = `rgba(${r() < .5 ? '10,14,22' : '54,72,98'},${.03 + r() * .05})`; const w = W * (.03 + r() * .2); g.fillRect(r() * W - w / 2, 0, w, H); }
  const line = (pts: [number, number][], col: string, w: number, a: number) => { for (let k = 0; k < 3; k++) { g.strokeStyle = col; g.globalAlpha = a * (.4 + r() * .35); g.lineWidth = w * (.5 + r() * .7); g.beginPath(); pts.forEach(([x, y], i) => { const X = (x + (r() - .5) * .0035) * W, Y = (y + (r() - .5) * .007) * H; i ? g.lineTo(X, Y) : g.moveTo(X, Y); }); g.stroke(); } g.globalAlpha = 1; };
  const ring = (x: number, y: number, R: number, col: string, a: number, turns = 1.06) => line(Array.from({ length: 34 }, (_, i) => { const t = i / 33 * Math.PI * 2 * turns; return [x + Math.cos(t) * R, y + Math.sin(t) * R * 2] as [number, number]; }), col, W / 380, a);
  const cross = (x: number, y: number, s: number, col: string, a: number) => { line([[x - s, y - s * 2], [x + s, y + s * 2]], col, W / 300, a); line([[x + s, y - s * 2], [x - s, y + s * 2]], col, W / 300, a); };
  const B = '#6fb4dc', P = '#b0688a', C = '#c9d3e0';
  const gear = (x: number, y: number, R: number, n: number, col: string, a: number) => { line(Array.from({ length: n * 4 + 1 }, (_, i) => { const t = i / (n * 4) * Math.PI * 2, q = i % 4 < 2 ? R : R * .82; return [x + Math.cos(t) * q, y + Math.sin(t) * q * 2] as [number, number]; }), col, W / 420, a); ring(x, y, R * .34, col, a); };
  gear(.20, .47, .062, 11, B, .5); gear(.283, .60, .034, 8, B, .42); ring(.79, .33, .075, C, .35); ring(.79, .33, .05, C, .3); ring(.79, .33, .024, P, .6); cross(.79, .33, .009, P, .7);
  cross(.335, .20, .012, P, .55); cross(.665, .56, .010, B, .4); cross(.09, .56, .014, C, .3); cross(.915, .60, .012, P, .4);
  line([[.37, .73], [.32, .71], [.27, .77], [.21, .73], [.14, .80]], C, W / 420, .35); line([[.14, .80], [.153, .765]], C, W / 420, .35); line([[.14, .80], [.16, .81]], C, W / 420, .35);
  line([[.66, .16], [.69, .10], [.70, .18], [.73, .09], [.735, .17]], B, W / 420, .4);
  for (let i = 0; i < 7; i++) line([[.875 + i * .009, .18], [.873 + i * .009, .27]], C, W / 460, .35); line([[.868, .26], [.94, .19]], C, W / 460, .4);
  const v = g.createLinearGradient(0, 0, 0, H); v.addColorStop(0, INK); v.addColorStop(.3, 'rgba(20,26,38,0)'); v.addColorStop(.72, 'rgba(20,26,38,.15)'); v.addColorStop(1, INK); g.fillStyle = v; g.fillRect(0, 0, W, H);
  for (const [a, b] of [[0, .16], [1, .84]] as const) { const e = g.createLinearGradient(a * W, 0, b * W, 0); e.addColorStop(0, INK); e.addColorStop(1, 'rgba(20,26,38,0)'); g.fillStyle = e; g.fillRect(0, 0, W, H); }
  const t = new T.CanvasTexture(c); t.colorSpace = T.SRGBColorSpace; t.anisotropy = 4; return t;
}
function planks(): T.CanvasTexture {
  const c = document.createElement('canvas'); c.width = c.height = 512; const g = c.getContext('2d')!, r = rng(9); g.fillStyle = '#273142'; g.fillRect(0, 0, 512, 512);
  for (let i = 0; i < 4; i++) { const x = i * 128; g.fillStyle = `rgba(${r() < .5 ? '14,19,28' : '74,88,108'},${.10 + r() * .12})`; g.fillRect(x, 0, 128, 512); for (let k = 0; k < 26; k++) { g.fillStyle = `rgba(12,16,24,${.05 + r() * .1})`; g.fillRect(x + r() * 124, 0, 1 + r() * 2, 512); } g.fillStyle = 'rgba(8,11,17,.75)'; g.fillRect(x, 0, 3, 512); const y = Math.floor(r() * 460); g.fillRect(x, y, 128, 3); g.fillStyle = 'rgba(176,138,82,.5)'; for (const dx of [14, 112]) { g.beginPath(); g.arc(x + dx, y + 14, 3, 0, 7); g.fill(); } }
  const t = new T.CanvasTexture(c); t.wrapS = t.wrapT = T.RepeatWrapping; t.repeat.set(4.4, 4.4); t.colorSpace = T.SRGBColorSpace; t.anisotropy = 8; return t;
}
function radial(inner: string, outer: string): T.CanvasTexture { const c = document.createElement('canvas'); c.width = c.height = 128; const g = c.getContext('2d')!, q = g.createRadialGradient(64, 64, 4, 64, 64, 64); q.addColorStop(0, inner); q.addColorStop(1, outer); g.fillStyle = q; g.fillRect(0, 0, 128, 128); return new T.CanvasTexture(c); }

/** Pillow: centre, half size, height, and the hollow her head presses into it. */
export const PILLOW = { x: -.735, z: LOUNGE_Z - .02, w: .215, d: .27, h: .13, hollow: .038, hx: -.675, hz: LOUNGE_Z - .085 };
const round = (u: number, v: number) => (u ** 4 + v ** 4) ** .25;
export function pillowTop(x: number, z: number, dent: number): number {
  const P = PILLOW, r = round((x - P.x) / P.w, (z - P.z) / P.d); if (r >= 1) return LOUNGE_TOP;
  const a = (x - P.hx) / .135, b = (z - P.hz) / .135, full = P.h * (1 - r ** 2.4) ** .5, k = dent * P.hollow * Math.exp(-(a * a + b * b)), ring = dent * .08 * Math.exp(-((Math.hypot(a, b) - 1.55) ** 2) * 5);
  return LOUNGE_TOP + Math.max(.01 * (1 - r), full * (1 + ring) - k);
}
/** Top of the lounge, pillow included, at a point; -1 beside it. */
export const loungeTop = (x: number, z: number, dent: number) => (Math.abs(x) < .98 && Math.abs(z - LOUNGE_Z) < .37 ? pillowTop(x, z, dent) : -1);
/** Local set: wall, floor, lounge and work crate. Furniture rises only when a posture needs it. */
export class Workshop {
  readonly group = new T.Group();
  private floorTex = planks(); private lounge = new T.Group(); private crate = new T.Group(); private blob: T.Mesh; private key: T.DirectionalLight; private trash: { dispose(): void }[] = [];
  constructor(quality: Quality) {
    const G = this.group, keep = <X extends { dispose(): void }>(x: X) => { this.trash.push(x); return x; };
    const std = (color: string, rough = .85, metal = 0) => keep(new T.MeshStandardMaterial({ color, roughness: rough, metalness: metal }));
    const wallTex = keep(chalkWall(quality === 'low' ? 1024 : 2048)), wall = new T.Mesh(keep(new T.PlaneGeometry(4.8, 2.4)), keep(new T.MeshBasicMaterial({ map: wallTex, toneMapped: false, fog: false }))); wall.position.set(0, 1.4, -1.9); G.add(wall); keep(this.floorTex);
    const floor = new T.Mesh(keep(new T.CircleGeometry(3.6, 64)), keep(new T.MeshStandardMaterial({ map: this.floorTex, roughness: .9, transparent: true, alphaMap: keep(radial('#fff', '#000')) }))); floor.rotation.x = -Math.PI / 2; floor.receiveShadow = true; G.add(floor);
    this.blob = new T.Mesh(keep(new T.PlaneGeometry(1, 1)), keep(new T.MeshBasicMaterial({ map: keep(radial('rgba(4,6,10,.62)', 'rgba(4,6,10,0)')), transparent: true, depthWrite: false }))); this.blob.rotation.x = -Math.PI / 2; this.blob.position.y = .004; G.add(this.blob);
    const box = (g: T.Group, w: number, h: number, d: number, x: number, y: number, z: number, m: T.Material) => { const b = new T.Mesh(keep(new T.BoxGeometry(w, h, d)), m); b.position.set(x, y, z); b.castShadow = b.receiveShadow = true; g.add(b); return b; };
    const soft = (g: T.Group, w: number, h: number, d: number, x: number, y: number, z: number, m: T.Material) => { const s = new T.Shape(), r = .045, a = w / 2 - r, b = h / 2 - r; s.absarc(a, b, r, 0, Math.PI / 2); s.absarc(-a, b, r, Math.PI / 2, Math.PI); s.absarc(-a, -b, r, Math.PI, 1.5 * Math.PI); s.absarc(a, -b, r, 1.5 * Math.PI, 2 * Math.PI); const e = new T.Mesh(keep(new T.ExtrudeGeometry(s, { depth: d - .05, bevelEnabled: true, bevelSize: .02, bevelThickness: .025, bevelSegments: 3, curveSegments: 5 })), m); e.position.set(x, y, z - d / 2 + .025); e.castShadow = e.receiveShadow = true; g.add(e); };
    const plum = std('#5d3350'), wood = std('#3d3430'), brass = std('#a9803f', .45, .6), iron = std('#2a303c', .6, .4);
    soft(this.lounge, 1.96, .13, .74, 0, LOUNGE_TOP - .085, LOUNGE_Z, plum); box(this.lounge, 1.98, .10, .72, 0, LOUNGE_TOP - .215, LOUNGE_Z, wood); box(this.lounge, 2.0, .022, .74, 0, LOUNGE_TOP - .155, LOUNGE_Z, brass); const ph = keep(new T.PlaneGeometry(2, 2, 44, 36)), pm = new T.Mesh(ph, std('#8b6c83', .95)); pm.castShadow = pm.receiveShadow = true; this.pillow = ph; this.lounge.add(pm); this.shapePillow(0); for (const x of [-.88, .88]) for (const z of [LOUNGE_Z - .3, LOUNGE_Z + .3]) box(this.lounge, .05, LOUNGE_TOP - .26, .05, x, (LOUNGE_TOP - .26) / 2, z, iron);
    box(this.crate, .42, CRATE_TOP - .05, .42, -.40, (CRATE_TOP - .05) / 2, .06, wood); box(this.crate, .47, .05, .47, -.40, CRATE_TOP - .025, .06, iron); for (const y of [.14, .5, .84]) box(this.crate, .435, .028, .435, -.40, y, .06, brass);
    G.add(this.lounge, this.crate);
    G.add(new T.HemisphereLight('#f3f5ff', '#a18f9c', 2.35)); this.key = new T.DirectionalLight('#fff0de', 1.75); this.key.position.set(1.3, 2.9, 2.6); this.key.target.position.set(0, .8, 0); G.add(this.key, this.key.target); const rim = new T.DirectionalLight('#62bdf5', 1.9); rim.position.set(-2.2, 2.2, -2.2); G.add(rim); const rose = new T.DirectionalLight('#d888ac', .8); rose.position.set(2.4, 1.3, -1.6); G.add(rose);
    this.setQuality(quality);
  }
  private pillow!: T.PlaneGeometry; private dent = -1;
  private shapePillow(d: number) {
    if (Math.abs(d - this.dent) < .002) return; this.dent = d; const a = this.pillow.attributes.position as T.BufferAttribute, P = PILLOW, nx = 45, sq = (t: number) => Math.sin(t * Math.PI / 2);
    for (let i = 0; i < a.count; i++) { const u = sq((i % nx) / 44 * 2 - 1), v = sq(Math.floor(i / nx) / 36 * 2 - 1), m = Math.max(Math.abs(u), Math.abs(v)), q = m / (round(u, v) || 1), x = P.x + u * q * P.w, z = P.z + v * q * P.d; a.setXYZ(i, x, m > .999 ? LOUNGE_TOP - .01 : pillowTop(x, z, d), z); }
    a.needsUpdate = true; this.pillow.computeVertexNormals();
  }
  setQuality(q: Quality) { const s = this.key.shadow; this.key.castShadow = q !== 'low'; s.mapSize.setScalar(q === 'high' ? 2048 : 1024); s.map?.dispose(); s.map = null; const c = s.camera; c.left = -1.4; c.right = 1.4; c.top = 1.6; c.bottom = -1.4; c.near = .5; c.far = 7; s.bias = -.0012; s.normalBias = .025; s.radius = 4; }
  update(p: PoseOut, dt: number) {
    this.shapePillow(p.dent);
    const a = p.heading * Math.PI / 180, rep = 4.4 / 7.2, d = p.floorSpeed * dt * rep; this.floorTex.offset.x += Math.sin(a) * d; this.floorTex.offset.y -= Math.cos(a) * d; this.floorTex.offset.x %= 1; this.floorTex.offset.y %= 1;
    this.lounge.visible = p.lounge > .01; this.lounge.position.y = -.75 * (1 - Math.min(1, p.lounge * 1.8)) ** 2; this.crate.visible = p.crate > .01; this.crate.position.y = -1.3 * (1 - Math.min(1, p.crate * 1.6)) ** 2;
    this.blob.position.x = p.pelvis[0] * .5; this.blob.position.z = p.pelvis[2] * .5; const s = .75 + .1 * p.lounge; this.blob.scale.set(s, s * .8, 1); (this.blob.material as T.MeshBasicMaterial).opacity = Math.max(0, 1 - p.rootPos[1] * 2);
  }
  dispose() { for (const t of this.trash) t.dispose(); this.key.shadow.map?.dispose(); this.group.removeFromParent(); }
}
/** World-space area each posture needs, as [centre x, centre y, width, height]. */
export type Shot = 'face' | 'half' | 'full' | 'lying';
export const SHOTS: Record<Shot, [number, number, number, number]> = { face: [0, 1.455, .34, .42], half: [0, 1.20, .98, 1.02], full: [0, .86, 1.15, 1.86], lying: [0, .62, 2.12, .95] };
export function cameraFor(shot: Shot, aspect: number, fovDeg = 24): { x: number; y: number; z: number; look: number } { const [x, y, w, h] = SHOTS[shot], t = Math.tan(fovDeg * Math.PI / 360), z = Math.max(h / 2 / t, w / 2 / (t * aspect)); return { x, y: y + (shot === 'face' ? .02 : z * .035), z, look: y }; }
export const BACKDROP = INK;
