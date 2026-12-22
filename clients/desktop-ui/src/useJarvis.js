/* One hook for the whole live connection: the chat stream, the face channel, the report the
   desktop app owes the host every 10 seconds, and the voice path of section 11.1 — push to talk
   in, sentences spoken back with their lip shapes, and talking over JARVIS to stop it. */
import { useCallback, useEffect, useRef, useState } from "react";

const wsBase = () => location.protocol === "app:"          // the Electron shell
  ? "ws://127.0.0.1:8400"
  : `${location.protocol === "https:" ? "wss" : "ws"}://${location.host}`;

export default function useJarvis() {
  const [messages, setMessages] = useState([]);       // the conversation on screen
  const [expression, setExpression] = useState(null); // what the face should show
  const [busy, setBusy] = useState(false);
  const [paused, setPaused] = useState(false);
  const [micOn, setMicOn] = useState(false);
  const [speakerOn, setSpeakerOn] = useState(true);
  const [lips, setLips] = useState(null);             // the mouth schedule of the sound playing now
  const [report, setReport] = useState({ idle_seconds: 0, on_ac: true });
  const [feed, setFeed] = useState([]);               // the run log: every live event, newest last
  const lastInput = useRef(Date.now());
  const wire = useRef(null);                          // the face channel
  const voice = useRef(null);                         // the voice channel
  const audio = useRef({ ctx: null, live: null, playing: null });
  const speaking = useRef({ left: "", session: 0 });

  // ---- the face channel ----
  useEffect(() => {
    let socket, retry;
    const connect = () => {
      socket = new WebSocket(`${wsBase()}/v1/events`);
      wire.current = socket;
      socket.onmessage = (event) => {
        const message = JSON.parse(event.data);
        if (message.type === "state.expression" && message.payload) setExpression(message.payload);
        else if (message.type !== "pong") setFeed((log) => [...log.slice(-200), message]);
      };
      socket.onclose = () => { retry = setTimeout(connect, 2000); };
    };
    connect();
    return () => { clearTimeout(retry); socket?.close(); };
  }, []);

  // Browsers keep an AudioContext suspended until a gesture. Resume it on the first touch.
  useEffect(() => {
    const wake = () => audio.current.ctx?.resume?.();
    window.addEventListener("pointerdown", wake);
    window.addEventListener("keydown", wake);
    return () => { window.removeEventListener("pointerdown", wake); window.removeEventListener("keydown", wake); };
  }, []);

  // ---- the report: idle time, mains power, and (Electron only) the GPU ----
  useEffect(() => {
    const touch = () => { lastInput.current = Date.now(); };
    for (const what of ["mousemove", "keydown", "click", "focus"]) window.addEventListener(what, touch);
    const beat = setInterval(async () => {
      const stats = window.jarvis ? await window.jarvis.hostStats() : {};
      const on_ac = stats.on_ac ?? (navigator.getBattery ? (await navigator.getBattery()).charging : true);
      const payload = {
        at: new Date().toISOString(),
        idle_seconds: stats.idle_seconds ?? Math.round((Date.now() - lastInput.current) / 1000),
        on_ac: on_ac !== false,
        gpu_temp_c: stats.gpu_temp_c ?? null,
        gpu_used_mb: stats.gpu_used_mb ?? null,
      };
      setReport(payload);
      if (wire.current?.readyState === 1) wire.current.send(JSON.stringify({ type: "host.heartbeat", payload }));
    }, 10_000);
    return () => {
      clearInterval(beat);
      for (const what of ["mousemove", "keydown", "click", "focus"]) window.removeEventListener(what, touch);
    };
  }, []);

  // ---- the voice channel (section 11.1) ----
  const voiceSocket = useCallback(() => {
    if (voice.current && voice.current.readyState <= 1) return voice.current;
    const socket = new WebSocket(`${wsBase()}/v1/voice/stream`);
    voice.current = socket;
    socket.onmessage = (event) => {
      const message = JSON.parse(event.data);
      setFeed((log) => [...log.slice(-200), { type: `voice.${message.type}`, at: new Date().toISOString() }]);
      if (message.type === "speech.start") {
        setExpression((e) => ({ ...(e ?? {}), state: "listening", ears: "pulse", eyes: "neutral" }));
      } else if (message.type === "transcript.final") {
        setExpression((e) => ({ ...(e ?? {}), state: "idle" }));
        sendRef.current(message.text, { energy: message.energy });
      } else if (message.type === "tts.chunk") {
        playRef.current(message);
      } else if (message.type === "barge_in") {
        stopPlayback();
        setExpression((e) => ({ ...(e ?? {}), state: "idle" }));
      } else if (message.type === "error") {
        setMessages((m) => [...m, { role: "error", text: message.error.message }]);
      }
    };
    return socket;
  }, []);

  const playChunk = useCallback((chunk) => {
    if (!speakerOn) return;
    const Ctx = window.AudioContext || window.webkitAudioContext;
    const ctx = audio.current.ctx ?? (audio.current.ctx = new Ctx());
    if (ctx.state === "suspended") ctx.resume();        // or the sound stays silent
    const bytes = Uint8Array.from(atob(chunk.audio), (c) => c.charCodeAt(0));
    const pcm = new Int16Array(bytes.buffer);
    const buffer = ctx.createBuffer(1, pcm.length, chunk.sample_rate);
    const sound = buffer.getChannelData(0);
    for (let i = 0; i < pcm.length; i++) sound[i] = pcm[i] / 32768;
    const source = ctx.createBufferSource();
    source.buffer = buffer;
    source.connect(ctx.destination);
    source.start();
    audio.current.playing = source;
    // The lips follow the audio clock (section 11.4): schedule times start when the sound does.
    setLips({ moves: chunk.lips, loudness: chunk.loudness, hasTimings: chunk.has_timings,
              t0: performance.now(), seconds: chunk.audio_ms / 1000 });
    source.onended = () => {
      if (audio.current.playing === source) { audio.current.playing = null; setLips(null); }
    };
  }, [speakerOn]);

  const stopPlayback = useCallback(() => {
    try { audio.current.playing?.stop(); } catch { /* already gone */ }
    audio.current.playing = null;
    setLips(null);
  }, []);

  // push to talk: hold, speak, let go (the wake word is optional and off by default)
  const pushToTalk = useCallback(async (down) => {
    if (paused) return;
    if (!down) {
      voiceSocket().readyState === 1 && voiceSocket().send(JSON.stringify({ type: "flush" }));
      audio.current.live?.stream.getTracks().forEach((t) => t.stop());
      audio.current.live?.node.disconnect();
      audio.current.live = null;
      setMicOn(false);
      return;
    }
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, channelCount: 1, sampleRate: 16000 } });
    } catch (e) {
      setMicOn(false);
      setMessages((m) => [...m, { role: "error", text:
        `No microphone (${e.name}). On WSL the mic must be passed through from Windows; otherwise use the phone.` }]);
      return;
    }
    stopPlayback();                                     // barge in: the owner talks, JARVIS listens
    const Ctx = window.AudioContext || window.webkitAudioContext;
    const ctx = audio.current.ctx ?? (audio.current.ctx = new Ctx());
    const source = ctx.createMediaStreamSource(stream);
    const node = ctx.createScriptProcessor(4096, 1, 1);
    const socket = voiceSocket();
    node.onaudioprocess = (event) => {
      const sound = event.inputBuffer.getChannelData(0);
      const pcm = new Int16Array(sound.length);
      for (let i = 0; i < sound.length; i++) pcm[i] = Math.max(-1, Math.min(1, sound[i])) * 32767;
      const raw = new Uint8Array(pcm.buffer);
      let binary = "";
      for (const byte of raw) binary += String.fromCharCode(byte);
      if (socket.readyState === 1) {
        socket.send(JSON.stringify({ type: "audio", pcm: btoa(binary),
                                     dur_ms: Math.round((sound.length / ctx.sampleRate) * 1000) }));
      }
    };
    source.connect(node);
    const mute = ctx.createGain();                      // the mic must never feed the speakers
    mute.gain.value = 0;
    node.connect(mute);
    mute.connect(ctx.destination);
    audio.current.live = { stream, node, source };
    setMicOn(true);
    setExpression((e) => ({ ...(e ?? {}), state: "listening", ears: "pulse", eyes: "neutral" }));
  }, [paused, voiceSocket]);

  // ---- the chat: one streamed answer at a time, sentences spoken as they finish ----
  const send = useCallback(async (text, { persona, device = "laptop", energy } = {}) => {
    if (paused) return;
    setBusy(true);
    setMessages((m) => [...m, { role: "user", text, mood: energy?.mood_hint }]);
    let reply = "";
    const session = ++speaking.current.session;
    speaking.current.left = "";
    const speakSentence = (piece) => {
      speaking.current.left += piece;
      const match = speaking.current.left.match(/^(.*?[.!?])(\s|$)/s);   // one finished sentence
      if (match && speakerOn && voice.current?.readyState === 1) {
        speaking.current.left = speaking.current.left.slice(match[0].length);
        voice.current.send(JSON.stringify({ type: "speak", text: match[1] }));
      }
    };
    try {
      const response = await fetch("/v1/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${localStorage.getItem("jarvis.token") ?? ""}` },
        body: JSON.stringify({ text, device, persona: persona || undefined, energy_state: energy || undefined }),
      });
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        let at;
        while ((at = buffer.indexOf("\n")) >= 0) {
          const line = JSON.parse(buffer.slice(0, at));
          buffer = buffer.slice(at + 1);
          if (line.type === "text") {
            reply += line.text;
            speakSentence(line.text);
            setMessages((m) => [...m.slice(0, -1), { role: "assistant", text: reply }]);
          } else if (line.type === "mood") {
            setMessages((m) => [...m.slice(0, -1), { role: "assistant", text: reply, mood: line.mood }]);
          } else if (line.type === "start") {
            setMessages((m) => [...m, { role: "assistant", text: "" }]);
          } else if (line.type === "end") {
            if (speaking.current.left.trim() && speakerOn && voice.current?.readyState === 1) {
              voice.current.send(JSON.stringify({ type: "speak", text: speaking.current.left.trim() }));
              speaking.current.left = "";
            }
            setMessages((m) => [...m.slice(0, -1), { role: "assistant", text: line.response.text, mood: line.style.mood, done: true }]);
            // scattered (section 11.2): JARVIS organises the bullets after 5 seconds of quiet
            if (energy?.mood_hint === "scattered" && session === speaking.current.session) {
              setTimeout(() => {
                if (session === speaking.current.session && !document.hidden) {
                  sendRef.current("Organise what I just said into a short list.", { persona: "jarvis" });
                }
              }, 5000);
            }
          } else if (line.type === "error") {
            setMessages((m) => [...m, { role: "error", text: line.error.message }]);
          }
          setFeed((log) => [...log.slice(-200), { type: `chat.${line.type}`, at: new Date().toISOString() }]);
        }
      }
    } catch {
      setMessages((m) => [...m, { role: "error", text: "The brain is not answering. Is the stack running?" }]);
    }
    setBusy(false);
  }, [paused, speakerOn]);

  const sendRef = useRef(send);
  sendRef.current = send;
  const playRef = useRef(playChunk);
  playRef.current = playChunk;

  // the pause switch of section 8.1: background work stays off until it is turned on again
  const setPausedBoth = useCallback((on) => {
    setPaused(on);
    fetch(`/v1/agent/${on ? "pause" : "resume"}`, {
      method: "POST", headers: { Authorization: `Bearer ${localStorage.getItem("jarvis.token") ?? ""}` },
    }).catch(() => {});
  }, []);

  const speak = useCallback((text) => {
    const socket = voiceSocket();
    if (socket.readyState === 1) socket.send(JSON.stringify({ type: "speak", text }));
  }, [voiceSocket]);

  return { messages, expression, send, busy, paused, setPaused: setPausedBoth, report, feed,
           micOn, pushToTalk, speakerOn, setSpeakerOn, lips, stopPlayback, speak };
}
