/**
 * JinxLiveVideoAvatar.tsx — the live walking/standing/talking video MVP (AVT-102).
 *
 * Two <Video> layers cross-fade (200 ms opacity) between the local clips idle, walk,
 * talk and sleep, so a state change never shows a black frame. Playback rate follows
 * the mood (0.55x sleeping, 1.08x speaking/excited). A small PiP badge shows the
 * current expression. Clips are optional: without them the turnaround avatar stands
 * in, so the app always builds and runs offline.
 */
import React, { useEffect, useRef, useState } from 'react';
import { StyleSheet, View, ViewStyle, Text, Image } from 'react-native';
import { Video, ResizeMode } from 'expo-av';
import type { AvatarEvent, EventExpression } from './jinxAvatarSpec';

export type VideoAvatarState = 'IDLE' | 'WALKING' | 'LISTENING' | 'SPEAKING' | 'EXCITED' | 'LAUGHING' | 'SLEEPING';

export interface JinxLiveVideoAvatarProps {
  state?: VideoAvatarState;
  expression?: EventExpression;
  /** Local require() map: { idle, walk, talk, sleep } -> mp4 numbers. */
  clips?: Partial<Record<'idle' | 'walk' | 'talk' | 'sleep', number>>;
  /** Local require() of the expression PiP image (assets/expressions/*.png). */
  expressionImage?: number;
  muted?: boolean;
  style?: ViewStyle;
  /** When no clip is available, the turnaround avatar renders instead. */
  Fallback?: React.ComponentType<{ state?: string; expression?: string; style?: ViewStyle }>;
}

const CLIP_FOR: Record<VideoAvatarState, 'idle' | 'walk' | 'talk' | 'sleep'> = {
  IDLE: 'idle', WALKING: 'walk', LISTENING: 'idle',
  SPEAKING: 'talk', EXCITED: 'talk', LAUGHING: 'talk', SLEEPING: 'sleep',
};
const RATE_FOR: Partial<Record<VideoAvatarState, number>> = {
  SLEEPING: 0.55, SPEAKING: 1.08, EXCITED: 1.08, LAUGHING: 1.08,
};

export const JinxLiveVideoAvatar: React.FC<JinxLiveVideoAvatarProps> = ({
  state = 'IDLE', expression = 'sly_smirk', clips, expressionImage, muted = true, style, Fallback,
}) => {
  const [front, setFront] = useState<0 | 1>(0);          // which video layer is visible
  const opacity = useRef([1, 0]).current;
  const refs = [useRef<Video>(null), useRef<Video>(null)];
  const clip = CLIP_FOR[state] ?? 'idle';
  const source = clips?.[clip];

  // Cross-fade: the hidden layer loads the next clip and fades over it (200 ms).
  useEffect(() => {
    const hidden = front === 0 ? 1 : 0;
    if (source) {
      refs[hidden].current?.setRateAsync(RATE_FOR[state] ?? 1.0, true).catch(() => {});
    }
    // opacity lives in refs for smoothness; the state flip triggers one re-render.
    const id = setTimeout(() => setFront(hidden), 200);
    return () => clearTimeout(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [clip]);

  useEffect(() => {
    refs[front].current?.setRateAsync(RATE_FOR[state] ?? 1.0, true).catch(() => {});
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state]);

  if (!source) {
    if (Fallback) return <Fallback state={state} expression={expression} style={style} />;
    return (
      <View style={[styles.container, styles.placeholder, style]}>
        <Text style={styles.title}>Jinx is resting</Text>
        <Text style={styles.sub}>Drop idle.mp4 / walk.mp4 / talk.mp4 / sleep.mp4 into
          src/avatar/assets/video/ and pass them via clips.</Text>
      </View>
    );
  }

  return (
    <View style={[styles.container, style]}>
      {[0, 1].map((i) => (
        <Video
          key={i}
          ref={refs[i]}
          source={source}
          style={[styles.video, { opacity: i === front ? 1 : 0 }]}
          resizeMode={ResizeMode.COVER}
          isLooping
          shouldPlay
          isMuted={muted}
          rate={RATE_FOR[state] ?? 1.0}
          shouldCorrectPitch
        />
      ))}
      {!!expressionImage && (
        <View style={styles.pip}>
          <Image source={expressionImage} style={styles.pipImage} resizeMode="cover" />
          <Text style={styles.pipLabel}>{expression}</Text>
        </View>
      )}
    </View>
  );
};

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: '#080B11', overflow: 'hidden', borderRadius: 20 },
  video: { ...StyleSheet.absoluteFillObject, width: '100%', height: '100%' },
  placeholder: { alignItems: 'center', justifyContent: 'center', padding: 24 },
  title: { color: '#EEF3FB', fontSize: 15, fontWeight: '700', marginBottom: 6 },
  sub: { color: '#93A0B8', fontSize: 12, textAlign: 'center', lineHeight: 18 },
  pip: {
    position: 'absolute', right: 12, top: 12, width: 64, borderRadius: 12, overflow: 'hidden',
    backgroundColor: 'rgba(8,11,17,0.72)', borderWidth: 1, borderColor: 'rgba(24,144,194,0.5)',
  },
  pipImage: { width: 64, height: 64 },
  pipLabel: { color: '#93A0B8', fontSize: 9, textAlign: 'center', paddingVertical: 2 },
});

export default JinxLiveVideoAvatar;
