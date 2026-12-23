import { useState } from 'react';
import type { Session } from '../platform/session';
import { PROMPTS } from '../backend/hardcoded/HardcodedBackend';
import { FaceSprite } from '../render/FaceSprite';
import { Caption, Icon } from './bits';
import { statusText, useKeys, useMic, useView } from './hooks';
/** Wrist-sized view: pre-rendered face, one big button, a short list of lines. No 3D code is loaded. */
export function Watch({ s }: { s: Session }) {
  const v = useView(s.ctl), mic = useMic(s), [list, setList] = useState(false), busy = v.conversation === 'speaking' || v.conversation === 'thinking'; useKeys(s, mic);
  if (list) return <main className="watch list"><button className="wback" onClick={() => setList(false)}>Back</button>{PROMPTS.map(p => <button key={p.text} onClick={() => { s.ctl.say(p.text); setList(false); }}>{p.text}</button>)}</main>;
  return <main className={`watch ${v.conversation}`}>
    <button className="wface" aria-label="Choose a line to say" onClick={() => setList(true)}><FaceSprite ctl={s.ctl} fps={15} /></button>
    <div className="wtext" role="status">{v.notice ? <p className="wnote" onClick={() => s.ctl.dismiss()}>{v.notice.text}</p> : v.caption && v.settings.captions ? <Caption ctl={s.ctl} view={v} /> : <p>{statusText(v, mic.state)}</p>}</div>
    {busy ? <button className="wmic stop" aria-label="Stop reply" onClick={() => s.ctl.cancel('button')}><Icon n="stop" fill /></button> : <button className={`wmic ${mic.live ? 'live' : ''}`} aria-label={mic.live ? 'Stop microphone' : 'Hold or tap to talk'} aria-pressed={mic.live} onPointerDown={e => { e.currentTarget.setPointerCapture(e.pointerId); mic.down(); }} onPointerUp={mic.up} onContextMenu={e => e.preventDefault()}><Icon n="mic" /></button>}
  </main>;
}
