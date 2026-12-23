import { Component, lazy, Suspense, useEffect, useState, type ReactNode } from 'react';
import type { Session } from '../platform/session';
import type { StageStats } from '../render/Stage3D';
import { FaceSprite } from '../render/FaceSprite';
import { useHidden } from './hooks';
const Stage3D = lazy(() => import('../render/Stage3D'));
const webgl2 = () => { try { return !!document.createElement('canvas').getContext('webgl2'); } catch { return false; } };
class Guard extends Component<{ onError(m: string): void; children: ReactNode }> { state = { bad: false }; static getDerivedStateFromError() { return { bad: true }; } componentDidCatch(e: Error) { this.props.onError(e.message); } render() { return this.state.bad ? null : this.props.children; } }
type Phase = 'loading' | 'ready' | 'failed' | 'flat';
export function Stage({ s, onStats }: { s: Session; onStats?(x: StageStats): void }) {
  const hidden = useHidden(), flat = new URLSearchParams(location.search).has('flat'), [phase, set] = useState<Phase>(() => (flat || !webgl2() ? 'flat' : 'loading')), [pct, setPct] = useState(0), [run, setRun] = useState(0), [lost, setLost] = useState(0);
  const why = flat || phase === 'flat' ? 'This device cannot show 3D, so a flat version is used.' : 'The 3D character could not be loaded.';
  useEffect(() => { if (!lost) return; if (lost > 3) { set('failed'); return; } set('loading'); const t = setTimeout(() => setRun(r => r + 1), 700); return () => clearTimeout(t); }, [lost]);
  if (phase === 'failed' || phase === 'flat') return <div className="flat"><FaceSprite ctl={s.ctl} /><p>{why} {phase === 'failed' && <button className="link" onClick={() => { setLost(0); setPct(0); set('loading'); setRun(r => r + 1); }}>Try again</button>}</p></div>;
  return <div className={`canvas ${phase}`}>
    <Guard key={run} onError={() => set('failed')}><Suspense fallback={null}><Stage3D ctl={s.ctl} hidden={hidden} onProgress={setPct} onReady={() => set('ready')} onError={m => { console.error(m); set('failed'); }} onLost={() => setLost(n => n + 1)} {...(onStats ? { onStats } : {})} /></Suspense></Guard>
    {phase === 'loading' && <div className="loading" role="status"><span>{lost ? 'Restoring the picture' : 'Loading character'}</span><progress max={1} value={pct} /></div>}
  </div>;
}
