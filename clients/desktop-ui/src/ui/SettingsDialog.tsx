import { useEffect, useRef, useState, type ReactNode } from 'react';
import type { Session } from '../platform/session';
import type { Settings } from '../core/settings';
import { useView } from './hooks';
import { Icon } from './bits';
const Row = ({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) => <label className="row"><span>{label}{hint && <small>{hint}</small>}</span>{children}</label>;
export function SettingsDialog({ s, open, onClose }: { s: Session; open: boolean; onClose(): void }) {
  const ref = useRef<HTMLDialogElement>(null), v = useView(s.ctl), o = v.settings, set = (p: Partial<Settings>) => s.ctl.setSettings(p), [sure, setSure] = useState(false);
  useEffect(() => { const d = ref.current!; if (open && !d.open) d.showModal(); if (!open && d.open) d.close(); setSure(false); }, [open]);
  const pick = <K extends keyof Settings>(k: K, opts: [string, string][]) => <select value={String(o[k])} onChange={e => set({ [k]: (typeof o[k] === 'number' ? Number(e.target.value) : e.target.value) } as Partial<Settings>)}>{opts.map(([a, b]) => <option key={a} value={a}>{b}</option>)}</select>;
  const tick = (k: 'muted' | 'captions' | 'cameraMoves' | 'keepHistory', inv = false) => <input type="checkbox" role="switch" checked={inv ? !o[k] : o[k]} onChange={e => set({ [k]: inv ? !e.target.checked : e.target.checked })} />;
  return <dialog ref={ref} className="settings" onClose={onClose} aria-labelledby="set-h" onClick={e => { if (e.target === ref.current) onClose(); }}><div className="sheet">
    <header><h2 id="set-h">Settings</h2><button className="icon" onClick={onClose} aria-label="Close settings"><Icon n="close" /></button></header>
    <h3>Sound</h3>
    <Row label="Speak replies aloud">{tick('muted', true)}</Row>
    <Row label="Volume"><input type="range" min={0} max={1} step={.05} value={o.volume} onChange={e => set({ volume: +e.target.value })} /></Row>
    <Row label="Captions">{tick('captions')}</Row>
    <Row label="Voice" hint="Who speaks the replies">{pick('voiceId', [
      ['en_male_michael', 'Michael — classic'],
      ['en_in_warm', 'Indian English — warm'], ['en_in_bright', 'Indian English — bright'], ['en_in_calm', 'Indian English — calm'],
      ['hi_warm', 'Hindi — warm'], ['hi_bright', 'Hindi — bright'], ['hi_calm', 'Hindi — calm'],
      ['te_warm', 'Telugu — warm'], ['te_bright', 'Telugu — bright'], ['te_calm', 'Telugu — calm'],
    ])}</Row>
    <h3>Microphone</h3>
    <Row label="How to talk">{pick('mic', [['hold', 'Hold or tap the button'], ['handsfree', 'Hands-free']])}</Row>
    <Row label="Persona" hint="Who answers you">{pick('persona', [['jarvis', 'Jarvis — warm, quick-witted'], ['architect', 'Architect — precise, dry'], ['skeptic', 'Skeptic — careful, honest'], ['lateral', 'Lateral — playful, surprising'], ['deadpool', 'Deadpool — sarcastic (one-sentence cap)']])}</Row>
    <h3>Movement</h3>
    <Row label="Motion">{pick('motion', [['full', 'Full'], ['calm', 'Calm'], ['reduced', 'Reduced']])}</Row>
    <Row label="Expression strength"><input type="range" min={0} max={1.3} step={.05} value={o.emotion} onChange={e => set({ emotion: +e.target.value })} /></Row>
    <Row label="Falls asleep after">{pick('sleepMinutes', [['1', '1 minute'], ['5', '5 minutes'], ['15', '15 minutes'], ['0', 'Never']])}</Row>
    <h3>Picture</h3>
    <Row label="Camera">{pick('framing', [['auto', 'Automatic'], ['face', 'Face'], ['half', 'Upper body'], ['full', 'Full body']])}</Row>
    <Row label="Smooth camera moves">{tick('cameraMoves')}</Row>
    <Row label="Detail">{pick('quality', [['auto', 'Automatic'], ['high', 'High'], ['medium', 'Medium'], ['low', 'Low']])}</Row>
    <h3>Privacy</h3>
    <Row label="Remember this conversation" hint="Text only, stored on this device">{tick('keepHistory')}</Row>
    <div className="row"><span>Delete conversation</span>{sure ? <span className="confirm"><button className="danger" onClick={() => { s.ctl.clearData(); onClose(); }}>Delete</button><button onClick={() => setSure(false)}>Keep</button></span> : <button onClick={() => setSure(true)}>Delete</button>}</div>
    <p className="credit">Connected to: {v.brain}. Voices: Kokoro-82M (Apache 2.0) and espeak-ng (GPL-3.0). Demo voice: Cori Samuel, from Hi-Fi TTS (NVIDIA, CC BY 4.0), made with Piper.</p>
  </div></dialog>;
}
