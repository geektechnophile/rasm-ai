/**
 * useAvatarSocket.ts — the local avatar stream (AVT-103).
 * Connects to ws://<laptop>:8765/avatar, reconnects in under 2 seconds, and falls
 * back to IDLE the moment the laptop is unreachable. Never touches the internet.
 */
import { useEffect, useRef, useState } from 'react';
import type { AvatarEvent } from './jinxAvatarSpec';

const IDLE: AvatarEvent = {
  state: 'IDLE', expression: 'sly_smirk', persona: 'architect',
  intensity: 0.0, audio_level: 0.0, caption: '', watch_summary: '',
};

export interface AvatarSocket {
  event: AvatarEvent;
  connected: boolean;
}

export function useAvatarSocket(url: string): AvatarSocket {
  const [event, setEvent] = useState<AvatarEvent>(IDLE);
  const [connected, setConnected] = useState(false);
  const ws = useRef<WebSocket | null>(null);
  const retry = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    let alive = true;
    const connect = () => {
      const socket = new WebSocket(url);
      ws.current = socket;
      socket.onopen = () => { if (alive) setConnected(true); };
      socket.onmessage = (m) => {
        try {
          const message = JSON.parse(m.data);
          if (message.type === 'avatar.event') setEvent(message.payload);
        } catch { /* a torn frame is not an event */ }
      };
      socket.onclose = () => {
        if (!alive) return;
        setConnected(false);
        setEvent(IDLE);                        // offline from the laptop: the face rests
        retry.current = setTimeout(connect, 1500);   // under two seconds (acceptance)
      };
      socket.onerror = () => socket.close();
    };
    connect();
    return () => {
      alive = false;
      if (retry.current) clearTimeout(retry.current);
      ws.current?.close();
    };
  }, [url]);

  return { event, connected };
}

export default useAvatarSocket;
