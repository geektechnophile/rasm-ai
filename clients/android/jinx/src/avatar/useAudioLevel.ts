/**
 * useAudioLevel.ts — normalized RMS amplitude at 30 Hz (AVT-201).
 * The level lives in a mutable ref and only a throttled state mirror updates React,
 * so 30 Hz of audio never causes 30 re-renders. Read .current in animation frames.
 */
import { useEffect, useRef, useState, type MutableRefObject } from 'react';
import { Audio } from 'expo-av';

export interface AudioLevel {
  level: MutableRefObject<number>;   // 0.0 – 1.0, safe to read every frame
  micOn: boolean;
  startMic: () => Promise<void>;
  stopMic: () => void;
  /** Feed the speaker's own RMS here (Piper/XTTS playback) so lips track the voice. */
  push: (rms: number) => void;
}

export function useAudioLevel(): AudioLevel {
  const level = useRef(0);
  const [micOn, setMicOn] = useState(false);
  const recording = useRef<Audio.Recording | null>(null);
  const decay = useRef<ReturnType<typeof setInterval> | null>(null);

  // 30 Hz smoothing: rise fast, fall slow — lips look alive, never jittery.
  const push = (rms: number) => {
    const v = Math.max(0, Math.min(1, rms));
    level.current = v > level.current ? v : level.current * 0.82 + v * 0.18;
  };

  useEffect(() => {
    decay.current = setInterval(() => { level.current *= 0.9; }, 33);   // 30 Hz
    return () => { if (decay.current) clearInterval(decay.current); };
  }, []);

  const startMic = async () => {
    await Audio.requestPermissionsAsync();
    await Audio.setAudioModeAsync({ allowsRecordingIOS: true, playsInSilentModeIOS: true });
    const rec = new Audio.Recording();
    await rec.prepareToRecordAsync(Audio.RecordingOptionsPresets.LOW_QUALITY);
    // metering gives dBFS; normalize roughly to 0..1
    rec.setProgressUpdateInterval(33);
    rec.setOnRecordingStatusUpdate((s) => {
      if (s.isRecording && typeof s.metering === 'number') push((s.metering + 60) / 60);
    });
    await rec.startAsync();
    recording.current = rec;
    setMicOn(true);
  };

  const stopMic = () => {
    recording.current?.stopAndUnloadAsync().catch(() => {});
    recording.current = null;
    setMicOn(false);
    level.current = 0;
  };

  return { level, micOn, startMic, stopMic, push };
}

export default useAudioLevel;
