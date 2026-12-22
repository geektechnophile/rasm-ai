/* One hook for the whole live connection: the chat stream, the face channel and the report the
   desktop app owes the host every 10 seconds (sections 11.5, 11.6 and 15). */
import { useCallback, useEffect, useRef, useState } from "react";

export default function useJarvis() {
  const [messages, setMessages] = useState([]);       // the conversation on screen
  const [expression, setExpression] = useState(null); // what the face should show
  const [busy, setBusy] = useState(false);
  const [paused, setPaused] = useState(false);
  const [report, setReport] = useState({ idle_seconds: 0, on_ac: true });
  const [feed, setFeed] = useState([]);               // the run log: every live event, newest last
  const lastInput = useRef(Date.now());
  const wire = useRef(null);

  // ---- the face channel ----
  useEffect(() => {
    const url = `${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/v1/events`;
    let socket, retry;
    const connect = () => {
      socket = new WebSocket(url);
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

  // ---- the chat: one streamed answer at a time ----
  const send = useCallback(async (text, { persona, device = "laptop" } = {}) => {
    if (paused) return;
    setBusy(true);
    setMessages((m) => [...m, { role: "user", text }]);
    let reply = "";
    try {
      const response = await fetch("/v1/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${localStorage.getItem("jarvis.token") ?? ""}` },
        body: JSON.stringify({ text, device, persona: persona || undefined }),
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
          if (line.type === "text") { reply += line.text; setMessages((m) => [...m.slice(0, -1), { role: "assistant", text: reply }]); }
          else if (line.type === "mood") setMessages((m) => [...m.slice(0, -1), { role: "assistant", text: reply, mood: line.mood }]);
          else if (line.type === "start") setMessages((m) => [...m, { role: "assistant", text: "" }]);
          else if (line.type === "end") setMessages((m) => [...m.slice(0, -1), { role: "assistant", text: line.response.text, mood: line.style.mood, done: true }]);
          else if (line.type === "error") setMessages((m) => [...m, { role: "error", text: line.error.message }]);
          setFeed((log) => [...log.slice(-200), { type: `chat.${line.type}`, at: new Date().toISOString() }]);
        }
      }
    } catch (error) {
      setMessages((m) => [...m, { role: "error", text: "The brain is not answering. Is the stack running?" }]);
    }
    setBusy(false);
  }, [paused]);

  return { messages, expression, send, busy, paused, setPaused, report, feed };
}
