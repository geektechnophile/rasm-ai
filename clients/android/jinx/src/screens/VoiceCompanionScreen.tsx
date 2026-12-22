/**
 * VoiceCompanionScreen.tsx — the complete companion UI (AVT-203).
 *
 * Four layouts behind one screen: Live Dock (small, always on top of the desk),
 * Stage (full-screen performance), Phone (the pocket companion). One prop flips
 * between the Live Video Avatar and the 3D Rig Avatar — nothing else changes.
 */
import React, { useState } from 'react';
import { View, Text, Pressable, StyleSheet } from 'react-native';
import { JinxLiveVideoAvatar } from '../avatar/JinxLiveVideoAvatar';
import { JinxTurnaroundAvatar } from '../avatar/JinxTurnaroundAvatar';
import type { AvatarEvent } from '../avatar/jinxAvatarSpec';

export type TriadMode = 'DOCK' | 'STAGE' | 'PHONE';

export interface VoiceCompanionScreenProps {
  event: AvatarEvent;
  connected: boolean;
  /** One toggle for the whole app: video MVP or the 3D rig. */
  rig?: boolean;
  mode?: TriadMode;
  onModeChange?: (mode: TriadMode) => void;
  onToggleRig?: () => void;
  clips?: Partial<Record<'idle' | 'walk' | 'talk' | 'sleep', number>>;
  Avatar3D?: React.ComponentType<{ state?: string; expression?: string; audioLevel?: number; style?: any }>;
  audioLevel?: number;
}

const MODES: TriadMode[] = ['DOCK', 'STAGE', 'PHONE'];

export const VoiceCompanionScreen: React.FC<VoiceCompanionScreenProps> = ({
  event, connected, rig = false, mode = 'PHONE', onModeChange, onToggleRig, clips, Avatar3D, audioLevel = 0,
}) => {
  const [live, setLive] = useState(mode);
  const stage = live === 'STAGE';
  return (
    <View style={[styles.screen, stage && styles.stage]}>
      <View style={[styles.dock, stage && styles.dockStage]}>
        {rig && Avatar3D ? (
          <Avatar3D state={event.state} expression={event.expression} audioLevel={audioLevel || event.audio_level} />
        ) : clips ? (
          <JinxLiveVideoAvatar state={event.state as any} expression={event.expression}
            clips={clips} Fallback={JinxTurnaroundAvatar as any} />
        ) : (
          <JinxTurnaroundAvatar state={event.state as any} expression={event.expression as any} />
        )}
        {!connected && <View style={styles.offline}><Text style={styles.offlineText}>offline — resting</Text></View>}
      </View>

      <Text style={styles.caption} numberOfLines={2}>{event.caption || '…'}</Text>

      <View style={styles.row}>
        {MODES.map((m) => (
          <Pressable key={m} onPress={() => { setLive(m); onModeChange?.(m); }}
            style={[styles.chip, live === m && styles.chipOn]}>
            <Text style={styles.chipText}>{m.toLowerCase()}</Text>
          </Pressable>
        ))}
        <Pressable onPress={onToggleRig} style={[styles.chip, rig && styles.chipOn]}>
          <Text style={styles.chipText}>{rig ? '3d' : 'video'}</Text>
        </Pressable>
      </View>
    </View>
  );
};

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: '#080B11', padding: 12 },
  stage: { padding: 0 },
  dock: { flex: 1, borderRadius: 20, overflow: 'hidden', minHeight: 240 },
  dockStage: { borderRadius: 0 },
  caption: { color: '#D7E3F4', fontSize: 15, textAlign: 'center', marginVertical: 10 },
  row: { flexDirection: 'row', justifyContent: 'center', gap: 10, paddingBottom: 8 },
  chip: { paddingHorizontal: 16, paddingVertical: 8, borderRadius: 999, backgroundColor: '#131A26' },
  chipOn: { backgroundColor: '#1890C2' },
  chipText: { color: '#D7E3F4', fontSize: 13, fontWeight: '600' },
  offline: { ...StyleSheet.absoluteFillObject, alignItems: 'center', justifyContent: 'center', backgroundColor: 'rgba(8,11,17,0.55)' },
  offlineText: { color: '#93A0B8', fontSize: 12 },
});

export default VoiceCompanionScreen;
