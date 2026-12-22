/**
 * WatchMicroView.tsx — the wrist micro-card (AVT-203).
 * A circular OLED face: the expression badge in the middle, the one-sentence
 * watch summary under it, and a pulse ring while JARVIS speaks. No lists, ever.
 */
import React from 'react';
import { View, Text, Image, StyleSheet } from 'react-native';
import type { AvatarEvent } from '../avatar/jinxAvatarSpec';

export interface WatchMicroViewProps {
  event: AvatarEvent;
  expressionImage?: number;     // assets/expressions/*.png
}

export const WatchMicroView: React.FC<WatchMicroViewProps> = ({ event, expressionImage }) => {
  const speaking = event.state === 'SPEAKING' || event.state === 'EXCITED' || event.state === 'LAUGHING';
  return (
    <View style={styles.oled}>
      <View style={[styles.ring, speaking && styles.ringOn, { opacity: 0.5 + event.audio_level / 2 }]} />
      {expressionImage
        ? <Image source={expressionImage} style={styles.badge} resizeMode="cover" />
        : <Text style={styles.expr}>{event.expression}</Text>}
      <Text style={styles.summary} numberOfLines={2}>
        {event.watch_summary || event.caption || ''}
      </Text>
    </View>
  );
};

const styles = StyleSheet.create({
  oled: {
    width: 192, height: 192, borderRadius: 96, backgroundColor: '#000',
    alignItems: 'center', justifyContent: 'center', overflow: 'hidden',
  },
  ring: {
    position: 'absolute', width: 176, height: 176, borderRadius: 88,
    borderWidth: 2, borderColor: '#1890C2',
  },
  ringOn: { borderWidth: 4, borderColor: '#38bdf8' },
  badge: { width: 72, height: 72, borderRadius: 36 },
  expr: { color: '#38bdf8', fontSize: 11 },
  summary: { color: '#D7E3F4', fontSize: 12, textAlign: 'center', paddingHorizontal: 26, marginTop: 8 },
});

export default WatchMicroView;
