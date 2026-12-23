import { lazy, Suspense, useEffect, useRef, useState } from 'react';
import type { Session } from '../platform/session';
import type { StageStats } from '../render/Stage3D';
import { PROMPTS } from '../backend/hardcoded/HardcodedBackend';
import { Caption, Icon } from './bits';
import { statusText, useKeys, useMic, useView } from './hooks';
import { SettingsDialog } from './SettingsDialog';
import { Stage } from './Stage';
const DEV_TOOLS = import.meta.env.DEV || import.meta.env.VITE_DEV_PANEL === '1';
const DevPanel = DEV_TOOLS ? lazy(() => import('./DevPanel')) : null;
export function Dock({ s }: { s: Session }) {
  const v = useView(s.ctl), mic = useMic(s), [text, setText] = useState(''), [open, setOpen] = useState(false), [stats, setStats] = useState<StageStats | null>(null), log = useRef<HTMLDivElement>(null), dev = DEV_TOOLS && new URLSearchParams(location.search).has('dev'), demo = s.config.backend === 'hardcoded', name = s.config.assistantName;
  useKeys(s, mic); const status = statusText(v, mic.state), busy = v.conversation === 'speaking' || v.conversation === 'thinking';
  useEffect(() => { const e = log.current; if (e && v.messages.length) e.scrollTo({ top: e.scrollHeight, behavior: v.settings.motion === 'full' ? 'smooth' : 'auto' }); }, [v.messages, v.conversation, v.settings.motion]);
  const talk = PROMPTS.filter(p => !p.move), moves = PROMPTS.filter(p => p.move), chip = (t: string) => <button key={t} className="chip" onClick={() => s.ctl.say(t)}>{t}</button>;
  return <main className={`dock ${v.conversation}`}>
    <section className="stage" aria-label={`${name}, your assistant`}>
      <Stage s={s} {...(dev ? { onStats: setStats } : {})} />
      <div className="who"><h1>{name}</h1><p role="status" data-state={v.link !== 'online' ? 'off' : v.conversation}>{status}</p></div>
      <div className="tools"><button className="icon" aria-pressed={v.settings.muted} aria-label={v.settings.muted ? 'Turn sound on' : 'Turn sound off'} onClick={() => s.ctl.setSettings({ muted: !v.settings.muted })}><Icon n={v.settings.muted ? 'mute' : 'sound'} /></button><button className="icon" aria-label="Settings" onClick={() => setOpen(true)}><Icon n="gear" /></button></div>
      <Caption ctl={s.ctl} view={v} />
      {dev && DevPanel && <Suspense fallback={null}><DevPanel s={s} stats={stats} /></Suspense>}
    </section>
    <section className="talk" aria-label="Conversation">
      <div className="log" ref={log} tabIndex={0} role="log" aria-label="Messages">
        {!v.messages.length && <div className="start">{demo ? <><h2>Say something to {name}</h2><p>Type, use the microphone, or pick a line. This demo knows these lines only.</p><h3>Talk</h3><div className="chips">{talk.map(p => chip(p.text))}</div><h3>Move</h3><div className="chips">{moves.map(p => chip(p.text))}</div></> : <><h2>Say something to {name}</h2><p>Type below or use the microphone.</p></>}</div>}
        {v.messages.map(m => <div key={m.id} className={`msg ${m.who}`}><span className="sr">{m.who === 'you' ? 'You said: ' : `${name} said: `}</span><p>{m.text}</p>{m.sample && <small>Sample phrase. The demo does not recognise real speech.</small>}{m.stopped && <small>Stopped</small>}</div>)}
        {v.partial && <div className="msg you partial"><p>{v.partial}</p></div>}
        {v.conversation === 'thinking' && <div className="msg avatar wait" aria-hidden><p><i /><i /><i /></p></div>}
      </div>
      {v.notice && <div className={`notice ${v.notice.kind}`} role={v.notice.kind === 'error' ? 'alert' : 'status'}><span>{v.notice.text}</span><button className="icon" aria-label="Dismiss" onClick={() => s.ctl.dismiss()}><Icon n="close" /></button></div>}
      {demo && v.messages.length > 0 && <div className="strip" role="group" aria-label="Lines to try">{PROMPTS.map(p => chip(p.text))}</div>}
      <form className="composer" onSubmit={e => { e.preventDefault(); if (text.trim()) { s.ctl.say(text); setText(''); } }}>
        <button type="button" className={`micb ${mic.live ? 'live' : ''}`} aria-pressed={mic.live} aria-label={mic.live ? 'Stop microphone' : mic.mode === 'hold' ? 'Hold or tap to talk' : 'Turn microphone on'} title={mic.mode === 'hold' ? 'Hold or tap to talk (Space)' : 'Microphone'} onPointerDown={e => { if (e.button === 0) { e.currentTarget.setPointerCapture(e.pointerId); mic.down(); } }} onPointerUp={mic.up} onPointerCancel={mic.up} onKeyDown={e => { if ((e.key === ' ' || e.key === 'Enter') && !e.repeat) { e.preventDefault(); mic.down(); } }} onKeyUp={e => { if (e.key === ' ' || e.key === 'Enter') { e.preventDefault(); mic.up(); } }} onContextMenu={e => e.preventDefault()}><Icon n="mic" /></button>
        <input value={text} onChange={e => setText(e.target.value)} placeholder={mic.live ? 'Microphone is on' : `Message ${name}`} aria-label={`Message ${name}`} autoComplete="off" enterKeyHint="send" maxLength={1000} />
        {busy && !text.trim() ? <button type="button" className="send stop" onClick={() => s.ctl.cancel('button')} aria-label="Stop reply" title="Stop (Esc)"><Icon n="stop" fill /></button> : <button className="send" disabled={!text.trim()} aria-label="Send"><Icon n="send" /></button>}
      </form>
    </section>
    <SettingsDialog s={s} open={open} onClose={() => setOpen(false)} />
  </main>;
}
