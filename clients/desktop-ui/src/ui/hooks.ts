import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from 'react';
import type { AvatarController, View } from '../core/controller';
import type { Session } from '../platform/session';
import type { MicState } from '../platform/Microphone';
export const useView = (c: AvatarController): View => useSyncExternalStore(c.subscribe, c.getView);
export function useHidden() { const [h, s] = useState(document.hidden); useEffect(() => { const f = () => s(document.hidden); document.addEventListener('visibilitychange', f); return () => document.removeEventListener('visibilitychange', f); }, []); return h; }
/** Hold to talk, or tap once to start and once to finish. Hands-free mode just switches the microphone on and off. */
export function useMic(s: Session) {
  const [state, set] = useState<MicState>(s.mic.state), latched = useRef(false), at = useRef(0), mode = useView(s.ctl).settings.mic;
  useEffect(() => { s.mic.onState = st => { set(st); if (st === 'blocked') s.ctl.notify('The microphone is blocked for this page. Allow it in your browser, or type instead.', 'error'); if (st === 'missing') s.ctl.notify('No microphone was found. You can type instead.', 'error'); if (st === 'off' || st === 'blocked' || st === 'missing') latched.current = false; }; return () => { s.mic.onState = () => {}; }; }, [s]);
  useEffect(() => { s.mic.close(); }, [mode, s]);
  const live = state === 'open' || state === 'hearing' || state === 'asking';
  const down = useCallback(() => { if (mode === 'handsfree') { if (live) s.mic.close(); else void s.mic.open('handsfree'); return; } if (latched.current) { latched.current = false; s.mic.close(); at.current = 0; return; } at.current = performance.now(); void s.mic.open('hold'); }, [mode, live, s]);
  const up = useCallback(() => { if (mode === 'handsfree' || !at.current) return; if (s.mic.state === 'asking' || performance.now() - at.current < 300) { if (s.mic.state === 'asking' || s.mic.state === 'hearing') latched.current = true; } else s.mic.close(); at.current = 0; }, [mode, s]);
  return { state, live, down, up, mode };
}
export function useKeys(s: Session, mic: { down(): void; up(): void }) {
  useEffect(() => {
    const free = (t: EventTarget | null) => !(t instanceof HTMLElement && t.closest('input,textarea,select,button,a,summary,dialog'));
    const dn = (e: KeyboardEvent) => { if (e.key === 'Escape' && s.ctl.busy && !document.querySelector('dialog[open]')) s.ctl.cancel('keyboard'); else if (e.code === 'Space' && !e.repeat && free(e.target)) { e.preventDefault(); mic.down(); } };
    const up = (e: KeyboardEvent) => { if (e.code === 'Space' && free(e.target)) mic.up(); };
    addEventListener('keydown', dn); addEventListener('keyup', up); return () => { removeEventListener('keydown', dn); removeEventListener('keyup', up); };
  }, [s, mic.down, mic.up]); // eslint-disable-line react-hooks/exhaustive-deps
}
export function statusText(v: View, mic: MicState): string {
  if (v.link === 'connecting') return 'Connecting'; if (v.link === 'offline') return 'Offline';
  if (v.conversation === 'listening') return 'Listening'; if (v.conversation === 'thinking') return 'Thinking'; if (v.conversation === 'speaking') return 'Speaking';
  if (v.posture === 'sleeping') return 'Asleep'; return mic === 'open' ? 'Ready, microphone on' : 'Ready';
}
