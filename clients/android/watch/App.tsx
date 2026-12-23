/**
 * The wrist tier — the Jinx micro-card on a circular OLED (AVT-203).
 * No INTERNET permission: everything arrives through the phone's sync or the
 * local WebSocket at home. The time-box still runs on the watch itself.
 */
import React, { useEffect, useState } from "react";
import { View, Pressable, Text, StyleSheet, Vibration } from "react-native";
import { WatchMicroView } from "../jinx/src/screens/WatchMicroView";
import { useAvatarSocket } from "../jinx/src/avatar/useAvatarSocket";
import { Timebox, oneSentence } from "../shared/synckit.js";

const AVATAR_WS = "ws://jarvis.lan:8765/avatar";

export default function App() {
  const { event } = useAvatarSocket(AVATAR_WS);
  const [box, setBox] = useState(null);
  const [note, setNote] = useState("");

  const startBox = (minutes) => {
    const b = new Timebox(minutes).start();
    setBox(b);
    const t = setInterval(() => {
      if (b.over()) {
        Vibration.vibrate([0, 200, 100, 200]);
        setNote("over");
        clearInterval(t);
      }
    }, 5000);
  };

  useEffect(() => {
    if (event.watch_summary) {
      setNote(oneSentence(event.watch_summary));   // one sentence, in code
      Vibration.vibrate([0, 60, 120, 60]);
      setTimeout(() => setNote(""), 6000);
    }
  }, [event.watch_summary]);

  return (
    <View style={styles.screen}>
      <WatchMicroView event={event} />
      {!!note && <Text style={styles.note}>{note}</Text>}
      <View style={styles.row}>
        {[10, 20, 30].map((m) => (
          <Pressable key={m} onPress={() => startBox(m)} style={styles.box}>
            <Text style={styles.boxText}>{m}</Text>
          </Pressable>
        ))}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: "#000", alignItems: "center", justifyContent: "center" },
  note: { color: "#e5e7eb", fontSize: 12, marginTop: 10, marginHorizontal: 14, textAlign: "center" },
  row: { flexDirection: "row", marginTop: 14 },
  box: { marginHorizontal: 6, padding: 8, borderRadius: 12, backgroundColor: "#111827" },
  boxText: { color: "#93c5fd", fontSize: 14 },
});
