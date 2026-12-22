/**
 * The pocket tier (sections 2 and 14.2): hold to talk, a walking debate at home or
 * from the debate packs away from home, and the floating face. Installed with adb;
 * no app store, no analytics, no ads. Android rules of section 14.1: a foreground
 * microphone service while the app is open, allowBackup="false", and sync that works
 * on Wi-Fi without internet.
 */
import React, { useEffect, useRef, useState } from "react";
import { View, Text, Pressable, StyleSheet, NativeModules } from "react-native";
import { SyncClient } from "../shared/sync-client.js";
import { Debate, rollingCache } from "../shared/synckit.js";

const SERVER = "https://jarvis.lan:8444";     // found by the saved address + the certificate

export default function App() {
  const client = useRef(new SyncClient({ url: SERVER, device: "phone-1" })).current;
  const [face, setFace] = useState("calm");
  const [line, setLine] = useState("Hold to talk.");
  const [debate, setDebate] = useState(null);
  const [cache, setCache] = useState(null);
  const recording = useRef(false);

  useEffect(() => {
    // Sync at once while the app is open; otherwise Android runs it about every 15 min.
    const t = setInterval(async () => {
      const out = await client.sync();
      if (out.offline) setLine("Offline. Everything is queued.");
      const c = await client.cache().catch(() => null);
      if (c && !c.error) setCache(rollingCache(c));
    }, 60_000);
    return () => clearInterval(t);
  }, []);

  const holdIn = async () => {
    recording.current = true;
    setFace("listening");
    setLine("Listening...");
    await NativeModules.Capture.start();      // the foreground microphone service
  };

  const holdOut = async () => {
    if (!recording.current) return;
    recording.current = false;
    const { text, audioSha, battery } = await NativeModules.Capture.stop();
    // Above 20% battery the phone transcribes here; below it, the laptop does it later.
    client.capture(battery > 20 ? text : null, audioSha);
    await client.sync();
    setFace("calm");
    setLine("Saved. It syncs at home.");
  };

  const askDebate = async () => {
    if (cache?.debate_packs?.length && !(await isHome())) {
      const q = cache.debate_packs[0].body.split("\n");
      setDebate(new Debate(q));                // walking debate away: the pack, one question at a time
      setLine(debate?.current() || q[0]);
      return;
    }
    setFace("thinking");
    const r = await client.turn?.("What should we think about?").catch(() => null);
    setFace("calm");
    setLine(r?.text || "Not answering right now.");
  };

  return (
    <View style={styles.screen}>
      <View style={styles.face}>
        <Text style={styles.eyes}>{face === "thinking" ? "- -" : face === "listening" ? "o o" : "^ ^"}</Text>
      </View>
      <Text style={styles.line}>{line}</Text>
      <Pressable onPressIn={holdIn} onPressOut={holdOut} style={styles.talk}>
        <Text style={styles.talkText}>hold to talk</Text>
      </Pressable>
      <Pressable onPress={askDebate} style={styles.secondary}>
        <Text>walking debate</Text>
      </Pressable>
    </View>
  );
}

async function isHome() {
  return (await fetch(SERVER + "/sync/v1/cache").then(() => true).catch(() => false));
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: "#0b0b0f", alignItems: "center", justifyContent: "center" },
  face: { padding: 24, borderRadius: 24, backgroundColor: "#15151c" },
  eyes: { color: "#7dd3fc", fontSize: 42, letterSpacing: 12 },
  line: { color: "#e5e7eb", margin: 24, fontSize: 18, textAlign: "center" },
  talk: { backgroundColor: "#2563eb", borderRadius: 999, paddingVertical: 18, paddingHorizontal: 48 },
  talkText: { color: "white", fontSize: 18 },
  secondary: { marginTop: 18, padding: 12 },
});
