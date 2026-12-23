import { AvatarController, type Storage } from '../core/controller';
import { readSettings } from '../core/settings';
import { createBackend, type AppConfig } from '../backend';
import { WebAudioPlayer } from './WebAudioPlayer';
import { Microphone } from './Microphone';
const storage: Storage = { get: k => { try { return localStorage.getItem(k); } catch { return null; } }, set: (k, v) => { try { localStorage.setItem(k, v); } catch { /* private mode */ } }, remove: k => { try { localStorage.removeItem(k); } catch { /* private mode */ } } };
export interface Session { config: AppConfig; ctl: AvatarController; mic: Microphone; player: WebAudioPlayer; backend: ReturnType<typeof createBackend>; dispose(): void }
export function createSession(config: AppConfig): Session {
  const player = new WebAudioPlayer(), mic = new Microphone(), backend = createBackend(config), reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const ctl = new AvatarController(backend, player, storage, readSettings(storage.get('avatar.settings'), reduced));
  mic.onStart = () => ctl.speechStart(); mic.onEnd = ms => ctl.speechEnd(ms, mic.takePcm() ?? undefined);
  const unlock = () => player.unlock(); addEventListener('pointerdown', unlock); addEventListener('keydown', unlock);
  const off = ctl.subscribe(() => { mic.avatarSpeaking = ctl.getView().conversation === 'speaking'; }); let last = performance.now();
  const timer = setInterval(() => { const n = performance.now(); ctl.tick(Math.min(5, (n - last) / 1000)); last = n; ctl.userLevel = mic.state === 'hearing' ? mic.level : null; }, 60); ctl.start();
  return { config, ctl, mic, player, backend, dispose() { clearInterval(timer); off(); removeEventListener('pointerdown', unlock); removeEventListener('keydown', unlock); mic.onStart = mic.onEnd = () => {}; mic.close(); ctl.dispose(); } };
}
