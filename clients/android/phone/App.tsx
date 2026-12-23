/**
 * The pocket tier — now wearing the Jinx face (the avatar sprints).
 * One screen, four layouts (Live Dock / Stage / Phone), one prop between the live
 * video avatar and the 3D rig. The avatar stream comes from the laptop's local
 * WebSocket and rests at IDLE when offline.
 */
import React, { useRef, useState } from "react";
import { View, Pressable, Text, StyleSheet } from "react-native";
import { VoiceCompanionScreen } from "../jinx/src/screens/VoiceCompanionScreen";
import { useAvatarSocket } from "../jinx/src/avatar/useAvatarSocket";
import { useAudioLevel } from "../jinx/src/avatar/useAudioLevel";
import { JinxTurnaroundAvatar } from "../jinx/src/avatar/JinxTurnaroundAvatar";
import { SyncClient } from "../shared/sync-client.js";

const AVATAR_WS = "ws://jarvis.lan:8765/avatar";
const SERVER = "https://jarvis.lan:8444";

export default function App() {
  const { event, connected } = useAvatarSocket(AVATAR_WS);
  const audio = useAudioLevel();
  const [rig, setRig] = useState(false);
  const client = useRef(new SyncClient({ url: SERVER, device: "phone-1" })).current;
  const [line, setLine] = useState("Hold to talk.");

  const holdIn = async () => {
    setLine("Listening...");
    await audio.startMic();                 // 30 Hz RMS drives the lips (AVT-201)
  };
  const holdOut = async () => {
    audio.stopMic();
    client.capture(null, null);             // the audio hash goes with the next sync
    await client.sync();
    setLine("Saved. It syncs at home.");
  };

  return (
    <View style={styles.app}>
      <VoiceCompanionScreen
        event={event}
        connected={connected}
        rig={rig}
        mode="PHONE"
        onToggleRig={() => setRig((r) => !r)}
        Avatar3D={undefined}                // drop JinxAvatar3D in when expo-gl is installed
        audioLevel={audio.level.current}
      />
      <View style={styles.row}>
        <Pressable onPressIn={holdIn} onPressOut={holdOut} style={styles.talk}>
          <Text style={styles.talkText}>hold to talk</Text>
        </Pressable>
        <Text style={styles.line}>{line}</Text>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  app: { flex: 1, backgroundColor: "#080B11" },
  row: { alignItems: "center", paddingBottom: 16 },
  talk: { backgroundColor: "#1890C2", borderRadius: 999, paddingVertical: 14, paddingHorizontal: 40 },
  talkText: { color: "#EEF3FB", fontSize: 16, fontWeight: "700" },
  line: { color: "#93A0B8", marginTop: 8, fontSize: 12 },
});
