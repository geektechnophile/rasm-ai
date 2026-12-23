import type { AvatarBackend } from '../core/protocol';
import { HardcodedBackend } from './hardcoded/HardcodedBackend';
import { WebSocketBackend } from './WebSocketBackend';
export interface AppConfig { backend: 'hardcoded' | 'websocket'; url: string; token: string; assistantName: string }
/** The real assistant is the default. The hardcoded lines are a demo mode, chosen only by an explicit config. */
const FALLBACK: AppConfig = { backend: 'websocket', url: 'ws://127.0.0.1:8765/avatar', token: '', assistantName: 'Jinx' };
/** Read at start-up from public/config.json, so switching backend needs no rebuild. */
export async function loadConfig(): Promise<AppConfig> { try { const r = await fetch('config.json', { cache: 'no-store' }); return r.ok ? { ...FALLBACK, ...(await r.json() as Partial<AppConfig>) } : FALLBACK; } catch { return FALLBACK; } }
export const createBackend = (c: AppConfig): AvatarBackend => c.backend === 'websocket' ? new WebSocketBackend(c.url, c.token) : new HardcodedBackend();
