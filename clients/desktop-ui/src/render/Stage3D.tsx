import { useEffect, useMemo, useRef, useState } from 'react';
import { Canvas, useFrame, useThree } from '@react-three/fiber';
import * as T from 'three';
import type { AvatarController } from '../core/controller';
import { damp } from '../core/math';
import { AvatarRig, MODEL, type Quality } from './AvatarRig';
import { BACKDROP, cameraFor, loungeTop, Workshop, type Shot } from './Workshop';

export interface StageStats { fps: number; low: number; quality: Quality; triangles: number; drawCalls: number; loadMs: number }
interface Props { ctl: AvatarController; hidden: boolean; onProgress(f: number): void; onReady(): void; onError(m: string): void; onLost(): void; onStats?(s: StageStats): void }
const DOWN: Record<Quality, Quality> = { high: 'medium', medium: 'low', low: 'low' };
export const firstQuality = (): Quality => ((navigator.hardwareConcurrency || 4) <= 4 || matchMedia('(pointer: coarse)').matches ? 'medium' : 'high');

function Scene({ ctl, quality, dropQuality, onProgress, onReady, onError, onStats }: Omit<Props, 'hidden' | 'onLost'> & { quality: Quality; dropQuality(): void }) {
  const { scene, camera, size, gl } = useThree(), rig = useRef<AvatarRig | null>(null), shop = useRef<Workshop | null>(null), look = useRef<{ x: number; y: number; z: number; look: number } | null>(null);
  const perf = useRef({ frames: [] as number[], slow: 0, grace: 4, report: 0, loadMs: 0 });
  useEffect(() => { const w = new Workshop(quality); shop.current = w; scene.add(w.group); return () => { w.dispose(); shop.current = null; }; }, [scene, quality]);
  useEffect(() => {
    let off = false; const t0 = performance.now();
    AvatarRig.load(MODEL[quality], f => { if (!off) onProgress(f); }).then(r => { if (off) { r.dispose(); return; } rig.current?.dispose(); rig.current = r; scene.add(r.group); perf.current.loadMs = performance.now() - t0; perf.current.grace = 3; onReady(); }).catch((e: unknown) => { if (!off) onError(e instanceof Error ? e.message : 'The character could not be loaded.'); });
    return () => { off = true; };
  }, [quality, scene]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => () => { rig.current?.dispose(); rig.current = null; }, []);
  useFrame((_, dtRaw) => {
    const dt = Math.min(dtRaw, .25), s = ctl.getView().settings, cam = camera as T.PerspectiveCamera; const pose = ctl.update(dt, cam.position.toArray() as [number, number, number]);
    const r = rig.current; if (r) { r.apply(pose); r.surface = pose.lounge > .9 ? (x, z) => loungeTop(x, z, pose.dent) : null; r.physics(dt, s.motion !== 'reduced' || true); } shop.current?.update(pose, dt);
    const p = ctl.engine.posture, small = size.height < 250, shot: Shot = p === 'sleeping' || (ctl.engine.target === 'sleeping' && p === 'sitting') ? 'lying' : s.framing !== 'auto' ? s.framing : small ? 'face' : p === 'standing' && ctl.engine.target === 'standing' ? 'half' : 'full';
    const c = cameraFor(shot, size.width / size.height), l = look.current; if (!l || !s.cameraMoves) look.current = c; else { l.x = damp(l.x, c.x, .5, dt); l.y = damp(l.y, c.y, .5, dt); l.z = damp(l.z, c.z, .5, dt); l.look = damp(l.look, c.look, .5, dt); }
    const v = look.current!; cam.position.set(v.x, v.y, v.z); cam.lookAt(v.x, v.look, 0);
    const q = perf.current; q.frames.push(dtRaw); if (q.frames.length > 300) q.frames.shift(); q.grace -= dt; q.report += dt; const recent = q.frames.slice(-30), fps = recent.length / recent.reduce((a, b) => a + b, 0);
    q.slow = q.grace < 0 && fps < 30 && s.quality === 'auto' ? q.slow + dt : 0; if (q.slow > 5) { q.slow = 0; q.grace = 8; dropQuality(); }
    if (onStats && q.report > .5) { q.report = 0; const sorted = [...q.frames].sort((a, b) => b - a), n = Math.max(1, Math.floor(sorted.length / 100)); onStats({ fps, low: n / sorted.slice(0, n).reduce((a, b) => a + b, 0), quality, triangles: r?.stats().triangles ?? 0, drawCalls: gl.info.render.calls, loadMs: q.loadMs }); }
  });
  return null;
}
export default function Stage3D(p: Props) {
  const choice = useQuality(p.ctl), [auto, setAuto] = useState<Quality>(firstQuality), quality = choice === 'auto' ? auto : choice;
  const dpr = useMemo(() => Math.min(devicePixelRatio || 1, quality === 'high' ? 2 : quality === 'medium' ? 1.5 : 1), [quality]);
  return <Canvas flat dpr={dpr} shadows={quality === 'low' ? false : 'percentage'} frameloop={p.hidden ? 'never' : 'always'} camera={{ fov: 24, near: .05, far: 30, position: [0, 1.25, 3] }} gl={{ antialias: true, powerPreference: 'high-performance' }} aria-hidden
    onCreated={({ gl, scene }) => { scene.background = new T.Color(BACKDROP); gl.domElement.addEventListener('webglcontextlost', e => { e.preventDefault(); p.onLost(); }); }}>
    <Scene {...p} quality={quality} dropQuality={() => setAuto(q => DOWN[q])} />
  </Canvas>;
}
function useQuality(ctl: AvatarController) { const [q, set] = useState(ctl.getView().settings.quality); useEffect(() => ctl.subscribe(() => set(ctl.getView().settings.quality)), [ctl]); return q; }
