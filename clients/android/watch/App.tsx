/**
 * The wrist tier (sections 2 and 14.3). No INTERNET permission: the watch cannot go
 * online by itself. Recording starts before anything is drawn (under 1 second), the
 * clip stays until the phone confirms it, the micro-roast is capped to one sentence
 * in code, and the time-box runs here and buzzes on the watch itself.
 */
import React, { useEffect, useRef, useState } from "react";
import { View, Text, Pressable, StyleSheet, NativeModules, Vibration } from "react-native";
import { oneSentence, Timebox } from "../shared/synckit.js";

export default function App() {
  const [eyes, setEyes] = useState("- -");
  const [line, setLine] = useState("");
  const [box, setBox] = useState(null);
  const pressed = useRef(false);

  const startGesture = async () => {
    pressed.current = true;
    setEyes("o o");
    await NativeModules.Recorder.start();     // state first, drawing later: under 1 second
    Vibration.vibrate(40);                    // the buzz when the first sound is really captured
    setTimeout(stopGesture, 10_000);          // up to ten seconds
  };

  const stopGesture = async () => {
    if (!pressed.current) return;
    pressed.current = false;
    const clip = await NativeModules.Recorder.stop();
    await NativeModules.Bridge.queue(clip);   // to the phone; deleted only after the phone confirms
    setLine("");
    setEyes("- -");
  };

  const nudge = (text) => {
    setLine(oneSentence(text));               // a strict one-sentence cap, applied in code
    Vibration.vibrate([0, 60, 120, 60]);
    setTimeout(() => setLine(""), 6000);      // the screen moves only for a few seconds
  };

  const startBox = (minutes) => {
    const b = new Timebox(minutes).start();   // 10, 20 or 30 — it runs on the watch itself
    setBox(b);
    const t = setInterval(() => {
      if (b.over()) {
        Vibration.vibrate([0, 200, 100, 200]);
        setLine("over");
        clearInterval(t);
      }
    }, 5000);
  };

  useEffect(() => {
    NativeModules.Bridge.onNudge?.(nudge);    // haptic cues travel with the next sync
  }, []);

  return (
    <Pressable onPressIn={startGesture} onPressOut={stopGesture} style={styles.face}>
      <Text style={styles.eyes}>{eyes}</Text>
      {!!line && <Text style={styles.line}>{line}</Text>}
      <View style={styles.row}>
        {[10, 20, 30].map((m) => (
          <Pressable key={m} onPress={() => startBox(m)} style={styles.box}>
            <Text style={styles.boxText}>{m}</Text>
          </Pressable>
        ))}
      </View>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  face: { flex: 1, backgroundColor: "#000", alignItems: "center", justifyContent: "center" },  // black OLED
  eyes: { color: "#38bdf8", fontSize: 30, letterSpacing: 10 },
  line: { color: "#e5e7eb", fontSize: 13, marginTop: 8, marginHorizontal: 12, textAlign: "center" },
  row: { flexDirection: "row", marginTop: 16 },
  box: { marginHorizontal: 6, padding: 8, borderRadius: 12, backgroundColor: "#111827" },
  boxText: { color: "#93c5fd", fontSize: 14 },
});
