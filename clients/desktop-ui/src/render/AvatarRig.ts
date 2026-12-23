import * as T from 'three';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import type { PoseOut } from '../core/engine';

export type Quality = 'high' | 'medium' | 'low';
export const MODEL: Record<Quality, string> = { high: 'models/jinx-full.glb', medium: 'models/jinx-medium.glb', low: 'models/jinx-low.glb' };
const REQUIRED_BONES = ['root', 'pelvis', 'spine', 'chest', 'neck', 'head', 'upperarm_R', 'upperarm_L', 'forearm_R', 'forearm_L', 'wrist_R', 'wrist_L', 'thigh_R', 'thigh_L', 'shin_R', 'shin_L', 'ankle_R', 'ankle_L', 'eye_R', 'eye_L', 'braid_R_01', 'braid_L_12'];
const REQUIRED_MORPHS = ['jawOpen', 'eyeBlinkL', 'eyeBlinkR', 'mouthSmileL', 'mouthFunnel', 'mouthPucker', 'mouthRollLower', 'browInnerUp'];
const STEP = 1 / 120, V = () => new T.Vector3(), Qn = () => new T.Quaternion();

interface Chain { bones: T.Bone[]; rest: T.Vector3[]; len: number[]; dir: T.Vector3[]; p: T.Vector3[]; o: T.Vector3[] }
interface Ball { bone: T.Bone; off: T.Vector3; r: number; at: T.Vector3 }

export class AvatarRig {
  readonly group = new T.Group();
  readonly bones = new Map<string, T.Bone>();
  private morphed: T.Mesh[] = []; private chains: Chain[] = []; private balls: Ball[] = []; private acc = 0; private pelvisRest = V();
  private fringe: T.Bone[] = []; private lastHead = Qn(); private fr = { x: 0, z: 0, vx: 0, vz: 0 };
  private t1 = V(); private t2 = V(); private q1 = Qn(); private q2 = Qn(); private q3 = Qn(); private hit = V();
  /** Height of the furniture under a point, or -1 when there is none. Set by the scene; braids rest on it. */
  surface: ((x: number, z: number) => number) | null = null; frontEdge = -.16;
  private constructor(readonly scene: T.Object3D) {
    this.group.add(scene);
    scene.traverse(o => {
      if ((o as T.Bone).isBone) this.bones.set(o.name, o as T.Bone);
      const m = o as T.Mesh; if (m.isMesh) { m.frustumCulled = false; m.castShadow = true; m.receiveShadow = !/face|eyeball|hair|teeth|cavity/.test(m.name); if (m.morphTargetDictionary) this.morphed.push(m); }
    });
    const missing = REQUIRED_BONES.filter(b => !this.bones.has(b)), face = this.morphed.find(m => m.name === 'face'), mm = REQUIRED_MORPHS.filter(n => face?.morphTargetDictionary?.[n] === undefined);
    if (missing.length || mm.length) throw new Error(`Character file is incomplete: ${[...missing, ...mm].join(', ')}`);
    this.pelvisRest.copy(this.bones.get('pelvis')!.position); this.group.updateMatrixWorld(true);
    for (const s of ['R', 'L']) {
      const bones = Array.from({ length: 12 }, (_, i) => this.bones.get(`braid_${s}_${String(i + 1).padStart(2, '0')}`)!), rest = bones.map(b => b.getWorldPosition(V()));
      const end = rest[11]!.clone().multiplyScalar(2).sub(rest[10]!); rest.push(end); const dir = bones.map((_, i) => rest[i + 1]!.clone().sub(rest[i]!));
      this.chains.push({ bones, rest, len: dir.map(d => d.length()), dir: dir.map(d => d.normalize()), p: rest.map(r => r.clone()), o: rest.map(r => r.clone()) });
    }
    const ball = (b: string, x: number, y: number, z: number, r: number) => this.balls.push({ bone: this.bones.get(b)!, off: new T.Vector3(x, y, z), r, at: V() });
    ball('chest', 0, .06, .01, .115); ball('chest', .07, .12, 0, .085); ball('chest', -.07, .12, 0, .085); ball('spine', 0, .03, .02, .105); ball('pelvis', .06, -.02, 0, .115); ball('pelvis', -.06, -.02, 0, .115); ball('neck', 0, .02, 0, .062);
    for (const s of ['R', 'L']) { const k = s === 'R' ? -1 : 1; ball(`upperarm_${s}`, k * .02, -.08, 0, .05); ball(`forearm_${s}`, 0, -.02, 0, .045); ball(`thigh_${s}`, k * .01, -.14, 0, .085); ball(`thigh_${s}`, k * .02, -.32, 0, .07); }
    this.fringe = ['fringe_1', 'fringe_2', 'fringe_3'].map(n => this.bones.get(n)!).filter(Boolean);
  }
  static async load(url: string, onProgress?: (f: number) => void): Promise<AvatarRig> {
    const g = await new GLTFLoader().loadAsync(url, e => { if (e.total) onProgress?.(e.loaded / e.total); });
    return new AvatarRig(g.scene);
  }
  apply(p: PoseOut) {
    this.group.position.fromArray(p.rootPos); this.group.quaternion.fromArray(p.rootQ);
    this.bones.get('pelvis')!.position.copy(this.pelvisRest).add(this.t1.fromArray(p.pelvis));
    p.joints.forEach((q, n) => this.bones.get(n)?.quaternion.fromArray(q));
    for (const m of this.morphed) { const d = m.morphTargetDictionary!, w = m.morphTargetInfluences!; for (const n in d) w[d[n]!] = p.morphs[n] ?? 0; }
  }
  /** Braids: position-based chain at a fixed step, so motion is the same at any frame rate. */
  physics(dt: number, enabled = true) {
    this.group.updateMatrixWorld(true); const head = this.bones.get('head')!, hq = head.getWorldQuaternion(this.q1).clone();
    for (const b of this.balls) b.bone.localToWorld(b.at.copy(b.off));
    this.acc = Math.min(this.acc + dt, .1); let n = 0; while (this.acc >= STEP) { this.acc -= STEP; n++; }
    for (const c of this.chains) {
      const anchor = c.bones[0]!.getWorldPosition(V());
      if (c.p[0]!.distanceTo(anchor) > .6) this.resetChain(c, anchor, hq);
      const a0 = c.p[0]!.clone();
      for (let k = 1; k <= n; k++) {
        c.p[0]!.lerpVectors(a0, anchor, k / n);
        for (let i = 1; i < c.p.length; i++) {
          const p = c.p[i]!, o = c.o[i]!; this.t1.copy(p).sub(o).multiplyScalar(.978); o.copy(p); p.add(this.t1); p.y -= 9.8 * STEP * STEP;
          if (i < 4) { this.t2.copy(c.dir[i - 1]!).applyQuaternion(hq).multiplyScalar(c.len[i - 1]!).add(c.p[i - 1]!); p.lerp(this.t2, [.10, .03, .01][i - 1]!); }
        }
        for (let it = 0; it < 3; it++) {
          for (let i = 1; i < c.p.length; i++) { const a = c.p[i - 1]!, p = c.p[i]!; this.t1.copy(p).sub(a); const l = this.t1.length() || 1e-6; this.t1.multiplyScalar((l - c.len[i - 1]!) / l); if (i === 1) p.sub(this.t1); else { p.addScaledVector(this.t1, -.6); a.addScaledVector(this.t1, .4); } }
          for (let i = 2; i < c.p.length; i++) { const p = c.p[i]!; for (const b of this.balls) { this.t1.copy(p).sub(b.at); const l = this.t1.length(), r = b.r + .022; if (l < r && l > 1e-5) this.push(p, c.o[i]!, this.hit.copy(this.t1).multiplyScalar((r - l) / l)); }
            if (p.y < .03) this.push(p, c.o[i]!, this.hit.set(0, .03 - p.y, 0));
            if (this.surface && p.z < this.frontEdge + .02) { const top = this.surface(p.x, p.z) + .024, up = top - p.y, fwd = this.frontEdge + .02 - p.z; if (up > 0 && top > .03) this.push(p, c.o[i]!, up < .14 || fwd > .1 ? this.hit.set(0, up, 0) : this.hit.set(0, 0, fwd)); } }
        }
      }
      if (!enabled) this.resetChain(c, anchor, hq);
      const parentQ = this.q3.copy(hq);
      c.bones.forEach((b, i) => { this.t1.copy(c.p[i + 1]!).sub(c.p[i]!).normalize(); this.t2.copy(c.dir[i]!).applyQuaternion(hq); const w = this.q2.setFromUnitVectors(this.t2, this.t1).multiply(hq); b.quaternion.copy(parentQ).invert().multiply(w); parentQ.copy(w); });
    }
    if (this.fringe.length && dt > 0) {
      const d = this.lastHead.clone().invert().multiply(hq), s = this.fr, k = Math.min(dt, .033); this.lastHead.copy(hq); const ax = d.x * 2 / k, az = d.z * 2 / k + d.y * 1.2 / k;
      s.vx += (-s.x * 90 - s.vx * 9 - ax * 2.2) * k; s.vz += (-s.z * 90 - s.vz * 9 - az * 2.2) * k; s.x = T.MathUtils.clamp(s.x + s.vx * k, -.16, .16); s.z = T.MathUtils.clamp(s.z + s.vz * k, -.2, .2);
      this.fringe.forEach((b, i) => b.rotation.set(Math.max(-.06, s.x) * (.3 + i * .35), 0, s.z * (.3 + i * .35)));
    }
  }
  /** Moves a braid point out of a solid without turning the correction into speed, and lets it drag on contact. */
  private push(p: T.Vector3, o: T.Vector3, d: T.Vector3) { p.add(d); o.add(d).lerp(p, .06); }
  private resetChain(c: Chain, anchor: T.Vector3, _hq: T.Quaternion) { c.p[0]!.copy(anchor); for (let i = 1; i < c.p.length; i++) { c.p[i]!.copy(c.p[i - 1]!).addScaledVector(this.t1.set(0, -1, -.12).normalize(), c.len[i - 1]!); } c.p.forEach((p, i) => c.o[i]!.copy(p)); }
  headWorld(out: T.Vector3) { return this.bones.get('head')!.localToWorld(out.set(0, .08, .05)); }
  stats() { let tris = 0; this.scene.traverse(o => { const m = o as T.Mesh; if (m.isMesh) tris += (m.geometry.index?.count ?? 0) / 3; }); return { triangles: tris, bones: this.bones.size }; }
  dispose() {
    this.scene.traverse(o => { const m = o as T.Mesh; if (!m.isMesh) return; m.geometry.dispose(); (m as T.SkinnedMesh).skeleton?.dispose(); for (const x of ([] as T.Material[]).concat(m.material)) { for (const v of Object.values(x)) if (v instanceof T.Texture) v.dispose(); x.dispose(); } });
    this.group.removeFromParent();
  }
}
