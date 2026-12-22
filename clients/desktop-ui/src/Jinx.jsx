/* Jinx on the desktop (the avatar sprints): the human-like face in the window.
   Six local renders, one per expression; two layers cross-fade so a mood change
   never pops. The old floating-features face stays available behind the same
   props — one boolean chooses. Everything is local; no remote asset URLs. */
import { useEffect, useRef, useState } from "react";

const RENDER = {
  sly_smirk: "/jinx/jinx_3d_expr_sly_smirk.png",
  bored: "/jinx/jinx_3d_expr_bored.png",
  angry_soot: "/jinx/jinx_3d_expr_angry_soot.png",
  manic_pink: "/jinx/jinx_3d_expr_manic_pink.png",
  scream_rage: "/jinx/jinx_3d_expr_scream_rage.png",
  sad_downturned: "/jinx/jinx_3d_expr_sad_downturned.png",
};
const IDLE_STANCE = "/jinx/jinx_3d_315_fr34.png";

// The brain's face states (eyes/lips/ears) and persona -> the six Jinx expressions.
export function jinxExpression(expression, persona = "jarvis", mood = "") {
  const { eyes = "", lips = "", nose = "" } = expression ?? {};   // the state starts null
  const text = `${mood} ${eyes} ${lips} ${nose}`;
  if (/rage|scream|furious/.test(text)) return "scream_rage";
  if (/angry|frown|grit/.test(text)) return "angry_soot";
  if (/laugh|grin|smile|happy|manic/.test(text) || persona === "deadpool") return "manic_pink";
  if (/sleep|closed|tired|spaced/.test(text)) return "sad_downturned";
  if (/sad|down/.test(text)) return "sad_downturned";
  if (/bore|neutral|think|listen/.test(text) || persona === "skeptic") return "bored";
  return "sly_smirk";
}

export default function Jinx({ expression, persona, lips, mood, oldFace = null }) {
  const [front, setFront] = useState(0);
  const [broken, setBroken] = useState(false);
  const [key, setKey] = useState(jinxExpression(expression, persona, mood));
  const layers = useRef([RENDER[key] ?? IDLE_STANCE, RENDER[key] ?? IDLE_STANCE]);

  useEffect(() => {
    const next = jinxExpression(expression, persona, mood);
    setKey((current) => {
      if (current === next) return current;
      layers.current[front === 0 ? 1 : 0] = RENDER[next] ?? IDLE_STANCE;
      setTimeout(() => setFront((f) => (f === 0 ? 1 : 0)), 200);   // the 200 ms cross-fade
      return next;
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [expression, persona, mood]);

  const talking = lips && Object.keys(lips).length > 0;
  return (
    <div className={"jinx" + (talking ? " jinx-talking" : "")}>
      {broken ? oldFace : [0, 1].map((i) => (
        <img key={i} src={layers.current[i]} alt="" draggable={false}
             onError={() => setBroken(true)}
             style={{ opacity: i === front ? 1 : 0 }} />
      ))}
    </div>
  );
}
