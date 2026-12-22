import { useState } from "react";
import Face from "./Face.jsx";
import Dashboard from "./Dashboard.jsx";
import Interview from "./Interview.jsx";
import useJarvis from "./useJarvis.js";

export default function App() {
  const jarvis = useJarvis();
  const [interviewed, setInterviewed] = useState(() => localStorage.getItem("jarvis.interviewed") === "1");

  return (
    <div className="app">
      <div className="face-canvas">
        <Face expression={jarvis.expression} persona={jarvis.messages.at(-1)?.persona ?? "jarvis"} lips={jarvis.lips} />
      </div>
      {interviewed
        ? <Dashboard jarvis={jarvis} />
        : <Interview onDone={() => { localStorage.setItem("jarvis.interviewed", "1"); setInterviewed(true); }} />}
    </div>
  );
}
